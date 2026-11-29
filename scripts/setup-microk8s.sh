#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Python 3.11 or newer is required.' >&2; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,11)'
[[ "$(uname -s)" == Linux ]] || { echo 'MicroK8s requires the Linux target.' >&2; exit 1; }
[[ -x .venv/bin/python ]] || { echo 'Prepare application dependencies with bootstrap.sh first.' >&2; exit 1; }
command -v snap >/dev/null || { echo 'snapd is required for this MicroK8s recipe.' >&2; exit 1; }
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}" SRE_RUNTIME=kubernetes
exec .venv/bin/python scripts/configure-kubernetes.py "$@"
