"""The native image builder must never receive a CA key or other project state."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_native', ROOT / 'scripts/prepare-native-agent.py')
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)


@pytest.fixture
def tls(tmp_path):
    folder = tmp_path / 'tls'
    folder.mkdir()
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-keyout', str(folder / 'ca-key.pem'), '-out', str(folder / 'ca.pem'),
                    '-days', '1', '-subj', '/CN=Test deployment CA'],
                   check=True, capture_output=True)
    return folder


def test_build_context_excludes_adjacent_keys_and_runtime_state(tmp_path, tls):
    (tmp_path / 'provider-key').write_text('must-never-reach-the-builder')
    dockerfile = native.trusted_image_context(tmp_path, tls / 'ca.pem')
    files = list(dockerfile.parent.rglob('*'))
    assert {p.name for p in files} == {'Dockerfile', 'local-sre-demo.crt'}
    assert (dockerfile.parent / 'local-sre-demo.crt').read_bytes() == (tls / 'ca.pem').read_bytes()
    assert all('PRIVATE KEY' not in p.read_text() for p in files)
    assert all('must-never-reach-the-builder' not in p.read_text() for p in files)


def test_build_context_rejects_combined_private_key_and_unknown_existing_context(tmp_path, tls):
    public = (tls / 'ca.pem').read_text()
    (tls / 'ca.pem').write_text(public + (tls / 'ca-key.pem').read_text())
    with pytest.raises(RuntimeError, match='only a public CA'):
        native.trusted_image_context(tmp_path, tls / 'ca.pem')
    assert not (tmp_path / 'native-image').exists()
    (tls / 'ca.pem').write_text(public)
    (tmp_path / 'native-image').mkdir()
    (tmp_path / 'native-image' / 'unexpected-secret').write_text('preserve')
    with pytest.raises(FileExistsError):
        native.trusted_image_context(tmp_path, tls / 'ca.pem')
    assert (tmp_path / 'native-image' / 'unexpected-secret').read_text() == 'preserve'
