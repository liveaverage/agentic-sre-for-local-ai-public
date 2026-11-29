# Physical offline qualification

Use only the prepared demo host, with admission paused and no active native/adapter operations.
This is a host-wide maintenance exercise: Brev/WAN access will stop, and reboot briefly interrupts
other local services. Preserve the existing model, containers, volumes and firewall configuration.

## Prepared startup

`scripts/install-controller-service.sh` installs the controller user service. The dedicated agent's
`scripts/install-agent-service.sh` installs a second user service after it; user lingering is required.
After qualifying the installed runtime, explicitly record it once with
`PATH="$HOME/.local/bin:$PATH" .venv/bin/python scripts/agent-runtime-profile.py record`.
Do this before installing the agent service. Every startup verifies the exact compiled distribution,
resolved CLI/Node/OpenShell binaries and source against HEAD, including staged changes. Changed or
missing artifacts require requalification; startup never records or silently updates the manifest.
Admission starts paused and prior invitations/sessions are invalidated on every controller start.

The qualified NemoClaw v0.0.142 source is commit `3554955b1c11411e4887ea7c5f7c3392dae264e2`.
`scripts/start-prepared-agent.sh` checks that checkout and source cleanliness, refuses active or
uncertain work, then invokes its exported `startGatewayForRecovery` function for the exact recorded
gateway. This is a version-specific integration, **not a public CLI command**. The function retains
the normal owner and lifecycle checks. The public sandbox CLI alone does not start a dead host gateway.
After gateway recovery, supported sandbox start and MCP restart commands restore the native runtime.
No onboarding, policy rewrite, model download or dependency installation runs at boot.
The SDK can publish sandbox Ready before a surviving container reconnects its command channel.
Only the pinned, explicitly classified post-start `processes` readiness failure receives bounded
supported probe retries. Identity, policy and ambiguous submission failures do not receive this retry.
The unit uses systemd's default control-group cleanup, including foreground CLI commands and any
gateway/forward children it starts. Stop the qualified dedicated sandbox through `nemohermes "$SRE_SANDBOX" stop`,
then stop the recovery/controller units when shutting down the prepared stack. Reopening admission
still requires a real guided turn after recovery; a failed startup is not a readiness claim.

Persist one explicit `SRE_SANDBOX=<qualified-name>` line in `.state/service.env` before installing
shutdown recovery; do not rely on the startup default. The installer validates this target.
Install `scripts/install-shutdown-service.sh` after the prepared runtime is qualified. Its system
unit stops before Docker and the operator's user manager during controlled shutdown. It first stops
the controller, which revokes and drains work, then uses the native sandbox stop operation, and
finally stops the recovery unit. The agent unit Wants the controller without propagating its stop;
this keeps the gateway available while the controller drains. Without this ordering, host shutdown
can terminate the canonical sandbox process and OpenShell 0.0.116 retains a terminal Error that
ordinary start/stop refuses. Do not bypass that terminal state or claim power-loss recovery from a
controlled reboot test. Preserve the failed sandbox and its evidence before replacing it.

[OpenShell 0.0.116 lifecycle semantics](https://docs.nvidia.com/openshell/v0.0.116/sandboxes/manage-sandboxes)

This startup profile expects the prepared controller/model on loopback ports 8090/8000, the explicitly
recorded sandbox and gateway 8997, and the recorded private certificates/providers. A new deployment
must qualify its own profile. A host-side tool list is insufficient: run a real guided repair before
opening admission.

The native API port can change for a replacement sandbox. Startup checks the recorded
`SRE_HERMES_URL`, bounded tool inventory and model endpoint before reporting readiness. Transport
failures and HTTP 503 receive bounded startup retries; authentication or policy failures remain closed.
Record the current runtime, model, and network state before maintenance. Verify the exact target with this procedure.
When invoking `scripts/qualify-lifecycle.py`, explicitly export the qualified `SRE_HERMES_URL` from
the prepared service configuration; the probe rejects an unset endpoint before changing application state.

The prepared model readiness budget defaults to 540 seconds and may be configured only within
1-600 seconds using `SRE_MODEL_READY_TIMEOUT`. The agent unit allows 900 seconds for the complete
sequence. The current Ornith model normally needs about 203 seconds to load; a single earlier CUDA
startup failure and automatic service retry are retained as an unresolved observation. Use the
existing root model service to manage its lifecycle, not a competing Docker restart policy.

## Safe WAN isolation

Before installing any temporary filter:

1. Capture service/container readiness and the current boot ID. Check the existing model has no active
   request. Confirm this exercise's application/agent identities and retain private cache inventories.
2. Verify a fresh, host-key-pinned SSH login over the direct LAN using independent credentials. Do not
   rely on a Brev tunnel, an existing SSH session, a password prompt or an unverified host key.
3. Retain the baseline firewall rules privately. Validate the actual uplinks, directly connected
   recovery client and local DHCP server. Test an external connection before isolation.
4. Install the reviewed `scripts/qualification-network-guard.sh` root-owned at
   `/usr/local/libexec/sre-offline-qualification`. Its dedicated `/etc/sre-offline-qualification.env`
   must be root-owned mode 0600, with exact `SRE_QUAL_CLIENT`, `SRE_QUAL_UPLINKS` and `SRE_QUAL_DHCP`.
5. Run the installed guard's `check` operation while networking works. It verifies the live topology
   and records the exact root config fingerprint. Install the three units from `deploy/systemd/`:
   `sre-offline-qualification.service` runs before `network-pre.target` and explicitly requires the
   early rollback timer. The timer has `OnActiveSec=12min`; its service invokes the guard's `off`
   operation. Validate the units. Arm and inspect the timer **before** applying the filter. The boot
   `on` operation checks the recorded fingerprint without requiring DHCP addresses/routes to exist.

The guard requires nftables and owns one `inet SREQUALOFFLINE` table. Its independent filter hook runs
at postrouting priority 200, after final routing/NAT, and drops IPv4/IPv6 packets leaving the recorded
physical uplinks. Earlier ACCEPT rules in Docker/overlay filter chains do not bypass this separate
hook. Exact IPv4 recovery-client SSH replies and local DHCP address acquisition are excepted. Local
service DNAT follows its final local interface; no broad private-address exception is added. Internal
loopback, pod and sandbox networking remains available. There is no DNS or hosted-inference exception.
Rules are checked and loaded as one transaction. Removal deletes only the owned table and can also
clean this exercise's preceding owned iptables chains, preserving unrelated rules.
The automatic rollback also disables these temporary boot/timer units. Prove manual restoration and
a fresh SSH login before repeating the exercise with a reboot.

The earlier iptables implementation failed its isolation assertion after a physical reboot, despite
being installed before NetworkManager. Runtime startup can insert earlier forwarding ACCEPT rules.
This motivated an independent late hook; source review and syntax validation are not substitutes for
proving host and model-container denial after the new boot sequence.

[Netfilter base chains, hook ordering and verdict semantics](https://wiki.nftables.org/wiki-nftables/index.php/Configuring_chains)

## Evidence required

With the filter active, verify the previously reachable external destination is denied and inspect
the active IPv4/IPv6 rules. Record local networking exceptions explicitly; this is WAN isolation,
not physical disconnection of the LAN.

Restart the prepared model/application/agent/controller without downloads, then complete the real
guided incident and retain original page plus authenticated database verification. Start model and
cluster recovery together so independent cold-start work can overlap. Kubernetes Ready/rollout state
can briefly retain pre-restart observations; require the actual original page and authenticated DB
baseline before preparing a timed incident. NGINX may otherwise be in backoff after an early DNS
failure. Probe DNS from the wiki/proxy, which have the required policy; the database intentionally
has no DNS egress and is not a positive control for that boundary.

Check external TCP denial from both host and model container after runtime startup and after repair;
a host-only probe does not establish container egress isolation. Next, re-arm the
rollback timer, physically reboot, prove a changed boot ID and filter installed at startup, and repeat
the same local turn. Keep the monitor and presenter usable from the Spark's attached console. Collect
actual GPU/model counters. Restore WAN access and verify fresh Brev/LAN authentication and pre-existing
service health. Do not claim the milestone until all these observations exist.
