import httpx

from local_sre.api import create_apps

from .test_admission import clients as clients
from .test_workflow import booth as booth
from .test_workflow import ready, settled


async def test_untrusted_host_cannot_read_invitation(clients):
    _, guest, _, monitor = clients
    assert (await monitor.get("/api/display", headers={"Host": "attacker.invalid"})).status_code == 400
    assert (await guest.get("/api/qr/lane-1.svg")).status_code == 404
    assert (await guest.post("/mcp", json={})).status_code == 404


async def test_expired_invitation_and_guest_fail_closed(clients):
    apps, guest, _, monitor = clients
    key = (await monitor.get("/api/display")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
    with apps.controller.store.transaction() as state:
        for item in state["invitations"].values():
            item["expires"] = 0
    assert (await guest.post("/api/join", json={"key": key, "name": "Avery"})).status_code == 409


async def test_restart_revokes_sessions_and_blocks_interrupted_work(booth):
    apps, _, guest, admin = booth
    await ready(booth)
    key = apps.controller.display()["lanes"][0]["invitation_url"].split("#key=")[1]
    with apps.controller.store.transaction() as state:
        state["lanes"]["lane-1"]["job"] = "interrupted-run"
    fresh = create_apps(apps.controller.settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=fresh.public), base_url="http://guest.test", cookies=guest.cookies
    ) as restarted:
        assert (await restarted.get("/api/guest/state")).status_code == 401
        assert fresh.controller.display()["admission_open"] is False
        assert fresh.controller.display()["lanes"][0]["invitation_url"] is None
        fresh.controller.admission(True)
        assert (await restarted.post("/api/join", json={"key": key, "name": "Old QR"})).status_code == 409
    assert fresh.controller.store.read()["lanes"]["lane-1"]["status"] == "blocked"
    assert (await admin.get("/api/admin/state")).status_code == 401


async def test_stop_booth_revokes_everyone_and_pauses_admission(booth):
    apps, _, guest, admin = booth
    await ready(booth)
    c = (await admin.post("/api/admin/confirmations", json={"operation": "stop_booth"})).json()
    assert (await admin.post("/api/admin/stop", json=c | {"operation": "stop_booth"})).status_code == 422
    assert (await admin.post("/api/admin/stop", json={"confirmation": c["confirmation"]})).status_code == 200
    assert (await guest.get("/api/guest/state")).status_code == 401
    assert (await admin.get("/api/admin/state")).json()["admission_open"] is False
    assert (await admin.post("/api/admin/stop", json={"confirmation": c["confirmation"]})).status_code == 409


async def test_local_walkthrough_uses_presenter_authority_and_same_approval(booth):
    _, target, guest, admin = booth
    assert (await admin.post("/api/admin/mode", json={"mode": "local"})).status_code == 200
    await admin.post("/api/admin/lanes/lane-1/scenario", json={"faults": ["proxy_port"]})
    await settled(admin, {"incident_ready"})
    assert (await guest.post("/api/guest/investigate", json={})).status_code == 401
    assert (await admin.post("/api/admin/local/lane-1/investigate", json={})).status_code == 202
    view = await settled(admin, {"awaiting_approval"})
    assert target.faults["lane-1"] == ["proxy_port"]
    proposal = view["lanes"][0]["proposal"]["id"]
    assert (
        await admin.post("/api/admin/local/lane-1/approve", json={"proposal_id": proposal})
    ).status_code == 202
    await settled(admin, {"resolved"})
    assert target.faults["lane-1"] == []


async def test_private_tools_require_key_and_deny_shell(clients):
    apps, *_ = clients
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.tools), base_url="http://localhost"
    ) as tools:
        assert (await tools.post("/mcp", json={"method": "tools/list", "id": 1})).status_code == 401
        tools.headers["Authorization"] = "Bearer test-only-tools-key"
        inventory = (await tools.post("/mcp", json={"id": 1, "method": "tools/list"})).json()["result"][
            "tools"
        ]
        assert {t["name"] for t in inventory} == {
            "inspect_portal",
            "read_recovery_knowledge",
            "propose_repair",
        }
        denied = (
            await tools.post(
                "/mcp",
                json={
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "shell", "arguments": {"run_nonce": "guessed", "command": "id"}},
                },
            )
        ).json()
        assert denied["result"]["isError"] is True


async def test_failed_next_reset_cannot_retain_previous_success(booth):
    _, target, _, admin = booth
    await admin.post("/api/admin/lanes/lane-1/scenario", json={"faults": []})
    await settled(admin, {"ready"})
    target.fail_verification = True
    await admin.post("/api/admin/lanes/lane-1/scenario", json={"faults": ["database_address"]})
    result = await settled(admin, {"blocked"})
    assert result["lanes"][0]["verification"] is None


async def test_interrupted_transition_requires_reconciliation_before_another_reset(booth):
    apps, target, _, _ = booth
    with apps.controller.store.transaction() as state:
        lane = state["lanes"]["lane-1"]
        lane.update(status="resetting", job=None, transition_inflight=True)
    restarted = create_apps(apps.controller.settings, target, apps.controller.agent)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=restarted.admin), base_url="http://admin.test"
    ) as admin:
        login = (
            await admin.post("/api/admin/login", json={"password": "test-only-presenter-password"})
        ).json()
        admin.headers["X-CSRF-Token"] = login["csrf"]
        assert (await admin.get("/api/admin/state")).json()["lanes"][0]["status"] == "blocked"
        assert (await admin.post("/api/admin/lanes/lane-1/scenario", json={"faults": []})).status_code == 409


async def test_approval_from_another_authenticated_participant_is_rejected(booth):
    apps, _, guest, admin = booth
    await ready(booth)
    await guest.post("/api/guest/investigate", json={})
    await settled(admin, {"awaiting_approval"})
    proposal = (await guest.get("/api/guest/state")).json()["proposal"]["id"]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.public), base_url="http://guest.test"
    ) as other:
        key = (await admin.get("/api/admin/state")).json()["lanes"][0]["invitation_url"].split("#key=")[1]
        joined = (await other.post("/api/join", json={"key": key, "name": "Jordan"})).json()
        r = await other.post(
            "/api/guest/approve", json={"proposal_id": proposal}, headers={"X-CSRF-Token": joined["csrf"]}
        )
        assert r.status_code == 403
