#!/usr/bin/env bash
# Keep the vault up to date and tell Big Chief about new requests.
# Launched every 5 minutes by launchd (com.tatoflam.vault-autopull, installed
# by wiki-setup.sh --autopull) on the host where Big Chief lives; safe to run
# by hand.
#
#   1. git fetch, then fast-forward only. Never reset / stash / rebase / merge
#      commit: Big Chief and its children work and commit in this same tree.
#      When it cannot move forward it changes nothing and logs why. After
#      FAIL_LIMIT failures in a row Big Chief is told once (until a success).
#   2. Every 01_inbox/to-bigchief/*.md (except README.md) not announced yet is
#      announced once with `hc send`, whether it came by pull or was put there
#      locally. Processing and moving the files is Big Chief's job.
#      The folder was called 01_inbox/big-chief/ until 2026-12-25; files that
#      still land there are announced too, marked as misplaced.
#
# Requests named YYYY-MM-DD-muse-todo-{am,pm}[-rN].md are handled by
# todo_apply.py and are not announced. Any other name is.
#
# Announced paths are kept in inbox-seen.txt by path: a later file with the
# same name is not announced again.

set -u

VAULT="${WIKI_VAULT:-${HOME}/repo/github/tatoflam/v}"
WIKI_STATE="${WIKI_STATE_DIR:-${HOME}/.claude/wiki/state}"
STATE="${BIG_CHIEF_STATE_DIR:-${HOME}/.local/state/big-chief}"
HC="${HC_BIN:-${HOME}/.local/bin/hc}"
TARGET="${BIG_CHIEF_TERMINAL:-big-chief}"
BRANCH="main"
INBOX="01_inbox/to-bigchief"
OLD_INBOX="01_inbox/big-chief"
TODO_REQ='^[0-9]{4}-[0-9]{2}-[0-9]{2}-muse-todo-(am|pm)(-r[1-9][0-9]?)?\.md$'  # = REQ_RE in todo_apply.py
SEEN="${STATE}/inbox-seen.txt"
FAILS="${STATE}/vault-autopull.fails"          # failures in a row
FAIL_TOLD="${STATE}/vault-autopull.fail-told"  # exists once Big Chief was told
LOCK_DIR="${STATE}/vault-autopull.lock"
FAIL_LIMIT=3

export PATH="${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export GIT_TERMINAL_PROMPT=0
export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o ConnectTimeout=20 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o BatchMode=yes}"

log() { printf '%s  %s\n' "$(date +%FT%T%z)" "$*"; }

# macOS has no timeout(1). launchd does not start the next run while this one
# hangs, so nothing here may wait forever.
with_timeout() { /usr/bin/perl -e 'alarm shift; exec @ARGV or exit 127' "$@"; }

lock_alive() {   # is the lock directory $1 held by a running process?
  local owner
  owner="$(cat "$1/pid" 2>/dev/null)" || return 1
  [[ -n "${owner}" ]] && kill -0 "${owner}" 2>/dev/null
}

tell() {   # hc waits up to 60 s for a half-typed draft; non-zero = not delivered
  local out
  out="$(with_timeout 120 "${HC}" send "${TARGET}" "$1" 2>&1 </dev/null)" && return 0
  log "notify: hc send failed, will retry next run: $(printf '%s' "${out}" | tr '\n' ' ' | cut -c1-300)"
  return 1
}

# Prints one line saying what happened. 0 = up to date, 1 = failed, 2 = skipped.
pull_vault() {
  local gitdir out before after branch f name
  gitdir="$(git -C "${VAULT}" rev-parse --absolute-git-dir 2>/dev/null)" || { echo "not a git repo: ${VAULT}"; return 1; }

  # The ingest and weekly jobs pull and push by themselves.
  for name in auto-ingest weekly; do
    if lock_alive "${WIKI_STATE}/${name}.lock"; then echo "${name} is running"; return 2; fi
  done

  # Someone is in the middle of something. Counted as a failure, so that a
  # state left behind gets reported; a passing one is gone by the next run.
  for f in rebase-merge rebase-apply MERGE_HEAD CHERRY_PICK_HEAD index.lock; do
    if [[ -e "${gitdir}/${f}" ]]; then echo "git operation in progress (${f})"; return 1; fi
  done
  branch="$(git -C "${VAULT}" symbolic-ref --short -q HEAD || true)"
  if [[ "${branch}" != "${BRANCH}" ]]; then echo "not on ${BRANCH} (${branch:-detached HEAD})"; return 1; fi

  if ! out="$(with_timeout 120 git -C "${VAULT}" fetch -q origin 2>&1)"; then
    echo "fetch failed: ${out}"; return 1
  fi
  before="$(git -C "${VAULT}" rev-parse --short HEAD)"
  if ! out="$(git -C "${VAULT}" -c merge.autostash=false merge --ff-only "origin/${BRANCH}" 2>&1)"; then
    echo "cannot fast-forward (ahead/behind $(git -C "${VAULT}" rev-list --left-right --count "HEAD...origin/${BRANCH}" | tr '\t' '/')): ${out}"
    return 1
  fi
  after="$(git -C "${VAULT}" rev-parse --short HEAD)"
  if [[ "${before}" == "${after}" ]]; then echo "no change (${after})"; else echo "updated ${before}..${after}"; fi
}

announce_inbox() {   # $1 = folder, $2 = text before the path
  local path rel
  [[ -d "${VAULT}/$1" ]] || return 0
  while IFS= read -r -d '' path; do
    rel="$1/${path##*/}"
    # The name is typed into a terminal and stored one per line.
    if [[ "${rel}" == *[[:cntrl:]]* ]]; then log "inbox: ignored a file name with control characters"; continue; fi
    [[ "$1" == "${INBOX}" && "${path##*/}" =~ ${TODO_REQ} ]] && continue
    grep -Fxq -- "${rel}" "${SEEN}" && continue
    if tell "$2${rel}"; then
      printf '%s\n' "${rel}" >> "${SEEN}"
      log "inbox: announced ${rel}"
    fi
  done < <(find "${VAULT}/$1" -maxdepth 1 -type f -name '*.md' ! -name 'README.md' ! -name '.*' -print0)
}

mkdir -p "${STATE}"
touch "${SEEN}"

if ! mkdir "${LOCK_DIR}" 2>/dev/null; then
  if lock_alive "${LOCK_DIR}"; then log "another run is active"; exit 0; fi
  rm -f "${LOCK_DIR}/pid"; rmdir "${LOCK_DIR}" 2>/dev/null
  mkdir "${LOCK_DIR}" 2>/dev/null || { log "could not take ${LOCK_DIR}"; exit 1; }
fi
echo $$ > "${LOCK_DIR}/pid"
trap 'rm -f "${LOCK_DIR}/pid"; rmdir "${LOCK_DIR}" 2>/dev/null' EXIT

rc=0; msg="$(pull_vault)" || rc=$?
msg="$(printf '%s' "${msg}" | tr '\n' ' ')"
case "${rc}" in
  0) log "pull: ${msg}"; rm -f "${FAILS}" "${FAIL_TOLD}" ;;
  2) log "pull: skipped, ${msg}" ;;
  *)
    n="$(cat "${FAILS}" 2>/dev/null || true)"; [[ "${n}" =~ ^[0-9]+$ ]] || n=0
    n=$(( n + 1 )); echo "${n}" > "${FAILS}"
    log "pull: FAILED (${n} in a row), ${msg}"
    if (( n >= FAIL_LIMIT )) && [[ ! -e "${FAIL_TOLD}" ]]; then
      tell "【Inbox】v の自動 pull が ${n} 回失敗" && touch "${FAIL_TOLD}" && log "pull: told ${TARGET} about the failures"
    fi ;;
esac

announce_inbox "${INBOX}" "【Inbox】"
announce_inbox "${OLD_INBOX}" "【Inbox】旧フォルダに置かれた: "
exit 0
