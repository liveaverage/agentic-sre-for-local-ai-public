import asyncio

import httpx
import pytest

from local_sre.api import create_apps
from local_sre.settings import Settings


@pytest.fixture
async def clients(tmp_path):
    apps = create_apps(
        Settings(
            state_dir=tmp_path,
            admin_password="test-only-presenter-password",
            allowed_hosts=("guest.test", "admin.test", "localhost"),
            tools_key="test-only-tools-key",
        )
    )
    apps.controller.admission(True)  # Presenter explicitly opens the prepared test booth.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.public), base_url="http://guest.test"
    ) as guest:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=apps.admin), base_url="http://admin.test"
        ) as admin:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=apps.monitor), base_url="http://localhost"
            ) as monitor:
                yield apps, guest, admin, monitor


async def test_invitation_is_not_spent_by_preview_and_has_one_atomic_claim(clients):
    apps, guest, admin, monitor = clients
    display = (await monitor.get("/api/display")).json()
    invitation = display["lanes"][0]["invitation_url"].split("#key=")[1]
    assert (await guest.get("/join")).status_code == 200
    assert (await guest.get("/join")).status_code == 200
    results = await asyncio.gather(
        *[guest.post("/api/join", json={"key": invitation, "name": name}) for name in ["Avery", "Jordan"]]
    )
    assert sorted(r.status_code for r in results) == [201, 409]
    joined = next(r for r in results if r.status_code == 201)
    assert joined.json()["status"] == "pending"
    assert "HttpOnly" in joined.headers["set-cookie"]
    assert len((await monitor.get("/api/display")).json()["queue"]) == 1
    assert (await monitor.get("/api/display")).json()["lanes"][0]["invitation_url"] != display["lanes"][0][
        "invitation_url"
    ]
    assert (await guest.post("/api/guest/investigate", json={})).status_code in [401, 403]


async def test_invitation_check_is_read_only_and_rejects_claimed_or_paused_invites(clients):
    apps, guest, _, monitor = clients
    key = (await monitor.get("/api/display")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
    for _ in range(2):
        response = await guest.post('/api/invitation/check', json={'key': key})
        assert response.status_code == 200
        assert response.json()['status'] == 'ready'
        assert 0 < response.json()['expires_in'] <= apps.controller.settings.invitation_ttl
        assert key not in response.text
    assert not apps.controller.display()['queue']
    apps.controller.admission(False)
    assert (await guest.post('/api/invitation/check', json={'key': key})).status_code == 403
    apps.controller.admission(True)
    # Pausing admission revokes the earlier QR. Use the newly issued invitation.
    assert (await guest.post('/api/invitation/check', json={'key': key})).status_code == 409
    key = (await monitor.get("/api/display")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
    assert (await guest.post('/api/join', json={'key': key, 'name': 'Avery'})).status_code == 201
    assert (await guest.post('/api/invitation/check', json={'key': key})).status_code == 409


async def test_presenter_interface_and_credentials_are_not_public(clients):
    apps, guest, admin, monitor = clients
    assert (await guest.get("/api/admin/state")).status_code == 404
    assert (await guest.get("/api/display")).status_code == 404
    assert (
        await guest.post("/api/admin/login", json={"password": "test-only-presenter-password"})
    ).status_code == 404
    assert (await admin.get("/api/admin/state")).status_code == 401
    assert (await admin.post("/api/admin/login", json={"password": "incorrect-password"})).status_code == 401
    login = await admin.post("/api/admin/login", json={"password": "test-only-presenter-password"})
    assert login.status_code == 200
    assert (await admin.get("/api/admin/state")).status_code == 200
    assert (await admin.post("/api/admin/admission", json={"enabled": False})).status_code == 403
    assert (
        await admin.post(
            "/api/admin/admission", json={"enabled": False}, headers={"X-CSRF-Token": login.json()["csrf"]}
        )
    ).status_code == 200
    state = (await monitor.get("/api/display")).json()
    assert state["admission_open"] is False
    assert state["lanes"][0]["invitation_url"] is None


async def test_claim_rejects_unrecognized_fields_and_browser_origin(clients):
    apps, guest, _, monitor = clients
    key = (await monitor.get("/api/display")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
    assert (
        await guest.post("/api/join", json={"key": key, "name": "Avery", "role": "admin"})
    ).status_code == 422
    assert (
        await guest.post(
            "/api/join", json={"key": key, "name": "Avery"}, headers={"Origin": "https://unrelated.invalid"}
        )
    ).status_code == 403


async def test_shutdown_revokes_admission_before_any_async_teardown(clients):
    apps, guest, admin, monitor = clients
    invitation = (await monitor.get("/api/display")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
    apps.workflow.revoke_for_shutdown()
    assert (await guest.post("/api/join", json={"key": invitation, "name": "Avery"})).status_code == 503
    assert (
        await admin.post("/api/admin/login", json={"password": "test-only-presenter-password"})
    ).status_code == 503
    display = (await monitor.get("/api/display")).json()
    assert display["admission_open"] is False
    assert display["lanes"][0]["invitation_url"] is None


async def test_https_guest_configuration_preserves_independent_http_loopback_signin(tmp_path):
    apps = create_apps(
        Settings(
            state_dir=tmp_path,
            admin_password="test-only",
            public_url="https://guest.test",
            secure_cookies=True,
            allowed_hosts=("127.0.0.1", "admin.test", "guest.test"),
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.admin), base_url="http://127.0.0.1:8089"
    ) as local:
        login = await local.post("/api/admin/login", json={"password": "test-only"})
        assert login.status_code == 200
        assert "Secure" not in login.headers["set-cookie"]
        assert (await local.get("/api/admin/state")).status_code == 200
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.admin), base_url="https://admin.test"
    ) as remote:
        login = await remote.post("/api/admin/login", json={"password": "test-only"})
        assert "Secure" in login.headers["set-cookie"]
