#!/usr/bin/env python3
"""A guarded daily launch flow. Never recreate an uncertain sandbox or replace an owner's model."""

import argparse
import fcntl
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.state'
ENVIRONMENT = STATE / 'service.env'
TOKEN_WORDS = ('PASSWORD', 'TOKEN', 'KEY')


def load_environment(path=ENVIRONMENT):
    """Read the simple systemd EnvironmentFile subset without executing shell text."""
    env = dict(os.environ)
    if path.exists():
        if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
            raise RuntimeError('service.env must be an owner-only regular file owned by this operator.')
        for raw in path.read_text().splitlines():
            if not raw.strip() or raw.lstrip().startswith('#'):
                continue
            key, sep, value = raw.partition('=')
            if not sep or not re.fullmatch(r'(SRE|NEMOCLAW)_[A-Z0-9_]+', key):
                raise RuntimeError('Unsupported service.env entry. Use literal SRE_/NEMOCLAW_ settings.')
            words = shlex.split(value, posix=True)
            if len(words) != 1 or '\x00' in words[0]:
                raise RuntimeError('Each service.env entry must contain one literal value.')
            env[key] = words[0]
    env['PYTHONPATH'] = str(ROOT / 'src')
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', NEMOCLAW_DISABLE_TELEMETRY='1')
    return env


def quiescent(state_dir=STATE):
    """Fail before starting or provisioning if previously admitted authority is still present."""
    path = state_dir / 'control.sqlite3'
    if not path.exists():
        return
    with sqlite3.connect(f'file:{path}?mode=ro', uri=True) as db:
        row = db.execute('SELECT body FROM state WHERE id=1').fetchone()
    state = json.loads(row[0]) if row else {}
    if state.get('admission_open') or any(l.get('active') for l in state.get('lanes', {}).values()):
        raise RuntimeError('Pause admission and end all active turns in the presenter console first.')
    if any(j['status'] in ('running', 'repairing', 'unknown') for j in state.get('jobs', {}).values()):
        raise RuntimeError('Reconcile active or uncertain native work before setup or qualification.')
    if any(l.get('transition_inflight') or l.get('reconciliation_required') for l in state.get('lanes', {}).values()):
        raise RuntimeError('Reconcile the previous scenario transition before proceeding.')
    if (state_dir / 'provision-inflight').exists() or any(state_dir.glob('lane-*/operation-*')):
        raise RuntimeError('Prior provisioning or adapter work requires reconciliation.')


class Flow:
    def __init__(self, env, log):
        self.env, self.log = env, log

    def run(self, label, args, timeout=900):
        print(label, flush=True)
        with self.log.open('ab') as output:
            result = subprocess.run(args, cwd=ROOT, env=self.env, stdout=output, stderr=output, timeout=timeout)
        if result.returncode:
            raise RuntimeError(f'{label} failed. Inspect the private log: {self.log}')

    def start(self):
        quiescent()
        if (STATE / 'native-setup-inflight').exists():
            raise RuntimeError('Interrupted native setup requires inspection before starting services.')
        if not ENVIRONMENT.is_file() or not (STATE / 'prepared-agent-runtime.json').is_file():
            raise RuntimeError('First-time setup is incomplete. Run scripts/demo.sh prepare, then qualify the native profile.')
        self.run('Verifying the pinned prepared runtime', ['.venv/bin/python', 'scripts/agent-runtime-profile.py', 'verify'])
        model_service = self.env.get('SRE_MODEL_SERVICE', '')
        if model_service:
            if not re.fullmatch(r'[a-zA-Z0-9_.@-]+\.service', model_service):
                raise RuntimeError('Invalid explicit model service name.')
            # Only start an explicitly selected existing unit. Never replace it or stop another model.
            self.run('Starting the selected existing model service', ['sudo', '-n', 'systemctl', 'start', model_service])
        self.run('Starting the controller with the current local/overlay configuration', ['systemctl', '--user', 'restart', 'sre-local-ai.service'])
        # RemainAfterExit only records a past successful launch. Re-run supported recovery to
        # reattach managed MCP after a controller outage, even when the oneshot says "active".
        self.run('Recovering the prepared OpenShell agent', ['systemctl', '--user', 'restart', 'sre-agent-start.service'])
        self.check()

    def check(self):
        self.run('Checking the actual agent and application', ['.venv/bin/python', '-m', 'local_sre.cli', 'preflight'], timeout=90)
        # A separate authenticated check proves controller state, not just the backend's HTTP liveness.
        self.run('Checking paused admission and private control interfaces', ['.venv/bin/python', 'scripts/readiness.py'], timeout=45)

    def qualify(self):
        quiescent()
        self.run('Running one real break, diagnosis, approved repair and content/database verification',
                 ['.venv/bin/python', 'scripts/qualify-local.py', '--lanes', '1'], timeout=240)
        self.check()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['prepare', 'start', 'check', 'rehearse'])
    p.add_argument('--offline', action='store_true', help='Use only prepared local assets. Does not disconnect the network.')
    args = p.parse_args()
    if sys.platform != 'linux':
        p.error('Run this entry point on the Ubuntu Spark/VM, not the workstation.')
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / 'launch-flow.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        env = load_environment()
        stamp = str(time.time_ns())
        flow = Flow(env, STATE / f'launch-flow-{stamp}.log')
        if args.command == 'prepare':
            quiescent()
            if (STATE / 'prepared-agent-runtime.json').exists():
                # A qualified target has a different lifecycle from a clean installation.
                flow.start()
            else:
                env.setdefault('SRE_RUNTIME', 'kubernetes')
                flow.run('Preparing the application and fictional knowledge base',
                         ['bash', 'scripts/bootstrap.sh'] + (['--offline'] if args.offline else []), timeout=1800)
                flow.run('Preparing the dedicated native agent', ['bash', 'scripts/prepare-native-agent.sh'] + (['--offline'] if args.offline else []), timeout=1800)
                flow.env = load_environment()
                flow.start()
        else:
            if args.command in ('start', 'rehearse'):
                flow.start()
            else:
                flow.check()
            if args.command == 'rehearse':
                flow.qualify()
        receipt = {'completed_at': time.time(), 'command': args.command, 'offline_assets_only': args.offline,
                   'admission': 'paused', 'scope': 'Prepared local stack; a rehearsal includes one actual repair. No WAN/reboot or external-phone attestation.'}
        (STATE / 'launch-flow-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
        print('Ready with admission paused. Presenter: http://127.0.0.1:8089  Display: http://127.0.0.1:8091')
        print('Presenter credential stays in .state/presenter-password. External links require separate SSO/route checks.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
