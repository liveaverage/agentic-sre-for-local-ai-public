#!/usr/bin/env bash
# Stage the official model and unit. Deliberately never stop an owner's model or open admission.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v python3 >/dev/null || { echo 'Python 3 is required.' >&2; exit 1; }
command -v docker >/dev/null || { echo 'Docker and NVIDIA Container Toolkit are required.' >&2; exit 1; }
[[ "$(uname -s)" == Linux && "$(uname -m)" == aarch64 ]] || { echo 'This recipe targets Linux aarch64 DGX Spark.' >&2; exit 1; }
[[ "$PWD" != *[[:space:]]* ]] || { echo 'Use a project path without whitespace.' >&2; exit 1; }
umask 077
mkdir -p .state
[[ -x .state/hf-venv/bin/python ]] || python3 -m venv .state/hf-venv
.state/hf-venv/bin/python -m pip install --require-hashes -r deploy/model/requirements.lock
exec python3 scripts/prepare-lightning-model.py
