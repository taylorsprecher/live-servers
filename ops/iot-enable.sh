#!/usr/bin/env bash
# Stage 3 enablement for the USB-SOVEREIGN live AWS sinks (runbook:
# services/usb-sovereign/aws-activation/README.md), run 2026-11-29 at
# Taylor's direction ("Finish"). Sets the host .env flags — values are
# flags, names and a hostname only; no secrets. Idempotent: each key
# is replaced in place if present, appended if absent. The endpoint
# is read from the bootstrap's iot-endpoint.txt, never hardcoded.
set -eu
cd /home/deploy/live-servers
ENV_FILE=/home/deploy/live-servers/.env
ENDPOINT="$(cat /home/deploy/live-servers/secrets/usb-sovereign/iot-endpoint.txt)"
touch "$ENV_FILE"
set_kv() {
  local key="$1" val="$2"
  if grep -q "^${key}=" "$ENV_FILE"; then
    sed -i "s|^${key}=.*|${key}=${val}|" "$ENV_FILE"
  else
    echo "${key}=${val}" >> "$ENV_FILE"
  fi
}
set_kv USB_SOV_AWS_ENABLED 1
set_kv USB_SOV_AWS_IOT 1
set_kv USB_SOV_AWS_S3 1
set_kv USB_SOV_AWS_REGION us-west-2
set_kv USB_SOV_S3_BUCKET 911transedu-serial-batches
set_kv USB_SOV_IOT_ENDPOINT "$ENDPOINT"
echo "=== host .env USB_SOV_* now ==="
grep "^USB_SOV_" "$ENV_FILE"
