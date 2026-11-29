#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Linux ]] || { echo 'This service recipe requires systemd on Linux.' >&2; exit 1; }
[[ -f .state/service.env && -f .state/prepared-agent-runtime.json ]] || {
  echo 'Prepare and qualify the local agent before installing its shutdown hook.' >&2; exit 1;
}
if [[ "$(grep -c '^SRE_SANDBOX=' .state/service.env)" != 1 ]] || ! grep -Eq '^SRE_SANDBOX=[a-z][a-z0-9-]{0,47}$' .state/service.env; then
  echo 'Persist one explicit, unquoted SRE_SANDBOX=<qualified-name> in .state/service.env first.' >&2
  exit 1
fi
[[ "$PWD" != *[[:space:]%]* ]] || { echo 'Use a project path without whitespace or systemd specifiers.' >&2; exit 1; }
umask 077
operator=$(id -un)
operator_uid=$(id -u)
unit=/etc/systemd/system/sre-prepared-shutdown.service
if sudo -n test -e "$unit"; then
  sudo -n grep -Fxq "WorkingDirectory=$PWD" "$unit" || { echo 'A different deployment owns this shutdown unit.' >&2; exit 1; }
fi
cat > .state/sre-prepared-shutdown.service <<EOF
[Unit]
Description=Gracefully stop the SRE sandbox before host shutdown
Requires=docker.service user@$operator_uid.service
After=docker.service user@$operator_uid.service

[Service]
Type=oneshot
User=$operator
WorkingDirectory=$PWD
Environment=XDG_RUNTIME_DIR=/run/user/$operator_uid
EnvironmentFile=$PWD/.state/service.env
ExecStart=/bin/true
ExecStop=/bin/bash $PWD/scripts/stop-prepared-stack.sh
RemainAfterExit=yes
TimeoutStopSec=150
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
sudo -n install -m 644 .state/sre-prepared-shutdown.service "$unit"
sudo -n systemctl daemon-reload
sudo -n systemd-analyze verify "$unit"
sudo -n systemctl enable --now sre-prepared-shutdown.service
echo 'Graceful shutdown armed before Docker and the user manager. Qualify a controlled reboot.'
