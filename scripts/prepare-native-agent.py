#!/usr/bin/env python3
"""Provision a NEW dedicated sandbox, scoped TLS/MCP, services, and a real rehearsal.

Never infer success from configuration alone. An interrupted native mutation requires inspection,
not automatic replay. This recipe deliberately consumes an existing local model/runtime.
"""
import argparse
import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import ssl
import subprocess
import time
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.state'
COMMIT = '3554955b1c11411e4887ea7c5f7c3392dae264e2'


def controller_configuration(env):
    return {k: env[k] for k in ['SRE_LANES', 'SRE_ENABLE_ADVANCED', 'SRE_AGENT_CONCURRENCY',
            'SRE_PUBLIC_URL', 'SRE_ALLOWED_HOSTS', 'SRE_ALLOWED_ORIGINS', 'SRE_BREV_BIND'] if k in env}


def private_host_source(env):
    """Allow one verified local IPv4 for Docker's host-to-bridge masquerading, never a LAN range."""
    source = env.get('SRE_HOST_SOURCE_IP')
    if not source:
        route, = json.loads(subprocess.check_output(['ip', '-j', 'route', 'get', '1.1.1.1'], text=True))
        source = route.get('prefsrc', '')
    address = ipaddress.ip_address(source)
    local = {a['local'] for n in json.loads(subprocess.check_output(['ip', '-j', 'addr'], text=True))
             for a in n.get('addr_info', [])}
    if not any(address in ipaddress.ip_network(n) for n in ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16']) or str(address) not in local:
        raise RuntimeError('Private TLS host source must be one exact local RFC1918 IPv4 address.')
    return str(address)


def verify_native_boundaries(config, policy, private_ip):
    """Readback gate for the pinned recipe; not a substitute for physical denial qualification."""
    toolsets = config.get('platform_toolsets', {})
    if any(toolsets.get(surface) != ['mcp-sre'] for surface in ['api_server', 'cli']):
        raise RuntimeError('Native agent toolsets exceed the bounded MCP profile.')
    if config.get('tools', {}).get('tool_search', {}).get('enabled') != 'off':
        raise RuntimeError('Native tool disclosure must expose the three MCP tools directly; search wrappers remain enabled.')
    required_denials = {'web', 'browser', 'terminal', 'file', 'code_execution', 'vision', 'image_gen',
                       'skills', 'todo', 'memory', 'session_search', 'delegation', 'cronjob', 'audio', 'nemoclaw'}
    if not required_denials <= set(config.get('agent', {}).get('disabled_toolsets', [])):
        raise RuntimeError('Native built-in tool denials are incomplete.')
    expected = {'managed_inference': ('inference.local', 443, 'rest'),
                'mcp_bridge_sre': (private_ip, 9443, 'mcp'),
                'native_hosted_inference': (private_ip, 9444, 'rest')}
    network = policy.get('network_policies', {})
    if set(network) != set(expected):
        raise RuntimeError('Unexpected OpenShell egress grant remains after native setup.')
    for name, (host, port, protocol) in expected.items():
        endpoints = network[name].get('endpoints', [])
        if len(endpoints) != 1 or any(endpoints[0].get(k) != v for k, v in {
                'host': host, 'port': port, 'protocol': protocol, 'enforcement': 'enforce'}.items()):
            raise RuntimeError('OpenShell destination/enforcement readback does not match the local recipe.')
        if name != 'managed_inference' and endpoints[0].get('allowed_ips') != [private_ip]:
            raise RuntimeError('Private OpenShell destination IP pin is missing.')
    writes = set(policy.get('filesystem_policy', {}).get('read_write', []))
    if not writes or not writes <= {'/sandbox', '/sandbox/.hermes', '/tmp', '/dev/null', '/dev/pts'}:
        raise RuntimeError('OpenShell writable filesystem policy exceeds the sandbox profile.')
    if policy.get('process') != {'run_as_user': 'sandbox', 'run_as_group': 'sandbox'}:
        raise RuntimeError('The native agent must run as the unprivileged sandbox account.')


def run(args, env, *, capture=False, timeout=900):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=capture, text=True, timeout=timeout, check=True)
    return result.stdout.strip() if capture else ''


def trusted_image_context(state, ca_path):
    """Stage only the public certificate, never the adjacent CA key or project state."""
    certificate = ca_path.read_text()
    if 'PRIVATE KEY' in certificate:
        raise RuntimeError('Agent image trust must contain only a public CA certificate.')
    ssl.PEM_cert_to_DER_cert(certificate)
    context = state / 'native-image'
    # Do not reuse an unknown context or recursively copy the TLS/project directories.
    context.mkdir(mode=0o700)
    shutil.copyfile(ROOT / 'deploy/agent/Dockerfile', context / 'Dockerfile')
    (context / 'local-sre-demo.crt').write_text(certificate)
    return context / 'Dockerfile'


def prepare(offline=False):
    os.umask(0o077)
    spec = importlib.util.spec_from_file_location('flow', ROOT / 'scripts/demo-flow.py')
    flow = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(flow)
    flow.quiescent()
    if (STATE / 'native-setup-inflight').exists():
        raise RuntimeError('Interrupted native setup requires host inspection. Preserve the marker and native records; do not blindly re-onboard.')
    if (STATE / 'prepared-agent-runtime.json').exists() or (STATE / 'service.env').exists():
        raise RuntimeError('A deployment already exists. Use scripts/demo.sh start or inspect it before changing the native profile.')
    env = dict(os.environ)
    # These are controller configuration, not agent credentials. Keep the selected profile across
    # the deliberately narrow onboarding environment and persist it for systemd/next boot.
    deployment = controller_configuration(env)
    env.pop('HF_HUB_OFFLINE', None)
    env.pop('TRANSFORMERS_OFFLINE', None)
    env['PATH'] = str(STATE / 'bin') + ':' + str(Path.home() / '.local/bin') + ':' + env.get('PATH', '')
    for command in ['nemohermes', 'node', 'openshell', 'openshell-gateway', 'openshell-sandbox']:
        if not shutil.which(command, path=env['PATH']):
            raise RuntimeError(f'Install the pinned NemoClaw/OpenShell runtime first: missing {command}. See deploy/agent/README.md.')
    source = Path(env.get('SRE_NEMOCLAW_ROOT', STATE / 'nemoclaw-runtime')).resolve()
    if run(['git', '-C', str(source), 'rev-parse', 'HEAD'], env, capture=True) != COMMIT:
        raise RuntimeError('This setup recipe requires the recorded NemoClaw v0.0.142 source pin.')
    if run(['openshell', '--version'], env, capture=True) != 'openshell 0.0.116':
        raise RuntimeError('Qualify a separate recipe before changing OpenShell 0.0.116.')
    name = env.get('SRE_SANDBOX', 'sre-local-agent')
    if not re.fullmatch(r'sre-[a-z0-9][a-z0-9-]{0,42}', name):
        raise RuntimeError('Use a new dedicated sre- sandbox name.')
    gateway = env.get('NEMOCLAW_GATEWAY_PORT', '8997')
    if not gateway.isdecimal() or not 1024 <= int(gateway) <= 65535:
        raise RuntimeError('Use an explicit unprivileged gateway port.')
    env.update(NEMOCLAW_GATEWAY_PORT=gateway, SRE_SANDBOX=name, SRE_NEMOCLAW_ROOT=str(source),
               SRE_RUNTIME='kubernetes', PYTHONPATH=str(ROOT / 'src'), NEMOCLAW_DISABLE_TELEMETRY='1')
    registry = source / 'dist/lib/state/registry.js'
    lookup = "const r=require(process.argv[1]); console.log(JSON.stringify(r.getSandbox(process.argv[2])||null));"
    if json.loads(run(['node', '-e', lookup, str(registry), name], env, capture=True)):
        raise RuntimeError('The requested sandbox already exists. No recreation or automatic adoption is allowed.')
    inventory = json.loads(run(['nemohermes', 'list', '--json'], env, capture=True))
    if inventory.get('sandboxes'):
        raise RuntimeError('Use an unused gateway port dedicated to this deployment; this gateway already owns sandboxes.')
    model = env.get('SRE_MODEL_NAME', '')
    if not model or len(model) > 200 or any(c in model for c in '\r\n\x00'):
        raise RuntimeError('Set SRE_MODEL_NAME to the actual served local model ID.')
    model_url = env.get('SRE_MODEL_URL', 'http://127.0.0.1:8000').rstrip('/')
    if model_url != 'http://127.0.0.1:8000':
        raise RuntimeError('This TLS recipe consumes the existing loopback model on port 8000; use a separately reviewed recipe for another bind.')
    with httpx.Client(trust_env=False, timeout=10) as client:
        response = client.get(model_url + '/v1/models')
        response.raise_for_status()
        if model not in [r['id'] for r in response.json()['data']]:
            raise RuntimeError('The selected model ID is not served by the local endpoint.')
    bridge = json.loads(run(['docker', 'network', 'inspect', 'bridge'], env, capture=True))[0]
    private_ip = env.get('SRE_PRIVATE_IP') or bridge['IPAM']['Config'][0]['Gateway']
    ip = ipaddress.ip_address(private_ip)
    if not any(ip in ipaddress.ip_network(n) for n in ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16']):
        raise RuntimeError('Private TLS must bind a stable RFC1918 host address.')
    network = subprocess.run(['docker', 'network', 'inspect', 'openshell-docker'], env=env, capture_output=True, text=True)
    subnet = env.get('SRE_OPENSHELL_SUBNET', '')
    if network.returncode == 0:
        actual = json.loads(network.stdout)[0]['IPAM']['Config'][0]['Subnet']
        if subnet and subnet != actual:
            raise RuntimeError('Configured OpenShell subnet disagrees with the actual Docker network.')
        subnet = actual
    if not subnet:
        raise RuntimeError('Set SRE_OPENSHELL_SUBNET from the intended native Docker network before first onboarding. This recipe will not guess a trusted source range.')
    address = ipaddress.ip_network(subnet)
    if address.version != 4 or not address.is_private or address.prefixlen < 16:
        raise RuntimeError('Use the exact inspected private native subnet, /16 or narrower.')
    if any((STATE / x).exists() for x in ['tls/ca-key.pem', 'hermes-api-key']):
        raise RuntimeError('Native setup artifacts already exist. Reconcile them before continuing.')
    env.update(SRE_PRIVATE_IP=str(ip), SRE_OPENSHELL_SUBNET=str(address), SRE_HOST_SOURCE_IP=private_host_source(env))
    deployment['SRE_HOST_SOURCE_IP'] = env['SRE_HOST_SOURCE_IP']
    # Commit the no-blind-replay marker before the first native/TLS mutation.
    marker = STATE / 'native-setup-inflight'
    marker.write_text(json.dumps({'sandbox': name, 'gateway': gateway, 'started_at': time.time()}) + '\n')
    run(['bash', 'scripts/prepare-agent-tls.sh'], env)
    run(['bash', 'scripts/start-model-tls.sh'], env)
    dockerfile = trusted_image_context(STATE, STATE / 'tls/ca.pem')
    env.update(NEMOCLAW_CORPORATE_CA_BUNDLE=str(STATE / 'tls/ca.pem'), NEMOCLAW_PROVIDER='custom',
               NEMOCLAW_TOOL_DISCLOSURE='direct',
               NEMOCLAW_ENDPOINT_URL=f'https://{ip}:9444/v1', NEMOCLAW_MODEL=model,
               NEMOCLAW_TRUSTED_PRIVATE_HOSTS=str(ip), NEMOCLAW_POLICY_TIER='restricted',
               NEMOCLAW_POLICY_MODE='suggested', NEMOCLAW_WEB_SEARCH_PROVIDER='none',
               NEMOCLAW_SANDBOX_GPU='0', NEMOCLAW_NON_INTERACTIVE='1',
               NEMOCLAW_CONTEXT_WINDOW='65536', NEMOCLAW_CORPORATE_CA_IMPORT='0')
    # Endpoint validation uses curl; retain OS trust and add only this deployment's private CA.
    trust_bundle = STATE / 'tls/client-ca-bundle.pem'
    trust_bundle.write_bytes(Path(ssl.get_default_verify_paths().cafile).read_bytes() + b'\n' + (STATE / 'tls/ca.pem').read_bytes())
    env.update(CURL_CA_BUNDLE=str(trust_bundle), SSL_CERT_FILE=str(trust_bundle),
               NODE_EXTRA_CA_CERTS=str(STATE / 'tls/ca.pem'))
    # Never inherit personal hosted-provider keys, messaging credentials, or web search configuration.
    keep = {'HOME','PATH','USER','LOGNAME','SHELL','LANG','LC_ALL','XDG_RUNTIME_DIR','XDG_CONFIG_HOME',
            'XDG_CACHE_HOME','DBUS_SESSION_BUS_ADDRESS','TMPDIR','SRE_SANDBOX','SRE_NEMOCLAW_ROOT',
            'SRE_RUNTIME','PYTHONPATH','SRE_PRIVATE_IP','SRE_OPENSHELL_SUBNET','SRE_HOST_SOURCE_IP','SRE_ACCEPT_THIRD_PARTY_SOFTWARE','SRE_MODEL_SERVICE',
            'NEMOCLAW_GATEWAY_PORT','NEMOCLAW_DISABLE_TELEMETRY','NEMOCLAW_CORPORATE_CA_BUNDLE',
            'NEMOCLAW_PROVIDER','NEMOCLAW_ENDPOINT_URL','NEMOCLAW_MODEL','NEMOCLAW_TRUSTED_PRIVATE_HOSTS',
            'NEMOCLAW_POLICY_TIER','NEMOCLAW_POLICY_MODE','NEMOCLAW_WEB_SEARCH_PROVIDER','CURL_CA_BUNDLE','SSL_CERT_FILE',
            'NEMOCLAW_SANDBOX_GPU','NEMOCLAW_NON_INTERACTIVE','NODE_EXTRA_CA_CERTS',
            'NEMOCLAW_CONTEXT_WINDOW','NEMOCLAW_CORPORATE_CA_IMPORT'}
    keep.add('NEMOCLAW_TOOL_DISCLOSURE')
    env = {k:v for k,v in env.items() if k in keep}
    env['NEMOCLAW_PROVIDER_KEY'] = (STATE / 'model-proxy-key').read_text().strip()
    # The operator installs the official runtime and accepts its third-party notice separately.
    # No --yes-i-accept-third-party-software is injected by this wrapper.
    # Trust exists at the first start. Skip only live CA import, whose stop/start activation
    # failed on the pinned native runtime; TLS certificate/hostname validation remains enabled.
    onboard = ['nemohermes', 'onboard', '--agent', 'hermes', '--name', name,
               '--from', str(dockerfile), '--tool-disclosure', 'direct',
               '--non-interactive', '--yes', '--fresh', '--no-sandbox-gpu']
    if env.get('SRE_ACCEPT_THIRD_PARTY_SOFTWARE') == '1':
        onboard.append('--yes-i-accept-third-party-software')
    run(onboard, env, timeout=1200)
    env.pop('NEMOCLAW_PROVIDER_KEY', None)
    # A custom publisher-based Dockerfile can retain its factory Hermes model config even
    # though onboarding registered the selected provider. Converge through the verified native
    # selector before attaching the independently sealed MCP configuration.
    env['COMPATIBLE_API_KEY'] = (STATE / 'model-proxy-key').read_text().strip()
    run(['nemohermes', 'inference', 'set', '--provider', 'compatible-endpoint',
         '--model', model, '--sandbox', name, '--endpoint-url', f'https://{ip}:9444/v1',
         '--credential-env', 'COMPATIBLE_API_KEY', '--inference-api', 'openai-completions'], env)
    env.pop('COMPATIBLE_API_KEY', None)
    config = json.loads(run(['nemohermes', name, 'config', 'get', '--format', 'json'], env, capture=True))
    if config.get('model', {}).get('default') != model:
        raise RuntimeError('Native Hermes configuration did not select the served local model.')
    run(['nemohermes', name, 'config', 'set', '--key', 'model.context_length',
         '--value', '65536', '--config-accept-new-path'], env)
    native = json.loads(run(['node', '-e', lookup, str(registry), name], env, capture=True))
    if (native.get('agent') != 'hermes' or native.get('model') != model or native.get('hostMounts')
            or native.get('toolDisclosure') != 'direct'):
        raise RuntimeError('Native identity/model/mounts require inspection.')
    port = native.get('hermesApiPort')
    if not isinstance(port, int) or not 8642 <= port <= 8652:
        raise RuntimeError('Unexpected native API port.')
    secret = run(['nemohermes', name, 'gateway-token', '--quiet'], env, capture=True)
    if len(secret) < 32 or any(c.isspace() for c in secret):
        raise RuntimeError('Native API credential was not obtained safely.')
    (STATE / 'hermes-api-key').write_text(secret + '\n')
    values = {'SRE_RUNTIME':'kubernetes', 'SRE_MODEL_NAME':model, 'SRE_MODEL_URL':model_url,
              'SRE_HERMES_URL':f'http://127.0.0.1:{port}', 'SRE_SANDBOX':name,
              'SRE_ALLOW_SESSION_MODEL_METADATA':'1', 'SRE_NEMOCLAW_ROOT':str(source),
              'NEMOCLAW_GATEWAY_PORT':gateway, 'NEMOCLAW_TOOL_DISCLOSURE':'direct'}
    values.update(deployment)
    if env.get('SRE_MODEL_SERVICE'):
        if not re.fullmatch(r'[a-zA-Z0-9_.@-]+\.service', env['SRE_MODEL_SERVICE']):
            raise RuntimeError('Invalid selected local model service name.')
        values['SRE_MODEL_SERVICE'] = env['SRE_MODEL_SERVICE']
    # Keep new targets local until their own exact SSO hostnames are configured and tested.
    (STATE / 'service.env').write_text(''.join(k+'='+(v if k == 'SRE_SANDBOX' else json.dumps(v))+'\n' for k,v in values.items()))
    env.update(values, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    run(['bash', 'scripts/start-tools-tls.sh'], env)
    controller = subprocess.Popen(['bash', 'scripts/start.sh'], cwd=ROOT, env=env)
    try:
        with httpx.Client(trust_env=False, timeout=2) as client:
            for _ in range(60):
                try:
                    if client.get('http://127.0.0.1:8090/missing').status_code == 404:
                        break
                except httpx.HTTPError:
                    pass
                if controller.poll() is not None:
                    raise RuntimeError('Initial controller exited. Preserve setup state for inspection.')
                time.sleep(.5)
            else:
                raise RuntimeError('Initial controller did not start.')
        run(['bash', 'scripts/attach-agent.sh'], env)
        base = yaml.safe_load(run(['nemohermes', name, 'policy', 'get'], env, capture=True))
        for optional in ['nvidia', 'nous_research', 'pypi']:
            if optional in base.get('network_policies', {}):
                run(['nemohermes', name, 'policy', 'exclude', optional, '--yes'], env)
        policy = yaml.safe_load(run(['nemohermes', name, 'policy', 'get'], env, capture=True))
        config = json.loads(run(['nemohermes', name, 'config', 'get', '--format', 'json'], env, capture=True))
        verify_native_boundaries(config, policy, str(ip))
        (STATE / 'native-boundary-readback.json').write_text(json.dumps({
            'verified_at': time.time(), 'policy_sha256': hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest(),
            'bounded_toolsets': True, 'exact_local_destinations': True, 'sandbox_write_paths': True,
            'direct_tool_disclosure': True,
            'scope': 'Actual policy/configuration readback. Physical denial tests remain separate qualification.'}, indent=2) + '\n')
        run(['.venv/bin/python', '-m', 'local_sre.cli', 'preflight'], env, timeout=90)
        run(['.venv/bin/python', 'scripts/qualify-local.py', '--lanes', '1'], env, timeout=240)
        run(['.venv/bin/python', 'scripts/agent-runtime-profile.py', 'record'], env)
    finally:
        controller.terminate()
        controller.wait(timeout=90)
    if run(['loginctl', 'show-user', str(os.getuid()), '--property=Linger', '--value'], env, capture=True) != 'yes':
        run(['sudo', '-n', 'loginctl', 'enable-linger', str(os.getuid())], env)
    run(['bash', 'scripts/install-controller-service.sh'], env)
    run(['bash', 'scripts/install-agent-service.sh'], env)
    run(['bash', 'scripts/install-shutdown-service.sh'], env)
    marker.rename(STATE / 'native-setup-completed.json')
    print('Native integration and actual repair completed. Qualify denial paths, offline reboot and remote SSO independently.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--offline', action='store_true')
    args = p.parse_args()
    if args.offline:
        raise SystemExit('First-time native onboarding requires online preparation. Use scripts/demo.sh start --offline for an already prepared target.')
    prepare()
