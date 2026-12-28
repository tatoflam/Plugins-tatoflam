#!/usr/bin/env bash
# launchd entry point for todo_apply.py (com.tatoflam.todo-apply, installed by
# wiki-setup.sh --todo-apply, every 5 minutes). Safe to run by hand; passes its
# arguments on (--dry-run). See todo_apply.py.
set -u
export PATH="${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export GIT_TERMINAL_PROMPT=0
export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o ConnectTimeout=20 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o BatchMode=yes}"
exec python3 "$(cd "$(dirname "$0")" && pwd)/todo_apply.py" "$@"
