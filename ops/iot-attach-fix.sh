#!/usr/bin/env bash
# Finish the IoT bootstrap attaches (2026-11-29). The certificate was
# already created by bootstrap-certs.sh (id below) and cert.pem is on
# the host; AttachPolicy in the bootstrap's form (PUT + JSON target)
# drew 404 UnknownOperationException, so this script verifies state
# with signed GETs, tries the documented attach forms in order, then
# writes cert-record.json + iot-endpoint.txt exactly as the bootstrap
# would have. Prints identifiers/hostnames only — no key material.
set -u
D=/home/deploy/live-servers/secrets/usb-sovereign
cd /home/deploy/live-servers
CERT_ID=256c9968bb6a8b636ab214932ee86707216301bf5e783b02c18b9be765026b13
USB_SOV_FIX_CERT_ID=$CERT_ID USB_SOV_FIX_DIR=$D python3 - services/usb-sovereign/aws-activation <<'PYEOF'
import json, os, sys, urllib.request, urllib.error
sys.path.insert(0, sys.argv[1])
from sigv4 import default_credentials, sign_request

REGION, HOST = "us-west-2", "iot.us-west-2.amazonaws.com"
THING, POLICY = "SovereignBridge", "SovereignBridgePolicy"
CERT_ID = os.environ["USB_SOV_FIX_CERT_ID"]
D = os.environ["USB_SOV_FIX_DIR"]
creds = default_credentials()

def call(method, path, query="", body=b"", extra=None):
    headers = sign_request(method, HOST, REGION, "iot", creds, path=path,
                           query=query, headers=extra or {}, body=body)
    url = f"https://{HOST}{path}" + (f"?{query}" if query else "")
    req = urllib.request.Request(url, data=body if method != "GET" else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")

# 1. Verify the certificate and get its ARN.
s, t = call("GET", f"/certificates/{CERT_ID}")
print("DescribeCertificate:", s)
cert = json.loads(t)["certificateDescription"]
arn = cert["certificateArn"]; status = cert["status"]
print("cert status:", status, "| arn:", arn)
assert status == "ACTIVE", "certificate is not ACTIVE"

# 2. Verify policy and thing exist.
s, t = call("GET", f"/policies/{POLICY}")
print("GetPolicy:", s)
s, t = call("GET", f"/things/{THING}")
print("GetThing:", s)

# 3. AttachPolicy — try the forms in order.
body = json.dumps({"target": arn}).encode()
attempts = [
    ("POST", f"/policies/{POLICY}", body, {"content-type": "application/json"}),
    ("PUT", f"/policies/{POLICY}", b"", {"x-amz-principal": arn}),
]
attached = None
for method, path, b, extra in attempts:
    s, t = call(method, path, body=b, extra=extra)
    print(f"AttachPolicy try {method} {path}: {s} {t[:120]}")
    if s in (200, 204):
        attached = f"{method} {path}"
        break
assert attached, "AttachPolicy failed in all known forms"
print("policy attached via:", attached)

# 4. AttachThingPrincipal.
s, t = call("PUT", f"/things/{THING}/principals", extra={"x-amz-principal": arn})
print("AttachThingPrincipal:", s, t[:120])
assert s in (200, 204), "AttachThingPrincipal failed"

# 5. Endpoint + record files (same shapes the bootstrap writes).
s, t = call("GET", "/endpoint", query="endpointType=iot%3AData-ATS")
endpoint = json.loads(t)["endpointAddress"]
print("endpoint:", endpoint)
with open(os.path.join(D, "iot-endpoint.txt"), "w") as fh:
    fh.write(endpoint + "\n")
record = {"certificateId": CERT_ID, "certificateArn": arn,
          "thingName": THING, "policyName": POLICY, "region": REGION,
          "iotDataEndpoint": endpoint}
rec = os.path.join(D, "cert-record.json")
with open(rec, "w") as fh:
    json.dump(record, fh, indent=2)
os.chmod(rec, 0o600)
print("record written")
PYEOF
echo "=== verify (names/sizes only) ==="
for f in cert.pem private.key AmazonRootCA1.pem cert-record.json iot-endpoint.txt; do
  if [ -f "$D/$f" ]; then echo "PRESENT $f ($(stat -c%s "$D/$f") bytes)"; else echo "MISSING $f"; fi
done
ls -ld "$D"
echo "done"
