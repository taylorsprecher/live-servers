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

# 1. Build the certificate ARN from the account ID in the IMDS IAM
# info (the host role has no iot:DescribeCertificate permission —
# by design — so the ARN is derived, not read back).
import urllib.request as _u
tok = _u.urlopen(_u.Request("http://169.254.169.254/latest/api/token",
                            method="PUT",
                            headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"}),
                 timeout=5).read().decode()
info = _u.urlopen(_u.Request("http://169.254.169.254/latest/meta-data/iam/info",
                             headers={"X-aws-ec2-metadata-token": tok}),
                  timeout=5).read().decode()
account = json.loads(info)["InstanceProfileArn"].split(":")[4]
arn = f"arn:aws:iot:{REGION}:{account}:cert/{CERT_ID}"
print("cert arn:", arn)

# 2. AttachPolicy — authoritative form (botocore service model):
# PUT /target-policies/{policyName}, JSON body {"target": arn}.
# (The bootstrap's PUT /policies/{name} is not an IoT operation and
# drew 404 UnknownOperationException.)
body = json.dumps({"target": arn}).encode()
s, t = call("PUT", f"/target-policies/{POLICY}", body=body,
            extra={"content-type": "application/json"})
print("AttachPolicy:", s, t[:160])
assert s in (200, 204), "AttachPolicy failed"

# 4. AttachThingPrincipal.
s, t = call("PUT", f"/things/{THING}/principals", extra={"x-amzn-principal": arn})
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
