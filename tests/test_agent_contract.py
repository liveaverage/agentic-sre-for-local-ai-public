import asyncio

import httpx
import pytest

from local_sre.agent import SAFE_TOOL_SUFFIXES, HermesAgent, private_endpoint
from local_sre.control import Controller
from local_sre.settings import Settings


@pytest.mark.parametrize(
    "url",
    [
        "https://integrate.api.nvidia.com/v1",
        "http://8.8.8.8:8000",
        "http://0.0.0.0:8000",
        "http://user:secret@127.0.0.1",
    ],
)
def test_model_and_agent_reject_unmanaged_endpoints(url):
    with pytest.raises(ValueError):
        private_endpoint(url)


@pytest.mark.parametrize('attempt', [1, 2])
async def test_runs_client_resolves_lost_acceptance_before_stopping(tmp_path, monkeypatch, attempt):
    settings = Settings(
        state_dir=tmp_path, admin_password="test-only", hermes_key="test-key", tools_key="test-tools"
    )
    control = Controller(settings)
    posted = []

    def handler(request):
        if request.url.path == "/v1/toolsets":
            return httpx.Response(200, json={"data": []})
        if request.url.path == "/mcp":
            return httpx.Response(200, json={"result": {"tools": [{"name": x} for x in SAFE_TOOL_SUFFIXES]}})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "local-test-model"}]})
        if request.url.path == "/v1/runs":
            posted.append(request)
            if len(posted) == 1:
                raise httpx.ReadTimeout("Acceptance response lost", request=request)
            return httpx.Response(202, json={"run_id": "run_contract_test"})
        if request.url.path.endswith("/stop"):
            return httpx.Response(202, json={"status": "stopping"})
        return httpx.Response(200, json={"status": "cancelled"})

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw)
    )
    agent = HermesAgent(settings, control)
    job = {"id": "contract-test-job", "status": "running", "hermes_run_id": None, 'native_attempt': attempt}
    with control.store.transaction() as state:
        state["jobs"][job["id"]] = job
    with pytest.raises(httpx.ReadTimeout):
        await agent.diagnose(job, None, asyncio.Event())
    assert await agent.stop(control.store.read()["jobs"][job["id"]]) is True
    assert posted[0].headers["Idempotency-Key"] == posted[1].headers["Idempotency-Key"]
    expected = 'sre-contract-test-job' + ('-attempt-2' if attempt == 2 else '')
    assert posted[0].headers['Idempotency-Key'] == expected
    assert posted[0].content == posted[1].content
    await agent.close()


@pytest.mark.parametrize(
    "allow,session_model,session_id,source,native,error",
    [
        (False, "local-test-model", "native-session", "api_server", True, None),
        (False, "local-test-model", "native-session", "api_server", False, "served-model metadata"),
        (True, "local-test-model", "native-session", "api_server", False, None),
        (True, "other-model", "native-session", "api_server", False, "unexpected model"),
        (True, "local-test-model", "foreign-session", "api_server", False, "outside the native run binding"),
        (True, "local-test-model", "native-session", "web", False, "outside the native run binding"),
    ],
)
async def test_completed_run_uses_real_model_metadata_and_preserves_binding(
    tmp_path, monkeypatch, allow, session_model, session_id, source, native, error
):
    settings = Settings(
        state_dir=tmp_path,
        admin_password="test-only",
        hermes_key="test-key",
        tools_key="test-tools",
        model_name="local-test-model",
        allow_session_model_metadata=allow,
    )
    control = Controller(settings)

    def handler(request):
        path = request.url.path
        if path == "/v1/toolsets":
            return httpx.Response(200, json={"data": []})
        if path == "/mcp":
            return httpx.Response(200, json={"result": {"tools": [{"name": x} for x in SAFE_TOOL_SUFFIXES]}})
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "local-test-model"}]})
        if path == "/v1/runs":
            return httpx.Response(202, json={"run_id": "native-run"})
        if path == "/v1/runs/native-run":
            result = {"status": "completed", "model": "hermes-agent", "session_id": "native-session"}
            if native:
                result["runtime"] = {"model": "local-test-model", "provider": "custom"}
            return httpx.Response(200, json=result)
        if path == "/api/sessions/native-session":
            return httpx.Response(
                200, json={"session": {"id": session_id, "source": source, "model": session_model}}
            )
        pytest.fail("Unexpected native request: " + path)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw)
    )
    agent = HermesAgent(settings, control)
    job = {"id": "metadata-contract-job", "status": "running", "hermes_run_id": None}
    with control.store.transaction() as state:
        state["jobs"][job["id"]] = job
    try:
        if error:
            with pytest.raises(RuntimeError, match=error):
                await agent.diagnose(job, None, asyncio.Event())
        else:
            result = await agent.diagnose(job, None, asyncio.Event())
            assert result["runtime"]["model"] == "local-test-model"
            assert result["runtime"]["model_metadata_source"] == (
                "native_served_runtime" if native else "native_session_record"
            )
    finally:
        await agent.close()


@pytest.mark.parametrize('limit', [1, 3])
async def test_native_diagnoses_obey_the_configured_parallel_limit(tmp_path, monkeypatch, limit):
    settings = Settings(state_dir=tmp_path, admin_password='test-only', hermes_key='test-key',
                        tools_key='test-tools', lane_count=3, enable_advanced=True,
                        model_name='local-test-model', agent_concurrency=limit)
    control = Controller(settings)
    active = 0
    peak = 0
    submitted = 0
    filled = asyncio.Event()
    release = asyncio.Event()

    async def handler(request):
        nonlocal active, peak, submitted
        path = request.url.path
        if path == '/v1/toolsets':
            return httpx.Response(200, json={'data': []})
        if path == '/mcp':
            return httpx.Response(200, json={'result': {'tools': [{'name': x} for x in SAFE_TOOL_SUFFIXES]}})
        if path == '/v1/models':
            return httpx.Response(200, json={'data': [{'id': 'local-test-model'}]})
        if path == '/v1/runs':
            submitted += 1
            active += 1
            peak = max(peak, active)
            if active == limit:
                filled.set()
            return httpx.Response(202, json={'run_id': f'run-{submitted}'})
        if path.startswith('/v1/runs/'):
            await release.wait()
            active -= 1
            return httpx.Response(200, json={'status': 'completed', 'runtime': {'model': 'local-test-model'}})
        pytest.fail('Unexpected request: ' + path)

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    agent = HermesAgent(settings, control)
    jobs = [{'id': f'parallel-test-{i}', 'status': 'running', 'hermes_run_id': None} for i in range(3)]
    with control.store.transaction() as state:
        state['jobs'].update({j['id']: j for j in jobs})
    tasks = [asyncio.create_task(agent.diagnose(job, None, asyncio.Event())) for job in jobs]
    try:
        await asyncio.wait_for(filled.wait(), 2)
        await asyncio.sleep(.02)
        assert submitted == limit and peak == limit
    finally:
        release.set()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        await agent.close()
    assert all(isinstance(x, dict) and x['runtime']['model'] == 'local-test-model' for x in results)
    assert peak == limit and submitted == 3


@pytest.mark.parametrize('limit', [0, 4])
def test_unqualified_agent_concurrency_is_rejected(tmp_path, limit):
    with pytest.raises(ValueError, match='concurrency'):
        Settings(state_dir=tmp_path, lane_count=3, enable_advanced=True, agent_concurrency=limit)
