#!/usr/bin/env python3
"""Exercise real guest revocation during native inference and a Kubernetes repair.

Run only on the prepared booth host with admission closed and no active attendees.
This changes the demo application. Failures preserve the controller's quarantine.
No native run, adapter, or model responses are replaced with fixtures.
"""

import asyncio
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".state"
LANE = "lane-1"
NATIVE_URL = os.environ.get("SRE_HERMES_URL")
if not NATIVE_URL:
    raise ValueError("Set SRE_HERMES_URL to the qualified sandbox's recorded loopback endpoint.")
native_target = urlsplit(NATIVE_URL)
if (
    native_target.scheme not in ["http", "https"]
    or native_target.hostname not in ["127.0.0.1", "localhost", "::1"]
    or native_target.username
    or native_target.password
    or native_target.query
    or native_target.fragment
    or native_target.path not in ["", "/"]
):
    raise ValueError("Lifecycle qualification requires the recorded loopback Hermes endpoint.")


def stored():
    with sqlite3.connect(f"file:{STATE / 'control.sqlite3'}?mode=ro", uri=True) as db:
        return json.loads(db.execute("SELECT body FROM state WHERE id=1").fetchone()[0])


async def until(check, seconds=120):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = await check()
        if result:
            return result
        await asyncio.sleep(0.01)
    raise RuntimeError("Real lifecycle qualification exceeded its deadline.")


async def main():
    os.umask(0o077)
    started = time.time()
    receipt = {"started_at": started, "cases": [], "scope": "Real native runs and Kubernetes repairs; not WAN/reboot attestation."}
    async with (
        httpx.AsyncClient(base_url="http://127.0.0.1:8089", trust_env=False, timeout=90) as admin,
        httpx.AsyncClient(base_url="http://127.0.0.1:8088", trust_env=False, timeout=10) as guest,
        httpx.AsyncClient(base_url="http://127.0.0.1:8090", trust_env=False, timeout=10) as tools,
        httpx.AsyncClient(
            base_url=NATIVE_URL, trust_env=False, timeout=10,
            headers={"Authorization": "Bearer " + (STATE / "hermes-api-key").read_text().strip()},
        ) as native,
    ):
        async def call(client, path, body=None):
            response = await (client.get(path) if body is None else client.post(path, json=body))
            response.raise_for_status()
            return response.json()

        login = await call(admin, "/api/admin/login", {"password": (STATE / "presenter-password").read_text().strip()})
        admin.headers["X-CSRF-Token"] = login["csrf"]
        initial = await call(admin, "/api/admin/state")
        if initial["admission_open"] or any(lane["active_id"] for lane in initial["lanes"]):
            raise RuntimeError("Close admission and end attendee turns before qualification.")
        await call(admin, "/api/admin/mode", {"mode": "remote"})

        async def phase(expected):
            view = await call(admin, f"/api/admin/lanes/{LANE}/evidence")
            if view["status"] in ["blocked", "needs_review"]:
                raise RuntimeError("Runtime requires presenter review; preserve its quarantine.")
            return view if view["status"] in expected else None

        async def enter():
            await call(admin, f"/api/admin/lanes/{LANE}/scenario", {"faults": ["database_address"]})
            await until(lambda: phase({"incident_ready"}))
            await call(admin, "/api/admin/admission", {"enabled": True})
            view = await call(admin, "/api/admin/state")
            key = parse_qs(urlsplit(view["lanes"][0]["invitation_url"]).fragment)["key"][0]
            joined = await call(guest, "/api/join", {"key": key, "name": "Lifecycle check"})
            # Production guest cookies are HTTPS-only. This same-host loopback harness talks
            # directly to HTTP behind that HTTPS ingress; replay only its own freshly issued
            # cookie explicitly, without changing server cookie or session validation.
            session_cookie = guest.cookies.get('sre_guest')
            if not session_cookie:
                raise RuntimeError('The qualification guest did not receive a session cookie.')
            guest.headers['Cookie'] = 'sre_guest=' + session_cookie
            replay = await guest.post("/api/join", json={"key": key, "name": "Replay"})
            if replay.status_code != 409:
                raise RuntimeError("Claimed invitation was accepted twice.")
            guest.headers["X-CSRF-Token"] = joined["csrf"]
            await call(admin, "/api/admin/admission", {"enabled": False})
            await call(admin, f"/api/admin/participants/{joined['id']}/activate", {})
            await call(guest, "/api/guest/investigate", {})
            state = stored()
            return state["jobs"][state["lanes"][LANE]["job"]]

        async def revoke_and_restore(job, case):
            at = time.monotonic()
            before = stored()["lanes"][LANE]["generation"]
            await call(admin, f"/api/admin/lanes/{LANE}/scenario", {"faults": []})
            for path in ["/api/guest/state", "/api/guest/investigate"]:
                response = await (guest.get(path) if path.endswith("state") else guest.post(path, json={}))
                if response.status_code not in [401, 403]:
                    raise RuntimeError("Revoked guest retained authority.")
            denied = await tools.post("/mcp", headers={"Authorization": "Bearer " + (STATE / "tools-key").read_text().strip()}, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "inspect_portal", "arguments": {"run_nonce": job["id"]}},
            })
            denied.raise_for_status()
            if denied.json()["result"]["isError"] is not True:
                raise RuntimeError("Retired run nonce retained tool authority.")
            ready = await until(lambda: phase({"ready"}))
            final = stored()
            native_id = final["jobs"][job["id"]].get("hermes_run_id")
            terminal = await call(native, "/v1/runs/" + native_id)
            if terminal["status"] not in ["completed", "cancelled", "failed"]:
                raise RuntimeError("Application restored before native run became terminal.")
            if case == "reset_during_native_investigation" and terminal["status"] != "cancelled":
                raise RuntimeError("Cancellation was not observed; this trial is inconclusive.")
            if ready["generation"] <= before or not ready["verification"]["ok"]:
                raise RuntimeError("Restored generation/page/database did not verify.")
            if final["jobs"][job["id"]]["status"] != "cancelled":
                raise RuntimeError("Retired adapter work did not drain.")
            if any((STATE / LANE / name).exists() for name in ["operation-inflight", "operation-uncertain"]):
                raise RuntimeError("Prior application operation still requires reconciliation.")
            receipt["cases"].append({
                "case": case, "seconds_to_verified_baseline": round(time.monotonic() - at, 3),
                "native_terminal_status": terminal["status"], "retired_job_status": final["jobs"][job["id"]]["status"],
                "native_run_sha256": hashlib.sha256(native_id.encode()).hexdigest(),
                "guest_revoked": True, "old_nonce_denied": True, "invitation_replay_denied": True,
                "verification": ready["verification"],
            })

        try:
            job = await enter()

            async def running():
                latest = stored()["jobs"][job["id"]]
                if not latest.get("hermes_run_id"):
                    return None
                status = await call(native, "/v1/runs/" + latest["hermes_run_id"])
                return latest if status["status"] == "running" else None

            job = await until(running, seconds=15)
            await revoke_and_restore(job, "reset_during_native_investigation")

            job = await enter()
            await until(lambda: phase({"awaiting_approval"}))
            current = await call(guest, "/api/guest/state")
            proposal_id = current["proposal"]["id"]
            await call(guest, "/api/guest/approve", {"proposal_id": proposal_id})

            async def mutating():
                latest = stored()["jobs"][job["id"]]
                return latest if latest["status"] == "repairing" and (STATE / LANE / "operation-inflight").exists() else None

            job = await until(mutating, seconds=5)
            await revoke_and_restore(job, "reset_during_real_adapter_mutation")
            replay = await guest.post("/api/guest/approve", json={"proposal_id": proposal_id})
            if replay.status_code not in [401, 403, 409]:
                raise RuntimeError("Retired approval was replayed.")
            receipt["cases"][-1]["approval_replay_denied"] = True
            receipt["cases"][-1]["real_mutation_inflight_observed"] = True
            await call(admin, "/api/admin/mode", {"mode": "local"})
            receipt["ok"] = True
        finally:
            await call(admin, "/api/admin/admission", {"enabled": False})
            receipt["completed_at"] = time.time()
            target = STATE / f"lifecycle-qualification-{int(started)}.json"
            target.write_text(json.dumps(receipt, indent=2))
            target.chmod(0o600)
            print(str(target))


asyncio.run(main())
