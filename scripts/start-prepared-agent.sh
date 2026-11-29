#!/usr/bin/env bash
# Recover only the dedicated, already provisioned local agent. Never onboard or download at boot.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
export PATH="$PWD/.state/bin:$HOME/.local/bin:$PATH"
# A newly installed Docker group is not inherited by an already-running user service manager.
if ! id -nG | tr ' ' '\n' | grep -qx docker; then
  [[ "${SRE_DOCKER_GROUP_REEXEC:-0}" != 1 ]] || { echo 'Docker group activation failed.' >&2; exit 1; }
  export SRE_DOCKER_GROUP_REEXEC=1
  exec sg docker -c 'exec /bin/bash scripts/start-prepared-agent.sh'
fi
command -v node >/dev/null || { echo 'The prepared NemoClaw Node runtime is required.' >&2; exit 1; }
command -v nemohermes >/dev/null || { echo 'Prepare the pinned NemoClaw runtime first.' >&2; exit 1; }
node_cli=$(command -v node)
nemo_cli=$(command -v nemohermes)
export SRE_NEMOCLAW_ROOT="${SRE_NEMOCLAW_ROOT:-$PWD/.state/nemoclaw-runtime}"
export SRE_SANDBOX="${SRE_SANDBOX:-sre-booth}"
export NEMOCLAW_GATEWAY_PORT="${NEMOCLAW_GATEWAY_PORT:-8997}"
export NEMOCLAW_DISABLE_TELEMETRY=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
[[ -x .venv/bin/python ]] || { echo 'Bootstrap the controller first.' >&2; exit 1; }
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
.venv/bin/python scripts/agent-runtime-profile.py verify > .state/agent-boot-profile.log 2>&1
.venv/bin/python - <<'PY'
import json
import os
import re
import sqlite3
import time
from pathlib import Path

import httpx

from local_sre.agent import private_endpoint

assert re.fullmatch(r'[a-z][a-z0-9-]{0,47}', os.environ['SRE_SANDBOX']), 'Invalid dedicated sandbox name'
assert os.environ['NEMOCLAW_GATEWAY_PORT'].isdigit() and 1024 <= int(os.environ['NEMOCLAW_GATEWAY_PORT']) <= 65535
with httpx.Client(trust_env=False, timeout=2) as client:
    for _ in range(30):
        try:
            if client.get('http://127.0.0.1:8090/missing').status_code == 404:
                break
        except httpx.HTTPError:
            pass
        time.sleep(.5)
    else:
        raise RuntimeError('Private broker did not become ready')
with sqlite3.connect('file:.state/control.sqlite3?mode=ro', uri=True) as db:
    state = json.loads(db.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
assert not state['admission_open'] and not any(l['active'] for l in state['lanes'].values()), 'Close admission and end turns before agent maintenance'
assert not any(j['status'] in ['running', 'repairing', 'unknown'] for j in state['jobs'].values()), 'Reconcile prior native work first'
assert not any(l.get('transition_inflight') or l.get('reconciliation_required') for l in state['lanes'].values()), 'Reconcile prior scenario work first'
assert not (Path('.state') / 'provision-inflight').exists(), 'Reconcile prior provisioning first'
assert not any(Path('.state').glob('lane-*/operation-*')), 'Reconcile prior adapter work first'
with httpx.Client(trust_env=False, timeout=2) as client:
    ready_seconds = float(os.environ.get('SRE_MODEL_READY_TIMEOUT', '540'))
    if not 1 <= ready_seconds <= 600:
        raise ValueError('Model readiness timeout must be between 1 and 600 seconds')
    model_url = private_endpoint(os.environ.get('SRE_MODEL_URL', 'http://127.0.0.1:8000'))
    deadline = time.monotonic() + ready_seconds
    while time.monotonic() < deadline:
        try:
            broker = client.get('http://127.0.0.1:8090/missing')
            model = client.get(model_url + '/v1/models')
            if model.status_code != 503:
                model.raise_for_status()
            if broker.status_code == 404 and model.status_code == 200:
                break
        except httpx.TransportError:
            pass
        time.sleep(.5)
    else:
        raise RuntimeError('Private broker/model did not become ready; admission remains closed')
PY
# This release has no public gateway-start command. Its pinned owner recovery function preserves
# lifecycle identity and calls the normal managed launcher; no policy or integrity check is bypassed.
"$node_cli" - <<'JS' > .state/agent-boot-gateway.log 2>&1
const path = require('node:path');
const {startGatewayForRecovery} = require(path.join(process.env.SRE_NEMOCLAW_ROOT, 'dist/lib/onboard.js'));
(async () => {
  if (typeof startGatewayForRecovery !== 'function') throw new Error('Pinned owner recovery API is missing');
  const port = Number(process.env.NEMOCLAW_GATEWAY_PORT);
  await startGatewayForRecovery({gatewayName: `nemoclaw-${port}`, gatewayPort: port});
})().catch(error => { console.error(error.message); process.exitCode = 1; });
JS
if ! "$nemo_cli" "$SRE_SANDBOX" start > .state/agent-boot-start.log 2>&1; then
  # The pinned SDK can observe Ready before a surviving container's command channel reconnects.
  # Retry only this classified post-start observation; identity/policy/submission failures stay closed.
  grep -Fq "Sandbox '$SRE_SANDBOX' started through OpenShell." .state/agent-boot-start.log || exit 1
  grep -Fq 'failedStage=processes' .state/agent-boot-start.log || exit 1
  connected=0
  for attempt in 1 2 3 4 5 6; do
    sleep 2
    log=".state/agent-boot-retry-$attempt.log"
    if "$nemo_cli" "$SRE_SANDBOX" connect --probe-only > "$log" 2>&1; then connected=1; break; fi
    grep -Fq 'failedStage=processes' "$log" || exit 1
  done
  [[ "$connected" == 1 ]] || { echo 'Native command-channel readiness did not settle.' >&2; exit 1; }
fi
"$nemo_cli" "$SRE_SANDBOX" mcp restart sre > .state/agent-boot-mcp.log 2>&1
"$nemo_cli" "$SRE_SANDBOX" mcp status sre --tools --json > .state/agent-boot-status.json
PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}" .venv/bin/python - <<'PY' > .state/agent-boot-api.log 2>&1
import asyncio

import httpx

from local_sre.agent import HermesAgent
from local_sre.settings import Settings

async def main():
    agent = HermesAgent(Settings.environment(), None)
    deadline = asyncio.get_running_loop().time() + 35
    try:
        while True:
            try:
                await asyncio.wait_for(agent.preflight(), timeout=5)
                print('Recorded native API, bounded broker inventory and local model endpoint are ready.')
                return
            except httpx.HTTPStatusError as error:
                if error.response.status_code != 503:
                    raise
            except (httpx.TransportError, TimeoutError):
                pass
            if asyncio.get_running_loop().time() >= deadline:
                raise RuntimeError('Recorded native API did not settle; admission remains closed.')
            await asyncio.sleep(.5)
    finally:
        await agent.close()

asyncio.run(main())
PY
echo 'Prepared agent recovered. Admission remains closed; verify a real guided turn before opening it.'
