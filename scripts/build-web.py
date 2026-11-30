#!/usr/bin/env python3
"""Bundle these small native JS modules without adding a frontend toolchain."""

from pathlib import Path

root = Path(__file__).resolve().parents[1] / "web/assets"
common = (root / "common.js").read_text().replace("export ", "")
for name in ["display", "admin", "guest"]:
    source = (root / f"{name}.js").read_text().splitlines()
    if not source[0].startswith("import ") or not source[0].endswith("'./common.js';"):
        raise ValueError("Unexpected module structure; do not silently produce an incomplete bundle.")
    extra = ""
    start = 1
    if name == "display":
        if source[1] != "import {FlowMotion} from './flow-motion.js';":
            raise ValueError("Unexpected display motion module import")
        extra = (root / "flow-motion.js").read_text().replace("export ", "")
        if source[2] != "import {PolicyView} from './policy-view.js';":
            raise ValueError("Unexpected display policy module import")
        policy = (root / 'policy-view.js').read_text().splitlines()
        if policy[0] != "import {$,text,show,node,api} from './common.js';":
            raise ValueError('Unexpected policy view dependency')
        extra += '\n' + '\n'.join(policy[1:]).replace('export ', '')
        start = 3
    if name == "guest":
        if source[1] != "import {setupQrScanner} from './qr-scanner.js';":
            raise ValueError("Unexpected guest QR scanner dependency")
        extra = (root / 'qr-scanner.js').read_text().replace('export ', '')
        start = 2
    (root / f"{name}.bundle.js").write_text("(()=>{\n" + common + "\n" + (extra + "\n" if extra else "") + "\n".join(source[start:]) + "\n})();\n")
