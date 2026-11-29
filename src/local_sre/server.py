"""One controller process; four listeners with different exposure requirements."""

import asyncio
import fcntl
import ipaddress
import os
import signal
import json
import subprocess
from contextlib import contextmanager, suppress

import uvicorn

from .api import create_apps
from .metrics import Metrics
from .settings import Settings


class Listener(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        yield  # A single supervisor owns shutdown for all listeners.


def browser_bind_address(value):
    """Only the explicitly selected address actually assigned to Brev's wt0 interface."""
    if not value:
        return None
    address = ipaddress.ip_address(value)
    if address.version != 4 or address not in ipaddress.ip_network('100.64.0.0/10'):
        raise ValueError('SRE_BREV_BIND must be the exact Brev overlay IPv4 address.')
    try:
        interfaces = json.loads(subprocess.check_output(
            ['ip', '-j', '-4', 'address', 'show', 'dev', 'wt0'], timeout=5, text=True,
            stderr=subprocess.DEVNULL,
        ))
    except (OSError, subprocess.SubprocessError):
        return None  # Offline boot keeps loopback operation; it never broadens a bind.
    assigned = {a['local'] for interface in interfaces for a in interface.get('addr_info', [])}
    if str(address) not in assigned:
        return None
    return str(address)


async def serve():
    settings = Settings.environment()
    if settings.lane_count not in [1, 2, 3]:
        raise ValueError("SRE_LANES must be 1, 2 or 3.")
    if settings.lane_count > 1 and not settings.enable_advanced:
        raise ValueError("Multiple scenarios require the explicit advanced qualification profile.")
    settings.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    process_lock = (settings.state_dir / "controller.lock").open("a")
    try:
        fcntl.flock(process_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        process_lock.close()
        raise RuntimeError("A controller already owns this state directory. Use one process only.")
    if (settings.state_dir / "provision-inflight").exists():
        process_lock.close()
        raise RuntimeError("Interrupted provisioning requires host reconciliation before controller startup.")
    apps = create_apps(settings, production=True)
    metrics = Metrics(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in [signal.SIGINT, signal.SIGTERM]:
        loop.add_signal_handler(sig, stop.set)
    # Brev Connect routes browser listeners only. Remote monitor review uses authenticated /monitor/.
    # Keep the raw monitor listener and private MCP off the overlay.
    tools_bind = os.environ.get("SRE_TOOLS_BIND", "127.0.0.1")
    address = ipaddress.ip_address(tools_bind)
    if not address.is_private or address.is_unspecified or address.is_multicast:
        raise ValueError("Private tools must bind loopback or the exact private OpenShell bridge address.")
    bindings = [
        (apps.public, 8088, "127.0.0.1"),
        (apps.admin, 8089, "127.0.0.1"),
        (apps.tools, 8090, tools_bind),
        (apps.monitor, 8091, "127.0.0.1"),
    ]
    brev_bind = browser_bind_address(os.environ.get('SRE_BREV_BIND', ''))
    if brev_bind:
        # Retain independent loopback operation. Route only the two browser frontends.
        bindings.extend([(apps.public, 8088, brev_bind), (apps.admin, 8089, brev_bind)])
    servers = [
        Listener(
            uvicorn.Config(
                app,
                host=host,
                port=port,
                access_log=False,
                proxy_headers=False,
                server_header=False,
                log_level="warning",
            )
        )
        for app, port, host in bindings
    ]

    async def sample():
        while not stop.is_set():
            apps.workflow.expire_sessions()
            apps.workflow.service_slots()
            apps.controller.metrics = await metrics.sample()
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), 2)

    tasks = [asyncio.create_task(server.serve()) for server in servers]
    runtime_task = (
        asyncio.create_task(apps.controller.runtime.maintain(stop))
        if hasattr(apps.controller.runtime, "maintain")
        else None
    )
    sampler = asyncio.create_task(sample())
    waiter = asyncio.create_task(stop.wait())
    print('Local SRE: loopback guest :8088, presenter :8089, private MCP :8090, booth display :8091.'
          + (f' Browser frontends also bind the verified Brev address {brev_bind}.' if brev_bind
             else ' Remote browser access is unavailable; local operation remains available.'))
    try:
        await asyncio.wait([*tasks, waiter], return_when=asyncio.FIRST_COMPLETED)
    finally:
        stop.set()
        apps.workflow.revoke_for_shutdown()
        for server in servers:
            server.should_exit = True
        if runtime_task:
            runtime_task.cancel()
            with suppress(asyncio.CancelledError):
                await runtime_task
        await apps.workflow.close()
        for server in servers:
            server.should_exit = True
        await asyncio.gather(*tasks, return_exceptions=True)
        await sampler
        waiter.cancel()
        process_lock.close()
