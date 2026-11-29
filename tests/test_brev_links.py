"""Supported Brev CLI boundary: scoped identities, SSO-only creation and secret lifetime."""
import copy
import importlib.util
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('brev_links', ROOT / 'scripts/configure-brev-links.py')
links = importlib.util.module_from_spec(spec)
spec.loader.exec_module(links)
REG = {'external_node_id': 'extnode-TestSparkOnly', 'org_id': 'test-org', 'display_name': 'TestSpark'}
INTERFACES = [{'ifname': 'wt0', 'addr_info': [{'family': 'inet', 'local': '100.88.0.10'}]}]
EMAILS = ['test@example.invalid']


class ControlPlane:
    def __init__(self, rows=()):
        self.rows, self.calls, self.environments = copy.deepcopy(list(rows)), [], []

    def __call__(self, args, **kwargs):
        self.calls.append(args)
        self.environments.append(dict(kwargs['env']))
        assert kwargs['stdin'] == subprocess.DEVNULL
        assert args[-1] == '--json' and '--org' not in args
        if args[1:3] == ['ls', 'nodes']:
            return SimpleNamespace(returncode=0, stdout=json.dumps([
                {'name': REG['display_name'], 'org_id': 'test-org', 'status': 'Connected'}]), stderr='')
        assert args[3] == REG['external_node_id']
        if args[2] == 'ls':
            value = self.rows
        else:
            assert args[2] == 'open' and '--public' not in args
            port = int(args[4])
            value = {'port_id': 'nport-fixture-' + str(port), 'destination_port': port, 'protocol': 'HTTP',
                     'allow_public_unauthenticated': False, 'authorized_emails': EMAILS,
                     'endpoint': 'https://' + ('participant' if port == 8088 else 'management') + '.example.invalid'}
            self.rows.append(value)
        return SimpleNamespace(returncode=0, stdout=json.dumps(value), stderr='')


def prepare(tmp_path, plane, **kwargs):
    return links.prepare(tmp_path, REG, INTERFACES, 'test-only-private-api-key', EMAILS,
                         runner=plane, binary='/test-only/brev', **kwargs)


def test_exact_node_two_distinct_sso_links_and_key_never_persisted(tmp_path, monkeypatch):
    monkeypatch.setenv('HF_TOKEN', 'test-only-unrelated-model-key')
    monkeypatch.setenv('SRE_GITHUB_TOKEN', 'test-only-unrelated-source-key')
    plane = ControlPlane()
    result = prepare(tmp_path, plane)
    assert result == {'SRE_PUBLIC_URL': 'https://participant.example.invalid',
                      'SRE_MANAGEMENT_URL': 'https://management.example.invalid', 'SRE_BREV_BIND': '100.88.0.10'}
    creates = [call for call in plane.calls if call[2] == 'open']
    assert [call[4] for call in creates] == ['8088', '8089']
    assert all(call[call.index('--authorize') + 1] == EMAILS[0] for call in creates)
    assert all(env['BREV_API_KEY'] == 'test-only-private-api-key' for env in plane.environments)
    assert all('HF_TOKEN' not in env and 'SRE_GITHUB_TOKEN' not in env for env in plane.environments)
    receipt = tmp_path / 'brev-links.json'
    assert receipt.stat().st_mode & 0o077 == 0
    assert 'private-api-key' not in receipt.read_text()
    assert 'test-only-unrelated' not in receipt.read_text()
    assert all('private-api-key' not in str(call) for call in plane.calls)
    before = len(creates)
    assert prepare(tmp_path, plane) == result
    assert len([call for call in plane.calls if call[2] == 'open']) == before


@pytest.mark.parametrize('row', [
    {'destination_port': 8088, 'port_id': 'nport-unowned'},
    {'destination_port': 8089, 'port_id': 'nport-other-app'},
])
def test_existing_application_links_are_not_adopted_or_changed(tmp_path, row):
    plane = ControlPlane([row])
    with pytest.raises(RuntimeError, match='ownership'):
        prepare(tmp_path, plane)
    assert all(call[1:3] == ['ls', 'nodes'] or call[1:3] == ['ports', 'ls'] for call in plane.calls)
    assert not (tmp_path / 'brev-links.json').exists()


def test_public_route_or_extra_recipient_fails_readback(tmp_path):
    plane = ControlPlane()
    prepare(tmp_path, plane)
    plane.rows[0]['allow_public_unauthenticated'] = True
    with pytest.raises(RuntimeError, match='SSO'):
        prepare(tmp_path, plane)
    plane.rows[0]['allow_public_unauthenticated'] = False
    plane.rows[0]['authorized_emails'] = [*EMAILS, 'unexpected@example.invalid']
    with pytest.raises(RuntimeError, match='recipient'):
        prepare(tmp_path, plane)
    assert len([call for call in plane.calls if call[2] == 'open']) == 2


def test_lost_create_response_keeps_uncertainty_and_never_duplicates_or_logs_secret(tmp_path):
    plane = ControlPlane()
    def failed(args, **kwargs):
        if args[2] == 'open':
            return SimpleNamespace(returncode=1, stdout='', stderr='raw test-only-private-api-key')
        return plane(args, **kwargs)
    with pytest.raises(RuntimeError) as error:
        prepare(tmp_path, failed)
    assert 'private-api-key' not in str(error.value)
    saved = json.loads((tmp_path / 'brev-links.json').read_text())
    assert saved['pending_port'] == 8088
    with pytest.raises(RuntimeError, match='uncertain'):
        prepare(tmp_path, plane)
    assert all(call[1:3] == ['ls', 'nodes'] or call[1:3] == ['ports', 'ls'] for call in plane.calls)


@pytest.mark.parametrize('interfaces', [[], [{'ifname': 'eth0', 'addr_info': [{'family': 'inet', 'local': '100.88.0.10'}]}],
    [{'ifname': 'wt0', 'addr_info': [{'family': 'inet', 'local': '192.168.0.1'}]}]])
def test_no_guessing_overlay_interface_or_bind(interfaces):
    with pytest.raises(RuntimeError, match='wt0'):
        links.overlay_address(interfaces)


def test_partial_success_resumes_only_confirmed_owned_link(tmp_path):
    plane = ControlPlane()
    prepare(tmp_path, plane)
    receipt = tmp_path / 'brev-links.json'
    saved = json.loads(receipt.read_text())
    del saved['links']['management']
    del plane.rows[1]
    links.save(receipt, saved)
    prepare(tmp_path, plane)
    assert [call[4] for call in plane.calls if call[2] == 'open'] == ['8088', '8089', '8089']


def test_organization_or_recipient_changes_cannot_reuse_link_ownership(tmp_path):
    plane = ControlPlane()
    prepare(tmp_path, plane)
    with pytest.raises(RuntimeError, match='ownership/settings'):
        links.prepare(tmp_path, {**REG, 'org_id': 'other-org'}, INTERFACES, 'test-only', EMAILS,
                      runner=plane, binary='/test-only/brev')
    assert len([call for call in plane.calls if call[2] == 'open']) == 2


@pytest.mark.parametrize('status,location,passes', [
    (302, '/.pomerium/sign_in?test-only-state=1', True),
    (302, 'https://untrusted.example.invalid/.pomerium/sign_in', False),
    (302, 'http://participant.example.invalid/.pomerium/sign_in', False),
    (302, '/application', False), (503, '', False),
])
def test_anonymous_check_requires_same_origin_https_sso_redirect(tmp_path, monkeypatch, status, location, passes):
    plane = ControlPlane()
    prepare(tmp_path, plane)
    class Gateway:
        def open(self, request, **kwargs):
            assert request.get_header('Cookie') == ''
            assert request.get_header('Authorization') is None
            raise links.urllib.error.HTTPError(request.full_url, status, 'test-only gateway', {'Location': location}, None)
    monkeypatch.setattr(links.urllib.request, 'build_opener', lambda *args: Gateway())
    if passes:
        assert links.verify_sso(tmp_path / 'brev-links.json')['anonymous_sso_redirects_verified']
    else:
        with pytest.raises(RuntimeError, match='SSO'):
            links.verify_sso(tmp_path / 'brev-links.json')


def test_browser_integrity_denial_is_recorded_as_inconclusive_not_sso_success(tmp_path, monkeypatch):
    import io
    plane = ControlPlane()
    prepare(tmp_path, plane)
    class EdgeFilter:
        def open(self, request, **kwargs):
            raise links.urllib.error.HTTPError(request.full_url, 403, 'edge-filter',
                {'Server': 'cloudflare'}, io.BytesIO(b'error code: 1010\n'))
    monkeypatch.setattr(links.urllib.request, 'build_opener', lambda *args: EdgeFilter())
    result = links.verify_sso(tmp_path / 'brev-links.json')
    assert result['anonymous_sso_redirects_verified'] is False
    assert set(result['checks'].values()) == {'edge_filter_blocked_browser_check_required'}


def test_wrong_api_key_organization_stops_before_any_port_operation(tmp_path):
    calls = []
    def wrong_org(args, **kwargs):
        calls.append(args)
        assert args[1:3] == ['ls', 'nodes'] and '--org' not in args
        return SimpleNamespace(returncode=0, stdout=json.dumps([
            {'name': REG['display_name'], 'org_id': 'unexpected-org'}]), stderr='')
    with pytest.raises(RuntimeError, match='organization'):
        prepare(tmp_path, wrong_org)
    assert len(calls) == 1
    assert not (tmp_path / 'brev-links.json').exists()
