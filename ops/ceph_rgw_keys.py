#!/usr/bin/env python3
"""Store the Zillion Ceph RGW user's S3 keys into the host .env.

Called by ops/deploy-ceph.sh on the fleet host. The JSON output of
`radosgw-admin user create` (or `user info`) arrives on stdin —
inside the host only, never in argv, never echoed, never logged —
and this helper extracts the first key pair and upserts it into the
repo-root .env (compose's interpolation source) as:

    CEPH_RGW_ACCESS_KEY=...
    CEPH_RGW_SECRET_KEY=...
    ZILLION_CEPH_ENDPOINT=http://ceph:7480

Compose maps CEPH_RGW_* onto the zillion/zillion2 services'
ZILLION_CEPH_ACCESS_KEY / ZILLION_CEPH_SECRET_KEY (the MinIO
pattern: host-side names in .env, service-side names in compose).
The endpoint is not a secret; it may be overridden with
--endpoint. All other .env entries are preserved; the file is
replaced atomically with 0600 permissions. Only key NAMES are
printed, never values.

Usage: radosgw-admin user info --uid=zillion | python3 ceph_rgw_keys.py
"""
import argparse
import json
import os
import sys
import tempfile

ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
MANAGED = ("CEPH_RGW_ACCESS_KEY", "CEPH_RGW_SECRET_KEY", "ZILLION_CEPH_ENDPOINT")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://ceph:7480",
                        help="value for ZILLION_CEPH_ENDPOINT "
                             "(default: http://ceph:7480, the compose "
                             "network address of the ceph service)")
    args = parser.parse_args()

    try:
        doc = json.load(sys.stdin)
    except json.JSONDecodeError as ex:
        print(f"ERROR: stdin is not radosgw-admin JSON: {ex}", file=sys.stderr)
        return 1
    keys = doc.get("keys") or []
    if not keys or not keys[0].get("access_key") or not keys[0].get("secret_key"):
        print("ERROR: no S3 keys found in radosgw-admin output", file=sys.stderr)
        return 1
    values = {
        "CEPH_RGW_ACCESS_KEY": keys[0]["access_key"].strip(),
        "CEPH_RGW_SECRET_KEY": keys[0]["secret_key"].strip(),
        "ZILLION_CEPH_ENDPOINT": args.endpoint.strip(),
    }

    env_path = os.path.normpath(ENV_PATH)
    existing = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as fh:
            existing = fh.readlines()
    kept = [line for line in existing
            if not any(line.startswith(f"{name}=") for name in MANAGED)]
    with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=os.path.dirname(env_path),
            delete=False) as tmp:
        tmp.writelines(kept)
        if kept and not kept[-1].endswith("\n"):
            tmp.write("\n")
        for name in MANAGED:
            tmp.write(f"{name}={values[name]}\n")
        tmp_path = tmp.name
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, env_path)
    print("CEPH_RGW_* keys and ZILLION_CEPH_ENDPOINT upserted into "
          "host .env (values not shown).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
