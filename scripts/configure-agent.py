#!/usr/bin/env python3
"""Prepare host-side broker credentials without changing a personal agent profile."""

import os
import secrets
from pathlib import Path

state = Path(__file__).resolve().parents[1] / ".state"
state.mkdir(exist_ok=True, mode=0o700)
path = state / "tools-key"
if not path.exists():
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(secrets.token_urlsafe(32) + "\n")
print("Host-side broker credential prepared. Configure managed MCP using deploy/agent/README.md.")
