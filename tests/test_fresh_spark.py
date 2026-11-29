"""Fresh-target entry point, access configuration and inference/weight trust boundaries."""
import importlib.util
import copy
import io
import http.client
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


fresh = module('fresh_spark', 'provision-spark.py')
ready = module('model_ready', 'check-model-ready.py')
weights = module('model_download', 'prepare-lightning-model.py')
native = module('native_prepare', 'prepare-native-agent.py')


@pytest.mark.parametrize(('product', 'family', 'expected'), [
    ('NVIDIA_DGX_Spark', None, True),
    ('GX10', 'DGX Spark', True),
    ('PGX', '  NVIDIA_DGX_Spark  ', True),
    ('GX10', None, False),
    ('Virtual DGX Spark', 'Other', False),
    ('DGX Station', 'DGX Station', False),
])
def test_spark_firmware_accepts_oem_product_names(tmp_path, product, family, expected):
    (tmp_path / 'product_name').write_text(product + '\n')
    if family is not None:
        (tmp_path / 'product_family').write_text(family + '\n')
    assert fresh.is_spark_family(tmp_path) is expected


def test_launchable_plan_is_read_only_and_includes_inference():
    result = subprocess.run(['bash', str(ROOT / 'deploy/launchable/setup.sh'), '--plan'],
                            text=True, capture_output=True, check=True)
    plan = json.loads(result.stdout)
    assert plan['model']['model_id'] == 'nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4'
    assert plan['model']['draft_id'].endswith('-DSpark')
    assert '@sha256:' in plan['model']['image']
    assert (plan['default_incidents'], plan['model_investigation_slots']) == (3, 1)
    assert plan['ubuntu_releases'] == {'24.04': 'noble', '26.04': 'resolute'}


def test_generated_private_tls_chain_passes_strict_verification_and_requires_its_exact_ip(tmp_path):
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    setup = scripts / 'prepare-agent-tls.sh'
    shutil.copyfile(ROOT / 'scripts/prepare-agent-tls.sh', setup)
    subprocess.run(['bash', str(setup)], env={**os.environ, 'SRE_PRIVATE_IP': '172.17.0.1'},
                   check=True, capture_output=True)
    verify = ['openssl', 'verify', '-x509_strict', '-purpose', 'sslserver', '-CAfile',
              str(tmp_path / '.state/tls/ca.pem'), '-verify_ip']
    cert = str(tmp_path / '.state/tls/server.pem')
    subprocess.run([*verify, '172.17.0.1', cert], check=True, capture_output=True)
    assert subprocess.run([*verify, '172.17.0.2', cert], capture_output=True).returncode != 0


def test_private_tls_host_source_is_an_exact_verified_local_address(monkeypatch):
    monkeypatch.setattr(native.subprocess, 'check_output', lambda args, **kw: json.dumps(
        [{'prefsrc': '172.16.0.220'}] if 'route' in args else
        [{'addr_info': [{'local': '172.16.0.220'}, {'local': '172.17.0.1'}, {'local': '127.0.0.1'}]}]))
    assert native.private_host_source({}) == '172.16.0.220'
    assert native.private_host_source({'SRE_HOST_SOURCE_IP': '172.17.0.1'}) == '172.17.0.1'
    for address in ['172.16.0.221', '127.0.0.1', '8.8.8.8', '100.64.1.2']:
        with pytest.raises(RuntimeError, match='exact local'):
            native.private_host_source({'SRE_HOST_SOURCE_IP': address})


@pytest.mark.parametrize('version,codename', [('24.04', 'noble'), ('26.04', 'resolute')])
def test_fresh_ubuntu_release_selects_its_own_package_repository(monkeypatch, version, codename):
    monkeypatch.setattr(fresh.platform, 'freedesktop_os_release', lambda: {
        'ID': 'ubuntu', 'VERSION_ID': version, 'VERSION_CODENAME': codename})
    assert fresh.ubuntu_codename() == codename


@pytest.mark.parametrize('release', [
    {'ID': 'debian', 'VERSION_ID': '26.04', 'VERSION_CODENAME': 'resolute'},
    {'ID': 'ubuntu', 'VERSION_ID': '22.04', 'VERSION_CODENAME': 'jammy'},
    {'ID': 'ubuntu', 'VERSION_ID': '26.10', 'VERSION_CODENAME': 'stonking'},
    {'ID': 'ubuntu', 'VERSION_ID': '26.04', 'VERSION_CODENAME': 'noble'},
])
def test_fresh_ubuntu_release_rejects_unknown_or_inconsistent_images(monkeypatch, release):
    monkeypatch.setattr(fresh.platform, 'freedesktop_os_release', lambda: release)
    with pytest.raises(RuntimeError, match='Ubuntu'):
        fresh.ubuntu_codename()


def test_default_fresh_profile_keeps_credentials_out_of_controller_configuration():
    env = fresh.configuration({'PATH': '/usr/bin', 'SRE_GITHUB_TOKEN': 'test-only', 'HF_TOKEN': 'test-only'})
    assert 'SRE_GITHUB_TOKEN' not in env
    assert env['SRE_LANES'] == '3' and env['SRE_ENABLE_ADVANCED'] == '1'
    assert env['SRE_AGENT_CONCURRENCY'] == '1'
    persisted = native.controller_configuration(env)
    assert persisted['SRE_LANES'] == '3'
    assert 'HF_TOKEN' not in persisted and 'SRE_GITHUB_TOKEN' not in persisted
    assert 'SRE_BREV_BIND' not in persisted


@pytest.mark.parametrize('bad', [
    {'SRE_MODEL_NAME': 'another-model'}, {'SRE_RUNTIME': 'docker'},
    {'SRE_AGENT_CONCURRENCY': '3'}, {'SRE_LANES': '4'},
    {'SRE_PUBLIC_URL': 'https://guest.example'},
    {'SRE_BREV_BIND': '100.90.1.2'},
])
def test_fresh_recipe_does_not_silently_accept_a_different_qualified_profile(bad):
    with pytest.raises((RuntimeError, ValueError)):
        fresh.configuration(bad)


def test_exact_brev_origins_persist_with_three_incident_profile():
    env = fresh.configuration({'SRE_PUBLIC_URL': 'https://guest.example/',
                               'SRE_MANAGEMENT_URL': 'https://management.example',
                               'SRE_BREV_BIND': '100.90.1.2'})
    persisted = native.controller_configuration(env)
    assert persisted['SRE_PUBLIC_URL'] == 'https://guest.example'
    assert persisted['SRE_ALLOWED_HOSTS'] == '127.0.0.1,localhost,guest.example,management.example'
    assert 'https://management.example' in persisted['SRE_ALLOWED_ORIGINS'].split(',')


@pytest.mark.parametrize('url', ['http://guest.example', 'https://*.example', 'https://u:p@guest.example',
                                'https://guest.example/path', 'https://guest.example/?secret=x',
                                'https://guest.example:8443', 'https://guest.example\n',
                                'https://management.example'])
def test_brev_access_rejects_ambiguous_or_broad_route_configuration(url):
    with pytest.raises((RuntimeError, ValueError)):
        fresh.configuration({'SRE_PUBLIC_URL': url, 'SRE_MANAGEMENT_URL': 'https://management.example',
                             'SRE_BREV_BIND': '100.90.1.2'})


def test_model_readiness_requires_matching_model_and_exact_tool_result():
    model = 'test-only-model'
    response = {'model': model, 'choices': [{'message': {'tool_calls': [
        {'function': {'name': 'report_ready', 'arguments': '{"ready":true}'}}]}}]}
    ready.verify_call(response, model)
    with pytest.raises(RuntimeError, match='model'):
        ready.verify_call(response, 'unexpected-model')
    response['choices'][0]['message']['tool_calls'][0]['function']['arguments'] = '{"ready":false}'
    with pytest.raises(RuntimeError, match='structured'):
        ready.verify_call(response, model)


def test_model_warmup_retries_docker_connection_resets_but_still_requires_exact_identity(monkeypatch):
    results = iter([ConnectionResetError('warming'), http.client.RemoteDisconnected('warming'),
                    io.BytesIO(b'{"data":[{"id":"expected"}]}')])
    waits = []

    def open_response(*args, **kwargs):
        value = next(results)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(ready.time, 'sleep', waits.append)
    ready.wait_for_model(SimpleNamespace(open=open_response), 'expected')
    assert waits == [3, 3]
    with pytest.raises(RuntimeError, match='Unexpected model identity'):
        ready.wait_for_model(SimpleNamespace(open=lambda *a, **k: io.BytesIO(
            b'{"data":[{"id":"wrong-model"}]}')), 'expected')


def test_model_warmup_connection_resets_cannot_extend_the_startup_deadline(monkeypatch):
    ticks = iter([0, 1801])
    monkeypatch.setattr(ready.time, 'monotonic', lambda: next(ticks))
    with pytest.raises(RuntimeError, match='30 minutes'):
        ready.wait_for_model(SimpleNamespace(open=lambda *a, **k: (_ for _ in ()).throw(
            ConnectionResetError('warming'))), 'expected')


def test_incomplete_checkpoint_shards_cannot_be_marked_prepared(tmp_path):
    model, draft = tmp_path / 'model', tmp_path / 'draft'
    for directory in [model, draft]:
        directory.mkdir()
        for filename in ['config.json', 'hf_quant_config.json']:
            (directory / filename).write_text('{}')
    (model / 'model.safetensors.index.json').write_text('{"weight_map":{"a":"part.safetensors"}}')
    (draft / 'model.safetensors').write_bytes(b'test-only')
    with pytest.raises(RuntimeError, match='shards'):
        weights.validate_weights(model, draft)
    (model / 'part.safetensors').write_bytes(b'test-only')
    weights.validate_weights(model, draft)
    (model / 'model.safetensors.index.json').write_text('{"weight_map":{"a":"../part.safetensors"}}')
    with pytest.raises(RuntimeError, match='shard index'):
        weights.validate_weights(model, draft)


def test_stopped_model_retry_requires_exact_unit_and_download_provenance(tmp_path):
    root = tmp_path / 'source'
    (root / 'deploy/model').mkdir(parents=True)
    (root / '.state').mkdir()
    for filename in ['lightning.json', 'lightning-model.service.in']:
        (root / 'deploy/model' / filename).write_bytes((ROOT / 'deploy/model' / filename).read_bytes())
    unit = tmp_path / 'sre-lightning-model.service'
    _, expected, text, _, receipt = weights.installation_state(root, service=unit)
    unit.write_text(text)
    with pytest.raises(RuntimeError, match='provenance'):
        weights.installation_state(root, service=unit, require_owned=True)
    receipt.write_text(json.dumps(expected))
    weights.installation_state(root, service=unit, require_owned=True)
    receipt.write_text(json.dumps({**expected, 'root': '/unrelated/deployment'}))
    with pytest.raises(RuntimeError, match='recipe changed'):
        weights.installation_state(root, service=unit, require_owned=True)
    receipt.write_text(json.dumps(expected))
    unit.write_text(text.replace('serve-lightning.sh', 'unrelated-model.sh'))
    with pytest.raises(RuntimeError, match='unit differs'):
        weights.installation_state(root, service=unit, require_owned=True)


def test_download_does_not_promote_a_tampered_runtime_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(fresh.urllib.request, 'urlopen', lambda *a, **k: io.BytesIO(b'tampered-archive'))
    target = tmp_path / 'node.tar.xz'
    with pytest.raises(RuntimeError, match='checksum'):
        fresh.fetch('https://example.invalid/node', target, '0' * 64)
    assert not target.exists()


def test_existing_prepared_deployment_uses_recovery_without_installs(tmp_path, monkeypatch):
    state = tmp_path / '.state'
    state.mkdir(mode=0o700)
    (state / 'prepared-agent-runtime.json').write_text('{}')
    monkeypatch.setattr(fresh, 'STATE', state)
    monkeypatch.setattr(fresh.os, 'getuid', lambda: state.stat().st_uid)
    monkeypatch.setattr(sys, 'argv', ['provision-spark.py'])
    calls = []
    monkeypatch.setattr(fresh.subprocess, 'run', lambda args, **kwargs: calls.append(args))
    monkeypatch.setattr(fresh, 'check_platform', lambda: pytest.fail('Must not provision a prepared host'))
    monkeypatch.setattr(fresh, 'configuration', lambda env: pytest.fail('Must preserve existing selection'))
    fresh.main()
    assert calls == [['bash', 'scripts/demo.sh', 'start', '--offline']]


def test_uncertain_native_setup_is_not_replayed(tmp_path, monkeypatch):
    monkeypatch.setattr(fresh, 'STATE', tmp_path)
    (tmp_path / 'native-setup-inflight').touch()
    with pytest.raises(RuntimeError, match='interrupted'):
        fresh.check_fresh({'SRE_ACCEPT_THIRD_PARTY_SOFTWARE': '1'})


def test_fresh_setup_demands_explicit_software_acceptance():
    with pytest.raises(RuntimeError, match='SRE_ACCEPT_THIRD_PARTY_SOFTWARE'):
        fresh.check_fresh({})


def launchpad_proxy():
    return {'Name': '/launchpad-traefik', 'Id': 'proxy-id', 'Image': 'sha256:original',
            'State': {'Running': True, 'StartedAt': 'original-start'},
            'Config': {'Image': 'traefik:v3.7.1', 'Env': [],
                       'Labels': {'org.opencontainers.image.vendor': 'Traefik Labs'},
                       'Cmd': ['--api.dashboard=false', '--entrypoints.web.address=:30081',
                               '--providers.docker=true', '--providers.docker.exposedbydefault=false']},
            'HostConfig': {'NetworkMode': 'host'},
            'Mounts': [{'Source': '/var/run/docker.sock', 'Destination': '/var/run/docker.sock', 'RW': False}]}


def test_launchpad_preservation_requires_explicit_opt_in_and_one_known_container(monkeypatch):
    monkeypatch.setattr(fresh.subprocess, 'run', lambda args, **kw: subprocess.CompletedProcess(
        args, 0, stdout='proxy-id\n' if 'ps' in args else ''))
    monkeypatch.setattr(fresh.subprocess, 'check_output', lambda args, **kw: json.dumps(
        [launchpad_proxy()] if 'inspect' in args else {'nvidia': {}}))
    with pytest.raises(RuntimeError, match='idle Docker'):
        fresh.check_docker_baseline({})
    baseline = fresh.check_docker_baseline({'SRE_PRESERVE_LAUNCHPAD_PROXY': '1'})
    assert baseline == [{'Id': 'proxy-id', 'Image': 'sha256:original', 'StartedAt': 'original-start'}]
    fresh.verify_docker_baseline(baseline)
    changed = launchpad_proxy()
    changed['State']['StartedAt'] = 'restarted'
    monkeypatch.setattr(fresh.subprocess, 'check_output', lambda *a, **kw: json.dumps([changed]))
    with pytest.raises(RuntimeError, match='changed or restarted'):
        fresh.verify_docker_baseline(baseline)
    monkeypatch.setattr(fresh.subprocess, 'run', lambda args, **kw: subprocess.CompletedProcess(
        args, 0, stdout='proxy-id\nunrelated-id\n'))
    with pytest.raises(RuntimeError, match='idle Docker'):
        fresh.check_docker_baseline({'SRE_PRESERVE_LAUNCHPAD_PROXY': '1'})


@pytest.mark.parametrize('section,key,value', [
    ('Config', 'Cmd', ['--providers.docker.exposedbydefault=true']),
    ('Config', 'Env', ['TRAEFIK_PROVIDERS_DOCKER_EXPOSEDBYDEFAULT=true']),
    ('Config', 'Env', ['NVIDIA_VISIBLE_DEVICES=all']),
    ('HostConfig', 'Privileged', True), ('HostConfig', 'Devices', [{'PathOnHost': '/dev/nvidia0'}]),
    ('HostConfig', 'DeviceRequests', [{'Capabilities': [['gpu']]}]),
])
def test_launchpad_proxy_does_not_adopt_unsafe_or_accelerated_workloads(section, key, value):
    container = copy.deepcopy(launchpad_proxy())
    container[section][key] = value
    with pytest.raises(RuntimeError, match='proxy'):
        fresh.launchpad_proxy_snapshot(container)


def test_launchpad_proxy_rejects_duplicate_exposure_flags_and_writable_socket():
    container = launchpad_proxy()
    container['Config']['Cmd'].append('--providers.docker.exposedbydefault=true')
    with pytest.raises(RuntimeError, match='duplicate'):
        fresh.launchpad_proxy_snapshot(container)
    container = launchpad_proxy()
    container['Mounts'][0]['RW'] = True
    with pytest.raises(RuntimeError, match='proxy'):
        fresh.launchpad_proxy_snapshot(container)


def test_native_policy_gate_rejects_external_egress_and_extra_writable_paths():
    config = {'platform_toolsets': {'api_server': ['mcp-sre'], 'cli': ['mcp-sre']},
              'tools': {'tool_search': {'enabled': 'off'}},
              'agent': {'disabled_toolsets': ['web', 'browser', 'terminal', 'file', 'code_execution',
                  'vision', 'image_gen', 'skills', 'todo', 'memory', 'session_search', 'delegation',
                  'cronjob', 'audio', 'nemoclaw']}}
    policy = {'process': {'run_as_user': 'sandbox', 'run_as_group': 'sandbox'},
              'filesystem_policy': {'read_write': ['/sandbox', '/tmp']}, 'network_policies': {}}
    for name, host, port, protocol in [('managed_inference', 'inference.local', 443, 'rest'),
                ('mcp_bridge_sre', '172.17.0.1', 9443, 'mcp'),
                ('native_hosted_inference', '172.17.0.1', 9444, 'rest')]:
        policy['network_policies'][name] = {'endpoints': [{'host': host, 'port': port,
            'protocol': protocol, 'enforcement': 'enforce', 'allowed_ips': ['172.17.0.1']}]}
    native.verify_native_boundaries(config, policy, '172.17.0.1')
    for disclosure in ['on', 'auto', False, None]:
        config['tools']['tool_search']['enabled'] = disclosure
        with pytest.raises(RuntimeError, match='disclosure'):
            native.verify_native_boundaries(config, policy, '172.17.0.1')
    config['tools']['tool_search']['enabled'] = 'off'
    policy['filesystem_policy']['read_write'].append('/home')
    with pytest.raises(RuntimeError, match='filesystem'):
        native.verify_native_boundaries(config, policy, '172.17.0.1')
    policy['filesystem_policy']['read_write'].remove('/home')
    policy['network_policies']['native_hosted_inference']['endpoints'][0]['host'] = 'hosted.example'
    with pytest.raises(RuntimeError, match='destination'):
        native.verify_native_boundaries(config, policy, '172.17.0.1')


def test_brev_setup_credentials_are_not_general_installer_or_controller_environment(tmp_path, monkeypatch):
    env = fresh.configuration({'PATH': '/usr/bin', 'SRE_BREV_AUTO_LINKS': '1',
                               'SRE_BREV_API_KEY': 'test-only-port-key', 'BREV_API_KEY': 'test-only-old-key',
                               'SRE_GITHUB_DEPLOY_KEY': 'test-only-source-key'})
    assert not {'SRE_BREV_API_KEY', 'BREV_API_KEY', 'SRE_GITHUB_DEPLOY_KEY'} & env.keys()
    persisted = native.controller_configuration(env)
    assert not {'SRE_BREV_API_KEY', 'BREV_API_KEY', 'SRE_BREV_AUTO_LINKS'} & persisted.keys()
    monkeypatch.setattr(fresh, 'STATE', tmp_path)
    installer = fresh.Installer(env, brev_api_key='test-only-port-key')
    calls = []
    def helper(args, **kwargs):
        calls.append((args, kwargs))
        assert kwargs['env']['BREV_API_KEY'] == 'test-only-port-key'
        return SimpleNamespace(returncode=0, stdout=json.dumps({
            'SRE_PUBLIC_URL': 'https://participant.example.invalid',
            'SRE_MANAGEMENT_URL': 'https://management.example.invalid', 'SRE_BREV_BIND': '100.88.0.10'}))
    monkeypatch.setattr(fresh.subprocess, 'run', helper)
    installer.configure_brev_links()
    assert len(calls) == 1 and installer.brev_api_key == ''
    assert 'BREV_API_KEY' not in installer.env
    assert installer.env['SRE_ALLOWED_HOSTS'].endswith('participant.example.invalid,management.example.invalid')
    assert 'test-only-port-key' not in json.dumps(installer.journal)
