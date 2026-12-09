#!/usr/bin/env bash
# Host-side runner for the per-order confirm (Taylor, Dec 9 2026).
# Copies ops/confirm_order.py into the live-members container and runs
# it for exactly one order id passed as $1. Changes nothing else.
set -euo pipefail
ORDER_ID="${1:?order id required}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
docker cp "$SCRIPT_DIR/confirm_order.py" live-members:/tmp/confirm_order.py
docker exec live-members python3 /tmp/confirm_order.py "$ORDER_ID"
docker exec live-members rm -f /tmp/confirm_order.py
