"""Privileged, fixed-operation adapter. No model-supplied command or target enters this module."""

import asyncio
import os
import re
import secrets

import httpx
import yaml

from .settings import ROOT

PAGE_PATH = "/en/operations/network-equipment-maintenance"
PAGE_MARKER = "FIELD-PROC-NET-104"
FAULTS = {"database_address", "proxy_port", "database_stopped"}


class GuardedRuntime:
    def __init__(self, settings):
        self.settings = settings
        self.uncertain = set()
        self.active_commands = {}

    def paths(self, lane):
        if not re.fullmatch(r"lane-[1-3]", lane):
            raise ValueError("Unsupported scenario identity")
        folder = self.settings.state_dir / lane
        return folder, folder / "compose.env"

    def base_url(self, lane):
        return f"http://127.0.0.1:{18180 + (int(lane[-1]) - 1) * 10}"

    def prepare(self, lane, *, database_host="db", upstream_port=3000):
        folder, env_file = self.paths(lane)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        folder.chmod(0o700)
        for name in ["database-password", "wiki-admin-password"]:
            file = folder / name
            if not file.exists():
                fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as handle:
                    handle.write(secrets.token_urlsafe(32) + "\n")
        lock = ROOT / "deploy/images.lock.env"
        if not lock.exists():
            raise RuntimeError("Image lock is missing. Run scripts/lock-images.sh during preparation.")
        env_file.write_text(
            lock.read_text()
            + f"\nLANE_DIR={folder}\nPROXY_PORT={18180 + (int(lane[-1]) - 1) * 10}\nWIKI_DB_HOST={database_host}\n"
        )
        env_file.chmod(0o600)
        config = {
            "port": 3000,
            "bindIP": "0.0.0.0",
            "offline": True,
            "db": {
                "type": "postgres",
                "host": "$(DB_HOST)",
                "port": 5432,
                "user": "wiki",
                "pass": "",
                "db": "wiki",
                "ssl": False,
            },
            "logLevel": "info",
            "logFormat": "json",
            "ha": False,
        }
        (folder / "wiki-config.yml").write_text(yaml.safe_dump(config))
        self._proxy_config(folder, upstream_port)

    def _proxy_config(self, folder, port):
        (folder / "nginx.conf").write_text(
            """server {
  listen 8080;
  server_name _;
  resolver 127.0.0.11 valid=5s ipv6=off;
  location / {
    set $application "wiki:PORT";
    proxy_pass http://$application;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_hide_header X-Frame-Options;
    proxy_connect_timeout 2s;
    proxy_read_timeout 10s;
    proxy_intercept_errors on;
    error_page 500 502 503 504 =503 @unavailable;
  }
  location @unavailable {
    default_type text/html;
    return 503 '<!doctype html><html><head><title>Procedure unavailable</title><style>body{background:#111;color:#eee;font:18px system-ui;padding:7vh}small{color:#a8d754}h1{font-size:38px}p{color:#aaa;max-width:600px}</style></head><body><small>FIELD OPERATIONS KNOWLEDGE BASE</small><h1>Procedure unavailable</h1><p>The maintenance procedure could not be retrieved. The local SRE is investigating the service.</p><p>Request: FIELD-PROC-NET-104</p></body></html>';
  }
}
""".replace("wiki:PORT", f"wiki:{port}")
        )

    async def command(self, lane, *arguments, timeout=90, mutation=False, stdin=None):
        folder, env_file = self.paths(lane)
        marker = folder / "operation-inflight"
        if mutation:
            if not self.safe_to_reset(lane):
                raise RuntimeError("Prior application work requires reconciliation.")
            fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as file:
                file.write(str(os.getpid()))
                file.flush()
                os.fsync(file.fileno())
        argv = self.argv(lane, *arguments)
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=ROOT,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.active_commands.setdefault(lane, set()).add(process)
        terminal = False
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(stdin), timeout)
            terminal = True
            if process.returncode:
                # Operational details stay on the private side and never include command environments or secret files.
                message = (stderr or stdout).decode(errors="replace")[-1500:]
                raise RuntimeError(f"Application operation failed ({process.returncode}): {message}")
            return stdout.decode(errors="replace")
        except TimeoutError:
            if mutation:
                self.uncertain.add(lane)
                (self.paths(lane)[0] / "operation-uncertain").touch(mode=0o600)
            process.kill()
            await process.wait()
            raise RuntimeError("Application operation timed out; its outcome requires reconciliation.")
        except asyncio.CancelledError:
            if mutation:
                self.uncertain.add(lane)
                (folder / "operation-uncertain").touch(mode=0o600)
            if process.returncode is None:
                process.kill()
                await process.wait()
            raise
        finally:
            self.active_commands[lane].discard(process)
            if mutation and terminal:
                marker.unlink(missing_ok=True)

    def safe_to_reset(self, lane):
        folder, _ = self.paths(lane)
        return (
            lane not in self.uncertain
            and not (folder / "operation-uncertain").exists()
            and not (folder / "operation-inflight").exists()
            and not self.active_commands.get(lane)
        )

    async def _wait(self, lane, seconds=65):
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            for _ in range(seconds * 2):
                try:
                    response = await client.get(self.base_url(lane) + "/")
                    if response.status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.5)
        raise RuntimeError("The wiki did not become reachable within its startup budget.")

    async def capture_page(self, lane):
        from .recovery import capture_verified_page

        return await capture_verified_page(self.base_url(lane))

    async def verify(self, lane):
        try:
            # TCP password authentication and page identity are both required; pg_isready alone is insufficient.
            result = await self.command(
                lane,
                "exec",
                "-T",
                "db",
                "sh",
                "-c",
                'PGPASSWORD="$(cat /run/secrets/database_password)" psql -h 127.0.0.1 -U wiki -d wiki -Atc '
                "\"SELECT count(*) FROM pages WHERE path='operations/network-equipment-maintenance'\"",
                timeout=6,
            )
            authenticated = int(result.strip()) == 1
        except (RuntimeError, ValueError):
            authenticated = False
        try:
            async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
                response = await client.get(self.base_url(lane) + PAGE_PATH)
            http_status = response.status_code
            content = http_status == 200 and PAGE_MARKER in response.text
        except httpx.HTTPError:
            http_status, content = 0, False
        return {
            "ok": content and authenticated,
            "http_status": http_status,
            "page_id": "network-equipment-maintenance",
            "content_verified": content,
            "database_authenticated": authenticated,
        }


class DockerRuntime(GuardedRuntime):
    def argv(self, lane, *arguments):
        folder, env_file = self.paths(lane)
        if arguments and arguments[0] == "up":
            arguments = ("up", "--pull", "never", *arguments[1:])
        return [
            "docker",
            "compose",
            "--project-name",
            f"sre-{lane}",
            "--env-file",
            str(env_file),
            "--file",
            str(ROOT / "deploy/scenario/compose.yaml"),
            *arguments,
        ]

    async def reset(self, lane):
        if not self.safe_to_reset(lane):
            raise RuntimeError("Prior application work requires reconciliation before reset.")
        self.prepare(lane)
        await self.command(lane, "up", "-d", "db", mutation=True)
        await self.command(lane, "up", "-d", "--no-deps", "--force-recreate", "wiki", mutation=True)
        await self.command(lane, "up", "-d", "proxy", mutation=True)
        await self._wait(lane)
        await self.command(lane, "exec", "-T", "proxy", "nginx", "-t")
        await self.command(lane, "exec", "-T", "proxy", "nginx", "-s", "reload", mutation=True)

    async def inject(self, lane, faults):
        if not self.safe_to_reset(lane):
            raise RuntimeError("Prior application work requires reconciliation before fault injection.")
        if not set(faults) <= FAULTS:
            raise ValueError("Unsupported fault")
        if "database_address" in faults:
            self.prepare(lane, database_host="db-old")
            await self.command(lane, "up", "-d", "--no-deps", "--force-recreate", "wiki", mutation=True)
        if "proxy_port" in faults:
            folder, _ = self.paths(lane)
            self._proxy_config(folder, 3001)
            await self.command(lane, "exec", "-T", "proxy", "nginx", "-t")
            await self.command(lane, "exec", "-T", "proxy", "nginx", "-s", "reload", mutation=True)
        if "database_stopped" in faults:
            await self.command(lane, "stop", "--timeout", "5", "db", mutation=True)
        await asyncio.sleep(1)

    async def inspect(self, lane):
        _, env_file = self.paths(lane)
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            try:
                proxy_status = (await client.get(self.base_url(lane) + PAGE_PATH)).status_code
            except httpx.HTTPError:
                proxy_status = 0
        try:
            await self.command(lane, "exec", "-T", "db", "pg_isready", "-U", "wiki", "-d", "wiki", timeout=5)
            db_ready = True
        except RuntimeError:
            db_ready = False
        folder, _ = self.paths(lane)
        port = int(re.search(r"wiki:(\d+)", (folder / "nginx.conf").read_text()).group(1))
        # No docker inspect environment dump or raw container log is returned to the agent or guests.
        try:
            live_host = await self.command(
                lane,
                "exec",
                "-T",
                "wiki",
                "node",
                "-e",
                'process.stdout.write(process.env.DB_HOST || "")',
                timeout=5,
            )
        except RuntimeError:
            live_host = "application-not-running"
        try:
            recent = await self.command(lane, "logs", "--no-color", "--tail", "50", "wiki", timeout=5)
            error_codes = sorted(
                set(re.findall(r"\b(?:ENOTFOUND|ECONNREFUSED|EAI_AGAIN|ETIMEDOUT)\b", recent))
            )
        except RuntimeError:
            error_codes = []
        return {
            "proxy_status": proxy_status,
            "wiki_db_host": live_host.strip(),
            "db_ready": db_ready,
            "proxy_upstream_port": port,
            "expected_application_port": 3000,
            "expected_database_host": "db",
            "application_error_codes": error_codes,
            "request": PAGE_PATH,
        }

    async def repair(self, lane, action):
        if not self.safe_to_reset(lane):
            raise RuntimeError("Prior application work requires reconciliation before repair.")
        if action == "restore_database_address":
            folder, env_file = self.paths(lane)
            env_file.write_text(re.sub(r"(?m)^WIKI_DB_HOST=.*$", "WIKI_DB_HOST=db", env_file.read_text()))
            await self.command(lane, "up", "-d", "--no-deps", "--force-recreate", "wiki", mutation=True)
            await self.command(lane, "exec", "-T", "proxy", "nginx", "-s", "reload", mutation=True)
        elif action == "restore_proxy_port":
            folder, _ = self.paths(lane)
            self._proxy_config(folder, 3000)
            await self.command(lane, "exec", "-T", "proxy", "nginx", "-t")
            await self.command(lane, "exec", "-T", "proxy", "nginx", "-s", "reload", mutation=True)
        elif action == "start_database":
            await self.command(lane, "start", "db", mutation=True)
            for _ in range(30):
                try:
                    await self.command(
                        lane, "exec", "-T", "db", "pg_isready", "-U", "wiki", "-d", "wiki", timeout=5
                    )
                    break
                except RuntimeError:
                    await asyncio.sleep(0.25)
            else:
                raise RuntimeError("PostgreSQL did not become ready after the approved start.")
        else:
            raise ValueError("Repair is not permitted")
        return {"operation": action, "exit_code": 0}


def create_runtime(settings, *, temporary_preview=False):
    if settings.runtime_backend == "docker":
        return DockerRuntime(settings)
    if settings.runtime_backend == "kubernetes":
        from .kubernetes import KubernetesRuntime

        return KubernetesRuntime(settings, temporary_preview=temporary_preview)
    raise ValueError("Unsupported application runtime")
