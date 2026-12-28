#!/usr/bin/env python3
"""Apply todo changes the user has confirmed to the week files.

Muse asks the user, then puts a request in the vault:
  01_inbox/to-bigchief/YYYY-MM-DD-muse-todo-{am,pm}[-rN].md
This script (launchd, every 5 minutes, through todo-apply.sh) applies it to
the todo repo, answers in 01_inbox/to-muse/, and keeps
01_inbox/to-muse/todo-snapshot.md up to date, because Muse cannot read the
todo repo. No LLM is involved.

  * Only ops that carry the user's own words are written. A request that does
    not have the exact form is refused as a whole.
  * If the week file changed since the snapshot the request was based on,
    nothing is written and the difference is returned. Never merges.
  * An op is applied only when its path matches exactly one item.
  * The request name goes into the commit (`Todo-Request:`), so a run that
    died between the two pushes does not apply it again.
  * Works in its own clones; the shared checkouts are never touched.

Pushing to the todo repo is OFF unless ~/.claude/wiki/config/todo-apply.conf
says `push=on`. While it is off, requests stay where they are, the snapshot
says so, and the push URL of the clone is disabled as well.

  todo_apply.py            one run
  todo_apply.py --dry-run  show what would happen; no commit, push or message

Request format and reasons: vault openspec change vault-todo-confirmed-apply.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import todo_parse as tp  # noqa: E402

HOME = os.path.expanduser("~")
env = os.environ.get
STATE = env("TODO_APPLY_STATE_DIR", f"{HOME}/.local/state/todo-apply")
CONF = env("TODO_APPLY_CONF", f"{HOME}/.claude/wiki/config/todo-apply.conf")
WIKI_STATE = env("WIKI_STATE_DIR", f"{HOME}/.claude/wiki/state")
PUSH_CONF = env("WIKI_PUSH_CONF", f"{HOME}/.claude/wiki/config/push.conf")
TODO_SRC = env("WIKI_TODO_DIR", f"{HOME}/repo/gitlab/tatoflam/todo")
VAULT_SRC = env("WIKI_VAULT", f"{HOME}/repo/github/tatoflam/v")
HC = env("HC_BIN", f"{HOME}/.local/bin/hc")
CHIEF = env("BIG_CHIEF_TERMINAL", "big-chief")

TODO = os.path.join(STATE, "todo")
VAULT = os.path.join(STATE, "v")
REQ_DIR = "01_inbox/to-bigchief"
DONE_DIR = "01_inbox/to-bigchief/done"
REPLY_DIR = "01_inbox/to-muse"
SNAPSHOT = f"{REPLY_DIR}/todo-snapshot.md"

FORMAT = "todo-apply/1"
REQ_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-muse-todo-(am|pm)(?:-r([1-9]\d?))?\.md$")
STATES = ("todo", "doing", "done", "hold", "deleted")
SLOTS = (dt.time(6, 45), dt.time(18, 45))  # shortly before the 07:00 / 19:00 talks
MAX_OPS, MAX_TEXT, MAX_PATH_TEXT = 50, 300, 2000
FAIL_LIMIT = 3
PLAN = "Weekly Plan"
DAILY = tp.DAILY_AREA
WD = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
JST = dt.timezone(dt.timedelta(hours=9))

DRY = False


class GitError(Exception):
    pass


class Rejected(Exception):
    pass


class OpError(Exception):
    pass


def now():
    fixed = env("TODO_APPLY_NOW")
    return dt.datetime.fromisoformat(fixed) if fixed else dt.datetime.now(JST).replace(microsecond=0)


def log(msg):
    print(f"{now().isoformat()}  {msg}", flush=True)


# ---------------------------------------------------------------- git

def git(repo, *args, ok=(0,), inp=None):
    cmd = ["git"] + (["-C", repo] if repo else []) + ["-c", "core.quotePath=false", "-c", "core.symlinks=false", *args]
    try:
        p = subprocess.run(cmd, input=inp, capture_output=True, text=True, encoding="utf-8", timeout=180)
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]}: timeout")
    if p.returncode not in ok:
        raise GitError(f"git {args[0]}: {(p.stderr or p.stdout).strip()[:400]}")
    return p.stdout


def sync(repo, src, sparse=()):
    """Bring our own clone to exactly origin/main (nobody else works in it)."""
    if not os.path.isdir(os.path.join(repo, ".git")):
        url = git(src, "remote", "get-url", "origin").strip()
        if sparse:
            git(None, "clone", "-q", "--filter=blob:none", "--no-checkout", url, repo)
            git(repo, "sparse-checkout", "set", *sparse)
        else:
            git(None, "clone", "-q", "--no-checkout", url, repo)
    git(repo, "fetch", "-q", "origin", "main")
    git(repo, "checkout", "-q", "-f", "-B", "main", "origin/main")
    git(repo, "reset", "-q", "--hard", "origin/main")
    git(repo, "clean", "-fdq")


def push(repo):
    """True = pushed, False = someone else pushed first."""
    p = subprocess.run(["git", "-C", repo, "push", "-q", "origin", "main:main"],
                       capture_output=True, text=True, timeout=180)
    if p.returncode == 0:
        return True
    if re.search(r"non-fast-forward|fetch first|\[rejected\]|cannot lock ref", p.stderr):
        return False
    raise GitError(f"git push: {p.stderr.strip()[:400]}")


def blob(repo, path):
    return git(repo, "rev-parse", "-q", "--verify", f"HEAD:{path}", ok=(0, 1)).strip()


def inside(repo, path):
    """Full path, refusing anything that leaves the clone through a link."""
    full = os.path.join(repo, path)
    if os.path.realpath(full) != os.path.join(os.path.realpath(repo), path):
        raise RuntimeError(f"not a plain path in the clone: {path}")
    return full


def read(repo, path):
    with open(inside(repo, path), encoding="utf-8", newline="") as f:
        return f.read()


def write(repo, path, text):
    full = inside(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="") as f:
        f.write(text)


# ---------------------------------------------------------------- request

def _no_dup(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise Rejected(f"キー {k[:40]!r} が 2 回ある")
        d[k] = v
    return d


def _text(v, what, limit):
    if not isinstance(v, str) or not v.strip():
        raise Rejected(f"{what} が空か、文字列でない")
    if len(v) > limit:
        raise Rejected(f"{what} が {limit} 字を超える")
    if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", v):
        raise Rejected(f"{what} に改行か制御文字がある")
    return v.strip()


def _path(v, what, empty_ok=False):
    if not isinstance(v, list) or (not v and not empty_ok):
        raise Rejected(f"{what} が文字列の並びでない")
    return [_text(t, what, MAX_PATH_TEXT) for t in v]


def _date(v, what):
    try:
        return dt.date.fromisoformat(v)
    except (TypeError, ValueError):
        raise Rejected(f"{what} が YYYY-MM-DD でない")


def week_of(name):
    m = tp.WEEK_RE.match(name) if isinstance(name, str) else None
    if not m:
        raise Rejected(f"週ファイルの名前でない: {name!r}")
    y, mo, d, emo, ed = map(int, m.groups())
    try:
        w = (dt.date(y, mo, d), dt.date(y + (emo < mo), emo, ed))
    except ValueError:
        raise Rejected(f"週ファイルの日付が正しくない: {name}")
    if not 0 <= (w[1] - w[0]).days <= 20:
        raise Rejected(f"週ファイルの期間が正しくない: {name}")
    return w


KEYS = {  # op → (required, optional)
    "set_state": ({"path", "state"}, {"with_children", "date"}),
    "add": ({"text"}, {"parent", "day", "list"}),
    "create_week": ({"from"}, set()),
}


def parse_request(text, req_date):
    """Return the checked request. Any doubt → Rejected (the whole file)."""
    blocks = re.findall(r"^```json[ \t]*\r?\n(.*?)^```[ \t]*\r?$", text, re.M | re.S)
    if len(blocks) != 1:
        raise Rejected(f"json のコードブロックが {len(blocks)} 個ある（1 個だけ置く）")
    try:
        req = json.loads(blocks[0], object_pairs_hook=_no_dup)
    except ValueError as e:
        raise Rejected(f"JSON が読めない: {e}")
    if not isinstance(req, dict) or set(req) != {"format", "week_file", "base", "ops"}:
        raise Rejected("キーは format / week_file / base / ops の 4 つ")
    if req["format"] != FORMAT:
        raise Rejected(f"format が {FORMAT} でない")
    start, end = week_of(req["week_file"])
    if end < req_date - dt.timedelta(days=1) or start > req_date + dt.timedelta(days=7):
        raise Rejected(f"{req['week_file']} は依頼日の前日から 7 日後までに重ならない")
    if not isinstance(req["base"], str) or not re.fullmatch(r"[0-9a-f]{40}", req["base"]):
        raise Rejected("base が写しの blob ハッシュ（40 桁）でない")
    ops = req["ops"]
    if not isinstance(ops, list) or not 1 <= len(ops) <= MAX_OPS:
        raise Rejected(f"ops は 1〜{MAX_OPS} 件")
    out = []
    for n, op in enumerate(ops, 1):
        at = f"ops[{n}]"
        if not isinstance(op, dict) or not isinstance(op.get("op"), str) or op["op"] not in KEYS:
            raise Rejected(f"{at}: op が {' / '.join(KEYS)} でない")
        reply = op.get("reply")
        if not isinstance(reply, dict) or set(reply) != {"text", "at"}:
            raise Rejected(f"{at}: 返答（reply の text と at）が無い")
        o = {"op": op["op"], "reply": _text(reply["text"], f"{at}.reply.text", MAX_PATH_TEXT)}
        try:
            replied = dt.datetime.fromisoformat(str(reply["at"]).replace("Z", "+00:00"))
            if replied.tzinfo is None:
                raise ValueError
        except ValueError:
            raise Rejected(f"{at}: reply.at が時差つきの日時でない")
        o["at"] = replied.astimezone(JST).isoformat()
        need, may = KEYS[op["op"]]
        keys = set(op) - {"op", "reply"}
        if need - keys or keys - need - may:
            raise Rejected(f"{at}: キーの過不足（足りない {sorted(need - keys)}、知らない {sorted(keys - need - may)}）")
        if op["op"] == "set_state":
            o["path"] = _path(op["path"], f"{at}.path")
            o["state"] = op["state"]
            if o["state"] not in STATES:
                raise Rejected(f"{at}: state が {' / '.join(STATES)} でない")
            o["with_children"] = op.get("with_children", False)
            if not isinstance(o["with_children"], bool):
                raise Rejected(f"{at}: with_children が true / false でない")
            o["date"] = _date(op["date"], f"{at}.date") if "date" in op else replied.astimezone(JST).date()
        elif op["op"] == "add":
            o["text"] = _text(op["text"], f"{at}.text", MAX_TEXT)
            if ("parent" in op) == ("day" in op) or ("day" in op) != ("list" in op):
                raise Rejected(f"{at}: parent か、day と list の組の、どちらか一方を書く")
            if "parent" in op:
                o["parent"] = _path(op["parent"], f"{at}.parent", empty_ok=True)
            else:
                o["day"] = _date(op["day"], f"{at}.day")
                if not start <= o["day"] <= end:
                    raise Rejected(f"{at}: day が {req['week_file']} の外")
                o["list"] = op["list"]
                if o["list"] not in ("todo", "done"):
                    raise Rejected(f"{at}: list が todo / done でない")
        else:
            if n != 1:
                raise Rejected(f"{at}: create_week は先頭に 1 つだけ")
            if week_of(op["from"])[0] >= start:
                raise Rejected(f"{at}: from が week_file より前の週でない")
            o["from"] = op["from"]
        out.append(o)
    req["ops"] = out
    req["start"] = start
    return req


# ---------------------------------------------------------------- editing
# A document is a list of lines ("...\n".split("\n"), so a final "" stays).

def items_of(lines, start):
    return tp.parse_lines(lines, start)


def subtree_end(lines, i):
    """Index after the item at line index i, its children and their
    continuation lines; blank lines at the end are not part of it."""
    ind = len(tp.BULLET_RE.match(lines[i]).group(1).expandtabs(2))
    j = last = i + 1
    while j < len(lines) and not lines[j].startswith("#"):
        m = tp.BULLET_RE.match(lines[j])
        if m and len(m.group(1).expandtabs(2)) <= ind:
            break
        j += 1
        if lines[j - 1].strip():
            last = j
    return last


def find(lines, start, path):
    key = tuple(tp.normalize(t) for t in path)
    hits = [i for i in items_of(lines, start) if i["area"] == PLAN and i["_key"] == key]
    if len(hits) != 1:
        raise OpError("一致する項目が無い" if not hits else f"{len(hits)} 件に一致")
    return hits[0]


def heading(lines, rx, lo=0, hi=None):
    for i in range(lo, len(lines) if hi is None else hi):
        if re.match(rx, lines[i], re.I):
            return i
    return None


def section_end(lines, i, level):
    """Index after the section of the heading at i, without trailing blanks."""
    j = i + 1
    while j < len(lines) and not re.match(r"#{1,%d}\s" % level, lines[j]):
        j += 1
    while j > i + 1 and not lines[j - 1].strip():
        j -= 1
    return j


def op_set_state(lines, start, o):
    it = find(lines, start, o["path"])
    i = it["line"] - 1
    end = subtree_end(lines, i)
    if o["state"] == "deleted":
        kids = [k for k in items_of(lines, start) if i + 1 < k["line"] <= end]
        if kids and not o["with_children"]:
            raise OpError(f"子が {len(kids)} 件ある（消すなら with_children: true）")
        return (i, end, [])
    old = lines[i]
    head = re.match(r"^\s*[-*+]\s+", old).group(0)
    if tp.get_state(it["text"]) == o["state"]:
        raise OpError("すでにその状態")
    return (i, i + 1, [head + tp.set_state_mark(it["text"], o["state"], o["date"])])


def op_add(lines, start, o):
    text = o["text"]
    if "day" in o:
        return op_add_day(lines, o)
    items = [i for i in items_of(lines, start) if i["area"] == PLAN]
    if o["parent"]:
        p = find(lines, start, o["parent"])
        i = p["line"] - 1
        at = subtree_end(lines, i)
        n = p["depth"] + 1
        kids = [k for k in items if i + 1 < k["line"] <= at and k["depth"] == n]
        lead = re.match(r"^\s*", lines[i]).group(0)
        indent = re.match(r"^\s*", lines[kids[0]["line"] - 1]).group(0) if kids else lead + "  "
    else:
        h = heading(lines, rf"##\s+{PLAN}\s*$")
        if h is None:
            raise OpError(f"## {PLAN} が無い")
        at, indent = section_end(lines, h, 2), ""
        kids = [k for k in items if k["depth"] == 0]
        if at == h + 1:
            return (at, at, ["", f"- {text}"])
    if any(k["_key"][-1] == tp.normalize(text) for k in kids):
        raise OpError("同じ項目がすでにある")
    return (at, at, [f"{indent}- {text}"])


def op_add_day(lines, o):
    """Add under `## Daily Todo` › `### MMDD Ddd` › `#### Todo|Done`,
    making whichever headings are missing."""
    day, sub, bullet = o["day"], o["list"].capitalize(), f"- {o['text']}"
    title = f"### {day:%m%d} {WD[day.weekday()]}"
    h = heading(lines, rf"##\s+{DAILY}\s*$")
    if h is None:
        after = heading(lines, r"##\s+After\s*$")
        at = after if after is not None else len(lines)
        while at > 0 and not lines[at - 1].strip():
            at -= 1
        return (at, at, ["", f"## {DAILY}", title, f"#### {sub}", bullet])
    end = section_end(lines, h, 2)
    d = heading(lines, rf"###\s+{day:%m%d}\b", h + 1, end)
    if d is None:
        at = end
        for i in range(h + 1, end):  # keep the days in order (also over new year)
            m = re.match(r"###\s+(\d{2})(\d{2})\b", lines[i])
            if not m:
                continue
            other = tp.resolve_md((int(m.group(1)), int(m.group(2))), day)
            if other and other > day:
                return (i, i, [title, f"#### {sub}", bullet, ""])
        lead = [""] if at > h + 1 else []
        return (at, at, lead + [title, f"#### {sub}", bullet])
    dend = section_end(lines, d, 3)
    s = heading(lines, rf"####\s+{sub}\s*$", d + 1, dend)
    if s is None:
        if sub == "Todo":
            done = heading(lines, r"####\s+Done\s*$", d + 1, dend)
            if done is not None:
                return (done, done, [f"#### {sub}", bullet, ""])
        return (dend, dend, [f"#### {sub}", bullet])
    send = section_end(lines, s, 4)
    have = [tp.BULLET_RE.match(x) for x in lines[s + 1:send]]
    if any(m and tp.normalize(m.group(2) or "") == tp.normalize(o["text"]) for m in have):
        raise OpError("同じ項目がすでにある")
    return (send, send, [bullet])


def new_week(src_text, src_start, stem):
    """Copy `## Weekly Plan`, leaving out items that are done together with
    everything below them."""
    lines = src_text.split("\n")
    h = heading(lines, rf"##\s+{PLAN}\s*$")
    if h is None:
        raise Rejected(f"from に ## {PLAN} が無い")
    items = [i for i in items_of(lines, src_start) if i["area"] == PLAN]
    drop, dropped = set(), []
    for it in items:
        i = it["line"] - 1
        if i in drop:
            continue
        end = subtree_end(lines, i)
        if all(k["done"] for k in items if i < k["line"] <= end):
            drop.update(range(i, end))
            dropped += lines[i:end]
    body = [x for i, x in enumerate(lines[h:section_end(lines, h, 2)], h) if i not in drop]
    return "\n".join([f"# {stem}", ""] + body + [""]), dropped


def splice(lines, cut):
    i, j, ins = cut
    new = lines[:i] + ins + lines[j:]
    # Independent check: outside one stretch of the expected size, nothing moved.
    pre = 0
    while pre < min(len(lines), len(new)) and lines[pre] == new[pre]:
        pre += 1
    suf = 0
    while suf < min(len(lines), len(new)) - pre and lines[-1 - suf] == new[-1 - suf]:
        suf += 1
    if pre + suf < len(lines) - (j - i) or len(new) != len(lines) - (j - i) + len(ins):
        raise RuntimeError("edit touched unrelated lines")
    return new


def apply_ops(text, start, ops):
    """Return (new text, results). A failed op leaves the text alone."""
    lines, results = text.split("\n"), []
    for o in ops:
        r = {"op": o["op"], "target": describe(o), "applied": True}
        try:
            cut = (op_set_state if o["op"] == "set_state" else op_add)(lines, start, o)
            if o["op"] == "set_state" and o["state"] == "deleted":
                r["deleted_lines"] = lines[cut[0]:cut[1]]
            lines = splice(lines, cut)
        except OpError as e:
            r["applied"], r["reason"] = False, str(e)
        r["reply"], r["at"] = o["reply"], o["at"]
        results.append(r)
    return "\n".join(lines), results


def describe(o):
    if o["op"] == "create_week":
        return f"{o['from']} から作成"
    if o["op"] == "set_state":
        return f"{tp.SEP.join(o['path'])} → {o['state']}"
    where = f"{o['day']} {o['list']}" if "day" in o else tp.SEP.join(o["parent"]) or PLAN
    return f"{where} に「{o['text']}」"


# ---------------------------------------------------------------- one request

def find_applied(name):
    """The commit that already applied this request, if any."""
    line = f"Todo-Request: {name}"
    for h in git(TODO, "log", "--format=%H", "-F", f"--grep={line}", "HEAD").split():
        body = git(TODO, "log", "-1", "--format=%B", h)
        if line in body.splitlines():
            return h, body
    return None


def commit_body(results):
    out = []
    for r in results:
        out.append(f"{'○' if r['applied'] else '×'} {r['target']}" + (f"（{r['reason']}）" if not r["applied"] else ""))
        out.append(f"  返答 {r['at']}「{r['reply']}」")
        out += [f"  消した行: {x}" for x in r.get("deleted_lines", [])]
    return "\n".join(out)


def process(name, text):
    """Apply one request. Returns the reply as a dict."""
    m = REQ_RE.match(name)
    day, slot = m.group(1), m.group(2)
    try:
        req = parse_request(text, _date(day, "依頼ファイルの日付"))
    except Rejected as e:
        return {"status": "rejected", "reason": str(e)}
    wf, base, ops = req["week_file"], req["base"], req["ops"]
    create = ops[0] if ops[0]["op"] == "create_week" else None
    src = create["from"] if create else wf

    for _ in range(3):
        sync(TODO, TODO_SRC)
        prev = find_applied(name)
        if prev:
            st = re.search(r"^Todo-Result: (\w+)$", prev[1], re.M)
            return {"status": st.group(1) if st else "applied", "commit": prev[0], "week_file": wf,
                    "note": "前の実行で反映済み。返事だけを書いた", "detail": prev[1]}
        cur = blob(TODO, src)
        if create and blob(TODO, wf):
            return {"status": "conflict", "week_file": wf, "reason": f"{wf} はすでにある"}
        if not cur:
            return {"status": "conflict", "week_file": wf, "reason": f"{src} が無い"}
        if cur != base:
            known = git(TODO, "cat-file", "-t", base, ok=(0, 1, 128)).strip() == "blob"
            return {"status": "conflict", "week_file": wf, "reason": f"写しの後に {src} が変わった",
                    "base": base, "current": cur,
                    "diff": git(TODO, "diff", base, cur) if known else "（base が todo の履歴に無い）"}
        results = []
        old = read(TODO, src)
        if create:
            try:
                old, dropped = new_week(old, week_of(src)[0], wf[:-3])
            except Rejected as e:
                return {"status": "rejected", "week_file": wf, "reason": str(e)}
            results.append({"op": "create_week", "target": describe(create), "applied": True,
                            "not_copied": dropped, "reply": create["reply"], "at": create["at"]})
        new, more = apply_ops(old, req["start"], ops[1:] if create else ops)
        results += more
        out = {"status": "applied" if all(r["applied"] for r in results) else "partial",
               "week_file": wf, "commit": None, "results": results}
        if not any(r["applied"] for r in results):
            return out
        write(TODO, wf, new)
        git(TODO, "add", "--", wf)
        changed = git(TODO, "diff", "--cached", "--name-only").split("\n")[:-1]
        if changed != [wf]:
            raise RuntimeError(f"unexpected files changed: {changed}")
        out["diff"] = git(TODO, "diff", "--cached", "--", wf) if not create else ""
        if DRY:
            return out
        msg = (f"todo: {day} {'朝' if slot == 'am' else '夜'}の確認反映 (muse)\n\n{commit_body(results)}\n\n"
               f"Todo-Result: {out['status']}\nTodo-Request: {name}\n")
        git(TODO, "commit", "-q", "--cleanup=verbatim", "-F", "-", inp=msg)
        if push(TODO):
            out["commit"] = git(TODO, "rev-parse", "HEAD").strip()
            return out
        log(f"{name}: todo was pushed by someone else, retrying")
    raise GitError("todo への push が 3 回続けて先を越された")


# ---------------------------------------------------------------- vault side

def fence(text, lang=""):
    n = max([2] + [len(x) for x in re.findall(r"`+", text)]) + 1
    return f"{'`' * n}{lang}\n{text}{'' if text.endswith(chr(10)) else chr(10)}{'`' * n}"


def reply_name(name):
    d, slot, r = REQ_RE.match(name).groups()
    return f"{REPLY_DIR}/{d}-bigchief-todo-{slot}{f'-r{r}' if r else ''}-done.md"


def render_reply(name, out):
    res = out.get("results", [])
    ng = [r for r in res if not r["applied"]]
    head = {
        "applied": "すべて反映した", "partial": f"{len(res) - len(ng)} 件を反映、{len(ng)} 件は反映しなかった",
        "conflict": "競合したので何も書いていない", "rejected": "形式が合わないので何も書いていない",
    }[out["status"]]
    if out.get("note"):
        head = out["note"]
    lines = [f"# todo の反映結果: {name}", "", f"**{out['status']}** — {head}（{now().isoformat()}、機械が書いた返事）"]
    if out.get("reason"):
        lines.append(f"- 理由: {out['reason']}")
    lines += [f"- 反映しなかった: {r['target']} — {r['reason']}" for r in ng]
    if out["status"] != "applied":
        lines.append("- 出し直すときは、最新の `todo-snapshot.md` の base で `-r2`、`-r3` の名前にする")
    data = {k: v for k, v in out.items() if k not in ("diff", "detail")}
    lines += ["", fence(json.dumps({"request": name, **data}, ensure_ascii=False, indent=1), "json")]
    for k, title in (("diff", "差分"), ("detail", "反映したときの記録")):
        if out.get(k):
            lines += ["", f"## {title}", "", fence(out[k], "diff" if k == "diff" else "")]
    return "\n".join(lines) + "\n"


def vault_commit(paths, msg, build):
    """sync → build() → commit → push, again when someone pushed first.
    build() returns False when there is nothing to do."""
    for _ in range(5):
        sync_vault()
        if build() is False:
            return False
        git(VAULT, "add", "-A", "--", *paths)
        if not git(VAULT, "diff", "--cached", "--name-only").strip():
            return False
        git(VAULT, "commit", "-q", "-m", msg + " [skip ci]")
        if push(VAULT):
            return True
    raise GitError("v への push が 5 回続けて先を越された")


def sync_vault():
    sync(VAULT, VAULT_SRC, sparse=(REQ_DIR, REPLY_DIR))


def send_reply(name, out):
    def build():
        write(VAULT, reply_name(name), render_reply(name, out))
        if os.path.exists(os.path.join(VAULT, REQ_DIR, name)):
            os.makedirs(os.path.join(VAULT, DONE_DIR), exist_ok=True)
            os.replace(os.path.join(VAULT, REQ_DIR, name), os.path.join(VAULT, DONE_DIR, name))
    vault_commit((REQ_DIR, REPLY_DIR), f"todo-apply: {name[:-3]} の結果 {out['status']}", build)


def render_snapshot(enabled, today):
    """The part of the snapshot whose change counts as a change."""
    weeks = tp.list_weeks(TODO)
    if not weeks:
        raise GitError("todo に週ファイルが無い")
    near = [w for w in weeks if w["end"] >= today - dt.timedelta(days=1) and w["start"] <= today + dt.timedelta(days=7)]
    current = [w for w in weeks if w["start"] <= today <= w["end"]]
    show = near or weeks[-1:]
    if not current and weeks[-1] not in show:
        show = weeks[-1:] + show
    out = [f"- 反映: {'動いている' if enabled else '**停止中**（依頼を置いても、再開するまで反映も返事もしない）'}",
           f"- 今週のファイル: {current[-1]['file'] if current else '**無い**。create_week で作る（from は下の最新の週ファイル）'}"]
    for w in show:
        out += ["", f"## {w['file']}", "", f"- base: `{blob(TODO, w['file'])}`", "",
                fence(read(TODO, w["file"]), "markdown")]
    pdir = os.path.join(TODO, "_proposals")
    want = today + dt.timedelta(days=7) if current else today
    for p in (tp.list_weeks(pdir) if os.path.isdir(pdir) else []):
        if p["start"] <= want <= p["end"] and p["file"] not in {w["file"] for w in weeks}:
            out += ["", f"## 提案: {p['file']}（AI の案。tato の確認が無いものは反映しない）", "",
                    fence(read(TODO, f"_proposals/{p['file']}"), "markdown")]
    return "\n".join(out) + "\n"


SNAP_RE = re.compile(r"\A# todo の写し.*?^- updated_at: (\S+)\n- checked_at: (\S+)\n(?:- todo commit: [^\n]*\n)?(.*)\Z", re.M | re.S)


def snapshot_text(old, body, t):
    """New file content, or None when the old one is good enough."""
    m = SNAP_RE.match(old or "")
    updated = t.isoformat()
    if m and m.group(3) == body:
        updated = m.group(1)
        slots = [dt.datetime.combine(d, s, JST) for d in (t.date(), t.date() - dt.timedelta(days=1)) for s in SLOTS]
        if dt.datetime.fromisoformat(m.group(2)) >= max(s for s in slots if s <= t):
            return None
    return ("# todo の写し（機械が書く。編集しない）\n\n"
            f"- updated_at: {updated}\n- checked_at: {t.isoformat()}\n"
            f"- todo commit: {git(TODO, 'rev-parse', 'HEAD').strip()}\n{body}")


def vault_is_private():
    try:
        with open(PUSH_CONF, encoding="utf-8") as f:
            return any(x.strip() in ("vault_visibility=PRIVATE", "vault_visibility=INTERNAL") for x in f)
    except OSError:
        return False


def publish_snapshot(enabled):
    sync(TODO, TODO_SRC)
    t = now()
    body = render_snapshot(enabled, t.astimezone(JST).date())

    def build():
        path = os.path.join(VAULT, SNAPSHOT)
        text = snapshot_text(read(VAULT, SNAPSHOT) if os.path.exists(path) else "", body, t)
        if text is None:
            return False
        if DRY:
            log(f"snapshot: would be updated ({len(text)} chars)")
            return False
        write(VAULT, SNAPSHOT, text)
    if vault_commit((SNAPSHOT,), "todo-apply: 写しを更新", build):
        log("snapshot: updated")


# ---------------------------------------------------------------- notices, main

def spath(name):
    return os.path.join(STATE, name)


def load(name, default):
    try:
        with open(spath(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, value):
    with open(spath(name) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(spath(name) + ".tmp", spath(name))


def notice(key, msg):
    """Tell Big Chief once per key. Kept and retried until hc delivers it."""
    if DRY:
        log(f"notice: would send {msg}")
        return
    n = load("notices.json", {})
    if key not in n:
        n[key] = {"msg": msg, "sent": False}
        save("notices.json", n)


def flush_notices():
    n = load("notices.json", {})
    for v in n.values():
        if v["sent"]:
            continue
        try:
            p = subprocess.run([HC, "send", CHIEF, v["msg"]], capture_output=True, text=True,
                               timeout=120, stdin=subprocess.DEVNULL)
            v["sent"] = p.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
        log(f"notice: {'sent' if v['sent'] else 'not delivered, will retry'}: {v['msg'][:80]}")
    save("notices.json", n)


def drop_notice(key):
    n = load("notices.json", {})
    if n.pop(key, None):
        save("notices.json", n)


def push_enabled():
    try:
        with open(CONF, encoding="utf-8") as f:
            return any(x.strip() == "push=on" for x in f)
    except OSError:
        return False


def weekly_running():
    try:
        with open(os.path.join(WIKI_STATE, "weekly.lock", "pid"), encoding="utf-8") as f:
            os.kill(int(f.read().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


def pending():
    d = os.path.join(VAULT, REQ_DIR)
    names = [n for n in (os.listdir(d) if os.path.isdir(d) else []) if REQ_RE.match(n)]
    return sorted(names, key=lambda n: (REQ_RE.match(n).group(1), REQ_RE.match(n).group(2), int(REQ_RE.match(n).group(3) or 1)))


def run():
    # Replies and the snapshot both carry todo text.
    if not vault_is_private():
        log("stopped: vault visibility is not recorded as PRIVATE")
        notice("visibility", "【todo-apply】v が private と記録されていないので止まっている（~/.claude/wiki/config/push.conf）")
        return
    drop_notice("visibility")
    enabled = push_enabled()
    sync(TODO, TODO_SRC)
    # Second lock on the door: without push=on even a bug cannot push.
    url = git(TODO, "remote", "get-url", "origin").strip()
    git(TODO, "remote", "set-url", "--push", "origin", url if enabled else "disabled://todo-apply-push-is-off")
    sync_vault()
    names = pending()
    for name in names:
        if not enabled and not DRY:
            log(f"{name}: waiting, push is off")
            notice(f"held:{name}", f"【todo-apply】反映は停止中のため、Muse の依頼 {name} が待っている（再開は todo-apply.conf の push=on）")
            continue
        out = process(name, read(VAULT, f"{REQ_DIR}/{name}"))
        log(f"{name}: {out['status']} {out.get('commit') or ''} {out.get('reason') or ''}".rstrip())
        if DRY:
            print(render_reply(name, out))
            continue
        send_reply(name, out)
        if out["status"] == "rejected":
            # Goes into an agent's terminal: only the checked name, never text from the request.
            notice(f"rejected:{name}", f"【todo-apply】Muse の依頼 {name} を拒否した。理由は {reply_name(name)}")
    publish_snapshot(enabled)
    log(f"ok: {len(names)} request(s), push {'on' if enabled else 'off'}")


def main():
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    DRY = ap.parse_args().dry_run
    os.makedirs(STATE, exist_ok=True)
    lock = open(spath("lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another run is active")
        return 0
    if weekly_running():
        log("skipped, weekly is running")
        return 0
    rc = 0
    try:
        run()
        if not DRY:
            save("fails.json", 0)
            drop_notice("fails")
    except Exception as e:  # anything: nothing was half-written, the next run starts from origin
        rc = 1
        log(f"FAILED: {type(e).__name__}: {' '.join(str(e).split())[:500]}")
        if not DRY:
            n = load("fails.json", 0) + 1
            save("fails.json", n)
            if n >= FAIL_LIMIT:
                notice("fails", f"【todo-apply】todo の反映が {n} 回続けて失敗（~/Library/Logs/com.tatoflam.todo-apply.log）")
    if not DRY:
        flush_notices()
    return rc


if __name__ == "__main__":
    sys.exit(main())
