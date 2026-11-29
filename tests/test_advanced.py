import asyncio
from contextlib import AsyncExitStack

import httpx
import pytest

from local_sre.api import create_apps
from local_sre.settings import Settings

from .helpers import AgentFixture, TargetFixture
from .test_workflow import settled


@pytest.mark.parametrize("finish", ["repair", "stop_with_quarantined_scenario"])
async def test_three_scenarios_have_distinct_owners_proposals_and_application_targets(tmp_path, finish):
    target = TargetFixture()
    apps = create_apps(
        Settings(
            state_dir=tmp_path,
            admin_password="test-only",
            lane_count=3,
            allowed_hosts=("localhost",),
            enable_advanced=True,
        ),
        target,
        AgentFixture(),
    )
    async with AsyncExitStack() as stack:
        admin = await stack.enter_async_context(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=apps.admin), base_url="http://localhost")
        )
        login = (await admin.post("/api/admin/login", json={"password": "test-only"})).json()
        admin.headers["X-CSRF-Token"] = login["csrf"]
        await admin.post("/api/admin/admission", json={"enabled": True})
        guests = [
            await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=apps.public), base_url="http://localhost")
            )
            for _ in range(3)
        ]
        faults = ["database_address", "proxy_port", "database_stopped"]
        for n, guest in enumerate(guests):
            lane = f"lane-{n + 1}"
            await admin.post(f"/api/admin/lanes/{lane}/scenario", json={"faults": [faults[n]]})
        for _ in range(100):
            state = (await admin.get("/api/admin/state")).json()
            if all(lane["status"] == "incident_ready" for lane in state["lanes"]):
                break
            await asyncio.sleep(0.01)
        for n, guest in enumerate(guests):
            key = state["lanes"][n]["invitation_url"].split("#key=")[1]
            p = (await guest.post("/api/join", json={"key": key, "name": f"Attendee {n + 1}"})).json()
            guest.headers["X-CSRF-Token"] = p["csrf"]
            assert (
                await admin.post(f"/api/admin/participants/{p['id']}/activate", json={})
            ).status_code == 200
            await guest.post("/api/guest/investigate", json={})
        for _ in range(100):
            state = (await admin.get("/api/admin/state")).json()
            if all(lane["status"] == "awaiting_approval" for lane in state["lanes"]):
                break
            await asyncio.sleep(0.01)
        proposals = [(await g.get("/api/guest/state")).json()["proposal"]["id"] for g in guests]
        assert len(set(proposals)) == 3
        assert (
            await guests[0].post("/api/guest/approve", json={"proposal_id": proposals[1]})
        ).status_code == 409
        if finish == "stop_with_quarantined_scenario":
            with apps.controller.store.transaction() as state:
                state["lanes"]["lane-1"].update(status="blocked", reconciliation_required=True)
            confirmation = (
                await admin.post("/api/admin/confirmations", json={"operation": "stop_booth"})
            ).json()["confirmation"]
            assert (
                await admin.post("/api/admin/stop", json={"confirmation": confirmation})
            ).status_code == 200
            for guest in guests:
                assert (await guest.get("/api/guest/state")).status_code == 401
            assert (await admin.get("/api/admin/state")).json()["admission_open"] is False
            await apps.workflow.close()
            return
        for guest, proposal in zip(guests, proposals):
            assert (await guest.post("/api/guest/approve", json={"proposal_id": proposal})).status_code == 202
        for _ in range(100):
            state = (await admin.get("/api/admin/state")).json()
            if all(lane["status"] == "resolved" for lane in state["lanes"]):
                break
            await asyncio.sleep(0.01)
        assert all(lane["status"] == "resolved" for lane in state["lanes"])
        assert target.faults == {"lane-1": [], "lane-2": [], "lane-3": []}
    await apps.workflow.close()


async def test_combined_incident_requires_three_fresh_approvals(tmp_path):
    target = TargetFixture()
    apps = create_apps(
        Settings(
            state_dir=tmp_path, admin_password="test-only", enable_advanced=True, allowed_hosts=("localhost",)
        ),
        target,
        AgentFixture(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apps.admin), base_url="http://localhost"
    ) as admin:
        login = (await admin.post("/api/admin/login", json={"password": "test-only"})).json()
        admin.headers["X-CSRF-Token"] = login["csrf"]
        await admin.post("/api/admin/mode", json={"mode": "local"})
        await admin.post(
            "/api/admin/lanes/lane-1/scenario",
            json={"faults": ["database_address", "proxy_port", "database_stopped"]},
        )
        await settled(admin, {"incident_ready"})
        await admin.post("/api/admin/local/lane-1/investigate", json={})
        seen = set()
        for _ in range(3):
            state = await settled(admin, {"awaiting_approval"})
            proposal = state["lanes"][0]["proposal"]["id"]
            assert proposal not in seen
            seen.add(proposal)
            assert (
                await admin.post("/api/admin/local/lane-1/approve", json={"proposal_id": proposal})
            ).status_code == 202
            await asyncio.sleep(0.02)
        assert (await settled(admin, {"resolved"}))["lanes"][0]["verification"]["ok"] is True
        assert target.faults["lane-1"] == []
    await apps.workflow.close()
