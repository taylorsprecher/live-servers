#!/usr/bin/env bash
# Diagnostic for the Accept.js "An error occurred during processing"
# failure on the member-site buy pages (first seen 2026-12-01, twice).
#
# Accept.js validates the (API Login ID, Public Client Key) pair
# browser-side before it tokenizes a card. The ledger credential
# check cannot see this pair: the ledger holds no client key. This
# script compares FINGERPRINTS ONLY of the pair as the two host
# containers actually receive it:
#
#   1. From the host .env (the compose interpolation source).
#   2. From inside the running members container's environment.
#   3. From inside the running payledger container's environment
#      (login ID only — the ledger has no client key by design).
#
# A fingerprint is: byte length + first 12 hex chars of the value's
# SHA-256. That is enough to prove two copies identical or different
# and NOT enough to reconstruct or use the value. The Public Client
# Key is browser-public by design (it ships in every buy page), and
# the API Login ID ships with it; fingerprints of both are safe in
# logs. No full value is printed, written, or transmitted anywhere.
#
# Read-only: this script changes nothing on the host.
set -eu
cd /home/deploy/live-servers

fp() {
  # $1 = raw value on stdin -> "len=N sha256[0:12]=xxxxxxxxxxxx"
  local v
  v="$(cat)"
  if [ -z "${v}" ]; then
    echo "MISSING/EMPTY"
    return
  fi
  local h
  h="$(printf '%s' "${v}" | sha256sum | cut -c1-12)"
  echo "len=${#v} fp=${h}"
}

env_val() {
  # $1 = key. Prints the value of KEY=... from the host .env (last
  # occurrence wins, matching compose), or nothing when absent.
  grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '[:space:]' || true
}

container_val() {
  # $1 = compose service, $2 = key. Prints the value from the
  # running container's environment, or nothing.
  docker compose exec -T "$1" printenv "$2" 2>/dev/null | tr -d '[:space:]' || true
}

echo "=== host .env (compose source) ==="
echo "AUTHNET_API_LOGIN_ID : $(env_val AUTHNET_API_LOGIN_ID | fp)"
echo "AUTHNET_CLIENT_KEY   : $(env_val AUTHNET_CLIENT_KEY | fp)"
echo "AUTHNET_CARD_ENABLED : $(env_val AUTHNET_CARD_ENABLED | fp)"
echo "AUTHNET_ENV          : $(env_val AUTHNET_ENV | fp)"

echo "=== members container (what the buy page embeds) ==="
echo "AUTHNET_API_LOGIN_ID : $(container_val members AUTHNET_API_LOGIN_ID | fp)"
echo "AUTHNET_CLIENT_KEY   : $(container_val members AUTHNET_CLIENT_KEY | fp)"
echo "AUTHNET_CARD_ENABLED : $(container_val members AUTHNET_CARD_ENABLED | fp)"
echo "AUTHNET_ENV          : $(container_val members AUTHNET_ENV | fp)"

echo "=== payledger container (login ID only, by design) ==="
echo "AUTHNET_API_LOGIN_ID : $(container_val payledger AUTHNET_API_LOGIN_ID | fp)"
echo "AUTHNET_ENV          : $(container_val payledger AUTHNET_ENV | fp)"

echo "=== read ==="
echo "If the members login fp != payledger login fp, the two halves of"
echo "the site disagree about the merchant identity. If the members"
echo "client-key fp != the .env client-key fp, the container is stale."
echo "If all fingerprints match across .env and containers, the pair"
echo "the browser receives is at least self-consistent, and the fault"
echo "sits on the Authorize.net side (client key not the current one"
echo "for this login ID in the Merchant Interface)."
