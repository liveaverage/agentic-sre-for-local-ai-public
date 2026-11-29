import asyncio
import copy
import os

from .security import denied, digest, display_name, now, password_hash, password_matches, token
from .settings import Settings
from .sessions import expired, timing
from .recovery import scenario, SCENARIOS, STATION_FAULTS
from .store import Store


class Controller:
    def __init__(self, settings: Settings, runtime=None, agent=None):
        self.settings = settings
        settings.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        settings.state_dir.chmod(0o700)
        self.runtime, self.agent = runtime, agent
        self.tasks: dict[str, asyncio.Task] = {}
        self.cancel_events: dict[str, asyncio.Event] = {}
        self.gates: dict[str, asyncio.Lock] = {}
        self.raw_invites = {}
        self.login_attempts = {}
        pw_file = settings.state_dir / "presenter-password"
        if settings.admin_password is not None:
            password = settings.admin_password
        else:
            if not pw_file.exists():
                fd = os.open(pw_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as file:
                    file.write(token() + "\n")
            password = pw_file.read_text().strip()
        lanes = {
            f"lane-{n}": {
                "id": f"lane-{n}",
                "name": f"Field station {n}",
                "generation": 1,
                "status": "unqualified",
                "active": None,
                "job": None,
                "proposal": None,
                "faults": [],
                "events": [],
                "verification": None,
                "started_at": None,
            }
            for n in range(1, settings.lane_count + 1)
        }
        self.configured_lanes = tuple(lanes)
        self.store = Store(
            settings.state_dir / "control.sqlite3",
            {
                "lanes": lanes,
                "participants": {},
                "invitations": {},
                "proposals": {},
                "admins": {},
                "admission_open": False,
                "mode": "remote",
                "confirmations": {},
                "password_hash": password_hash(password),
                "jobs": {},
                "audit": [],
            },
        )
        # A process restart cannot preserve browser authority or assume an interrupted job stopped.
        with self.store.transaction() as state:
            for lane_id, lane in lanes.items():
                state["lanes"].setdefault(lane_id, lane)
            state["admins"] = {}
            state["admission_open"] = False
            state.setdefault("self_service", False)
            state.setdefault('session_limits', {'turn_seconds': settings.turn_ttl, 'idle_seconds': settings.idle_timeout})
            state["auto_accept"] = False
            for invitation in state["invitations"].values():
                invitation["used"] = True
            for participant in state["participants"].values():
                if participant["status"] in ["active", "pending"]:
                    participant.update(end_reason="controller_restart", ended_at=now())
                participant["status"] = "ended"
                participant.pop('completion', None)
            for proposal in state["proposals"].values():
                if proposal["status"] in ["draft", "pending"]:
                    proposal["status"] = "revoked"
            for lane in state["lanes"].values():
                lane["generation"] += 1
                lane["active"] = None
                lane["proposal"] = None
                lane["started_at"] = None
                lane["finished_at"] = None
                lane["verification"] = None
                lane["application_observation"] = None
                self.event(
                    state,
                    lane["id"],
                    "restarted",
                    "Controller restarted. Previous participant sessions ended.",
                )
                unsafe_runtime = (
                    self.runtime is not None
                    and hasattr(self.runtime, "safe_to_reset")
                    and not self.runtime.safe_to_reset(lane["id"])
                )
                if (
                    lane.get("transition_inflight")
                    or lane.get("reconciliation_required")
                    or lane["status"] in ["stopping", "resetting"]
                    or unsafe_runtime
                ):
                    lane.update(
                        status="blocked",
                        reconciliation_required=True,
                        private_error="Controller restart found interrupted or unreconciled scenario work. Reconcile prior adapter work before reuse.",
                    )
                if lane["job"]:
                    job = state["jobs"].get(lane["job"])
                    if not job or job["status"] not in ["completed", "cancelled", "failed"]:
                        lane["status"] = "blocked"
                        self.event(
                            state, lane["id"], "blocked", "Restart interrupted a job. Presenter reset required."
                        )
                    else:
                        lane["job"] = None
                if lane["status"] != "blocked":
                    lane["status"] = "unqualified"
        self.gates = {lane: asyncio.Lock() for lane in self.store.read()["lanes"]}

    def event(self, state, lane_id, kind, message, detail=None):
        lane = state["lanes"][lane_id]
        item = {"id": token()[:12], "at": now(), "kind": kind, "message": message,
                "generation": lane["generation"]}
        if detail is not None:
            item["detail"] = detail
        lane["events"] = [*lane["events"][-79:], item]

    def audit(self, state, operation, lane=None):
        state["audit"] = [*state["audit"][-199:], {"at": now(), "operation": operation, "lane": lane}]

    def run_event(self, job_id, kind, message, detail=None, model_slot=None):
        with self.store.transaction() as state:
            job = state['jobs'].get(job_id)
            lane = state['lanes'].get(job.get('lane')) if job else None
            if not job or not lane or lane['job'] != job_id or lane['generation'] != job['generation']:
                return
            if model_slot is not None:
                job['model_slot'] = model_slot
            self.event(state, lane['id'], kind, message, detail)

    def _invitation(self, state, lane_id):
        current = self.raw_invites.get(lane_id)
        if current:
            item = state["invitations"].get(digest(current))
            if item and not item["used"] and item["expires"] > now():
                return current
        raw = token()
        state["invitations"][digest(raw)] = {
            "lane": lane_id,
            "expires": now() + self.settings.invitation_ttl,
            "used": False,
        }
        self.raw_invites[lane_id] = raw
        state["invitations"] = {k: v for k, v in state["invitations"].items() if v["expires"] > now()}
        return raw

    def display(self, private=False):
        with self.store.transaction() as state:
            lanes = []
            for lane_id in self.configured_lanes:
                lane = state["lanes"][lane_id]
                entry = {
                    k: copy.deepcopy(lane[k])
                    for k in ["id", "name", "status", "events", "verification", "started_at", "generation"]
                }
                entry["invitation_url"] = (
                    f"{self.settings.public_url}/join#key={self._invitation(state, '*' if state['self_service'] else lane['id'])}"
                    if state["admission_open"] and state["mode"] == "remote"
                    else None
                )
                entry["active_name"] = (
                    state["participants"][lane["active"]]["name"] if lane["active"] else None
                )
                entry["inspection"] = copy.deepcopy(lane.get("inspection"))
                entry["conversation"] = [e for e in lane['events'] if e.get('generation') == lane['generation']]
                entry["model_slot"] = job.get('model_slot', 'idle') if (job := state['jobs'].get(lane['job'])) else 'idle'
                entry['scenario_title'] = scenario(lane['faults'])['title']
                proposal = state["proposals"].get(lane["proposal"])
                entry["proposal"] = (
                    {k: proposal[k] for k in ["summary", "rationale", "status"]}
                    if proposal and job and job["status"] in ["completed", "repairing"] and proposal["status"] != "draft" else None
                )
                entry["preview_url"] = (
                    self.runtime.base_url(lane["id"]) + "/en/operations/network-equipment-maintenance"
                    if self.runtime and hasattr(self.runtime, "base_url")
                    else None
                )
                entry["elapsed_seconds"] = (
                    round((lane.get("finished_at") or now()) - lane["started_at"], 1)
                    if lane["started_at"]
                    else 0
                )
                entry["application_observation"] = copy.deepcopy(lane.get("application_observation"))
                job = state["jobs"].get(lane["job"])
                entry["agent_status"] = (
                    "agent_investigating"
                    if job and job["status"] == "running"
                    else "agent_proposed"
                    if lane["proposal"] and job and job["status"] in ["completed", "repairing"]
                    else "agent_stopped"
                    if lane["status"] in ["blocked", "needs_review"]
                    else "agent_idle"
                )
                entry["presenter_prompt"] = entry["elapsed_seconds"] >= 90 and lane["status"] in [
                    "investigating",
                    "awaiting_approval",
                    "repairing",
                ]
                if private:
                    entry["faults"] = lane["faults"]
                    entry["active_id"] = lane["active"]
                    entry["private_error"] = lane.get("private_error")
                lanes.append(entry)
            queue = [
                {"id": p["id"], "name": p["name"], "lane": p["lane"], "joined_at": p["joined_at"]}
                for p in state["participants"].values()
                if p["status"] == "pending" and p["expires"] > now()
            ]
            result = {
                "title": "Agentic SRE for Local AI",
                "mode": state["mode"],
                "admission_open": state["admission_open"],
                "self_service": state["self_service"],
                "auto_accept": state["auto_accept"],
                "interaction_mode": "guided",
                "evidence_mode": "fixture" if self.settings.allow_test_fixtures else "live",
                "agent_concurrency": self.settings.agent_concurrency,
                "lanes": lanes,
                "queue": queue,
                "qualification": "Awaiting physical runtime qualification",
            }
            if private:
                result['session_limits'] = copy.deepcopy(state['session_limits'])
                metrics = getattr(self, "metrics", {})
                result["qualification_checks"] = {
                    "Application": "Original procedure verified"
                    if all(
                        lane.get("verification", {}).get("ok") for lane in lanes if lane.get("verification")
                    )
                    and any(lane.get("verification") for lane in lanes)
                    else "Not currently verified",
                    "Agent": "Live sandbox qualification required",
                    "Accelerator": metrics.get("gpu_name") or "Not available on this host",
                    "Offline": "WAN-off model restart and Spark reboot required",
                }
            return result

    def _checked_invitation(self, state, key):
        if not state["admission_open"] or state["mode"] != "remote":
            denied("Remote participation is paused.", 403)
        invitation = state["invitations"].get(digest(key))
        if not invitation or invitation["used"] or invitation["expires"] <= now():
            denied("Invitation was claimed or expired. Scan the current QR.", 409)
        return invitation

    def invitation_status(self, key):
        # Read-only: previews/refreshes must never claim a place or spend the QR.
        invitation = self._checked_invitation(self.store.read(), key)
        return {"status": "ready", "expires_in": max(1, int(invitation["expires"] - now()))}

    def join(self, key, name, completed_scenarios=()):
        name = display_name(name)
        if (not isinstance(completed_scenarios, (list, tuple)) or len(completed_scenarios) > 3
                or any(not isinstance(item, str) or item not in SCENARIOS for item in completed_scenarios)):
            denied('Unsupported incident history.', 422)
        configured = {fault for lane in self.configured_lanes for fault in STATION_FAULTS[lane]}
        completed = sorted(set(completed_scenarios) & configured)
        # A browser preference only: it grants no lane, invitation or repair authority.
        if configured <= set(completed):
            completed = []
        raw_session = token()
        with self.store.transaction() as state:
            invitation = self._checked_invitation(state, key)
            pending = sum(
                p["status"] == "pending" and p["expires"] > now() for p in state["participants"].values()
            )
            if pending >= 50:
                denied("The queue is full. Please try again shortly.", 429)
            invitation["used"] = True
            pid = token()[:18]
            participant = {
                "id": pid,
                "name": name,
                "lane": None if invitation["lane"] == '*' else invitation["lane"],
                "status": "pending",
                "session_hash": digest(raw_session),
                "csrf": token(),
                "joined_at": now(),
                "expires": now() + self.settings.queue_ttl,
                "generation": None,
                "completed_scenarios": completed,
            }
            state["participants"][pid] = participant
            self.audit(state, "guest_join", participant["lane"])
        return raw_session, {k: participant[k] for k in ["id", "name", "status", "csrf", "lane"]}

    def guest(self, raw, csrf=None, active=False):
        if not raw:
            denied()
        state = self.store.read()
        participant = next(
            (p for p in state["participants"].values() if p["session_hash"] == digest(raw)), None
        )
        if (
            not participant
            or expired(participant, state['lanes'].get(participant.get('lane')), now())
            or participant["status"] not in ["pending", "active"]
        ):
            denied()
        if csrf is not None and csrf != participant["csrf"]:
            denied("Invalid request token.", 403)
        if active:
            lane = state["lanes"].get(participant["lane"])
            if (
                participant["status"] != "active"
                or lane is None
                or lane["active"] != participant["id"]
                or participant["generation"] != lane["generation"]
            ):
                denied("Wait for the presenter to activate your turn.", 403)
        return participant

    def healthy_page(self, raw):
        participant = self.guest(raw, active=True)
        state = self.store.read()
        lane = state['lanes'][participant['lane']]
        if lane['active'] != participant['id'] or lane['generation'] != participant['generation']:
            denied()
        return copy.deepcopy(lane.get('healthy_snapshot'))

    def guest_view(self, participant):
        state = self.store.read()
        lane = state["lanes"].get(participant["lane"])
        result = {k: participant[k] for k in ["id", "name", "status", "csrf", "lane"]}
        result['completed_scenarios'] = participant.get('completed_scenarios', [])
        waiting = sorted((p for p in state['participants'].values() if p['status'] == 'pending'
                          and p['expires'] > now()), key=lambda p: p['joined_at'])
        result.update(queue_position=next((i+1 for i,p in enumerate(waiting) if p['id']==participant['id']),None),
                      self_service=state['self_service'], auto_accept=state['auto_accept'],
                      slot_count=len(self.configured_lanes), interaction_mode='guided')
        if participant['status'] == 'pending':
            return {**result, 'scenario_status': 'waiting', 'events': [], 'proposal': None,
                    'inspection': None, 'model_slot': 'idle',
                    'waiting_for_untried': participant['lane'] is None and bool(participant.get('completed_scenarios'))}
        result["scenario_status"] = lane["status"]
        result['scenario'] = scenario(lane['faults'])
        result['healthy_page_available'] = bool(lane.get('healthy_snapshot'))
        result['generation'] = lane['generation']
        result['timing'] = timing(participant, lane, now())
        result["events"] = [e for e in lane['events'] if e.get('generation') == participant['generation']]
        result['inspection'] = copy.deepcopy(lane.get('inspection'))
        job = state['jobs'].get(lane['job'])
        result['model_slot'] = job.get('model_slot', 'idle') if job else 'idle'
        result["proposal"] = (
            state["proposals"].get(lane["proposal"]) if participant["status"] == "active" else None
        )
        proposal = result['proposal']
        # A successful propose_repair tool creates a private draft, not guest authority.
        if proposal and (proposal['status'] == 'draft' or not job or job['status'] not in ['completed', 'repairing']):
            result['proposal'] = None
        if result["proposal"]:
            result["proposal"] = {
                k: result["proposal"][k]
                for k in ["id", "action", "summary", "rationale", "expires", "status"]
            }
        from .sessions import approval_ready
        phase, at = lane['status'], now()
        can_approve = approval_ready(participant, lane, job, proposal, at)
        if can_approve:
            result['action'] = {'state': 'approve', 'title': 'Your turn: review and approve',
                                'detail': 'The investigation is complete. Open the proposed repair, review the exact change, then approve.',
                                'remaining_seconds': max(0, int(min(proposal['expires'], participant['expires']) - at))}
        elif phase == 'incident_ready':
            result['action'] = {'state': 'investigate', 'title': 'Your turn: start the investigation',
                                'detail': 'Tap Investigate the outage. The local agent will inspect this demo service; nothing changes without your approval.'}
        elif phase == 'repairing':
            result['action'] = {'state': 'repairing', 'title': 'Repair and verification in progress',
                                'detail': 'No action needed. Applying your approved change and checking the original page and database.'}
        elif result['model_slot'] == 'queued':
            result['action'] = {'state': 'working', 'title': 'Waiting for the local model',
                                'detail': 'No action needed. Another incident is using the shared model. This page updates automatically.'}
        else:
            result['action'] = {'state': 'working', 'title': 'Finishing the investigation' if proposal else 'Investigating locally',
                                'detail': 'No action needed. Checking the final result before offering a repair.' if proposal else 'No action needed. Follow the evidence below. A green approval button appears when a validated repair is ready.'}
        return result

    def outcome(self, raw):
        from .sessions import END_MESSAGES, expiry_reason
        state = self.store.read()
        person = next((p for p in state['participants'].values() if p['session_hash'] == digest(raw or '')), None)
        if not person:
            denied()
        reason = person.get('end_reason') or expiry_reason(person, state['lanes'].get(person.get('lane')), now())
        if reason not in END_MESSAGES or now() > person.get('ended_at', person['expires']) + 300:
            denied()
        return {'reason': reason, 'message': END_MESSAGES[reason]}

    def completion(self, raw, *, include_page=False):
        participant = next((p for p in self.store.read()['participants'].values()
                            if p['session_hash'] == digest(raw or '')), None)
        receipt = participant.get('completion') if participant else None
        if not receipt or receipt['expires'] <= now():
            denied()
        # An immutable, read-only receipt grants no access to current scenario state or commands.
        result = copy.deepcopy(receipt)
        snapshot = result.pop('page_snapshot', None)
        result['page_available'] = bool(snapshot)
        if include_page:
            result['page_snapshot'] = snapshot
        return result

    def login(self, password, peer):
        attempts = self.login_attempts.setdefault(peer, [])
        attempts[:] = [t for t in attempts if t > now() - 60]
        if len(attempts) >= 5:
            denied("Too many sign-in attempts. Wait one minute.", 429)
        attempts.append(now())
        if not password_matches(password, self.store.read()["password_hash"]):
            denied("Incorrect presenter credential.")
        raw, csrf = token(), token()
        with self.store.transaction() as state:
            state["admins"][digest(raw)] = {"csrf": csrf, "expires": now() + 8 * 3600}
        return raw, csrf

    def admin(self, raw, csrf=None):
        session = self.store.read()["admins"].get(digest(raw or ""))
        if not session or session["expires"] <= now():
            denied("Presenter sign-in required.")
        if csrf is not None and csrf != session["csrf"]:
            denied("Invalid request token.", 403)
        return session

    def admission(self, enabled):
        with self.store.transaction() as state:
            state["admission_open"] = enabled
            if not enabled:
                for item in state["invitations"].values():
                    item["used"] = True
            self.audit(state, "admission_open" if enabled else "admission_paused")
        return self.display(True)
