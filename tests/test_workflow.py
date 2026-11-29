import asyncio

import httpx
import pytest

from local_sre.api import create_apps
from local_sre.settings import Settings

from .helpers import AgentFixture, TargetFixture


@pytest.fixture
async def booth(tmp_path):
    target = TargetFixture()
    apps = create_apps(
        Settings(
            state_dir=tmp_path,
            admin_password="test-only-presenter-password",
            allowed_hosts=("guest.test", "admin.test", "localhost"),
        ),
        runtime=target,
        agent=AgentFixture(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.public), base_url="http://guest.test"
    ) as g:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=apps.admin), base_url="http://admin.test"
        ) as a:
            login = (
                await a.post("/api/admin/login", json={"password": "test-only-presenter-password"})
            ).json()
            a.headers["X-CSRF-Token"] = login["csrf"]
            await a.post("/api/admin/admission", json={"enabled": True})
            yield apps, target, g, a
    await apps.workflow.close()


async def settled(admin, expected, attempts=1000):
    for _ in range(attempts):
        state = (await admin.get("/api/admin/state")).json()
        if state["lanes"][0]["status"] in expected:
            return state
        await asyncio.sleep(0.01)
    raise AssertionError(f"Never reached {expected}; last phase {state['lanes'][0]['status']}")


async def activate(guest, admin):
    key = (await admin.get("/api/admin/state")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
    joined = (await guest.post("/api/join", json={"key": key, "name": "Avery"})).json()
    guest.headers["X-CSRF-Token"] = joined["csrf"]
    result = await admin.post(f"/api/admin/participants/{joined['id']}/activate", json={})
    assert result.status_code == 200, result.text
    return joined


async def ready(booth):
    _, _, guest, admin = booth
    assert (
        await admin.post("/api/admin/lanes/lane-1/scenario", json={"faults": ["database_address"]})
    ).status_code == 202
    await settled(admin, {"incident_ready"})
    await activate(guest, admin)


async def test_actual_proposal_requires_exact_owner_and_single_use_approval(booth):
    apps, target, guest, admin = booth
    await ready(booth)
    assert (await guest.post("/api/guest/investigate", json={})).status_code == 202
    await settled(admin, {"awaiting_approval"})
    proposal = (await guest.get("/api/guest/state")).json()["proposal"]
    assert target.faults["lane-1"] == ["database_address"]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.public), base_url="http://guest.test"
    ) as stranger:
        assert (
            await stranger.post("/api/guest/approve", json={"proposal_id": proposal["id"]})
        ).status_code == 401
    response = await guest.post("/api/guest/approve", json={"proposal_id": proposal["id"]})
    assert response.status_code == 202, response.text
    replay = await guest.post("/api/guest/approve", json={"proposal_id": proposal["id"]})
    assert replay.status_code in [401, 409]
    result = await settled(admin, {"resolved"})
    assert result["lanes"][0]["verification"]["content_verified"] is True
    assert target.faults["lane-1"] == []
    assert (await guest.get("/api/guest/state")).status_code == 401


async def test_reset_revokes_immediately_but_waits_for_inflight_mutation(booth):
    apps, target, guest, admin = booth
    await ready(booth)
    await guest.post("/api/guest/investigate", json={})
    await settled(admin, {"awaiting_approval"})
    proposal = (await guest.get("/api/guest/state")).json()["proposal"]
    target.allow_repair.clear()
    await guest.post("/api/guest/approve", json={"proposal_id": proposal["id"]})
    await asyncio.wait_for(target.repair_started.wait(), 1)
    assert (await admin.post("/api/admin/lanes/lane-1/scenario", json={"faults": []})).status_code == 202
    assert (await guest.get("/api/guest/state")).status_code == 401
    assert (await admin.get("/api/admin/state")).json()["lanes"][0]["status"] == "stopping"
    assert target.faults["lane-1"] == ["database_address"]
    target.allow_repair.set()
    state = await settled(admin, {"ready"})
    assert state["lanes"][0]["verification"]["ok"] is True
    assert (await guest.post("/api/guest/approve", json={"proposal_id": proposal["id"]})).status_code == 401


async def test_failed_verification_never_reports_recovery(booth):
    _, target, guest, admin = booth
    await ready(booth)
    target.fail_verification = True
    await guest.post("/api/guest/investigate", json={})
    await settled(admin, {"awaiting_approval"})
    proposal = (await guest.get("/api/guest/state")).json()["proposal"]
    await guest.post("/api/guest/approve", json={"proposal_id": proposal["id"]})
    state = await settled(admin, {"needs_review"})
    assert state["lanes"][0]["verification"]["ok"] is False
    assert (await guest.get("/api/guest/state")).status_code == 401


async def test_clear_queue_requires_a_fresh_one_use_presenter_confirmation(booth):
    _, _, guest, admin = booth
    key = (await admin.get("/api/admin/state")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
    await guest.post("/api/join", json={"key": key, "name": "Jordan"})
    assert (await admin.post("/api/admin/queue/clear", json={})).status_code == 422
    confirmation = (await admin.post("/api/admin/confirmations", json={"operation": "clear_queue"})).json()
    body = {"confirmation": confirmation["confirmation"]}
    assert (await admin.post("/api/admin/queue/clear", json=body)).status_code == 200
    assert (await admin.post("/api/admin/queue/clear", json=body)).status_code == 409
    assert (await admin.get("/api/admin/state")).json()["queue"] == []
