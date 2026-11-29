import httpx
import pytest

from local_sre.metrics import Metrics
from local_sre.settings import Settings


def metrics_transport(handler):
    def respond(request):
        if request.url.path == '/v1/models':
            return httpx.Response(200, json={'data': [{'id': 'test-model'}]})
        return handler(request)
    return httpx.MockTransport(respond)


async def test_unsupported_or_failed_gpu_samples_never_reuse_old_values(monkeypatch):
    class Process:
        def __init__(self, code, output):
            self.returncode, self.output = code, output

        async def communicate(self):
            return self.output, b""

    responses = [Process(0, b"NVIDIA GB10, N/A, N/A\n"), Process(1, b"")]

    async def spawn(*args, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr("asyncio.create_subprocess_exec", spawn)
    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(transport=metrics_transport(lambda request: httpx.Response(503)), **kw),
    )
    metrics = Metrics(Settings())
    first = await metrics.sample()
    assert first["gpu_name"] == "NVIDIA GB10"
    assert first["gpu_utilization"] is None and first["gpu_memory_used_mb"] is None
    second = await metrics.sample()
    assert second["gpu_name"] is None and second["gpu_utilization"] is None
    assert second["decode_tokens_per_second"] is None


@pytest.mark.parametrize("counter", ["vllm:generation_tokens_total", "llamacpp:tokens_predicted_total"])
async def test_actual_server_counter_interval_rate_and_restart(monkeypatch, counter):
    async def unavailable_gpu(*args, **kwargs):
        raise FileNotFoundError("No GPU on the test host")

    monkeypatch.setattr("asyncio.create_subprocess_exec", unavailable_gpu)
    counts = iter([10, 90, 5, "1e999"])
    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(
            transport=metrics_transport(
                lambda request: httpx.Response(200, text=f"{counter} {next(counts)}\n")
            ),
            **kw,
        ),
    )
    # Patch only this module's clock; event-loop timing must retain the real clock.
    from types import SimpleNamespace

    times = iter([100, 102, 104, 106])
    monkeypatch.setattr("local_sre.metrics.time", SimpleNamespace(time=lambda: 1, monotonic=lambda: next(times)))
    metrics = Metrics(Settings())
    assert (await metrics.sample())["decode_tokens_per_second"] is None
    active = await metrics.sample()
    assert active["decode_tokens_per_second"] == 40
    assert active['best_decode_tokens_per_second'] == 40
    assert active["model_metrics_source"] == counter
    assert active["gpu_name"] is None
    restarted = await metrics.sample()
    assert restarted["decode_tokens_per_second"] is None
    assert restarted["model_metrics_available"] is True
    assert restarted['best_decode_tokens_per_second'] is None
    invalid = await metrics.sample()
    assert invalid["decode_tokens_per_second"] is None
    assert invalid["model_metrics_available"] is False


@pytest.mark.parametrize('counter', ['vllm:generation_tokens_total', 'llamacpp:tokens_predicted_total'])
async def test_best_tps_retains_the_highest_real_sample_through_idle_and_outage(monkeypatch, counter):
    from types import SimpleNamespace

    async def unavailable_gpu(*args, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr('asyncio.create_subprocess_exec', unavailable_gpu)
    responses = iter([10, 170, 210, 210, None, 211, 0, 20])
    original = httpx.AsyncClient

    def response(request):
        count = next(responses)
        return httpx.Response(503) if count is None else httpx.Response(200, text=f'{counter} {count}\n')

    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=metrics_transport(response), **kw))
    times = iter([100, 102, 104, 106, 110, 112, 114])
    monkeypatch.setattr('local_sre.metrics.time', SimpleNamespace(time=lambda: 1234, monotonic=lambda: next(times)))
    metrics = Metrics(Settings())
    assert (await metrics.sample())['best_decode_tokens_per_second'] is None
    fastest = await metrics.sample()
    assert fastest['decode_tokens_per_second'] == fastest['best_decode_tokens_per_second'] == 80
    assert fastest['best_decode_sampled_at'] == 1234
    slower = await metrics.sample()
    assert slower['decode_tokens_per_second'] == 20 and slower['best_decode_tokens_per_second'] == 80
    idle = await metrics.sample()
    assert idle['decode_tokens_per_second'] == 0 and idle['best_decode_tokens_per_second'] == 80
    failed = await metrics.sample()
    assert failed['decode_tokens_per_second'] is None and failed['best_decode_tokens_per_second'] == 80
    assert (await metrics.sample())['best_decode_tokens_per_second'] == 80
    reset = await metrics.sample()
    assert reset['decode_tokens_per_second'] is None and reset['best_decode_tokens_per_second'] is None
    assert (await metrics.sample())['best_decode_tokens_per_second'] == 10
    assert Metrics(Settings()).value['best_decode_tokens_per_second'] is None


@pytest.mark.parametrize('change', ['model', 'process'])
async def test_peak_does_not_cross_model_or_process_identity_but_label_order_is_stable(monkeypatch, change):
    from types import SimpleNamespace

    async def unavailable_gpu(*args, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr('asyncio.create_subprocess_exec', unavailable_gpu)
    changed_labels = 'model_name="B",engine="0"' if change == 'model' else 'model_name="A",engine="0"'
    changed_process = 2 if change == 'process' else 1
    points = iter([(10,'model_name="A",engine="0"',1),(170,'engine="0",model_name="A"',1),
                   (210,changed_labels,changed_process),(250,changed_labels,changed_process)])
    original = httpx.AsyncClient

    def response(request):
        count, labels, process = next(points)
        return httpx.Response(200, text=f'vllm:generation_tokens_total{{{labels}}} {count}\nprocess_start_time_seconds {process}\n')

    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:original(transport=metrics_transport(response),**kw))
    times=iter([100,102,104,106])
    monkeypatch.setattr('local_sre.metrics.time',SimpleNamespace(time=lambda:1234,monotonic=lambda:next(times)))
    metrics=Metrics(Settings())
    await metrics.sample()
    assert (await metrics.sample())['best_decode_tokens_per_second'] == 80
    assert (await metrics.sample())['best_decode_tokens_per_second'] is None
    assert (await metrics.sample())['best_decode_tokens_per_second'] == 20


@pytest.mark.parametrize('advertised,configured,expected,status', [
    (['nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4'],
     'nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4',
     'nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4', 'verified'),
    (['different-model'], 'expected-model', 'different-model', 'mismatch'),
    (['observed-model'], '', 'observed-model', 'observed'),
    (['first', 'second'], 'first', None, 'ambiguous'),
    ([], 'expected-model', None, 'unavailable'),
    (['/private/model/path'], 'expected-model', None, 'unavailable'),
    (['https://example.invalid/key'], 'expected-model', None, 'unavailable'),
])
async def test_dashboard_model_identity_is_observed_not_copied_from_settings(
    monkeypatch, advertised, configured, expected, status
):
    async def unavailable_gpu(*args, **kwargs):
        raise FileNotFoundError()
    monkeypatch.setattr('asyncio.create_subprocess_exec', unavailable_gpu)
    original = httpx.AsyncClient
    def respond(request):
        if request.url.path == '/v1/models':
            return httpx.Response(200, json={'data': [{'id': name} for name in advertised]})
        return httpx.Response(200, text='vllm:generation_tokens_total 10\n')
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    value = await Metrics(Settings(model_name=configured)).sample()
    assert value['active_model'] == expected
    assert value['model_identity_status'] == status


async def test_dashboard_does_not_keep_a_verified_model_when_endpoint_disappears(monkeypatch):
    async def unavailable_gpu(*args, **kwargs):
        raise FileNotFoundError()
    monkeypatch.setattr('asyncio.create_subprocess_exec', unavailable_gpu)
    original = httpx.AsyncClient
    available = True
    def respond(request):
        if request.url.path == '/v1/models':
            return httpx.Response(200, json={'data': [{'id': 'test-model'}]}) if available else httpx.Response(503)
        return httpx.Response(200, text='vllm:generation_tokens_total 10\n')
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    metrics = Metrics(Settings(model_name='test-model'))
    assert (await metrics.sample())['model_identity_status'] == 'verified'
    available = False
    value = await metrics.sample()
    assert value['active_model'] is None and value['model_identity_status'] == 'unavailable'
