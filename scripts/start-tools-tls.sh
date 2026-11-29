#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Linux ]] || { echo 'The private TLS proxy requires the Linux target.' >&2; exit 1; }
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
: "${SRE_OPENSHELL_SUBNET:?Set the inspected OpenShell gateway source subnet.}"
python3 - "$SRE_OPENSHELL_SUBNET" "${SRE_HOST_SOURCE_IP:-}" <<'PY'
import ipaddress,json,subprocess,sys
n=ipaddress.ip_network(sys.argv[1]);assert n.version==4 and n.is_private and n.prefixlen>=16
if sys.argv[2]:
 ip=ipaddress.ip_address(sys.argv[2]); local={a['local'] for n in json.loads(subprocess.check_output(['ip','-j','addr'])) for a in n.get('addr_info',[])}
 assert ip.version==4 and ip.is_private and str(ip) in local
PY
private_ip=$(cat .state/tls/private-ip)
host_allow=''
if [[ -n "${SRE_HOST_SOURCE_IP:-}" ]]; then host_allow="allow ${SRE_HOST_SOURCE_IP};"; fi
cat > .state/tls/nginx.conf <<EOF
events {}
http {
  access_log off;
  server {
    listen ${private_ip}:9443 ssl;
    ssl_certificate /tls/server.pem;
    ssl_certificate_key /tls/server-key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 16k;
    allow ${SRE_OPENSHELL_SUBNET};
    allow 127.0.0.1;
    allow ${private_ip};
    ${host_allow}
    deny all;
    location = /mcp { proxy_pass http://127.0.0.1:8090/mcp; proxy_set_header Host 127.0.0.1; proxy_buffering off; }
    location / { return 404; }
  }
}
EOF
nginx_image=$(sed -n 's/^NGINX_IMAGE=//p' deploy/images.lock.env)
if docker container inspect sre-private-tools-tls >/dev/null 2>&1; then
  echo 'Private tools proxy exists. Inspect it before replacing it.' >&2; exit 1
fi
docker run -d --name sre-private-tools-tls --label com.nvidia.sre-demo.role=private-tools-tls --restart unless-stopped --network host \
  --security-opt no-new-privileges:true -v "$PWD/.state/tls/server.pem:/tls/server.pem:ro" \
  -v "$PWD/.state/tls/server-key.pem:/tls/server-key.pem:ro" -v "$PWD/.state/tls/nginx.conf:/etc/nginx/nginx.conf:ro" "$nginx_image"
echo 'Private HTTPS MCP proxy started. Verify TLS and reachability before managed registration.'
