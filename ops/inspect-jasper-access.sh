#!/usr/bin/env bash
# Host-side runner for the read-only Jasper access inspection.
# Feeds ops/inspect-jasper-access.py to the members container's
# python3 over stdin (docker exec -i), same pattern as
# ops/delete-smoke-test-accounts.sh. The script opens the DB
# read-only; nothing on the host or in the container changes.
set -eu
SCRIPT="/home/deploy/inspect-jasper-access.py"

if [ ! -f "${SCRIPT}" ]; then
  echo "Missing ${SCRIPT} — the workflow copies it here first."
  exit 1
fi

docker exec -i live-members python3 - < "${SCRIPT}"
