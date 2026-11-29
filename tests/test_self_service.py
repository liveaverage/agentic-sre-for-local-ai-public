import asyncio
from contextlib import AsyncExitStack

import httpx
import pytest

# Credentials in this module are fixed, non-deployable test fixtures.

from local_sre.api import create_apps
from local_sre.settings import Settings
from local_sre.security import now
from .helpers import AgentFixture, TargetFixture


@pytest.fixture
async def service_booth(tmp_path, monkeypatch):
    # Most tests select named lanes to isolate authority/repair behavior. Assignment variety
    # is exercised separately with an explicit alternate ordering, never probabilistic asserts.
    monkeypatch.setattr('local_sre.workflow.shuffle', lambda lanes: None)
    apps = create_apps(Settings(state_dir=tmp_path, admin_password='test-only', lane_count=3,
                                enable_advanced=True, allowed_hosts=('localhost',),
                                tools_key='test-only-tools-key'),
                       TargetFixture(), AgentFixture())
    async with AsyncExitStack() as stack:
        admin = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=apps.admin), base_url='http://localhost'))
        login = (await admin.post('/api/admin/login', json={'password': 'test-only'})).json()
        admin.headers['X-CSRF-Token'] = login['csrf']
        guests = [await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=apps.public), base_url='http://localhost')) for _ in range(5)]
        yield apps, admin, guests
    await apps.workflow.close()


async def until(admin, condition):
    for _ in range(300):
        state = (await admin.get('/api/admin/state')).json()
        if condition(state):
            return state
        await asyncio.sleep(.01)
    raise AssertionError('Self-service did not reach the required state')


async def join(admin, guest, alias):
    state = (await admin.get('/api/admin/state')).json()
    key = state['lanes'][0]['invitation_url'].split('#key=')[1]
    result = await guest.post('/api/join', json={'key': key, 'name': alias})
    assert result.status_code == 201
    guest.headers['X-CSRF-Token'] = result.json()['csrf']
    return result.json()


async def test_random_assignment_preserves_fifo_capacity_and_busy_lane_ownership(service_booth, monkeypatch):
    apps, admin, guests = service_booth
    monkeypatch.setattr('local_sre.workflow.shuffle', lambda lanes: lanes.reverse())
    await admin.post('/api/admin/auto-accept', json={'enabled': True})
    await until(admin, lambda s: all(l['status'] == 'incident_ready' for l in s['lanes']))
    people = [await join(admin, g, f'Person {i}') for i, g in enumerate(guests[:5])]
    assert [p['lane'] for p in people[:3]] == ['lane-3', 'lane-2', 'lane-1']
    assert [p['queue_position'] for p in people[3:]] == [1, 2]
    assert [(await g.get('/api/guest/state')).json()['scenario']['title'] for g in guests[:3]] == [
        'Database availability', 'Proxy routing', 'Database connection']
    await admin.post('/api/admin/lanes/lane-3/end', json={})
    await until(admin, lambda s: s['lanes'][2]['status'] == 'ended')
    apps.workflow.service_slots()  # The server timer drives automatic recycling in production.
    await until(admin, lambda s: s['lanes'][2]['active_id'] == people[3]['id'])
    state = (await admin.get('/api/admin/state')).json()
    assert state['lanes'][0]['active_id'] == people[2]['id']
    assert state['lanes'][1]['active_id'] == people[1]['id']
    assert (await guests[4].get('/api/guest/state')).json()['queue_position'] == 1


async def test_manual_activation_randomizes_only_unassigned_invitations(service_booth, monkeypatch):
    apps, admin, guests = service_booth
    monkeypatch.setattr('local_sre.workflow.shuffle', lambda lanes: lanes.reverse())
    await admin.post('/api/admin/auto-accept', json={'enabled': True})
    await until(admin, lambda s: all(l['status'] == 'incident_ready' for l in s['lanes']))
    await admin.post('/api/admin/auto-accept', json={'enabled': False})
    person = await join(admin, guests[0], 'Manual review')
    assert person['status'] == 'pending' and person['lane'] is None
    assert (await admin.post('/api/admin/participants/' + person['id'] + '/activate', json={})).status_code == 200
    assert (await guests[0].get('/api/guest/state')).json()['lane'] == 'lane-3'


async def test_random_assignment_keeps_explicit_invitations_and_quarantine_scoped(service_booth, monkeypatch):
    apps, admin, guests = service_booth
    monkeypatch.setattr('local_sre.workflow.shuffle', lambda lanes: lanes.reverse())
    for lane, fault in [('lane-1', 'database_address'), ('lane-2', 'proxy_port'), ('lane-3', 'database_stopped')]:
        await admin.post('/api/admin/lanes/' + lane + '/scenario', json={'faults': [fault]})
    await until(admin, lambda s: all(l['status'] == 'incident_ready' for l in s['lanes']))
    await admin.post('/api/admin/admission', json={'enabled': True})
    pinned = await join(admin, guests[0], 'Pinned invitation')
    assert pinned['lane'] == 'lane-1'
    await admin.post('/api/admin/participants/' + pinned['id'] + '/activate', json={})
    assert (await guests[0].get('/api/guest/state')).json()['lane'] == 'lane-1'
    with apps.controller.store.transaction() as state:
        state['lanes']['lane-3']['reconciliation_required'] = True
    await admin.post('/api/admin/auto-accept', json={'enabled': True})
    other = await join(admin, guests[1], 'Available only')
    assert other['lane'] == 'lane-2'
    queued = await join(admin, guests[2], 'Quarantine excluded')
    assert queued['status'] == 'pending' and queued['lane'] is None
    assert apps.controller.store.read()['lanes']['lane-3']['reconciliation_required'] is True


async def test_three_slots_fill_then_queue_and_recycle_without_repair_auto_approval(service_booth):
    apps, admin, guests = service_booth
    assert (await admin.post('/api/admin/auto-accept', json={'enabled': True})).status_code == 200
    state = await until(admin, lambda s: all(l['status']=='incident_ready' for l in s['lanes']))
    assert len({l['invitation_url'] for l in state['lanes']}) == 1
    people = [await join(admin, g, f'Person {i}') for i,g in enumerate(guests[:4])]
    assert [p['status'] for p in people] == ['active','active','active','pending']
    assert len({p['lane'] for p in people[:3]}) == 3
    assert people[3]['lane'] is None
    assert people[3]['queue_position'] == 1
    await guests[0].post('/api/guest/investigate', json={})
    await until(admin, lambda s: s['lanes'][0]['status']=='awaiting_approval')
    p = (await guests[0].get('/api/guest/state')).json()['proposal']
    assert apps.controller.runtime.faults['lane-1'] == ['database_address']
    assert (await guests[1].post('/api/guest/approve',json={'proposal_id':p['id']})).status_code == 409
    await guests[0].post('/api/guest/approve',json={'proposal_id':p['id']})
    await until(admin, lambda s: s['lanes'][0]['status']=='resolved')
    assert (await guests[0].get('/api/guest/state')).status_code == 401
    receipt = await guests[0].get('/api/guest/receipt')
    assert receipt.status_code == 200 and receipt.json()['verification']['database_authenticated']
    assert (await guests[0].post('/api/guest/investigate',json={})).status_code == 401
    with apps.controller.store.transaction() as s:
        s['lanes']['lane-1']['finished_at'] = now()-10
    apps.workflow.service_slots()
    await until(admin, lambda s: s['lanes'][0]['active_id']==people[3]['id'])
    state = (await guests[3].get('/api/guest/state')).json()
    assert state['status']=='active' and state['lane']=='lane-1'
    assert not any(e['kind']=='resolved' for e in state['events'])
    # A completed receipt survives recycling but not a presenter stop/mode change.
    assert (await guests[0].get('/api/guest/receipt')).status_code == 200
    await admin.post('/api/admin/mode', json={'mode':'local'})
    assert (await guests[0].get('/api/guest/receipt')).status_code == 401


async def test_pausing_auto_accept_keeps_active_owners_and_queues_new_people(service_booth):
    apps, admin, guests = service_booth
    await admin.post('/api/admin/auto-accept',json={'enabled':True})
    await until(admin, lambda s: all(l['status']=='incident_ready' for l in s['lanes']))
    first = await join(admin, guests[0], 'First')
    await admin.post('/api/admin/auto-accept',json={'enabled':False})
    second = await join(admin, guests[1], 'Second')
    assert second['status']=='pending'
    assert (await guests[0].get('/api/guest/state')).json()['status']=='active'
    state = (await admin.get('/api/admin/state')).json()
    assert state['admission_open'] and not state['auto_accept']
    await admin.post('/api/admin/auto-accept',json={'enabled':True})
    state = (await guests[1].get('/api/guest/state')).json()
    assert state['status']=='active' and state['lane']!=first['lane']
    # An uncertain station is not recycled or assigned, even while automation is running.
    with apps.controller.store.transaction() as s:
        s['lanes']['lane-3'].update(status='blocked',reconciliation_required=True)
    third = await join(admin, guests[2], 'Third')
    assert third['status']=='pending'
    apps.workflow.service_slots()
    assert apps.workflow.lane('lane-3')['status']=='blocked'


async def test_explanations_and_tool_receipts_are_scoped_and_hide_private_payloads(service_booth):
    apps, admin, guests = service_booth
    await admin.post('/api/admin/auto-accept',json={'enabled':True})
    await until(admin, lambda s: all(l['status']=='incident_ready' for l in s['lanes']))
    await join(admin,guests[0],'First')
    await guests[0].post('/api/guest/investigate',json={})
    await until(admin, lambda s: s['lanes'][0]['status']=='awaiting_approval')
    assert (await guests[0].post('/api/guest/explain',json={})).status_code==200
    state=(await guests[0].get('/api/guest/state')).json()
    assert len(state['inspection'])==3
    assert any(e['kind']=='explanation' for e in state['events'])
    completed=[e for e in state['events'] if e.get('detail',{}).get('outcome')=='completed']
    assert {e['detail']['tool'] for e in completed}=={'inspect_portal','read_recovery_knowledge','propose_repair'}
    job=apps.controller.store.read()['lanes']['lane-1']['job']
    assert job not in str(state['events'])
    assert (await guests[1].post('/api/guest/explain',json={})).status_code==401
    assert (await guests[1].get('/api/guest/receipt')).status_code==401


async def test_mcp_schema_denial_is_visible_without_echoing_untrusted_names(service_booth):
    apps, admin, guests = service_booth
    gate = asyncio.Event()
    class PausedAgent(AgentFixture):
        async def diagnose(self, context, tools, cancelled):
            await gate.wait()
            return await super().diagnose(context, tools, cancelled)
    apps.controller.agent = PausedAgent()
    await admin.post('/api/admin/auto-accept',json={'enabled':True})
    await until(admin, lambda s: all(l['status']=='incident_ready' for l in s['lanes']))
    await join(admin, guests[0], 'First')
    await guests[0].post('/api/guest/investigate',json={})
    job = apps.controller.store.read()['lanes']['lane-1']['job']
    # Private MCP caller only; the public guest has no access to this listener or nonce.
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=apps.tools),base_url='http://localhost') as client:
            r=await client.post('/mcp',headers={'Authorization':'Bearer test-only-tools-key'},json={
                'jsonrpc':'2.0','id':1,'method':'tools/call',
                'params':{'name':'untrusted-private-path-command','arguments':{'run_nonce':job}}})
        assert r.json()['result']['isError']
        public=(await guests[0].get('/api/guest/state')).json()
        denied=[e for e in public['events'] if e.get('detail',{}).get('outcome')=='denied']
        assert len(denied)==1 and denied[0]['detail']['tool']=='unavailable_tool'
        assert 'untrusted-private-path-command' not in str(public) and job not in str(public)
    finally:
        gate.set()
        await until(admin,lambda s:s['lanes'][0]['status']=='awaiting_approval')
