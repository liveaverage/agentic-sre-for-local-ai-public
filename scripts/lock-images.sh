#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v docker >/dev/null || { echo 'Docker is required.' >&2; exit 1; }
mkdir -p deploy .state
lock_file=$(mktemp)
trap 'rm -f "$lock_file"' EXIT
for entry in 'WIKI_IMAGE ghcr.io/requarks/wiki:2.5.312' 'POSTGRES_IMAGE postgres:16-alpine' 'NGINX_IMAGE nginx:stable-alpine'; do
  read -r name image <<< "$entry"
  docker pull "$image" > ".state/pull-${name}.log" 2>&1
  resolved=$(docker image inspect "$image" --format '{{index .RepoDigests 0}}')
  [[ "$resolved" == *@sha256:* ]] || { echo "Digest missing for $image" >&2; exit 1; }
  printf '%s=%s\n' "$name" "$resolved" >> "$lock_file"
done
cp "$lock_file" deploy/images.lock.env
echo 'Locked application images in deploy/images.lock.env.'
