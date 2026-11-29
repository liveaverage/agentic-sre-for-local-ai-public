#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
[[ -x .venv/bin/python ]] || { echo 'Bootstrap first.' >&2; exit 1; }
umask 077
mkdir -p .state/wheels
.venv/bin/python -m pip download --only-binary=:all: --require-hashes -r deploy/requirements.lock --dest .state/wheels > .state/cache-wheels.log 2>&1
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
.venv/bin/python scripts/offline-inventory.py
echo 'Host-specific Python/application cache inspected. Agent/model cache and a WAN-off reboot test remain required.'
