#!/usr/bin/env bash
# Read-only probe for the USB-SOVEREIGN IoT bootstrap prerequisites.
# Changes nothing. Prints no credential values (role NAME only).
set -u
echo "=== IMDS instance profile ==="
TOKEN="$(curl -s -X PUT 'http://169.254.169.254/latest/api/token' -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' --max-time 5 || true)"
if [ -n "$TOKEN" ]; then
  ROLE="$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" --max-time 5 http://169.254.169.254/latest/meta-data/iam/security-credentials/ || true)"
  if [ -n "$ROLE" ]; then echo "instance profile role: $ROLE"; else echo "NO instance profile attached (empty security-credentials)"; fi
else
  echo "IMDSv2 token fetch failed"
fi
echo "=== secrets dir writability for deploy ==="
D=/home/deploy/live-servers/secrets/usb-sovereign
ls -ld /home/deploy/live-servers/secrets "$D" 2>/dev/null
if [ -w "$D" ]; then echo "deploy CAN write to $D"; else echo "deploy CANNOT write to $D"; fi
echo "=== sudo check (non-interactive) ==="
if sudo -n true 2>/dev/null; then echo "deploy has passwordless sudo"; else echo "deploy has NO passwordless sudo"; fi
echo "=== tools on host ==="
command -v openssl && command -v python3 && command -v curl
echo "=== deploy.sh bootstrap hook present? ==="
grep -n "USB_SOV_BOOTSTRAP" /home/deploy/live-servers/deploy.sh | head -3 || echo "no bootstrap hook found in host deploy.sh"
echo "done"
