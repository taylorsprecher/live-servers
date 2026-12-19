#!/usr/bin/env bash
# Host-side runner for the Auth0 token-exchange probe
# (Taylor, Dec 18 2026). Same pattern as ops/check-authnet-api.sh:
# copies ops/auth0-exchange-probe.py into the live-members
# container and runs it there, so the AUTH0_* values come from
# the container's own environment (host .env via compose) and
# never leave it. Only the probe's verdict lines come back.
# Changes nothing.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
docker cp "$SCRIPT_DIR/auth0-exchange-probe.py" live-members:/tmp/auth0-exchange-probe.py
rc=0
docker exec live-members python3 /tmp/auth0-exchange-probe.py || rc=$?
docker exec live-members rm -f /tmp/auth0-exchange-probe.py
exit "$rc"
