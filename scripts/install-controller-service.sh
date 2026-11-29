#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Linux ]] || { echo 'This service recipe requires systemd on Linux.' >&2; exit 1; }
[[ -f .state/service.env ]] || { echo 'Prepare .state/service.env with the qualified runtime settings.' >&2; exit 1; }
[[ "$PWD" != *[[:space:]]* ]] || { echo 'Use a project path without whitespace for this service recipe.' >&2; exit 1; }
umask 077
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/sre-local-ai.service" <<EOF
[Unit]
Description=Agentic SRE for Local AI booth controller

[Service]
Type=simple
WorkingDirectory=$PWD
EnvironmentFile=$PWD/.state/service.env
ExecStart=$PWD/scripts/start.sh
Restart=on-failure
RestartSec=5
TimeoutStopSec=45
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now sre-local-ai.service
echo 'Controller service enabled. Reboot readiness still requires a separate physical qualification.'
