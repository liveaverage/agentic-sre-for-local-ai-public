"""Delayed native completion must never advertise an unusable approval."""
import asyncio
import pytest
from local_sre.security import now
from .helpers import AgentFixture
from .test_self_service import service_booth as service_booth, until, join

async def prepare(admin, guest):
    await admin.post('/api/admin/auto-accept', json={'enabled': True})
    await until(admin, lambda s: all(l['status'] == 'incident_ready' for l in s['lanes']))
    return await join(admin, guest, 'Riley')

async def test_draft_is_private_and_review_clock_starts_only_after_run_finishes(service_booth, monkeypatch):
    apps, admin, guests = service_booth
    proposed, finish = asyncio.Event(), asyncio.Event()
    class FinishingAgent(AgentFixture):
        async def diagnose(self, context, tools, cancelled):
            result = await super().diagnose(context, tools, cancelled)
            proposed.set()
            await finish.wait()
            return result
    apps.controller.agent = FinishingAgent()
    await prepare(admin, guests[0])
    await guests[0].post('/api/guest/investigate', json={})
    await asyncio.wait_for(proposed.wait(), 2)
    try:
        pending = (await guests[0].get('/api/guest/state')).json()
        assert pending['proposal'] is None
        assert pending['action']['state'] == 'working'
        internal = apps.controller.store.read()['lanes']['lane-1']['proposal']
        assert (await guests[0].post('/api/guest/approve', json={'proposal_id':internal})).status_code == 409
        # Completion can lag behind the tool result; do not spend the review TTL there.
        at = now() + 75
        monkeypatch.setattr('local_sre.workflow.now', lambda: at)
        monkeypatch.setattr('local_sre.control.now', lambda: at)
        finish.set()
        await until(admin, lambda s: s['lanes'][0]['status'] == 'awaiting_approval')
        state = (await guests[0].get('/api/guest/state')).json()
        assert state['proposal']['expires'] == pytest.approx(at + 90, abs=1)
        assert state['action']['state'] == 'approve'
        assert 0 < state['action']['remaining_seconds'] <= state['timing']['turn_remaining_seconds']
        assert (await guests[0].post('/api/guest/approve', json={'proposal_id':internal})).status_code == 202
    finally:
        finish.set()

@pytest.mark.parametrize('cause,expected', [('idle','idle_timeout'), ('turn','turn_timeout'), ('reset','presenter_reset')])
async def test_ended_read_only_outcome_explains_the_reason_without_restoring_control(service_booth,cause,expected):
    apps, admin, guests = service_booth
    person = await prepare(admin, guests[0])
    if cause == 'reset':
        await admin.post('/api/admin/lanes/lane-1/end', json={})
    else:
        with apps.controller.store.transaction() as state:
            p = state['participants'][person['id']]
            p['idle_since' if cause=='idle' else 'expires'] = 0
        apps.workflow.expire_sessions()
    result = await guests[0].get('/api/guest/outcome')
    assert result.status_code == 200
    assert result.json()['reason'] == expected
    assert set(result.json()) == {'reason','message'}
    assert (await guests[0].post('/api/guest/investigate', json={})).status_code == 401
    assert (await guests[1].get('/api/guest/outcome')).status_code == 401

async def test_failed_investigation_has_an_explanation_instead_of_a_generic_end(service_booth):
    apps,admin,guests=service_booth
    class NoProposal(AgentFixture):
        async def diagnose(self,*args): return {'runtime':{},'usage':None}
    apps.controller.agent=NoProposal()
    await prepare(admin,guests[0])
    await guests[0].post('/api/guest/investigate',json={})
    await until(admin,lambda s:s['lanes'][0]['status']=='needs_review')
    outcome=(await guests[0].get('/api/guest/outcome')).json()
    assert outcome['reason']=='investigation_failed'
    assert 'presenter' in outcome['message'].lower()
