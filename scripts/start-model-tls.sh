#!/usr/bin/env bash
# An authenticated private endpoint for an existing loopback-only model. Never publish this route.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
: "${SRE_OPENSHELL_SUBNET:?Set the inspected OpenShell source subnet.}"
python3 - "$SRE_OPENSHELL_SUBNET" <<'PY'
import ipaddress,json,os,secrets,subprocess,sys
from pathlib import Path
subnet=ipaddress.ip_network(sys.argv[1]);assert subnet.version==4 and subnet.is_private and subnet.prefixlen>=16
state=Path('.state');ip=ipaddress.ip_address((state/'tls/private-ip').read_text().strip())
assert ip.version==4 and ip.is_private and not ip.is_loopback
key=state/'model-proxy-key'
if not key.exists():
 fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:f.write(secrets.token_urlsafe(32)+'\n')
token=key.read_text().strip();assert len(token)>=40 and all(c.isalnum() or c in '_-' for c in token)
host_source=os.environ.get('SRE_HOST_SOURCE_IP','')
if host_source:
 address=ipaddress.ip_address(host_source)
 local={a['local'] for n in json.loads(subprocess.check_output(['ip','-j','addr'])) for a in n.get('addr_info',[])}
 assert address.version==4 and address.is_private and host_source in local, 'The extra source must be an exact local host IPv4 address'
config='''events {}
http {
  access_log off;
  map_hash_bucket_size 128;
  map $http_authorization $authorized { default 0; "Bearer TOKEN" 1; }
  server {
    listen IP:9444 ssl;
    ssl_certificate /tls/server.pem;
    ssl_certificate_key /tls/server-key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 2m;
    allow SUBNET;
    allow IP;
    deny all;
    if ($authorized = 0) { return 401; }
    location = /v1/models { limit_except GET { deny all; } proxy_pass http://127.0.0.1:8000; }
    location = /v1/chat/completions {
      limit_except POST { deny all; }
      proxy_pass http://127.0.0.1:8000;
      proxy_set_header Authorization "";
      proxy_buffering off;
      proxy_read_timeout 120s;
    }
    location / { return 404; }
  }
}
'''
if host_source:config=config.replace('    allow SUBNET;', '    allow SUBNET;\n    allow '+host_source+';')
config=config.replace('TOKEN',token).replace('SUBNET',str(subnet)).replace('IP',str(ip))
(state/'tls/model-nginx.conf').write_text(config)
PY
nginx_image=$(sed -n 's/^NGINX_IMAGE=//p' deploy/images.lock.env)
if docker container inspect sre-private-model-tls >/dev/null 2>&1; then
  echo 'Private model proxy exists; inspect it before replacing.' >&2; exit 1
fi
docker run -d --pull never --name sre-private-model-tls --label com.nvidia.sre-demo.role=private-model-tls \
  --restart unless-stopped --network host --security-opt no-new-privileges:true \
  -v "$PWD/.state/tls/server.pem:/tls/server.pem:ro" -v "$PWD/.state/tls/server-key.pem:/tls/server-key.pem:ro" \
  -v "$PWD/.state/tls/model-nginx.conf:/etc/nginx/nginx.conf:ro" "$nginx_image"
python3 - <<'PY'
import json,os,ssl,time,urllib.error,urllib.request
from pathlib import Path
s=Path('.state');ip=(s/'tls/private-ip').read_text().strip()
context=ssl.create_default_context(cafile=str(s/'tls/ca.pem'))
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=context))
for _ in range(40):
 try:opener.open('https://'+ip+':9444/v1/models',timeout=2)
 except urllib.error.HTTPError as e:
  if e.code==401:
   request=urllib.request.Request('https://'+ip+':9444/v1/models',headers={'Authorization':'Bearer '+(s/'model-proxy-key').read_text().strip()})
   try:
    with opener.open(request,timeout=5) as response:served=json.load(response)
   except urllib.error.HTTPError as denied:
    raise SystemExit('Authenticated private model access was denied (HTTP '+str(denied.code)+'); inspect the exact host source allow rule.') from None
   model=os.environ.get('SRE_MODEL_NAME') or json.loads(Path('deploy/model/lightning.json').read_text())['model_id']
   if [m['id'] for m in served['data']] != [model]:raise SystemExit('The private TLS model identity does not match the selected local model.')
   break
 except (OSError,urllib.error.URLError):pass
 time.sleep(.25)
else:raise SystemExit('Private model TLS did not become ready; inspect its container log.')
PY
echo 'Private TLS model endpoint started; existing model remains on loopback port 8000.'
