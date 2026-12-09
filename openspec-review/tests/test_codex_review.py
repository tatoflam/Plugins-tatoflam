"""Tests for scripts/codex_review.py with fake `codex` and `openspec` on PATH.

Run: python3 -m unittest discover -s openspec-review/tests
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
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
            json.dump({"args": args, "cwd": os.getcwd(), "prompt": prompt,
                       "files": sorted(os.listdir("."))}, f)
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
        self.assertIn("codex login", out["message"])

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
        diff = sh("git", "diff", "--name-only", f"{out['base']}..HEAD", cwd=wt).split()
        self.assertEqual(sorted(diff), ["app.py", "new_module.py"])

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
                self.assertFalse((self.repo / "openspec" / "changes" / "add-thing" / "codex-review").exists())

    def test_timeout_kills_and_fails(self):
        code, out, _ = self.run_review(FAKE_CODEX_MODE="sleep", timeout="2")
        self.assertEqual(code, 3)
        self.assertIn("上限", out["message"])

    def test_run_refuses_foreign_worktree(self):
        code, _ = self.cli("run", str(self.repo), "add-thing", "--worktree", str(self.repo), "--base", "HEAD")
        self.assertEqual(code, 2)


class Cleanup(Base):
    def test_cleanup_removes_worktree(self):
        code, out = self.prepare()
        wt = out["worktree"]
        self.assertEqual(self.cli("cleanup", "--worktree", wt)[0], 0)
        self.worktrees.remove(wt)
        self.assertFalse(Path(wt).exists())
        listed = sh("git", "worktree", "list", cwd=self.repo)
        self.assertNotIn(os.path.basename(os.path.dirname(wt)), listed)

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


if __name__ == "__main__":
    unittest.main()
