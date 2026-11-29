#!/usr/bin/env bash
# Host-side runner for the owner password-set tool verification.
#
# Feeds ops/pwset-verify.py to the live members container's python3
# over stdin (docker exec -i), the same pattern as
# delete-smoke-test-accounts.sh. The script verifies the DEPLOYED
# app code against a /tmp COPY of the live DB — the real database
# is only ever read, and the script proves at the end that every
# real member's password hash and all counts are unchanged.
set -eu
SCRIPT="/home/deploy/pwset-verify.py"

if [ ! -f "${SCRIPT}" ]; then
  echo "Missing ${SCRIPT} — the workflow copies it here first."
  exit 1
fi

docker exec -i live-members python3 - < "${SCRIPT}"
