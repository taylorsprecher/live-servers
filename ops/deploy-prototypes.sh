#!/usr/bin/env bash
# Targeted deploy for the prototypes microsite ONLY (added
# 2026-11-30 — Taylor: "Remove the prototypes from the member
# store and launch a standalone microsite for purchasing them").
#
# Builds and starts the `prototypes` service, then recreates ONLY
# the gateway so it picks up the prototypes.911transedu.net vhost
# (deploy.sh's full rebuild + RAM gate is deliberately not used —
# same reasoning as ops/deploy-members.sh; deploy.sh itself is
# untouched). PREREQUISITE: tls/setup.sh has run at least once
# since the vhost was added, so the placeholder (or real) cert
# exists under tls-state/certs/prototypes/ — without it nginx
# cannot load the vhost and this script aborts at the config
# test, gateway untouched.
set -eu
cd /home/deploy/live-servers

echo "=== MEMORY BEFORE ==="
free -m

if [ ! -f tls-state/certs/prototypes/fullchain.pem ]; then
  echo "ABORT: tls-state/certs/prototypes/ cert missing — run the"
  echo "tls workflow (action=setup) first so a placeholder exists."
  exit 1
fi

echo "=== BUILD + UP prototypes only ==="
docker compose up -d --build prototypes

echo "=== WAIT FOR prototypes health (loopback) ==="
code="000"
for i in $(seq 1 15); do
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:18130/health)" || code="000"
  [ "${code}" = "200" ] && break
  sleep 4
done
echo "CHECK prototypes direct ${code}"
[ "${code}" = "200" ]

echo "=== GATEWAY CONFIG TEST (throwaway container) ==="
docker run --rm \
  -v "$PWD/gateway/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "$PWD/gateway/locations-common.conf:/etc/nginx/locations-common.conf:ro" \
  -v "$PWD/gateway/locations-members-proxy.conf:/etc/nginx/locations-members-proxy.conf:ro" \
  -v "$PWD/gateway/locations-members-redirect.conf:/etc/nginx/locations-members-redirect.conf:ro" \
  -v "$PWD/tls-state/certs:/etc/nginx/certs:ro" \
  nginx:alpine nginx -t

echo "=== GATEWAY FORCE-RECREATE (pick up current nginx.conf) ==="
docker compose up -d --force-recreate gateway
sleep 3

echo "=== HTTPS CHECK prototypes vhost (loopback) ==="
# Full validation once the Let's Encrypt cert is installed;
# before tls/issue.sh runs, the placeholder is self-signed and
# the same check runs with -k and is reported as PLACEHOLDER.
if openssl x509 -in tls-state/certs/prototypes/fullchain.pem -noout -issuer 2>/dev/null | grep -q "Let's Encrypt"; then
  code="$(curl -s --resolve prototypes.911transedu.net:443:127.0.0.1 -o /dev/null -w '%{http_code}' --max-time 10 https://prototypes.911transedu.net/health)" || code="000"
  echo "CHECK https prototypes/health ${code} (Let's Encrypt, full validation)"
  [ "${code}" = "200" ]
else
  code="$(curl -sk --resolve prototypes.911transedu.net:443:127.0.0.1 -o /dev/null -w '%{http_code}' --max-time 10 https://prototypes.911transedu.net/health)" || code="000"
  echo "CHECK https prototypes/health ${code} (PLACEHOLDER cert — run tls issue next)"
  [ "${code}" = "200" ]
fi

echo "=== GATEWAY SPOT CHECKS (read-only) ==="
for pair in \
  "members http://127.0.0.1:443/members/health" \
  "specmatrix http://127.0.0.1:443/specmatrix/health" ; do
  name="${pair%% *}"; url="${pair#* }"
  c="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "${url}")" || c="000"
  echo "CHECK ${name} ${c}"
done

echo "=== AUDITED APP (separate production stack — must be untouched) ==="
APPCODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:80/health)" || APPCODE="000"
echo "CHECK audited-app ${APPCODE}"

echo "=== MEMORY AFTER ==="
free -m
docker compose ps prototypes gateway
echo "=== DEPLOY-PROTOTYPES DONE ==="
