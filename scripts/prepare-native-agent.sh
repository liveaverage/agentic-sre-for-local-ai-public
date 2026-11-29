#!/usr/bin/env bash
# First-time native integration. Installed/pinned native runtime and local model are prerequisites.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Python 3.11+ is required.' >&2; exit 1; }
[[ -x .venv/bin/python ]] || { echo 'Bootstrap the application first.' >&2; exit 1; }
export PYTHONPATH="$PWD/src"
exec .venv/bin/python scripts/prepare-native-agent.py "$@"
