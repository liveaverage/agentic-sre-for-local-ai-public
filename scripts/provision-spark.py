#!/usr/bin/env python3
"""Fresh DGX Spark provisioning with opt-in, SSO-only Brev Connect link setup."""
import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.state'
LOCK = ROOT / 'deploy/launchable/runtime-lock.json'
MODEL = ROOT / 'deploy/model/lightning.json'
UBUNTU_RELEASES = {'24.04': 'noble', '26.04': 'resolute'}
PHASES = [
    'Check Spark identity, resources, existing workloads and software acceptance',
    'Install Ubuntu host packages, Docker/Compose and NVIDIA Container Toolkit if missing',
    'Optionally create two SSO-only Secure Links on this enrolled Brev Connect Spark',
    'Install checksum-pinned Node/OpenShell and build the pinned NemoClaw source',
    'Download pinned NVIDIA Nemotron target + DSpark weights and vLLM ARM64 image',
    'Start private inference and verify a real structured tool call',
    'Provision MicroK8s, three isolated application stacks and seeded knowledge content',
    'Start the dedicated OpenShell gateway and inspect its actual private network',
    'Create fresh TLS/credentials, restricted Hermes agent and bounded tools',
    'Perform an actual approved recovery, install services and cache offline dependencies',
    'Verify readiness with admission paused; leave Brev SSO authorization to the owner',
]


def save(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.chmod(0o600)
    temporary.replace(path)


def local_directory(path):
    """Reject symlinked/foreign writable state instead of blessing another user's tree."""
    if path.is_symlink() or (path.exists() and (
            not path.is_dir() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022)):
        raise RuntimeError(f'Unsafe deployment directory: {path}')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)


def configuration(environ):
    env = dict(environ)
    for name in ['SRE_GITHUB_TOKEN', 'SRE_GITHUB_DEPLOY_KEY', 'SRE_BREV_API_KEY', 'BREV_API_KEY']:
        env.pop(name, None)
    if env.get('SRE_BREV_AUTO_LINKS', '0') not in ['0', '1']:
        raise RuntimeError('SRE_BREV_AUTO_LINKS must be 0 or 1.')
    model = json.loads(MODEL.read_text())
    if env.get('SRE_MODEL_NAME', model['model_id']) != model['model_id']:
        raise RuntimeError('Fresh install uses the pinned Lightning recipe; alternate models need a separate recipe.')
    if env.get('SRE_RUNTIME', 'kubernetes') != 'kubernetes':
        raise RuntimeError('Fresh Spark installation requires the Kubernetes application runtime.')
    if (env.get('SRE_MODEL_URL', 'http://127.0.0.1:8000') != 'http://127.0.0.1:8000'
            or env.get('SRE_MODEL_SERVICE', 'sre-lightning-model.service') != 'sre-lightning-model.service'
            or env.get('SRE_STATE_DIR', str(STATE)) != str(STATE)):
        raise RuntimeError('Fresh installation requires its owned state directory and loopback model service.')
    if env.get('SRE_AGENT_CONCURRENCY', '1') != '1':
        raise RuntimeError('Keep one model investigation slot until parallel generation is qualified.')
    lanes = env.get('SRE_LANES', '3')
    if lanes not in ['1', '2', '3']:
        raise RuntimeError('SRE_LANES must be 1, 2 or 3.')
    env.update(SRE_RUNTIME='kubernetes', SRE_MODEL_NAME=model['model_id'],
               SRE_MODEL_SERVICE='sre-lightning-model.service', SRE_LANES=lanes,
               SRE_ENABLE_ADVANCED='1' if lanes != '1' else '0', SRE_AGENT_CONCURRENCY='1',
               NEMOCLAW_GATEWAY_PORT='8997', SRE_SANDBOX='sre-local-agent',
               SRE_NEMOCLAW_ROOT=str(STATE / 'nemoclaw-runtime'), NEMOCLAW_DISABLE_TELEMETRY='1')
    guest, management = env.get('SRE_PUBLIC_URL', ''), env.get('SRE_MANAGEMENT_URL', '')
    if bool(guest) != bool(management):
        raise RuntimeError('Provide both SRE_PUBLIC_URL and SRE_MANAGEMENT_URL, or leave both unset for local setup.')
    if guest:
        hosts = []
        for url in [guest, management]:
            parsed = urllib.parse.urlsplit(url)
            if (parsed.scheme != 'https' or not parsed.hostname or parsed.path not in ['', '/']
                    or parsed.query or parsed.fragment or parsed.username or parsed.password
                    or parsed.port not in [None, 443] or '*' in url or any(c.isspace() for c in url)
                    or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', parsed.hostname)):
                raise RuntimeError('Secure Link values must be exact HTTPS origins without paths or credentials.')
            hosts.append(parsed.hostname)
        if hosts[0] == hosts[1]:
            raise RuntimeError('Management and participant Secure Links must use distinct hostnames.')
        bind = ipaddress.ip_address(env.get('SRE_BREV_BIND', '0.0.0.0'))
        if bind not in ipaddress.ip_network('100.64.0.0/10'):
            raise RuntimeError('Remote configuration also requires the exact wt0 CGNAT address in SRE_BREV_BIND.')
        env['SRE_PUBLIC_URL'] = guest.rstrip('/')
        env['SRE_ALLOWED_HOSTS'] = ','.join(['127.0.0.1', 'localhost', *hosts])
        env['SRE_ALLOWED_ORIGINS'] = ','.join([
            'http://127.0.0.1:8088', 'http://localhost:8088',
            'http://127.0.0.1:8089', 'http://localhost:8089', guest.rstrip('/'), management.rstrip('/')])
    elif env.get('SRE_BREV_BIND'):
        raise RuntimeError('Do not enable the overlay bind without the two exact Secure Link origins.')
    else:
        # Do not inherit broad caller allowlists on a local-only installation.
        env.pop('SRE_ALLOWED_HOSTS', None)
        env.pop('SRE_ALLOWED_ORIGINS', None)
    for key in ['HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE']:
        env.pop(key, None)
    env.update(HF_HUB_DISABLE_TELEMETRY='1', DO_NOT_TRACK='1',
               XDG_RUNTIME_DIR=f'/run/user/{os.getuid()}',
               DBUS_SESSION_BUS_ADDRESS=f'unix:path=/run/user/{os.getuid()}/bus')
    env['PATH'] = str(STATE / 'bin') + ':' + str(Path.home() / '.local/bin') + ':' + env.get('PATH', '')
    return env


def ubuntu_codename():
    """Use one explicit host-release map for validation and the signed Docker repository."""
    release = platform.freedesktop_os_release()
    codename = UBUNTU_RELEASES.get(release.get('VERSION_ID'))
    if release.get('ID') != 'ubuntu' or not codename:
        raise RuntimeError('Use a provisioned DGX OS / Ubuntu 24.04 or 26.04 image.')
    if release.get('VERSION_CODENAME', codename) != codename:
        raise RuntimeError('Ubuntu version and codename disagree; inspect the host image before installation.')
    return codename


def is_spark_family(dmi=Path('/sys/class/dmi/id')):
    for field in ('product_family', 'product_name'):
        try:
            value = (dmi / field).read_text()
        except FileNotFoundError:
            continue
        if ' '.join(value.lower().replace('_', ' ').split()) in {'dgx spark', 'nvidia dgx spark'}:
            return True
    return False


def check_platform():
    if platform.system() != 'Linux' or platform.machine() != 'aarch64':
        raise RuntimeError('This fresh-install recipe targets Linux aarch64 DGX Spark.')
    ubuntu_codename()
    if not is_spark_family():
        raise RuntimeError('DGX Spark family was not confirmed by the system firmware.')
    gpu = subprocess.check_output(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'], text=True)
    if len(gpu.splitlines()) != 1 or 'GB10' not in gpu or int(gpu.split(',')[1].strip().split('.')[0]) < 580:
        raise RuntimeError('Expected one GB10 with the known-compatible R580-or-newer NVIDIA driver.')
    memory = {k: int(v.split()[0]) * 1024 for k, v in
              (line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())}
    if memory['MemTotal'] < 110 * 1024**3 or memory['MemAvailable'] < 90 * 1024**3:
        raise RuntimeError('Fresh preparation needs a 128-GB Spark with at least 90 GiB currently available.')
    for path in {ROOT, Path.home(), Path('/var/lib')}:
        if shutil.disk_usage(path).free < 150 * 1024**3:
            raise RuntimeError(f'Keep at least 150 GiB free for weights, images, cluster and build caches: {path}')
    if not Path('/run/systemd/system').is_dir():
        raise RuntimeError('Run in host/VM mode with systemd, not inside a container.')


def launchpad_proxy_snapshot(container):
    """Recognize the CPU-only LaunchPad proxy without accepting arbitrary running workloads."""
    config, host, state = container['Config'], container['HostConfig'], container['State']
    args = config.get('Cmd') or []
    required = {'--api.dashboard': 'false', '--entrypoints.web.address': ':30081',
                '--providers.docker': 'true', '--providers.docker.exposedbydefault': 'false'}
    permitted = {*required, '--entrypoints.web.forwardedheaders.trustedips', '--log.level', '--accesslog'}
    flags = {}
    for arg in args:
        key, separator, value = arg.lower().partition('=')
        if not separator or key not in permitted or key in flags:
            raise RuntimeError('Unexpected or duplicate LaunchPad proxy option; no workload was adopted.')
        flags[key] = value
    mounts = container.get('Mounts') or []
    if (container['Name'] != '/launchpad-traefik' or not config['Image'].startswith('traefik:v3.')
            or (config.get('Labels') or {}).get('org.opencontainers.image.vendor') != 'Traefik Labs'
            or not state.get('Running') or host.get('Privileged') or host.get('DeviceRequests')
            or host.get('Devices') or host.get('NetworkMode') != 'host'
            or any(flags.get(key) != value for key, value in required.items())
            or any(item.startswith(('TRAEFIK_', 'NVIDIA_')) for item in (config.get('Env') or []))
            or len(mounts) != 1 or mounts[0].get('RW')
            or mounts[0].get('Source') != '/var/run/docker.sock'
            or mounts[0].get('Destination') != '/var/run/docker.sock'):
        raise RuntimeError('The existing container is not the restricted LaunchPad proxy; no workload was adopted.')
    return {key: container[key] for key in ['Id', 'Image']} | {'StartedAt': state['StartedAt']}


def check_docker_baseline(env):
    allow_proxy = env.get('SRE_PRESERVE_LAUNCHPAD_PROXY', '0')
    if allow_proxy not in ['0', '1']:
        raise RuntimeError('SRE_PRESERVE_LAUNCHPAD_PROXY must be 0 or 1.')
    result = subprocess.run(['sudo', '-n', 'docker', 'ps', '-q', '--no-trunc'], capture_output=True, text=True)
    inactive = subprocess.run(['systemctl', 'is-active', '--quiet', 'docker.service']).returncode == 3
    if result.returncode:
        if inactive and not result.stdout.strip() and allow_proxy == '0':
            return []
        raise RuntimeError('Fresh setup requires an observable local Docker daemon.')
    running = result.stdout.split()
    if not running and allow_proxy == '0':
        return []
    if len(running) != 1 or allow_proxy != '1':
        raise RuntimeError('Fresh setup requires idle Docker, or explicit preservation of the verified LaunchPad proxy.')
    container, = json.loads(subprocess.check_output(['sudo', '-n', 'docker', 'inspect', running[0]], text=True))
    baseline = launchpad_proxy_snapshot(container)
    runtimes = json.loads(subprocess.check_output(
        ['sudo', '-n', 'docker', 'info', '--format', '{{json .Runtimes}}'], text=True))
    if 'nvidia' not in runtimes:
        raise RuntimeError('Preserving the LaunchPad proxy requires NVIDIA Docker runtime already configured; no restart attempted.')
    return [baseline]


def verify_docker_baseline(baseline):
    for expected in baseline:
        container, = json.loads(subprocess.check_output(
            ['sudo', '-n', 'docker', 'inspect', expected['Id']], text=True))
        if launchpad_proxy_snapshot(container) != expected:
            raise RuntimeError('The preserved LaunchPad proxy changed or restarted during installation.')


def check_fresh(env):
    if env.get('SRE_ACCEPT_THIRD_PARTY_SOFTWARE') != '1':
        raise RuntimeError('Review the NVIDIA/upstream software notices, then explicitly set SRE_ACCEPT_THIRD_PARTY_SOFTWARE=1.')
    for name in ['service.env', 'control.sqlite3', 'provision-inflight',
                 'native-setup-inflight', 'native-setup-completed.json', 'fresh-gateway-inflight']:
        if (STATE / name).exists():
            raise RuntimeError(f'Existing/interrupted deployment needs inspection before provisioning: .state/{name}')
    for name in ['DOCKER_HOST', 'DOCKER_CONTEXT', 'CONTAINER_HOST']:
        if env.get(name):
            raise RuntimeError('Unset remote container selectors; fresh provisioning must target host Docker.')
    subprocess.run(['sudo', '-n', 'true'], check=True)
    compute = subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader'], text=True)
    if compute.strip():
        raise RuntimeError('GPU compute processes already exist; fresh setup will not compete with them.')
    if shutil.which('snap') and subprocess.run(['snap', 'list', 'microk8s'], stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL).returncode == 0:
        raise RuntimeError('An existing MicroK8s cluster requires inspection; no cluster adoption was attempted.')
    model_unit = Path('/etc/systemd/system/sre-lightning-model.service')
    if model_unit.exists():
        active = subprocess.check_output(['systemctl', 'show', 'sre-lightning-model.service',
                                          '--property=ActiveState', '--value'], text=True).strip()
        if active not in ['inactive', 'failed']:
            raise RuntimeError('An existing model service is not stopped; no retry or takeover was attempted.')
        subprocess.run(['python3', str(ROOT / 'scripts/prepare-lightning-model.py'), '--check-owned'], check=True)
    for unit in [Path.home() / '.config/systemd/user/sre-local-ai.service',
                 Path.home() / '.config/systemd/user/sre-agent-start.service']:
        if unit.exists():
            raise RuntimeError('Existing demo units require inspection before provisioning another deployment.')
    baseline = []
    if shutil.which('docker'):
        endpoint = subprocess.check_output(['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True).strip()
        if endpoint not in ['unix:///var/run/docker.sock', 'unix:///run/docker.sock']:
            raise RuntimeError('Select the local system Docker context; remote/rootless daemons are not this recipe.')
        baseline = check_docker_baseline(env)
    elif env.get('SRE_PRESERVE_LAUNCHPAD_PROXY', '0') != '0':
        raise RuntimeError('The requested LaunchPad proxy cannot be observed without Docker.')
    for service in ['ornith-model.service', 'qwen36.service']:
        if subprocess.run(['systemctl', 'is-active', '--quiet', service]).returncode == 0:
            raise RuntimeError(f'Existing {service} is active; setup will not stop or replace it.')
    # The native registry is account-wide (including per-port registries). Do not adopt another
    # installation's sandbox, pending onboarding, or gateway through an apparently empty project.
    native = Path.home() / '.nemoclaw'
    if native.exists() and any(native.iterdir()):
        raise RuntimeError('Existing account-wide NemoClaw state requires inspection; use a clean deployment account.')
    for port in [8000, 8088, 8089, 8090, 8091, 8997, 9443, 9444]:
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError(f'Required port {port} is already in use; no takeover was attempted.')
    return baseline


def fetch(url, destination, expected):
    if destination.exists() and hashlib.sha256(destination.read_bytes()).hexdigest() == expected:
        return
    temporary = destination.with_suffix('.download')
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=90) as response, temporary.open('wb') as output:
        while chunk := response.read(1024 * 1024):
            digest.update(chunk)
            output.write(chunk)
    if digest.hexdigest() != expected:
        raise RuntimeError(f'Download checksum mismatch: {destination.name}')
    temporary.replace(destination)


def extract(archive, target):
    # Release tarballs may contain internal links, but no special files or escaping paths.
    with tarfile.open(archive) as source:
        source.extractall(target, filter='data')


class Installer:
    def __init__(self, env, baseline=None, brev_api_key=''):
        self.env = env
        self.brev_api_key = brev_api_key
        self.log = STATE / f'fresh-install-{time.time_ns()}.log'
        self.pins = json.loads(LOCK.read_text())
        self.journal = {'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
                        if (ROOT / '.git').exists() else env.get('SRE_SOURCE_REVISION'),
                        'started_at': time.time(), 'status': 'running', 'stages': [],
                        'preserved_containers': baseline or []}

    def run(self, label, args, timeout=1800, cwd=ROOT):
        print(label, flush=True)
        with self.log.open('ab') as log:
            result = subprocess.run(args, cwd=cwd, env=self.env, stdout=log, stderr=log, timeout=timeout)
        if result.returncode:
            raise RuntimeError(f'{label} failed; inspect the private log {self.log}')
        self.journal['stages'].append({'name': label, 'completed_at': time.time()})
        save(STATE / 'fresh-install-receipt.json', self.journal)

    def runtime(self):
        binaries, downloads = STATE / 'bin', STATE / 'downloads'
        for directory in [binaries, downloads]:
            local_directory(directory)
        version = self.pins['node_version']
        filename = f'node-v{version}-linux-arm64.tar.xz'
        fetch(f'https://nodejs.org/dist/v{version}/{filename}', downloads / filename, self.pins['node_arm64_sha256'])
        extract(downloads / filename, downloads)
        for name in ['node', 'npm', 'npx']:
            path = binaries / name
            if path.exists() or path.is_symlink():
                path.unlink()
            path.symlink_to(downloads / f'node-v{version}-linux-arm64/bin' / name)
        for asset, digest in self.pins['openshell_assets'].items():
            fetch(f'https://github.com/NVIDIA/OpenShell/releases/download/v{self.pins["openshell_version"]}/{asset}',
                  downloads / asset, digest)
            extract(downloads / asset, binaries)
        source = STATE / 'nemoclaw-runtime'
        if not source.exists():
            self.run('Cloning dedicated NVIDIA NemoClaw source', ['git', 'init', str(source)])
            self.run('Setting NVIDIA source origin', ['git', '-C', str(source), 'remote', 'add', 'origin',
                                                    'https://github.com/NVIDIA/NemoClaw.git'])
        self.run('Fetching the exact NemoClaw commit', ['git', '-C', str(source), 'fetch', '--depth=1',
                                                      'origin', self.pins['nemoclaw_commit']])
        self.run('Checking out the exact NemoClaw commit', ['git', '-C', str(source), 'checkout', '--detach',
                                                         self.pins['nemoclaw_commit']])
        self.env['NEMOCLAW_INSTALLING'] = '1'
        self.run('Preparing the NVIDIA-vendored OpenShell SDK', ['node', 'scripts/lib/openshell-sdk-install.mts', 'prepare'], cwd=source)
        self.run('Installing locked NemoClaw dependencies', ['npm', 'ci', '--ignore-scripts', '--include=optional', '--prefer-offline'], cwd=source)
        self.run('Verifying installed OpenShell SDK', ['node', 'scripts/lib/openshell-sdk-install.mts', 'check'], cwd=source)
        self.run('Building pinned NemoClaw CLI', ['npm', 'run', 'build:cli'], cwd=source)
        self.run('Installing locked NemoClaw plugin dependencies', ['npm', 'ci', '--ignore-scripts'], cwd=source / 'nemoclaw')
        self.run('Building pinned NemoClaw plugin', ['npm', 'run', 'build'], cwd=source / 'nemoclaw')
        (source / '.version').write_text(self.pins['nemoclaw_version'] + '\n')
        for name in ['nemoclaw', 'nemohermes']:
            path = binaries / name
            if path.exists() or path.is_symlink():
                path.unlink()
            path.symlink_to(source / f'bin/{name}.js')
        self.run('Checking OpenShell executable identity', ['openshell', '--version'])

    def gateway(self):
        marker = STATE / 'fresh-gateway-inflight'
        marker.write_text('Dedicated gateway initialization; inspect a failed attempt before retrying.\n')
        self.run('Starting the dedicated pinned OpenShell gateway before TLS provisioning', ['node', '-e',
                 'const p=require("node:path");const g=require(p.join(process.env.SRE_NEMOCLAW_ROOT,"dist/lib/onboard.js"));'
                 'g.startGatewayForRecovery({gatewayName:"nemoclaw-8997",gatewayPort:8997})'
                 '.catch(e=>{console.error(e.message);process.exitCode=1})'], timeout=600)
        network = json.loads(subprocess.check_output(['docker', 'network', 'inspect', 'openshell-docker'], env=self.env))[0]
        config, = network['IPAM']['Config']
        subnet = ipaddress.ip_network(config['Subnet'])
        if subnet.version != 4 or not subnet.is_private or subnet.prefixlen < 16:
            raise RuntimeError('OpenShell did not create an acceptable private source network.')
        self.env['SRE_OPENSHELL_SUBNET'] = str(subnet)
        save(STATE / 'fresh-gateway.json', {'subnet': str(subnet), 'gateway_port': 8997})
        marker.rename(STATE / 'fresh-gateway-completed')

    def install(self):
        self.run('Installing host dependencies', ['bash', 'scripts/install-spark-dependencies.sh'])
        if subprocess.run(['docker', 'info'], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            # A fresh login loads the newly granted docker supplementary group. sg retains env.
            print('Reloading the deployment account Docker group.', flush=True)
            restart_env = dict(self.env)
            if self.brev_api_key:
                restart_env['SRE_BREV_API_KEY'] = self.brev_api_key
            os.execvpe('sg', ['sg', 'docker', '-c', 'exec bash deploy/launchable/setup.sh'], restart_env)
        if self.env.get('SRE_BREV_AUTO_LINKS') == '1':
            self.configure_brev_links()
        self.runtime()
        self.run('Downloading pinned model, draft and vLLM; staging its owned service',
                 ['bash', 'scripts/prepare-lightning-model.sh'], timeout=14400)
        # Spark shares host/GPU DRAM. Large downloads and image extraction can retain cache that
        # CUDA cannot reclaim itself. This runs only during fresh preparation, before any model.
        if subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader'], text=True).strip():
            raise RuntimeError('GPU work appeared during preparation; no cache reclamation or model start attempted.')
        self.run('Reclaiming first-install filesystem cache for Spark unified memory',
                 ['sudo', '-n', 'python3', '-c',
                  'import os;from pathlib import Path;os.sync();Path("/proc/sys/vm/drop_caches").write_text("3\\n")'])
        self.run('Starting the demo-owned inference service', ['sudo', '-n', 'systemctl', 'start', 'sre-lightning-model.service'])
        self.run('Waiting for inference and proving a structured tool call',
                 ['python3', 'scripts/check-model-ready.py'], timeout=1860)
        self.application_and_agent()

    def configure_brev_links(self):
        # Keep the org-level setup credential out of normal installer children,
        # service.env, the model and the agent. Only this fixed helper receives it.
        if any(self.env.get(name) for name in ['SRE_PUBLIC_URL', 'SRE_MANAGEMENT_URL', 'SRE_BREV_BIND']):
            raise RuntimeError('Choose automatic Secure Links or manually supplied access settings, not both.')
        helper_env = {**self.env, 'BREV_API_KEY': self.brev_api_key}
        helper_env.pop('HF_TOKEN', None)
        try:
            result = subprocess.run([sys.executable, 'scripts/configure-brev-links.py'],
                                    cwd=ROOT, env=helper_env, capture_output=True, text=True, timeout=240)
            if result.returncode:
                raise RuntimeError('Automatic Brev Secure Link setup failed; inspect the private link receipt before retrying.')
            settings = json.loads(result.stdout)
            if set(settings) != {'SRE_PUBLIC_URL', 'SRE_MANAGEMENT_URL', 'SRE_BREV_BIND'}:
                raise RuntimeError('Unexpected Secure Link configuration response.')
            for name, value in settings.items():
                if self.env.get(name) and self.env[name] != value:
                    raise RuntimeError('Automatic links conflict with explicitly supplied access settings.')
            self.env = configuration({**self.env, **settings})
            self.journal['automatic_secure_links'] = {'status': 'sso_verified', 'ports': [8088, 8089]}
        finally:
            self.brev_api_key = ''
            helper_env.pop('BREV_API_KEY', None)

    def application_and_agent(self):
        self.run('Provisioning the application cluster and seeded incident stacks', ['bash', 'scripts/bootstrap.sh'], timeout=3600)
        self.gateway()
        self.native_agent_and_services()

    def native_agent_and_services(self):
        self.run('Provisioning the restricted native agent and qualifying an actual recovery',
                 ['bash', 'scripts/prepare-native-agent.sh'], timeout=3600)
        # service.env and the prepared runtime now define the deployment; downloads never run on boot.
        self.run('Starting and checking the prepared deployment', ['bash', 'scripts/demo.sh', 'start'], timeout=1800)
        self.run('Qualifying every configured incident with real local inference and explicit scripted approval',
                 ['.venv/bin/python', 'scripts/qualify-local.py', '--lanes', self.env['SRE_LANES'], '--serial'], timeout=900)
        if int(self.env['SRE_LANES']) >= 2:
            self.run('Measuring application egress and cross-namespace authorization denial',
                     ['.venv/bin/python', 'scripts/probe-kubernetes-boundaries.py'], timeout=90)
        self.run('Caching host Python dependencies for later offline starts', ['bash', 'scripts/cache-offline.sh'])
        self.run('Reading back the final paused controller state', ['bash', 'scripts/demo.sh', 'check'], timeout=180)
        self.run('Enabling the qualified model service at boot', ['sudo', '-n', 'systemctl', 'enable', 'sre-lightning-model.service'])
        self.run('Verifying actual inference after final service installation',
                 ['python3', 'scripts/check-model-ready.py'], timeout=1860)
        verify_docker_baseline(self.journal['preserved_containers'])
        if self.env.get('SRE_BREV_AUTO_LINKS') == '1':
            self.run('Checking anonymous access to both Secure Links; recording edge-filter limitations',
                     ['python3', 'scripts/configure-brev-links.py', '--verify'], timeout=90)
        self.journal.update(status='complete', completed_at=time.time(), admission='paused',
                            lanes=int(self.env['SRE_LANES']), agent_concurrency=1,
                            remote_sso=('SSO required by scoped API readback; see brev-access-probe.json; authenticated browser flow requires qualification'
                                        if self.env.get('SRE_BREV_AUTO_LINKS') == '1'
                                        else 'requires external authorization/readback'),
                            physical_wan_off_reboot='not established by installation')
        save(STATE / 'fresh-install-receipt.json', self.journal)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--plan', action='store_true')
    modes.add_argument('--ubuntu-codename', action='store_true',
                       help='Validate the host Ubuntu release and print its package repository codename.')
    args = parser.parse_args()
    if args.ubuntu_codename:
        print(ubuntu_codename())
        return
    if args.plan:
        print(json.dumps({'target': 'DGX Spark / Ubuntu 24.04 or 26.04 ARM64',
                          'ubuntu_releases': UBUNTU_RELEASES, 'model': json.loads(MODEL.read_text()),
                          'runtime': json.loads(LOCK.read_text()), 'stages': PHASES,
                          'default_incidents': 3, 'model_investigation_slots': 1}, indent=2))
        return
    os.umask(0o077)
    if os.getuid() == 0:
        raise RuntimeError('Run as the non-root deployment owner through deploy/launchable/setup.sh.')
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(ROOT)):
        raise RuntimeError('Use a simple absolute checkout path without whitespace or systemd/shell specifiers.')
    local_directory(STATE)
    with (STATE / 'fresh-install.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raw_env = dict(os.environ)
        brev_key = raw_env.pop('SRE_BREV_API_KEY', '') or raw_env.pop('BREV_API_KEY', '')
        for name in ['SRE_BREV_API_KEY', 'BREV_API_KEY', 'SRE_GITHUB_TOKEN', 'SRE_GITHUB_DEPLOY_KEY']:
            raw_env.pop(name, None)
            os.environ.pop(name, None)
        if (STATE / 'prepared-agent-runtime.json').exists():
            # Existing selection always wins. No package/model changes, downloads, or rebuilding.
            subprocess.run(['bash', 'scripts/demo.sh', 'start', '--offline'], cwd=ROOT, check=True)
            return
        env = configuration(raw_env)
        if env.get('SRE_BREV_AUTO_LINKS') == '1' and not brev_key:
            raise RuntimeError('Automatic Secure Link creation requires the deployer-owned SRE_BREV_API_KEY setup secret.')
        check_platform()
        baseline = check_fresh(env)
        installer = Installer(env, baseline, brev_api_key=brev_key)
        brev_key = ''
        try:
            installer.install()
        except Exception:
            installer.brev_api_key = ''
            installer.journal.update(status='failed', failed_at=time.time())
            save(STATE / 'fresh-install-receipt.json', installer.journal)
            raise
    print('Demo ready with admission paused. Presenter http://127.0.0.1:8089/  Monitor http://127.0.0.1:8091/')
    print('Presenter credential: .state/presenter-password (private). Verify both Brev SSO routes before remote use.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
