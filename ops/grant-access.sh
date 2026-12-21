#!/usr/bin/env bash
# Host-side runner for the owner grant (Taylor, Dec 21 2026: "Rework
# the past-buyer watch to run sign-in-free"). Same pattern as
# ops/confirm-order.sh: copies ops/grant_access.py into the
# live-members container and runs it for exactly one member email
# (and optional course key, default ccce) passed as arguments.
# Changes nothing else. No web sign-in, no password, no session.
set -euo pipefail
EMAIL="${1:?member email required}"
COURSE_KEY="${2:-ccce}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
docker cp "$SCRIPT_DIR/grant_access.py" live-members:/tmp/grant_access.py
docker exec live-members python3 /tmp/grant_access.py "$EMAIL" "$COURSE_KEY"
docker exec live-members rm -f /tmp/grant_access.py
