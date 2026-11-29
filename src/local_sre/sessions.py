"""Server-authoritative participant clocks. Polling never renews a turn."""

WAITING_FOR_PERSON = {'incident_ready', 'awaiting_approval'}


def expiry_reason(participant, lane, at):
    if participant['expires'] <= at:
        return 'turn_timeout'
    if (participant.get('role') != 'presenter' and lane
                and lane['status'] in WAITING_FOR_PERSON and participant.get('idle_since') is not None
                and at - participant['idle_since'] >= participant.get('idle_timeout', 120)):
        return 'idle_timeout'
    if lane and lane['status'] == 'awaiting_approval' and participant.get('approval_expires', float('inf')) <= at:
        return 'approval_timeout'
    return None


def expired(participant, lane, at):
    return expiry_reason(participant, lane, at) is not None


END_MESSAGES = {
    'controller_restart': 'The demo controller restarted and closed prior sessions. Scan a fresh invitation to begin a new turn.',
    'turn_timeout': 'The turn time limit was reached. No further repair can be approved. Scan a fresh invitation to try again.',
    'idle_timeout': 'This turn closed after inactivity while waiting for your input. Scan a fresh invitation to try again.',
    'approval_timeout': 'The repair review window expired without approval. No repair was authorized. Scan a fresh invitation to try again.',
    'presenter_reset': 'The presenter ended or reset this incident. Your controls were revoked. Scan a fresh invitation for another turn.',
    'investigation_failed': 'The investigation could not produce a validated repair. Your controls are closed; ask the presenter to review this incident.',
    'verification_failed': 'The repair did not pass verification. Your controls are closed; the presenter needs to review this incident.',
}


def approval_ready(participant, lane, job, proposal, at):
    return bool(proposal and job and participant['status'] == 'active'
                and lane['active'] == participant['id'] and not expired(participant, lane, at)
                and proposal['participant'] == participant['id'] and proposal['lane'] == participant['lane']
                and proposal['generation'] == lane['generation'] == participant['generation']
                and lane['proposal'] == proposal['id'] and lane['job'] == proposal['job'] and job['status'] == 'completed'
                and proposal['status'] == 'pending' and proposal['expires'] > at
                and lane['status'] == 'awaiting_approval')


def timing(participant, lane, at):
    paused = not lane or lane['status'] not in WAITING_FOR_PERSON
    return {
        'turn_remaining_seconds': max(0, int(participant['expires'] - at)),
        'idle_remaining_seconds': None if paused else max(0, int(
            participant.get('idle_timeout', 120) - (at - participant.get('idle_since', at)))),
        'idle_paused': paused,
    }
