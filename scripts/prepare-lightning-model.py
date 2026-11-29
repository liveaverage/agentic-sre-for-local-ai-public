#!/usr/bin/env python3
"""Download the fixed Spark recipe, retaining provenance and refusing foreign model/service state."""
import argparse
import grp
import json
import os
import pwd
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def validate_weights(model, draft):
    for directory in [model, draft]:
        for name in ['config.json', 'hf_quant_config.json']:
            if not (directory / name).is_file():
                raise RuntimeError('Prepared model configuration is incomplete.')
    index = json.loads((model / 'model.safetensors.index.json').read_text())
    names = set(index['weight_map'].values())
    if not names or any(Path(n).name != n for n in names):
        raise RuntimeError('Unexpected target checkpoint shard index.')
    if any(not (model / n).is_file() or (model / n).stat().st_size == 0 for n in names):
        raise RuntimeError('Target checkpoint shards are incomplete.')
    if not (draft / 'model.safetensors').is_file() or (draft / 'model.safetensors').stat().st_size == 0:
        raise RuntimeError('DSpark checkpoint weights are incomplete.')


def installation_state(root=ROOT, service=None, require_owned=False):
    profile = json.loads((root / 'deploy/model/lightning.json').read_text())
    state = root / '.state'
    receipt = state / 'lightning-download.json'
    expected = {'root': str(root), 'model_id': profile['model_id'], 'revision': profile['revision'],
                'draft_id': profile['draft_id'], 'draft_revision': profile['draft_revision'], 'image': profile['image']}
    service = service or Path('/etc/systemd/system/sre-lightning-model.service')
    staged_text = ((root / 'deploy/model/lightning-model.service.in').read_text()
                   .replace('@USER@', pwd.getpwuid(os.getuid()).pw_name)
                   .replace('@GROUP@', grp.getgrgid(os.getgid()).gr_name).replace('@ROOT@', str(root)))
    if service.exists() and service.read_text() != staged_text:
        raise RuntimeError('An existing model unit differs from this deployment. No unit was overwritten.')
    if receipt.exists() and json.loads(receipt.read_text()) != expected:
        raise RuntimeError('Model recipe changed; inspect existing weights before downloading another profile.')
    if require_owned and (not receipt.is_file() or not service.is_file()):
        raise RuntimeError('Existing model unit lacks matching deployment provenance; no adoption was attempted.')
    return profile, expected, staged_text, service, receipt


def prepare(root=ROOT, home=None):
    home = home or Path.home()
    os.umask(0o077)
    profile, expected, staged_text, service, receipt = installation_state(root)
    state = root / '.state'
    directories = [home / 'models' / name for name in ['nemotron-3.5-lightning-nvfp4', 'nemotron-3.5-lightning-dspark']]
    for directory in directories:
        if directory.is_symlink() or (directory.exists() and not receipt.exists()):
            raise RuntimeError('Model destination already exists without this deployment provenance; no weights were changed.')
    # Record intended ownership before a resumable network download. This is not a readiness receipt.
    receipt.write_text(json.dumps(expected, indent=2) + '\n')
    receipt.chmod(0o600)
    env = dict(os.environ)
    for key in ['HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE']:
        env.pop(key, None)
    # The Xet client stalled on the final shards on the clean LaunchPad baseline. Use the
    # Hub's resumable HTTPS transport from the first byte; never mix Xet partials with HTTP.
    env.update(HF_HUB_DISABLE_TELEMETRY='1', DO_NOT_TRACK='1', HF_HUB_DISABLE_XET='1')
    for repo, revision, directory in [(profile['model_id'], profile['revision'], directories[0]),
                                       (profile['draft_id'], profile['draft_revision'], directories[1])]:
        subprocess.run([str(state / 'hf-venv/bin/hf'), 'download', repo, '--revision', revision,
                        '--local-dir', str(directory)], env=env, check=True)
    validate_weights(*directories)
    subprocess.run(['docker', 'pull', profile['image']], check=True)
    staged = state / 'lightning-model.service'
    staged.write_text(staged_text)
    subprocess.run(['sudo', '-n', 'install', '-m', '0644', str(staged), str(service)], check=True)
    subprocess.run(['sudo', '-n', 'systemctl', 'daemon-reload'], check=True)
    print('Pinned weights/image and owned unit prepared; no existing model was stopped or started.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-owned', action='store_true', help='Read-only validation of an interrupted deployment-owned model unit.')
    args = parser.parse_args()
    if args.check_owned:
        installation_state(require_owned=True)
        print('Existing model unit and pinned download provenance match this deployment.')
    else:
        prepare()
