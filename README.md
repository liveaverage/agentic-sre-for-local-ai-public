# Agentic SRE for Local AI

An attendee uses a phone to investigate an unavailable procedure in a fictional operations wiki.
A local agent reads service evidence and a recovery runbook, proposes one specific repair, and waits
for the participant to approve it. A separate controller applies the approved operation and verifies
the original page and an authenticated database read. The monitor shows evidence, tool outcomes and
local inference metrics.

On DGX Spark, the demo uses one local vLLM inference service, a restricted Hermes agent managed by
NemoClaw and OpenShell, and isolated NGINX / Wiki.js / PostgreSQL stacks on MicroK8s. The scenarios
cover a wrong database address, an incorrect proxy route and an unavailable database. One native
investigation runs at a time.

## Install on Spark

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
