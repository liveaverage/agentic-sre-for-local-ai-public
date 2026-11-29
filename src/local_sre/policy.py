"""Read the configured sandbox's effective OpenShell policy. No policy writes or caller-selected targets."""
import asyncio
import copy
import hashlib
import json
import os
import re
import time
from pathlib import Path

import yaml


class PolicyUnavailable(RuntimeError):
    pass


def display_policy(payload, sandbox):
    """Keep gateway identity/revision, remove credential-bearing fields, and retain policy semantics."""
    if (not isinstance(payload, dict) or payload.get('sandbox') != sandbox or payload.get('scope') != 'sandbox'
            or payload.get('status') != 'effective'
            or type(payload.get('active_version')) is not int
            or payload['active_version'] < 1
            or payload.get('version') != payload['active_version']
            or not re.fullmatch(r'[a-f0-9]{64}', payload.get('hash', ''))):
        raise PolicyUnavailable('The gateway did not confirm the current effective policy for this sandbox.')
    policy = payload.get('policy')
    if not isinstance(policy, dict) or not all(k in policy for k in ['network_policies', 'filesystem_policy', 'process']):
        raise PolicyUnavailable('The effective policy payload is incomplete.')
    redactions = []

    def sanitize(value, path='policy'):
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if re.search(r'credential|token|secret|password|authorization|headers?', key, re.I):
                    result[key] = '[withheld for display]'
                    redactions.append(path + '.' + key)
                else:
                    result[key] = sanitize(item, path + '.' + key)
            return result
        if isinstance(value, list):
            return [sanitize(item, path) for item in value]
        return value

    # Provider definitions/credentials are never fetched. These are only the gateway policy sections.
    safe = sanitize({k: v for k, v in policy.items() if k in {
        'version', 'filesystem_policy', 'landlock', 'process', 'network_policies'}})
    destinations = []
    for entry in safe['network_policies'].values():
        for endpoint in entry.get('endpoints', []):
            item = {k: endpoint.get(k) for k in ['host', 'port', 'protocol', 'enforcement']}
            if item not in destinations:
                destinations.append(item)
    return {'status': 'effective', 'sandbox': sandbox, 'active_version': payload['active_version'],
            'config_revision': str(payload.get('config_revision', '')), 'gateway_hash': payload['hash'],
            'policy_source': payload.get('policy_source'), 'scope': 'sandbox',
            'policy': safe, 'yaml': yaml.safe_dump(safe, sort_keys=False, width=110),
            'redacted_fields': redactions, 'destinations': destinations,
            'source': 'OpenShell gateway: policy get --full',
            'boundary': 'Effective policy readback, not a streamed enforcement audit. The broker separately checks incident ownership and repair approval.'}


class OpenShellPolicy:
    def __init__(self, state_dir, *, sandbox='', gateway_port=''):
        self.state_dir = Path(state_dir)
        self.sandbox = sandbox
        self.gateway_port = str(gateway_port)
        self.lock = asyncio.Lock()
        self.cached = None
        self.checked = 0
        self.failure = None

    def executable(self):
        profile_path = self.state_dir / 'prepared-agent-runtime.json'
        if (profile_path.is_symlink() or not profile_path.is_file()
                or profile_path.stat().st_uid != os.getuid() or profile_path.stat().st_mode & 0o077
                or profile_path.stat().st_size > 4 * 1024 * 1024):
            raise PolicyUnavailable('A trusted prepared OpenShell runtime is not available.')
        profile = json.loads(profile_path.read_text())
        executable = Path(profile['executables']['openshell'])
        if not executable.is_absolute() or str(executable.resolve()) != str(executable):
            raise PolicyUnavailable('The prepared OpenShell executable identity changed.')
        with executable.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if profile['sha256'].get(str(executable)) != actual:
            raise PolicyUnavailable('The prepared OpenShell executable identity changed.')
        return str(executable)

    async def query(self):
        if not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', self.sandbox) or len(self.sandbox) > 19:
            raise PolicyUnavailable('An explicit demo sandbox has not been configured.')
        if not self.gateway_port.isdecimal() or not 1024 <= int(self.gateway_port) <= 65535:
            raise PolicyUnavailable('An explicit demo OpenShell gateway has not been configured.')
        executable = self.executable()
        # Do not inherit endpoint overrides, alternate workspace selectors, or provider credentials.
        env = {k: v for k, v in os.environ.items() if k in {
            'HOME', 'USER', 'LOGNAME', 'PATH', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME',
            'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS'}}
        env.update(NO_COLOR='1', NEMOCLAW_DISABLE_TELEMETRY='1')
        process = await asyncio.create_subprocess_exec(
            executable, '--gateway', 'nemoclaw-' + self.gateway_port,
            '--workspace', 'default', 'policy', 'get', self.sandbox, '--full', '--output', 'json',
            env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(8):
                chunks, size = [], 0
                while chunk := await process.stdout.read(16384):
                    size += len(chunk)
                    if size > 256 * 1024:
                        raise PolicyUnavailable('The gateway policy exceeds the display size limit.')
                    chunks.append(chunk)
                if await process.wait() != 0:
                    raise PolicyUnavailable('The active OpenShell policy could not be read from the gateway.')
                return json.loads(b''.join(chunks))
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()

    async def read(self):
        async with self.lock:
            if self.failure and time.monotonic() - self.checked < 5:
                raise PolicyUnavailable(self.failure)
            if self.cached is not None and time.monotonic() - self.checked < 5:
                return {**copy.deepcopy(self.cached), 'cached': True}
            try:
                result = display_policy(await self.query(), self.sandbox)
            except PolicyUnavailable as error:
                self.cached, self.failure, self.checked = None, str(error), time.monotonic()
                raise
            except (OSError, ValueError, KeyError, TypeError, AttributeError, TimeoutError):
                self.cached, self.checked = None, time.monotonic()
                self.failure = 'The active OpenShell policy is unavailable. Check the configured native gateway.'
                raise PolicyUnavailable(self.failure) from None
            result.update(fetched_at=time.time(), gateway='nemoclaw-' + self.gateway_port, cached=False)
            self.cached, self.checked, self.failure = copy.deepcopy(result), time.monotonic(), None
            return result
