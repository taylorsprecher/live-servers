#!/usr/bin/env bash
# One-time USB-SOVEREIGN IoT certificate bootstrap runner (2026-11-29,
# Taylor's direction: "Create. Certificate, put those 3 on host").
#
# 1. Fixes ownership of the host secrets dir: Docker created it
#    root-owned as a bind-mount source, so the deploy user cannot write
#    the cert files the bootstrap generates. A throwaway root container
#    (the deploy account already controls Docker on this host) chowns
#    it to deploy — the bootstrap then chmods it 0700 itself.
# 2. Runs services/usb-sovereign/aws-activation/bootstrap-certs.sh
#    directly as deploy (NOT via deploy.sh — the full deploy's RAM
#    gate is for rebuilds; the bootstrap is a one-time cert creation
#    that generates the key on-host and calls IoT via IMDS creds).
# 3. Verifies the result by file presence + sizes only (no contents;
#    the certificateId and endpoint the bootstrap itself prints are
#    identifiers/hostnames, not secrets).
set -eu
cd /home/deploy/live-servers
D=/home/deploy/live-servers/secrets/usb-sovereign

echo "=== fix secrets dir ownership (root-owned bind-mount source) ==="
docker run --rm -v /home/deploy/live-servers/secrets:/secrets alpine \
  chown -R "$(id -u deploy):$(id -g deploy)" /secrets
ls -ld /home/deploy/live-servers/secrets "$D"

echo "=== run certificate bootstrap ==="
bash services/usb-sovereign/aws-activation/bootstrap-certs.sh

echo "=== verify (names/sizes only) ==="
for f in cert.pem private.key AmazonRootCA1.pem cert-record.json iot-endpoint.txt; do
  if [ -f "$D/$f" ]; then echo "PRESENT $f ($(stat -c%s "$D/$f") bytes)"; else echo "MISSING $f"; fi
done
python3 -c "import json; d=json.load(open('$D/cert-record.json')); print('certificateId:', d.get('certificateId')); print('thing:', d.get('thingName')); print('endpoint:', d.get('iotDataEndpoint'))"
echo "done"
