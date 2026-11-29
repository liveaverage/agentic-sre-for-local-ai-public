import asyncio
import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

from local_sre.policy import OpenShellPolicy, PolicyUnavailable, display_policy
from .test_admission import clients as clients


def effective():
    return {'sandbox': 'sre-test', 'scope': 'sandbox', 'status': 'effective', 'version': 6,
            'active_version': 6, 'config_revision': 15441583094338582859, 'policy_source': 'sandbox',
            'hash': 'a' * 64, 'policy': {'version': 1,
            'filesystem_policy': {'read_only': ['/usr'], 'read_write': ['/sandbox', '/tmp']},
            'process': {'run_as_user': 'sandbox', 'run_as_group': 'sandbox'},
            'network_policies': {'sre_tools': {'endpoints': [{'host': '172.17.0.1', 'port': 9443,
                'protocol': 'mcp', 'enforcement': 'enforce',
                'credential_binding': {'provider': 'test-only-sensitive-reference'},
                'rules': [{'allow': {'method': 'tools/call', 'headers': {'Authorization': 'test-only-token'}}}]}]}}}}


def prepared_reader(tmp_path, body=None, *, code=None):
    executable = tmp_path / 'test-openshell'
    executable.write_text(f'#!{sys.executable}\n' + (code or f'import json\nprint(json.dumps({body or effective()!r}))\n'))
    executable.chmod(0o700)
    profile = tmp_path / 'prepared-agent-runtime.json'
    profile.write_text(json.dumps({'executables': {'openshell': str(executable)},
                                  'sha256': {str(executable): hashlib.sha256(executable.read_bytes()).hexdigest()}}))
    profile.chmod(0o600)
    return OpenShellPolicy(tmp_path, sandbox='sre-test', gateway_port='8997')


def test_policy_projection_retains_actual_permissions_but_withholds_credential_fields():
    source = effective()
    result = display_policy(source, 'sre-test')
    assert result['config_revision'] == '15441583094338582859'
    assert result['active_version'] == 6 and result['gateway_hash'] == 'a' * 64
    assert result['policy']['filesystem_policy']['read_write'] == ['/sandbox', '/tmp']
    assert result['destinations'] == [{'host': '172.17.0.1', 'port': 9443, 'protocol': 'mcp', 'enforcement': 'enforce'}]
    encoded = json.dumps(result)
    assert 'test-only-token' not in encoded and 'test-only-sensitive-reference' not in encoded
    assert 'tools/call' in result['yaml'] and 'withheld for display' in result['yaml']
    assert source == effective(), 'A read-only display must not alter the input policy.'


@pytest.mark.parametrize('change', [{'sandbox': 'foreign-sandbox'}, {'scope': 'global'}, {'status': 'pending'},
                                     {'active_version': 5}, {'active_version': 0, 'version': 0}, {'hash': ''}])
def test_policy_view_refuses_wrong_target_pending_or_unverifiable_policy(change):
    source = effective()
    source.update(change)
    with pytest.raises(PolicyUnavailable):
        display_policy(source, 'sre-test')


async def test_native_read_uses_only_fixed_read_arguments_and_scrubs_endpoint_overrides(tmp_path, monkeypatch):
    argv_file = tmp_path / 'arguments.json'
    code = ('import json,os,sys\n'
            f'open({str(argv_file)!r},"w").write(json.dumps({{"args":sys.argv[1:],"override":os.environ.get("OPENSHELL_GATEWAY_ENDPOINT")}}))\n'
            f'print(json.dumps({effective()!r}))\n')
    reader = prepared_reader(tmp_path, code=code)
    monkeypatch.setenv('OPENSHELL_GATEWAY_ENDPOINT', 'https://test-only-untrusted.invalid')
    result = await reader.read()
    observed = json.loads(argv_file.read_text())
    assert observed == {'args': ['--gateway', 'nemoclaw-8997', '--workspace', 'default',
                                 'policy', 'get', 'sre-test', '--full', '--output', 'json'], 'override': None}
    assert result['status'] == 'effective' and result['fetched_at'] > 0


async def test_runtime_executable_drift_is_not_executed(tmp_path):
    reader = prepared_reader(tmp_path)
    marker = tmp_path / 'must-not-exist'
    Path(reader.executable()).write_text(f'#!/bin/sh\ntouch {marker}\n')
    with pytest.raises(PolicyUnavailable, match='identity'):
        await reader.read()
    assert not marker.exists()


async def test_reader_coalesces_requests_and_does_not_share_mutable_results(tmp_path):
    class CountingReader(OpenShellPolicy):
        calls = 0
        async def query(self):
            self.calls += 1
            await asyncio.sleep(.01)
            return effective()
    reader = CountingReader(tmp_path, sandbox='sre-test', gateway_port='8997')
    results = await asyncio.gather(*[reader.read() for _ in range(5)])
    assert reader.calls == 1
    results[0]['policy']['process']['run_as_user'] = 'tampered-test-value'
    assert (await reader.read())['policy']['process']['run_as_user'] == 'sandbox'


async def test_failed_refresh_never_returns_previous_snapshot_as_current(tmp_path):
    reader = prepared_reader(tmp_path)
    assert (await reader.read())['status'] == 'effective'
    reader.checked -= 6
    Path(reader.executable()).write_text('changed-test-runtime')
    with pytest.raises(PolicyUnavailable):
        await reader.read()
    assert reader.cached is None


async def test_runtime_errors_do_not_disclose_native_stderr(tmp_path):
    reader = prepared_reader(tmp_path, code='import sys\nprint("test-only-sensitive-stderr",file=sys.stderr)\nsys.exit(1)\n')
    with pytest.raises(PolicyUnavailable) as error:
        await reader.read()
    assert 'test-only-sensitive-stderr' not in str(error.value)


async def test_monitor_policy_access_is_read_only_scoped_and_not_on_guest_interface(clients):
    apps, guest, admin, monitor = clients
    calls = []
    class Reader:
        async def read(self):
            calls.append('read')
            return display_policy(effective(), 'sre-test')
    apps.controller.policy_reader = Reader()
    before = copy.deepcopy(apps.controller.store.read())
    assert (await guest.get('/api/openshell-policy')).status_code == 404
    assert (await admin.get('/monitor/api/openshell-policy')).status_code == 401
    assert calls == []
    assert (await monitor.get('/api/openshell-policy')).json()['sandbox'] == 'sre-test'
    login = await admin.post('/api/admin/login', json={'password': 'test-only-presenter-password'})
    response = await admin.get('/monitor/api/openshell-policy?sandbox=another&command=delete')
    assert response.status_code == 200 and response.json()['sandbox'] == 'sre-test'
    assert (await admin.post('/monitor/api/openshell-policy', json={'policy': 'anything'})).status_code == 405
    assert calls == ['read', 'read']
    assert apps.controller.store.read()['lanes'] == before['lanes']
    await admin.post('/api/admin/logout', json={}, headers={'X-CSRF-Token': login.json()['csrf']})
    assert (await admin.get('/monitor/api/openshell-policy')).status_code == 401


async def test_unconfigured_monitor_policy_is_explicitly_unavailable(clients):
    _, _, _, monitor = clients
    response = await monitor.get('/api/openshell-policy')
    assert response.status_code == 503
    assert response.json()['status'] == 'unavailable'
    assert 'yaml' not in response.json()
