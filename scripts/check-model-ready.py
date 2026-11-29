#!/usr/bin/env python3
"""Bounded readiness plus an actual structured tool call; never log model reasoning or credentials."""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify_call(response, model):
    if response.get('model') != model:
        raise RuntimeError('Inference response model does not match the pinned target.')
    calls = response['choices'][0]['message'].get('tool_calls', [])
    if (len(calls) != 1 or calls[0]['function']['name'] != 'report_ready'
            or json.loads(calls[0]['function']['arguments']) != {'ready': True}):
        raise RuntimeError('The local model did not produce the expected structured tool call.')


def wait_for_model(opener, model):
    deadline = time.monotonic() + 1800
    while True:
        try:
            with opener.open('http://127.0.0.1:8000/v1/models', timeout=5) as response:
                advertised = json.load(response)
            if [x['id'] for x in advertised['data']] != [model]:
                raise RuntimeError('Unexpected model identity on loopback port 8000; setup will not adopt it.')
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if isinstance(error, urllib.error.HTTPError) and error.code not in [502, 503]:
                raise RuntimeError(f'Unexpected inference readiness HTTP status: {error.code}') from None
            if time.monotonic() >= deadline:
                raise RuntimeError('Local inference did not become ready within 30 minutes; inspect the model journal.') from None
            time.sleep(3)


def main():
    model = json.loads((ROOT / 'deploy/model/lightning.json').read_text())['model_id']
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    wait_for_model(opener, model)
    body = {'model': model, 'messages': [{'role': 'user', 'content':
            'Call report_ready with ready=true. This is a local inference setup check.'}],
            'tools': [{'type': 'function', 'function': {'name': 'report_ready', 'parameters': {
                'type': 'object', 'properties': {'ready': {'type': 'boolean'}},
                'required': ['ready'], 'additionalProperties': False}}}],
            'tool_choice': {'type': 'function', 'function': {'name': 'report_ready'}},
            'max_tokens': 512, 'temperature': 0}
    request = urllib.request.Request('http://127.0.0.1:8000/v1/chat/completions',
                                     data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    with opener.open(request, timeout=300) as response:
        result = json.load(response)
    verify_call(result, model)
    receipt = {'model': model, 'tool_call': 'report_ready', 'verified': True, 'checked_at': time.time()}
    (ROOT / '.state/model-readiness.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print('Pinned local model identity and real structured tool call verified.')


if __name__ == '__main__':
    main()
