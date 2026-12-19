#!/usr/bin/env bash
# Host-side reader for the member site's Auth0 callback
# rejection lines (Taylor, Dec 18 2026). Since the 2026-12-18
# callback fix, every rejected Auth0 return logs one structured
# "auth0 reject branch=..." line (app_pkg/auth0_mfa.py
# log_reject) into the live-members container log. This prints
# the last 24 hours of those lines and nothing else — the lines
# carry no codes, tokens, or secrets by construction.
set -euo pipefail
docker logs live-members --since 24h 2>&1 | grep "auth0 reject" | tail -40 || true
