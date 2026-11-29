#!/usr/bin/env python3
"""Run the pinned, already-downloaded Spark model. No downloads or model swap at boot."""

import json
import os
import platform
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def command(profile, home):
    model = home / 'models/nemotron-3.5-lightning-nvfp4'
    draft = home / 'models/nemotron-3.5-lightning-dspark'
    cache = home / '.cache/sre-lightning-vllm'
    if not all((folder / name).is_file() for folder in [model, draft] for name in ['config.json', 'hf_quant_config.json']):
        raise RuntimeError('Prepare the pinned Lightning and DSpark weights before starting the model service.')
    if not (model / 'model.safetensors.index.json').is_file() or not (draft / 'model.safetensors').is_file():
        raise RuntimeError('Prepared model weights are incomplete.')
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    return [
        'docker', 'run', '--rm', '--name', 'sre-lightning-model', '--gpus', 'all', '--ipc=host',
        '-p', '127.0.0.1:8000:8000',
        '-e', 'VLLM_NO_USAGE_STATS=1', '-e', 'DO_NOT_TRACK=1', '-e', 'HF_HUB_DISABLE_TELEMETRY=1',
        '-e', 'HF_HUB_OFFLINE=1', '-e', 'TRANSFORMERS_OFFLINE=1',
        '-v', f'{model}:/model:ro', '-v', f'{draft}:/draft:ro', '-v', f'{cache}:/root/.cache',
        '--entrypoint', 'vllm', profile['image'], 'serve', '/model',
        '--host', '0.0.0.0', '--port', '8000', '--served-model-name', profile['model_id'],
        '--max-model-len', str(profile['max_model_len']), '--max-num-seqs', str(profile['max_num_seqs']),
        '--max-num-batched-tokens', '4096', '--gpu-memory-utilization', str(profile['gpu_memory_utilization']),
        '--moe-backend', 'marlin', '--kv-cache-dtype', 'fp8', '--enable-prefix-caching',
        '--mamba-backend', 'flashinfer', '--mamba-cache-mode', 'align',
        '--reasoning-parser', 'nemotron_v3', '--tool-call-parser', 'qwen3_coder', '--enable-auto-tool-choice',
        '--default-chat-template-kwargs', json.dumps({'enable_thinking': profile['enable_thinking']}),
        '--speculative_config.model', '/draft',
        '--speculative_config.num_speculative_tokens', str(profile['speculative_tokens']),
    ]


def main():
    profile = json.loads((ROOT / 'deploy/model/lightning.json').read_text())
    if platform.system() != 'Linux' or platform.machine() != profile['architecture']:
        raise RuntimeError('This pinned serving recipe targets Linux aarch64 DGX Spark.')
    subprocess.run(['docker', 'image', 'inspect', profile['image']], check=True, stdout=subprocess.DEVNULL)
    args = command(profile, Path.home())
    os.execvp(args[0], args)


if __name__ == '__main__':
    main()
