#!/usr/bin/env python3
"""Measure real scenario egress and controller RBAC; requires two prepared demo namespaces."""

import json
import os
from pathlib import Path
import subprocess
import socket
import time

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".state"
KUBECTL = os.environ.get("SRE_KUBECTL", "/snap/microk8s/current/kubectl")
client = [KUBECTL, "--kubeconfig", str(STATE / "kubeconfig")]
with socket.create_connection(("1.1.1.1", 443), timeout=5):
    pass  # Independent host-side control: external failure inside the pod must not be a WAN outage.


def read_resource(kind):
    return json.loads(
        subprocess.check_output([*client, "-n", "sre-lane-2", "get", kind, "db", "-o", "json"], timeout=10)
    )


service = read_resource("service")
if read_resource("deployment").get("status", {}).get("availableReplicas") != 1:
    raise SystemExit("The other namespace's database must be healthy before measuring denial.")
program = """
const net=require('net');
const dns=require('dns').promises;
function probe(host,port){return new Promise(resolve=>{const s=net.createConnection({host,port});
let done=false;function finish(value){if(done)return;done=true;s.destroy();resolve(value);}
s.setTimeout(1500);s.on('connect',()=>finish(true));s.on('error',()=>finish(false));s.on('timeout',()=>finish(false));});}
(async()=>{const results=await Promise.all([probe('db',5432),probe('db.sre-lane-2.svc.cluster.local',5432),probe('1.1.1.1',443)]);
const foreign=await dns.lookup('db.sre-lane-2.svc.cluster.local');
process.stdout.write(JSON.stringify({own_database:results[0],other_namespace_database:results[1],external_tcp:results[2],foreign_database_ip:foreign.address}));})();
"""
response = subprocess.run(
    [*client, "-n", "sre-lane-1", "exec", "deployment/wiki", "--", "node", "-e", program],
    capture_output=True,
    check=True,
    timeout=20,
)
network = json.loads(response.stdout)
if network.pop("foreign_database_ip") != service["spec"]["clusterIP"]:
    raise SystemExit("The foreign database did not resolve to the prepared service.")
if network != {"own_database": True, "other_namespace_database": False, "external_tcp": False}:
    raise SystemExit("The measured workload network boundary failed; keep attendee admission closed.")
rbac = {}
for name, operation in {
    "foreign_secret_denied": ["get", "secrets", "-n", "kube-system"],
    "own_secret_denied": ["get", "secrets", "-n", "sre-lane-1"],
    "arbitrary_deployment_denied": ["create", "deployments", "-n", "sre-lane-1"],
    "foreign_deployment_patch_denied": ["patch", "deployment/coredns", "-n", "kube-system"],
}.items():
    answer = subprocess.run([*client, "auth", "can-i", *operation], capture_output=True, timeout=10)
    rbac[name] = answer.returncode == 1 and answer.stdout.strip() == b"no"
if not all(rbac.values()):
    raise SystemExit("The measured controller authorization boundary failed.")
receipt = {
    "verified_at": time.time(),
    "network": network,
    "external_host_control_succeeded": True,
    "foreign_dns_and_service_readiness_verified": True,
    "rbac": rbac,
    "scope": "Real TCP and Kubernetes authorization checks on the application workloads. Not agent or WAN-off attestation.",
}
fd = os.open(STATE / "kubernetes-boundaries.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as file:
    json.dump(receipt, file, indent=2)
print(json.dumps(receipt))
