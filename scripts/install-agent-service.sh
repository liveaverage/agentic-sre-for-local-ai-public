#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Linux ]] || { echo 'This service recipe requires systemd on Linux.' >&2; exit 1; }
[[ -f .state/service.env ]] || { echo 'Prepare the qualified runtime settings first.' >&2; exit 1; }
[[ -f .state/prepared-agent-runtime.json ]] || { echo 'Record the qualified executable profile before installing boot recovery.' >&2; exit 1; }
[[ "$PWD" != *[[:space:]]* ]] || { echo 'Use a project path without whitespace.' >&2; exit 1; }
umask 077
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/sre-agent-start.service" <<EOF
[Unit]
Description=Recover the prepared SRE local agent
Wants=sre-local-ai.service
After=sre-local-ai.service

[Service]
Type=oneshot
WorkingDirectory=$PWD
EnvironmentFile=$PWD/.state/service.env
ExecStart=/bin/bash $PWD/scripts/start-prepared-agent.sh
RemainAfterExit=yes
TimeoutStartSec=900
UMask=0077

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now sre-agent-start.service
if [[ "$(loginctl show-user "$(id -un)" --property=Linger --value)" != yes ]]; then
  echo 'The user service manager must have lingering enabled before reboot qualification.' >&2
  exit 1
fi
echo 'Prepared agent boot service installed. Qualify the physical WAN-off reboot separately.'
