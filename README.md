# Agentic SRE for Local AI

**A private service goes down. Your phone becomes the recovery console.**

[Screenshots](#the-experience) · [How it works](#one-incident-one-approved-repair) · [Install](#install-on-spark) · [Security](docs/security-design.md)

An attendee uses a phone to investigate an unavailable procedure in a fictional operations wiki.
A local agent reads service evidence and a recovery runbook, proposes one specific repair, and waits
for the participant to approve it. A separate controller applies the approved operation and verifies
the original page and an authenticated database read. The monitor shows evidence, tool outcomes and
local inference metrics.

On DGX Spark, the demo uses one local vLLM inference service, a restricted Hermes agent managed by
NemoClaw and OpenShell, and isolated NGINX / Wiki.js / PostgreSQL stacks on MicroK8s. The scenarios
cover a wrong database address, an incorrect proxy route and an unavailable database. One native
investigation runs at a time.

## The experience

![Shared incident dashboard showing application dependencies, agent and tool activity, participant approval, a QR invitation and sample accelerator metrics](docs/images/dashboard.png)

The shared display makes the recovery visible: which dependency failed, what the agent inspected,
where approval is required, and whether the original request works again. Other participants can
watch or join the queue while the current owner reviews a repair.

> **UI previews, not benchmarks.** These screenshots use disposable test fixtures, fictional content
> and illustrative metrics. They demonstrate the interface, not live model execution or measured
> hardware performance. Compute labels are generic, and the pictured QR belongs to a stopped local preview.

<table>
  <tr>
    <th>1. Investigate</th>
    <th>2. Review and approve</th>
    <th>3. Verify recovery</th>
  </tr>
  <tr>
    <td><img src="docs/images/phone-investigate.png" width="230" alt="Phone interface with a database incident and a button to investigate the outage"></td>
    <td><img src="docs/images/phone-approve.png" width="230" alt="Approval dialog naming one exact repair and explaining its limits"></td>
    <td><img src="docs/images/phone-recovered.png" width="230" alt="Completed phone session showing the restored procedure and optional recovery explanation"></td>
  </tr>
  <tr>
    <td>Start a bounded investigation.</td>
    <td>Authorize one specific change.</td>
    <td>Read the restored page and review the evidence.</td>
  </tr>
</table>

The attendee gets guided controls. The agent gets three scoped tools. A trusted controller performs
the approved repair. Completing or resetting a turn revokes that participant's repair authority.

## One incident, one approved repair

```mermaid
flowchart LR
    join[Scan and join] --> inspect[Inspect local evidence]
    inspect --> propose[Propose a scoped repair]
    propose --> approve{Participant approves?}
    approve -->|Yes| repair[Apply the exact change]
    repair --> verify[Verify the page and database]
    approve -->|No or expired| unchanged[No repair runs]
```

| Scenario | What the attendee helps restore |
| --- | --- |
| Database connection | The wiki points to the approved PostgreSQL address. |
| Proxy routing | NGINX reaches the correct application port. |
| Database availability | The existing database starts without deleting its data. |

The original procedure and an authenticated database read must pass before the demo reports recovery.
[Explore the visual tour and architecture](docs/visual-tour.md), including the optional recovery explanation.

## Install on Spark

The public [Brev Launchable and local installation guide](deploy/launchable/README.md#saved-launchable-on-owned-hardware)
is available at [da.gd/sre-spark](https://da.gd/sre-spark). Use `brev launch … --local`
on your own Spark; its displayed cloud hardware is a required catalog placeholder.

Use a supported DGX OS / Ubuntu 24.04 or 26.04 ARM64 image and a working GB10 driver, version R580 or
newer. Start with at least 90 GiB available memory and 150 GiB free on the checkout, home and container
filesystems. Use a non-root deployment account with noninteractive sudo and network access for first
setup. Prepare an idle host.

```bash
bash deploy/launchable/setup.sh --plan
SRE_ACCEPT_THIRD_PARTY_SOFTWARE=1 bash deploy/launchable/setup.sh
```

Review the upstream notices before accepting installation. Setup downloads pinned components,
provisions the demo and verifies real repairs with admission paused. On an enrolled Spark, optional
Brev Secure Links give guests and presenters separate SSO entry points. Inference, tools and the
administrative service credential remain local.

See the [Spark and Brev setup guide](deploy/launchable/README.md) for prerequisites and access
configuration. The setup path is based on the booth deployment. A cold installation of this source
snapshot on physical hardware still requires qualification.

## Operate the demo

- Booth display: <http://127.0.0.1:8091/>.
- Presenter console: <http://127.0.0.1:8089/>. Read the local credential from
  `.state/presenter-password` and keep it off the shared screen.
- Guest UI: <http://127.0.0.1:8088/join>. The monitor issues a one-use invitation.

Rehearse a prepared install with `scripts/demo.sh rehearse --offline`. See the
[operator runbook](docs/operator-runbook.md), [runtime design](docs/runtime-architecture.md) and
[security boundaries](docs/security-design.md).

## Test

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest -q
node --test tests/guest-invitation.test.cjs
```

The real application checks require a prepared stack and explicit opt-in. See
[third-party dependencies](THIRD-PARTY.md) for downloaded assets.
