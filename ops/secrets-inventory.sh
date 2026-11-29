#!/usr/bin/env bash
# Read-only inventory of the host-managed secrets directory.
# Prints NAMES, sizes, permissions and timestamps ONLY — never contents.
# Purpose (2026-11-29): the deploy rsync --delete tried to remove
# secrets/usb-sovereign and failed with Permission denied; verify what
# is actually on the host before any "recovery" is attempted.
set -u
BASE=/home/deploy/live-servers/secrets
echo "=== secrets dir ==="
ls -la /home/deploy/live-servers/ | grep -E "secrets" || echo "no secrets entry in repo root listing"
echo "=== tree (names/sizes/perms only) ==="
if [ -d "$BASE" ]; then
  find "$BASE" -printf '%M %u:%g %s %TY-%Tm-%Td %TH:%TM %p\n' | sort -k6
else
  echo "MISSING: $BASE does not exist"
fi
echo "=== expected usb-sovereign files ==="
for f in cert.pem private.key AmazonRootCA1.pem; do
  if [ -f "$BASE/usb-sovereign/$f" ]; then
    echo "PRESENT $f ($(stat -c%s "$BASE/usb-sovereign/$f") bytes)"
  else
    echo "MISSING $f"
  fi
done
echo "=== usb-sovereign service health (via gateway) ==="
curl -s -o /dev/null -w 'usb api status: %{http_code}\n' --max-time 10 http://127.0.0.1:443/usb/api/status || echo "curl failed"
echo "=== docker mount check ==="
docker ps --format '{{.Names}} {{.Status}}' | grep -i usb || echo "no usb container listed"
echo "=== S3 fleet backup listing (names only) ==="
ls /home/deploy/live-servers/tls-state/ 2>/dev/null | head -5 || true
echo "done"
