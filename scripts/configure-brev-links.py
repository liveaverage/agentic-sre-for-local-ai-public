#!/usr/bin/env python3
"""Create two SSO-only Secure Links on this already-enrolled, freshly checked Spark.

Uses the supported Brev CLI, scopes every call to the exact local node ID and org,
and never stores its API key. Existing unrelated routes are never adopted or changed.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PORTS = {'participant': 8088, 'management': 8089}


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.chmod(0o600)
    temporary.replace(path)


def recipients(value):
    result = sorted(set(value.split(',')))
    if not 1 <= len(result) <= 10 or any(not re.fullmatch(r'[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}', item) for item in result):
        raise RuntimeError('Supply one to ten exact SRE_BREV_AUTHORIZED_EMAILS, separated by commas.')
    return result


def overlay_address(interfaces):
    addresses = [ipaddress.ip_address(item['local']) for interface in interfaces
                 if interface.get('ifname') == 'wt0' for item in interface.get('addr_info', [])
                 if item.get('family') == 'inet']
    if len(addresses) != 1 or addresses[0] not in ipaddress.ip_network('100.64.0.0/10'):
        raise RuntimeError('Brev Connect must provide exactly one wt0 CGNAT IPv4 before setup.')
    return str(addresses[0])


def origin(value):
    parsed = urllib.parse.urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.port not in [None, 443] or parsed.path not in ['', '/'] or parsed.query or parsed.fragment
            or not re.fullmatch(r'[a-z0-9.-]+', parsed.hostname)):
        raise RuntimeError('Brev did not return an exact HTTPS Secure Link origin.')
    return value.rstrip('/')


def checked_route(row, port, emails):
    if (not isinstance(row, dict) or row.get('destination_port') != port or row.get('protocol') != 'HTTP'
            or row.get('allow_public_unauthenticated') is not False
            or sorted(row.get('authorized_emails', [])) != emails
            or not isinstance(row.get('port_id'), str) or not re.fullmatch(r'[A-Za-z0-9-]{5,100}', row['port_id'])):
        raise RuntimeError('Secure Link readback does not match the exact port, SSO and recipient policy.')
    return {'port_id': row['port_id'], 'port': port, 'url': origin(row['endpoint'])}


class Brev:
    def __init__(self, node, organization, key, runner=subprocess.run, binary=None):
        self.node, self.organization, self.runner = node, organization, runner
        self.binary = binary or shutil.which('brev')
        if not self.binary or not key:
            raise RuntimeError('An enrolled Spark, current Brev CLI and SRE_BREV_API_KEY are required.')
        allowed = {'HOME', 'PATH', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'HTTPS_PROXY', 'HTTP_PROXY',
                   'NO_PROXY', 'https_proxy', 'http_proxy', 'no_proxy', 'SSL_CERT_FILE', 'SSL_CERT_DIR'}
        self.env = {k: v for k, v in os.environ.items() if k in allowed}
        self.env['BREV_API_KEY'] = key

    def call(self, args):
        result = self.runner([self.binary, *args, '--json'],
                             env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
        if result.returncode:
            # No raw CLI output: error responses can contain credentials or request metadata.
            raise RuntimeError(f'Brev port operation failed (exit {result.returncode}); no credential was logged.')
        try:
            return json.loads(result.stdout)
        except (ValueError, TypeError):
            raise RuntimeError('Brev returned an invalid port response.') from None

    def check_scope(self, name):
        # API-key auth forbids --org. Verify its server-resolved organization,
        # then target every port operation by the local registration's exact ID.
        rows = self.call(['ls', 'nodes'])
        if (not isinstance(rows, list) or not rows or len(rows) > 1000
                or any(not isinstance(row, dict) or row.get('org_id') != self.organization for row in rows)
                or not any(row.get('name') == name for row in rows)):
            raise RuntimeError('The Brev setup key does not resolve to this registered node organization.')

    def ports(self):
        rows = self.call(['ports', 'ls', self.node])
        if not isinstance(rows, list) or len(rows) > 100:
            raise RuntimeError('Unexpected node port inventory.')
        return rows

    def create(self, port, hostname, emails):
        args = ['ports', 'open', self.node, str(port), '--protocol', 'http', '--hostname', hostname]
        for email in emails:
            args.extend(['--authorize', email])
        return self.call(args)

    def close(self):
        self.env.pop('BREV_API_KEY', None)


def prepare(state, registration, interfaces, key, emails, prefix='sre', runner=subprocess.run, binary=None):
    if (state.is_symlink() or not state.is_dir() or state.stat().st_uid != os.getuid()
            or state.stat().st_mode & 0o022):
        raise RuntimeError('Secure Link state must be an existing, owned directory without foreign write access.')
    node, organization = registration.get('external_node_id', ''), registration.get('org_id', '')
    if (not re.fullmatch(r'extnode-[A-Za-z0-9]+', node) or not re.fullmatch(r'[A-Za-z0-9-]{3,100}', organization)
            or not re.fullmatch(r'[a-z][a-z0-9-]{0,27}', prefix)):
        raise RuntimeError('Invalid local registration identity or route prefix.')
    address = overlay_address(interfaces)
    receipt = state / 'brev-links.json'
    expected = {'version': 1, 'node': node, 'organization': organization, 'emails': emails, 'prefix': prefix}
    if receipt.is_symlink():
        raise RuntimeError('Refusing a symlinked Secure Link receipt.')
    if receipt.exists():
        if not receipt.is_file() or receipt.stat().st_uid != os.getuid() or receipt.stat().st_mode & 0o077:
            raise RuntimeError('Secure Link receipt must remain private to its owner.')
        saved = json.loads(receipt.read_text())
        if any(saved.get(k) != v for k, v in expected.items()):
            raise RuntimeError('Existing link ownership/settings differ; inspect before resuming.')
    else:
        saved = {**expected, 'links': {}, 'pending_port': None}
    client = Brev(node, organization, key, runner, binary)
    try:
        client.check_scope(registration.get('display_name', ''))
        rows = client.ports()
        # An unjournaled existing port may belong to another application, or be an
        # uncertain create from an interrupted request. Neither is safe to adopt.
        for port in PORTS.values():
            existing = [row for row in rows if row.get('destination_port') == port]
            known = next((item for item in saved['links'].values() if item['port'] == port), None)
            if len(existing) > 1 or (existing and (known is None or existing[0].get('port_id') != known['port_id'])):
                raise RuntimeError('An application port already exists without confirmed ownership; inspect it before retrying.')
            if known and not existing:
                raise RuntimeError('A previously created Secure Link was removed; no replacement was attempted.')
        if saved.get('pending_port'):
            # A previous command may have reached the control plane before the reply
            # was recorded. Keep evidence rather than guessing and duplicating it.
            raise RuntimeError('A prior Secure Link create has an uncertain outcome; reconcile its receipt first.')
        for kind, port in PORTS.items():
            if kind not in saved['links']:
                saved['pending_port'] = port
                save(receipt, saved)
                created = checked_route(client.create(port, prefix + '-' + kind, emails), port, emails)
                saved['links'][kind] = created
                saved['pending_port'] = None
                save(receipt, saved)
        fresh = client.ports()
        for kind, port in PORTS.items():
            matches = [row for row in fresh if row.get('port_id') == saved['links'][kind]['port_id']]
            if len(matches) != 1 or checked_route(matches[0], port, emails) != saved['links'][kind]:
                raise RuntimeError('Created Secure Link did not pass final scoped readback.')
        guest, management = saved['links']['participant']['url'], saved['links']['management']['url']
        if guest == management:
            raise RuntimeError('Participant and management routes must have distinct hostnames.')
        saved.update(status='sso_verified', bind=address)
        save(receipt, saved)
        return {'SRE_PUBLIC_URL': guest, 'SRE_MANAGEMENT_URL': management, 'SRE_BREV_BIND': address}
    finally:
        client.close()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify_sso(receipt):
    saved = json.loads(receipt.read_text())
    if saved.get('status') != 'sso_verified' or set(saved.get('links', {})) != set(PORTS):
        raise RuntimeError('No verified Secure Link receipt exists.')
    if len({origin(item['url']) for item in saved['links'].values()}) != 2:
        raise RuntimeError('The two Secure Link origins must remain distinct.')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    checks = {}
    for kind, item in saved['links'].items():
        url = origin(item['url'])
        try:
            with opener.open(urllib.request.Request(url + '/', headers={'Cookie': ''}), timeout=30):
                raise RuntimeError('Anonymous access did not require SSO; keep admission paused.')
        except urllib.error.HTTPError as response:
            target = urllib.parse.urlsplit(urllib.parse.urljoin(url, response.headers.get('Location', '')))
            status = response.code
            edge_blocked = (status == 403 and response.headers.get('Server', '').lower() == 'cloudflare'
                            and response.read(64).strip() == b'error code: 1010')
            response.close()
            if edge_blocked:
                # Browser-integrity filtering is not proof of an SSO challenge.
                # Do not spoof a browser or mark this external check qualified.
                checks[kind] = 'edge_filter_blocked_browser_check_required'
                continue
            if (status not in [302, 303, 307] or target.scheme != 'https'
                    or target.netloc != urllib.parse.urlsplit(url).netloc or target.path != '/.pomerium/sign_in'):
                raise RuntimeError('Secure Link did not redirect an anonymous request to SSO.') from None
            checks[kind] = 'anonymous_sso_redirect_verified'
    return {'anonymous_sso_redirects_verified': all(v == 'anonymous_sso_redirect_verified' for v in checks.values()),
            'checks': checks, 'authenticated_phone_flow': 'requires separate browser qualification'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    state = ROOT / '.state'
    if args.verify:
        result = verify_sso(state / 'brev-links.json')
        save(state / 'brev-access-probe.json', result)
        print(json.dumps(result))
        return
    key = os.environ.pop('BREV_API_KEY', '')
    registration = json.loads(subprocess.check_output(['sudo', '-n', 'cat', '/etc/brev/device_registration.json'], text=True))
    interfaces = json.loads(subprocess.check_output(['ip', '-j', '-4', 'addr', 'show', 'dev', 'wt0'], text=True))
    print(json.dumps(prepare(state, registration, interfaces, key,
                             recipients(os.environ.get('SRE_BREV_AUTHORIZED_EMAILS', '')),
                             os.environ.get('SRE_BREV_ROUTE_PREFIX', 'sre'))))


if __name__ == '__main__':
    main()
