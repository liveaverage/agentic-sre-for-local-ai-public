# What runs where on the Spark

Verified against the prepared booth Spark on 20 November 2026. These are the current demo's choices, not a claim
that every OpenShell or NemoClaw deployment uses this topology.

| Component | Current arrangement | Responsibility |
| --- | --- | --- |
| MicroK8s | One host cluster; `sre-lane-1`, `sre-lane-2`, `sre-lane-3` | Separate NGINX / Wiki.js / PostgreSQL incident stacks and their data |
| OpenShell | One dedicated gateway using the Docker driver | Sandbox lifecycle, network/filesystem/process policy, credential mediation |
| Agent sandbox | One active shared Docker sandbox | Runs Hermes; it is not a pod in MicroK8s |
| Hermes | One shared agent runtime; one investigation slot | Creates separate investigation runs and calls the three scoped SRE tools |
| Native management | NemoClaw 0.0.142 / `nemohermes`; OpenShell 0.0.116 | Installs/configures the selected agent and manages its lifecycle through OpenShell |
| Inference | Separate local Nemotron / vLLM Docker service | GPU generation; no hosted model is required |
| Demo controller / MCP broker | Trusted host service, outside the agent sandbox | Guest authority, queue/turn ownership, immutable proposals, explicit approval and fixed Kubernetes operations |

A gateway can manage multiple sandboxes. This demo currently shares **one active agent sandbox**
across the three application incidents. It does not create one agent sandbox per incident or attendee.
Previous stopped profiles retained on the host are not additional active incident workers.

## Exactly what NemoClaw does

The lower-level recipe is `scripts/prepare-native-agent.py`, with tool attachment in
`scripts/attach-agent.sh`. It uses NemoClaw's supported management commands to:

1. **Create the dedicated Hermes sandbox.** `nemohermes onboard --agent hermes --name ... --from ...`
   asks OpenShell's Docker-driver runtime to build/start the managed Hermes container. The custom
   image adds only this deployment's public CA, selects Restricted policy and disables sandbox GPU
   passthrough. The model runs separately on the host GPU.
2. **Configure model/provider routing.** `nemohermes inference set --provider compatible-endpoint ...`
   selects the actual local model and the private authenticated HTTPS inference proxy. OpenShell
   mediates the provider credential. This does not start vLLM: `prepare-lightning-model.sh` and the
   model systemd service handle downloading/serving the checkpoint independently.
3. **Attach and restrict agent tools.** `nemohermes <sandbox> config set ...` enables only `mcp-sre`
   for the API/CLI tool surfaces and disables general shell, browser, file and other built-ins.
   `nemohermes <sandbox> mcp add sre ...` attaches authenticated private MCP with a trusted private
   destination. Its inventory is `inspect_portal`, `read_recovery_knowledge`, `propose_repair`.
4. **Manage recovery and configuration.** The supported sandbox start/stop, MCP restart/status,
   policy and inference commands preserve the dedicated profile across controller/host lifecycle.
   The prepared recovery flow also verifies the exact recorded native executable/source profile.

Our bootstrap provisions MicroK8s separately. **We do not point NemoClaw/OpenShell at this existing
Kubernetes cluster, pass it a kubeconfig, or use an embedded k3s cluster.** The OpenShell gateway runs
on the host and creates a Docker sandbox. Its generated gateway configuration selects the Docker
driver and `openshell-docker` network. MicroK8s uses its own host cluster/containerd runtime for the
application pods.

## How one shared agent stays scoped to an incident

The agent cannot run kubectl or mount the controller's Docker socket/kubeconfig. It reaches only the
permitted inference and MCP destinations, subject to the actual OpenShell policy. Each tool call
must carry its server-issued investigation identity. The broker checks the current participant,
incident, scenario generation, run status and expiry before returning evidence or accepting a proposal.

Only the trusted controller performs a fixed repair through its namespace-scoped Kubernetes identity,
after the participant approves that immutable proposal. Three participants can own separate incident
slots while investigations use one shared model/agent admission slot. Application isolation and
per-incident authorization do not rely on separate agent OS containers in this configuration.

If a native run definitively completes after reading evidence but creates no proposal, the controller
permits one additional native attempt within the same current job, participant and generation. Each
attempt has its own durable idempotency identity; lost submission acknowledgments replay only that
exact identity. An exception, unknown submission, cancellation or revoked job never authorizes an
automatic new attempt. Two completed attempts without a proposal end the investigation safely;
timeouts still require confirmed termination before a slot can be reused.

## Inspect the policy on the monitor

Click the **OpenShell** component in the animated topology, or open **Details → OpenShell policy**.
The read-only pane shows the shared sandbox/gateway, current effective revision, retrieval time,
network destinations, file permissions, process identity and sanitized policy YAML. All incident
cards inspect the same shared agent policy.

The server runs only the configured target's verified OpenShell executable:

```text
openshell --gateway <configured-gateway> --workspace default policy get <configured-sandbox> --full --output json
```

This reads the gateway's current effective policy, including provider-composed entries; it does not
render a checked-in template or rely only on NemoClaw's base policy export. Credential-bearing fields
are withheld. The reader checks sandbox identity, effective status, active revision and the gateway's
policy hash, bounds output/time and coalesces reads for five seconds. The retrieval time is the last
successful read; errors do not present an older snapshot as current. No browser parameter can choose
another target, command or revision, and no policy-writing route is exposed.

The local display remains loopback-only. Remote inspection uses the management Secure Link's SSO and
the presenter's app session under `/monitor/`; participant routes have no policy endpoint. Effective
policy readback is **not** a stream of native allow/deny audit events. The broker independently enforces
tool scope and human repair approval.

Sources: [NVIDIA NemoClaw architecture](https://docs.nvidia.com/nemoclaw/latest/user-guide/openclaw/reference/architecture),
the pinned native source, the live gateway TOML, native CLI output and the repository's setup/repair code.
