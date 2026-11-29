#!/usr/bin/env python3
"""Exercise real self-service batches against a prepared, idle booth host.

Uses real guest/controller HTTP, native runs and application repairs. Scripted approvals
exclude human think time. Loopback cookie replay models the HTTPS relay's backend hop;
this does not attest browser SSO, QR scanning, WAN isolation or a physical reboot.
Requires the Lightning fresh-install service and configured HTTPS relay profile;
run only with no real attendees.
"""
import argparse
import asyncio
from contextlib import AsyncExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import parse_qs, urlsplit

import httpx


def model_service():
    output = subprocess.check_output(
        ['systemctl', 'show', 'sre-lightning-model.service',
         '--property=MainPID,NRestarts,ActiveState'], text=True)
    return dict(line.split('=', 1) for line in output.splitlines() if '=' in line)


def resource_sample():
    memory = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
    listeners = subprocess.check_output(['ss', '-lntp'], text=True)
    match = next((re.search(r'pid=([0-9]+)', line) for line in listeners.splitlines()
                  if '127.0.0.1:8090 ' in line), None)
    return {'at': time.time(), 'available_GiB': round(int(memory['MemAvailable'].split()[0]) / 1024**2, 3),
            'controller_fds': len(list(Path('/proc', match.group(1), 'fd').iterdir())) if match else None}


async def qualify(root, batches):
    os.umask(0o077)
    started = time.time()
    receipt = {'started_at': started, 'requested_batches': batches, 'guests_per_batch': 3,
               'status': 'running', 'batches': [], 'samples': [],
               'harness_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               'scope': 'Real backend guest HTTP and local inference; scripted approvals; excludes browser SSO/QR, human think time and WAN/reboot.'}
    path = root / '.state' / f'attendee-batches-{int(started)}.json'
    before = model_service()
    if before['ActiveState'] != 'active' or before['MainPID'] == '0' or before['NRestarts'] != '0':
        raise RuntimeError('Qualification requires an active model with zero prior automatic restarts.')
    model_name = json.loads((root / 'deploy/model/lightning.json').read_text())['model_id']
    stop_sampling = asyncio.Event()

    async with httpx.AsyncClient(base_url='http://127.0.0.1:8089', trust_env=False, timeout=30) as admin:
        async def call(client, endpoint, body=None, method=None):
            if method == 'DELETE':
                response = await client.delete(endpoint)
            else:
                response = await (client.get(endpoint) if body is None else client.post(endpoint, json=body))
            response.raise_for_status()
            return response.json()

        async def until(predicate, seconds=180):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                view = await call(admin, '/api/admin/state')
                if any(lane['status'] in ['blocked', 'needs_review'] for lane in view['lanes']):
                    raise RuntimeError('A scenario requires presenter review; preserve its quarantine.')
                if predicate(view):
                    return view
                await asyncio.sleep(.3)
            raise RuntimeError('Attendee qualification exceeded its bounded wait.')

        login = await call(admin, '/api/admin/login', {'password': (root / '.state/presenter-password').read_text().strip()})
        admin.headers['X-CSRF-Token'] = login['csrf']
        initial = await call(admin, '/api/admin/state')
        if initial['admission_open'] or any(lane['active_id'] for lane in initial['lanes']):
            raise RuntimeError('Close admission and end all real attendee turns before qualification.')
        if len(initial['lanes']) != 3 or initial['agent_concurrency'] != 1:
            raise RuntimeError('Qualification requires exactly three application slots and one model slot.')

        async def sample():
            while not stop_sampling.is_set():
                value = resource_sample()
                view = await call(admin, '/api/admin/state')
                value['running_model_slots'] = sum(lane.get('model_slot') == 'running' for lane in view['lanes'])
                value['queued_model_slots'] = sum(lane.get('model_slot') == 'queued' for lane in view['lanes'])
                display = await call(admin, '/monitor/api/display')
                value['metrics'] = {key: display['metrics'].get(key) for key in [
                    'sampled_at', 'gpu_name', 'gpu_utilization', 'gpu_memory_used_mb',
                    'decode_tokens_per_second', 'active_model', 'model_identity_status',
                ]}
                receipt['samples'].append(value)
                path.write_text(json.dumps(receipt, indent=2))
                try:
                    await asyncio.wait_for(stop_sampling.wait(), timeout=2)
                except TimeoutError:
                    pass

        sampling = None
        try:
            await call(admin, '/api/admin/mode', {'mode': 'remote'})
            await call(admin, '/api/admin/auto-accept', {'enabled': True})
            sampling = asyncio.create_task(sample())
            for batch_number in range(1, batches + 1):
                await until(lambda view: all(lane['status'] == 'incident_ready' and not lane['active_id']
                                             for lane in view['lanes']))
                async with AsyncExitStack() as stack:
                    guests = [await stack.enter_async_context(httpx.AsyncClient(
                        base_url='http://127.0.0.1:8088', trust_env=False, timeout=20)) for _ in range(4)]
                    participants = []
                    scenario_ids = ['database_address', 'proxy_port', 'database_stopped']
                    for index, guest in enumerate(guests):
                        view = await call(admin, '/api/admin/state')
                        key = parse_qs(urlsplit(view['lanes'][0]['invitation_url']).fragment)['key'][0]
                        # Three returning browsers each have one untried incident. The
                        # fourth completed all three and starts a new (still queued) cycle.
                        history = [item for item in scenario_ids if index == 3 or item != scenario_ids[index]]
                        response = await guest.post('/api/join', json={'key': key, 'name': f'Stress {batch_number} {index + 1}',
                                                                     'completed_scenarios': history})
                        response.raise_for_status()
                        assert response.status_code == 201 and 'secure' in response.headers.get('set-cookie', '').lower()
                        person = response.json()
                        cookie = guest.cookies.get('sre_guest')
                        if not cookie:
                            raise RuntimeError('The guest did not receive its own session cookie.')
                        # Preserve production Secure cookies; replay only this guest's cookie on
                        # the same-host HTTP backend hop used by the actual HTTPS relay.
                        guest.headers['Cookie'] = 'sre_guest=' + cookie
                        guest.headers['X-CSRF-Token'] = person['csrf']
                        replay = await guest.post('/api/join', json={'key': key, 'name': 'Replay'})
                        assert replay.status_code == 409, 'A one-use invitation was accepted twice.'
                        participants.append(person)
                    assert [p['status'] for p in participants] == ['active', 'active', 'active', 'pending']
                    assert len({p['lane'] for p in participants[:3]}) == 3
                    assert [p['scenario']['id'] for p in participants[:3]] == scenario_ids
                    assert participants[3]['queue_position'] == 1 and participants[3]['lane'] is None
                    assert participants[3]['completed_scenarios'] == []
                    await call(admin, '/api/admin/participants/' + participants[3]['id'], method='DELETE')
                    assert (await guests[3].get('/api/guest/state')).status_code == 401

                    async def turn(index):
                        guest, person = guests[index], participants[index]
                        at = time.monotonic()
                        assert person['healthy_page_available']
                        healthy = await guest.get('/api/guest/healthy-page')
                        healthy.raise_for_status()
                        healthy_headings = re.findall(r'<h1>.*?</h1>', healthy.text, re.S)
                        assert healthy_headings and 'FIELD-PROC-NET-104' in healthy.text
                        assert "default-src 'none'" in healthy.headers['content-security-policy']
                        await call(guest, '/api/guest/investigate', {})
                        approved = False
                        proposal_runtime = None
                        queued = False
                        deadline = at + 180
                        while time.monotonic() < deadline:
                            response = await guest.get('/api/guest/state')
                            if response.status_code == 401:
                                completed = await guest.get('/api/guest/receipt')
                                if completed.status_code != 200:
                                    raise RuntimeError('Guest authority ended without a verified recovery receipt.')
                                result = completed.json()
                                verification = result['verification']
                                assert approved and result['lane'] == person['lane']
                                assert all(verification[k] for k in ['ok', 'content_verified', 'database_authenticated'])
                                assert result['page_available'] and result['steps']
                                titles = [step['title'] for step in result['steps']]
                                assert 'Hermes coordinated local inference' in titles
                                assert 'OpenShell constrained the agent runtime' in titles
                                explanation = ' '.join(step['detail'] for step in result['steps'])
                                assert all(tool in explanation for tool in [
                                    'inspect_portal', 'read_recovery_knowledge', 'propose_repair'])
                                recovered = await guest.get('/api/guest/recovered-page')
                                assert recovered.status_code == 200
                                assert re.findall(r'<h1>.*?</h1>', recovered.text, re.S) == healthy_headings
                                assert (await guest.get('/api/guest/healthy-page')).status_code == 401
                                assert (await guest.post('/api/guest/investigate', json={})).status_code == 401
                                return {'lane': person['lane'], 'seconds': round(time.monotonic() - at, 3),
                                        'scenario': result['scenario'], 'verification': verification,
                                        'recovery_steps': result['steps'],
                                        'runtime': proposal_runtime, 'observed_model_queue': queued,
                                        'healthy_and_recovered_document_match': True,
                                        'assigned_only_untried_incident': True,
                                        'control_revoked_after_recovery': True}
                            response.raise_for_status()
                            state = response.json()
                            queued |= state.get('model_slot') == 'queued'
                            if state['scenario_status'] in ['blocked', 'needs_review']:
                                raise RuntimeError('Actual guest investigation requires presenter review.')
                            if state.get('action', {}).get('state') == 'approve' and not approved:
                                assert state['proposal'] and state['proposal']['status'] == 'pending'
                                evidence = await call(admin, '/api/admin/lanes/' + person['lane'] + '/evidence')
                                job = evidence['job']
                                assert job['evidence_seen'] and job['knowledge_seen']
                                proposal_runtime = job['runtime']
                                assert proposal_runtime['model'] == model_name
                                assert proposal_runtime.get('provider') not in ['test-fixture', 'openrouter', 'nvidia', 'anthropic']
                                # A different attendee never acquires authority over this proposal.
                                foreign = await guests[(index + 1) % 3].post('/api/guest/approve', json={'proposal_id': state['proposal']['id']})
                                assert foreign.status_code in [401, 403, 409]
                                await call(guest, '/api/guest/explain', {})
                                approval = await guest.post('/api/guest/approve', json={'proposal_id': state['proposal']['id']})
                                assert approval.status_code == 202
                                approved = True
                                duplicate = await guest.post('/api/guest/approve', json={'proposal_id': state['proposal']['id']})
                                assert duplicate.status_code in [401, 403, 409]
                            await asyncio.sleep(.25)
                        raise RuntimeError('The scripted guest turn exceeded 180 seconds.')

                    results = await asyncio.gather(*(turn(index) for index in range(3)), return_exceptions=True)
                    failures = [result for result in results if isinstance(result, BaseException)]
                    if failures:
                        raise RuntimeError('Batch failed: ' + '; '.join(type(error).__name__ + ': ' + str(error)[:180] for error in failures))
                    receipt['batches'].append({'batch': batch_number, 'overflow_queued': True,
                                               'one_use_invitation_replay_denied': True, 'results': results})
                    path.write_text(json.dumps(receipt, indent=2))
            await call(admin, '/api/admin/auto-accept', {'enabled': False})
            await call(admin, '/api/admin/admission', {'enabled': False})
            await until(lambda view: not any(lane['active_id'] or lane['status'] in ['stopping', 'resetting'] for lane in view['lanes']))
            after = model_service()
            assert after == before, 'Model service changed or restarted during guest stress.'
            assert max(sample['running_model_slots'] for sample in receipt['samples']) <= 1
            assert any(sample['queued_model_slots'] for sample in receipt['samples'])
            receipt.update(status='passed', completed_at=time.time(), model_before=before, model_after=after,
                           successful_recoveries=sum(len(batch['results']) for batch in receipt['batches']),
                           maximum_controller_fds=max(sample['controller_fds'] or 0 for sample in receipt['samples']),
                           minimum_available_GiB=min(sample['available_GiB'] for sample in receipt['samples']))
        except BaseException as error:
            receipt.update(status='failed', failed_at=time.time(), error_type=type(error).__name__, error=str(error)[:300])
            # Stop new participation; preserve failed scenarios and native evidence for review.
            for endpoint in ['/api/admin/auto-accept', '/api/admin/admission']:
                try:
                    await call(admin, endpoint, {'enabled': False})
                except Exception:
                    pass
            raise
        finally:
            stop_sampling.set()
            if sampling:
                await sampling
            path.write_text(json.dumps(receipt, indent=2))
            path.chmod(0o600)
    print(json.dumps({k: receipt[k] for k in ['status', 'successful_recoveries', 'maximum_controller_fds',
                                             'minimum_available_GiB', 'started_at', 'completed_at']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--batches', type=int, choices=range(1, 6), default=3)
    arguments = parser.parse_args()
    asyncio.run(qualify(arguments.root.resolve(), arguments.batches))
