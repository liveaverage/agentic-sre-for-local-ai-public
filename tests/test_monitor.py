import httpx
import pytest

from .test_admission import clients as clients


async def sign_in(admin):
    response = await admin.post('/api/admin/login', json={'password': 'test-only-presenter-password'})
    assert response.status_code == 200
    return response.json()['csrf']


async def test_management_monitor_requires_presenter_for_every_resource(clients):
    _, guest, admin, _ = clients
    landing = await admin.get('/monitor/')
    assert landing.status_code == 303
    assert landing.headers['location'] == '/?view=monitor'
    for path in ['/monitor/api/display', '/monitor/api/qr/lane-1.svg',
                 '/monitor/preview/lane-1/en/operations/network-equipment-maintenance']:
        assert (await admin.get(path)).status_code == 401
    assert (await guest.get('/monitor/')).status_code == 404


async def test_authenticated_monitor_uses_scoped_urls_and_revokes_on_logout(clients):
    apps, _, admin, local = clients
    csrf = await sign_in(admin)
    apps.controller.runtime = type('PreviewTarget', (), {'base_url': lambda self, lane: 'http://127.0.0.1:18180'})()
    assert 'live-preview' in (await admin.get('/monitor/')).text
    display = (await admin.get('/monitor/api/display')).json()
    assert display['lanes'][0]['preview_url'] == '/monitor/preview/lane-1/en/operations/network-equipment-maintenance'
    assert 'csrf' not in display and 'private_error' not in display['lanes'][0]
    assert (await admin.get('/monitor/api/qr/lane-1.svg')).headers['content-type'].startswith('image/svg+xml')
    assert (await admin.post('/monitor/api/admin/admission', json={'enabled': False})).status_code == 404
    assert (await local.get('/api/display')).json()['lanes'][0]['preview_url'].startswith('http://127.0.0.1:18180/')
    await admin.post('/api/admin/logout', json={}, headers={'X-CSRF-Token': csrf})
    assert (await admin.get('/monitor/api/display')).status_code == 401


async def test_remote_preview_is_read_only_bounded_and_strips_active_content(clients, monkeypatch):
    apps, _, admin, _ = clients
    await sign_in(admin)
    apps.controller.runtime = type('PreviewTarget', (), {'base_url': lambda self, lane: 'http://127.0.0.1:18180'})()
    requests = []

    def upstream(request):
        requests.append(request)
        assert request.method == 'GET' and str(request.url) == 'http://127.0.0.1:18180/en/operations/network-equipment-maintenance'
        assert 'cookie' not in request.headers and 'authorization' not in request.headers
        return httpx.Response(503, text='<html><head><link rel="stylesheet" href="/_assets/css/app.css"><script>parent.fetch("/api/admin/state")</script></head><body onload="alert(1)"><h1>Original procedure unavailable</h1></body></html>',
                              headers={'Content-Type': 'text/html', 'Set-Cookie': 'upstream=never-forward'})

    original_client = httpx.AsyncClient
    monkeypatch.setattr('local_sre.preview.httpx.AsyncClient', lambda **kwargs: original_client(transport=httpx.MockTransport(upstream), **kwargs))
    prefix = '/monitor/preview/lane-1'
    response = await admin.get(prefix + '/en/operations/network-equipment-maintenance')
    assert response.status_code == 503 and 'Original procedure unavailable' in response.text
    assert f'href="{prefix}/_assets/css/app.css"' in response.text
    assert '<script' not in response.text and 'onload' not in response.text
    assert "script-src 'none'" in response.headers['content-security-policy']
    assert 'set-cookie' not in response.headers
    for path in ['/graphql', '/api/admin/state', '/_assets/../../api/admin/state', '/_assets/%252e%252e/secret']:
        assert (await admin.get(prefix + path)).status_code in [400, 404]
    assert (await admin.post(prefix + '/en/operations/network-equipment-maintenance', json={})).status_code == 405
    assert len(requests) == 1


@pytest.mark.parametrize('status,body', [(302, b''), (200, b'x' * (4 * 1024 * 1024 + 1))])
async def test_preview_refuses_upstream_redirects_and_oversized_bodies(clients, monkeypatch, status, body):
    apps, _, admin, _ = clients
    await sign_in(admin)
    apps.controller.runtime = type('PreviewTarget', (), {'base_url': lambda self, lane: 'http://127.0.0.1:18180'})()
    original_client = httpx.AsyncClient
    def upstream(request):
        return httpx.Response(status, content=body, headers={'Location': 'http://unrelated.invalid/'})
    monkeypatch.setattr('local_sre.preview.httpx.AsyncClient', lambda **kwargs: original_client(transport=httpx.MockTransport(upstream), **kwargs))
    response = await admin.get('/monitor/preview/lane-1/en/operations/network-equipment-maintenance')
    assert response.status_code == 502
    assert 'location' not in response.headers


async def test_preview_rejects_nonloopback_origin_without_a_request(clients):
    apps, _, admin, _ = clients
    await sign_in(admin)
    apps.controller.runtime = type('PreviewTarget', (), {'base_url': lambda self, lane: 'http://example.invalid'})()
    assert (await admin.get('/monitor/preview/lane-1/en/operations/network-equipment-maintenance')).status_code == 503
