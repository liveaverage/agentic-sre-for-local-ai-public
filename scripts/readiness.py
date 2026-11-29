#!/usr/bin/env python3
"""Read-only readiness evidence. This never opens admission or auto-approves a repair."""
import asyncio
import json
import os
import time
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[1]


async def main():
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8089', trust_env=False, timeout=15) as client:
        login = await client.post('/api/admin/login', json={'password': (ROOT / '.state/presenter-password').read_text().strip()})
        login.raise_for_status()
        state = await client.get('/api/admin/state')
        state.raise_for_status()
        body = state.json()
        if body['admission_open'] or any(l['active_id'] for l in body['lanes']):
            raise RuntimeError('Close admission and end active turns before declaring the prepared stack ready.')
        evidence = await client.get('/api/admin/lanes/lane-1/evidence')
        evidence.raise_for_status()
        report = {'at': time.time(), 'admission_open': False, 'active_participants': 0,
                  'lane_count': len(body['lanes']), 'scenario_status': evidence.json()['status'],
                  'public_link': os.environ.get('SRE_PUBLIC_URL', 'http://127.0.0.1:8088'),
                  'scope': 'Authenticated controller readback. Real inference/recovery is a separate rehearsal.'}
        (ROOT / '.state/readiness.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report))


if __name__ == '__main__':
    asyncio.run(main())
