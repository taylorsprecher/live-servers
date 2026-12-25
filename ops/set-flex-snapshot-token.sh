#!/usr/bin/env bash
# Upsert the Flex screenshot snapshot intake token into the host
# .env (compose interpolation source). Same pattern as
# ops/set-plaid-snapshot-token.sh.
#
# Called over SSH by .github/workflows/deploy-members.yml on
# every deploy-members run, with the value taken from the repo
# secret of the same name. The value arrives on stdin as one
# KEY=value line, never as a command-line argument. This script
# accepts exactly that one key with a non-empty value and
# refuses anything else, so it cannot be used to write arbitrary
# .env entries. All other .env entries are preserved; the file
# keeps 0600 permissions.
set -eu
cd "$(dirname "$0")/.."
ENV_FILE=".env"

value=""
while IFS='=' read -r k v; do
  case "${k}" in
    FLEX_SNAPSHOT_TOKEN) value="$(printf '%s' "${v}" | tr -d '[:space:]')" ;;
    *) echo "ERROR: unexpected key '${k}'" >&2; exit 1 ;;
  esac
done

if [ -z "${value}" ]; then
  echo "ERROR: expected exactly one non-empty FLEX_SNAPSHOT_TOKEN line on stdin" >&2
  exit 1
fi

touch "${ENV_FILE}"
tmp="$(mktemp)"
trap 'rm -f "${tmp}"' EXIT
grep -v -E '^FLEX_SNAPSHOT_TOKEN=' "${ENV_FILE}" > "${tmp}" || true
printf 'FLEX_SNAPSHOT_TOKEN=%s\n' "${value}" >> "${tmp}"
chmod 600 "${tmp}"
mv "${tmp}" "${ENV_FILE}"
trap - EXIT
echo "FLEX_SNAPSHOT_TOKEN upserted into host .env (the flex-snapshot intake arms on the next members up)."
