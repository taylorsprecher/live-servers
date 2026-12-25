#!/usr/bin/env bash
# Point the member site's Auth0 callback at the TRAINING site by
# upserting AUTH0_CALLBACK_URL=https://911transedu.net/members/auth0/callback
# into the host .env (compose interpolation source). Same pattern
# as ops/set-card-enabled.sh.
#
# Prepared Dec 25, 2026 at Taylor's direction (checkout moved to
# the training site; the Auth0 post-MFA landing moves with it).
# PREREQUISITE: the URL must already be in the Auth0 app's Allowed
# Callback URLs in the dashboard, or Auth0 will refuse the
# redirect and every MFA sign-in will fail.
#
# Called over SSH by .github/workflows/deploy-members.yml ONLY
# when the dispatcher explicitly set the workflow's
# auth0_callback_training_site input true — that input is the
# deliberate on-switch. The value arrives on stdin as one
# KEY=value line, never as a command-line argument. This script
# accepts exactly the one approved URL and refuses anything
# else, so it cannot be used to write arbitrary .env entries.
# All other .env entries are preserved; the file keeps 0600
# permissions. Once upserted, the value persists in the host
# .env across later plain deploys (nothing else writes this
# key). Revert = remove the AUTH0_CALLBACK_URL line from the
# host .env and recreate the members service; config.py then
# falls back to the members-host default.
set -eu
cd "$(dirname "$0")/.."
ENV_FILE=".env"
EXPECTED="https://911transedu.net/members/auth0/callback"

value=""
while IFS='=' read -r k v; do
  case "${k}" in
    AUTH0_CALLBACK_URL) value="$(printf '%s' "${v}" | tr -d '[:space:]')" ;;
  esac
done

if [ "${value}" != "${EXPECTED}" ]; then
  echo "ERROR: expected exactly AUTH0_CALLBACK_URL=${EXPECTED} on stdin" >&2
  exit 1
fi

touch "${ENV_FILE}"
tmp="$(mktemp)"
trap 'rm -f "${tmp}"' EXIT
grep -v -E '^AUTH0_CALLBACK_URL=' "${ENV_FILE}" > "${tmp}" || true
printf 'AUTH0_CALLBACK_URL=%s\n' "${EXPECTED}" >> "${tmp}"
chmod 600 "${tmp}"
mv "${tmp}" "${ENV_FILE}"
trap - EXIT
echo "AUTH0_CALLBACK_URL=${EXPECTED} upserted into host .env (the Auth0 callback moves to the training site on the next members up)."
