import importlib.util
import json
import sqlite3
import tarfile
from pathlib import Path

import pytest

from local_sre.server import browser_bind_address

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('demo_flow', ROOT / 'scripts/demo-flow.py')
flow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flow)


def test_environment_is_literal_and_rejects_shared_file(tmp_path):
    path = tmp_path / 'service.env'
    path.write_text('SRE_MODEL_NAME="$(touch /tmp/sre-must-never-run)"\n')
    path.chmod(0o600)
    assert flow.load_environment(path)['SRE_MODEL_NAME'] == '$(touch /tmp/sre-must-never-run)'
    path.chmod(0o644)
    with pytest.raises(RuntimeError, match='owner-only'):
        flow.load_environment(path)


def test_rehearsal_refuses_uncertain_work(tmp_path):
    with sqlite3.connect(tmp_path / 'control.sqlite3') as db:
        db.execute('CREATE TABLE state (id INTEGER, body TEXT)')
        db.execute('INSERT INTO state VALUES (1, ?)', (json.dumps({'jobs': {'old': {'status': 'unknown'}}}),))
    with pytest.raises(RuntimeError, match='uncertain'):
        flow.quiescent(tmp_path)


def test_brev_bind_is_exact_and_assigned_to_wt0(monkeypatch):
    calls = []
    def inspect(args, **kwargs):
        calls.append(args)
        return json.dumps([{'addr_info': [{'local': '100.86.202.17'}]}])
    monkeypatch.setattr('local_sre.server.subprocess.check_output', inspect)
    assert browser_bind_address('') is None
    for bad in ['0.0.0.0', '127.0.0.1', '192.168.0.113', '::', '8.8.8.8']:
        with pytest.raises(ValueError):
            browser_bind_address(bad)
    assert calls == []
    assert browser_bind_address('100.86.202.17') == '100.86.202.17'
    assert calls == [['ip', '-j', '-4', 'address', 'show', 'dev', 'wt0']]
    assert browser_bind_address('100.86.202.18') is None


def test_offline_overlay_loss_retains_loopback_only(monkeypatch):
    def missing(*args, **kwargs):
        raise OSError('No interface while offline')
    monkeypatch.setattr('local_sre.server.subprocess.check_output', missing)
    assert browser_bind_address('100.86.202.17') is None


def test_source_handoff_retains_image_pins_without_runtime_secrets(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('package_handoff', ROOT / 'scripts/package-handoff.py')
    handoff = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(handoff)
    deploy = tmp_path / 'deploy'
    deploy.mkdir()
    lock = (ROOT / 'deploy/images.lock.env').read_bytes()
    (deploy / 'images.lock.env').write_bytes(lock)
    (deploy / 'service.env').write_text('SRE_MODEL_API_KEY=test-only-not-a-credential\n')
    state = tmp_path / '.state'
    state.mkdir()
    (state / 'presenter-password').write_text('test-only-private-state\n')
    monkeypatch.setattr(handoff, 'ROOT', tmp_path)

    handoff.main()

    archive_path, = (tmp_path / 'dist').glob('*.tar.gz')
    with tarfile.open(archive_path) as archive:
        assert archive.extractfile('sre-on-local-ai/deploy/images.lock.env').read() == lock
        assert not any(name.endswith('service.env') or '/.state/' in name for name in archive.getnames())
