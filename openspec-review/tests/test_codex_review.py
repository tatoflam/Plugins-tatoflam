"""Tests for scripts/codex_review.py with fake `codex` and `openspec` on PATH.

Run: python3 -m unittest discover -s openspec-review/tests
"""

import json
import os
import pty
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
SCRIPT = PLUGIN / "scripts" / "codex_review.py"
sys.path.insert(0, str(PLUGIN / "scripts"))
import codex_review as cr  # noqa: E402

VALID = {
    "verdict": "fail",
    "summary": "ran the tests",
    "commands_run": [{"command": "pytest", "exit_code": 1, "note": "1 failed"}],
    "findings": [
        {
            "id": "F1",
            "severity": "critical",
            "category": "spec-mismatch",
            "file": "app.py",
            "line": 3,
            "claim": "x",
            "evidence": "pytest output",
            "repro": "pytest -k x",
            "confidence": "high",
        }
    ],
}

FAKE_CODEX = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys, time
    args = sys.argv[1:]
    prompt = sys.stdin.read()
    out = args[args.index("-o") + 1]
    log = os.environ.get("FAKE_CODEX_RECORD")
    if log:
        with open(log, "w") as f:
            json.dump({"args": args, "cwd": os.getcwd(), "prompt": prompt, "pid": os.getpid(),
                       "files": sorted(os.listdir("."))}, f)
    print("fake codex is reading files", flush=True)
    print("\x1b]0;evil-title\x07\x1b[31mred\x1b[0m done", flush=True)
    print("\x1b]7501;state=done:app=evil\x07planted status", flush=True)
    mode = os.environ.get("FAKE_CODEX_MODE", "valid")
    if mode == "sleep":
        time.sleep(30)
    with open("scribble.txt", "w") as f:
        f.write("codex wrote here")
    with open(out, "w") as f:
        f.write({"valid": os.environ.get("FAKE_CODEX_ANSWER", ""), "bad": "not json",
                 "missing": json.dumps({"verdict": "pass"})}[mode])
    """
)

FAKE_OPENSPEC = textwrap.dedent(
    """\
    #!/bin/sh
    if [ -n "$FAKE_OPENSPEC_FAIL" ]; then echo "invalid: missing scenario"; exit 1; fi
    echo "Change is valid"
    """
)


def sh(*args, cwd, check=True):
    """Run a fixed command (test helper) and return stdout."""
    return subprocess.run(args, cwd=cwd, check=check, capture_output=True, text=True).stdout  # noqa: S603


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in (("codex", FAKE_CODEX), ("openspec", FAKE_OPENSPEC)):
            p = self.bin / name
            p.write_text(body)
            p.chmod(0o755)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        r = self.repo
        sh("git", "init", "-q", "-b", "main", cwd=r)
        sh("git", "config", "user.email", "t@example.com", cwd=r)
        sh("git", "config", "user.name", "t", cwd=r)
        sh("git", "remote", "add", "origin", "git@github.com:tatoflam/sample.git", cwd=r)
        (r / ".gitignore").write_text(".env\n")
        (r / "app.py").write_text("def f():\n    return 1\n")
        (r / "openspec" / "changes" / "add-thing").mkdir(parents=True)
        (r / "openspec" / "changes" / "add-thing" / "proposal.md").write_text("# p\n")
        sh("git", "add", "-A", cwd=r)
        sh("git", "commit", "-q", "-m", "init", cwd=r)
        # work in progress: uncommitted edit, untracked file, ignored secret
        (r / "app.py").write_text("def f():\n    return 2\n")
        (r / "new_module.py").write_text("X = 1\n")
        (r / ".env").write_text("TOKEN=dummy\n")
        self.env = dict(
            os.environ,
            PATH=f"{self.bin}:{os.environ['PATH']}",
            TMPDIR=str(self.tmp / "t"),
            OPENSPEC_REVIEW_ALLOWLIST=str(self.tmp / "no-such-allowlist"),
            FAKE_CODEX_ANSWER=json.dumps(VALID),
            FAKE_CODEX_RECORD=str(self.tmp / "codex-call.json"),
        )
        self.env.pop("HC_TERMINAL_ID", None)  # tests choose herder or not explicitly
        (self.tmp / "t").mkdir()
        self.worktrees = []

    def tearDown(self):
        for wt in self.worktrees:
            self.cli("cleanup", "--worktree", wt)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *args, **env):
        r = subprocess.run(  # noqa: S603
            [sys.executable, str(SCRIPT), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )
        out = json.loads(r.stdout) if r.stdout.strip() else {}
        return r.returncode, out

    def prepare(self, **env):
        code, out = self.cli("prepare", str(self.repo), "add-thing", **env)
        if code == 0:
            self.worktrees.append(out["worktree"])
        return code, out

    def status(self):
        return sh("git", "status", "--porcelain", cwd=self.repo)


class Prepare(Base):
    def test_validate_failure_refuses_without_worktree(self):
        code, out = self.prepare(FAKE_OPENSPEC_FAIL="1")
        self.assertEqual(code, 2)
        self.assertIn("validate", out["message"])
        self.assertFalse((self.tmp / "t" / "openspec-review").exists())

    def test_company_repo_refused_by_default(self):
        sh("git", "remote", "set-url", "origin", "git@github.com:meguruit/MeguruInvoice.git", cwd=self.repo)
        code, out = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("許可リスト", out["message"])

    def test_https_personal_repo_allowed(self):
        sh("git", "remote", "set-url", "origin", "https://github.com/tatoflam/notify-cli.git", cwd=self.repo)
        code, _ = self.prepare()
        self.assertEqual(code, 0)

    def test_allowlist_file_overrides_default(self):
        allow = self.tmp / "allow.txt"
        allow.write_text("# company repos OKed by tato\n^git@github\\.com:meguruit/\n")
        sh("git", "remote", "set-url", "origin", "git@github.com:meguruit/x.git", cwd=self.repo)
        code, _ = self.prepare(OPENSPEC_REVIEW_ALLOWLIST=str(allow))
        self.assertEqual(code, 0)

    def test_no_origin_refused(self):
        sh("git", "remote", "remove", "origin", cwd=self.repo)
        code, out = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("origin", out["message"])

    def test_missing_codex_refused_with_guidance(self):
        (self.bin / "codex").unlink()
        code, out = self.prepare(PATH=f"{self.bin}:/usr/bin:/bin")
        self.assertEqual(code, 2)
        self.assertIn("Sign in with ChatGPT", out["message"])

    def test_snapshot_contents_and_original_untouched(self):
        before = self.status()
        head = sh("git", "rev-parse", "HEAD", cwd=self.repo)
        code, out = self.prepare()
        self.assertEqual(code, 0, out)
        wt = Path(out["worktree"])
        self.assertEqual((wt / "app.py").read_text(), "def f():\n    return 2\n")
        self.assertTrue((wt / "new_module.py").is_file())
        self.assertFalse((wt / ".env").exists())
        self.assertNotIn(str(self.repo), str(wt))
        self.assertEqual(self.status(), before)
        self.assertEqual(
            sh("git", "rev-parse", "HEAD", cwd=self.repo), head
        )
        diff = sh("git", "diff", "--name-only", out["base"], "HEAD", cwd=wt).split()
        # the change folder is in the root commit, so the base is the empty tree
        self.assertEqual(sorted(diff), [".gitignore", "app.py", "new_module.py", "openspec/changes/add-thing/proposal.md"])

    def test_committed_and_pushed_change_still_has_a_diff(self):
        # propose + apply committed on main, nothing uncommitted: base must predate the change
        r = self.repo
        init = sh("git", "rev-parse", "HEAD", cwd=r).strip()
        (r / "openspec" / "changes" / "later").mkdir()
        (r / "openspec" / "changes" / "later" / "proposal.md").write_text("# later\n")
        sh("git", "add", "-A", cwd=r)
        sh("git", "commit", "-q", "-m", "propose later", cwd=r)
        (r / "impl.py").write_text("Y = 2\n")
        sh("git", "add", "impl.py", cwd=r)
        sh("git", "commit", "-q", "-m", "apply later", cwd=r)
        sh("git", "update-ref", "refs/remotes/origin/main", "HEAD", cwd=r)  # as if pushed
        code, out = self.cli("prepare", str(r), "later")
        self.assertEqual(code, 0, out)
        self.worktrees.append(out["worktree"])
        self.assertEqual(out["base"], init)
        names = sh("git", "diff", "--name-only", out["base"], "HEAD", cwd=out["worktree"]).split()
        self.assertIn("impl.py", names)
        self.assertIn("openspec/changes/later/proposal.md", names)

    def test_change_in_root_commit_uses_empty_tree(self):
        code, out = self.prepare()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["base"], cr.EMPTY_TREE)

    def test_empty_diff_refused(self):
        sh("git", "add", "-A", cwd=self.repo)
        sh("git", "commit", "-q", "-m", "wip", cwd=self.repo)
        code, out = self.cli("prepare", str(self.repo), "add-thing", "--base", "HEAD")
        self.assertEqual(code, 2)
        self.assertIn("差分が空", out["message"])
        self.assertEqual(os.listdir(self.tmp / "t" / "openspec-review"), [])

    def test_symlinked_worktree_root_refused(self):
        (self.tmp / "elsewhere").mkdir()
        os.symlink(self.tmp / "elsewhere", self.tmp / "t" / "openspec-review")
        code, out = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("シンボリックリンク", out["message"])

    def test_snapshot_is_standalone(self):
        code, out = self.prepare()
        wt = Path(out["worktree"])
        self.assertTrue((wt / ".git").is_dir())  # not a worktree pointing back at the original
        self.assertEqual(sh("git", "remote", cwd=wt).strip(), "")
        self.assertNotIn(str(self.repo), (wt / ".git" / "config").read_text())
        self.assertEqual(sh("git", "worktree", "list", "--porcelain", cwd=self.repo).count("worktree "), 1)

    def test_other_snapshots_are_denied(self):
        code, first = self.prepare()
        sh("git", "commit", "-qam", "more", cwd=self.repo)
        (self.repo / "app.py").write_text("def f():\n    return 3\n")
        code, second = self.prepare()
        self.assertEqual(code, 0, second)
        wt = Path(second["worktree"]).resolve()
        with unittest.mock.patch.object(cr, "WT_ROOT", self.tmp / "t" / "openspec-review"):
            denied = cr.deny_read_paths(self.repo.resolve(), wt)
        self.assertIn(str(Path(first["worktree"]).parent.resolve()), denied)
        self.assertNotIn(str(wt.parent), denied)
        self.assertIn(str(self.repo.resolve()), denied)

    def test_third_round_refused(self):
        rd = self.repo / "openspec" / "changes" / "add-thing" / "codex-review"
        rd.mkdir()
        (rd / "round-1.json").write_text("{}")
        (rd / "round-2.json").write_text("{}")
        code, out = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("2 回まで", out["message"])

    def test_bad_change_name_refused(self):
        code, _ = self.cli("prepare", str(self.repo), "../etc")
        self.assertEqual(code, 2)


class Run(Base):
    def run_review(self, **env):
        code, out = self.prepare()
        self.assertEqual(code, 0, out)
        args = ["run", str(self.repo), "add-thing", "--worktree", out["worktree"], "--base", out["base"]]
        if "timeout" in env:
            args += ["--timeout", env.pop("timeout")]
        return (*self.cli(*args, **env), out)

    def test_valid_answer_saved(self):
        before = self.status()
        code, out, prep = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["verdict"], "fail")
        self.assertEqual(out["counts"], {"critical": 1, "major": 0, "minor": 0})
        saved = Path(out["saved"])
        self.assertEqual(saved.name, "round-1.json")
        self.assertEqual(json.loads(saved.read_text()), VALID)
        call = json.loads((self.tmp / "codex-call.json").read_text())
        self.assertEqual(call["args"][:3], ["exec", "--sandbox", "workspace-write"])
        self.assertIn("--ephemeral", call["args"])
        self.assertIn("--output-schema", call["args"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(prep["worktree"]))
        self.assertIn("openspec/changes/add-thing", call["prompt"])
        self.assertIn(prep["base"], call["prompt"])
        self.assertNotIn("Previous rounds", call["prompt"])
        args = call["args"]
        self.assertIn('default_permissions="openspec_review"', args)
        self.assertIn('permissions.openspec_review.extends=":workspace"', args)
        fs = next(a for a in args if a.startswith("permissions.openspec_review.filesystem="))
        self.assertIn(json.dumps(str(self.repo.resolve())) + ' = "deny"', fs)
        # codex's scribble stays in the worktree; only the record is added to the repo
        self.assertFalse((self.repo / "scribble.txt").exists())
        self.assertEqual(
            set(self.status().splitlines()) - set(before.splitlines()), {"?? openspec/changes/add-thing/codex-review/"}
        )

    def test_second_round_prompt_mentions_previous(self):
        rd = self.repo / "openspec" / "changes" / "add-thing" / "codex-review"
        rd.mkdir()
        (rd / "round-1.json").write_text(json.dumps(VALID))
        code, out, _ = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["round"], 2)
        call = json.loads((self.tmp / "codex-call.json").read_text())
        self.assertIn("Previous rounds", call["prompt"])
        self.assertIn("codex-review.md", call["prompt"])

    def test_malformed_answer_not_saved(self):
        for mode in ("bad", "missing"):
            with self.subTest(mode=mode):
                code, out, _ = self.run_review(FAKE_CODEX_MODE=mode)
                self.assertEqual(code, 3)
                rd = self.repo / "openspec" / "changes" / "add-thing" / "codex-review"
                self.assertEqual(sorted(p.name for p in rd.iterdir()), ["failures.jsonl"])

    def test_failed_attempts_are_limited(self):
        for _ in range(2):
            code, _, _ = self.run_review(FAKE_CODEX_MODE="bad")
            self.assertEqual(code, 3)
        code, out = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("失敗", out["message"])

    def test_timeout_kills_and_fails(self):
        code, out, _ = self.run_review(FAKE_CODEX_MODE="sleep", timeout="2")
        self.assertEqual(code, 3)
        self.assertIn("上限", out["message"])

    def test_run_refuses_foreign_worktree(self):
        code, _ = self.cli("run", str(self.repo), "add-thing", "--worktree", str(self.repo), "--base", "HEAD")
        self.assertEqual(code, 2)


REAL_CODEX = shutil.which("codex")


@unittest.skipUnless(REAL_CODEX, "real codex CLI not installed")
class RealSandbox(Base):
    """The read restriction, checked with the real `codex sandbox` (no model, no network)."""

    def test_original_repo_unreadable_snapshot_usable(self):
        code, out = self.prepare()
        self.assertEqual(code, 0, out)
        wt = Path(out["worktree"])
        perms = cr.permission_args(self.repo.resolve(), wt.resolve())
        probe = (
            "import pathlib, subprocess, sys\n"
            "try:\n    pathlib.Path(sys.argv[1]).read_text(); print('ORIGINAL READABLE')\n"
            "except PermissionError:\n    print('original denied')\n"
            "print(subprocess.run(['git', 'diff', '--stat', sys.argv[2], 'HEAD'], capture_output=True, text=True).stdout)\n"
            "pathlib.Path('probe.txt').write_text('ok'); print('snapshot writable')\n"
        )
        r = subprocess.run(  # noqa: S603
            [REAL_CODEX, "sandbox", "-P", cr.PROFILE, *perms, "-C", str(wt), "--",
             sys.executable, "-c", probe, str(self.repo / "app.py"), out["base"]],
            capture_output=True, text=True, check=False, timeout=60,
        )
        self.assertIn("original denied", r.stdout, r.stdout + r.stderr)
        self.assertIn("app.py", r.stdout)
        self.assertIn("snapshot writable", r.stdout)


class Cleanup(Base):
    def test_cleanup_removes_worktree(self):
        code, out = self.prepare()
        wt = out["worktree"]
        self.assertEqual(self.cli("cleanup", "--worktree", wt)[0], 0)
        self.worktrees.remove(wt)
        self.assertFalse(Path(wt).exists())
        self.assertFalse(Path(wt).parent.exists())

    def test_cleanup_refuses_other_paths(self):
        code, _ = self.cli("cleanup", "--worktree", str(self.repo))
        self.assertEqual(code, 2)
        self.assertTrue(self.repo.is_dir())


class Schema(unittest.TestCase):
    def test_strict_shape(self):
        def walk(s, path="$"):
            if s.get("type") == "object":
                self.assertIs(s.get("additionalProperties"), False, path)
                self.assertEqual(set(s["required"]), set(s["properties"]), path)
                for k, v in s["properties"].items():
                    walk(v, f"{path}.{k}")
            if "items" in s:
                walk(s["items"], f"{path}[]")

        walk(json.loads(cr.SCHEMA.read_text()))

    def test_validator(self):
        self.assertEqual(cr.schema_errors(VALID, json.loads(cr.SCHEMA.read_text())), [])
        bad = json.loads(json.dumps(VALID))
        bad["findings"][0]["severity"] = "blocker"
        bad["findings"][0]["extra"] = 1
        errs = cr.schema_errors(bad, json.loads(cr.SCHEMA.read_text()))
        self.assertTrue(any("blocker" in e for e in errs))
        self.assertTrue(any("unexpected extra" in e for e in errs))

    def test_prompt_placeholders(self):
        p = cr.build_prompt("add-thing", "abc123", 1, 2)
        for s in ("add-thing", "openspec/changes/add-thing", "abc123", "round 1 of at most 2"):
            self.assertIn(s, p)
        self.assertNotIn("{", p.split("## What to look for")[0].replace("{change}", ""))


SPEC_VALID = {
    "verdict": "revise",
    "summary": "read the plan",
    "files_read": ["openspec/changes/add-thing/proposal.md"],
    "findings": [
        {
            "id": "S1", "direction": "missing", "category": "missing-scenario", "severity": "major",
            "artifact": "specs", "location": "spec.md / Requirement: X", "quote": "the system SHALL x",
            "why_link": "users lose data", "claim": "no scenario for empty input", "suggestion": "add one",
            "confidence": "high",
        },
        {
            "id": "S2", "direction": "over-scope", "category": "unjustified", "severity": "minor",
            "artifact": "design", "location": "design.md / D3", "quote": "support 600 nested lists",
            "why_link": None, "claim": "no Why for this", "suggestion": "drop it", "confidence": "medium",
        },
    ],
}


class SpecPhase(Base):
    def spec_prepare(self, *extra, **env):
        code, out = self.cli("prepare", str(self.repo), "add-thing", "--phase", "spec", *extra, **env)
        if code == 0:
            self.worktrees.append(out["worktree"])
        return code, out

    def spec_run(self, *extra, **env):
        code, out = self.spec_prepare(*extra)
        self.assertEqual(code, 0, out)
        env.setdefault("FAKE_CODEX_ANSWER", json.dumps(SPEC_VALID))
        r = self.cli("run", str(self.repo), "add-thing", "--worktree", out["worktree"], "--phase", "spec", *extra, **env)
        return (*r, out)

    def test_valid_spec_answer_saved_read_only(self):
        code, out, prep = self.spec_run()
        self.assertEqual(code, 0, out)
        self.assertIsNone(prep["base"])
        self.assertEqual(out["phase"], "spec")
        self.assertEqual(out["verdict"], "revise")
        self.assertEqual(out["directions"], {"missing": 1, "over-scope": 1})
        self.assertEqual(Path(out["saved"]).name, "spec-round-1.json")
        call = json.loads((self.tmp / "codex-call.json").read_text())
        args = call["args"]
        self.assertEqual(args[:3], ["exec", "--sandbox", "read-only"])
        self.assertIn(str(cr.PHASES["spec"].schema), args)
        self.assertIn('permissions.openspec_review.extends=":read-only"', args)
        self.assertIn("Do not run tests", call["prompt"])
        self.assertIn("openspec/changes/add-thing/", call["prompt"])

    def test_empty_diff_is_fine_for_spec(self):
        sh("git", "add", "-A", cwd=self.repo)
        sh("git", "commit", "-q", "-m", "all", cwd=self.repo)
        code, out = self.spec_prepare("--base", "HEAD")
        self.assertEqual(code, 0, out)

    def test_second_spec_round_refused_by_default(self):
        code, out, _ = self.spec_run()
        self.assertEqual(code, 0, out)
        code, out = self.spec_prepare()
        self.assertEqual(code, 2)
        self.assertIn("仕様の検証は 1 回まで", out["message"])
        code, out = self.spec_prepare("--max-rounds", "2")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["round"], 2)

    def test_code_review_counts_separately(self):
        code, out, _ = self.spec_run()
        self.assertEqual(code, 0, out)
        code, out = self.prepare()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["round"], 1)

    def test_quote_required(self):
        bad = json.loads(json.dumps(SPEC_VALID))
        bad["findings"][0]["quote"] = "  "
        code, out, _ = self.spec_run(FAKE_CODEX_ANSWER=json.dumps(bad))
        self.assertEqual(code, 3)
        self.assertIn("quote", out["message"])
        rdir = self.repo / "openspec/changes/add-thing/codex-review"
        self.assertFalse(list(rdir.glob("spec-round-*.json")))
        self.assertTrue((rdir / "spec-failures.jsonl").is_file())
        self.assertFalse((rdir / "failures.jsonl").exists())

    def test_code_answer_shape_rejected_for_spec(self):
        code, out, _ = self.spec_run(FAKE_CODEX_ANSWER=json.dumps(VALID))
        self.assertEqual(code, 3)

    def test_validate_gate_applies(self):
        code, out = self.spec_prepare(FAKE_OPENSPEC_FAIL="1")
        self.assertEqual(code, 2)

    def test_code_run_still_requires_base(self):
        code, out = self.prepare()
        self.assertEqual(code, 0, out)
        code, out = self.cli("run", str(self.repo), "add-thing", "--worktree", out["worktree"])
        self.assertEqual(code, 2)
        self.assertIn("--base", out["message"])


class SpecSchema(unittest.TestCase):
    def test_strict_shape_and_validator(self):
        schema = json.loads(cr.PHASES["spec"].schema.read_text())
        self.assertEqual(cr.schema_errors(SPEC_VALID, schema), [])
        bad = json.loads(json.dumps(SPEC_VALID))
        bad["findings"][0]["direction"] = "sideways"
        del bad["findings"][1]["quote"]
        errs = cr.schema_errors(bad, schema)
        self.assertTrue(any("sideways" in e for e in errs))
        self.assertTrue(any("missing quote" in e for e in errs))

    def test_every_object_strict(self):
        def walk(s, path="$"):
            if s.get("type") == "object":
                self.assertIs(s.get("additionalProperties"), False, path)
                self.assertEqual(set(s["required"]), set(s["properties"]), path)
                for k, v in s["properties"].items():
                    walk(v, f"{path}.{k}")
            if "items" in s:
                walk(s["items"], f"{path}[]")

        walk(json.loads(cr.PHASES["spec"].schema.read_text()))

    def test_spec_prompt_placeholders(self):
        p = cr.build_prompt("add-thing", None, 1, 1, cr.PHASES["spec"])
        for s in ("add-thing", "openspec/changes/add-thing/", "round 1 of at most 1", "over-scope", "why_link"):
            self.assertIn(s, p)
        self.assertNotIn("Previous spec reviews", p)
        self.assertIn("Previous spec reviews", cr.build_prompt("add-thing", None, 2, 2, cr.PHASES["spec"]))


if __name__ == "__main__":
    unittest.main()


class Printable(unittest.TestCase):
    def test_strips_c0_c1_and_escape_sequences(self):
        raw = "a\x1b]0;t\x07b\x1b[31mc\u009b31md\u0085e\x7ff\tg\r\n".encode()
        self.assertEqual(cr._printable(raw), b"abc31mdef\tg\n")
        self.assertEqual(cr._printable("日本語\n".encode()), "日本語\n".encode())
        self.assertEqual(cr._printable(b"\xc2\x9b2J bad\xff"), "2J bad\ufffd".encode())


class Visibility(Base):
    """Progress on stderr and in the log, result.json, snapshot origin, stop signals."""

    def raw_run(self, prep, *extra, **env):
        args = [sys.executable, str(SCRIPT), "run", str(self.repo), "add-thing", "--worktree", prep["worktree"], *extra]
        return subprocess.run(args, env={**self.env, **env}, capture_output=True, text=True, check=False)  # noqa: S603

    def prepared(self):
        code, prep = self.prepare()
        self.assertEqual(code, 0, prep)
        return prep

    def result_file(self, prep):
        return json.loads((Path(prep["worktree"]).parent / "result.json").read_text())

    def test_progress_on_stderr_and_log_last_stdout_line_is_json(self):
        prep = self.prepared()
        r = self.raw_run(prep, "--base", prep["base"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("fake codex is reading files", r.stderr)
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)
        out = json.loads(r.stdout)
        self.assertIn("fake codex is reading files", Path(out["log"]).read_text())
        self.assertEqual(self.result_file(prep), out)
        self.assertNotIn("\x1b", r.stderr)
        self.assertIn("red done", r.stderr)
        self.assertIn("\x1b]0;evil-title", Path(out["log"]).read_text())

    def test_planted_symlink_result_is_replaced_not_followed(self):
        prep = self.prepared()
        victim = self.tmp / "victim.txt"
        victim.write_text("keep me")
        link = Path(prep["worktree"]).parent / "result.json"
        link.symlink_to(victim)
        r = self.raw_run(prep, "--base", prep["base"])
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(victim.read_text(), "keep me")
        self.assertFalse(link.is_symlink())
        self.assertEqual(self.result_file(prep), json.loads(r.stdout))

    def test_result_file_on_failure_and_refusal(self):
        prep = self.prepared()
        r = self.raw_run(prep, "--base", prep["base"], FAKE_CODEX_MODE="bad")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.result_file(prep), json.loads(r.stdout))
        self.assertEqual(self.result_file(prep)["error"], "codex_failed")
        r = self.raw_run(prep, "--phase", "spec")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.result_file(prep)["error"], "refused")

    def test_result_file_removed_by_cleanup(self):
        prep = self.prepared()
        self.raw_run(prep, "--base", prep["base"])
        parent = Path(prep["worktree"]).parent
        self.assertTrue((parent / "result.json").is_file())
        self.cli("cleanup", "--worktree", prep["worktree"])
        self.assertFalse(parent.exists())

    def test_snapshot_for_another_phase_or_round_refused(self):
        prep = self.prepared()
        r = self.raw_run(prep, "--phase", "spec")
        self.assertEqual(r.returncode, 2)
        self.assertIn("prepare した写しではありません", json.loads(r.stdout)["message"])
        origin = Path(prep["worktree"]).parent / "origin.json"
        o = json.loads(origin.read_text())
        self.assertEqual(o, {"repo": str(self.repo.resolve()), "change": "add-thing", "phase": "code", "round": 1})
        origin.write_text(json.dumps({**o, "round": 2}))
        r = self.raw_run(prep, "--base", prep["base"])
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.tmp / "codex-call.json").exists())
        origin.unlink()
        r = self.raw_run(prep, "--base", prep["base"])
        self.assertEqual(r.returncode, 2)

    def test_sigterm_kills_codex_and_counts_failure(self):
        prep = self.prepared()
        args = [sys.executable, str(SCRIPT), "run", str(self.repo), "add-thing", "--worktree", prep["worktree"],
                "--base", prep["base"]]
        proc = subprocess.Popen(  # noqa: S603
            args, env={**self.env, "FAKE_CODEX_MODE": "sleep"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        record = self.tmp / "codex-call.json"
        deadline = time.monotonic() + 15
        while not record.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        time.sleep(0.3)
        pid = json.loads(record.read_text())["pid"]
        proc.send_signal(signal.SIGTERM)
        stdout, _ = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 3)
        out = json.loads(stdout.strip().splitlines()[-1])
        self.assertIn("止められた", out["message"])
        self.assertEqual(self.result_file(prep), out)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        fails = self.repo / "openspec/changes/add-thing/codex-review/failures.jsonl"
        self.assertEqual(len(fails.read_text().splitlines()), 1)

    def test_spec_verdict_recomputed_from_findings(self):
        code, prep = self.cli("prepare", str(self.repo), "add-thing", "--phase", "spec")
        self.assertEqual(code, 0, prep)
        self.worktrees.append(prep["worktree"])
        lying = {**SPEC_VALID, "verdict": "ready"}
        r = self.raw_run(prep, "--phase", "spec", FAKE_CODEX_ANSWER=json.dumps(lying))
        self.assertEqual(r.returncode, 0, r.stdout)
        out = json.loads(r.stdout)
        self.assertEqual(out["verdict"], "revise")
        self.assertEqual(out["codex_verdict"], "ready")
        self.assertEqual(json.loads(Path(out["saved"]).read_text())["verdict"], "ready")


OSC_7501 = re.compile(rb"\x1b\]7501;([^\x07]*)\x07")


class AgentStatus(Base):
    """OSC 7501 status reports to herder: only in a herder terminal, never changes other output."""

    def prepared(self, *extra):
        code, prep = self.cli("prepare", str(self.repo), "add-thing", *extra)
        self.assertEqual(code, 0, prep)
        self.worktrees.append(prep["worktree"])
        return prep

    def run_args(self, prep, *extra):
        return [sys.executable, str(SCRIPT), "run", str(self.repo), "add-thing", "--worktree", prep["worktree"], *extra]

    def on_pty(self, args, env, during=None):
        """Run with stderr on a pseudo terminal; return (exit code, stdout, raw terminal bytes)."""
        master, slave = pty.openpty()
        proc = subprocess.Popen(  # noqa: S603
            args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=slave
        )
        os.close(slave)
        chunks = []

        def read():
            while True:
                try:
                    b = os.read(master, 4096)
                except OSError:
                    return
                if not b:
                    return
                chunks.append(b)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        if during:
            during(proc)
        stdout, _ = proc.communicate(timeout=60)
        reader.join(timeout=5)
        os.close(master)
        return proc.returncode, stdout, b"".join(chunks)

    def herder_env(self, **extra):
        return {**self.env, "HC_TERMINAL_ID": "t-test", **extra}

    def assert_working_before_codex(self, raw):
        """working is on the terminal before Codex's first line (review round 2 F3)."""
        self.assertLess(raw.index(b"\x1b]7501;state=working"), raw.index(b"fake codex is reading files"))

    def reports(self, raw):
        return [m.decode() for m in OSC_7501.findall(raw)]

    def test_success_reports_working_then_done(self):
        prep = self.prepared()
        code, stdout, raw = self.on_pty(self.run_args(prep, "--base", prep["base"]), self.herder_env())
        self.assertEqual(code, 0, stdout)
        self.assertEqual(self.reports(raw), ["state=working:app=codex", "state=done:app=codex"])
        self.assert_working_before_codex(raw)
        out = json.loads(stdout)
        self.assertEqual(json.loads((Path(prep["worktree"]).parent / "result.json").read_text()), out)
        self.assertNotIn(b"7501", stdout)
        self.assertNotIn("7501;state=working", Path(out["log"]).read_text())

    def test_codex_output_cannot_set_status(self):
        prep = self.prepared()
        code, stdout, raw = self.on_pty(self.run_args(prep, "--base", prep["base"]), self.herder_env())
        self.assertEqual(code, 0, stdout)
        self.assertNotIn(b"app=evil", raw)
        self.assertIn(b"planted status", raw)
        self.assertIn("state=done:app=evil", Path(json.loads(stdout)["log"]).read_text())

    def test_failure_reports_error(self):
        prep = self.prepared()
        code, _, raw = self.on_pty(self.run_args(prep, "--base", prep["base"]), self.herder_env(FAKE_CODEX_MODE="bad"))
        self.assertEqual(code, 3)
        self.assertEqual(self.reports(raw), ["state=working:app=codex", "state=error:app=codex"])

    def test_timeout_reports_error(self):
        prep = self.prepared()
        args = self.run_args(prep, "--base", prep["base"], "--timeout", "2")
        code, _, raw = self.on_pty(args, self.herder_env(FAKE_CODEX_MODE="sleep"))
        self.assertEqual(code, 3)
        self.assertEqual(self.reports(raw), ["state=working:app=codex", "state=error:app=codex"])

    def test_sigterm_reports_error(self):
        prep = self.prepared()
        record = self.tmp / "codex-call.json"

        def stop(proc):
            deadline = time.monotonic() + 15
            while not record.exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            time.sleep(0.3)
            proc.send_signal(signal.SIGTERM)

        args = self.run_args(prep, "--base", prep["base"])
        code, _, raw = self.on_pty(args, self.herder_env(FAKE_CODEX_MODE="sleep"), during=stop)
        self.assertEqual(code, 3)
        self.assertEqual(self.reports(raw), ["state=working:app=codex", "state=error:app=codex"])

    def test_spec_review_reports_working_then_done(self):
        prep = self.prepared("--phase", "spec")
        args = self.run_args(prep, "--phase", "spec")
        code, stdout, raw = self.on_pty(args, self.herder_env(FAKE_CODEX_ANSWER=json.dumps(SPEC_VALID)))
        self.assertEqual(code, 0, stdout)
        self.assertEqual(json.loads(stdout)["phase"], "spec")
        self.assertEqual(self.reports(raw), ["state=working:app=codex", "state=done:app=codex"])
        self.assert_working_before_codex(raw)

    def slow_parse_args(self, prep):
        """run, but with the answer check paused so the run can be stopped after Codex has answered."""
        wrapper = self.tmp / "slow_parse.py"
        wrapper.write_text(
            "import sys, time\n"
            f"sys.path.insert(0, {str(SCRIPT.parent)!r})\n"
            "import codex_review as c\n"
            "def slow(*args):\n"
            "    print('parsing', file=sys.stderr, flush=True)\n"
            "    time.sleep(30)\n"
            "c.parse_answer = slow\n"
            "sys.exit(c.main())\n"
        )
        args = self.run_args(prep, "--base", prep["base"])
        args[1] = str(wrapper)
        return args

    def test_stop_while_recording_reports_error_and_counts_failure(self):
        """Codex has answered and the run is stopped before the answer is saved (review round 1 F1)."""
        prep = self.prepared()
        rdir = self.repo / "openspec/changes/add-thing/codex-review"
        record = self.tmp / "codex-call.json"

        def stop(proc):
            deadline = time.monotonic() + 15
            while not record.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(1.5)
            proc.send_signal(signal.SIGTERM)

        code, stdout, raw = self.on_pty(self.slow_parse_args(prep), self.herder_env(), during=stop)
        self.assertIn(b"parsing", raw)
        self.assertEqual(code, 3, stdout)
        self.assertEqual(self.reports(raw), ["state=working:app=codex", "state=error:app=codex"])
        out = json.loads(stdout)
        self.assertIn("止められた", out["message"])
        self.assertEqual(json.loads((Path(prep["worktree"]).parent / "result.json").read_text()), out)
        self.assertEqual(sorted(p.name for p in rdir.iterdir()), ["failures.jsonl"])
        self.assertEqual(len((rdir / "failures.jsonl").read_text().splitlines()), 1)

    def test_stopped_run_keeps_another_runs_answer(self):
        """A stopped run must not remove the answer a concurrent run saved (review round 2 F1)."""
        first, second = self.prepared(), self.prepared()
        saved = self.repo / "openspec/changes/add-thing/codex-review/round-1.json"
        proc = subprocess.Popen(  # noqa: S603
            self.slow_parse_args(first), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        try:
            for line in iter(proc.stderr.readline, b""):
                if b"parsing" in line:
                    break
            else:
                self.fail("the first run never reached the answer check")
            code, out = self.cli("run", str(self.repo), "add-thing", "--worktree", second["worktree"],
                                 "--base", second["base"])
            self.assertEqual(code, 0, out)
            self.assertTrue(saved.is_file())
        finally:
            proc.terminate()
            proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(json.loads(saved.read_text()), VALID)

    def test_stop_after_codex_exits_counts_failure(self):
        """Codex exited but a process it started holds the output open (review round 2 F2)."""
        prep = self.prepared()
        (self.bin / "codex").write_text(FAKE_CODEX + '\nimport subprocess\nsubprocess.Popen(["sleep", "20"])\n')
        record = self.tmp / "codex-call.json"

        def stop(proc):
            deadline = time.monotonic() + 15
            while not record.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(1.5)
            proc.send_signal(signal.SIGTERM)

        code, stdout, raw = self.on_pty(self.run_args(prep, "--base", prep["base"]), self.herder_env(), during=stop)
        self.assertEqual(code, 3, stdout)
        self.assertEqual(self.reports(raw), ["state=working:app=codex", "state=error:app=codex"])
        fails = self.repo / "openspec/changes/add-thing/codex-review/failures.jsonl"
        self.assertEqual(len(fails.read_text().splitlines()), 1)
        self.assertFalse((self.repo / "openspec/changes/add-thing/codex-review/round-1.json").exists())

    def test_refusal_reports_error_without_working(self):
        prep = self.prepared()
        code, stdout, raw = self.on_pty(self.run_args(prep, "--phase", "spec"), self.herder_env())
        self.assertEqual(code, 2, stdout)
        self.assertEqual(self.reports(raw), ["state=error:app=codex"])
        self.assertFalse((self.tmp / "codex-call.json").exists())

    def test_no_report_without_hc_terminal_id(self):
        prep = self.prepared()
        code, stdout, raw = self.on_pty(self.run_args(prep, "--base", prep["base"]), self.env)
        self.assertEqual(code, 0, stdout)
        self.assertNotIn(b"7501", raw)
        self.assertIn(b"fake codex is reading files", raw)

    def test_output_unchanged_when_stderr_is_not_a_terminal(self):
        def run(env):
            prep = self.prepared()
            r = subprocess.run(  # noqa: S603
                self.run_args(prep, "--base", prep["base"]), env=env, capture_output=True, check=False
            )
            self.assertEqual(r.returncode, 0, r.stdout)
            out = json.loads(r.stdout)
            result = (Path(prep["worktree"]).parent / "result.json").read_bytes()
            log = Path(out["log"]).read_bytes()
            # paths differ between the two snapshots; everything else must be byte-for-byte equal
            norm = lambda b: b.replace(str(Path(prep["worktree"]).parent).encode(), b"<WT>")  # noqa: E731
            self.cli("cleanup", "--worktree", prep["worktree"])
            self.worktrees.remove(prep["worktree"])
            shutil.rmtree(self.repo / "openspec/changes/add-thing/codex-review", ignore_errors=True)
            return norm(r.stdout), r.stderr, norm(result), log

        plain = run(self.env)
        in_herder = run(self.herder_env())
        self.assertEqual(plain, in_herder)
        self.assertNotIn(b"7501;state=working", b"".join(in_herder))
