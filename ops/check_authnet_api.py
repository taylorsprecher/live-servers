#!/usr/bin/env python3
"""Check that the site's Authorize.net API credentials still authenticate.

Sends an authenticateTestRequest to the Authorize.net PRODUCTION
endpoint with the API Login ID + Transaction Key pair taken from the
environment (AUTHNET_API_LOGIN_ID / AUTHNET_TRANSACTION_KEY — the
same variables the member site and payment ledger read, delivered
into the containers from the host .env). authenticateTest moves no
money and creates nothing; it only proves the credential pair.

Built Dec 18, 2026 at Taylor's direction, after he changed his
Authorize.net PORTAL password: the portal password and the API
credential pair are separate, and this check proves the API pair
still authenticates.

Prints ONLY: PASS or FAIL, the response resultCode, and the first
message's code + text. The credential values are never printed,
logged, or echoed — not even partially.
Exit 0 = PASS; 1 = FAIL; 2 = credentials not present in env.
"""
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

ENDPOINT = "https://api.authorize.net/xml/v1/request.api"


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _find(root, name):
    for el in root.iter():
        if _local(el.tag) == name:
            return el
    return None


def main():
    login_id = (os.environ.get("AUTHNET_API_LOGIN_ID") or "").strip()
    txn_key = (os.environ.get("AUTHNET_TRANSACTION_KEY") or "").strip()
    if not login_id or not txn_key:
        print("FAIL - credentials not present in env")
        return 2
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<authenticateTestRequest '
        'xmlns="AnetApi/xml/v1/schema/AnetApiSchema.xsd">'
        "<merchantAuthentication>"
        f"<name>{escape(login_id)}</name>"
        f"<transactionKey>{escape(txn_key)}</transactionKey>"
        "</merchantAuthentication>"
        "</authenticateTestRequest>"
    ).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=body,
        headers={"Content-Type": "text/xml; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
    except Exception as exc:  # network/HTTP failure - no credential data in exc
        print(f"FAIL - request error: {type(exc).__name__}: {exc}")
        return 1
    try:
        root = ET.fromstring(raw.decode("utf-8-sig"))
    except Exception:
        print("FAIL - unparseable response from Authorize.net")
        return 1
    result_code = (_find(root, "resultCode").text or "").strip() \
        if _find(root, "resultCode") is not None else ""
    msg_code = (_find(root, "code").text or "").strip() \
        if _find(root, "code") is not None else ""
    msg_text = (_find(root, "text").text or "").strip() \
        if _find(root, "text") is not None else ""
    verdict = "PASS" if result_code == "Ok" else "FAIL"
    print(f"{verdict} - resultCode={result_code} message={msg_code} {msg_text}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
