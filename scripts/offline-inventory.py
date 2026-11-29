#!/usr/bin/env python3
import hashlib
import json
import platform
import subprocess

from local_sre.settings import ROOT, Settings

files = [
    *sorted((ROOT / ".state/web-assets").rglob("*")),
    *sorted((ROOT / "web/assets").rglob("*")),
    *sorted((ROOT / ".state/wheels").glob("*.whl")),
]
manifest = {
    str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()
}
images = []
settings = Settings.environment()
cached = None
if settings.runtime_backend == "kubernetes":
    cached = set(
        subprocess.check_output(
            ["sudo", "-n", "microk8s", "ctr", "image", "ls", "-q"], text=True
        ).splitlines()
    )
for line in (ROOT / "deploy/images.lock.env").read_text().splitlines():
    if "_IMAGE=" not in line:
        continue
    image = line.split("=", 1)[1]
    if cached is None:
        subprocess.run(["docker", "image", "inspect", image], check=True, stdout=subprocess.DEVNULL)
    elif image not in cached:
        raise SystemExit("A required application image is missing from the target containerd cache.")
    images.append(image)
report = {
    "platform": platform.platform(),
    "architecture": platform.machine(),
    "application_runtime": settings.runtime_backend,
    "images": images,
    "files": manifest,
    "scope": "Cache inventory only; not proof of offline model execution or restart.",
}
(ROOT / ".state/offline-inventory.json").write_text(json.dumps(report, indent=2))
print(
    json.dumps(
        {"cached_files": len(manifest), "cached_application_images": len(images), "scope": report["scope"]}
    )
)
