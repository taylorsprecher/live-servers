#!/usr/bin/env bash
# Set the member site's Bitcoin deposit address by upserting
# BITCOIN_DEPOSIT_ADDRESS=<value> into the host .env (compose
# interpolation source). Same pattern as ops/set-card-enabled.sh.
#
# Called over SSH by .github/workflows/deploy-members.yml ONLY
# when the dispatcher explicitly set the workflow's
# bitcoin_deposit_address input — that input is the deliberate
# on-switch. The value arrives on stdin as one KEY=value line,
# never as a command-line argument. This script accepts exactly
# one BITCOIN_DEPOSIT_ADDRESS line whose value is a single
# non-empty token with no whitespace, and refuses anything else,
# so it cannot be used to write arbitrary .env entries. All other
# .env entries are preserved; the file keeps 0600 permissions.
set -eu
cd "$(dirname "$0")/.."
ENV_FILE=".env"

value=""
lines=0
while IFS='=' read -r k v; do
  lines=$((lines + 1))
  case "${k}" in
    BITCOIN_DEPOSIT_ADDRESS) value="${v}" ;;
    *) echo "ERROR: unexpected key on stdin: ${k}" >&2; exit 1 ;;
  esac
done

if [ "${lines}" != "1" ]; then
  echo "ERROR: expected exactly one BITCOIN_DEPOSIT_ADDRESS line on stdin" >&2
  exit 1
fi

case "${value}" in
  ""|*[[:space:]]*)
    echo "ERROR: BITCOIN_DEPOSIT_ADDRESS value must be a single non-empty token with no whitespace" >&2
    exit 1
    ;;
esac

# Docker Compose interpolates $VAR references in .env values, so a
# leading $ in the value would be read as a variable reference and
# blanked. Store it doubled ($$) — compose resolves $$ to a literal $,
# so the container receives the value exactly as given on stdin.
stored="${value}"
case "${value}" in
  \$*) stored="\$${value}" ;;
esac

touch "${ENV_FILE}"
tmp="$(mktemp)"
trap 'rm -f "${tmp}"' EXIT
grep -v -E '^BITCOIN_DEPOSIT_ADDRESS=' "${ENV_FILE}" > "${tmp}" || true
printf 'BITCOIN_DEPOSIT_ADDRESS=%s\n' "${stored}" >> "${tmp}"
chmod 600 "${tmp}"
mv "${tmp}" "${ENV_FILE}"
trap - EXIT
echo "BITCOIN_DEPOSIT_ADDRESS=${value} upserted into host .env (the Bitcoin deposit section renders on the next members up)."
