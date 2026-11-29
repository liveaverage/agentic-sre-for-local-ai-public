"""A model's permitted action still needs evidence before it can become an approval."""
import asyncio
import json

import httpx
import pytest

from local_sre.api import create_apps
from local_sre.settings import Settings
from .helpers import AgentFixture, TargetFixture
from .test_workflow import activate, settled


@pytest.mark.parametrize('fault,wrong,correct', [
    ('proxy_port', 'restore_database_address', 'restore_proxy_port'),
    ('database_address', 'start_database', 'restore_database_address'),
    ('database_stopped', 'restore_proxy_port', 'start_database'),
])
async def test_evidence_rejects_unrelated_repair_before_any_approval(tmp_path, fault, wrong, correct):
    inspected, finish = asyncio.Event(), asyncio.Event()
    jobs = []

    class PausedAgent(AgentFixture):
        async def diagnose(self, context, tools, cancelled):
            await tools('inspect_portal', {})
            await tools('read_recovery_knowledge', {})
            jobs.append(context['id'])
            inspected.set()
            await finish.wait()
            return {'runtime': {'provider': 'test-fixture', 'model': 'not-a-model'}}

    target = TargetFixture()
    apps = create_apps(Settings(state_dir=tmp_path, admin_password='test-only-presenter-password',
                              tools_key='test-only-tools-key',
                              allowed_hosts=('guest.test', 'admin.test', 'localhost')),
                       target, PausedAgent())
    try:
        async with (
            httpx.AsyncClient(transport=httpx.ASGITransport(app=apps.public), base_url='http://guest.test') as guest,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=apps.admin), base_url='http://admin.test') as admin,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=apps.tools), base_url='http://localhost',
                              headers={'Authorization': 'Bearer test-only-tools-key'}) as broker,
        ):
            login = (await admin.post('/api/admin/login', json={'password': 'test-only-presenter-password'})).json()
            admin.headers['X-CSRF-Token'] = login['csrf']
            await admin.post('/api/admin/admission', json={'enabled': True})
            await admin.post('/api/admin/lanes/lane-1/scenario', json={'faults': [fault]})
            await settled(admin, {'incident_ready'})
            await activate(guest, admin)
            await guest.post('/api/guest/investigate', json={})
            await asyncio.wait_for(inspected.wait(), 2)

            async def propose(action, **changes):
                arguments = {'run_nonce': jobs[0], 'action': action,
                             'rationale': 'The service evidence identifies a specific configuration fault.'}
                arguments.update(changes)
                if 'rationance' in arguments:
                    arguments.pop('rationale')
                response = await broker.post('/mcp', json={
                    'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                    'params': {'name': 'propose_repair', 'arguments': arguments},
                })
                response.raise_for_status()
                return response.json()['result']

            denied = await propose(wrong)
            assert denied['isError'] is False, 'A handled negative proposal decision must not trip the MCP availability breaker.'
            feedback = json.loads(denied['content'][0]['text'])
            assert feedback['decision'] == 'rejected' and 'error' not in feedback
            assert feedback['supported_actions'] == [correct]
            assert feedback['proposal_created'] is False
            for result in [await propose('not_a_repair'), await propose(correct, rationance='Wrong field name.'),
                           await propose({'action': correct}), await propose([correct]),
                           await propose(correct, rationale='Bearer test-only-sensitive-value must not be reflected.')]:
                assert result['isError'] is False
                data = json.loads(result['content'][0]['text'])
                assert data['decision'] == 'rejected' and data['proposal_created'] is False
                assert 'error' not in data
                assert 'test-only-sensitive-value' not in json.dumps(data)
            assert apps.controller.store.read()['lanes']['lane-1']['proposal'] is None
            assert (await guest.get('/api/guest/state')).json()['proposal'] is None
            # Authentication and capability failures retain the real error boundary.
            assert (await propose(correct, run_nonce='a-foreign-or-retired-run'))['isError'] is True
            accepted = await propose(correct)
            assert accepted['isError'] is False
            assert json.loads(accepted['content'][0]['text'])['proposal_id']
            finish.set()
            await settled(admin, {'awaiting_approval'})
            proposal = (await guest.get('/api/guest/state')).json()['proposal']
            assert proposal['action'] == correct
            assert not target.repair_started.is_set()
            assert (await guest.post('/api/guest/approve', json={'proposal_id': proposal['id']})).status_code == 202
            await settled(admin, {'resolved'})
            assert target.faults['lane-1'] == []
    finally:
        finish.set()
        await apps.workflow.close()


@pytest.mark.parametrize('snapshot', [
    {},
    {'wiki_db_host': 'db', 'proxy_upstream_port': 3000, 'db_ready': True},
    {'wiki_db_host': None, 'proxy_upstream_port': None, 'db_ready': None},
    {'wiki_db_host': 'application-not-running', 'proxy_upstream_port': False, 'db_ready': 0},
    {'wiki_db_host': '', 'proxy_upstream_port': '3001', 'db_ready': 'false'},
])
def test_missing_healthy_or_untyped_readings_grant_no_repairs(snapshot):
    from local_sre.workflow import evidence_actions
    assert evidence_actions(snapshot) == []
