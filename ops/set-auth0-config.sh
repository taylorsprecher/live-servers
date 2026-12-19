#!/usr/bin/env bash
# Upsert the member site's Auth0 MFA config (AUTH0_DOMAIN,
# AUTH0_CLIENT_ID, AUTH0_CLIENT_SECRET) into the host .env
# (compose interpolation source). Same pattern as
# ops/set-bitcoin-deposit-address.sh.
#
# Called over SSH by .github/workflows/deploy-members.yml on
# EVERY deploy-members run — the Auth0 go-live was decided by
# Taylor (2026-12-18), so the values persist in the host .env
# across deploys with no per-run input. The values arrive on
# stdin as KEY=value lines from the repo secrets of the same
# names, never as command-line arguments and never interpolated
# into the workflow's script text. This script accepts ONLY the
# three AUTH0 keys, each with a single non-empty whitespace-free
# value, and refuses anything else, so it cannot be used to
# write arbitrary .env entries. A key absent from stdin is left
# untouched — an empty secret never overwrites an existing
# value. All other .env entries are preserved; the file keeps
# 0600 permissions.
set -eu
cd "$(dirname "$0")/.."
ENV_FILE=".env"

declare -A values=()
lines=0
while IFS='=' read -r k v || [ -n "${k}" ]; do
  if [ -z "${k}" ]; then
    continue
  fi
  lines=$((lines + 1))
  case "${k}" in
    AUTH0_DOMAIN|AUTH0_CLIENT_ID|AUTH0_CLIENT_SECRET) ;;
    *) echo "ERROR: unexpected key on stdin: ${k}" >&2; exit 1 ;;
  esac
  case "${v}" in
    ""|*[[:space:]]*)
      echo "ERROR: ${k} value must be a single non-empty token with no whitespace" >&2
      exit 1
      ;;
  esac
  if [ -n "${values[${k}]+x}" ]; then
    echo "ERROR: duplicate key on stdin: ${k}" >&2
    exit 1
  fi
  values["${k}"]="${v}"
done

if [ "${lines}" = "0" ]; then
  echo "ERROR: no AUTH0 lines on stdin" >&2
  exit 1
fi

touch "${ENV_FILE}"
tmp="$(mktemp)"
trap 'rm -f "${tmp}" "${tmp}.next"' EXIT
cp "${ENV_FILE}" "${tmp}"
for k in "${!values[@]}"; do
  grep -v -E "^${k}=" "${tmp}" > "${tmp}.next" || true
  mv "${tmp}.next" "${tmp}"
  # Docker Compose interpolates $VAR references in .env values;
  # store every $ doubled ($$) so compose resolves it to a
  # literal $ and the container receives the value verbatim.
  stored="$(printf '%s' "${values[${k}]}" | sed 's/\$/$$/g')"
  printf '%s=%s\n' "${k}" "${stored}" >> "${tmp}"
done
chmod 600 "${tmp}"
mv "${tmp}" "${ENV_FILE}"
trap - EXIT
echo "Auth0 config upserted into host .env: ${!values[*]} (the Auth0 MFA second factor arms on the next members up)."
