#!/usr/bin/env bash
# Host prerequisites only. Called after the fresh-target/ownership checks, never on a live booth.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
# Fail before package changes on unknown releases; never install Noble packages on Resolute.
ubuntu_codename=$(python3 scripts/provision-spark.py --ubuntu-codename)
sudo -n true
sudo -n apt-get update
sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  python3 python3-venv python3-pip git curl ca-certificates gnupg openssl xz-utils \
  build-essential pkg-config snapd iproute2 dbus-user-session uidmap
sudo -n systemctl enable --now snapd.socket
sudo -n systemctl start snapd.service
if ! command -v docker >/dev/null || ! systemctl cat docker.service >/dev/null 2>&1; then
  # Install from Docker's signed Ubuntu repository. Do not remove conflicting user packages.
  sudo -n install -m 0755 -d /etc/apt/keyrings
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    https://download.docker.com/linux/ubuntu/gpg -o .state/docker.asc
  sudo -n install -m 0644 .state/docker.asc /etc/apt/keyrings/sre-docker.asc
  printf 'deb [arch=arm64 signed-by=/etc/apt/keyrings/sre-docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' "$ubuntu_codename" > .state/docker.list
  sudo -n install -m 0644 .state/docker.list /etc/apt/sources.list.d/sre-docker.list
  sudo -n apt-get update
  sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
sudo -n systemctl enable --now docker.service
if ! sudo -n docker compose version >/dev/null 2>&1; then
  sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends docker-compose-v2
fi
if ! command -v nvidia-ctk >/dev/null; then
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    https://nvidia.github.io/libnvidia-container/gpgkey -o .state/nvidia-container.asc
  gpg --batch --yes --dearmor -o .state/nvidia-container.gpg .state/nvidia-container.asc
  sudo -n install -m 0644 .state/nvidia-container.gpg /etc/apt/keyrings/sre-nvidia-container.gpg
  # shellcheck disable=SC2016 # APT expands $(ARCH); this shell must retain it literally.
  printf '%s\n' 'deb [signed-by=/etc/apt/keyrings/sre-nvidia-container.gpg] https://nvidia.github.io/libnvidia-container/stable/deb/$(ARCH) /' > .state/nvidia-container.list
  sudo -n install -m 0644 .state/nvidia-container.list /etc/apt/sources.list.d/sre-nvidia-container.list
  sudo -n apt-get update
  toolkit_version=$(python3 -c 'import json; print(json.load(open("deploy/launchable/runtime-lock.json"))["toolkit_package_version"])')
  sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    "nvidia-container-toolkit=$toolkit_version" "nvidia-container-toolkit-base=$toolkit_version" \
    "libnvidia-container-tools=$toolkit_version" "libnvidia-container1=$toolkit_version"
fi
if ! sudo -n docker info --format '{{json .Runtimes}}' | python3 -c 'import json,sys; sys.exit(0 if "nvidia" in json.load(sys.stdin) else 1)'; then
  [[ -z "$(sudo -n docker ps -q)" ]] || { echo 'Refusing to restart Docker while containers are running.' >&2; exit 1; }
  sudo -n nvidia-ctk runtime configure --runtime=docker
  sudo -n systemctl restart docker.service
fi
if ! id -nG | tr ' ' '\n' | grep -qx docker; then
  sudo -n usermod -aG docker "$(id -un)"
fi
sudo -n loginctl enable-linger "$(id -un)"
sudo -n systemctl start "user@$(id -u).service"
echo 'Host packages prepared; GPU driver and firmware were retained.'
