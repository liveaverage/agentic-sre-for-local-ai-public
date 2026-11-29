#!/usr/bin/env python3
"""Create an allowlisted source handoff without runtime state, credentials or generated media."""
import hashlib
import io
import json
import subprocess
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = ['.gitignore','README.md','THIRD-PARTY.md','pyproject.toml','deploy','docs','scripts','src','tests','web']


def main():
    if (ROOT/'.git').exists():
        names = subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z','--',*ALLOWED], cwd=ROOT).decode().split('\0')
    else:
        # A deployed source archive need not contain Git metadata to be shared again.
        names = [str(p.relative_to(ROOT)) for name in ALLOWED
                 for p in ((ROOT/name).rglob('*') if (ROOT/name).is_dir() else [ROOT/name])]
    selected = []
    for name in sorted(set(n for n in names if n)):
        p=ROOT/name
        if p.is_symlink() or not p.is_file() or (name != '.gitignore' and any(part.startswith('.') or part in ['__pycache__','node_modules'] for part in Path(name).parts)):
            continue
        # The image digest lock is deployment source, not a runtime secret file.
        if p.suffix == '.pyc' or (p.suffix == '.env' and name != 'deploy/images.lock.env') or p.name == '.DS_Store':
            continue
        selected.append((name,p.read_bytes(),p.stat().st_mode & 0o777))
    stamp=time.strftime('%Y%m%d-%H%M%S',time.gmtime())
    output=ROOT/'dist'/f'agentic-sre-for-local-ai-source-{stamp}.tar.gz'
    output.parent.mkdir(exist_ok=True)
    manifest={name:hashlib.sha256(data).hexdigest() for name,data,_ in selected}
    manifest_bytes=(json.dumps({'scope':'Source includes fresh Spark/runtime/model installer; no weights or credentials. Clean-target physical qualification pending.','sha256':manifest},indent=2)+'\n').encode()
    with tarfile.open(output,'x:gz') as archive:
        for name,data,mode in selected+[('HANDOFF-MANIFEST.json',manifest_bytes,0o644)]:
            entry=tarfile.TarInfo('sre-on-local-ai/'+name);entry.size=len(data);entry.mode=0o755 if mode & 0o111 else 0o644
            entry.mtime=0;archive.addfile(entry,io.BytesIO(data))
    digest=hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(output.suffix+'.sha256').write_text(digest+'  '+output.name+'\n')
    print(json.dumps({'path':str(output),'files':len(selected),'sha256':digest}))


if __name__=='__main__':main()
