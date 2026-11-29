#!/usr/bin/env bash
# VM startup script for an enrolled, owned Spark. Set a public repo and full commit.
set -euo pipefail
umask 077

if [[ $(id -u) == 0 || $(uname -s) != Linux || $(uname -m) != aarch64 ]]; then
  echo 'Run as the non-root deployment owner on an ARM64 Linux DGX Spark.' >&2
  exit 1
fi
source_repo=${SRE_SOURCE_REPOSITORY:-}
source_rev=${SRE_SOURCE_REVISION:-}
if [[ ! $source_repo =~ ^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git$ ||
      ! $source_rev =~ ^[a-f0-9]{40}$ ]]; then
  echo 'Supply the public GitHub HTTPS clone URL and a full source commit.' >&2
  exit 1
fi
if [[ ${SRE_ACCEPT_THIRD_PARTY_SOFTWARE:-} != 1 ]]; then
  echo 'Review the upstream software notices before accepting installation.' >&2
  exit 1
fi
command -v git >/dev/null || { echo 'Install Git on the host before launch.' >&2; exit 1; }

destination="$HOME/agentic-sre-for-local-ai"
if [[ -e $destination || -L $destination ]]; then
  echo 'The checkout already exists. Use a clean host or run the existing setup.sh.' >&2
  exit 1
fi
staging=$(mktemp -d "$HOME/.sre-source.XXXXXX")
trap 'rm -rf -- "$staging"' EXIT
(
  unset SRE_BREV_API_KEY BREV_API_KEY HF_TOKEN
  export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
  git -C "$staging" init --quiet
  git -C "$staging" remote add origin "$source_repo"
  git -C "$staging" fetch --quiet --no-tags --depth=1 origin "$source_rev"
  [[ $(git -C "$staging" rev-parse FETCH_HEAD) == "$source_rev" ]]
  git -C "$staging" -c core.hooksPath=/dev/null checkout --quiet --detach "$source_rev"
)
mv -T --no-clobber -- "$staging" "$destination"
if [[ -e $staging ]]; then
  echo 'Another process created the checkout. The existing directory was preserved.' >&2
  exit 1
fi
trap - EXIT
cd "$destination"
exec bash deploy/launchable/setup.sh
