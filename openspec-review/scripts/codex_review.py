#!/usr/bin/env python3
"""Mechanical steps of the openspec-codex-review skill.

    codex_review.py prepare <repo> <change> [--phase code|spec] [--base REF] [--max-rounds N]
        Check codex, `openspec validate --strict`, the remote allow-list and the round
        limit, then snapshot the working tree into a disposable git worktree.
        Prints JSON: {"worktree", "round", "base", "change_dir"}.

    codex_review.py run <repo> <change> --worktree WT [--phase code|spec] [--base REF] [--timeout S]
                        [--max-rounds N] [--codex-arg ARG ...]
        Run `codex exec` inside WT with the adversarial prompt and the findings
        schema, check the answer, and save it to
        <repo>/openspec/changes/<change>/codex-review/round-<n>.json.
        Prints JSON: {"round", "verdict", "counts", "saved", "log"}. Codex's own output
        goes to stderr and to the log, so a terminal running `run` shows progress.
        The same JSON (also on refusal or failure) is written to <WT>/../result.json.
        A run stopped by SIGTERM/SIGHUP/SIGINT kills Codex and counts as a failure.
        Inside a herder terminal (HC_TERMINAL_ID set and stderr a TTY) it reports its status
        to herder with OSC 7501: working (app=codex) before Codex starts, then done or error.

    --phase spec reviews the plan (proposal/specs/design/tasks) before apply: Codex
    runs read-only, the answer follows spec-findings.schema.json and is saved to
    codex-review/spec-round-<n>.json. Spec rounds and failures are counted apart
    from the code review (default limit 1, timeout 600 s). --base is not used.

    codex_review.py cleanup --worktree WT
        Remove the worktree (only ones this script created).

Exit codes: 0 ok, 2 refused (precondition), 3 codex run failed, 1 usage/internal error.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SCHEMA = PLUGIN / "schemas" / "findings.schema.json"
PROMPT = PLUGIN / "prompts" / "adversarial-review.md"


class Phase:
    """What differs between reviewing the implementation (code) and the plan (spec)."""

    def __init__(self, name, schema, prompt, prefix, failures_file, sandbox, extends, max_rounds, timeout, needs_diff):
        self.name, self.schema, self.prompt = name, schema, prompt
        self.prefix, self.failures_file = prefix, failures_file
        self.sandbox, self.extends = sandbox, extends
        self.max_rounds, self.timeout, self.needs_diff = max_rounds, timeout, needs_diff


PHASES = {
    "code": Phase("code", SCHEMA, PROMPT, "round", "failures.jsonl", "workspace-write", ":workspace", 2, 900, True),
    "spec": Phase(
        "spec", PLUGIN / "schemas" / "spec-findings.schema.json", PLUGIN / "prompts" / "spec-review.md",
        "spec-round", "spec-failures.jsonl", "read-only", ":read-only", 1, 600, False,
    ),
}
WT_ROOT = Path(tempfile.gettempdir()) / "openspec-review"
DEFAULT_ALLOW = [r"^(git@|https://|ssh://git@)(github\.com|gitlab\.com)[:/]tatoflam/"]
ALLOWLIST_FILE = Path(
    os.environ.get(
        "OPENSPEC_REVIEW_ALLOWLIST",
        Path.home() / ".config" / "openspec-review" / "allowed-remotes.txt",
    )
)
CODEX_INSTALL_HELP = """\
codex CLI が見つかりません。インストールとログインをしてから、もう一度呼んでください:
  curl -fsSL https://chatgpt.com/codex/install.sh | sh   # 公式の手順（npm / Homebrew もあり）
  codex                                                 # 初回の起動で「Sign in with ChatGPT」を選ぶ
他のモデルで代わりに検証はしません。"""


class Refused(Exception):
    """A precondition failed; nothing was sent to Codex."""


class Stopped(Exception):
    """`run` received a termination signal."""


class CodexFailed(Exception):
    """Codex ran but produced no usable answer."""


def git(*args: str, cwd: Path, input_bytes: bytes | None = None, check: bool = True) -> str:
    # 引数は固定のリスト（shell を通さない）。git / openspec / codex は利用者の PATH から引く
    r = subprocess.run(  # noqa: S603
        ["git", *args], cwd=cwd, input=input_bytes, capture_output=True, check=False  # noqa: S607
    )
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout.decode(errors="replace")


def git_bytes(*args: str, cwd: Path) -> bytes:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True)  # noqa: S603, S607
    return r.stdout


def repo_root(repo: str) -> Path:
    p = Path(repo).resolve()
    try:
        return Path(git("rev-parse", "--show-toplevel", cwd=p).strip())
    except RuntimeError as e:
        raise Refused(f"{repo} は git の repo ではありません") from e


def change_dir(root: Path, change: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", change):
        raise Refused(f"変更名が不正です: {change!r}")
    d = root / "openspec" / "changes" / change
    if not d.is_dir():
        raise Refused(f"変更が見つかりません: {d}")
    return d


# ---------------------------------------------------------------- preconditions


def check_codex() -> None:
    if shutil.which("codex") is None:
        raise Refused(CODEX_INSTALL_HELP)


def check_validate(root: Path, change: str) -> None:
    if shutil.which("openspec") is None:
        raise Refused("openspec CLI が見つかりません")
    r = subprocess.run(  # noqa: S603
        ["openspec", "validate", change, "--strict", "--no-interactive"],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        raise Refused(f"openspec validate {change} --strict が通りません。Codex は呼びません。\n{r.stdout}{r.stderr}")


def allow_patterns() -> list[str]:
    if not ALLOWLIST_FILE.is_file():
        return DEFAULT_ALLOW
    lines = ALLOWLIST_FILE.read_text().splitlines()
    return [s.strip() for s in lines if s.strip() and not s.strip().startswith("#")]


def check_allowed(root: Path) -> str:
    url = git("remote", "get-url", "origin", cwd=root, check=False).strip()
    if not url:
        raise Refused("origin が無い repo には送りません（送信先の許可リストで判定できないため）")
    for pat in allow_patterns():
        if re.search(pat, url):
            return url
    raise Refused(
        f"origin {url} は送信先の許可リストにありません。Codex に送ってよい repo なら、"
        f"{ALLOWLIST_FILE} に 1 行 1 つの正規表現で足してください（tato の OK を取ってから）。"
    )


def review_dir(cdir: Path) -> Path:
    return cdir / "codex-review"


MAX_FAILED_ATTEMPTS = 2


def failures(cdir: Path, n: int, phase: Phase = PHASES["code"]) -> int:
    log = review_dir(cdir) / phase.failures_file
    if not log.is_file():
        return 0
    return sum(json.loads(line).get("round") == n for line in log.read_text().splitlines() if line.strip())


def record_failure(cdir: Path, n: int, message: str, phase: Phase = PHASES["code"]) -> None:
    review_dir(cdir).mkdir(exist_ok=True)
    with (review_dir(cdir) / phase.failures_file).open("a") as f:
        f.write(json.dumps({"round": n, "message": message}, ensure_ascii=False) + "\n")


def next_round(cdir: Path, max_rounds: int, phase: Phase = PHASES["code"]) -> int:
    done = len(list(review_dir(cdir).glob(f"{phase.prefix}-*.json")))
    n = done + 1
    label = "仕様の検証" if phase.name == "spec" else "検証"
    if n > max_rounds:
        raise Refused(f"{label}は {max_rounds} 回までです（済み: {done} 回）。残りの指摘は tato に判断を仰いでください。")
    if failures(cdir, n, phase) >= MAX_FAILED_ATTEMPTS:
        raise Refused(
            f"{n} 回目の{label}は {MAX_FAILED_ATTEMPTS} 回失敗しています（{review_dir(cdir) / phase.failures_file}）。"
            "原因を tato に伝えて判断を仰いでください。"
        )
    return n


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def default_base(root: Path, change: str) -> str:
    """Parent of the commit that first added the change folder; else the merge-base.

    After the change is committed (even pushed to main), the merge-base with origin is
    HEAD itself and the review would see an empty diff, so start from before propose.
    """
    added = git(
        "log", "--diff-filter=A", "--format=%H", "--", f"openspec/changes/{change}/", cwd=root, check=False
    ).split()
    if added:
        first = added[-1]
        parent = git("rev-parse", "--verify", "--quiet", f"{first}^", cwd=root, check=False).strip()
        return parent or EMPTY_TREE
    for ref in ("origin/HEAD", "origin/main", "main", "origin/master", "master"):
        if git("rev-parse", "--verify", "--quiet", ref, cwd=root, check=False).strip():
            mb = git("merge-base", ref, "HEAD", cwd=root, check=False).strip()
            if mb:
                return mb
    return git("rev-parse", "HEAD", cwd=root).strip()


# ---------------------------------------------------------------- snapshot


def wt_root() -> Path:
    """Our private parent directory for worktrees: owned by us, not a symlink, mode 0700."""
    WT_ROOT.mkdir(mode=0o700, exist_ok=True)
    st = os.lstat(WT_ROOT)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise Refused(f"{WT_ROOT} が自分の持ち物のフォルダではありません（シンボリックリンクか、他の利用者のもの）")
    if st.st_mode & 0o077:
        os.chmod(WT_ROOT, 0o700)
    return WT_ROOT


def snapshot(root: Path, change: str, n: int, base: str | None, tag: str = "r") -> Path:
    """Copy HEAD + uncommitted + untracked (not ignored) files into a standalone clone.

    A standalone clone (not a worktree) so that the original repository can be made
    unreadable to Codex: a worktree would need to read the original `.git`.
    """
    wt_root()
    parent = Path(tempfile.mkdtemp(prefix=f"{root.name}-{change}-{tag}{n}-", dir=WT_ROOT))
    wt = parent / "wt"
    try:
        head = git("rev-parse", "HEAD", cwd=root).strip()
        git("clone", "--quiet", "--no-hardlinks", "--no-checkout", str(root), str(wt), cwd=parent)
        git("checkout", "--quiet", "--detach", head, cwd=wt)
        git("remote", "remove", "origin", cwd=wt)
        diff = git_bytes("diff", "HEAD", "--binary", cwd=root)
        if diff:
            git("apply", "--whitespace=nowarn", "-", cwd=wt, input_bytes=diff)
        untracked = git_bytes("ls-files", "--others", "--exclude-standard", "-z", cwd=root)
        for rel in filter(None, untracked.decode().split("\0")):
            src, dst = root / rel, wt / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_symlink():
                os.symlink(os.readlink(src), dst)
            else:
                shutil.copy2(src, dst)
        git("add", "-A", cwd=wt)
        git(
            "-c", "user.name=openspec-review", "-c", "user.email=openspec-review@localhost",
            "-c", "commit.gpgsign=false",
            "commit", "--no-verify", "--allow-empty", "-q", "-m", "openspec-review snapshot",
            cwd=wt,
        )
        if base is not None and not git("diff", "--name-only", base, "HEAD", cwd=wt).strip():
            raise Refused(f"base {base[:12]} からの差分が空です。--base で変更の前の commit を指定してください")
    except Exception:
        remove_worktree(wt)
        raise
    return wt


def remove_worktree(wt: Path) -> None:
    wt = wt.resolve()
    if WT_ROOT.resolve() not in wt.parents:
        raise Refused(f"{wt} はこのスクリプトが作った worktree ではありません")
    shutil.rmtree(wt.parent, ignore_errors=True)


# ---------------------------------------------------------------- read restriction

DEFAULT_DENY_READ = [
    # other repositories and credentials (not ~/.gitconfig: git aborts if it cannot read it)
    "~/repo", "~/.ssh", "~/.aws", "~/.gnupg", "~/.config", "~/.netrc", "~/.git-credentials",
    "~/.npmrc", "~/.pypirc", "~/.codex", "~/.claude", "~/.docker", "~/.kube",
    # macOS keychains, browser data, app state; shell history
    "~/Library", "~/.zsh_history", "~/.bash_history", "~/.zsh_sessions", "~/.python_history",
]
DENY_READ_FILE = Path(
    os.environ.get("OPENSPEC_REVIEW_DENY_READ", Path.home() / ".config" / "openspec-review" / "deny-read.txt")
)
PROFILE = "openspec_review"


def deny_read_paths(root: Path, wt: Path) -> list[str]:
    """Paths Codex's commands must not read: the original repo, other repos, credentials."""
    # other snapshots left in our temp root (another repo or round) are off limits too
    siblings = [str(d) for d in WT_ROOT.iterdir() if d.resolve() != wt.parent.resolve()] if WT_ROOT.is_dir() else []
    entries = [str(root), *DEFAULT_DENY_READ, *siblings]
    if DENY_READ_FILE.is_file():
        entries += [s.strip() for s in DENY_READ_FILE.read_text().splitlines() if s.strip() and not s.startswith("#")]
    paths: list[str] = []
    for e in entries:
        p = Path(os.path.expanduser(e)).resolve()
        if not p.exists() or str(p) in paths:
            continue
        if p == wt or p in wt.parents:
            raise Refused(f"スナップショット {wt} が読み取り禁止の {p} の中にあります（TMPDIR を確かめてください）")
        paths.append(str(p))
    return paths


def permission_args(root: Path, wt: Path, extends: str = ":workspace") -> list[str]:
    """`codex exec` config overrides: the phase's base profile, minus reads of the denied paths."""
    table = ", ".join(f"{json.dumps(p)} = \"deny\"" for p in deny_read_paths(root, wt))
    return [
        "-c", f'default_permissions="{PROFILE}"',
        "-c", f'permissions.{PROFILE}.extends="{extends}"',
        "-c", f"permissions.{PROFILE}.filesystem={{{table}}}",
    ]


# ---------------------------------------------------------------- answer check


def _type_ok(value: object, t: str) -> bool:
    return {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "null": value is None,
    }[t]


def schema_errors(value: object, schema: dict, path: str = "$") -> list[str]:
    """Check the subset of JSON Schema that findings.schema.json uses."""
    errs: list[str] = []
    types = schema.get("type")
    if types is not None:
        types = types if isinstance(types, list) else [types]
        if not any(_type_ok(value, t) for t in types):
            return [f"{path}: expected {'/'.join(types)}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}: missing {k}")
        if schema.get("additionalProperties") is False:
            errs += [f"{path}: unexpected {k}" for k in value if k not in props]
        for k, sub in props.items():
            if k in value:
                errs += schema_errors(value[k], sub, f"{path}.{k}")
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        errs.append(f"{path}: shorter than {schema['minLength']}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            errs += schema_errors(item, schema["items"], f"{path}[{i}]")
    return errs


def parse_answer(text: str, phase: Phase = PHASES["code"]) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise CodexFailed(f"Codex の答えが JSON として読めません: {e}") from e
    errs = schema_errors(data, json.loads(phase.schema.read_text()))
    if phase.name == "spec" and not errs:
        # the schema sent to Codex stays within what structured output accepts; check the rest here
        errs = [f"$.findings[{i}].quote: empty" for i, f in enumerate(data["findings"]) if not f["quote"].strip()]
    if errs:
        raise CodexFailed("Codex の答えが形に合いません:\n  " + "\n  ".join(errs[:20]))
    return data


# ---------------------------------------------------------------- codex run


def build_prompt(change: str, base: str | None, n: int, max_rounds: int, phase: Phase = PHASES["code"]) -> str:
    cdir = f"openspec/changes/{change}"
    previous = ""
    if phase.name == "spec" and n > 1:
        previous = (
            "## Previous spec reviews\n\n"
            f"Earlier findings are in `{cdir}/codex-review/spec-round-*.json`, and the decisions on them are in the "
            f"`## Spec review` section of `{cdir}/codex-review.md`. Check that accepted items were reflected in the plan, "
            "do not repeat items the human decided against unless the plan changed, then look for new problems."
        )
    elif n > 1:
        previous = (
            "## Previous rounds\n\n"
            f"Earlier findings are in `{cdir}/codex-review/round-*.json`, and the engineer's response to each "
            f"(fixed / rejected with a reason / not reproduced) is in `{cdir}/codex-review.md`. "
            "For every item marked fixed, check that it is really fixed. For every item rejected or not "
            "reproduced, check whether the reason holds; if it does not, report it again with stronger "
            "evidence. Then look for new problems, including ones the fixes introduced."
        )
    return phase.prompt.read_text().format(
        change=change, change_dir=cdir, base=base, round=n, max_rounds=max_rounds, previous=previous
    )


# terminal control sequences (CSI, OSC, other ESC), then every control character except tab
# (C0, DEL and C1 such as U+009B, which some terminals treat as CSI)
_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b.?")
_CONTROLS = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]")


def _printable(line: bytes) -> bytes:
    """Codex's output quotes repository content: keep control sequences off the terminal (the log keeps raw bytes)."""
    text = line.decode("utf-8", errors="replace")
    end = "\n" if text.endswith("\n") else ""
    text = _CONTROLS.sub("", _ESCAPES.sub("", text.rstrip("\r\n")))
    return (text + end).encode("utf-8")


def _tee(src, logf) -> None:
    """Copy Codex's output line by line to the log and to stderr (the terminal)."""
    for line in iter(src.readline, b""):
        logf.write(line)
        logf.flush()
        try:
            sys.stderr.buffer.write(_printable(line))
            sys.stderr.flush()
        except (OSError, ValueError):
            pass


AGENT_STATES = ("working", "done", "error")


def report_status(state: str) -> None:
    """Tell herder (OSC 7501) what this run is doing; nothing outside a herder terminal.

    The payload is fixed text only, so nothing from the repository or Codex reaches it.
    """
    if state not in AGENT_STATES:
        raise ValueError(state)
    try:
        if not (os.environ.get("HC_TERMINAL_ID") and sys.stderr.isatty()):
            return
        sys.stderr.buffer.write(f"\x1b]7501;state={state}:app=codex\x07".encode())
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        pass


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()


def _raise_stopped(signum, frame):  # noqa: ARG001
    raise Stopped(signum)


STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


def run_codex(
    wt: Path, prompt: str, timeout: int, extra: list[str], perms: list[str], phase: Phase = PHASES["code"]
) -> tuple[str, Path]:
    out = wt.parent / "last-message.json"
    log = wt.parent / "codex.log"
    cmd = [
        "codex", "exec",
        "--sandbox", phase.sandbox,
        "--ephemeral",
        "--output-schema", str(phase.schema),
        "-o", str(out),
        *perms,
        *extra,
        "-",
    ]
    with log.open("wb") as logf:
        proc = subprocess.Popen(  # noqa: S603 — cmd は固定の引数リスト
            cmd, cwd=wt, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        pump = threading.Thread(target=_tee, args=(proc.stdout, logf), daemon=True)
        pump.start()
        try:
            try:
                proc.stdin.write(prompt.encode())
                proc.stdin.close()
            except BrokenPipeError:
                pass
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as e:
            _kill(proc)
            raise CodexFailed(f"Codex が {timeout} 秒の上限を超えたので止めました（ログ: {log}）") from e
        except Stopped as e:
            _kill(proc)
            raise CodexFailed(f"run が外から止められたので Codex を止めました（ログ: {log}）") from e
        finally:
            try:
                pump.join(timeout=5)
            except Stopped as e:
                # Codex has exited but something it started may still hold the output open
                _kill(proc)
                raise CodexFailed(f"run が外から止められたので Codex を止めました（ログ: {log}）") from e
    if proc.returncode != 0:
        raise CodexFailed(f"codex exec が終了コード {proc.returncode} で終わりました（ログ: {log}）")
    if not out.is_file():
        raise CodexFailed(f"Codex の最後のメッセージがありません（ログ: {log}）")
    return out.read_text(), log


# ---------------------------------------------------------------- commands


def _phase(a: argparse.Namespace) -> tuple[Phase, int]:
    phase = PHASES[a.phase]
    return phase, a.max_rounds if a.max_rounds is not None else phase.max_rounds


ORIGIN_FILE = "origin.json"
RESULT_FILE = "result.json"


def check_origin(wt: Path, root: Path, change: str, phase: Phase, n: int) -> None:
    """The snapshot must have been prepared for this repo, change, phase and round."""
    want = {"repo": str(root), "change": change, "phase": phase.name, "round": n}
    try:
        got = json.loads((wt.parent / ORIGIN_FILE).read_text())
    except (OSError, ValueError):
        got = None
    if got != want:
        raise Refused(
            f"{wt} は {change} の{phase.name}の {n} 回目のために prepare した写しではありません"
            f"（写しの記録: {got}）。prepare からやり直してください"
        )


def cmd_prepare(a: argparse.Namespace) -> dict:
    phase, max_rounds = _phase(a)
    root = repo_root(a.repo)
    cdir = change_dir(root, a.change)
    check_codex()
    check_validate(root, a.change)
    check_allowed(root)
    n = next_round(cdir, max_rounds, phase)
    if phase.needs_diff:
        base = git("rev-parse", a.base, cwd=root).strip() if a.base else default_base(root, a.change)
        wt = snapshot(root, a.change, n, base)
    else:
        base = None
        wt = snapshot(root, a.change, n, None, tag="s")
    origin = {"repo": str(root), "change": a.change, "phase": phase.name, "round": n}
    (wt.parent / ORIGIN_FILE).write_text(json.dumps(origin, ensure_ascii=False) + "\n")
    return {"phase": phase.name, "worktree": str(wt), "round": n, "base": base, "change_dir": str(cdir)}


def cmd_run(a: argparse.Namespace) -> dict:
    phase, max_rounds = _phase(a)
    root = repo_root(a.repo)
    cdir = change_dir(root, a.change)
    wt = Path(a.worktree).resolve()
    if WT_ROOT.resolve() not in wt.parents or not wt.is_dir():
        raise Refused(f"{wt} は prepare が作った worktree ではありません")
    if phase.needs_diff and not a.base:
        raise Refused("実装の検証には --base が要ります（prepare が返した base を渡してください）")
    check_codex()
    check_allowed(root)
    n = next_round(cdir, max_rounds, phase)
    check_origin(wt, root, a.change, phase, n)
    timeout = a.timeout if a.timeout is not None else phase.timeout
    try:
        try:
            prompt = build_prompt(a.change, a.base if phase.needs_diff else None, n, max_rounds, phase)
            report_status("working")
            text, log = run_codex(
                wt, prompt, timeout, a.codex_arg or [], permission_args(root, wt, phase.extends), phase
            )
            data = parse_answer(text, phase)
            saved = save_answer(review_dir(cdir), f"{phase.prefix}-{n}.json", data)
        except Stopped as e:
            # stopped outside Codex itself (e.g. while reading or saving its answer): still a failed round
            raise CodexFailed("run が外から止められたので記録をやめました") from e
    except CodexFailed as e:
        record_failure(cdir, n, str(e), phase)
        raise
    counts = {s: sum(f["severity"] == s for f in data["findings"]) for s in ("critical", "major", "minor")}
    result = {"phase": phase.name, "round": n, "verdict": data["verdict"], "counts": counts,
              "saved": str(saved), "log": str(log)}
    if phase.name == "spec":
        verdict = "revise" if counts["critical"] or counts["major"] else "ready"
        if verdict != data["verdict"]:
            result["verdict"] = verdict
            result["codex_verdict"] = data["verdict"]
        result["directions"] = {d: sum(f["direction"] == d for f in data["findings"]) for d in ("missing", "over-scope")}
    return result


def save_answer(rdir: Path, name: str, data: dict) -> Path:
    """Write the answer in one step: a stopped run never leaves a half-written file, and never removes another's."""
    rdir.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{name}-", dir=rdir)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, rdir / name)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return rdir / name


def cmd_cleanup(a: argparse.Namespace) -> dict:
    remove_worktree(Path(a.worktree))
    return {"removed": a.worktree}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("prepare")
    pp.add_argument("repo")
    pp.add_argument("change")
    pp.add_argument("--phase", choices=sorted(PHASES), default="code")
    pp.add_argument("--base")
    pp.add_argument("--max-rounds", type=int, default=None, help="default: 2 (code), 1 (spec)")
    pr = sub.add_parser("run")
    pr.add_argument("repo")
    pr.add_argument("change")
    pr.add_argument("--worktree", required=True)
    pr.add_argument("--phase", choices=sorted(PHASES), default="code")
    pr.add_argument("--base", help="required for --phase code")
    pr.add_argument("--timeout", type=int, default=None, help="seconds; default: 900 (code), 600 (spec)")
    pr.add_argument("--max-rounds", type=int, default=None, help="default: 2 (code), 1 (spec)")
    pr.add_argument("--codex-arg", action="append", help="extra argument for codex exec (repeatable)")
    pc = sub.add_parser("cleanup")
    pc.add_argument("--worktree", required=True)
    a = p.parse_args(argv)
    # a run stopped by a signal at any point must still end with an error report and a result
    old = {sig: signal.signal(sig, _raise_stopped) for sig in STOP_SIGNALS} if a.cmd == "run" else {}
    try:
        try:
            try:
                result = {"prepare": cmd_prepare, "run": cmd_run, "cleanup": cmd_cleanup}[a.cmd](a)
                code = 0
            except Refused as e:
                result, code = {"error": "refused", "message": str(e)}, 2
            except CodexFailed as e:
                result, code = {"error": "codex_failed", "message": str(e)}, 3
            except Stopped:
                result, code = {"error": "codex_failed", "message": "run が外から止められました"}, 3
            line = json.dumps(result, ensure_ascii=False)
            if a.cmd == "run":
                write_result(Path(a.worktree), line)
        except BaseException:
            if a.cmd == "run":
                report_status("error")
            raise
        if a.cmd == "run":
            report_status("done" if code == 0 else "error")
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
    print(line)
    return code


def write_result(wt: Path, line: str) -> None:
    """Also leave the run's JSON beside the snapshot, for a caller that ran it in another terminal."""
    wt = wt.resolve()
    if not (WT_ROOT.resolve() in wt.parents and wt.parent.is_dir()):
        return
    # Codex can write to the temp dir and may plant a symlink named result.json:
    # write a fresh file and rename it over the name (the rename replaces a link, never follows it)
    fd, tmp = tempfile.mkstemp(prefix=".result-", dir=wt.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(line + "\n")
        os.replace(tmp, wt.parent / RESULT_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    sys.exit(main())
