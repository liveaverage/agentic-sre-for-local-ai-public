import asyncio


class TargetFixture:
    """External application seam for API tests; never used by the shipped server."""

    def __init__(self):
        self.faults = {}
        self.repair_started = asyncio.Event()
        self.allow_repair = asyncio.Event()
        self.allow_repair.set()
        self.fail_verification = False

    async def reset(self, lane):
        self.faults[lane] = []

    async def inject(self, lane, faults):
        self.faults[lane] = list(faults)

    async def inspect(self, lane):
        return {
            "proxy_status": 502 if self.faults.get(lane) else 200,
            "wiki_db_host": "db-old" if "database_address" in self.faults.get(lane, []) else "db",
            "db_ready": "database_stopped" not in self.faults.get(lane, []),
            "proxy_upstream_port": 3001 if "proxy_port" in self.faults.get(lane, []) else 3000,
        }

    async def repair(self, lane, action):
        self.repair_started.set()
        await self.allow_repair.wait()
        fault = {
            "restore_database_address": "database_address",
            "restore_proxy_port": "proxy_port",
            "start_database": "database_stopped",
        }[action]
        self.faults[lane] = [f for f in self.faults.get(lane, []) if f != fault]
        return {"operation": action, "exit_code": 0}

    async def verify(self, lane):
        ok = not self.faults.get(lane) and not self.fail_verification
        return {
            "ok": ok,
            "page_id": "network-equipment-maintenance",
            "content_verified": ok,
            "database_authenticated": ok,
            "http_status": 200 if ok else 502,
        }


class AgentFixture:
    """Explicit external-agent fixture; production requires the Hermes adapter."""

    label = "Test agent fixture"

    async def diagnose(self, context, tools, cancelled):
        snapshot = await tools("inspect_portal", {})
        await tools("read_recovery_knowledge", {})
        action = (
            "restore_database_address"
            if snapshot.get("wiki_db_host") == "db-old"
            else "start_database"
            if not snapshot.get("db_ready")
            else "restore_proxy_port"
        )
        await tools(
            "propose_repair",
            {"action": action, "rationale": "Service evidence identifies configuration drift."},
        )
        return {"runtime": {"provider": "test-fixture", "model": "not-a-model"}, "usage": None}

    async def stop(self, job):
        return True
