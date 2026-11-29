"""A definitely completed native turn without a broker proposal gets one bounded retry."""
import asyncio
import pytest

from .helpers import AgentFixture
from .test_workflow import booth as booth, ready, settled


@pytest.mark.parametrize('eventually_proposes', [True, False])
async def test_completed_turn_without_proposal_retries_once_with_same_authority(booth, eventually_proposes):
    apps, _, guest, admin = booth
    contexts = []

    class SometimesTextOnly(AgentFixture):
        async def diagnose(self, context, tools, cancelled):
            contexts.append(dict(context))
            if eventually_proposes and len(contexts) == 2:
                return await super().diagnose(context, tools, cancelled)
            await tools('inspect_portal', {})
            await tools('read_recovery_knowledge', {})
            with apps.controller.store.transaction() as state:
                state['jobs'][context['id']]['hermes_run_id'] = f'test-native-completed-{len(contexts)}'
            return {'runtime': {'provider': 'test-fixture', 'model': 'not-a-model'}}

    apps.controller.agent = SometimesTextOnly()
    await ready(booth)
    await guest.post('/api/guest/investigate', json={})
    final = await settled(admin, {'awaiting_approval', 'needs_review'})
    assert len(contexts) == 2, 'A completed text-only turn must retry exactly once before ending.'
    first, second = contexts
    assert second['native_attempt'] == 2
    assert {key: first[key] for key in ['id', 'lane', 'participant', 'generation']} == {
        key: second[key] for key in ['id', 'lane', 'participant', 'generation']
    }
    assert second['hermes_run_id'] is None and second['submission_attempted'] is False
    assert second['prior_native_runs'] == [{'run_id': 'test-native-completed-1', 'status': 'completed'}]
    if eventually_proposes:
        assert final['lanes'][0]['status'] == 'awaiting_approval'
        proposal = (await guest.get('/api/guest/state')).json()['proposal']
        assert proposal['action'] == 'restore_database_address'
        assert (await guest.post('/api/guest/approve', json={'proposal_id': proposal['id']})).status_code == 202
        await settled(admin, {'resolved'})
    else:
        assert final['lanes'][0]['status'] == 'needs_review'
        assert (await guest.get('/api/guest/state')).status_code == 401
        assert not apps.controller.store.read()['proposals']


async def test_revoking_a_finishing_turn_prevents_the_retry(booth):
    apps, _, guest, admin = booth
    started, finish = asyncio.Event(), asyncio.Event()
    calls = []

    class FinishingAfterReset(AgentFixture):
        async def diagnose(self, context, tools, cancelled):
            calls.append(context['id'])
            started.set()
            await finish.wait()
            return {'runtime': {'provider': 'test-fixture', 'model': 'not-a-model'}}

        async def stop(self, job):
            finish.set()
            return True

    apps.controller.agent = FinishingAfterReset()
    await ready(booth)
    await guest.post('/api/guest/investigate', json={})
    await asyncio.wait_for(started.wait(), 2)
    await admin.post('/api/admin/lanes/lane-1/scenario', json={'faults': []})
    await settled(admin, {'ready'})
    assert len(calls) == 1
    assert (await guest.get('/api/guest/state')).status_code == 401
    assert not apps.controller.store.read()['proposals']


async def test_failed_native_submission_is_drained_instead_of_retried(booth):
    apps, _, guest, admin = booth
    calls, stopped = [], []

    class LostSubmission(AgentFixture):
        async def diagnose(self, context, tools, cancelled):
            calls.append(context['id'])
            raise RuntimeError('The native submission acknowledgement was lost.')

        async def stop(self, job):
            stopped.append(job['id'])
            return True

    apps.controller.agent = LostSubmission()
    await ready(booth)
    await guest.post('/api/guest/investigate', json={})
    await settled(admin, {'needs_review'})
    assert len(calls) == len(stopped) == 1
    assert (await guest.get('/api/guest/state')).status_code == 401
