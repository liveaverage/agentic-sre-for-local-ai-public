#!/usr/bin/env bash
# Single fresh-Spark entry point; also the VM-mode Brev Launchable setup script.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
case "${1:-}" in
  --help|-h)
    echo 'Usage: bash deploy/launchable/setup.sh [--plan]'
    echo 'Fresh Ubuntu 24.04 or 26.04 DGX Spark: set SRE_ACCEPT_THIRD_PARTY_SOFTWARE=1 before installation.'
    echo 'An existing prepared deployment is verified and started; it is never reinstalled.'
    exit 0 ;;
  --plan)
    command -v python3 >/dev/null || { echo 'Python 3.11+ is required to show the plan.' >&2; exit 1; }
    exec python3 scripts/provision-spark.py --plan ;;
  '') ;;
  *) echo 'Usage: setup.sh [--plan]' >&2; exit 2 ;;
esac
[[ "$(uname -s)" == Linux && "$(uname -m)" == aarch64 ]] || {
  echo 'Fresh installation targets Ubuntu 24.04 or 26.04 aarch64 DGX Spark. Use --plan for a read-only overview.' >&2; exit 1;
}
# Run as the deployment owner, including in setup runners that initially invoke root.
if [[ $(id -u) == 0 ]]; then
  install_user="${SRE_INSTALL_USER:-${SUDO_USER:-}}"
  if [[ -z "$install_user" || "$install_user" == root ]] || ! id "$install_user" >/dev/null 2>&1; then
    echo 'Set SRE_INSTALL_USER to an existing non-root deployment account when running as root.' >&2; exit 1
  fi
  exec sudo -H -u "$install_user" --preserve-env=SRE_ACCEPT_THIRD_PARTY_SOFTWARE,SRE_LANES,SRE_PUBLIC_URL,SRE_MANAGEMENT_URL,SRE_BREV_BIND,SRE_PRESERVE_LAUNCHPAD_PROXY,SRE_BREV_AUTO_LINKS,SRE_BREV_API_KEY,SRE_BREV_AUTHORIZED_EMAILS,SRE_BREV_ROUTE_PREFIX,HF_TOKEN \
    bash "$PWD/deploy/launchable/setup.sh"
fi
sudo -n true || { echo 'The deployment owner needs noninteractive sudo for host provisioning.' >&2; exit 1; }
if ! command -v python3 >/dev/null; then
  sudo -n apt-get update
  sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 python3-venv
fi
python3 -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ is required"'
export PATH="$PWD/.state/bin:$HOME/.local/bin:$PATH"
exec python3 scripts/provision-spark.py
