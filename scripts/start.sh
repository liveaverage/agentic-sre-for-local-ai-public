#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.state/bin:$HOME/.local/bin:$PATH"
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
[[ -x .venv/bin/python ]] || { echo 'Run scripts/bootstrap.sh first.' >&2; exit 1; }
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NEMOCLAW_DISABLE_TELEMETRY=1
exec .venv/bin/python -m local_sre.cli serve
