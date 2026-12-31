#!/usr/bin/env python3
"""Tests for scripts/todo_apply.py (and the state marks in todo_parse.py)
with throw-away repos and a fake hc. Never touches the real repos.
    python3 claude-wiki/tests/test_todo_apply.py
"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
sys.path.insert(0, SCRIPTS)
import todo_apply as ta  # noqa: E402
import todo_parse as tp  # noqa: E402

WEEK = "20261228-0103.md"
TEXT = """# 古い見出し

## Weekly Plan

- 見出しA
  - 項目A1
    - ⭐️項目A2
  - 項目A3
- 見出しB
  - 項目B1(10/26済)
- 見出しC
  - 12/12土　催し
    - ⭐️準備
- 見出しB
  - 項目B2
- 見出しD
  - ⭐️項目D1

- 見出しE
  - ⭐️項目E1
    https://example.com/x#gid=0
  - 項目E2 (進行)
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.t = t = tempfile.mkdtemp(prefix="todo-apply-test")
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=f"{t}/gitconfig", GIT_CONFIG_NOSYSTEM="1",
                        TODO_APPLY_STATE_DIR=f"{t}/state", TODO_APPLY_CONF=f"{t}/conf", WIKI_STATE_DIR=f"{t}/wiki",
                        WIKI_PUSH_CONF=f"{t}/push.conf", WIKI_TODO_DIR=f"{t}/todo", WIKI_VAULT=f"{t}/v",
                        HC_BIN=f"{t}/hc", SENT=f"{t}/sent", TODO_APPLY_NOW="2026-12-29T07:20:00+09:00")
        self.w("gitconfig", "[user]\nname = t\nemail = t@example.com\n[init]\ndefaultBranch = main\n[uploadpack]\nallowFilter = true\n")
        self.w("conf", "push=on\n")
        self.w("push.conf", "vault_visibility=PRIVATE\n")
        self.w("hc", '#!/bin/bash\n[[ -e "$SENT.fail" ]] && exit 4\necho "$*" >> "$SENT"\n')
        os.chmod(f"{t}/hc", 0o755)
        self.w("sent", "")
        for r in ("todo", "v"):
            self.sh("git", "init", "-q", "--bare", f"{t}/{r}.git")
            self.sh("git", "clone", "-q", f"file://{t}/{r}.git", f"{t}/{r}")
        self.w(f"todo/{WEEK}", TEXT)
        self.w("todo/_projects.yml", "- todo: [\"a\"]\n")
        self.push("todo")
        self.w("v/01_inbox/to-bigchief/README.md", "r\n")
        self.w("v/01_inbox/to-muse/x.md", "x\n")
        self.w("v/big/other.md", "o\n")
        self.push("v")

    def w(self, path, text):
        p = f"{self.t}/{path}"
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def r(self, path):
        with open(f"{self.t}/{path}", encoding="utf-8") as f:
            return f.read()

    def sh(self, *a, ok=True):
        p = subprocess.run(a, env=self.env, capture_output=True, text=True)
        if ok and p.returncode:
            raise AssertionError(p.stderr)
        return p.stdout

    def push(self, r):
        self.sh("git", "-C", f"{self.t}/{r}", "add", "-A")
        self.sh("git", "-C", f"{self.t}/{r}", "commit", "-qm", "x")
        self.sh("git", "-C", f"{self.t}/{r}", "pull", "-q", "--rebase", ok=False)
        self.sh("git", "-C", f"{self.t}/{r}", "push", "-q", "origin", "main")

    def pull(self):
        for r in ("todo", "v"):
            self.sh("git", "-C", f"{self.t}/{r}", "pull", "-q", "--rebase", "origin", "main")

    def base(self, f=WEEK):
        return self.sh("git", "-C", f"{self.t}/todo", "rev-parse", f"HEAD:{f}").strip()

    def head(self, r="todo"):
        return self.sh("git", "-C", f"{self.t}/{r}.git", "rev-parse", "main").strip()

    def request(self, *ops, name="2026-12-29-muse-todo-am.md", raw=None, **over):
        for o in ops:
            o.setdefault("reply", {"text": "そうして", "at": "2026-12-29T07:12:00+09:00"})
        d = {"format": "todo-apply/1", "week_file": WEEK, "base": over.pop("base", None) or self.base(), "ops": list(ops)}
        d.update(over)
        self.w(f"v/01_inbox/to-bigchief/{name}", raw or f"# 依頼\n\n```json\n{json.dumps(d, ensure_ascii=False)}\n```\n")
        self.push("v")

    def run_(self, *args, rc=0, **env):
        p = subprocess.run([sys.executable, f"{SCRIPTS}/todo_apply.py", *args], env=dict(self.env, **env),
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, rc, p.stdout + p.stderr)
        self.pull()
        return p.stdout

    def reply(self, slot="am"):
        text = self.r(f"v/01_inbox/to-muse/2026-12-29-bigchief-todo-{slot}-done.md")
        return json.loads(text.split("```json\n")[1].split("\n```")[0]), text

    def sent(self):
        return self.r("sent").splitlines()


def st(path, state, **k):
    return {"op": "set_state", "path": path, "state": state, **k}


class Apply(Base):
    def test_all_applied(self):
        self.request(st(["見出しD", "項目D1"], "done", date="2026-12-28"),        # path without the star
                     st(["見出しC", "12/12土 催し"], "hold"),             # half-width space
                     st(["見出しE", "項目E2 (進行)"], "todo"),
                     {"op": "add", "parent": ["見出しA", "項目A3"], "text": "追加A"},
                     {"op": "add", "parent": [], "text": "見出しF"},
                     {"op": "add", "day": "2026-12-29", "list": "todo", "text": "電話"})
        self.run_()
        want = (TEXT.replace("  - ⭐️項目D1", "  - ⭐️項目D1 (12/28済)").replace("催し", "催し (保留)")
                .replace("項目E2 (進行)", "項目E2\n- 見出しF").replace("  - 項目A3", "  - 項目A3\n    - 追加A")
                + "\n## Daily Todo\n### 1229 Tue\n#### Todo\n- 電話\n")
        self.assertEqual(self.r(f"todo/{WEEK}"), want)
        d, _ = self.reply()
        self.assertEqual((d["status"], d["commit"]), ("applied", self.head()))
        log = self.sh("git", "-C", f"{self.t}/todo", "log", "-1", "--format=%B")
        self.assertIn("todo: 2026-12-29 朝の確認反映 (muse)", log)
        self.assertIn("そうして", log)
        self.assertTrue(os.path.exists(f"{self.t}/v/01_inbox/to-bigchief/done/2026-12-29-muse-todo-am.md"))
        self.assertFalse(os.path.exists(f"{self.t}/v/01_inbox/to-bigchief/2026-12-29-muse-todo-am.md"))
        self.assertTrue(os.path.exists(f"{self.t}/v/big/other.md"))
        self.assertEqual(self.sent(), [])
        self.assertIn(self.base(), self.r("v/01_inbox/to-muse/todo-snapshot.md"))

    def test_partial(self):
        self.request(st(["見出しB"], "deleted"), st(["見出しA"], "deleted"), st(["無い"], "done"),
                     st(["見出しE", "項目E1"], "deleted"))
        self.run_()
        d, _ = self.reply()
        self.assertEqual(d["status"], "partial")
        self.assertEqual([r.get("reason", "")[:5] for r in d["results"]], ["2 件に一", "子が 3 ", "一致する項", ""])
        self.assertEqual(d["results"][3]["deleted_lines"], ["  - ⭐️項目E1", "    https://example.com/x#gid=0"])
        self.assertEqual(self.r(f"todo/{WEEK}"), TEXT.replace("  - ⭐️項目E1\n    https://example.com/x#gid=0\n", ""))

    def test_delete_with_children_keeps_blank_line(self):
        self.request(st(["見出しD"], "deleted", with_children=True))
        self.run_()
        self.assertEqual(self.r(f"todo/{WEEK}"), TEXT.replace("- 見出しD\n  - ⭐️項目D1\n", ""))

    def test_nothing_applied_makes_no_commit(self):
        h = self.head()
        self.request(st(["無い"], "done"))
        self.run_()
        self.assertEqual((self.head(), self.reply()[0]["commit"]), (h, None))

    def test_conflict(self):
        base = self.base()
        self.w(f"todo/{WEEK}", TEXT.replace("お", "お") + "- tato が足した\n")
        self.push("todo")
        h = self.head()
        self.request(st(["見出しD", "項目D1"], "done"), base=base)
        self.run_()
        d, text = self.reply()
        self.assertEqual((d["status"], self.head()), ("conflict", h))
        self.assertIn("+- tato が足した", text)

    def test_proposal_only_change_is_no_conflict(self):
        base = self.base()
        self.w("todo/_proposals/20270104-0110.md", "# p\n")
        self.push("todo")
        self.request(st(["見出しD", "項目D1"], "done"), base=base)
        self.run_()
        self.assertEqual(self.reply()[0]["status"], "applied")
        self.assertIn("提案: 20270104-0110.md", self.r("v/01_inbox/to-muse/todo-snapshot.md"))

    def test_rejected(self):
        ok = st(["見出しD", "項目D1"], "done")
        bad = {
            "no reply": dict(ops=[ok, {**ok, "reply": None}]),
            "other file": dict(ops=[ok], week_file="_projects.yml"),
            "old week": dict(ops=[ok], week_file="20261019-1101.md"),
            "unknown op": dict(ops=[{**ok, "op": "rename"}]),
            "unknown key": dict(ops=[{**ok, "x": 1}]),
            "newline": dict(ops=[{"op": "add", "parent": [], "text": "a\n- b", "reply": ok.get("reply")}]),
            "long": dict(ops=[{"op": "add", "parent": [], "text": "a" * 301}]),
            "many": dict(ops=[ok] * 51),
            "path": dict(ops=[ok], week_file="../20261228-0103.md"),
        }
        h = self.head()
        rep = {"text": "はい", "at": "2026-12-29T07:12:00+09:00"}
        for what, over in bad.items():
            with self.subTest(what):
                d = {"format": "todo-apply/1", "week_file": WEEK, "base": "0" * 40, **over}
                d["ops"] = [{"reply": rep, **o} if o.get("reply", 1) else o for o in d["ops"]]
                if what == "newline":
                    d["ops"][0]["reply"] = rep
                with self.assertRaises(ta.Rejected):
                    ta.parse_request(f"```json\n{json.dumps(d)}\n```\n", dt.date(2026, 12, 29))
        self.request(raw='```json\n{"format": "todo-ap\n```\n')
        self.run_()
        self.run_()
        self.assertEqual((self.reply()[0]["status"], self.head()), ("rejected", h))
        self.assertEqual(len(self.sent()), 1)

    def test_other_name_is_left_alone(self):
        self.request(st(["見出しD", "項目D1"], "done"), name="2026-12-29-muse-todo-asa.md")
        h = self.head()
        self.run_()
        self.assertEqual(self.head(), h)
        self.assertTrue(os.path.exists(f"{self.t}/v/01_inbox/to-bigchief/2026-12-29-muse-todo-asa.md"))

    def test_died_after_todo_push(self):
        self.request(st(["見出しD", "項目D1"], "done"), {"op": "add", "parent": [], "text": "一度だけ"})
        req = self.r("v/01_inbox/to-bigchief/2026-12-29-muse-todo-am.md")
        self.run_()
        h = self.head()
        self.w("v/01_inbox/to-bigchief/2026-12-29-muse-todo-am.md", req)  # as if the reply had never been pushed
        self.sh("git", "-C", f"{self.t}/v", "rm", "-q", "01_inbox/to-muse/2026-12-29-bigchief-todo-am-done.md")
        self.push("v")
        self.run_()
        d, text = self.reply()
        self.assertEqual((self.head(), d["status"], d["commit"]), (h, "applied", h))
        self.assertIn("前の実行で反映済み", text)

    def test_someone_pushes_first(self):
        """tato pushes between our fetch and our push: retried, then a conflict."""
        self.request(st(["見出しD", "項目D1"], "done"))
        self.w("raced", "")
        self.w(f"todo/{WEEK}", TEXT + "- 割り込み\n")
        self.sh("git", "-C", f"{self.t}/todo", "add", "-A")
        self.sh("git", "-C", f"{self.t}/todo", "commit", "-qm", "race")
        real = self.sh("which", "git").strip()
        self.w("bin/git", f'#!/bin/bash\nif [[ "$*" == *"state/todo push"* && -e {self.t}/raced ]]; then rm {self.t}/raced; '
                          f'{real} -C {self.t}/todo push -q origin main; fi\nexec {real} "$@"\n')
        os.chmod(f"{self.t}/bin/git", 0o755)
        self.run_(PATH=f"{self.t}/bin:{os.environ['PATH']}")
        self.assertFalse(os.path.exists(f"{self.t}/raced"))
        self.assertEqual(self.reply()[0]["status"], "conflict")
        self.assertEqual(self.r(f"todo/{WEEK}"), TEXT + "- 割り込み\n")

    def test_order_am_pm(self):
        self.request(st(["見出しD", "項目D1"], "doing"), name="2026-12-29-muse-todo-pm.md")
        self.request(st(["見出しD", "項目D1"], "done"))
        self.run_()
        self.assertEqual((self.reply("am")[0]["status"], self.reply("pm")[0]["status"]), ("applied", "conflict"))


class CreateWeek(Base):
    NEW = "20270104-0110.md"
    NOW = "2027-01-03T19:30:00+09:00"

    def create(self, *ops, **k):
        self.request({"op": "create_week", "from": WEEK}, *ops, week_file=self.NEW, name="2027-01-03-muse-todo-pm.md", **k)

    def test_create(self):
        self.create(st(["見出しC", "12/12土　催し"], "deleted", with_children=True))
        self.run_(TODO_APPLY_NOW=self.NOW)
        want = (TEXT.replace("# 古い見出し", "# 20270104-0110").replace("- 見出しB\n  - 項目B1(10/26済)\n", "- 見出しB\n")
                .replace("  - 12/12土　催し\n    - ⭐️準備\n", ""))
        self.assertEqual(self.r(f"todo/{self.NEW}"), want)
        self.assertEqual(self.r(f"todo/{WEEK}"), TEXT)
        self.assertIn(f"## {self.NEW}", self.r("v/01_inbox/to-muse/todo-snapshot.md"))

    def test_exists(self):
        self.w(f"todo/{self.NEW}", "# tato\n")
        self.push("todo")
        self.create()
        self.run_(TODO_APPLY_NOW=self.NOW)
        self.assertEqual(self.r(f"todo/{self.NEW}"), "# tato\n")
        self.assertIn("**conflict**", self.r("v/01_inbox/to-muse/2027-01-03-bigchief-todo-pm-done.md"))


class Running(Base):
    def test_push_off_keeps_todo_untouched(self):
        for conf in ("push=off\n", None):
            os.remove(f"{self.t}/conf") if conf is None else self.w("conf", conf)
            if conf:
                self.request(st(["見出しD", "項目D1"], "done"))
            h = self.head()
            self.run_()
            self.run_()
            self.assertEqual(self.head(), h)
        self.assertTrue(os.path.exists(f"{self.t}/v/01_inbox/to-bigchief/2026-12-29-muse-todo-am.md"))
        self.assertEqual(len(self.sent()), 1)
        self.assertIn("**停止中**", self.r("v/01_inbox/to-muse/todo-snapshot.md"))
        p = subprocess.run(["git", "-C", f"{self.t}/state/todo", "push", "origin", "main"], env=self.env, capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        self.w("conf", "push=on\n")
        self.run_()
        self.assertEqual(self.reply()[0]["status"], "applied")

    def test_dry_run(self):
        self.request(st(["見出しD", "項目D1"], "done"))
        h, v = self.head(), self.head("v")
        self.assertIn("**applied**", self.run_("--dry-run"))
        self.assertEqual((self.head(), self.head("v"), self.sent()), (h, v, []))

    def test_weekly_running(self):
        self.request(st(["見出しD", "項目D1"], "done"))
        h = self.head()
        self.w("wiki/weekly.lock/pid", str(os.getpid()))
        for _ in range(4):
            self.run_()
        self.assertEqual((self.head(), self.sent()), (h, []))
        self.w("wiki/weekly.lock/pid", "999999")
        self.run_()
        self.assertEqual(self.reply()[0]["status"], "applied")

    def test_gitlab_down(self):
        self.request(st(["見出しD", "項目D1"], "done"))
        self.run_("--dry-run")
        snap = self.head("v")
        os.rename(f"{self.t}/todo.git", f"{self.t}/gone.git")
        for _ in range(5):
            p = subprocess.run([sys.executable, f"{SCRIPTS}/todo_apply.py"], env=self.env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
        self.assertEqual((len(self.sent()), self.head("v")), (1, snap))
        os.rename(f"{self.t}/gone.git", f"{self.t}/todo.git")
        self.run_()
        self.assertEqual(self.reply()[0]["status"], "applied")

    def test_notice_is_retried(self):
        self.w("sent.fail", "")
        self.request(raw="nothing\n")
        self.run_()
        os.remove(f"{self.t}/sent.fail")
        self.run_()
        self.run_()
        self.assertEqual(len(self.sent()), 1)

    def test_snapshot_times(self):
        snap = "v/01_inbox/to-muse/todo-snapshot.md"
        self.run_(TODO_APPLY_NOW="2026-12-29T00:10:00+09:00")
        a = self.r(snap)
        self.run_(TODO_APPLY_NOW="2026-12-29T06:44:00+09:00")
        self.assertEqual(self.r(snap), a)
        self.run_(TODO_APPLY_NOW="2026-12-29T06:46:00+09:00")
        b = self.r(snap)
        self.assertIn("updated_at: 2026-12-29T00:10", b)
        self.assertIn("checked_at: 2026-12-29T06:46", b)
        self.run_(TODO_APPLY_NOW="2026-12-29T18:44:00+09:00")
        self.assertEqual(self.r(snap), b)
        self.w(f"todo/{WEEK}", TEXT + "- 足した\n")
        self.push("todo")
        self.run_(TODO_APPLY_NOW="2026-12-29T12:00:00+09:00")
        self.assertIn("updated_at: 2026-12-29T12:00", self.r(snap))
        self.assertIn("- 足した", self.r(snap))

    def test_snapshot_without_current_week(self):
        self.sh("git", "-C", f"{self.t}/todo", "mv", WEEK, "20261019-1101.md")
        self.w("todo/_proposals/20261228-0103.md", "# 案\n")
        self.push("todo")
        self.run_()
        s = self.r("v/01_inbox/to-muse/todo-snapshot.md")
        for x in ("**無い**", "## 20261019-1101.md", "提案: 20261228-0103.md", self.base("20261019-1101.md")):
            self.assertIn(x, s)

    def test_public_vault_gets_nothing(self):
        self.request(st(["見出しD", "項目D1"], "done"))
        self.w("push.conf", "vault_visibility=PUBLIC\n")
        h, v = self.head(), self.head("v")
        self.run_()
        self.run_()
        self.assertEqual((self.head(), self.head("v"), len(self.sent())), (h, v, 1))

    def test_request_text_never_reaches_the_terminal(self):
        self.request(raw='```json\n{"EVIL\\nx": 1, "EVIL\\nx": 2}\n```\n')
        self.run_()
        self.assertEqual(len(self.sent()), 1)
        self.assertNotIn("EVIL", self.r("sent"))
        self.assertIn("EVIL", self.reply()[1])

    def test_symlinks_are_not_followed(self):
        self.w("victim", "keep\n")
        os.symlink(f"{self.t}/victim", f"{self.t}/v/01_inbox/to-muse/todo-snapshot.md")
        self.push("v")
        self.run_()
        self.assertEqual(self.r("victim"), "keep\n")
        os.symlink(self.t, f"{self.t}/state/v/link")
        ta_dir = f"{self.t}/state/v"
        with self.assertRaises(RuntimeError):
            ta.write(ta_dir, "link/victim", "x")
        self.assertEqual(self.r("victim"), "keep\n")


class Edit(unittest.TestCase):
    S = dt.date(2026, 12, 28)

    def add_day(self, text, day, lst, t="x"):
        o = {"op": "add", "day": dt.date.fromisoformat(day), "list": lst, "text": t, "reply": "r", "at": "a"}
        return ta.apply_ops(text, self.S, [o])[0]

    def test_days_in_order(self):
        x = "# w\n\n## Weekly Plan\n\n- a\n"
        x = self.add_day(x, "2027-01-02", "done")
        x = self.add_day(x, "2026-12-30", "done")
        x = self.add_day(x, "2026-12-30", "todo")
        x = self.add_day(x, "2027-01-03", "todo")
        self.assertEqual(x.split("## Daily Todo\n")[1], "### 1230 Wed\n#### Todo\n- x\n\n#### Done\n- x\n\n"
                         "### 0102 Sat\n#### Done\n- x\n\n### 0103 Sun\n#### Todo\n- x\n")
        self.assertEqual(self.add_day(x, "2027-01-03", "todo"), x)  # already there

    def test_template(self):
        x = "# w\n\n## Weekly Plan\n\n## Daily Todo\n### 1229 Mon\n#### ToDo\n- READ/WRITE\n\n#### Done\n\n## After\n- READ/WRITE"
        y = self.add_day(self.add_day(x, "2026-12-29", "todo"), "2026-12-29", "done")
        self.assertEqual(y, x.replace("- READ/WRITE\n\n", "- READ/WRITE\n- x\n\n").replace("#### Done\n", "#### Done\n- x\n"))

    def test_first_item_of_empty_plan(self):
        o = {"op": "add", "parent": [], "text": "x", "reply": "r", "at": "a"}
        self.assertEqual(ta.apply_ops("# w\n\n## Weekly Plan\n", self.S, [o])[0], "# w\n\n## Weekly Plan\n\n- x\n")


class Marks(unittest.TestCase):
    def test_states(self):
        for text, state in (("a(10/26済)", "done"), ("a (進行)", "doing"), ("a（保留）", "hold"), ("[x] a", "done"),
                            ("~~a~~", "done"), ("(Done)a", "done"), ("⭐️(done) a", "done"), ("a (Done)の件", "todo"), ("a (待ち)", "todo"), ("確認(4/6頃受付済)、次は4/20。", "todo"),
                            ("発注（受渡未済: 甲(1x1), 乙）", "todo")):
            self.assertEqual(tp.get_state(text), state, text)

    def test_mark_does_not_change_identity(self):
        for state in ("todo", "doing", "done", "hold"):
            t = tp.set_state_mark("⭐️項目G1 (進行)", state, dt.date(2026, 12, 29))
            self.assertEqual(tp.normalize(t), tp.normalize("⭐️項目G1"))
            self.assertEqual(tp.get_state(t), state)

    def test_leading_done_by_hand(self):
        self.assertEqual(tp.normalize("⭐️(Done)項目G1"), tp.normalize("⭐️項目G1"))
        self.assertEqual(tp.set_state_mark("⭐️(Done)項目G1", "todo"), "⭐️項目G1")
        text, dropped = ta.new_week("# w\n\n## Weekly Plan\n\n- G\n  - (Done)G1\n  - G2\n", dt.date(2026, 12, 14), "n")
        self.assertEqual((text, dropped), ("# n\n\n## Weekly Plan\n\n- G\n  - G2\n", ["  - (Done)G1"]))

    def test_age_and_morning(self):
        with tempfile.TemporaryDirectory() as d:
            for n, a in (("20261214-1220.md", "- 見出しG\n  - ⭐️項目G1\n    - 項目G2\n"), ("20261221-1227.md", "- 見出しG\n  - ⭐️項目G1\n    - 項目G2\n"),
                         (WEEK, "- 見出しG\n  - ⭐️項目G1 (進行)\n    - 項目G2\n  - 済んだ (12/29済)\n  - ⭐️止めた\n\n## Daily Todo\n### 1229 Tue\n"
                                "#### Todo\n- 電話\n- 出した (12/29済)\n#### Done\n- 予定外\n")):
                with open(f"{d}/{n}", "w", encoding="utf-8") as f:
                    f.write("# w\n\n## Weekly Plan\n\n" + a)
            out = json.loads(subprocess.run([sys.executable, f"{SCRIPTS}/todo_parse.py", "--todo-dir", d, "--date", "2026-12-29"],
                                            capture_output=True, text=True, check=True).stdout)
            age = {i["text"]: i["age_weeks"] for i in out["items"]}
            self.assertEqual(age, {"見出しG": 2, "⭐️項目G1 (進行)": 2, "項目G2": 2, "済んだ (12/29済)": 0, "⭐️止めた": 0})
            msg = subprocess.run([sys.executable, f"{SCRIPTS}/todo_today.py", "--todo-dir", d, "--date", "2026-12-29", "--text"],
                                 capture_output=True, text=True, check=True).stdout
            self.assertIn("■ 今日\n- 電話\n", msg)
            for x in ("済んだ", "出した", "予定外"):
                self.assertNotIn(x, msg)


if __name__ == "__main__":
    unittest.main()
