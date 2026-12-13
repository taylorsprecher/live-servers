#!/usr/bin/env bash
# Host-side runner for the one-time owner password-reset link.
# Feeds ops/owner_reset.py to the live members container's python3
# over stdin (the pwset-verify pattern) and prints the single line
# the script emits: the reset URL. Changes nothing else.
set -eu
SCRIPT="/home/deploy/owner_reset.py"

if [ ! -f "${SCRIPT}" ]; then
  echo "Missing ${SCRIPT} — the workflow copies it here first."
  exit 1
fi

docker exec -i live-members python3 - < "${SCRIPT}"
