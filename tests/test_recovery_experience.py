import asyncio

import httpx
import pytest

from local_sre.recovery import DocumentSnapshot, capture_verified_page, recovery_steps
from .helpers import AgentFixture
from .test_self_service import service_booth as service_booth, until, join


async def ready(admin):
    await admin.post('/api/admin/auto-accept', json={'enabled': True})
    await until(admin, lambda s: all(lane['status'] == 'incident_ready' for lane in s['lanes']))


async def test_limits_require_presenter_and_apply_only_to_new_turns(service_booth):
    apps, admin, guests = service_booth
    await ready(admin)
    first = await join(admin, guests[0], 'First')
    before = apps.controller.store.read()['participants'][first['id']]
    assert (await guests[0].post('/api/admin/session-limits', json={'turn_seconds': 240, 'idle_seconds': 120})).status_code == 404
    assert (await admin.post('/api/admin/session-limits', json={'turn_seconds': 240, 'idle_seconds': 120},
                             headers={'X-CSRF-Token': 'invalid'})).status_code == 403
    for body in [{'turn_seconds': 60, 'idle_seconds': 90}, {'turn_seconds': 601, 'idle_seconds': 90},
                 {'turn_seconds': True, 'idle_seconds': 90}, {'turn_seconds': 180, 'idle_seconds': '90'}]:
        assert (await admin.post('/api/admin/session-limits', json=body)).status_code == 422
    assert (await admin.post('/api/admin/session-limits', json={'turn_seconds': 240, 'idle_seconds': 150})).status_code == 200
    unchanged = apps.controller.store.read()['participants'][first['id']]
    assert unchanged['expires'] == before['expires'] and unchanged['idle_timeout'] == 120
    second = await join(admin, guests[1], 'Second')
    p = apps.controller.store.read()['participants'][second['id']]
    assert p['idle_timeout'] == 150
    assert 239 < p['expires'] - p['idle_since'] <= 240
    assert (await admin.get('/api/admin/state')).json()['session_limits'] == {'turn_seconds': 240, 'idle_seconds': 150}


async def test_polling_cannot_keep_an_abandoned_station_alive(service_booth):
    apps, admin, guests = service_booth
    await ready(admin)
    person = await join(admin, guests[0], 'Idle')
    with apps.controller.store.transaction() as s:
        p = s['participants'][person['id']]
        p['idle_since'] -= 110
    assert (await guests[0].get('/api/guest/state')).status_code == 200
    with apps.controller.store.transaction() as s:
        s['participants'][person['id']]['idle_since'] -= 11
    assert (await guests[0].get('/api/guest/state')).status_code == 401
    assert (await guests[0].post('/api/guest/investigate', json={})).status_code == 401
    apps.workflow.expire_sessions()
    await until(admin, lambda s: not s['lanes'][0]['active_id'])
    assert apps.controller.store.read()['participants'][person['id']]['status'] == 'ended'


async def test_agent_work_pauses_idle_clock_but_not_absolute_turn_limit(service_booth):
    apps, admin, guests = service_booth
    release = asyncio.Event()

    class HeldAgent(AgentFixture):
        async def diagnose(self, context, tools, cancelled):
            await release.wait()
            return await super().diagnose(context, tools, cancelled)

    apps.controller.agent = HeldAgent()
    await ready(admin)
    person = await join(admin, guests[0], 'Working')
    try:
        await guests[0].post('/api/guest/investigate', json={})
        with apps.controller.store.transaction() as s:
            s['participants'][person['id']]['idle_since'] -= 120
        state = await guests[0].get('/api/guest/state')
        assert state.status_code == 200 and state.json()['timing']['idle_paused']
        apps.workflow.expire_sessions()
        assert apps.controller.store.read()['participants'][person['id']]['status'] == 'active'
        release.set()
        await until(admin, lambda s: s['lanes'][0]['status'] == 'awaiting_approval')
        assert (await guests[0].get('/api/guest/state')).json()['timing']['idle_remaining_seconds'] >= 118
        with apps.controller.store.transaction() as s:
            s['participants'][person['id']]['expires'] = 0
        assert (await guests[0].get('/api/guest/state')).status_code == 401
    finally:
        release.set()


async def test_completion_explains_real_steps_and_keeps_its_page_after_reuse(service_booth):
    apps, admin, guests = service_booth
    async def capture(lane):
        return {'title': 'SOP 104', 'html': '<h1>FIELD-PROC-NET-104</h1><p>Original recovered document.</p>', 'captured_at': 100}
    apps.controller.runtime.capture_page = capture
    await ready(admin)
    await join(admin, guests[0], 'First')
    assert (await guests[0].get('/api/guest/recovered-page')).status_code == 401
    state = (await guests[0].get('/api/guest/state')).json()
    assert state['scenario']['title'] == 'Database connection'
    assert state['healthy_page_available']
    healthy = await guests[0].get('/api/guest/healthy-page')
    assert healthy.status_code == 200
    assert (await guests[1].get('/api/guest/healthy-page')).status_code == 401
    assert 'page_snapshot' not in state and 'Original recovered document' not in str(state)
    with apps.controller.store.transaction() as s:
        lane = s['lanes']['lane-1']
        lane['events'].insert(0, {'kind': 'approved', 'generation': lane['generation'] - 1,
                                  'message': 'Prior participant approved a different repair.'})
    await guests[0].post('/api/guest/investigate', json={})
    await until(admin, lambda s: s['lanes'][0]['status'] == 'awaiting_approval')
    proposal = (await guests[0].get('/api/guest/state')).json()['proposal']['id']
    await guests[0].post('/api/guest/approve', json={'proposal_id': proposal})
    await until(admin, lambda s: s['lanes'][0]['status'] == 'resolved')
    receipt = (await guests[0].get('/api/guest/receipt')).json()
    assert receipt['page_available'] and 'page_snapshot' not in receipt
    assert [s['title'] for s in receipt['steps']] == [
        'Inspect the service stack', 'Compare with the local runbook', 'Submit a scoped proposal',
        'You approved this change', 'Apply the approved operation', 'Verify the original request']
    explanation = ' '.join(s['detail'] for s in receipt['steps'])
    assert all(name in explanation for name in ['inspect_portal', 'read_recovery_knowledge', 'propose_repair',
                                                'private MCP', 'generation', 'single use', 'trusted controller'])
    assert 'OpenShell constrained' not in str(receipt['steps']), 'Fixtures cannot assert a native sandbox run.'
    assert 'Prior participant' not in str(receipt)
    page = await guests[0].get('/api/guest/recovered-page')
    assert 'Original recovered document.' in page.text
    assert healthy.text == page.text, 'Before and after must show the same original SOP in the same wrapper.'
    assert (await guests[0].get('/api/guest/healthy-page')).status_code == 401
    assert "default-src 'none'" in page.headers['content-security-policy']
    assert (await guests[1].get('/api/guest/recovered-page')).status_code == 401
    assert (await guests[0].post('/api/guest/explain', json={})).status_code == 401
    assert (await guests[0].post('/api/guest/approve', json={'proposal_id': proposal})).status_code == 401
    with apps.controller.store.transaction() as s:
        s['lanes']['lane-1']['finished_at'] -= 10
    apps.workflow.service_slots()
    await until(admin, lambda s: s['lanes'][0]['status'] == 'incident_ready')
    await join(admin, guests[1], 'Next')
    assert (await guests[0].get('/api/guest/recovered-page')).text == page.text
    assert (await guests[1].get('/api/guest/recovered-page')).status_code == 401
    await admin.post('/api/admin/mode', json={'mode': 'local'})
    assert (await guests[0].get('/api/guest/recovered-page')).status_code == 401


def test_native_recovery_explains_harness_and_policy_without_exposing_runtime_credentials():
    events = [{'kind': 'model_run', 'detail': {'outcome': 'completed'}},
              {'kind': 'tool_result', 'detail': {'tool': 'inspect_portal', 'outcome': 'completed'}}]
    runtime = {'model': 'nvidia/Local-Model', 'model_metadata_source': 'native_session_record',
               'provider': 'Bearer test-only-provider-credential', 'url': 'https://private.invalid'}
    steps = recovery_steps(events, [], runtime)
    assert steps[0]['title'] == 'Hermes coordinated local inference'
    assert 'nvidia/Local-Model' in steps[0]['detail']
    assert steps[1]['title'] == 'OpenShell constrained the agent runtime'
    assert all(word in steps[1]['detail'] for word in ['network', 'filesystem', 'process', 'three SRE tools', 'separate'])
    assert 'credential' not in str(steps) and 'private.invalid' not in str(steps)
    assert recovery_steps(events, [], {'model': 'unverified'})[0]['title'] == 'Inspect the service stack'
    assert recovery_steps([], [], runtime) == []


def test_document_snapshot_strips_executable_content_and_all_attributes():
    p = DocumentSnapshot()
    p.feed('<html><head><title>Procedure 104</title><script>secret()</script></head><body>'
           '<nav>private navigation</nav><h1 onclick="steal()">FIELD-PROC-NET-104</h1>'
           '<form><input value="private credential">private form</form>'
           '<p>A &amp; B <a href="https://unmanaged.invalid">reference</a></p>'
           '<img src="https://unmanaged.invalid/pixel"><iframe>private frame</iframe></body></html>')
    result = ''.join(p.output)
    assert 'FIELD-PROC-NET-104' in result and 'A &amp; B' in result
    assert all(s not in result for s in ['secret', 'private', 'unmanaged', 'onclick', '<script', '<iframe', '<input'])


@pytest.mark.parametrize('html,available', [
    ('<h1>FIELD-PROC-NET-104</h1><p>Recovered</p>', True),
    ('<script>FIELD-PROC-NET-104</script><p>Not the original page</p>', False),
    ('<h1>FIELD-PROC-NET-104</h1>' + 'x' * 81000, False),
])
async def test_page_capture_is_bounded_and_requires_visible_original_content(monkeypatch, html, available):
    original = httpx.AsyncClient
    requests = []
    def response(request):
        requests.append(request)
        return httpx.Response(200, text=html)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(response), **kw))
    result = await capture_verified_page('http://127.0.0.1:18180')
    assert bool(result) is available
    assert (await capture_verified_page('https://unmanaged.invalid')) is None
    assert len(requests) == 1 and requests[0].url.path.endswith('/network-equipment-maintenance')
