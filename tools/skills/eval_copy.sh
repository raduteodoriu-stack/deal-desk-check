#!/usr/bin/env bash
# DD-012 layer 2: make a copy of the plugin outside your home folder for `claude plugin eval`.
#
# Why: in an eval run, shell commands run in Claude Code's sandbox, where your home folder is
# unreadable, so the skills can't run scripts/dd_skill.sh from ~/Desktop/... . The copy lives in
# /tmp (no secrets: .env, private/ and the handoff notes are left out) with a small venv of its own.
#
#   bash tools/skills/eval_copy.sh                 # -> /tmp/deal-desk-eval
#   DEST=/tmp/other bash tools/skills/eval_copy.sh
#
# Then run the suite from the repo root (docs/skill_eval.md has the command).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEST="${DEST:-/tmp/deal-desk-eval}"
PY="${PYTHON:-$(command -v python3.12 || command -v python3)}"

case "$DEST" in /tmp/?*|/private/tmp/?*) ;; *) echo "DEST must be under /tmp: $DEST"; exit 1;; esac
# fresh copy each time, keeping the copy's .venv so re-runs are quick
if [ -d "$DEST" ]; then find "$DEST" -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {} +; fi
mkdir -p "$DEST"
COPYFILE_DISABLE=1 tar -C "$ROOT" -cf - \
  --exclude './.git' --exclude './.venv*' --exclude './private' --exclude './.env' --exclude './.env.*' \
  --exclude './docs/handoff' --exclude './docs/seqera_context.md' --exclude './.commit_msg*' \
  --exclude './logs' --exclude './out' --exclude './records' --exclude './evals/results' \
  --exclude './reporting' --exclude './salesforce' --exclude './n8n' --exclude '__pycache__' --exclude './.pytest_cache' \
  . | tar -C "$DEST" -xf -
if [ ! -x "$DEST/.venv/bin/python" ]; then
  "$PY" -m venv "$DEST/.venv"
fi
"$DEST/.venv/bin/pip" install -q "pydantic>=2.7" "jsonschema>=4.22" "pypdf>=4.2" "python-dotenv>=1.0"
"$DEST/scripts/dd_skill.sh" contract DL-08 | grep -q '"outcome": "BLOCK"' && echo "copy ready: $DEST (DL-08 smoke check BLOCK ok)"
