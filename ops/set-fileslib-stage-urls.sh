#!/usr/bin/env bash
# Upsert the Files Library staging capability URLs and the staged
# archive's SHA-256 into the host .env. Same pattern as
# ops/set-plaid-snapshot-token.sh / ops/set-flex-snapshot-token.sh.
#
# The values arrive on stdin as KEY=value lines, never as
# command-line arguments. This script accepts exactly the two
# FILESLIB_STAGE_* keys with non-empty values and refuses anything
# else, so it cannot be used to write arbitrary .env entries. All
# other .env entries are preserved; the file keeps 0600
# permissions.
#
# NOTE on whitespace: FILESLIB_STAGE_URLS is a space-separated list
# of short-lived capability URLs (one per archive part, in order),
# so unlike the single-token scripts this one trims only the ends
# of the value — stripping internal whitespace would corrupt the
# list. The primary consumer remains the deploy-files-library
# workflow, which reads the repo secrets directly in the runner;
# this upsert keeps the pair provisioned on the host by the same
# machinery as the other staged secrets.
set -eu
cd "$(dirname "$0")/.."
ENV_FILE=".env"

urls=""
sha=""
while IFS='=' read -r k v; do
  # Trim leading/trailing whitespace only (see NOTE above).
  v="$(printf '%s' "${v}" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
  case "${k}" in
    FILESLIB_STAGE_URLS) urls="${v}" ;;
    FILESLIB_STAGE_SHA256) sha="$(printf '%s' "${v}" | tr -d '[:space:]')" ;;
    *) echo "ERROR: unexpected key '${k}'" >&2; exit 1 ;;
  esac
done

if [ -z "${urls}" ] || [ -z "${sha}" ]; then
  echo "ERROR: expected non-empty FILESLIB_STAGE_URLS and FILESLIB_STAGE_SHA256 lines on stdin" >&2
  exit 1
fi

touch "${ENV_FILE}"
tmp="$(mktemp)"
trap 'rm -f "${tmp}"' EXIT
grep -v -E '^FILESLIB_STAGE_(URLS|SHA256)=' "${ENV_FILE}" > "${tmp}" || true
printf 'FILESLIB_STAGE_URLS=%s\n' "${urls}" >> "${tmp}"
printf 'FILESLIB_STAGE_SHA256=%s\n' "${sha}" >> "${tmp}"
chmod 600 "${tmp}"
mv "${tmp}" "${ENV_FILE}"
trap - EXIT
echo "FILESLIB_STAGE_URLS and FILESLIB_STAGE_SHA256 upserted into host .env."
