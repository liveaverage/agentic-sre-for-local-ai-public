#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Install Python 3.11 or newer before bootstrap.' >&2; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11 or newer is required"'
command -v docker >/dev/null || { echo 'Docker with Compose is required.' >&2; exit 1; }
docker info >/dev/null
docker compose version >/dev/null
offline=0
if [[ "${1:-}" == '--offline' ]]; then offline=1; elif [[ $# -gt 0 ]]; then echo 'Usage: bootstrap.sh [--offline]' >&2; exit 2; fi
mkdir -p .state
assets_args=()
if [[ "$offline" == 1 ]]; then assets_args+=(--offline); fi
python3 scripts/prepare-web-assets.py "${assets_args[@]}"
if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv; fi
if ! .venv/bin/python -m pip --version >/dev/null 2>&1; then .venv/bin/python -m ensurepip --upgrade >.state/ensurepip.log 2>&1; fi
if [[ "$offline" == 1 ]]; then
  .venv/bin/python -m pip install --no-index --find-links .state/wheels --require-hashes -r deploy/requirements.lock >.state/install.log 2>&1
else
  .venv/bin/python -m pip install --require-hashes -r deploy/requirements.lock >.state/install.log 2>&1
fi
# The source package is local and requires no build or registry access at runtime.
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
.venv/bin/python scripts/build-web.py
if [[ "${SRE_RUNTIME:-docker}" == kubernetes ]]; then
  if [[ "$offline" == 1 ]]; then scripts/setup-microk8s.sh --offline; else scripts/setup-microk8s.sh; fi
fi
while IFS='=' read -r name image; do
  [[ "$name" == *_IMAGE ]] || continue
  # Kubernetes caches application images in containerd; Docker still hosts the private TLS proxies.
  if [[ "${SRE_RUNTIME:-docker}" == kubernetes && "$name" != NGINX_IMAGE ]]; then continue; fi
  if ! docker image inspect "$image" >/dev/null 2>&1; then
    [[ "$offline" == 0 ]] || { echo "Missing cached application image: $name" >&2; exit 1; }
    docker pull "$image" > ".state/pull-${name}.log" 2>&1
  fi
done < deploy/images.lock.env
.venv/bin/python scripts/configure-agent.py
if [[ "${SRE_RUNTIME:-docker}" != kubernetes ]]; then
  for ((lane=1; lane<=${SRE_LANES:-1}; lane++)); do
    .venv/bin/python -m local_sre.cli seed --lane "lane-${lane}" > ".state/seed-lane-${lane}.log" 2>&1
  done
fi
echo 'Application prepared. Presenter credential: .state/presenter-password (created on first controller start).'
echo 'Configure the isolated agent per deploy/agent/README.md, then run scripts/start.sh.'
