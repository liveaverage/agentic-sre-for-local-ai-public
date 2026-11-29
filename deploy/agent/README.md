# Private local agent

The complete fresh-host entry point is `deploy/launchable/setup.sh`; it installs the pinned native
runtime and local inference before calling the lower-level integration wrapper described here.
The integration-only wrapper is `scripts/prepare-native-agent.sh`, called by `scripts/demo.sh prepare`.
It consumes an installed NemoClaw v0.0.142 checkout at
`3554955b1c11411e4887ea7c5f7c3392dae264e2` and OpenShell 0.0.116. It does not silently install,
downgrade or replace a personal native runtime. See the
[Spark setup guide](../launchable/README.md) for installation prerequisites.

The controller uses the standard Hermes Runs API and Streamable HTTP MCP. The small attendee client
exposes the guided workflow. Keep the standard Hermes dashboard private for development.
The prepared booth Spark uses a dedicated NemoClaw v0.0.142 / OpenShell 0.0.116 sandbox and authenticated private TLS.
The selected booth profile uses NVIDIA Nemotron 3.5 Lightning NVFP4.
It preserves the same private TLS, three-tool scope and explicit repair approvals. Current
startup must be checked on each target. Keep admission closed after startup until a real guided
repair and the actual guest route pass readiness.

The pinned Hermes image omits the newer Runs API `runtime` field and returns the virtual request alias
`hermes-agent`. The explicit `SRE_ALLOW_SESSION_MODEL_METADATA=1` profile reads the run-bound native
session record instead, requires a single pinned local model, and checks the session ID, source and model.
Its receipt labels this source `native_session_record`; it does not claim an API served-runtime pair.
The default remains fail-closed without served-runtime metadata. On the prepared booth Spark, separate policy/provider,
single-backend and external-denial checks establish locality: only the private model/MCP endpoints and
OpenShell's required internal inference alias remain allowed; that shared alias is unconfigured.

Native MCP clients can park after a controller outage and retry later. Before reopening admission after
maintenance, reconcile prior work and use the supported `nemohermes <sandbox> mcp restart sre` if needed.
Endpoint liveness or a host-side MCP list does not establish the long-lived model client's connection.
Complete a real guided turn before declaring readiness.

1. Inspect a stable RFC1918 address on the Spark that the OpenShell gateway can route to. Set
   `SRE_PRIVATE_IP`, then run `scripts/prepare-agent-tls.sh`. Keep the CA private key on the host.
   A stable, routed Docker bridge can retain this path without WAN. Do not use unspecified binds,
   loopback, `host.openshell.internal`, or a public tunnel for managed MCP registration.
2. Install maintained NemoClaw from NVIDIA and record exact component/image/model revisions after
   qualification. Export `NEMOCLAW_DISABLE_TELEMETRY=1` for every command. Before onboarding, stage `deploy/agent/Dockerfile` in an isolated context containing only its
   `local-sre-demo.crt` public CA. The wrapper does this without copying the adjacent CA private key.
   It preinstalls trust at image build, skipping live corporate-CA import/restart while retaining
   certificate and hostname verification. Host endpoint probes use OS trust plus the same public CA. Onboard a **new dedicated**
   Hermes sandbox with local inference, Restricted policy, no messaging or web search, no hosted
   provider or fallback. Use `nemohermes profiles list --json` to select a profile for the physical
   host. Select and pin a model only after checking real tool calls, local provider routing and repair
   behavior. Existing measurements do not qualify a different checkpoint or server. For the current
   pin, run the verified native inference selector and read back the actual Hermes model default
   before attaching MCP; onboarding a publisher-based image can retain its factory config: a later generic configuration write can fail
   sealed non-root reconciliation and require a fresh dedicated sandbox. Never bypass integrity checks.
3. `scripts/bootstrap.sh` prepares the application and host-side broker credential. Start the
   controller with `scripts/start.sh`. Inspect the actual OpenShell source subnet, set
   `SRE_OPENSHELL_SUBNET`, and run `scripts/start-tools-tls.sh`. It binds HTTPS on the exact private
   address and forwards only `/mcp` to loopback. It does not publish an Internet tools route.
4. Export `SRE_SANDBOX` for that dedicated sandbox and run `scripts/attach-agent.sh`. Managed MCP
   keeps the raw bearer in OpenShell provider state and places a reference in Hermes. Read the
   status receipt: `trustedPrivateTarget.state` must equal `match`, and the credential resolution
   probe must verify. Preserve an unknown add outcome and reconcile it through NVIDIA's documented
   procedure rather than blindly retrying.
5. Save the dedicated sandbox's generated API credential as `.state/hermes-api-key` mode 0600 using
   its local management workflow. Set `SRE_HERMES_URL` to the actual forwarded **loopback** API port,
   `SRE_MODEL_URL` to the real loopback model server, and `SRE_MODEL_NAME` to its served identity.
   Multiple existing sandboxes can change the allocated API port. Restart the controller and run
   `.venv/bin/python -m local_sre.cli preflight`. Never copy a personal Hermes profile or put keys in URLs.
6. Inspect the complete effective OpenShell policy and attached providers. Keep only required local
   inference and private MCP routes. Remove unrelated egress/provider grants through supported policy
   commands while preserving static paths. Prove denied shell/web tools, external requests and secret
   reads, absence of Docker/host credential mounts, exact model-visible tools and a genuine local repair.
7. Cache all target-host weights/images/dependencies, restart without WAN, then reboot the Spark
   without WAN. Re-run the same local walkthrough with actual inference and metrics. Record evidence
   before claiming offline readiness or enabling attendee admission.

The generated server certificate expires after 60 days and CA after 90. Prepare them near the event.
`/v1/toolsets` in the inspected Hermes v0.21.5 build omits native MCP inventory. Endpoint preflight
checks built-ins and the broker separately; it does not attest the full live sandbox policy.
NVIDIA also documents pending Hermes native-local lifecycle qualification. Our physical test is required.

## Optional host-side transport check

With the controller running, set `SRE_MCP_PYTHON` to an existing host-side Python interpreter with the
MCP 2 SDK used by Hermes, then run `scripts/probe-mcp.sh`. The wrapper checks that the interpreter exists
before invoking the helper. The check uses the host's `.state/tools-key`; do not copy that raw credential
into a sandbox. It negotiates the real protocol, checks the exact broker inventory and verifies denial
of a call without an active run and an unsupported shell tool. It writes a private, timestamped receipt.

This is a broker transport check. It does not create a model run, validate OpenShell policy, test the
private TLS/provider boundary, or qualify offline Spark operation.

## Sources checked 13 November 2026

- [Hermes quickstart](https://docs.nvidia.com/nemoclaw/user-guide/hermes/get-started/quickstart)
- [Private HTTPS MCP, trust and credential requirements](https://docs.nvidia.com/nemoclaw/user-guide/hermes/manage-sandboxes/mcp-servers/add-an-mcp-server)
- [Local vLLM and tool-call parsing](https://docs.nvidia.com/nemoclaw/user-guide/hermes/inference/local-inference/set-up-vllm)
- [Native local inference qualification](https://docs.nvidia.com/nemoclaw/user-guide/hermes/inference/about-inference-routing)
- [Supported configuration, exec and gateway commands](https://docs.nvidia.com/nemoclaw/user-guide/hermes/reference/commands)

## Effective tool disclosure and custom-image recovery

The three-tool SRE recipe requires physical Hermes `tools.tool_search.enabled` to be the string
`off`. A registry `toolDisclosure: direct` record alone is insufficient: provider configuration can
leave the physical search wrapper enabled. `attach-agent.sh` converges this setting before managed
MCP registration, and fresh setup verifies the actual configuration before accepting native setup.
Generic writes to a sealed running configuration may be rejected; do not edit integrity files or
weaken the sandbox policy to force them through.

Use `scripts/demo.sh start --offline` for the qualified prepared startup path. The pinned runtime's
custom-image automatic rebuild/recovery path is not qualified: build-plan contracts, private TLS
validation context and a managed-image fingerprint can prevent it from recreating an absent
sandbox. Preserve backups and inspect exact ownership before recovery. Use the
[operator runbook](../../docs/operator-runbook.md) to verify readiness after recovery.
