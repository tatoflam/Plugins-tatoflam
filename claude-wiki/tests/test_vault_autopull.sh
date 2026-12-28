#!/usr/bin/env bash
# Tests for scripts/vault-autopull.sh with throw-away repos and a fake hc.
#   bash claude-wiki/tests/test_vault_autopull.sh
set -u
SCRIPT="$(cd "$(dirname "$0")/.." && pwd)/scripts/vault-autopull.sh"
T="$(mktemp -d -t vault-autopull-test)"
export GIT_CONFIG_GLOBAL="${T}/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --global user.name t; git config --global user.email t@example.com
git config --global init.defaultBranch main

export WIKI_VAULT="${T}/v" WIKI_STATE_DIR="${T}/wiki" BIG_CHIEF_STATE_DIR="${T}/state" HC_BIN="${T}/hc"
export SENT="${T}/sent" HC_FAIL="${T}/hc-fail"
printf '#!/bin/bash\n[[ -e "$HC_FAIL" ]] && { echo blocked; exit 4; }\necho "$*" >> "$SENT"\n' > "${HC_BIN}"
chmod +x "${HC_BIN}"; touch "${SENT}"; mkdir -p "${WIKI_STATE_DIR}"

git init -q --bare "${T}/origin.git"
git clone -q "${T}/origin.git" "${T}/muse" 2>/dev/null
mkdir -p "${T}/muse/01_inbox/to-bigchief"
echo r > "${T}/muse/01_inbox/to-bigchief/README.md"; echo a > "${T}/muse/a.md"
muse() { git -C "${T}/muse" add -A; git -C "${T}/muse" commit -qm "$1"; git -C "${T}/muse" push -q origin main; }
muse init
git clone -q "${T}/origin.git" "${WIKI_VAULT}"

bad=0
run() { OUT="$(/bin/bash "${SCRIPT}" 2>&1)"; }
check() { if eval "$2"; then echo "ok    $1"; else echo "FAIL  $1"; echo "      out: ${OUT}"; bad=1; fi; }
sent() { wc -l < "${SENT}" | tr -d ' '; }
head_of() { git -C "$1" rev-parse HEAD; }

run; check "up to date, README is not announced" '[[ "${OUT}" == *"no change"* && $(sent) == 0 ]]'

echo x > "${T}/muse/01_inbox/to-bigchief/依頼 1.md"; muse r1
echo dirty >> "${WIKI_VAULT}/a.md"; echo u > "${WIKI_VAULT}/untracked.txt"
run; check "fast-forwards with unrelated local changes kept" '[[ "${OUT}" == *updated* && "$(tail -1 "${WIKI_VAULT}/a.md")" == dirty && -e "${WIKI_VAULT}/untracked.txt" ]]'
check "pulled request announced with its path" '[[ "$(cat "${SENT}")" == "send big-chief 【Inbox】01_inbox/to-bigchief/依頼 1.md" ]]'
run; check "not announced twice" '[[ $(sent) == 1 ]]'

echo y > "${WIKI_VAULT}/01_inbox/to-bigchief/local.md"; touch "${HC_FAIL}"
run; check "failed send is not recorded" '! grep -q local.md "${BIG_CHIEF_STATE_DIR}/inbox-seen.txt"'
rm "${HC_FAIL}"
run; run; check "local file announced once after a failed send" '[[ $(grep -c local.md "${SENT}") == 1 ]]'

D="${WIKI_VAULT}/01_inbox/to-bigchief"
touch "${D}/2026-12-29-muse-todo-am.md" "${D}/2026-12-29-muse-todo-pm-r2.md" "${D}/2026-12-29-muse-todo-asa.md"
run; check "todo_apply requests are not announced, a misspelt one is" '[[ $(grep -c muse-todo "${SENT}") == 1 && $(grep -c muse-todo-asa.md "${SENT}") == 1 ]]'
rm "${D}"/2026-12-29-muse-todo-*.md; sed -i '' /muse-todo/d "${SENT}"

mkdir -p "${WIKI_VAULT}/01_inbox/big-chief"; echo r > "${WIKI_VAULT}/01_inbox/big-chief/README.md"
cp "${WIKI_VAULT}/01_inbox/to-bigchief/local.md" "${WIKI_VAULT}/01_inbox/big-chief/local.md"
run; run; check "old folder: announced once as misplaced, README ignored" '[[ $(grep -Fxc "send big-chief 【Inbox】旧フォルダに置かれた: 01_inbox/big-chief/local.md" "${SENT}") == 1 && $(sent) == 3 ]]'

echo theirs >> "${T}/muse/a.md"; muse conflict; before="$(head_of "${WIKI_VAULT}")"
run; run; check "conflict with local changes: nothing moves, silent twice" '[[ "$(head_of "${WIKI_VAULT}")" == "${before}" && "$(tail -1 "${WIKI_VAULT}/a.md")" == dirty && $(sent) == 3 ]]'
touch "${HC_FAIL}"; run; rm "${HC_FAIL}"
check "third failure, send fails: not marked as told" '[[ ! -e "${BIG_CHIEF_STATE_DIR}/vault-autopull.fail-told" ]]'
run; run; check "failures told exactly once" '[[ $(grep -c "【Inbox】v の自動 pull が 4 回失敗" "${SENT}") == 1 && $(sent) == 4 ]]'
git -C "${WIKI_VAULT}" checkout -q -- a.md
run; check "success resets the counter" '[[ "${OUT}" == *updated* && ! -e "${BIG_CHIEF_STATE_DIR}/vault-autopull.fails" && ! -e "${BIG_CHIEF_STATE_DIR}/vault-autopull.fail-told" ]]'

echo l > "${WIKI_VAULT}/l.md"; git -C "${WIKI_VAULT}" add l.md; git -C "${WIKI_VAULT}" commit -qm local
run; check "unpushed commit only: fine" '[[ "${OUT}" == *"no change"* ]]'
echo o > "${T}/muse/o.md"; muse o; before="$(head_of "${WIKI_VAULT}")"
run; check "diverged: failure, nothing moves" '[[ "${OUT}" == *"FAILED (1 in a row)"*"ahead/behind 1/1"* && "$(head_of "${WIKI_VAULT}")" == "${before}" ]]'

mkdir -p "${WIKI_STATE_DIR}/auto-ingest.lock"; echo $$ > "${WIKI_STATE_DIR}/auto-ingest.lock/pid"
run; check "ingest running: skipped, not counted" '[[ "${OUT}" == *"skipped, auto-ingest"* && "$(cat "${BIG_CHIEF_STATE_DIR}/vault-autopull.fails")" == 1 ]]'
echo 999999 > "${WIKI_STATE_DIR}/auto-ingest.lock/pid"
git -C "${WIKI_VAULT}" pull -q --rebase
run; check "orphaned ingest lock ignored and left alone" '[[ "${OUT}" == *"no change"* && -d "${WIKI_STATE_DIR}/auto-ingest.lock" ]]'

git -C "${WIKI_VAULT}" checkout -q --detach
run; check "detached HEAD: does not merge" '[[ "${OUT}" == *"not on main (detached HEAD)"* ]]'
git -C "${WIKI_VAULT}" checkout -q main
mkdir "${WIKI_VAULT}/.git/rebase-merge"
run; check "rebase in progress: does not merge" '[[ "${OUT}" == *"in progress (rebase-merge)"* ]]'
rmdir "${WIKI_VAULT}/.git/rebase-merge"
mkdir -p "${BIG_CHIEF_STATE_DIR}/vault-autopull.lock"; echo 999999 > "${BIG_CHIEF_STATE_DIR}/vault-autopull.lock/pid"
run; check "own stale lock is taken over and released" '[[ "${OUT}" == *"no change"* && ! -e "${BIG_CHIEF_STATE_DIR}/vault-autopull.lock" ]]'

echo "work dir: ${T}"
exit "${bad}"
