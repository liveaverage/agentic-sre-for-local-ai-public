#!/usr/bin/env python3
"""Run actual local API turns with scripted presenter approvals, never a fixture.

Changes only demo scenarios. Run with admission closed and no active booth attendees.
This measures automated turns, excluding human think time. It does not attest WAN isolation.
"""

import argparse
import asyncio
import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
FAULTS = ["database_address", "proxy_port", "database_stopped"]
parser = argparse.ArgumentParser()
parser.add_argument("--lanes", type=int, choices=[1, 2, 3], default=1)
parser.add_argument("--combined", action="store_true")
parser.add_argument("--serial", action="store_true", help="Qualify each configured incident in sequence against one model slot.")
parser.add_argument("--fault", choices=FAULTS, help="Qualify one independent fault in the single-scenario profile.")
args = parser.parse_args()
if args.fault and (args.lanes != 1 or args.combined):
    parser.error("--fault requires one scenario and cannot be combined with --combined")


async def main():
    started = time.time()
    password = (ROOT / ".state/presenter-password").read_text().strip()
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8089", trust_env=False, timeout=90) as client:

        async def call(path, body=None):
            response = await (client.get(path) if body is None else client.post(path, json=body))
            response.raise_for_status()
            return response.json()

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                if (await client.get("/", timeout=2)).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.2)
        else:
            raise RuntimeError("The local presenter service did not become ready.")
        login = await call("/api/admin/login", {"password": password})
        client.headers["X-CSRF-Token"] = login["csrf"]
        initial = await call("/api/admin/state")
        if initial["admission_open"] or any(lane["active_id"] for lane in initial["lanes"]):
            raise RuntimeError("Pause admission and end all attendee turns before qualification.")
        if len(initial["lanes"]) < args.lanes:
            raise RuntimeError("The requested scenario count is not configured; no qualification changes made.")
        await call("/api/admin/mode", {"mode": "local"})

        async def wait(lane_id, expected, seconds=120):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                evidence = await call(f"/api/admin/lanes/{lane_id}/evidence")
                if evidence["status"] in expected:
                    return evidence
                if evidence["status"] in ["blocked", "needs_review"]:
                    raise RuntimeError("Actual runtime requires presenter review: " + lane_id)
                await asyncio.sleep(0.25)
            raise RuntimeError("Qualification deadline exceeded: " + lane_id)

        selected_faults = {
            f"lane-{n + 1}": [args.fault] if args.fault else FAULTS if args.combined else [FAULTS[n]]
            for n in range(args.lanes)
        }
        for n in range(args.lanes):
            await call(
                f"/api/admin/lanes/lane-{n + 1}/scenario",
                {"faults": selected_faults[f"lane-{n + 1}"]},
            )
        await asyncio.gather(*(wait(f"lane-{n + 1}", {"incident_ready"}) for n in range(args.lanes)))

        async def turn(lane_id):
            at = time.monotonic()
            await call(f"/api/admin/local/{lane_id}/investigate", {})
            runs = []
            for _ in range(3 if args.combined else 1):
                evidence = await wait(lane_id, {"awaiting_approval"})
                job = evidence["job"] or {}
                if (
                    not job.get("runtime", {}).get("model")
                    or not job.get("evidence_seen")
                    or not job.get("knowledge_seen")
                ):
                    raise RuntimeError("Actual model identity/tool evidence is missing.")
                if job["runtime"].get("provider") in ["test-fixture", "openrouter", "nvidia", "anthropic"]:
                    raise RuntimeError("Fixture or hosted provider is not a local qualification result.")
                runs.append(job)
                view = await call("/api/admin/state")
                lane = next(lane for lane in view["lanes"] if lane["id"] == lane_id)
                await call(f"/api/admin/local/{lane_id}/approve", {"proposal_id": lane["proposal"]["id"]})
                result = await wait(lane_id, {"resolved", "awaiting_approval"})
                if result["status"] == "resolved":
                    if (
                        not result["verification"]["content_verified"]
                        or not result["verification"]["database_authenticated"]
                    ):
                        raise RuntimeError("Original application verification is incomplete.")
                    return {
                        "lane": lane_id,
                        "faults": selected_faults[lane_id],
                        "seconds": round(time.monotonic() - at, 3),
                        "runs": runs,
                        "verification": result["verification"],
                    }
            raise RuntimeError("Combined incident did not resolve within three approved steps.")

        if args.serial:
            results = [await turn(f"lane-{n + 1}") for n in range(args.lanes)]
        else:
            results = await asyncio.gather(*(turn(f"lane-{n + 1}") for n in range(args.lanes)))
        receipt = {
            "started_at": started,
            "completed_at": time.time(),
            "station_count": args.lanes,
            "agent_concurrency": initial["agent_concurrency"],
            "serial_qualification": args.serial,
            "results": results,
            "scope": "Actual API turns with scripted local presenter approval. Excludes human think time. Not WAN/reboot attestation.",
        }
        target = ROOT / f".state/qualification-{args.lanes}-lanes-{int(started)}.json"
        target.write_text(json.dumps(receipt, indent=2))
        print(str(target))


asyncio.run(main())
