#!/usr/bin/env python3
"""Provision demo namespaces with local admin authority, then issue a scoped controller identity."""

import asyncio
import base64
import json
import os
import platform
import sys
import subprocess
import time

import yaml

from local_sre.kube_manifest import lane_objects
from local_sre.maintenance import provision_guard
from local_sre.seed import seed
from local_sre.kubernetes import KubernetesRuntime
from local_sre.settings import ROOT, Settings

settings = Settings.environment()
if settings.lane_count not in [1, 2, 3]:
    raise SystemExit("SRE_LANES must be 1, 2 or 3.")
settings.state_dir.mkdir(mode=0o700, exist_ok=True)
runtime = KubernetesRuntime(settings)
if sys.argv[1:] not in ([], ["--offline"]):
    raise SystemExit("Usage: configure-kubernetes.py [--offline]")
with provision_guard(settings, runtime):
    revision = os.environ.get("SRE_MICROK8S_REVISION") or {"aarch64": "9095", "x86_64": "9092"}.get(
        platform.machine()
    )
    if not revision or not revision.isdecimal():
        raise SystemExit("Supply a pinned MicroK8s snap revision for this host architecture.")
    installed = subprocess.run(["snap", "list", "microk8s"], capture_output=True, text=True, timeout=20)
    if installed.returncode:
        if "no matching snaps installed" not in installed.stderr:
            raise RuntimeError("Could not establish MicroK8s installation state.")
        subprocess.run(
            [
                "sudo",
                "-n",
                "snap",
                "install",
                "microk8s",
                "--classic",
                "--channel=1.36/stable",
                "--revision=" + revision,
            ],
            check=True,
        )
        installed = subprocess.run(
            ["snap", "list", "microk8s"], capture_output=True, text=True, check=True, timeout=20
        )
    row = next((x.split() for x in installed.stdout.splitlines() if x.startswith("microk8s ")), [])
    if len(row) < 3 or row[1] != "v1.36.2" or row[2] != revision:
        raise RuntimeError(
            "Existing MicroK8s does not match pinned v1.36.2/revision; reconcile it before provisioning."
        )
    subprocess.run(["sudo", "-n", "snap", "refresh", "--hold=forever", "microk8s"], check=True, timeout=30)
    subprocess.run(
        ["sudo", "-n", "microk8s", "status", "--wait-ready"],
        check=True,
        timeout=240,
        stdout=subprocess.DEVNULL,
    )
    for addon in ["rbac", "dns", "hostpath-storage"]:
        subprocess.run(["sudo", "-n", "microk8s", "enable", addon], check=True, timeout=180)
    if "--offline" not in sys.argv:
        cached = set(
            subprocess.check_output(
                ["sudo", "-n", "microk8s", "ctr", "image", "ls", "-q"], text=True
            ).splitlines()
        )
        for line in (ROOT / "deploy/images.lock.env").read_text().splitlines():
            name, image = line.split("=", 1)
            if name.endswith("_IMAGE") and image not in cached:
                with (settings.state_dir / ("k8s-pull-" + name + ".log")).open("wb") as log:
                    subprocess.run(
                        ["sudo", "-n", "microk8s", "ctr", "image", "pull", image],
                        stdout=log,
                        stderr=log,
                        check=True,
                    )

    admin = ["sudo", "-n", "microk8s", "kubectl"]

    def command(*args, data=None, timeout=90):
        return subprocess.run(
            [*admin, *args],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=timeout,
        ).stdout

    control = [
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "sre-control"}},
        {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {"name": "sre-controller", "namespace": "sre-control"},
            "automountServiceAccountToken": False,
        },
        {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": "sre-controller-token",
                "namespace": "sre-control",
                "annotations": {"kubernetes.io/service-account.name": "sre-controller"},
            },
            "type": "kubernetes.io/service-account-token",
        },
    ]
    objects = list(control)
    for number in range(1, settings.lane_count + 1):
        lane = f"lane-{number}"
        runtime.prepare(lane)
        objects.extend(lane_objects(runtime, lane))
    command("apply", "-f", "-", data=yaml.safe_dump_all(objects).encode())
    # Fresh control-plane controllers can lag API readiness, especially immediately after RBAC
    # restarts the API server. Do not weaken credential checks or invent a token when it is late.
    credential_deadline = time.monotonic() + 120
    while time.monotonic() < credential_deadline:
        secret = json.loads(
            command("-n", "sre-control", "get", "secret", "sre-controller-token", "-o", "json",
                    timeout=min(10, max(.1, credential_deadline - time.monotonic())))
        )
        if all(secret.get("data", {}).get(key) for key in ["token", "ca.crt", "namespace"]):
            break
        time.sleep(1)
    else:
        raise SystemExit("The dedicated controller credential was not issued within the startup window.")
    data = secret["data"]
    config = {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [
            {
                "name": "demo",
                "cluster": {
                    "server": "https://127.0.0.1:16443",
                    "certificate-authority-data": data["ca.crt"],
                },
            }
        ],
        "users": [{"name": "sre-controller", "user": {"token": base64.b64decode(data["token"]).decode()}}],
        "contexts": [{"name": "demo", "context": {"cluster": "demo", "user": "sre-controller"}}],
        "current-context": "demo",
    }
    path = settings.state_dir / "kubeconfig"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as file:
        yaml.safe_dump(config, file)
    client = [settings.kubectl_binary, "--kubeconfig", str(path), "auth", "can-i"]
    for action, target, namespace, expected in [
        ("get", "secrets", "kube-system", False),
        ("get", "secrets", "sre-lane-1", False),
        ("create", "deployments", "sre-lane-1", False),
        ("patch", "deployment/wiki", "sre-lane-1", True),
    ]:
        answer = subprocess.run([*client, action, target, "-n", namespace], capture_output=True, timeout=15)
        allowed = answer.returncode == 0 and answer.stdout.strip() == b"yes"
        denied = answer.returncode == 1 and answer.stdout.strip() == b"no"
        if (expected and not allowed) or (not expected and not denied):
            raise SystemExit(
                "Controller authorization did not satisfy the namespace boundary. Keep admission closed."
            )
    print(
        f"Provisioned {settings.lane_count} scenario namespace(s). Controller credential is local and namespace-scoped."
    )

    async def seed_all():
        try:
            for number in range(1, settings.lane_count + 1):
                result = await seed(runtime, f"lane-{number}")
                print(json.dumps({"lane": f"lane-{number}", **result}))
        finally:
            await runtime.close()

    asyncio.run(seed_all())
