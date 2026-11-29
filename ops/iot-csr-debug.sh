#!/usr/bin/env bash
# Debug the IoT CreateCertificateFromCsr HTTP 400 (2026-11-29).
# Prints the CSR's public text (safe: a CSR is public material) and
# retries the signed POST capturing response HEADERS (x-amzn-ErrorType)
# as well as the body. Creates nothing new if AWS rejects again; if
# AWS accepts, the cert lands in AWS but the files are NOT written
# here — the bootstrap remains the writer of record, so note the
# certificateId from this output if it succeeds.
set -u
D=/home/deploy/live-servers/secrets/usb-sovereign
cd /home/deploy/live-servers
echo "=== CSR text (public material) ==="
openssl req -in "$D/device.csr" -text -noout | head -30
echo "=== openssl version ==="
openssl version
echo "=== signed POST retry with headers ==="
USB_SOV_BOOTSTRAP_CSR="$D/device.csr" python3 - services/usb-sovereign/aws-activation <<'PYEOF'
import os, sys, urllib.request, urllib.error
sys.path.insert(0, sys.argv[1])
from sigv4 import default_credentials, sign_request
REGION, HOST = "us-west-2", "iot.us-west-2.amazonaws.com"
creds = default_credentials()
csr = open(os.environ["USB_SOV_BOOTSTRAP_CSR"], "rb").read()
headers = sign_request("POST", HOST, REGION, "iot", creds,
                       path="/certificates", query="setAsActive=true",
                       headers={"content-type": "text/plain"}, body=csr)
req = urllib.request.Request("https://" + HOST + "/certificates?setAsActive=true",
                             data=csr, headers=headers, method="POST")
try:
    with urllib.request.urlopen(req, timeout=20) as resp:
        print("HTTP", resp.status)
        print(resp.read().decode())
except urllib.error.HTTPError as exc:
    print("HTTP", exc.code)
    for k, v in exc.headers.items():
        print(f"HEADER {k}: {v}")
    print("BODY:", exc.read().decode("utf-8", "replace"))
PYEOF
echo "done"
