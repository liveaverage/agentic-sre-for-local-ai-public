import asyncio
from contextlib import suppress

import pytest
from local_sre.kubernetes import KubernetesRuntime
from local_sre.runtime import DockerRuntime
from local_sre.settings import Settings


@pytest.mark.parametrize(
    "kind,operation",
    [
        (DockerRuntime, ("start", "db")),
        (KubernetesRuntime, ("kubectl", "scale", "deployment/db", "--replicas=1")),
    ],
)
async def test_mutation_intent_survives_process_loss_and_blocks_a_new_adapter(
    tmp_path, monkeypatch, kind, operation
):
    started = asyncio.Event()

    class HeldProcess:
        returncode = None

        async def communicate(self, stdin):
            started.set()
            await asyncio.Event().wait()

        def kill(self):
            self.returncode = -9

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        return HeldProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    settings = Settings(state_dir=tmp_path)
    runtime = kind(settings)
    runtime.prepare("lane-1")
    task = asyncio.create_task(runtime.command("lane-1", *operation, mutation=True))
    await asyncio.wait_for(started.wait(), 1)
    assert kind(settings).safe_to_reset("lane-1") is False
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    assert kind(settings).safe_to_reset("lane-1") is False


async def test_database_outage_displaces_cached_wiki_process_before_checking_failure(tmp_path, monkeypatch):
    runtime = KubernetesRuntime(Settings(state_dir=tmp_path))
    runtime.prepare('lane-1')
    state = {'database': True, 'cached_page': True}

    async def command(lane, *args, **kwargs):
        if args == ('kubectl', 'scale', 'deployment/db', '--replicas=0'):
            state['database'] = False
        elif args == ('kubectl', 'rollout', 'restart', 'deployment/wiki'):
            state['cached_page'] = False
        else:
            pytest.fail('Unexpected outage operation: ' + repr(args))
        return ''

    async def confirm_real_failure(lane, faults):
        assert state['database'] is False
        assert state['cached_page'] is False, 'The existing Wiki process can hide the stopped-database outage'

    monkeypatch.setattr(runtime, 'command', command)
    monkeypatch.setattr(runtime, '_wait_faults', confirm_real_failure)
    await runtime.inject('lane-1', ['database_stopped'])


async def test_database_repair_waits_for_its_dependent_application(tmp_path, monkeypatch):
    import json

    runtime = KubernetesRuntime(Settings(state_dir=tmp_path))
    runtime.prepare('lane-1')
    observed = []

    async def command(lane, *args, **kwargs):
        if args[:3] == ('kubectl', 'get', 'deployment'):
            return json.dumps({'spec': {'template': {'spec': {'containers': [{'env': [{'name': 'DB_HOST', 'value': 'db'}]}]}}}})
        observed.append('database_started')
        return ''

    async def rollout(lane, service):
        observed.append(service + '_ready')

    monkeypatch.setattr(runtime, 'command', command)
    monkeypatch.setattr(runtime, '_rollout', rollout)
    await runtime.repair('lane-1', 'start_database')
    assert observed == ['database_started', 'db_ready', 'wiki_ready']


async def test_reset_replaces_wiki_before_waiting_on_an_expired_outage_rollout(tmp_path, monkeypatch):
    runtime = KubernetesRuntime(Settings(state_dir=tmp_path))
    runtime.prepare('lane-1')
    state = {'database_ready': False, 'old_rollout_failed': True, 'page_checked': False}

    async def command(lane, *args, **kwargs):
        if args == ('kubectl', 'rollout', 'restart', 'deployment/wiki'):
            assert state['database_ready'], 'A fresh Wiki must start after the database is ready'
            state['old_rollout_failed'] = False
        return ''

    async def rollout(lane, service):
        if service == 'db':
            state['database_ready'] = True
        if service == 'wiki' and state['old_rollout_failed']:
            raise RuntimeError('deployment/wiki exceeded its progress deadline')

    async def nothing(*args):
        pass

    async def verify_page(lane):
        assert not state['old_rollout_failed']
        state['page_checked'] = True

    monkeypatch.setattr(runtime, 'command', command)
    monkeypatch.setattr(runtime, '_configs', nothing)
    monkeypatch.setattr(runtime, '_rollout', rollout)
    monkeypatch.setattr(runtime, '_restart', nothing)
    monkeypatch.setattr(runtime, '_wait', verify_page)
    await runtime.reset('lane-1')
    assert state['page_checked']


async def test_rollout_waits_for_the_current_generation_instead_of_a_stale_deadline(tmp_path, monkeypatch):
    import json

    runtime = KubernetesRuntime(Settings(state_dir=tmp_path))
    runtime.prepare('lane-1')
    states = iter([
        {'observedGeneration': 4, 'conditions': [{'reason': 'ProgressDeadlineExceeded'}]},
        {'observedGeneration': 5, 'replicas': 1, 'updatedReplicas': 1,
         'readyReplicas': 1, 'availableReplicas': 1},
    ])

    async def command(lane, *args, **kwargs):
        if args != ('kubectl', 'get', 'deployment', 'wiki', '-o', 'json'):
            raise RuntimeError('deployment/wiki exceeded its progress deadline')
        return json.dumps({'metadata': {'generation': 5}, 'spec': {'replicas': 1}, 'status': next(states)})

    monkeypatch.setattr(runtime, 'command', command)
    await runtime._rollout('lane-1', 'wiki')
    assert runtime.safe_to_reset('lane-1')


async def test_preview_maintenance_cannot_bind_until_the_old_forward_has_closed(tmp_path, monkeypatch):
    runtime = KubernetesRuntime(Settings(state_dir=tmp_path))
    runtime.prepare('lane-1')
    closing = asyncio.Event()
    released = asyncio.Event()
    spawns = []

    class Output:
        async def readline(self):
            return b'Forwarding from 127.0.0.1:18180 -> 8080\n'

        async def read(self, size):
            return b''

    class Forward:
        returncode = None
        stdout = Output()

        def __init__(self, old=False):
            self.old = old

        def terminate(self):
            if self.old:
                closing.set()
            else:
                self.returncode = 0

        async def wait(self):
            if self.old:
                await released.wait()
            self.returncode = 0
            return 0

    async def done(*args, **kwargs):
        return ''

    async def spawn(*args, **kwargs):
        spawns.append(released.is_set())
        return Forward()

    runtime.forwards['lane-1'] = Forward(old=True)
    monkeypatch.setattr(runtime, 'command', done)
    monkeypatch.setattr(runtime, '_rollout', done)
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    restart = asyncio.create_task(runtime._restart('lane-1', 'proxy'))
    await asyncio.wait_for(closing.wait(), 1)
    maintenance = asyncio.create_task(runtime._forward('lane-1'))
    try:
        await asyncio.sleep(.02)
        assert spawns == [], 'Maintenance attempted to reuse a port while its previous owner was closing'
    finally:
        released.set()
        await asyncio.gather(restart, maintenance)
        await runtime.close()
    assert spawns == [True]


@pytest.mark.parametrize('diagnostic,retry', [
    ('error: error upgrading connection: pod not found (replaced-proxy)', True),
    ('Unable to listen on port: address already in use', False),
])
async def test_preview_retries_replaced_pod_but_not_an_unknown_port_owner(tmp_path, monkeypatch, diagnostic, retry):
    runtime = KubernetesRuntime(Settings(state_dir=tmp_path))
    runtime.prepare('lane-1')
    attempts = []

    class Output:
        def __init__(self, healthy):
            self.healthy = healthy

        async def readline(self):
            return b'Forwarding from 127.0.0.1:18180 -> 8080\n' if self.healthy else b''

        async def read(self, size):
            return b''

    class Forward:
        def __init__(self, healthy):
            self.stdout = Output(healthy)
            self.returncode = None if healthy else 1

        def terminate(self):
            self.returncode = 0

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        healthy = bool(attempts)
        attempts.append(args)
        if not healthy:
            kwargs['stderr'].write(diagnostic.encode())
            kwargs['stderr'].flush()
        return Forward(healthy)

    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    if retry:
        await runtime._forward('lane-1')
        assert len(attempts) == 2
    else:
        with pytest.raises(RuntimeError, match='loopback listener'):
            await runtime._forward('lane-1')
        assert len(attempts) == 1
    await runtime.close()
