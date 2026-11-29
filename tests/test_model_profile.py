"""Check the prepared launcher boundary without starting Docker or downloading weights."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('serve_lightning', ROOT / 'scripts/serve-lightning.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def test_lightning_launcher_retains_loopback_offline_and_read_only_weights(tmp_path):
    for directory in ['nemotron-3.5-lightning-nvfp4', 'nemotron-3.5-lightning-dspark']:
        folder = tmp_path / 'models' / directory
        folder.mkdir(parents=True)
        for name in ['config.json', 'hf_quant_config.json']:
            (folder / name).write_text('{}')
    (tmp_path/'models/nemotron-3.5-lightning-nvfp4/model.safetensors.index.json').write_text('{}')
    (tmp_path/'models/nemotron-3.5-lightning-dspark/model.safetensors').touch()
    profile = json.loads((ROOT/'deploy/model/lightning.json').read_text())
    cmd = launcher.command(profile, tmp_path)
    assert cmd[cmd.index('-p')+1] == '127.0.0.1:8000:8000'
    assert 'HF_HUB_OFFLINE=1' in cmd and 'TRANSFORMERS_OFFLINE=1' in cmd
    assert 'VLLM_NO_USAGE_STATS=1' in cmd
    assert str(tmp_path/'models/nemotron-3.5-lightning-nvfp4')+':/model:ro' in cmd
    assert str(tmp_path/'models/nemotron-3.5-lightning-dspark')+':/draft:ro' in cmd
    assert not any('/var/run/docker.sock' in arg for arg in cmd)
    assert cmd[cmd.index('--served-model-name')+1] == profile['model_id']
    assert cmd[cmd.index('--max-model-len')+1] == '65536'
    assert json.loads(cmd[cmd.index('--default-chat-template-kwargs') + 1]) == {'enable_thinking': False}
    assert '@sha256:' in profile['image'] and len(profile['revision']) == len(profile['draft_revision']) == 40


def test_lightning_boot_never_downloads_missing_weights(tmp_path):
    with pytest.raises(RuntimeError, match='Prepare the pinned'):
        launcher.command({}, tmp_path)
