#!/usr/bin/env bash
# Revoke/drain controller work while the native gateway and Docker still exist.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
export PATH="$PWD/.state/bin:$HOME/.local/bin:$PATH"
: "${SRE_SANDBOX:?Set the qualified dedicated sandbox name.}"
[[ "$SRE_SANDBOX" =~ ^[a-z][a-z0-9-]{0,47}$ ]] || exit 1
export NEMOCLAW_DISABLE_TELEMETRY=1
export NEMOCLAW_GATEWAY_PORT="${NEMOCLAW_GATEWAY_PORT:-8997}"
systemctl --user stop sre-local-ai.service
.venv/bin/python scripts/agent-runtime-profile.py verify > .state/agent-shutdown-profile.log 2>&1
nemohermes "$SRE_SANDBOX" stop > .state/agent-shutdown-native.log 2>&1
systemctl --user stop sre-agent-start.service
echo 'Controller authority ended and native sandbox stopped with state retained.'
