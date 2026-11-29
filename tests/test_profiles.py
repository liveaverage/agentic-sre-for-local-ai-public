import asyncio
from dataclasses import replace

import httpx
import pytest

from local_sre.api import create_apps
from local_sre.settings import Settings

from .helpers import AgentFixture, TargetFixture
from .test_workflow import booth as booth
from .test_workflow import ready, settled


async def test_expanding_and_restoring_profile_retains_history_and_revokes_hidden_access(booth):
    first, target, guest, admin = booth
    await ready(booth)
    await guest.post("/api/guest/investigate", json={})
    view = await settled(admin, {"awaiting_approval"})
    await guest.post("/api/guest/approve", json={"proposal_id": view["lanes"][0]["proposal"]["id"]})
    await settled(admin, {"resolved"})
    history = first.controller.store.read()["jobs"]
    await first.workflow.close()

    expanded = create_apps(
        replace(first.controller.settings, lane_count=3, enable_advanced=True), target, AgentFixture()
    )
    assert len(expanded.controller.display()["lanes"]) == 3
    assert expanded.controller.store.read()["jobs"] == history
    # A completed historical job is not interrupted work, and its old page result is not current.
    original = expanded.controller.display()["lanes"][0]
    assert original["status"] != "blocked" and original["verification"] is None
    expanded.controller.admission(True)
    key = expanded.controller.display()["lanes"][1]["invitation_url"].split("#key=")[1]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=expanded.public), base_url="http://guest.test"
    ) as second_guest:
        joined = await second_guest.post("/api/join", json={"key": key, "name": "Second scenario"})
        assert joined.status_code == 201
        old_cookies = second_guest.cookies
        await expanded.workflow.close()

        restored = create_apps(first.controller.settings, target, AgentFixture())
        assert len(restored.controller.display()["lanes"]) == 1
        assert restored.controller.store.read()["jobs"] == history
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=restored.public),
                base_url="http://guest.test",
                cookies=old_cookies,
            ) as old_guest,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=restored.admin), base_url="http://admin.test"
            ) as presenter,
        ):
            assert (await old_guest.get("/api/guest/state")).status_code == 401
            login = await presenter.post(
                "/api/admin/login", json={"password": "test-only-presenter-password"}
            )
            presenter.headers["X-CSRF-Token"] = login.json()["csrf"]
            assert (
                await presenter.post("/api/admin/lanes/lane-2/scenario", json={"faults": ["proxy_port"]})
            ).status_code == 404
            assert (await presenter.post("/api/admin/mode", json={"mode": "local"})).status_code == 200
        await restored.workflow.close()


@pytest.mark.parametrize("production", [False, True])
async def test_disabled_scenario_with_uncertain_repair_still_blocks_mode_change(tmp_path, production):
    class UncertainTarget(TargetFixture):
        uncertain = False

        def safe_to_reset(self, lane):
            return lane != "lane-2" or not self.uncertain

        async def repair(self, lane, action):
            self.uncertain = True
            folder = tmp_path / lane
            folder.mkdir(exist_ok=True)
            (folder / "operation-uncertain").touch()
            raise RuntimeError("Accepted operation has an uncertain outcome")

    target = UncertainTarget()
    settings = Settings(
        state_dir=tmp_path,
        admin_password="test-only",
        lane_count=3,
        enable_advanced=True,
        allowed_hosts=("localhost",),
        runtime_backend="kubernetes",
    )
    expanded = create_apps(settings, target, AgentFixture())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=expanded.admin), base_url="http://localhost"
    ) as admin:
        login = (await admin.post("/api/admin/login", json={"password": "test-only"})).json()
        admin.headers["X-CSRF-Token"] = login["csrf"]
        assert (await admin.post("/api/admin/mode", json={"mode": "local"})).status_code == 200
        await admin.post("/api/admin/lanes/lane-2/scenario", json={"faults": ["proxy_port"]})

        async def second_scenario(expected):
            for _ in range(100):
                state = (await admin.get("/api/admin/state")).json()["lanes"][1]
                if state["status"] == expected:
                    return state
                await asyncio.sleep(0.01)
            raise AssertionError(f"Scenario did not reach {expected}: {state['status']}")

        await second_scenario("incident_ready")
        await admin.post("/api/admin/local/lane-2/investigate", json={})
        proposal = (await second_scenario("awaiting_approval"))["proposal"]["id"]
        await admin.post("/api/admin/local/lane-2/approve", json={"proposal_id": proposal})
        await second_scenario("needs_review")
    await expanded.workflow.close()

    restored = create_apps(
        replace(settings, lane_count=1, enable_advanced=False),
        runtime=None if production else target,
        agent=AgentFixture(),
        production=production,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=restored.admin), base_url="http://localhost"
    ) as admin:
        login = (await admin.post("/api/admin/login", json={"password": "test-only"})).json()
        admin.headers["X-CSRF-Token"] = login["csrf"]
        assert (await admin.post("/api/admin/mode", json={"mode": "local"})).status_code == 409
    await restored.workflow.close()
