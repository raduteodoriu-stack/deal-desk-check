#!/usr/bin/env bash
# DD-012: run the read-only skill entry point from the plugin root (the repo root).
#   scripts/dd_skill.sh quote QT-07
#   scripts/dd_skill.sh contract DL-08 [--contract path/to/contract.txt]
# Uses $DD_PYTHON, else the repo's .venv, else python3. Live LLM calls are always off (DEC-77 A).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${DD_PYTHON:-$ROOT/.venv/bin/python}"   # DD_PYTHON: tests point it at their own interpreter
[ -x "$PY" ] || PY="$(command -v python3)"
export DD_CALLER_CWD="$PWD" DD_LLM_LIVE=0 PYTHONDONTWRITEBYTECODE=1
cd "$ROOT"
exec "$PY" -m dealdesk.skill "$@"
