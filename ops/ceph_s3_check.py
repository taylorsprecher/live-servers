#!/usr/bin/env python3
"""SigV4 check of the standalone Ceph node's RGW endpoint.

Run ON the Ceph node by ops/deploy-ceph-node.sh. Reads the RGW S3
keys from the node .env (repo-root .env relative to this file, the
file ops/ceph_rgw_keys.py maintains) — values are used to sign
requests in-process only and are NEVER printed, logged, or returned.

Steps:
  1. PUT bucket zillion-objects (idempotent: 200 = created,
     409 BucketAlreadyOwnedByYou = already there).
  2. GET the bucket with list-type=2 (ListObjectsV2) — the same
     call the Zillion adapter's health check makes.

Region "default" and path-style addressing match the Zillion
adapter contract (ZILLION_CEPH_REGION default "default", endpoint
http://127.0.0.1:18132 on the node itself). Only HTTP status codes
and the bucket name are printed.

Usage: python3 ops/ceph_s3_check.py [--bucket zillion-objects]
"""
import argparse
import datetime
import hashlib
import hmac
import os
import sys
import urllib.error
import urllib.request

ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
ENDPOINT = "http://127.0.0.1:18132"
REGION = "default"
SERVICE = "s3"


def load_keys():
    access = secret = None
    with open(os.path.normpath(ENV_PATH), "r", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("CEPH_RGW_ACCESS_KEY="):
                access = line.split("=", 1)[1].strip()
            elif line.startswith("CEPH_RGW_SECRET_KEY="):
                secret = line.split("=", 1)[1].strip()
    if not access or not secret:
        print("ERROR: CEPH_RGW_* keys not found in node .env", file=sys.stderr)
        sys.exit(1)
    return access, secret


def sign(key, msg):
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def request(access, secret, method, path, query=""):
    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    host = "127.0.0.1:18132"
    payload_hash = hashlib.sha256(b"").hexdigest()
    canonical_uri = path
    canonical_headers = f"host:{host}\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join([method, canonical_uri, query,
                                   canonical_headers, signed_headers,
                                   payload_hash])
    scope = f"{date_stamp}/{REGION}/{SERVICE}/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256", amz_date, scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()])
    k_date = sign(("AWS4" + secret).encode("utf-8"), date_stamp)
    k_region = sign(k_date, REGION)
    k_service = sign(k_region, SERVICE)
    k_signing = sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"),
                         hashlib.sha256).hexdigest()
    url = ENDPOINT + path + (f"?{query}" if query else "")
    req = urllib.request.Request(url, method=method)
    req.add_header("x-amz-date", amz_date)
    req.add_header("x-amz-content-sha256", payload_hash)
    req.add_header("Authorization",
                   f"AWS4-HMAC-SHA256 Credential={access}/{scope}, "
                   f"SignedHeaders={signed_headers}, Signature={signature}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status
    except urllib.error.HTTPError as ex:
        return ex.code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", default="zillion-objects")
    args = parser.parse_args()
    access, secret = load_keys()
    put_code = request(access, secret, "PUT", f"/{args.bucket}")
    print(f"PUT bucket {args.bucket}: HTTP {put_code}")
    if put_code not in (200, 409):
        print("ERROR: bucket create did not succeed", file=sys.stderr)
        return 1
    list_code = request(access, secret, "GET", f"/{args.bucket}",
                        "list-type=2")
    print(f"ListObjectsV2 {args.bucket}: HTTP {list_code}")
    if list_code != 200:
        print("ERROR: ListObjectsV2 did not return 200", file=sys.stderr)
        return 1
    print("CEPH S3 CHECK OK (bucket present, SigV4 ListObjectsV2 200)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
