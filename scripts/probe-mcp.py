#!/usr/bin/env python3
"""Check the real private broker using the MCP 2 client from the Hermes runtime.

This performs a handshake, lists tools and checks rejected calls. It does not
create an agent job, run inference or mutate an application scenario.
"""

import asyncio
import importlib.metadata
import json
import logging
import os
from pathlib import Path
import secrets
import time

ROOT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("SRE_STATE_DIR", ROOT / ".state")).resolve()
EXPECTED_TOOLS = {"inspect_portal", "read_recovery_knowledge", "propose_repair"}


async def probe():
    try:
        import httpx2
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
    except ImportError:
        raise SystemExit("Run this probe with the prepared Hermes Python runtime containing MCP 2.") from None

    version = importlib.metadata.version("mcp")
    if version.split(".")[0] != "2":
        raise SystemExit("This probe targets the MCP 2 client used by the inspected Hermes runtime.")
    key = (STATE / "tools-key").read_text().strip()
    if len(key) < 32:
        raise SystemExit("The private broker credential is missing or invalid.")
    async with httpx2.AsyncClient(
        headers={"Authorization": "Bearer " + key}, trust_env=False, timeout=10
    ) as http:
        async with streamable_http_client("http://127.0.0.1:8090/mcp", http_client=http) as streams:
            async with ClientSession(streams[0], streams[1], read_timeout_seconds=10) as session:
                initialized = await session.initialize()
                await session.send_ping()
                inventory = await session.list_tools()
                tools = {tool.name for tool in inventory.tools}
                if tools != EXPECTED_TOOLS:
                    raise RuntimeError("The real broker advertised an unexpected tool inventory.")
                unauthorized = await session.call_tool(
                    "inspect_portal", {"run_nonce": secrets.token_urlsafe(32)}
                )
                if not unauthorized.is_error:
                    raise RuntimeError("The broker accepted a tool call without an active agent job.")
                shell = await session.call_tool("shell", {"command": "id"})
                if not shell.is_error:
                    raise RuntimeError("The broker accepted an out-of-contract tool.")
                result = {
                    "verified_at": time.time(),
                    "mcp_client_version": version,
                    "protocol_version": initialized.protocol_version,
                    "server": initialized.server_info.name,
                    "tools": sorted(tools),
                    "unbound_run_denied": True,
                    "shell_tool_denied": True,
                    "scope": "Real MCP transport and authorization denial only. No inference, sandbox-policy or Spark qualification.",
                }
    receipt = STATE / "mcp-transport-receipt.json"
    descriptor = os.open(receipt, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(json.dumps(result))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(probe())
