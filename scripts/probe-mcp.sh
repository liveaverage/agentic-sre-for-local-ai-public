#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${SRE_MCP_PYTHON:?Set the absolute path to the prepared host-side Hermes Python runtime containing MCP 2.}"
[[ "$SRE_MCP_PYTHON" == /* && -x "$SRE_MCP_PYTHON" ]] || {
  echo 'SRE_MCP_PYTHON must name an existing, executable Python interpreter.' >&2
  exit 1
}
exec "$SRE_MCP_PYTHON" scripts/probe-mcp.py
