#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
command -v python3 >/dev/null || { echo 'Python is required.' >&2; exit 1; }
command -v openssl >/dev/null || { echo 'OpenSSL is required.' >&2; exit 1; }
: "${SRE_PRIVATE_IP:?Set the stable RFC1918 host address reachable from the OpenShell gateway.}"
python3 - "$SRE_PRIVATE_IP" <<'PY'
import ipaddress,sys
ip=ipaddress.ip_address(sys.argv[1])
assert ip.version==4 and any(ip in ipaddress.ip_network(n) for n in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16']), 'Use a stable RFC1918 IPv4 address'
PY
mkdir -p .state/tls
[[ ! -e .state/tls/ca-key.pem ]] || { echo 'TLS authority exists; inspect it before changing addresses.' >&2; exit 1; }
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 90 -subj '/CN=Local SRE Demo CA' \
  -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
  -addext 'keyUsage=critical,keyCertSign,cRLSign' -addext 'subjectKeyIdentifier=hash' \
  -keyout .state/tls/ca-key.pem -out .state/tls/ca.pem > .state/tls/prepare.log 2>&1
openssl req -newkey rsa:3072 -nodes -subj '/CN=Local SRE private tools' -keyout .state/tls/server-key.pem -out .state/tls/server.csr >> .state/tls/prepare.log 2>&1
printf 'subjectAltName=IP:%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' "$SRE_PRIVATE_IP" > .state/tls/server.ext
openssl x509 -req -in .state/tls/server.csr -CA .state/tls/ca.pem -CAkey .state/tls/ca-key.pem -CAcreateserial -days 60 -sha256 -extfile .state/tls/server.ext -out .state/tls/server.pem >> .state/tls/prepare.log 2>&1
printf '%s\n' "$SRE_PRIVATE_IP" > .state/tls/private-ip
echo 'Exact-IP private server certificate prepared. Supply ca.pem before NemoClaw onboarding.'
