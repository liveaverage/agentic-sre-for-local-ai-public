#!/usr/bin/env python3
"""Scan tracked working files and reachable Git history; keep redacted evidence private."""
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    os.umask(0o077)
    scanner = shutil.which('gitleaks')
    if not scanner:
        raise SystemExit('Install Gitleaks, then rerun: python3 scripts/audit-source.py')
    state = ROOT / '.state'
    if state.is_symlink():
        raise SystemExit('Refusing a symlinked evidence directory.')
    state.mkdir(mode=0o700, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix='source-audit-', dir=state))
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
    names = [name for name in names if name]
    summary = {'revision': revision, 'started_at': time.time(), 'tracked_files': len(names),
               'scanner': subprocess.check_output([scanner, 'version'], text=True).strip(),
               'scope': 'Tracked working files and all locally reachable branches/tags; fetch before scanning.',
               'scans': []}
    with tempfile.TemporaryDirectory(prefix='sre-source-audit-') as temporary:
        snapshot = Path(temporary)
        for name in names:
            source = ROOT / name
            if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(ROOT):
                raise SystemExit('Tracked source must contain only regular files within the checkout.')
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        for label, args in [('history', ['git', '--log-opts=--all --full-history', str(ROOT)]),
                            ('tracked-files', ['dir', str(snapshot)])]:
            report = evidence / (label + '.json')
            command = [scanner, *args, '--config', str(ROOT / '.gitleaks.toml'), '--redact=100',
                       '--ignore-gitleaks-allow', '--no-banner', '--no-color',
                       '--report-format', 'json', '--report-path', str(report)]
            with (evidence / (label + '.log')).open('w') as log:
                result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                        timeout=180, check=False)
            findings = json.loads(report.read_text()) if report.exists() else None
            summary['scans'].append({'scope': label, 'exit_code': result.returncode,
                                     'findings': len(findings) if findings is not None else None})
    summary['passed'] = all(s['exit_code'] == 0 and s['findings'] == 0 for s in summary['scans'])
    summary['completed_at'] = time.time()
    (evidence / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({**summary, 'private_evidence': str(evidence)}))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
