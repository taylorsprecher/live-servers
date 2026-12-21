#!/usr/bin/env bash
# Deliver the Zillion Storage service's Google Cloud Storage HMAC
# keys into the host .env (compose interpolation source).
#
# Called over SSH by .github/workflows/deploy-zillion.yml ONLY when
# both ZILLION_GCS_HMAC_* GitHub Actions secrets are configured. The
# values arrive on stdin as two KEY=value lines — never as
# command-line arguments, never printed, never logged. They are
# upserted into .env beside docker-compose.yml (all other entries
# preserved) with 0600 permissions, so the next `docker compose up`
# passes them to the zillion services, which use them to sign
# S3-compatible requests to the GCS XML API (bucket
# zillion-tb-gcs-bucket, us-west1). Same pattern as
# ops/set-zillion-aws-creds.sh. See services/zillion-storage/README.md.
set -eu
cd "$(dirname "$0")/.."
ENV_FILE=".env"

access_key=""
secret_key=""
while IFS='=' read -r k v; do
  case "${k}" in
    ZILLION_GCS_HMAC_ACCESS_KEY) access_key="${v}" ;;
    ZILLION_GCS_HMAC_SECRET_KEY) secret_key="${v}" ;;
  esac
done
# Tolerate incidental trailing whitespace/newlines in the delivered
# values; GCS HMAC values never contain spaces.
access_key="$(printf '%s' "${access_key}" | tr -d '[:space:]')"
secret_key="$(printf '%s' "${secret_key}" | tr -d '[:space:]')"

if [ -z "${access_key}" ] || [ -z "${secret_key}" ]; then
  echo "ERROR: both ZILLION_GCS_HMAC_ACCESS_KEY and ZILLION_GCS_HMAC_SECRET_KEY are required on stdin" >&2
  exit 1
fi

touch "${ENV_FILE}"
tmp="$(mktemp)"
trap 'rm -f "${tmp}"' EXIT
grep -v -E '^ZILLION_GCS_HMAC_(ACCESS_KEY|SECRET_KEY)=' "${ENV_FILE}" > "${tmp}" || true
printf 'ZILLION_GCS_HMAC_ACCESS_KEY=%s\n' "${access_key}" >> "${tmp}"
printf 'ZILLION_GCS_HMAC_SECRET_KEY=%s\n' "${secret_key}" >> "${tmp}"
chmod 600 "${tmp}"
mv "${tmp}" "${ENV_FILE}"
trap - EXIT
echo "ZILLION_GCS_HMAC_* credentials upserted into host .env (values not shown)."
