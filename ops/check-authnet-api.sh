#!/usr/bin/env bash
# Host-side runner for the Authorize.net API credential check
# (Taylor, Dec 18 2026). Same pattern as ops/confirm-order.sh:
# copies ops/check_authnet_api.py into the container and runs it
# there. The container is live-payledger — the one whose compose
# environment carries BOTH AUTHNET_API_LOGIN_ID and
# AUTHNET_TRANSACTION_KEY from the host .env (live-members receives
# only the login ID, so the pair cannot be checked there). The
# credential values stay inside the container's environment; only
# the script's PASS/FAIL line comes back. Changes nothing.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
docker cp "$SCRIPT_DIR/check_authnet_api.py" live-payledger:/tmp/check_authnet_api.py
rc=0
docker exec live-payledger python3 /tmp/check_authnet_api.py || rc=$?
docker exec live-payledger rm -f /tmp/check_authnet_api.py
exit "$rc"
