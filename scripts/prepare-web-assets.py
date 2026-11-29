#!/usr/bin/env python3
"""Fetch pinned upstream web dependencies on first setup and verify them on reuse."""

import argparse
import base64
import hashlib
import io
import json
import os
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".state/web-assets"
GSAP = "https://registry.npmjs.org/gsap/-/gsap-3.15.1.tgz"
GSAP_SHA512 = "63yjWRFWj3QRP1UOuD8kcidCcy3nxb1mMRpwHr/xJRvPfm9GtWOXFAYUiL0ro1fgPq2nY53LR+98pAgy9BumBg=="
LOCALE = ("https://raw.githubusercontent.com/requarks/wiki-locales-v2/"
          "6ec19b85125bcc6b97b4ac1de0fbf7a048a7c6fc/en.json")
LOCALE_SHA256 = "48c96b34a58126b7012a8731a7a654a837d4925a86d4bf2d1ba64da2a2f5463f"
ANIMATION_FILES = {
    "gsap.min.js": "3d1bea374ab1b703cc5c4105358eec63c4465efdc573931dc116e34a0a190c1b",
    "MotionPathPlugin.min.js": "695284c76e8a558f37ffd45a98ea790ccc6769d636e53a86406e457b248108d4",
}


def download(url, maximum):
    with urllib.request.urlopen(url, timeout=30) as response:
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("Web dependency exceeds its size limit.")
    return data


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def verified(path, expected):
    return path.is_file() and sha256(path.read_bytes()) == expected


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = path.with_suffix(path.suffix + ".tmp")
    partial.write_bytes(data)
    partial.replace(path)


def wiki_locale(raw):
    nested = {}
    for name, value in json.loads(raw).items():
        namespace, key = name.split(":", 1)
        node = nested.setdefault(namespace, {})
        *parents, leaf = key.split(".")
        for parent in parents:
            node = node.setdefault(parent, {})
        node[leaf] = value
    return (json.dumps(nested, ensure_ascii=False) + "\n").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    locale_source = CACHE / "wiki-en.upstream.json"
    animation = CACHE / "gsap"
    has_locale = verified(locale_source, LOCALE_SHA256)
    has_animation = all(verified(animation / name, digest) for name, digest in ANIMATION_FILES.items())
    if args.offline and not (has_locale and has_animation):
        raise SystemExit("Web asset cache is missing or damaged. Rebuild it with an online setup.")
    if not has_locale:
        raw = download(LOCALE, 1024 * 1024)
        if sha256(raw) != LOCALE_SHA256:
            raise ValueError("Wiki.js locale hash mismatch.")
        save(locale_source, raw)
    if not has_animation:
        raw = download(GSAP, 4 * 1024 * 1024)
        if hashlib.sha512(raw).digest() != base64.b64decode(GSAP_SHA512):
            raise ValueError("GSAP package hash mismatch.")
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
            for name, digest in ANIMATION_FILES.items():
                member = archive.getmember("package/dist/" + name)
                if not member.isfile() or member.size > 1024 * 1024:
                    raise ValueError("Unexpected GSAP archive member.")
                data = archive.extractfile(member).read()
                if sha256(data) != digest:
                    raise ValueError("GSAP file hash mismatch.")
                save(animation / name, data)
    save(CACHE / "wiki-en.json", wiki_locale(locale_source.read_bytes()))


if __name__ == "__main__":
    main()
