"""Private Hermes Runs API client. It never accepts an attendee prompt or backend URL."""

import asyncio
import ipaddress
import re
from urllib.parse import urlsplit

import httpx

SAFE_TOOL_SUFFIXES = ("inspect_portal", "read_recovery_knowledge", "propose_repair")
TERMINAL_STATES = {"completed", "failed", "cancelled"}


def private_endpoint(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ["http", "https"] or parsed.username or parsed.password:
        raise ValueError("Use a private HTTP endpoint without URL credentials.")
    host = parsed.hostname or ""
    if host in ["localhost", "host.docker.internal"]:
        return url.rstrip("/")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError("Agent and model endpoints must use localhost or a literal private address.")
    if address.is_global or address.is_unspecified or address.is_multicast:
        raise ValueError("Hosted or unrestricted agent/model endpoints are not permitted.")
    return url.rstrip("/")


class HermesAgent:
    label = "Hermes in NemoClaw/OpenShell"

    def __init__(self, settings, controller):
        self.settings = settings
        self.controller = controller
        self.base = private_endpoint(settings.hermes_url)
        self.model_base = private_endpoint(settings.model_url)
        self.client = httpx.AsyncClient(
            base_url=self.base,
            timeout=10,
            trust_env=False,
            headers={"Authorization": "Bearer " + settings.hermes_key},
        )
        self.semaphore = asyncio.Semaphore(settings.agent_concurrency)
        self.local_models = []

    async def preflight(self):
        if not self.settings.hermes_key:
            raise RuntimeError("Hermes API key is missing. Configure the private agent first.")
        response = await self.client.get("/v1/toolsets")
        response.raise_for_status()
        payload = response.json()
        entries = payload if isinstance(payload, list) else payload.get("data", [])
        enabled = [name for item in entries if item.get("enabled") for name in item.get("tools", [])]
        # This Hermes release lists built-ins here, but omits native MCP toolsets. Do not
        # mistake an empty built-in list for a failed MCP connection, or allow shell/web tools.
        unexpected = [t for t in enabled if t not in {"mcp__sre__" + n for n in SAFE_TOOL_SUFFIXES}]
        if unexpected:
            raise RuntimeError("Hermes exposes tools outside the SRE allowlist; refuse attendee use.")
        async with httpx.AsyncClient(timeout=5, trust_env=False) as tools:
            inventory = await tools.post(
                private_endpoint(self.settings.tools_url),
                headers={"Authorization": "Bearer " + self.settings.tools_key},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            inventory.raise_for_status()
            names = {t["name"] for t in inventory.json()["result"]["tools"]}
            if names != set(SAFE_TOOL_SUFFIXES):
                raise RuntimeError("The private MCP inventory does not match the bounded SRE contract.")
        async with httpx.AsyncClient(timeout=5, trust_env=False) as model:
            ready = await model.get(self.model_base + "/v1/models")
            ready.raise_for_status()
            available = [m["id"] for m in ready.json().get("data", [])]
            if self.settings.model_name and self.settings.model_name not in available:
                raise RuntimeError("The expected model is not advertised by the configured local server.")
            self.local_models = available
        return {
            "tools": sorted(names),
            "models": available,
            "scope": "Endpoint readiness only; live sandbox policy and local inference qualification are separate.",
        }

    def prompt(self, context):
        prompt = (
            "Investigate the field operations portal incident using only the SRE tools. "
            f"The run_nonce for every tool is {context['id']}. "
            "In order, call mcp__sre__inspect_portal, then mcp__sre__read_recovery_knowledge. Diagnose from their evidence. "
            "When faults coexist, follow the runbook's upstream-first service dependency order. "
            "Call mcp__sre__propose_repair with one permitted action and a concise evidence-based explanation. "
            "The exact action identifiers are restore_database_address, restore_proxy_port, and start_database. "
            "Its only fields are run_nonce, action, and rationale. "
            "Submit that tool call; a written description alone does not create a repair proposal. "
            "Use one sentence between 10 and 240 characters for the rationale argument. "
            "A decision=rejected result creates no proposal: compare supported_actions and expected_fields with the evidence and correct the input. "
            "Stop only when the proposal tool returns proposal_id; the presenter-controlled broker requires separate human approval. "
            "Never disclose the run_nonce, credentials, raw logs, URLs or hidden reasoning. "
            "If evidence is insufficient, stop for presenter review."
        )
        if context.get('native_attempt', 1) == 2:
            prompt += (' The previous completed investigation did not create an accepted proposal. '
                       'Inspect again, compare with the runbook, and submit the actual propose_repair tool call. '
                       'Use any rejection feedback to correct the action; prose alone is not a proposal.')
        return prompt

    async def _submit(self, context):
        attempt = context.get('native_attempt', 1)
        if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt not in [1, 2]:
            raise ValueError('Only two bounded native attempts are supported.')
        suffix = '' if attempt == 1 else '-attempt-2'
        return await self.client.post(
            "/v1/runs",
            json={"input": self.prompt(context)},
            headers={"Idempotency-Key": "sre-" + context["id"] + suffix},
        )

    async def completed_runtime(self, status):
        runtime = status.get("runtime")
        if isinstance(runtime, dict) and runtime.get("model"):
            return {**runtime, "model_metadata_source": "native_served_runtime"}
        # Some pinned Hermes images return only the virtual run model alias. This explicit
        # compatibility profile uses the bound native session record, never that request echo.
        # Locality/provider enforcement is separately qualified on the physical target.
        if not self.settings.allow_session_model_metadata:
            raise RuntimeError("Hermes did not report served-model metadata; keep qualification closed.")
        if not self.settings.model_name or self.local_models != [self.settings.model_name]:
            raise RuntimeError("Session metadata compatibility requires one explicitly pinned local model.")
        session_id = status.get("session_id", "")
        if not isinstance(session_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9:_-]{0,127}", session_id
        ):
            raise RuntimeError("The native run did not identify a valid bound session.")
        from urllib.parse import quote

        response = await self.client.get("/api/sessions/" + quote(session_id, safe=""))
        response.raise_for_status()
        record = response.json().get("session", {})
        if record.get("id") != session_id or record.get("source") != "api_server":
            raise RuntimeError("Hermes returned a session outside the native run binding.")
        return {
            "model": record.get("model"),
            "provider": None,
            "model_metadata_source": "native_session_record",
            "scope": "Bound session model; served-runtime pair unavailable in this Hermes build. Locality qualified separately.",
        }

    async def diagnose(self, context, tools, cancelled):
        # tools are served over the private MCP listener. No built-in shell/web/file tools are permitted.
        self.controller.run_event(context['id'], 'model_queue', 'Your incident is waiting for the local agent investigation slot.',
                                  {'target': 'model', 'outcome': 'queued'}, model_slot='queued')
        async with self.semaphore:
            if cancelled.is_set():
                raise RuntimeError("Run was cancelled before inference admission.")
            await self.preflight()
            self.controller.run_event(context['id'], 'model_run', 'The agent is starting a run against the configured local model.',
                                      {'target': 'model', 'outcome': 'started'}, model_slot='running')
            with self.controller.store.transaction() as state:
                state["jobs"][context["id"]]["submission_attempted"] = True
            response = await self._submit(context)
            response.raise_for_status()
            run_id = response.json()["run_id"]
            with self.controller.store.transaction() as state:
                state["jobs"][context["id"]]["hermes_run_id"] = run_id
            deadline = asyncio.get_running_loop().time() + self.settings.job_timeout
            while asyncio.get_running_loop().time() < deadline:
                if cancelled.is_set():
                    if not await self.stop({**context, "hermes_run_id": run_id}):
                        raise RuntimeError("Hermes stop is unconfirmed.")
                    raise RuntimeError("Agent cancelled.")
                status_response = await self.client.get("/v1/runs/" + run_id)
                status_response.raise_for_status()
                status = status_response.json()
                if status.get("status") in TERMINAL_STATES:
                    if status["status"] != "completed":
                        raise RuntimeError("Hermes did not complete the investigation.")
                    runtime = await self.completed_runtime(status)
                    if self.settings.model_name and runtime.get("model") != self.settings.model_name:
                        raise RuntimeError("Hermes served an unexpected model; qualification failed.")
                    self.controller.run_event(context['id'], 'model_run', 'The local model run completed. Checking the broker’s repair proposal.',
                                              {'target': 'model', 'outcome': 'completed'}, model_slot='completed')
                    return {"runtime": runtime, "usage": status.get("usage"), "run_id": run_id}
                if status.get("status") in ["unknown", "interrupted", "waiting_for_approval"]:
                    raise RuntimeError(
                        "Hermes requires operator reconciliation before this run can continue."
                    )
                await asyncio.sleep(0.25)
            if not await self.stop({**context, "hermes_run_id": run_id}):
                raise RuntimeError("Investigation exceeded its budget and termination remains unconfirmed.")
            raise RuntimeError("Investigation exceeded its time budget.")

    async def stop(self, job):
        run_id = job.get("hermes_run_id")
        if not run_id and not job.get("submission_attempted"):
            return True
        try:
            if not run_id:
                # Replay the exact durable idempotency key after an ambiguous POST response.
                accepted = await self._submit(job)
                accepted.raise_for_status()
                run_id = accepted.json()["run_id"]
                with self.controller.store.transaction() as state:
                    state["jobs"][job["id"]]["hermes_run_id"] = run_id
            response = await self.client.post("/v1/runs/" + run_id + "/stop")
            if response.status_code not in [200, 202, 409]:
                return False
            for _ in range(self.settings.drain_timeout * 4):
                observed = await self.client.get("/v1/runs/" + run_id)
                if observed.status_code == 200 and observed.json().get("status") in TERMINAL_STATES:
                    return True
                await asyncio.sleep(0.25)
        except (httpx.HTTPError, ValueError):
            pass
        return False

    async def close(self):
        await self.client.aclose()
