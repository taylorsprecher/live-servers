#!/usr/bin/env bash
# Host-side runner for the payment-state export (Taylor, Dec 18 2026:
# "Rework the payment watch so it runs without signing in"). Same
# pattern as ops/confirm-order.sh: copies ops/payment_state_export.py
# into the live-members container and runs it there. The script reads
# /data/members.db read-only and prints one JSON document to stdout —
# that JSON is this script's only stdout. No web sign-in, no
# password, no session; changes nothing.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
docker cp "$SCRIPT_DIR/payment_state_export.py" live-members:/tmp/payment_state_export.py
rc=0
docker exec live-members python3 /tmp/payment_state_export.py || rc=$?
docker exec live-members rm -f /tmp/payment_state_export.py
exit "$rc"
