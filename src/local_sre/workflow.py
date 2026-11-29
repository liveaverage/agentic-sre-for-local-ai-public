import asyncio
import json
from random import shuffle

from fastapi import HTTPException

from .security import denied, digest, now, token
from .observability import inspection_summary, explain_inspection
from .recovery import scenario, recovery_steps, STATION_FAULTS
from .sessions import expired, expiry_reason, approval_ready

REPAIRS = {
    "restore_database_address": "Restore the wiki database address and recreate only Wiki.js; refresh proxy DNS.",
    "restore_proxy_port": "Restore the proxy application port, validate the configuration and reload NGINX.",
    "start_database": "Start the existing PostgreSQL service and verify its readiness without deleting data.",
}
FAULTS = {"database_address", "proxy_port", "database_stopped"}


class ToolInputRejected(HTTPException):
    MESSAGES = {
        'invalid_arguments': 'Fields must match the advertised tool schema.',
        'invalid_repair': 'The action must use a supported repair identifier.',
        'invalid_rationale': 'The rationale must be a concise sentence of 10 to 600 characters.',
        'unsafe_rationale': 'The rationale must omit URLs, credentials and operational identifiers.',
        'evidence_required': 'Service inspection and local recovery knowledge are required before a proposal.',
        'proposal_exists': 'An immutable proposal already exists for this run.',
        'evidence_mismatch': 'The requested repair does not match the inspected service evidence.',
    }

    def __init__(self, reason, supported_actions=(), expected_fields=('run_nonce', 'action', 'rationale')):
        # Only fixed catalog/schema values are exposed, never raw arguments or backend errors.
        self.reason = reason
        self.supported_actions = tuple(action for action in supported_actions if action in REPAIRS)
        self.expected_fields = tuple(field for field in expected_fields
                                     if field in ['run_nonce', 'action', 'rationale'])
        super().__init__(409, self.MESSAGES[reason])

    def decision(self):
        return {'decision': 'rejected', 'proposal_created': False, 'reason_code': self.reason,
                'message': self.detail, 'supported_actions': self.supported_actions,
                'expected_fields': self.expected_fields}


class ProposalEvidenceMismatch(ToolInputRejected):
    def __init__(self, supported_actions):
        super().__init__('evidence_mismatch', supported_actions)


def evidence_actions(snapshot):
    """Grant repair candidates from actual observations, never the injected scenario label."""
    actions = []
    host, port = snapshot.get('wiki_db_host'), snapshot.get('proxy_upstream_port')
    if isinstance(host, str) and host.strip() and host not in ['db', 'application-not-running']:
        actions.append('restore_database_address')
    if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535 and port != 3000:
        actions.append('restore_proxy_port')
    if snapshot.get('db_ready') is False:
        actions.append('start_database')
    return actions


class Workflow:
    def __init__(self, controller):
        self.c = controller
        self.reset_tasks = {}

    def session_limits(self, turn_seconds, idle_seconds):
        if not 60 <= turn_seconds <= 600 or not 30 <= idle_seconds <= min(300, turn_seconds):
            denied('Use 1–10 minutes per turn and 30–300 idle seconds, no longer than the turn.', 422)
        with self.c.store.transaction() as state:
            state['session_limits'] = {'turn_seconds': turn_seconds, 'idle_seconds': idle_seconds}
            self.c.audit(state, 'session_limits_updated')
        return {**state['session_limits'], 'scope': 'Newly activated turns only.'}

    def _clock(self, state, participant):
        limits, at = state['session_limits'], now()
        participant.update(expires=at+limits['turn_seconds'], idle_timeout=limits['idle_seconds'], idle_since=at)

    def lane(self, lane_id):
        if lane_id not in self.c.configured_lanes:
            raise HTTPException(404, "Unknown scenario.")
        lane = self.c.store.read()["lanes"].get(lane_id)
        if not lane:
            raise HTTPException(404, "Unknown scenario.")
        return lane

    def check_job(self, job_id):
        state = self.c.store.read()
        job = state["jobs"].get(job_id)
        if not job:
            denied("Unknown agent run.", 403)
        lane = state["lanes"][job["lane"]]
        participant = state["participants"].get(job["participant"])
        if (
            job["status"] not in ["running", "repairing"]
            or lane["job"] != job_id
            or lane["generation"] != job["generation"]
            or not participant
            or participant["status"] != "active"
            or participant["expires"] <= now()
            or lane["active"] != participant["id"]
        ):
            denied("Agent run has been revoked.", 409)
        return job

    def activate(self, participant_id):
        with self.c.store.transaction() as state:
            p = state["participants"].get(participant_id)
            if not p or p["status"] != "pending" or p["expires"] <= now():
                denied("Queue entry is unavailable.", 409)
            if p['lane'] is None:
                available = [lane for lane in self.available_lanes(state) if self.matches_history(p, lane)]
                if not available:
                    denied('No prepared station is available.', 409)
                p['lane'] = available[0]['id']
            lane = state["lanes"][p["lane"]]
            if lane["active"] or lane["status"] != "incident_ready":
                denied("Prepare an incident and finish the current turn first.", 409)
            p.update(status="active", generation=lane["generation"])
            self._clock(state, p)
            lane.update(active=p["id"], started_at=now(), finished_at=None)
            self.c.event(state, p["lane"], "participant", f"{p['name']} is investigating the incident.")
        return {"status": "active"}

    def join(self, key, name, completed_scenarios=()):
        raw, result = self.c.join(key, name, completed_scenarios)
        self.fill_slots()
        return raw, self.c.guest_view(self.c.guest(raw))

    def automatic_admission(self, enabled):
        with self.c.store.transaction() as state:
            if state['mode'] != 'remote':
                denied('Select remote participation before enabling self-service.', 409)
            if enabled and (self.c.runtime is None or self.c.agent is None):
                denied('Connect the application runtime and local agent first.', 409)
            if not state['self_service']:
                for invitation in state['invitations'].values():
                    invitation['used'] = True
            state['self_service'] = True
            state['auto_accept'] = enabled
            if enabled:
                state['admission_open'] = True
            self.c.audit(state, 'auto_accept_resumed' if enabled else 'auto_accept_paused')
        self.service_slots()
        return self.c.display(True)

    def available_lanes(self, state):
        available = [state['lanes'][lane_id] for lane_id in self.c.configured_lanes
                     if not state['lanes'][lane_id]['active']
                     and state['lanes'][lane_id]['status'] == 'incident_ready'
                     and not state['lanes'][lane_id].get('reconciliation_required')]
        # Variety only; invitation/session entropy and authority use the security module.
        shuffle(available)
        return available

    @staticmethod
    def matches_history(participant, lane):
        # Explicit presenter invitations keep their target. General admission waits
        # for an untried incident; a client hint never changes an existing owner.
        return (participant['lane'] is not None
                or scenario(lane['faults'])['id'] not in participant.get('completed_scenarios', []))

    def fill_slots(self):
        # One transaction chooses owners for all available stations. Requests cannot double-book.
        with self.c.store.transaction() as state:
            if not (state['auto_accept'] and state['admission_open'] and state['mode'] == 'remote'):
                return
            waiting = sorted((p for p in state['participants'].values() if p['status'] == 'pending'
                              and p['expires'] > now()), key=lambda p: p['joined_at'])
            for lane in self.available_lanes(state):
                lane_id = lane['id']
                p = next((p for p in waiting if p['lane'] in [None, lane_id] and self.matches_history(p, lane)), None)
                if p is None:
                    continue
                waiting.remove(p)
                p.update(lane=lane_id, status='active', generation=lane['generation'])
                self._clock(state, p)
                lane.update(active=p['id'], started_at=now(), finished_at=None)
                self.c.event(state, lane_id, 'participant', f"{p['name']} has the controls. A local investigation is ready.")

    def service_slots(self):
        if getattr(self.c, 'closing', False):
            return
        self.fill_slots()
        state = self.c.store.read()
        if not (state['auto_accept'] and state['admission_open'] and state['mode'] == 'remote'):
            return
        for lane_id in self.c.configured_lanes:
            lane = state['lanes'][lane_id]
            if lane['active'] or lane.get('reconciliation_required'):
                continue
            if lane_id in self.reset_tasks and not self.reset_tasks[lane_id].done():
                continue
            eligible = lane['status'] in ['ready', 'unqualified', 'ended'] or (
                lane['status'] == 'resolved' and now()-(lane.get('finished_at') or now()) >= 8)
            # Failed/uncertain scenarios are never silently recycled.
            if eligible:
                self.scenario(lane_id, STATION_FAULTS[lane_id])

    def _revoke(self, state, lane_id, reason, reason_code='presenter_reset'):
        lane = state["lanes"][lane_id]
        lane["generation"] += 1
        if lane["active"]:
            state["participants"][lane["active"]].update(status='ended', end_reason=reason_code, ended_at=now())
        lane["active"] = None
        for p in state["proposals"].values():
            if p["lane"] == lane_id and p["status"] in ['draft', 'pending']:
                p["status"] = "revoked"
        for invitation in state["invitations"].values():
            if invitation["lane"] == lane_id:
                invitation["used"] = True
        self.c.event(state, lane_id, "revoked", reason)
        return lane["job"]

    def scenario(self, lane_id, faults):
        self.lane(lane_id)
        if len(faults) > 3 or len(set(faults)) != len(faults) or not set(faults) <= FAULTS:
            denied("Unsupported fault selection.", 422)
        if len(faults) > 1 and not self.c.settings.enable_advanced:
            denied("Combined faults require the advanced qualification profile.", 409)
        return self._transition(lane_id, faults)

    def end(self, lane_id, *, reason_code='presenter_reset'):
        self.lane(lane_id)
        return self._transition(lane_id, None, reason_code=reason_code)

    def _transition(self, lane_id, faults, *, reason_code='presenter_reset'):
        if lane_id in self.reset_tasks and not self.reset_tasks[lane_id].done():
            denied("Scenario transition already in progress.", 409)
        with self.c.store.transaction() as state:
            if state["lanes"][lane_id].get("reconciliation_required"):
                denied(
                    "An interrupted scenario operation requires host-side reconciliation before reuse.", 409
                )
            old_job = self._revoke(
                state, lane_id, "Participant access ended. Waiting for prior work to stop.", reason_code
            )
            lane = state["lanes"][lane_id]
            lane.update(
                status="stopping",
                proposal=None,
                started_at=None,
                finished_at=None,
                verification=None,
                application_observation=None,
                inspection=None,
                healthy_snapshot=None,
                transition_inflight=True,
            )
            generation = lane["generation"]
            self.c.audit(state, "scenario_transition", lane_id)
        if old_job and old_job in self.c.cancel_events:
            self.c.cancel_events[old_job].set()
        self.reset_tasks[lane_id] = asyncio.create_task(self._reset(lane_id, faults, generation, old_job))
        return {"status": "stopping", "generation": generation}

    async def _reset(self, lane_id, faults, generation, old_job):
        try:
            if self.c.runtime is None:
                raise RuntimeError("Application runtime is not connected.")
            if old_job:
                job = self.c.store.read()["jobs"].get(old_job)
                if job and job["status"] in ["running", "repairing", "unknown"]:
                    if self.c.agent is None or not await self.c.agent.stop(job):
                        raise RuntimeError("Agent termination is unconfirmed; scenario remains blocked.")
                task = self.c.tasks.get(old_job)
                if task:
                    await asyncio.wait_for(asyncio.shield(task), self.c.settings.drain_timeout)
                elif job and job["status"] not in ["completed", "cancelled", "failed"]:
                    raise RuntimeError("Interrupted adapter work requires operator reconciliation.")
            async with self.c.gates[lane_id]:
                if hasattr(self.c.runtime, "safe_to_reset") and not self.c.runtime.safe_to_reset(lane_id):
                    raise RuntimeError(
                        "An application operation has an uncertain outcome. Reconciliation required."
                    )
                if faults is None:
                    with self.c.store.transaction() as state:
                        state["lanes"][lane_id].update(status="ended", job=None, transition_inflight=False)
                        self.c.event(
                            state, lane_id, "ended", "Session ended. Presenter controls the next scenario."
                        )
                    return
                with self.c.store.transaction() as state:
                    if state["lanes"][lane_id]["generation"] != generation:
                        return
                    state["lanes"][lane_id]["status"] = "resetting"
                    self.c.event(
                        state, lane_id, "resetting", "Restoring the known application configuration."
                    )
                await self.c.runtime.reset(lane_id)
                baseline = await self.c.runtime.verify(lane_id)
                if not baseline.get("ok"):
                    raise RuntimeError("The healthy application baseline did not verify.")
                healthy_snapshot = None
                if hasattr(self.c.runtime, 'capture_page'):
                    try:
                        healthy_snapshot = await self.c.runtime.capture_page(lane_id)
                    except Exception:
                        # A missing cosmetic reference must not become a false live
                        # preview or bypass the real baseline/fault verification.
                        with self.c.store.transaction() as state:
                            self.c.audit(state, 'healthy_reference_unavailable', lane_id)
                if faults:
                    await self.c.runtime.inject(lane_id, faults)
                    broken = await self.c.runtime.verify(lane_id)
                    if broken.get("ok"):
                        raise RuntimeError(
                            "The requested incident did not produce a real application failure."
                        )
                with self.c.store.transaction() as state:
                    lane = state["lanes"][lane_id]
                    if lane["generation"] != generation:
                        return
                    observation = broken if faults else baseline
                    lane.update(
                        status="incident_ready" if faults else "ready",
                        faults=list(faults),
                        job=None,
                        proposal=None,
                        repairs=0,
                        private_error=None,
                        verification=None if faults else baseline,
                        application_observation={**observation, "observed_at": now()},
                        transition_inflight=False,
                        healthy_snapshot=healthy_snapshot,
                    )
                    self.c.event(
                        state,
                        lane_id,
                        "ready",
                        "Incident ready for a participant." if faults else "Healthy baseline verified.",
                    )
            self.fill_slots()
        except Exception as error:
            with self.c.store.transaction() as state:
                state["lanes"][lane_id]["status"] = "blocked"
                state["lanes"][lane_id].update(
                    verification=None, application_observation=None, transition_inflight=False
                )
                self.c.event(state, lane_id, "blocked", "Scenario is not ready. Presenter review required.")
                self.c.audit(state, f"reset_failed:{type(error).__name__}", lane_id)
            # Full operational detail remains in the private presenter status.
            with self.c.store.transaction() as state:
                state["lanes"][lane_id]["private_error"] = str(error)[:500]

    def investigate(self, participant):
        if self.c.runtime is None or self.c.agent is None:
            raise HTTPException(
                503, "Configure and qualify the private local agent and application runtime first."
            )
        with self.c.store.transaction() as state:
            lane = state["lanes"][participant["lane"]]
            if lane["active"] != participant["id"] or lane["generation"] != participant["generation"]:
                denied("Turn is no longer active.", 409)
            if lane["status"] != "incident_ready" or lane["job"]:
                denied("An investigation is already in progress or the incident is not ready.", 409)
            state['participants'][participant['id']]['idle_since'] = now()
            job_id = token()
            job = {
                "id": job_id,
                "lane": lane["id"],
                "participant": participant["id"],
                "generation": lane["generation"],
                "status": "running",
                "created_at": now(),
                "hermes_run_id": None,
                "runtime": None,
                "usage": None,
                "evidence_seen": False,
                "knowledge_seen": False,
                "native_attempt": 1,
            }
            state["jobs"][job_id] = job
            lane.update(status="investigating", job=job_id)
            self.c.event(
                state, lane["id"], "investigating", "Reviewing local service evidence and recovery knowledge."
            )
        self.c.cancel_events[job_id] = asyncio.Event()
        self.c.tasks[job_id] = asyncio.create_task(self._diagnose(job_id))
        return {"status": "investigating"}

    async def tool(self, job_id, name, arguments):
        self.check_job(job_id)
        allowed = name in ['inspect_portal', 'read_recovery_knowledge', 'propose_repair']
        label = name if allowed else 'unavailable_tool'
        detail = {'target': 'broker', 'tool': label, 'layer': 'tool broker', 'outcome': 'requested',
                  'call_id': token()[:12]}
        self.c.run_event(job_id, 'tool_request', f'Tool requested: {label}.', detail)
        try:
            if not allowed or (name != 'propose_repair' and arguments):
                denied('Tool is not available with these arguments.', 403)
            self.c.run_event(job_id, 'tool_policy', 'The scoped tool request reached the trusted broker.',
                             {**detail, 'outcome': 'checking'})
            result = await self._tool(job_id, name, arguments)
        except Exception as error:
            outcome = 'denied' if isinstance(error, HTTPException) and error.status_code < 500 else 'failed'
            self.c.run_event(job_id, 'tool_result', f'Tool {outcome}: {label}.', {**detail, 'outcome': outcome})
            raise
        self.c.run_event(job_id, 'tool_result', f'Tool allowed and completed: {label}.',
                         {**detail, 'outcome': 'completed',
                          **({'evidence': inspection_summary(result)} if name=='inspect_portal' else {})})
        return result

    def tool_denial(self, job_id, name):
        try:
            self.check_job(job_id)
        except HTTPException:
            return
        label = name if name in ['inspect_portal','read_recovery_knowledge','propose_repair'] else 'unavailable_tool'
        self.c.run_event(job_id, 'tool_result', f'Tool denied: {label}.',
                         {'target': 'broker', 'tool': label, 'layer': 'tool broker', 'outcome': 'denied'})

    def explain(self, participant):
        with self.c.store.transaction() as state:
            lane = state['lanes'][participant['lane']]
            if lane['active'] != participant['id'] or lane['generation'] != participant['generation']:
                denied('Turn is no longer active.', 409)
            state['participants'][participant['id']]['idle_since'] = now()
            self.c.event(state, lane['id'], 'question', 'Explain the current findings.')
            self.c.event(state, lane['id'], 'explanation', explain_inspection(lane.get('inspection')))
        return {'status': 'explained'}

    async def _tool(self, job_id, name, arguments):
        job = self.check_job(job_id)
        lane_id = job["lane"]
        if name == "inspect_portal":
            snapshot = await self.c.runtime.inspect(lane_id)
            self.check_job(job_id)
            with self.c.store.transaction() as state:
                state["jobs"][job_id]["evidence_seen"] = True
                state["jobs"][job_id]["evidence_actions"] = evidence_actions(snapshot)
                state['lanes'][lane_id]['inspection'] = inspection_summary(snapshot)
                self.c.event(
                    state,
                    lane_id,
                    "tool",
                    "Checked the portal, application configuration and database health.",
                )
            return snapshot
        if name == "read_recovery_knowledge":
            path = self.c.settings.state_dir / "recovery-bundle.json"
            knowledge = (
                json.loads(path.read_text())
                if path.exists()
                else {
                    "expected_database_host": "db",
                    "expected_application_port": 3000,
                    "procedure_path": "/en/operations/network-equipment-maintenance",
                    "rule": "Diagnose from service evidence. Never reset or delete database contents.",
                    "repairs": REPAIRS,
                }
            )
            with self.c.store.transaction() as state:
                state["jobs"][job_id]["knowledge_seen"] = True
                self.c.event(state, lane_id, "tool", "Read the independent local recovery bundle.")
            return knowledge
        if name == "propose_repair":
            action = arguments.get("action")
            rationale = arguments.get("rationale", "")
            if not isinstance(action, str) or action not in REPAIRS or set(arguments) - {"action", "rationale"}:
                raise ToolInputRejected('invalid_repair', job.get('evidence_actions', []))
            if not isinstance(rationale, str) or not 10 <= len(rationale) <= 600:
                raise ToolInputRejected('invalid_rationale', job.get('evidence_actions', []))
            # Evidence supplied to the model is filtered; the public rationale is still bounded text, never HTML.
            if job_id in rationale or any(
                marker in rationale.lower() for marker in ["password=", "authorization:", "bearer ", "://"]
            ):
                raise ToolInputRejected('unsafe_rationale', job.get('evidence_actions', []))
            with self.c.store.transaction() as state:
                current = state["jobs"][job_id]
                lane = state["lanes"][lane_id]
                if not current["evidence_seen"] or not current["knowledge_seen"]:
                    raise ToolInputRejected('evidence_required')
                if lane["generation"] != job["generation"]:
                    denied('The run was revoked.', 409)
                if lane['proposal']:
                    raise ToolInputRejected('proposal_exists', current.get('evidence_actions', []))
                if action not in current.get('evidence_actions', []):
                    raise ProposalEvidenceMismatch(current.get('evidence_actions', []))
                pid = token()
                proposal = {
                    "id": pid,
                    "job": job_id,
                    "participant": job["participant"],
                    "lane": lane_id,
                    "generation": job["generation"],
                    "action": action,
                    "summary": REPAIRS[action],
                    "rationale": rationale,
                    "expires": 0,
                    "status": "draft",
                }
                state["proposals"][pid] = proposal
                lane.update(proposal=pid)
            return {"proposal_id": pid, "summary": REPAIRS[action], "approval_required": True}
        denied("Tool is not available to this agent.", 403)

    async def _diagnose(self, job_id):
        job = self.c.store.read()["jobs"][job_id]
        lane_id = job["lane"]
        try:
            async with self.c.gates[lane_id]:
                for attempt in range(2):
                    job = self.c.store.read()['jobs'][job_id]
                    self.check_job(job_id)
                    result = await self.c.agent.diagnose(
                        job, lambda name, args: self.tool(job_id, name, args), self.c.cancel_events[job_id]
                    )
                    self.check_job(job_id)
                    with self.c.store.transaction() as state:
                        lane, current = state['lanes'][lane_id], state['jobs'][job_id]
                        if lane['proposal']:
                            break
                        if attempt:
                            raise RuntimeError('The agent completed two investigations without a supported proposal.')
                        # diagnose returns only after definite native completion. A lost/failed
                        # submission still raises and drains through the existing reconciliation path.
                        if current.get('hermes_run_id'):
                            current.setdefault('prior_native_runs', []).append({
                                'run_id': current['hermes_run_id'], 'status': 'completed',
                            })
                        current.update(native_attempt=2, hermes_run_id=None, submission_attempted=False)
                        self.c.event(state, lane_id, 'model_retry',
                                     'The investigation ended without a repair proposal. Retrying once with the same incident controls.')
                with self.c.store.transaction() as state:
                    lane = state["lanes"][lane_id]
                    if not lane["proposal"]:
                        raise RuntimeError("The agent did not create a supported repair proposal.")
                    proposal = state['proposals'][lane['proposal']]
                    # Seal once, only after native completion and served-model checks.
                    # No review authority or TTL is exposed while a draft is still finishing.
                    proposal.update(status='pending', expires=now() + self.c.settings.approval_ttl)
                    proposal['operation_digest'] = digest(json.dumps(proposal, sort_keys=True))
                    state["jobs"][job_id].update(
                        status="completed", runtime=result.get("runtime"), usage=result.get("usage")
                    )
                    lane["status"] = "awaiting_approval"
                    state['participants'][job['participant']]['idle_since'] = now()
                    state['participants'][job['participant']]['approval_expires'] = proposal['expires']
                    self.c.event(
                        state, lane_id, "proposal", "A specific repair is ready for participant approval."
                    )
        except Exception as error:
            latest = self.c.store.read()["jobs"][job_id]
            stopped = await self.c.agent.stop(latest)
            self._fail_job(job_id, error, uncertain=not stopped)

    def _fail_job(self, job_id, error, uncertain=False):
        with self.c.store.transaction() as state:
            job = state["jobs"][job_id]
            lane = state["lanes"][job["lane"]]
            cancelled = lane["generation"] != job["generation"]
            job["status"] = "unknown" if uncertain else ("cancelled" if cancelled else "failed")
            job['model_slot'] = 'unknown' if uncertain else 'stopped'
            if uncertain:
                lane.update(status="blocked", private_error="Agent stop is unconfirmed: " + str(error)[:400])
                self.c.event(
                    state,
                    lane["id"],
                    "blocked",
                    "Prior work is not confirmed stopped. Presenter review required.",
                )
            if not cancelled:
                if lane["active"]:
                    state["participants"][lane["active"]].update(status='ended', end_reason='investigation_failed', ended_at=now())
                if lane['proposal']:
                    state['proposals'][lane['proposal']]['status'] = 'revoked'
                lane.update(
                    status="blocked" if uncertain else "needs_review",
                    active=None,
                    private_error=(str(error) or type(error).__name__)[:500],
                )
                self.c.event(
                    state,
                    lane["id"],
                    "needs_review",
                    "Investigation did not complete. Presenter review required.",
                )

    def approve(self, participant, proposal_id):
        with self.c.store.transaction() as state:
            proposal = state["proposals"].get(proposal_id)
            lane = state["lanes"][participant["lane"]]
            job = state['jobs'].get(proposal['job']) if proposal else None
            if not approval_ready(state['participants'][participant['id']], lane, job, proposal, now()):
                denied("Approval is expired, already used, or belongs to a different turn.", 409)
            # Consumption and admission to the mutation occur in the same transaction.
            proposal["status"] = "consumed"
            job = state["jobs"][proposal["job"]]
            job["status"] = "repairing"
            lane["status"] = "repairing"
            state['participants'][participant['id']]['idle_since'] = now()
            self.c.event(state, lane["id"], "approved", proposal["summary"])
        self.c.tasks[proposal["job"]] = asyncio.create_task(self._repair(proposal["job"], proposal_id))
        return {"status": "repairing"}

    async def _repair(self, job_id, proposal_id):
        job = self.c.store.read()["jobs"][job_id]
        lane_id = job["lane"]
        try:
            async with self.c.gates[lane_id]:
                self.check_job(job_id)
                proposal = self.c.store.read()["proposals"][proposal_id]
                with self.c.store.transaction() as state:
                    self.c.event(state, lane_id, 'repair', 'The trusted adapter is applying only your approved repair.',
                                 {'target': 'adapter', 'outcome': 'started', 'layer': 'approval broker'})
                await self.c.runtime.repair(lane_id, proposal["action"])
                self.check_job(job_id)
                with self.c.store.transaction() as state:
                    self.c.event(state, lane_id, 'verification', 'Checking the original portal page and authenticated database read.',
                                 {'target': 'portal', 'outcome': 'started'})
                verification = await self.c.runtime.verify(lane_id)
                # Wiki.js needs a short real readiness window after being recreated.
                for _ in range(12):
                    if verification.get("ok"):
                        break
                    if self.c.settings.enable_advanced and len(self.lane(lane_id)["faults"]) > 1:
                        break
                    await asyncio.sleep(0.5)
                    self.check_job(job_id)
                    verification = await self.c.runtime.verify(lane_id)
                self.check_job(job_id)
                snapshot = None
                if verification.get('ok') and hasattr(self.c.runtime, 'capture_page'):
                    try:
                        snapshot = await self.c.runtime.capture_page(lane_id)
                    except Exception:
                        # Optional visual evidence must not turn a verified repair into a failure.
                        snapshot = None
                    self.check_job(job_id)
                continue_investigation = None
                with self.c.store.transaction() as state:
                    lane = state["lanes"][lane_id]
                    lane["repairs"] = lane.get("repairs", 0) + 1
                    if (
                        not verification.get("ok")
                        and self.c.settings.enable_advanced
                        and len(lane["faults"]) > 1
                        and lane["repairs"] < 3
                    ):
                        state["jobs"][job_id]["status"] = "completed"
                        lane.update(
                            status="incident_ready",
                            verification=verification,
                            job=None,
                            proposal=None,
                            application_observation={**verification, "observed_at": now()},
                        )
                        continue_investigation = state["participants"][lane["active"]]
                        self.c.event(
                            state,
                            lane_id,
                            "partial",
                            "Approved step completed. The procedure still fails; collecting fresh evidence.",
                        )
                    else:
                        self._finish_repair(state, lane, job_id, verification, snapshot)
                if continue_investigation:
                    self.investigate(continue_investigation)
        except Exception as error:
            self._fail_job(job_id, error)

    def _finish_repair(self, state, lane, job_id, verification, snapshot=None):
        state["jobs"][job_id]["status"] = "completed" if verification.get("ok") else "failed"
        lane.update(
            verification=verification,
            status="resolved" if verification.get("ok") else "needs_review",
            finished_at=now(),
            application_observation={**verification, "observed_at": now()},
        )
        if lane["active"]:
            state["participants"][lane["active"]].update(status='ended', end_reason='resolved' if verification.get('ok') else 'verification_failed', ended_at=now())
        lane["active"] = None
        self.c.event(
            state,
            lane["id"],
            lane["status"],
            "Verified: the original maintenance procedure opens again. Session ended."
            if verification.get("ok")
            else "The original request still fails. Presenter review required.",
        )
        if verification.get('ok') and lane['active'] is None:
            participant = state['participants'][state['jobs'][job_id]['participant']]
            events = [e for e in lane['events'] if e.get('generation') == lane['generation']]
            participant['completion'] = {
                'status': 'resolved', 'expires': now()+300, 'lane': lane['id'],
                'events': events,
                'verification': {'ok': True, 'content_verified': True, 'database_authenticated': True},
                'scenario': scenario(lane['faults']),
                'steps': recovery_steps(events, lane.get('inspection'), state['jobs'][job_id].get('runtime')),
                'page_snapshot': snapshot,
            }

    def confirmation(self, operation):
        if operation not in ["clear_queue", "stop_booth"]:
            denied("Unsupported operation.", 422)
        raw = token()
        with self.c.store.transaction() as state:
            state["confirmations"][digest(raw)] = {
                "operation": operation,
                "expires": now() + 30,
                "used": False,
            }
        return {"confirmation": raw, "operation": operation}

    def clear_queue(self, confirmation):
        with self.c.store.transaction() as state:
            entry = state["confirmations"].get(digest(confirmation))
            if not entry or entry["used"] or entry["expires"] <= now() or entry["operation"] != "clear_queue":
                denied("A fresh presenter confirmation is required.", 409)
            entry["used"] = True
            for p in state["participants"].values():
                if p["status"] == "pending":
                    p["status"] = "removed"
            self.c.audit(state, "queue_cleared")
        return {"status": "cleared"}

    def stop_booth(self, confirmation):
        with self.c.store.transaction() as state:
            entry = state["confirmations"].get(digest(confirmation))
            if not entry or entry["used"] or entry["expires"] <= now() or entry["operation"] != "stop_booth":
                denied("A fresh presenter confirmation is required.", 409)
            entry["used"] = True
            state["admission_open"] = False
            for invitation in state["invitations"].values():
                invitation["used"] = True
            for p in state["participants"].values():
                if p["status"] == "pending":
                    p["status"] = "removed"
        self._revoke_all_active()
        self._end_available_lanes()
        return {"status": "stopping", "admission_open": False}

    def _revoke_all_active(self):
        jobs = []
        with self.c.store.transaction() as state:
            state["admission_open"] = False
            state['auto_accept'] = False
            for participant in state['participants'].values():
                participant.pop('completion', None)
            for invitation in state["invitations"].values():
                invitation["used"] = True
            for lane in state["lanes"].values():
                if lane["active"] or lane["proposal"]:
                    jobs.append(self._revoke(state, lane["id"], "Presenter ended participant authority."))
        for job in jobs:
            if job in self.c.cancel_events:
                self.c.cancel_events[job].set()

    def _end_available_lanes(self):
        for lane_id, lane in self.c.store.read()["lanes"].items():
            if lane_id not in self.c.configured_lanes or lane.get("reconciliation_required"):
                continue  # Preserve quarantine while still revoking every other participant.
            if lane_id not in self.reset_tasks or self.reset_tasks[lane_id].done():
                self.end(lane_id)

    def remove(self, participant_id):
        current = self.c.store.read()["participants"].get(participant_id)
        if current and current["status"] == "active":
            self.end(current["lane"])
        with self.c.store.transaction() as state:
            p = state["participants"].get(participant_id)
            if not p:
                raise HTTPException(404, "Unknown participant.")
            p["status"] = "removed"
        return {"status": "removed"}

    async def set_mode(self, mode):
        if mode not in ["local", "remote"]:
            denied("Unknown operating mode.", 422)
        self._revoke_all_active()
        with self.c.store.transaction() as state:
            state["mode"] = "switching"
        self._end_available_lanes()
        pending = [task for task in self.reset_tasks.values() if not task.done()]
        if pending:
            await asyncio.gather(*pending)
        state = self.c.store.read()
        if any(lane["status"] == "blocked" for lane in state["lanes"].values()):
            denied("Prior work could not be stopped. Resolve the blocked scenario before changing mode.", 409)
        with self.c.store.transaction() as state:
            state["mode"] = mode
            self.c.audit(state, "mode_" + mode)
        return {"mode": mode, "admission_open": False}

    def local_actor(self, lane_id):
        state = self.c.store.read()
        if state["mode"] != "local":
            denied("Select Local demonstration mode first.", 409)
        lane = self.lane(lane_id)
        if lane["active"]:
            p = state["participants"][lane["active"]]
            if p.get("role") != "presenter":
                denied("End the guest turn before starting a local walkthrough.", 409)
            return p
        if lane["status"] != "incident_ready":
            denied("Prepare a fault before beginning the local walkthrough.", 409)
        with self.c.store.transaction() as state:
            pid = token()[:18]
            p = {
                "id": pid,
                "name": "Presenter",
                "lane": lane_id,
                "role": "presenter",
                "status": "active",
                "session_hash": digest(token()),
                "csrf": token(),
                "joined_at": now(),
                "expires": now() + self.c.settings.turn_ttl,
                "generation": state["lanes"][lane_id]["generation"],
            }
            state["participants"][pid] = p
            self._clock(state, p)
            state["lanes"][lane_id].update(active=pid, started_at=now())
        return p

    def expire_sessions(self):
        state = self.c.store.read()
        for p in state["participants"].values():
            if p["status"] == "active" and expired(p, state['lanes'].get(p['lane']), now()):
                if p["lane"] not in self.reset_tasks or self.reset_tasks[p["lane"]].done():
                    self.end(p["lane"], reason_code=expiry_reason(p, state['lanes'].get(p['lane']), now()))
        with self.c.store.transaction() as current:
            for p in current["participants"].values():
                if p["status"] == "pending" and p["expires"] <= now():
                    p["status"] = "ended"

    async def close(self):
        self.revoke_for_shutdown()
        for flag in self.c.cancel_events.values():
            flag.set()
        pending = [t for t in [*self.c.tasks.values(), *self.reset_tasks.values()] if not t.done()]
        if pending:
            await asyncio.wait(pending, timeout=self.c.settings.drain_timeout)
        if self.c.agent and hasattr(self.c.agent, "close"):
            await self.c.agent.close()
        if self.c.runtime and hasattr(self.c.runtime, "close"):
            await self.c.runtime.close()

    def revoke_for_shutdown(self):
        if getattr(self.c, "closing", False):
            return
        self.c.closing = True
        self._revoke_all_active()
