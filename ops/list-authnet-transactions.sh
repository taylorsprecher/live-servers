#!/usr/bin/env bash
# Host-side runner for the Authorize.net December transaction list
# (Taylor, Dec 19 2026). Same pattern as ops/check-authnet-api.sh:
# copies ops/list_authnet_transactions.py into the live-payledger
# container (whose compose environment carries BOTH
# AUTHNET_API_LOGIN_ID and AUTHNET_TRANSACTION_KEY from the host
# .env) and runs it there. Read-only reporting calls only; the
# credential values stay inside the container's environment and
# only the script's transaction-metadata output comes back.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
docker cp "$SCRIPT_DIR/list_authnet_transactions.py" live-payledger:/tmp/list_authnet_transactions.py
rc=0
docker exec live-payledger python3 /tmp/list_authnet_transactions.py || rc=$?
docker exec live-payledger rm -f /tmp/list_authnet_transactions.py
exit "$rc"
