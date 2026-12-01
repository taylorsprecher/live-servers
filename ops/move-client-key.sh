#!/usr/bin/env bash
# Move the CURRENT Authorize.net Public Client Key from the portal
# into place, the same way the Nov 21, 2026 credential moves ran:
# the value travels portal -> GitHub secret -> SSH stdin -> host
# .env, and is never printed, logged, or written anywhere else.
#
# Why this exists (2026-12-01): the buy-page card checkout failed
# twice at the Accept.js token step ("Your card details were not
# accepted: An error occurred during processing"). The fingerprint
# check (ops/authnet-acceptjs-pair-check.sh) proved the site's
# copies of the API Login ID and Public Client Key are identical
# everywhere they live, so the stored client key is not the current
# one for this login ID in the Merchant Interface. The fix is to
# move the CURRENT key, shown in the portal at
# Settings -> Public Client Key, into the AUTHNET_CLIENT_KEY repo
# secret; then this script's workflow
# (.github/workflows/move-client-key.yml) carries it to the host.
#
# This script is the host-side half. It reads exactly one line on
# stdin, AUTHNET_CLIENT_KEY=<value>, delivered by the workflow from
# the repo secret over SSH. It refuses anything else. The upsert
# preserves every other .env entry and the file's 0600 permissions.
# It prints only the new value's fingerprint (length + first 12 hex
# of SHA-256) so the move can be verified against
# ops/authnet-acceptjs-pair-check.sh without exposing the value.
# The Public Client Key is browser-public by design; the value
# still never appears in output, per the standing key-handling rule.
set -eu
# Resolve paths from the SCRIPT's location without cd: the workflow
# invokes this over SSH as `bash /home/deploy/live-servers/ops/...`
# with the SSH session's working directory at the deploy home, and a
# smoke test caught a `cd` here silently retargeting .env to the
# wrong directory. Script dir + repo root are computed, not assumed.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(dirname "${SCRIPT_DIR}")"
ENV_FILE="${REPO_ROOT}/.env"

client_key=""
# Parse by exact prefix, NOT by splitting on '=' (a value ending in
# '=' would be clipped; same lesson as ops/set-authnet-creds.sh).
while IFS= read -r line; do
  case "${line}" in
    AUTHNET_CLIENT_KEY=*) client_key="${line#AUTHNET_CLIENT_KEY=}" ;;
  esac
done
client_key="$(printf '%s' "${client_key}" | tr -d '[:space:]')"

if [ -z "${client_key}" ]; then
  echo "ERROR: expected exactly AUTHNET_CLIENT_KEY=<value> on stdin" >&2
  exit 1
fi

old_fp=""
if grep -q '^AUTHNET_CLIENT_KEY=' "${ENV_FILE}" 2>/dev/null; then
  old_v="$(grep -E '^AUTHNET_CLIENT_KEY=' "${ENV_FILE}" | tail -1 | cut -d= -f2- | tr -d '[:space:]')"
  old_fp="len=${#old_v} fp=$(printf '%s' "${old_v}" | sha256sum | cut -c1-12)"
fi

touch "${ENV_FILE}"
tmp="$(mktemp)"
trap 'rm -f "${tmp}"' EXIT
grep -v -E '^AUTHNET_CLIENT_KEY=' "${ENV_FILE}" > "${tmp}" || true
printf 'AUTHNET_CLIENT_KEY=%s\n' "${client_key}" >> "${tmp}"
chmod 600 "${tmp}"
mv "${tmp}" "${ENV_FILE}"
trap - EXIT

new_fp="len=${#client_key} fp=$(printf '%s' "${client_key}" | sha256sum | cut -c1-12)"
echo "AUTHNET_CLIENT_KEY moved into host .env (value not shown)."
echo "old: ${old_fp:-none on file}"
echo "new: ${new_fp}"
echo "The members service picks the new key up on its next up;"
echo "the move-client-key workflow redeploys members right after this."
