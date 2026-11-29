"""Namespace-scoped application operations; the model never receives Kubernetes credentials."""

import asyncio
import hashlib
import json
import re
from contextlib import suppress

import httpx
import yaml

from .runtime import FAULTS, PAGE_PATH, GuardedRuntime


class KubernetesRuntime(GuardedRuntime):
    def __init__(self, settings, *, temporary_preview=False):
        super().__init__(settings)
        self.forwards = {}
        self.forward_locks = {}
        self.forward_drains = []
        self.temporary_preview = temporary_preview
        self.preview_ports = {}

    def base_url(self, lane):
        self.paths(lane)
        if lane in self.preview_ports:
            return f"http://127.0.0.1:{self.preview_ports[lane]}"
        return super().base_url(lane)

    async def command(self, lane, *arguments, **kwargs):
        try:
            return await super().command(lane, *arguments, **kwargs)
        except RuntimeError:
            if kwargs.get("mutation"):
                # kubectl exiting cannot prove that an accepted API/exec operation did not continue.
                self.uncertain.add(lane)
                (self.paths(lane)[0] / "operation-uncertain").touch(mode=0o600)
            raise

    def argv(self, lane, *arguments):
        self.paths(lane)  # Validate the identity before constructing any cluster target.
        prefix = [
            self.settings.kubectl_binary,
            "--kubeconfig",
            str(self.settings.state_dir / "kubeconfig"),
            "--namespace",
            "sre-" + lane,
        ]
        if arguments[0] == "kubectl":
            return [*prefix, *arguments[1:]]
        if arguments[0] == "exec" and arguments[1] == "-T":
            service = arguments[2]
            if service not in {"db", "wiki", "proxy"}:
                raise ValueError("Unsupported workload")
            return [
                *prefix,
                "exec",
                "-i",
                "--pod-running-timeout=2s",
                "deployment/" + service,
                "--",
                *arguments[3:],
            ]
        if arguments[:4] == ("logs", "--no-color", "--tail", "50"):
            return [*prefix, "logs", "deployment/wiki", "--tail=50"]
        raise ValueError("Unsupported Kubernetes operation")

    def _proxy_config(self, folder, port):
        super()._proxy_config(folder, port)
        path = folder / "nginx.conf"
        # A stable ClusterIP survives pod replacement. Resolve the namespace-local service at start.
        path.write_text(
            path.read_text()
            .replace("  resolver 127.0.0.11 valid=5s ipv6=off;\n", "")
            .replace(f'    set $application "wiki:{port}";\n', "")
            .replace("proxy_pass http://$application;", f"proxy_pass http://wiki:{port};")
        )

    async def _forward(self, lane):
        lock = self.forward_locks.setdefault(lane, asyncio.Lock())
        async with lock:
            process = self.forwards.get(lane)
            if process and process.returncode is None:
                return
            folder, _ = self.paths(lane)
            port = 18180 + (int(lane[-1]) - 1) * 10
            log_path = folder / 'port-forward.log'
            for attempt in range(4):
                with log_path.open('ab') as log:
                    offset = log.tell()
                    process = await asyncio.create_subprocess_exec(
                        *self.argv(lane, 'kubectl', 'port-forward', '--address=127.0.0.1',
                                   'service/proxy', ':8080' if self.temporary_preview else f'{port}:8080',
                                   '--pod-running-timeout=5s'),
                        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=log,
                    )
                self.forwards[lane] = process
                try:
                    line = await asyncio.wait_for(process.stdout.readline(), 8)
                    match = re.fullmatch(rb'Forwarding from 127\.0\.0\.1:(\d+) -> 8080\r?\n', line)
                    if not match:
                        await asyncio.wait_for(process.wait(), 2)
                        diagnostic = log_path.read_bytes()[offset:].decode(errors='replace').lower()
                        # A Service can briefly select a just-replaced pod. Retry only this
                        # read-only connection race; unknown bind/permission errors stay visible.
                        transient = re.search(r'\bpod[^\n]*(?:not found|does not exist)', diagnostic)
                        if transient and attempt < 3:
                            await asyncio.sleep(.25)
                            continue
                        raise RuntimeError('The private preview forward could not acquire its loopback listener.')
                    if not self.temporary_preview and int(match[1]) != port:
                        raise RuntimeError('The private preview forward acquired an unexpected port.')
                    self.preview_ports[lane] = int(match[1])

                    async def drain():
                        while await process.stdout.read(4096):
                            pass

                    self.forward_drains.append(asyncio.create_task(drain()))
                    return
                except BaseException:
                    if process.returncode is None:
                        process.terminate()
                        await process.wait()
                    raise

    async def close(self):
        for process in self.forwards.values():
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                await process.wait()
        await asyncio.gather(*self.forward_drains, return_exceptions=True)

    async def maintain(self, stop):
        # A port-forward belongs to a pod and must be re-established after replacement or reboot.
        while not stop.is_set():
            await asyncio.gather(
                *(self._forward(f"lane-{n}") for n in range(1, self.settings.lane_count + 1)),
                return_exceptions=True,
            )
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), 3)

    async def _rollout(self, lane, service):
        try:
            deadline = asyncio.get_running_loop().time() + 65
            while asyncio.get_running_loop().time() < deadline:
                deployment = json.loads(await self.command(
                    lane, 'kubectl', 'get', 'deployment', service, '-o', 'json', timeout=5
                ))
                status = deployment.get('status', {})
                # Old ProgressDeadlineExceeded conditions can survive a just-created rollout.
                # Verify the desired generation and actual replica readiness, not that stale label.
                if (deployment['metadata']['generation'] == status.get('observedGeneration')
                        and deployment['spec']['replicas'] == 1
                        and all(status.get(k) == 1 for k in
                                ['replicas', 'updatedReplicas', 'readyReplicas', 'availableReplicas'])):
                    return
                await asyncio.sleep(.5)
            raise RuntimeError('The current application deployment did not reach verified readiness in 65 seconds.')
        except BaseException:
            self.uncertain.add(lane)
            (self.paths(lane)[0] / "operation-uncertain").touch(mode=0o600)
            raise

    async def _configs(self, lane):
        folder, _ = self.paths(lane)
        objects = [
            {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {"name": "wiki-config"},
                "data": {"config.yml": (folder / "wiki-config.yml").read_text()},
            },
            {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {"name": "proxy-config"},
                "data": {"default.conf": (folder / "nginx.conf").read_text()},
            },
        ]
        await self.command(
            lane, "kubectl", "apply", "-f", "-", mutation=True, stdin=yaml.safe_dump_all(objects).encode()
        )

    async def _restart(self, lane, service):
        if service == "proxy":
            folder, _ = self.paths(lane)
            digest = hashlib.sha256((folder / "nginx.conf").read_bytes()).hexdigest()
            patch = {"spec": {"template": {"metadata": {"annotations": {"sre/config": digest}}}}}
            await self.command(
                lane,
                "kubectl",
                "patch",
                "deployment/proxy",
                "--type=merge",
                "-p",
                json.dumps(patch),
                mutation=True,
            )
        await self._rollout(lane, service)
        # Port-forward is attached to a pod, so a proxy replacement requires a new forward.
        if service == "proxy":
            lock = self.forward_locks.setdefault(lane, asyncio.Lock())
            async with lock:
                process = self.forwards.pop(lane, None)
                if process and process.returncode is None:
                    process.terminate()
                    await process.wait()
            await self._forward(lane)

    async def reset(self, lane):
        if not self.safe_to_reset(lane):
            raise RuntimeError("Prior application work requires reconciliation before reset.")
        self.prepare(lane)
        await self._configs(lane)
        await self.command(lane, "kubectl", "scale", "deployment/db", "--replicas=1", mutation=True)
        await self._rollout(lane, "db")
        await self.command(lane, "kubectl", "set", "env", "deployment/wiki", "DB_HOST=db", mutation=True)
        # A stopped-DB incident can leave the old Wiki rollout past its progress deadline.
        # Setting an already-correct DB_HOST is a no-op, so kubectl would reject that stale
        # rollout immediately. Start a fresh generation only after the DB is ready.
        await self.command(lane, "kubectl", "rollout", "restart", "deployment/wiki", mutation=True)
        await self._rollout(lane, "wiki")
        await self._restart(lane, "proxy")
        await self._wait(lane)

    async def inject(self, lane, faults):
        if not self.safe_to_reset(lane) or not set(faults) <= FAULTS:
            raise RuntimeError("Unsupported fault or unreconciled application work.")
        if "database_address" in faults:
            await self.command(
                lane, "kubectl", "set", "env", "deployment/wiki", "DB_HOST=db-old", mutation=True
            )
        if "proxy_port" in faults:
            self._proxy_config(self.paths(lane)[0], 3001)
            await self._configs(lane)
            await self._restart(lane, "proxy")
        if "database_stopped" in faults:
            await self.command(lane, "kubectl", "scale", "deployment/db", "--replicas=0", mutation=True)
            # A warm Wiki process can mask the database outage with cached content. Replace
            # it while the database is down so the incident needs a real new connection.
            await self.command(lane, "kubectl", "rollout", "restart", "deployment/wiki", mutation=True)
        try:
            await self._wait_faults(lane, faults)
        except BaseException:
            self.uncertain.add(lane)
            (self.paths(lane)[0] / "operation-uncertain").touch(mode=0o600)
            raise

    async def _wait_faults(self, lane, faults):
        deadline = asyncio.get_running_loop().time() + 65
        while asyncio.get_running_loop().time() < deadline:
            observed = True
            if "database_address" in faults:
                service = "wiki"
                deployment = json.loads(
                    await self.command(lane, "kubectl", "get", "deployment", service, "-o", "json", timeout=5)
                )
                pods = json.loads(
                    await self.command(
                        lane, "kubectl", "get", "pods", "-l", "app=wiki", "-o", "json", timeout=5
                    )
                )["items"]
                observed &= (
                    deployment.get("status", {}).get("observedGeneration", 0)
                    >= deployment["metadata"]["generation"]
                )
                observed &= len(pods) == 1 and all(
                    not pod["metadata"].get("deletionTimestamp")
                    and any(
                        e["name"] == "DB_HOST" and e.get("value") == "db-old"
                        for e in pod["spec"]["containers"][0].get("env", [])
                    )
                    for pod in pods
                )
            if "database_stopped" in faults:
                deployment = json.loads(
                    await self.command(lane, "kubectl", "get", "deployment", "db", "-o", "json", timeout=5)
                )
                pods = json.loads(
                    await self.command(
                        lane, "kubectl", "get", "pods", "-l", "app=db", "-o", "json", timeout=5
                    )
                )["items"]
                observed &= (
                    deployment["spec"]["replicas"] == 0
                    and not pods
                    and (
                        deployment.get("status", {}).get("observedGeneration", 0)
                        >= deployment["metadata"]["generation"]
                    )
                )
            if observed:
                # A replacement outage alone is insufficient. Require the original page to stay unavailable.
                failed = 0
                for _ in range(2):
                    result = await self.verify(lane)
                    failed += not result["content_verified"]
                    await asyncio.sleep(0.25)
                if failed == 2:
                    return
            await asyncio.sleep(0.25)
        raise RuntimeError("The requested fault did not converge to a sustained original-page failure.")

    async def repair(self, lane, action):
        if not self.safe_to_reset(lane):
            raise RuntimeError("Prior application work requires reconciliation before repair.")
        if action == "restore_database_address":
            await self.command(lane, "kubectl", "set", "env", "deployment/wiki", "DB_HOST=db", mutation=True)
            await self._rollout(lane, "wiki")
        elif action == "restore_proxy_port":
            self._proxy_config(self.paths(lane)[0], 3000)
            await self._configs(lane)
            await self._restart(lane, "proxy")
        elif action == "start_database":
            await self.command(lane, "kubectl", "scale", "deployment/db", "--replicas=1", mutation=True)
            await self._rollout(lane, "db")
            deployment = json.loads(
                await self.command(lane, "kubectl", "get", "deployment", "wiki", "-o", "json", timeout=5)
            )
            host = next((e.get('value') for e in deployment['spec']['template']['spec']['containers'][0].get('env', [])
                         if e['name'] == 'DB_HOST'), '')
            # In a combined incident an incorrect DB_HOST requires its own approved repair.
            if host == 'db':
                await self._rollout(lane, 'wiki')
        else:
            raise ValueError("Repair is not permitted")
        return {"operation": action, "exit_code": 0}

    async def inspect(self, lane):
        await self._forward(lane)
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            try:
                proxy_status = (await client.get(self.base_url(lane) + PAGE_PATH)).status_code
            except httpx.HTTPError:
                proxy_status = 0
        try:
            await self.command(lane, "exec", "-T", "db", "pg_isready", "-U", "wiki", "-d", "wiki", timeout=5)
            ready = True
        except RuntimeError:
            ready = False
        pods = json.loads(
            await self.command(lane, "kubectl", "get", "pods", "-l", "app=wiki", "-o", "json", timeout=5)
        )
        pods = sorted(pods["items"], key=lambda p: p["metadata"]["creationTimestamp"])
        live_host = "application-not-running"
        if pods:
            env = pods[-1]["spec"]["containers"][0].get("env", [])
            live_host = next((e.get("value", "") for e in env if e["name"] == "DB_HOST"), "")
        active_config = await self.command(
            lane, "exec", "-T", "proxy", "cat", "/etc/nginx/conf.d/default.conf"
        )
        port = int(re.search(r"wiki:(\d+)", active_config).group(1))
        try:
            logs = await self.command(lane, "logs", "--no-color", "--tail", "50", "wiki", timeout=5)
            errors = sorted(set(re.findall(r"\b(?:ENOTFOUND|ECONNREFUSED|EAI_AGAIN|ETIMEDOUT)\b", logs)))
        except RuntimeError:
            errors = []
        return {
            "proxy_status": proxy_status,
            "wiki_db_host": live_host,
            "db_ready": ready,
            "proxy_upstream_port": port,
            "expected_application_port": 3000,
            "expected_database_host": "db",
            "application_error_codes": errors,
            "request": PAGE_PATH,
        }

    async def verify(self, lane):
        await self._forward(lane)
        return await super().verify(lane)
