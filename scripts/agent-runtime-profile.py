#!/usr/bin/env python3
"""Record a qualified executable profile once, then reject drift before boot recovery."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "3554955b1c11411e4887ea7c5f7c3392dae264e2"


def profile():
    source = Path(os.environ.get("SRE_NEMOCLAW_ROOT", ROOT / ".state/nemoclaw-runtime")).resolve()
    commit = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if commit != COMMIT:
        raise RuntimeError("The prepared recovery profile requires the pinned NemoClaw source.")
    subprocess.run(["git", "-C", str(source), "diff", "--quiet", "HEAD", "--", "src"], check=True)
    if subprocess.check_output(["git", "-C", str(source), "ls-files", "--others", "--exclude-standard", "src"]):
        raise RuntimeError("Untracked source requires runtime requalification.")
    if not (source / "dist/lib/onboard.js").is_file():
        raise RuntimeError("The prepared compiled gateway recovery module is missing.")
    executables = {}
    for name in ["node", "nemohermes", "openshell", "openshell-gateway", "openshell-sandbox"]:
        found = shutil.which(name)
        if not found:
            raise RuntimeError("A prepared runtime executable is missing: " + name)
        executables[name] = str(Path(found).resolve())
    files = set(Path(p) for p in executables.values())
    files.update(p for p in (source / "dist").rglob("*") if p.is_file())
    for name in ["package.json", "package-lock.json", "pnpm-lock.yaml"]:
        if (source / name).is_file():
            files.add(source / name)
    hashes = {}
    for path in sorted(files):
        with path.open("rb") as stream:
            hashes[str(path)] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"source": str(source), "commit": commit, "executables": executables, "sha256": hashes}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["record", "verify"])
    args = parser.parse_args()
    os.umask(0o077)
    target = ROOT / ".state/prepared-agent-runtime.json"
    current = profile()
    if args.mode == "record":
        # Explicit recording follows actual runtime qualification. Never bless drift on boot.
        with target.open("x") as stream:
            json.dump(current, stream, indent=2)
        target.chmod(0o600)
        print("Prepared executable profile recorded; future startup verifies these exact files.")
    else:
        if json.loads(target.read_text()) != current:
            raise RuntimeError("Prepared runtime files or executable selection changed; requalify before recovery.")
        print("Prepared executable profile verified.")


if __name__ == "__main__":
    main()
