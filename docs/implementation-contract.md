# Agentic SRE for Local AI: implementation contract

Accepted design, 12 November 2026. Scope: a full first draft, with evidence separated from qualification.

## Scenario and delivery order

A field facility cannot retrieve its network equipment maintenance procedure after a deployment left
Wiki.js using an obsolete PostgreSQL hostname. Data is fictional; the application failure and repair
must be real. NGINX fronts Wiki.js and PostgreSQL. Bootstrap seeds procedures, inventory, changes and
runbooks; recovery knowledge also exists outside the failed wiki.

1. Validate one complete database-host incident, authority controls and live offline fallback.
2. Add independently selectable incorrect-proxy-port and stopped-database incidents.
3. Qualify three isolated application/agent scenarios sharing one private local model service.
4. Add combined faults last, with at most three separately approved repairs.

Normal turns target 60 seconds from activation to verified recovery. Prompt the presenter at 90 seconds.
These are targets, not measurements. The initial mode stops for presenter review on failed verification.

## Deployment

13 November implementation decision: use MicroK8s on the Spark, with each application stack in its
own namespace. Keep the Compose adapter for a portable Mac review. The model is shared; Kubernetes
credentials remain in the trusted host controller, outside the agent. OpenShell retains its supported
managed sandbox runtime independently of the application cluster.

- One DGX Spark physically at the booth, enrolled in Brev; local inference through Hermes in NemoClaw/OpenShell.
- Bash-first bootstrap; check Python on the target before using Python helpers.
- Shared versioned deployment artifacts for local setup and a private VM-mode Brev Launchable.
- Run saved Launchables on enrolled Sparks with a current CLI's `brev launch <id> --local --approve`;
  cloud launch is separate and unqualified. Local VM mode requires the installer's explicit SSO-route setup.
- Pin actual runtime/model/image versions after compatibility checks. Model, agent, control and admission
  must remain operational when the wiki stack is broken.

## Admission and authorization

- The dedicated guest hostname bypasses gateway identity but the application authenticates its sessions.
- A cryptographically random, single-use QR invitation creates one pending queue entry at explicit Join.
  GET/link preview does not consume it. Names are display labels, not identity credentials.
- Presenter activation grants one controller per scenario. Every action rechecks server-owned authority.
- General admission honors a bounded browser hint containing only completed incident IDs. Returning
  browsers wait for an untried incident, even if a completed one is free. A new cycle begins after all
  configured incidents have been completed. Explicit presenter invitations retain their target. This
  preference cannot grant access or bypass one-use invitations, capacity, quarantine or repair approval.
- Only successful, verified recovery receipts update browser history. Keep it origin-local for at most
  24 hours; store no names, invitation keys, session cookies, logs or evidence in that history.
- No general attendee chat or shell. Read-only diagnostics are automatic; mutation requires an immutable
  proposal bound to the participant, scenario generation, run, operation, target and expiry.
- Keep draft proposals private until native investigation completion and served-model validation. Seal
  the immutable approval then; start its review expiry at publication, not while the agent is finishing.
  The phone must show the server-authoritative next action and effective remaining review time.
- Consume each approval once. Deny replay, foreign ownership, expired sessions and stale generations.
- Public projections contain concise evidence summaries and approved operation labels, never raw logs,
  secrets, hidden model reasoning, backend credentials or internal management endpoints.
- Capture the healthy SOP after baseline verification, before fault injection. Serve that sanitized
  snapshot only to the current incident owner; use the same document wrapper for the verified recovery
  preview. No live application control is exposed through either preview. Missing capture is explicit.

## Ending, reset and administration

- End/reset first revokes active guest access and approvals, then disconnects their presentation channels.
- Stop and verify prior agent/adapter work before restoring baseline or injecting another incident.
  Timeout or ambiguous execution leaves the scenario blocked, not Ready.
- Ordinary reset preserves the pending queue. Presenter can remove individuals or clear all with confirmation.
- Remote admin uses a separate Brev-authenticated Secure Link. The admin application independently
  enforces presenter authorization; no admin routes exist on the public application listener.
- Independent local presenter sign-in supports an explicit Local demonstration mode without Brev/SSO.

## Interface and offline behavior

The UI uses system fonts and project icons. Public monitor sections: admission QR/
queue, real model/GPU metrics, evidence/actions, healthy reference and current site preview. Phone:
Investigate, proposal, Approve, automatic verification and Session ended. Private console: admit,
faults, reset, participant removal, stop admission, local mode and qualification status.

After initial provisioning/downloads, the prepared system must support a live keyboard/mouse walkthrough
with WAN disabled, including service restart and Spark reboot. Bundle assets, weights and images;
disable hosted tools/fallbacks and external telemetry. Local mode pauses guest admission, reconciles
active work, and keeps the actual agent and application. A recording is not the live fallback.

## Required evidence

API tests prove one-use admission, ownership, role/CSRF controls, approval replay rejection, reset races,
restart revocation and truthful unresolved states. Real-stack tests prove healthy page identity/content,
each supported fault, targeted repair and retained data. Integration checks prove actual Hermes tool
use, configured local provider, denied out-of-scope operations, cancellation and offline startup.
Measure one/two/three-session timing and memory before enabling concurrency. Never infer readiness
from a configuration, successful command exit, installed package, or a green liveness endpoint alone.
