#!/usr/bin/env bash
# Temporary host-wide WAN isolation for physical qualification, never normal booth startup.
# Install only with the dedicated root-owned config and persistent rollback timer in the runbook.
set -euo pipefail
[[ "$EUID" == 0 ]] || { echo 'Root is required for the qualification firewall.' >&2; exit 1; }
[[ $# == 1 && "$1" =~ ^(check|on|off)$ ]] || { echo 'Usage: qualification-network-guard.sh check|on|off' >&2; exit 2; }
chain=SREQUALOFFLINE
marker=/run/sre-offline-qualification
preflight_dir=/var/lib/sre-offline-qualification
preflight="$preflight_dir/config.sha256"

restore() {
  if [[ -d "$marker" && ! -L "$marker" && "$(stat -c '%u:%a' "$marker")" == 0:700 ]]; then
    if command -v nft >/dev/null && nft list table inet "$chain" >/dev/null 2>&1; then
      nft delete table inet "$chain"
    fi
    # Also support cleanup of this exercise's preceding iptables implementation.
    for table in iptables ip6tables; do
      for hook in OUTPUT FORWARD; do
        while "$table" -w 5 -C "$hook" -j "$chain" 2>/dev/null; do
          "$table" -w 5 -D "$hook" -j "$chain"
        done
      done
      if "$table" -w 5 -S "$chain" >/dev/null 2>&1; then
        "$table" -w 5 -F "$chain"
        "$table" -w 5 -X "$chain"
      fi
    done
    if [[ -f "$marker/rules.nft" && ! -L "$marker/rules.nft" ]]; then unlink "$marker/rules.nft"; fi
    rmdir "$marker"
  fi
  if [[ -f "$preflight" && ! -L "$preflight" && "$(stat -c '%u:%a' "$preflight")" == 0:600 ]]; then
    unlink "$preflight"
  fi
  systemctl disable sre-offline-qualification.service sre-offline-rollback.timer >/dev/null
  echo 'Qualification WAN filter removed; previous firewall rules preserved.'
}

if [[ "$1" == off ]]; then restore; exit; fi
command -v python3 >/dev/null || { echo 'Python is required to validate the recovery target.' >&2; exit 1; }
command -v nft >/dev/null || { echo 'nftables is required for independent egress isolation.' >&2; exit 1; }
nft list tables >/dev/null
config=/etc/sre-offline-qualification.env
[[ -f "$config" && ! -L "$config" && "$(stat -c '%u:%a' "$config")" == 0:600 ]] || {
  echo 'Expected dedicated root-owned qualification config (0600).' >&2; exit 1;
}
# shellcheck source=/dev/null
source "$config"
export SRE_QUAL_CLIENT SRE_QUAL_UPLINKS SRE_QUAL_DHCP
export SRE_QUAL_MODE="$1"
python3 - <<'PY'
import ipaddress
import os
import re
import subprocess
import json

peer = ipaddress.IPv4Address(os.environ['SRE_QUAL_CLIENT'])
assert peer.is_private and not peer.is_loopback and not peer.is_unspecified
dhcp = ipaddress.IPv4Address(os.environ['SRE_QUAL_DHCP'])
assert dhcp.is_private and not dhcp.is_loopback and not dhcp.is_unspecified
interfaces = os.environ['SRE_QUAL_UPLINKS'].split()
assert interfaces and all(re.fullmatch(r'[A-Za-z0-9_.-]{1,15}', i) for i in interfaces)
if os.environ['SRE_QUAL_MODE'] == 'check':
    for address in [peer, dhcp]:
        routes = json.loads(subprocess.check_output(['ip', '-j', 'route', 'get', str(address)], text=True))
        assert len(routes) == 1 and routes[0]['dev'] in interfaces and not routes[0].get('gateway'), 'Recovery SSH and DHCP must be directly on the local link'
PY
fingerprint=$(sha256sum "$config" | cut -d ' ' -f 1)
if [[ "$1" == check ]]; then
  if [[ ! -e "$preflight_dir" ]]; then mkdir -m 700 "$preflight_dir"; fi
  [[ -d "$preflight_dir" && ! -L "$preflight_dir" && "$(stat -c '%u:%a' "$preflight_dir")" == 0:700 ]] || exit 1
  [[ ! -L "$preflight" ]] || exit 1
  umask 077
  printf '%s\n' "$fingerprint" > "$preflight"
  chmod 600 "$preflight"
  echo 'Live topology checked; exact config recorded for pre-network boot installation.'
  exit
fi
[[ -f "$preflight" && ! -L "$preflight" && "$(stat -c '%u:%a' "$preflight")" == 0:600 && "$(cat "$preflight")" == "$fingerprint" ]] || {
  echo 'Run live qualification preflight before arming this exact configuration.' >&2; exit 1;
}
[[ "$(systemctl show sre-offline-rollback.timer --property=SubState --value)" == waiting ]] || {
  echo 'Arm and verify the persistent automatic rollback timer first.' >&2; exit 1;
}
for table in iptables ip6tables; do
  if "$table" -w 5 -S "$chain" >/dev/null 2>&1; then
    echo 'Qualification chain already exists; reconcile its owner before proceeding.' >&2; exit 1
  fi
done
if nft list table inet "$chain" >/dev/null 2>&1; then
  echo 'Qualification table already exists; reconcile its owner before proceeding.' >&2; exit 1
fi
mkdir -m 700 "$marker"
trap 'restore' ERR
umask 077
# A separate late postrouting hook sees host and container traffic after final routing/NAT.
# Docker/overlay ACCEPT rules in their own filter chains cannot bypass this table's DROP.
# Local service DNAT has its final output interface here, so it needs no broad private-IP exception.
cat > "$marker/rules.nft" <<EOF
add table inet $chain
add chain inet $chain egress { type filter hook postrouting priority 200; policy accept; }
add rule inet $chain egress ip daddr $SRE_QUAL_CLIENT tcp sport 22 counter accept
add rule inet $chain egress ip daddr 255.255.255.255 udp sport 68 udp dport 67 counter accept
add rule inet $chain egress ip daddr $SRE_QUAL_DHCP udp sport 68 udp dport 67 counter accept
EOF
for interface in $SRE_QUAL_UPLINKS; do
  printf 'add rule inet %s egress oifname "%s" counter drop\n' "$chain" "$interface" >> "$marker/rules.nft"
done
nft --check --file "$marker/rules.nft"
nft --file "$marker/rules.nft"
trap - ERR
echo 'WAN isolated on the recorded uplinks; only direct recovery SSH is excepted.'
