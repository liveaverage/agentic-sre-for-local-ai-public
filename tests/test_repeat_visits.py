"""Browser preferences change admission variety, never guest authority."""
from .test_self_service import service_booth as service_booth, until, join


async def history_join(admin, guest, completed):
    state = (await admin.get('/api/admin/state')).json()
    key = state['lanes'][0]['invitation_url'].split('#key=')[1]
    response = await guest.post('/api/join', json={'key': key, 'name': 'Returning guest',
                                                  'completed_scenarios': completed})
    if response.status_code == 201:
        guest.headers['X-CSRF-Token'] = response.json()['csrf']
    return response


async def test_completed_incidents_wait_for_untried_then_assign_without_blocking_others(service_booth):
    apps, admin, guests = service_booth
    await admin.post('/api/admin/auto-accept', json={'enabled': True})
    await until(admin, lambda s: all(l['status'] == 'incident_ready' for l in s['lanes']))
    returning = (await history_join(admin, guests[0], ['database_address', 'proxy_port'])).json()
    assert returning['lane'] == 'lane-3'
    waiting = (await history_join(admin, guests[1], ['database_address', 'proxy_port'])).json()
    assert waiting['status'] == 'pending' and waiting['waiting_for_untried']
    # Lane 1 is free, but the returning browser requested variety. A newcomer may use it.
    newcomer = await join(admin, guests[2], 'New guest')
    assert newcomer['lane'] == 'lane-1'
    assert (await guests[1].post('/api/guest/investigate', json={})).status_code == 403
    assert (await guests[1].get('/api/guest/healthy-page')).status_code == 403
    assert (await admin.post('/api/admin/participants/' + waiting['id'] + '/activate', json={})).status_code == 409
    await admin.post('/api/admin/lanes/lane-3/end', json={})
    await until(admin, lambda s: s['lanes'][2]['status'] == 'ended')
    apps.workflow.service_slots()
    await until(admin, lambda s: s['lanes'][2]['active_id'] == waiting['id'])
    assert (await guests[1].get('/api/guest/state')).json()['scenario']['id'] == 'database_stopped'
    assert (await guests[0].get('/api/guest/state')).status_code == 401


async def test_all_completed_starts_new_cycle_and_bad_history_does_not_consume_qr(service_booth):
    _, admin, guests = service_booth
    await admin.post('/api/admin/auto-accept', json={'enabled': True})
    await until(admin, lambda s: all(l['status'] == 'incident_ready' for l in s['lanes']))
    for invalid in [['arbitrary-shell'], ['proxy_port'] * 4, 'proxy_port', [None]]:
        response = await history_join(admin, guests[0], invalid)
        assert response.status_code == 422
    response = await history_join(admin, guests[0], ['database_address', 'proxy_port', 'database_stopped'])
    assert response.status_code == 201
    assert response.json()['lane'] == 'lane-1' and response.json()['completed_scenarios'] == []


async def test_pinned_presenter_invitation_can_repeat_and_history_is_not_lane_authority(service_booth):
    _, admin, guests = service_booth
    await admin.post('/api/admin/lanes/lane-1/scenario', json={'faults': ['database_address']})
    await until(admin, lambda s: s['lanes'][0]['status'] == 'incident_ready')
    await admin.post('/api/admin/admission', json={'enabled': True})
    response = await history_join(admin, guests[0], ['database_address'])
    person = response.json()
    assert person['lane'] == 'lane-1' and not person['waiting_for_untried']
    assert (await admin.post('/api/admin/participants/' + person['id'] + '/activate', json={})).status_code == 200
    assert (await guests[0].get('/api/guest/state')).json()['scenario']['id'] == 'database_address'
