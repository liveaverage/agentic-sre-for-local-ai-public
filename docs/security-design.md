# Security and trust boundaries

## Separate services

| Listener | Authority and permitted exposure |
| --- | --- |
| 8088 guest | Dedicated managed HTTPS guest hostname. One-use invitation admits a pending session. Activation and every action remain server-authorized. |
| 8089 presenter | Separate gateway-authenticated Secure Link plus the independent presenter credential and CSRF validation. Independent HTTP loopback sign-in supports offline use even when the guest service uses HTTPS. |
| 8091 monitor | Loopback only. Contains live invitations, display aliases and sanitized event summaries. Never publish it to the guest hostname. |
| 8090 tools | Loopback only by default. Private HTTPS proxy admits only the inspected OpenShell source network. Broker independently verifies the managed MCP bearer. |
| Model and Hermes | Private local endpoints. No hosted fallback. Never expose them to guests. |
| Application | Per-scenario internal network. Only the proxy is reachable on loopback. PostgreSQL and Wiki.js have no published ports or WAN egress. |

The optional exact private tool bind is for an explicitly inspected topology. The documented managed
MCP deployment uses a separate HTTPS reverse proxy and preserves the broker's loopback bind.

Remote monitor review uses `/monitor/` on the management service, behind both gateway SSO and the
presenter session. Every mounted dashboard/API/QR/preview request checks that session; signing out
revokes subsequent reads. The raw 8091 listener remains loopback-only, and the guest service has no
monitor route. The remote application thumbnail fetches only the registered scenario's loopback
portal page/static resources with GET, a size/time bound, no upstream credentials/cookies, and no
redirect following. Its HTML scripts/event handlers are removed and its iframe disallows scripts.
It is a read-only rendering of current application HTML/status, not another application control surface.

Initially, both browser hostnames use Brev Secure Links with SSO and explicit user grants. The
participant application still requires a one-use invitation and presenter activation. Only the
owner was granted remote access during initial setup. Management retains SSO when a separate
event-day decision removes participant SSO.

`SRE_BREV_BIND` adds only guest/presenter listeners on the exact CGNAT IPv4 assigned to Brev's `wt0`.
It rejects wildcard, loopback, LAN and Internet bind values. An absent/mismatched overlay address
leaves those listeners unbound while preserving independent loopback operation. HTTP proxy headers
remain untrusted and never grant application roles. No equivalent bind exists for private services.

## Admission and change authority

Invitations contain 256 random bits and expire after 90 seconds unless claimed. They appear in URL
fragments, which do not enter HTTP access logs. The phone keeps an unclaimed key in tab-scoped
session storage until its server-reported expiry (at most five minutes locally), then removes the
fragment only after that copy succeeds. If storage is blocked, the fragment remains until claim.
Successful claim, an expired/claimed response or session end clears the saved key. Server expiry,
atomic single use and presenter activation are authoritative; tab storage never extends admission.
The read-only invitation check uses a bounded POST body, never a URL query, and reveals no key,
participant or queue data. During a static rolling update, an older controller can omit this optional
precheck; explicit Join retains exactly the same authoritative validation.
An SSO redirect before the phone application loads can lose the URL fragment. While participant
SSO is enabled, sign in first and rescan a current QR in the same browser if necessary. Do not put
the capability in a query string or bypass gateway authentication to work around that handoff.
GET does not redeem an invitation. An atomic SQLite transaction consumes it on explicit Join.
Each claim gets a separate HttpOnly, SameSite Strict session and CSRF token. An invitation grants
queue admission only. Presenter activation, or an explicitly enabled self-service scheduler, grants a short-lived turn in
one scenario generation. Scheduler assignment is atomic, limited to configured ready stations, and
never grants repair approval. Automatic acceptance is paused after controller restart.

No attendee free text enters a model prompt. Aliases accept a limited, normalized display alphabet.
The only public commands are Investigate and Approve. Proposal creation requires prior evidence and
runbook tool calls. A proposal binds one action, participant, job, scenario generation and expiry.
Consumption and mutation admission happen in one transaction. A fixed Python handler chooses all
Docker targets/arguments. The model supplies neither executable commands nor arbitrary paths or URLs.

An accepted proposal must also match the fault evidence recorded by this investigation's actual
inspection tool. A canonical repair name alone is insufficient. A valid-session, correctable input
or evidence mismatch returns bounded `decision: rejected` / `proposal_created: false` tool data,
so the native MCP client can correct its request without treating the broker as unavailable.
These outcomes remain denied in host events and create no approval. Invalid/revoked capabilities,
unavailable tools and actual protocol/backend failures retain the MCP error path. Only a returned,
server-created proposal ID can lead to an explicit attendee approval.

The agent can inspect evidence, read the independent recovery bundle and propose a repair. It cannot
execute a repair or administer admission. NemoClaw/OpenShell must separately enforce filesystem,
process, provider and egress policy. Prompt instructions alone do not supply that boundary.

OpenShell network policy permits only the required local inference and private MCP destinations.
Filesystem policy declares runtime reads and sandbox writes. On the prepared Spark, native logs show a built
Landlock ruleset (14 applied, two skipped paths); its compatibility setting is `best_effort`. That
setting alone is not proof of enforcement on another kernel. Qualify real denial paths and inspect
effective provider grants and actual mounts on each target. Hermes plus the broker enforces named
tool restrictions; the host controller independently enforces approval and fixed repair operations.

## Stop, reset and failure

End/reset advances the generation and revokes active authority and pending approvals first. It then
requests actual Hermes cancellation, waits for a terminal run state and drains the trusted adapter.
A disconnected response stream is insufficient. Ambiguous run submission is reconciled by replaying
the exact durable idempotency key before stopping the returned run. A timeout or unconfirmed stop
blocks reuse. A timed-out Docker mutation leaves a persistent `operation-uncertain` marker.

On the Spark, the trusted adapter uses a namespace-scoped Kubernetes service account. Workload pods
receive no service-account token, Kubernetes credential, Docker socket or host state mount. Restricted
pod admission and default-deny network policies constrain each scenario. Only fixed deployment/config
patches and database scaling are supported; claims are retained. A failed Kubernetes mutation remains
quarantined because a terminated kubectl client cannot prove that an accepted API/exec operation stopped.
Preview forwarding owns a verified loopback listener and is maintained across pod replacements.

After controller restart, all browser authority is revoked. An interrupted job remains blocked until
reconciled. Never delete a marker simply to turn the UI green. Inspect actual processes, containers,
effective configuration, prior agent run state and original-page verification first. A repair interrupted
by a controller crash requires manual reconciliation because a new process cannot prove the old
adapter's outcome solely from its own in-memory task table.

Every scenario transition records its intent before execution. A restart during reset/injection sets
a durable reconciliation requirement even if no agent job existed. Each trusted Docker mutation also
creates an exclusive, durable `operation-inflight` marker before subprocess admission. Only an observed
terminal subprocess result clears it. Timeout, cancellation or process loss retains quarantine. The
console has no shortcut to erase this evidence. Reconcile the actual agent, Docker daemon operations,
processes and configuration on the host before explicitly repairing retained state.

Starting a new generation invalidates prior verification immediately. Application observations carry
their own timestamp and remain separate from agent activity and the approval workflow. Failed
transitions cannot inherit a previous successful recovery claim.

Successful verification requires HTTP 200 with the original procedure identifier and an authenticated
PostgreSQL query returning its record. A liveness endpoint or successful `docker start` is insufficient.
The baseline flow stops for presenter review if verification fails. Advanced combined mode admits
at most three separately approved steps and preserves a failed full-service condition between them.

## Data shown publicly

The monitor shows fixed tool labels, bounded explanations, aliases and real telemetry. Raw logs remain
private. The trusted inspector extracts only selected error codes and effective non-secret values.
The agent's hidden chain of thought, credentials, run nonce and endpoint responses are not broadcast.
Absent telemetry renders as unavailable, never a generated number. A local readiness check does not
attest the effective sandbox policy or prove that traffic cannot leave the physical host.

## Deployment acceptance

Keep network/agent ingress closed until actual target qualification. In particular, verify the
effective OpenShell policy and provider attachments, model/tool identities, deny paths, cancellation,
unredacted-log isolation, external connection denial, DNS/IP pins and certificate trust. Disable
unnecessary telemetry and downloads after provisioning. Use Restricted policy, not Personal/Open.
Test remote TLS, origin/Host forwarding and presenter SSO from outside the mesh before event use.
The guest experience is connected. The offline local walkthrough is a separate operating mode.

This is a constrained demonstration deployment, not a production SRE automation service. Docker
daemon access makes the trusted host adapter privileged; the model/sandbox must never receive that
socket or the host `.state` directory. Use only fictional records in the shared review build.

## Live experience and self-service

Public tool receipts contain a non-authorizing call identifier, allowlisted tool label, fixed outcome
and selected evidence summaries. They never contain the native run nonce, raw arguments, model
reasoning or raw backend exceptions. MCP schema rejection can emit a generic denial only for a
currently valid run; an unrecognized tool name is not echoed. OpenShell constrains network/files/
processes, while Hermes and the broker enforce tool and operation scope. The topology labels
OpenShell configuration explicitly; it does not fabricate an OpenShell per-request decision stream.

A completed participant can read only an immutable, five-minute receipt of their own successful
turn. Command endpoints and live guest state reject the ended session. A station reset cannot grant
that session access to the next generation. Presenter stop/mode change and controller restart revoke
completion receipts as well. A failed/reset turn gets no successful completion receipt.

Self-service never resets `blocked` or `needs_review` stations automatically. It uses the same durable
transition, cancellation, mutation-marker and original-page verification paths as presenter controls.
Free-form questions are not accepted by the first-version UI or forwarded to the local model.
