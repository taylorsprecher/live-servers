#!/usr/bin/env python3
"""List Authorize.net transactions for December 2026 (READ-ONLY).

Built Dec 19, 2026 at Taylor's direction to answer: did any buyer
other than the two known card sales (Dec 1 $15 trans 81936576073,
and Sami Ebner Dec 8 $15) ever pay through Authorize.net?

Pulls, via the production API with the site's own credential pair
(AUTHNET_API_LOGIN_ID / AUTHNET_TRANSACTION_KEY from the container
environment — the same pair ops/check_authnet_api.py proves):
  1. getSettledBatchListRequest for 2026-12-01T00:00:00Z through
     2026-12-20T00:00:00Z, with each batch's statistics.
  2. getTransactionListRequest for every batch in that list
     (paged until totalNumInResult is exhausted).
  3. getUnsettledTransactionListRequest (paged the same way).
  4. getTransactionDetailsRequest per transaction, for the
     customer email / billing name the list calls may omit.

These are reporting calls only: they move no money, create nothing,
and change no setting. Prints ONLY transaction metadata (IDs,
dates, amounts, statuses, names/emails the API returns, masked
account numbers). Credential values are never printed or logged.
"""
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

ENDPOINT = "https://api.authorize.net/xml/v1/request.api"
NS = "AnetApi/xml/v1/schema/AnetApiSchema.xsd"
FIRST_SETTLEMENT = "2026-12-01T00:00:00Z"
LAST_SETTLEMENT = "2026-12-20T00:00:00Z"
PAGE_LIMIT = 1000
DETAILS_CAP = 200


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _children(el):
    return {_local(c.tag): c for c in el} if el is not None else {}


def _text(el, name):
    for c in el:
        if _local(c.tag) == name:
            return (c.text or "").strip()
    return ""


def _all(root, name):
    return [el for el in root.iter() if _local(el.tag) == name]


def _first(root, name):
    for el in root.iter():
        if _local(el.tag) == name:
            return el
    return None


def post(login_id, txn_key, request_name, inner):
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<{request_name} xmlns="{NS}">'
        "<merchantAuthentication>"
        f"<name>{escape(login_id)}</name>"
        f"<transactionKey>{escape(txn_key)}</transactionKey>"
        "</merchantAuthentication>"
        f"{inner}"
        f"</{request_name}>"
    ).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=body,
        headers={"Content-Type": "text/xml; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    return ET.fromstring(raw.decode("utf-8-sig"))


def result_of(root):
    rc = _first(root, "resultCode")
    code = _first(root, "code")
    text = _first(root, "text")
    return (
        (rc.text or "").strip() if rc is not None else "",
        (code.text or "").strip() if code is not None else "",
        (text.text or "").strip() if text is not None else "",
    )


def paging(offset):
    return (
        "<sorting><orderBy>submitTimeUTC</orderBy>"
        "<orderDescending>false</orderDescending></sorting>"
        f"<paging><limit>{PAGE_LIMIT}</limit>"
        f"<offset>{offset}</offset></paging>"
    )


def collect_transactions(login_id, txn_key, request_name, inner_for_offset):
    """Page through a transaction-list request; return list of elements."""
    out = []
    offset = 1
    while True:
        root = post(login_id, txn_key, request_name, inner_for_offset(offset))
        rc, code, text = result_of(root)
        if rc != "Ok":
            print(f"ERROR {request_name}: resultCode={rc} {code} {text}")
            return out, False
        total_el = _first(root, "totalNumInResult")
        total = int(total_el.text) if total_el is not None and total_el.text else 0
        page = _all(root, "transaction")
        out.extend(page)
        if len(out) >= total or not page:
            return out, True
        offset += len(page)


def txn_summary(el):
    return {
        "transId": _text(el, "transId"),
        "submitTimeUTC": _text(el, "submitTimeUTC"),
        "status": _text(el, "transactionStatus"),
        "settleAmount": _text(el, "settleAmount"),
        "firstName": _text(el, "firstName"),
        "lastName": _text(el, "lastName"),
        "accountType": _text(el, "accountType"),
        "accountNumber": _text(el, "accountNumber"),
        "invoiceNumber": _text(el, "invoiceNumber"),
    }


def txn_details(login_id, txn_key, trans_id):
    root = post(
        login_id, txn_key, "getTransactionDetailsRequest",
        f"<transId>{escape(trans_id)}</transId>",
    )
    rc, code, text = result_of(root)
    if rc != "Ok":
        return {"detailsError": f"{code} {text}"}
    txn = _first(root, "transaction")
    if txn is None:
        return {}
    info = {
        "transactionType": _text(txn, "transactionType"),
        "responseCode": _text(txn, "responseCode"),
        "authCode": _text(txn, "authCode"),
    }
    customer = _first(txn, "customer")
    if customer is not None:
        info["customerEmail"] = _text(customer, "email")
        info["customerId"] = _text(customer, "id")
    bill = _first(txn, "billTo")
    if bill is not None:
        info["billFirstName"] = _text(bill, "firstName")
        info["billLastName"] = _text(bill, "lastName")
    order = _first(txn, "order")
    if order is not None:
        info["invoiceNumber"] = _text(order, "invoiceNumber")
        info["description"] = _text(order, "description")
    return info


def fmt(t, extra=None):
    parts = [
        f"transId={t['transId']}",
        f"submitted={t['submitTimeUTC']}",
        f"status={t['status']}",
        f"amount={t['settleAmount']}",
        f"name={t['firstName']} {t['lastName']}".rstrip(),
        f"account={t['accountType']} {t['accountNumber']}",
    ]
    if t["invoiceNumber"]:
        parts.append(f"invoice={t['invoiceNumber']}")
    if extra:
        for k in ("transactionType", "responseCode", "customerEmail",
                  "customerId", "billFirstName", "billLastName",
                  "description", "detailsError"):
            if extra.get(k):
                parts.append(f"{k}={extra[k]}")
    return " | ".join(parts)


def main():
    login_id = (os.environ.get("AUTHNET_API_LOGIN_ID") or "").strip()
    txn_key = (os.environ.get("AUTHNET_TRANSACTION_KEY") or "").strip()
    if not login_id or not txn_key:
        print("FAIL - credentials not present in env")
        return 2

    all_txns = []

    # 1) Settled batches in the window.
    root = post(
        login_id, txn_key, "getSettledBatchListRequest",
        "<includeStatistics>true</includeStatistics>"
        f"<firstSettlementDate>{FIRST_SETTLEMENT}</firstSettlementDate>"
        f"<lastSettlementDate>{LAST_SETTLEMENT}</lastSettlementDate>",
    )
    rc, code, text = result_of(root)
    if rc != "Ok":
        print(f"ERROR getSettledBatchList: resultCode={rc} {code} {text}")
        return 1
    batches = _all(root, "batch")
    print(f"SETTLED BATCHES {FIRST_SETTLEMENT} .. {LAST_SETTLEMENT}: "
          f"{len(batches)}")
    batch_ids = []
    for b in batches:
        bid = _text(b, "batchId")
        batch_ids.append(bid)
        stats = []
        for s in _all(b, "statistic"):
            stats.append(
                "acct={} chargeAmt={} chargeCount={} refundAmt={} "
                "refundCount={} voidCount={} declineCount={} "
                "errorCount={}".format(
                    _text(s, "accountType"), _text(s, "chargeAmount"),
                    _text(s, "chargeCount"), _text(s, "refundAmount"),
                    _text(s, "refundCount"), _text(s, "voidCount"),
                    _text(s, "declineCount"), _text(s, "errorCount"),
                )
            )
        print(f"BATCH batchId={bid} settled={_text(b, 'settlementTimeUTC')} "
              f"state={_text(b, 'settlementState')} "
              f"market={_text(b, 'marketType')} "
              f"product={_text(b, 'product')}")
        for s in stats:
            print(f"  STAT {s}")

    # 2) Transactions per batch.
    for bid in batch_ids:
        txns, ok = collect_transactions(
            login_id, txn_key, "getTransactionListRequest",
            lambda off, bid=bid: f"<batchId>{escape(bid)}</batchId>"
            + paging(off),
        )
        print(f"BATCH {bid} TRANSACTIONS: {len(txns)}"
              + ("" if ok else " (LIST CALL ERRORED - partial)"))
        for el in txns:
            t = txn_summary(el)
            t["source"] = f"settled batch {bid}"
            all_txns.append(t)

    # 3) Unsettled transactions (as of now).
    txns, ok = collect_transactions(
        login_id, txn_key, "getUnsettledTransactionListRequest",
        lambda off: paging(off),
    )
    print(f"UNSETTLED TRANSACTIONS: {len(txns)}"
          + ("" if ok else " (LIST CALL ERRORED - partial)"))
    for el in txns:
        t = txn_summary(el)
        t["source"] = "unsettled"
        all_txns.append(t)

    # 4) Details per transaction (email / billing name).
    print(f"TOTAL TRANSACTIONS FOUND: {len(all_txns)}")
    details_on = len(all_txns) <= DETAILS_CAP
    if not details_on:
        print(f"NOTE: details calls skipped (over cap {DETAILS_CAP})")
    for t in all_txns:
        extra = txn_details(login_id, txn_key, t["transId"]) \
            if details_on and t["transId"] else None
        print(f"TXN [{t['source']}] " + fmt(t, extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
