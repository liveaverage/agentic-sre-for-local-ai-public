# Presenter runbook

## Before opening the booth

Check the [Spark setup and prerequisites](../deploy/launchable/README.md) first. Lightning is the
default backend. Verify a real repair in your environment before admitting guests. Historical
Ornith offline/reboot results do not qualify the replacement. A changed checkpoint or an exited sandbox requires fresh qualification. Initial SSO
routes and remote presenter recovery pass; an actual phone scan outside the mesh remains an event gate.

1. Start the prepared model, OpenShell/Hermes and controller. Verify the exact private runtime identity,
   three-tool scope, genuine diagnosis and original-page recovery on the Spark.
2. For remote access, use the management **Brev Connect Secure Link** for the presenter console and
   its `/monitor/` subpath for the booth display. Use the separate participant Secure Link for phones.
   Both links initially require SSO. The loopback ports 8089/8091 are for a local keyboard and monitor;
   do not publish them through another tunnel, ingress controller or public port mapping.
   Keep credentials off the monitor.
3. For self-service, select **Start self-service** (or **Resume auto-acceptance**). The controller
   prepares one distinct incident per configured station. The animated map shows the portal, proxy,
   application, database, local agent, OpenShell policy and scoped broker. The actual site is secondary.
4. Confirm that the displayed QR uses the real guest HTTPS hostname, not localhost. Test using a phone
   outside the mesh. The presenter hostname must require gateway authentication and local sign-in.
5. Check actual GPU and model counters. An unavailable value is a failed readiness item for the Spark
   demonstration, not a reason to enter a substitute metric. Keep one model investigation slot for
   the qualified three-incident profile; three application slots do not require three model replicas.

## A normal turn

- A guest scans the current QR and explicitly joins with an alias. In self-service mode, a ready
  station is assigned automatically; a pending queue is used when no station is ready. Manual mode
  retains the presenter Activate control.
- While the participant Secure Link requires SSO, complete sign-in and, if the phone says an
  invitation is required, scan a fresh monitor QR again in the same browser. Sign-in can lose the
  fragment before the app loads. Unclaimed invitations survive refresh after the app has received
  them; claimed/expired invitations require a fresh QR. The phone explains those states rather
  than leaving a disabled Join form. Opening the bare participant hostname does not grant admission.
- Start with the premise: the internal wiki is down, a specialist is unavailable, and the participant
  will direct a local agent without sending service evidence to a hosted model. The join screen
  explains Investigate → Review and approve → Verify before requesting an alias.
- They tap Investigate, review the specific proposed repair, then Approve. The monitor tracks evidence
  and approved tool activity. The verification condition is the original procedure plus authenticated DB access.
- On success, control ends immediately and the phone can read a five-minute immutable completion
  receipt, including the sanitized recovered document, its own tool transcript and **Explain this recovery**.
  The explanation uses only that incident’s recorded events; it never reopens agent control. The
  document is a captured read-only copy, not a live application session or a pixel screenshot.
  Self-service holds the verified outcome for eight seconds, then drains prior work, restores
  a verified baseline and reintroduces that station’s fault before assigning another person. A failed
  or uncertain station remains for presenter review. Stop/mode change/restart also revoke receipts.
- At 90 seconds, assist the attendee. If the agent or verification fails, acknowledge presenter review
  and explain what remains unresolved. Do not claim the repair succeeded or reuse a recording as live work.

## Controls

- **Start / Resume auto-acceptance:** open admission, prepare configured stations and assign waiting
  people to free stations in arrival order. Three station slots share one model investigation slot
  on the qualified Spark profile. This does not approve a repair.
- **Pause auto-acceptance:** preserve current turns and the join queue, but stop assigning new turns
  and scheduling further automatic resets. An already-started reset drains normally.
- **Pause admission:** stop new invitation claims and automatic assignment. Existing turns continue.
- **Guided conversation:** Investigate opens a live evidence/tool transcript; Explain gives a bounded
  explanation of observed findings; Approve authorizes only the displayed repair. Typed questions
  are a later feature, not an enabled chat surface in this version.
- **Auto-follow / station cards:** the monitor follows recent events; selecting a station pins
  it until Auto-follow is resumed. Click a component icon (or focus it and press Enter/Space) to
  pin that station and open its current evidence in Details. Inspection pulses follow completed
  observations; the approved-repair path points at the fixed operation's actual target tier.
  Model paths keep moving only while the selected investigation is running and fresh counters show
  generated output. Reconnecting/stale/idle states stop sustained motion. This is an activity map,
  not packet capture or a live OpenShell decision audit.
- **Active OpenShell policy:** click **OpenShell** in the topology or **Details → OpenShell policy**.
  Inspect the gateway's effective policy, revision, retrieval time, destination/file/process summary
  and sanitized YAML. **Refresh policy** reads again, with a five-second coalescing cache. This is
  the one shared agent sandbox's actual policy for all incident cards, including provider-composed
  rules. Credential-bearing fields are withheld; failure shows unavailable instead of a stale active
  result. Remote use requires management SSO plus presenter sign-in. It is read-only and does not
  stream native allow/deny audits. See [the exact runtime architecture](runtime-architecture.md).
- **Topology zoom:** use **App stack**, **Agent & policy**, **+ / −** and **Fit**. Drag the
  background to pan. Component Details includes **Focus this component**; keyboard + / − / 0
  also zoom and fit. Only new live events trigger brief path motion; ready states stay still.
- **Station session limits:** the previous default was a fixed three-minute turn, not an inactivity
  timer. The defaults now include a **120-second participant idle limit** and the existing **180-second
  maximum turn**. Change them in the presenter console; saved settings persist across restart and
  apply only when a new turn activates. Maximum turn accepts 60–600 seconds; idle accepts 30–300
  seconds and cannot exceed the maximum turn. Polling/refresh does not renew either clock.
  Investigate, Explain and Approve count as interaction. Idle time pauses while queued for local AI,
  investigating or applying a repair, then restarts when the proposal is ready. The absolute turn
  limit continues throughout. A draft stays private until the native agent finishes and model checks
  pass. The immutable approval is sealed then, with a fresh 90-second expiry. The phone shows the
  shorter of that review window and the remaining turn limit; it never extends the maximum turn.
  The actionable repair card appears above the activity feed with a green primary button.
  **Explain these findings** is optional; it is never a prerequisite to approval.
  While the agent is busy, the phone explicitly says no action is needed. An ended-session message
  distinguishes inactivity, maximum turn, approval expiry, presenter reset/restart, investigation
  failure and failed verification. It grants no renewed access to the agent or incident.
  Expiry revokes the turn, drains prior work and permits normal self-service recycling.
- **Live TPS / Best:** both use the model server's real generation counters, aggregated across
  attendees. Best is the highest measured interval rate for the current model series since controller
  start; it survives idle periods, temporary metric outages and page refreshes. It starts blank and
  resets on an observed counter reset, model/metric-series change or controller restart. It is not a
  per-attendee benchmark. Hover the metric for its scope.


- **Database address:** restore baseline, recreate Wiki.js with the obsolete database hostname.
- **Proxy destination:** restore baseline, make NGINX use port 3001 instead of 3000.
- **Database unavailable:** restore baseline, stop PostgreSQL and replace Wiki.js to require a fresh
  database connection. Data volumes are retained; the approved repair starts PostgreSQL and waits
  for the dependent Wiki.js process to recover.
- **Restore healthy baseline:** revoke active authority, drain prior work, restore and verify.
- **End active session:** revoke authority and drain work without assuming the application is healthy.
- **Remove:** remove one waiting participant or end their active turn.
- **Clear all:** confirm removal of every waiting participant. Ordinary reset preserves the queue.
- **Stop booth:** confirm pause of admission and revocation of all queued/active guests.

A blocked scenario requires reconciliation. Read the private error in your console. Confirm the
native agent run is terminal, no application operation is active/uncertain, and the exact service state
is understood before recovery. Preserve data and evidence. No fault or repair handler deletes volumes.

## Planned restart or shutdown

Keep `.state/service.env` bound to the actual qualified sandbox and native API endpoint. Install the
controller, prepared-agent and graceful-shutdown services only after qualifying that profile. During
controlled host shutdown the system hook revokes/drains the controller before stopping the native
sandbox and recovery unit. Do not stop the recovery unit first: its process cleanup can remove the
gateway needed for native stop. See [the full procedure](offline-qualification.md).

Startup always keeps admission closed. A native API readiness check confirms connectivity and tool
inventory, not a completed incident; run a real guided repair before opening admission. An OpenShell
terminal Error requires diagnosis and a supported replacement, preserving the failed record. Do not
force a Docker restart. Controlled reboot and abrupt power loss are separate failure modes.

Allow several minutes for prepared startup and native recovery. Root `sre-lightning-model.service`
owns the current Nemotron 3.5 Lightning model. The model banner must report LOCAL MODEL · READY
and the expected Lightning identity. Model loss or a mismatch is a readiness failure. Historical
Ornith CUDA/device-start failures and retries remain in validation. Do not open admission from a
running-container label. This host's NetBird/Tailscale coexistence ordering also requires fresh Brev
access verification after network maintenance.

Changing from one to three scenarios requires a controller restart with `SRE_LANES=3` and
`SRE_ENABLE_ADVANCED=1`. Diagnoses remain serialized unless `SRE_AGENT_CONCURRENCY=3` is also set.
That parallel inference profile remains unqualified on Lightning: the historical 16 November Ornith test encountered an
FP8/CUBLAS serving-engine failure. Keep Lightning at one diagnosis slot for booth operation;
restore all three profile values to `1`, `0`
and `1` respectively when returning to the single-station profile, after ending all turns. History is retained,
old guest authority is revoked and application verification must be refreshed. Disabled scenarios are
not addressable through the presenter API. If one retains blocked work, switching modes still fails
closed; re-enable that profile for host-side reconciliation rather than deleting its state.

A three-station profile has separate NGINX/Wiki.js/PostgreSQL namespaces, credentials and data claims,
sharing one local model and guarded agent runtime. In self-service mode the monitor shows one shared
one-use QR; assignment chooses the next ready station. In manual mode a selected station retains its
own QR and individual Activate control. Each participant controls only their assigned station.

Ready incidents are shuffled before assigning unbound participants, so light traffic does not always
start with Database connection. Queue order stays oldest first among eligible participants; occupied,
unprepared and quarantined incidents are excluded. A scenario-specific invitation keeps its target.

On the phone, a validated repair opens a floating approval dialog over a dimmed, blurred background.
The X, Escape or an outside tap dismisses it without approving. **Review proposed repair** remains in
the agent activity and next-action card while that exact proposal is valid. Closing/reopening does
not extend its expiry or grant additional authority. The dialog closes when approval is accepted,
the proposal expires or the turn ends. Only **Approve this repair** submits the scoped approval.

**Explain this recovery** names the recorded MCP tools and describes broker checks, immutable
proposal, single-use approval, trusted adapter and original-page/database verification. Verified
native runs additionally identify the model/Hermes interaction and explain the OpenShell sandbox's
configured runtime restrictions. Those explanations do not claim a per-call OpenShell audit stream;
the presenter monitor remains the place to inspect the current effective policy.
Model/GPU counters are aggregate. The selected station shows its own events and owner.

The three-active-station / one-investigation-slot profile subsequently passed six rolling real
repairs on 16 November, with automatic assignment and successful-turn recycling. It is the recommended
three-attendee profile. Three concurrent native investigations remain separately unqualified.

## WAN failure or intentional offline walkthrough

Select **Local demonstration**, confirm the change, and wait for prior work to drain. Guest admission
stays paused. Prepare the selected fault. Use Investigate and Approve from the private console with
the local keyboard/mouse. The display switches intentionally to Local demonstration. The real local
model, application and metrics must remain in use.

Returning to remote mode also ends active authority. Recheck the actual guest route, then explicitly
resume admission. The app does not silently reopen it after a mode change.

## Qualification sequence

1. Single scenario, database address, full local inference and verified recovery.
2. Deny/replay/ownership, unknown stop, and reset while an operation is active.
3. Prepared stack restart without WAN, then physical Spark reboot without WAN and a complete local turn.
4. Independent proxy-port and stopped-DB scenarios with the same evidence standard.
5. One/two/three-session latency, memory headroom and isolation, using the shared model queue.
6. Combined faults last, with a fresh approval after every diagnosis and a hard three-step ceiling.

Record p50/p95 activation-to-verification, model time/usage and peak memory under realistic traffic.
The 60-second target is not a claim until measured. A second Spark remains an option after measurements.

Initial measurements support one active scenario as the default. Two queued diagnoses completed at
22.4 / 49.6 seconds; three at 19.7 / 64.7 / 83.4 seconds. Combined recovery took 68.6 seconds and required
three approvals. These timings start at Investigate and exclude preparation and human approval delay.
Alternate-fault preparation was slower than the primary database-address flow. Use those variations
for longer discussions, and keep the retained preparation/readiness failures visible in technical review.

## Icon-led monitor

The default screen uses component pictograms, short labels and shape-coded status: a checkmark
for an observed healthy/completed result, a warning mark for a fault/denial and a pulse for active
work. The four-step strip shows Inspect, Diagnose, Approve and Recover. Per-component accessible
titles retain the technical names and observations. Open **Details** for the scoped transcript,
per-tier findings, proposed repair, actual application and policy explanation. The simplified view
does not change admission, approval, model or sandbox policy.
