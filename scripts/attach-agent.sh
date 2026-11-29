#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
command -v nemohermes >/dev/null || { echo 'Install and onboard pinned NemoClaw first; see deploy/agent/README.md.' >&2; exit 1; }
: "${SRE_SANDBOX:?Set the newly created dedicated demo sandbox name.}"
export NEMOCLAW_DISABLE_TELEMETRY=1
private_ip=$(cat .state/tls/private-ip)
nemohermes "$SRE_SANDBOX" config set --key platform_toolsets --value '{"api_server":["mcp-sre"],"cli":["mcp-sre"]}' --config-accept-new-path > .state/toolsets-set.log 2>&1
# Provider selection can regenerate Hermes' physical search setting independently of
# the registry's direct-disclosure flag. Expose the three actual MCP schemas, not wrappers.
nemohermes "$SRE_SANDBOX" config set --key tools.tool_search.enabled --value '"off"' --config-accept-new-path > .state/tool-disclosure-set.log 2>&1
nemohermes "$SRE_SANDBOX" config set --key agent.max_turns --value 8 --config-accept-new-path > .state/turn-limit-set.log 2>&1
nemohermes "$SRE_SANDBOX" config set --key agent.disabled_toolsets --value '["web","browser","terminal","file","code_execution","vision","image_gen","skills","todo","memory","session_search","delegation","cronjob","audio","nemoclaw"]' --config-accept-new-path > .state/builtin-denial-set.log 2>&1
nemohermes "$SRE_SANDBOX" gateway restart > .state/gateway-restart.log 2>&1
# Configure non-MCP settings before registering managed MCP. A generic config write cannot
# safely edit the independently sealed mcp_servers tree; the broker itself advertises exactly 3 tools.
SRE_MCP_TOKEN=$(cat .state/tools-key)
export SRE_MCP_TOKEN
nemohermes "$SRE_SANDBOX" mcp add sre --url "https://${private_ip}:9443/mcp" --env SRE_MCP_TOKEN --trusted-private-host "$private_ip" > .state/mcp-add.log 2>&1
unset SRE_MCP_TOKEN
nemohermes "$SRE_SANDBOX" mcp status sre --json > .state/mcp-status.json
nemohermes "$SRE_SANDBOX" config get --format json > .state/hermes-config-sanitized.json
nemohermes "$SRE_SANDBOX" inference get > .state/inference-route.txt
echo 'Managed MCP attached and tool restriction requested. Complete live qualification before admission.'
