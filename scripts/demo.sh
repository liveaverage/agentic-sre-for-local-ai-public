#!/usr/bin/env bash
# Bash-first entry point for both an owned Spark and a Brev VM setup script.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Install Python 3.11+ first.' >&2; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ is required"'
export PATH="$PWD/.state/bin:$HOME/.local/bin:$PATH"
exec python3 scripts/demo-flow.py "$@"
