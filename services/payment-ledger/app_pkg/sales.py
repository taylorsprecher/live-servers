"""Owner sales feed — every Authorize.net charge recorded in the
ledger, as plain rows for the member site's CSV sales tracker
(Taylor, 2026-11-29: "Make trackable through CSV").

What the ledger itself knows about a charge: the intent carries the
amount, currency, status, and creation time; the attempt carries the
gateway transaction id and the feature markers recorded at charge
time. For a buy-page eCheck checkout the product is recoverable from
the invoice the checkout minted (ECHECK_PRODUCTS invoice prefix,
e.g. "PACKET-…" -> packet) and the rail from the payment_method
marker (ECHECK -> ach; a card charge records entry_mode
CARD_NOT_PRESENT -> card).

What the ledger does NOT store on the intent: the buyer's email. It
lives only in the encrypted SecureStore checkout receipt for the
transaction (vault.record_receipt at checkout time), so it is read
back here through vault.load_receipt — the same owner-tooling read
the vault provides — when the vault is enabled and a receipt exists.
When there is no receipt, buyer_email is honestly empty; nothing is
invented.
"""
from . import vault
from .authnet import ECHECK_PRODUCTS


_PREFIX_TO_KEY = {
    product["invoice_prefix"]: key
    for key, product in ECHECK_PRODUCTS.items()
}


_STATUS_MAP = {
    "CAPTURED": "completed",
    "SETTLED": "completed",
    "REFUNDED": "refunded",
    "FAILED": "failed",
    "VOIDED": "voided",
    "EXPIRED": "expired",
}


def _product_key(features):
    invoice = (features or {}).get("invoice") or ""
    prefix = invoice.split("-", 1)[0].strip().upper()
    return _PREFIX_TO_KEY.get(prefix, "")


def _rail(features):
    feats = features or {}
    method = (feats.get("payment_method") or "").strip().upper()
    if method == "ECHECK":
        return "ach"
    if method:
        return method.lower()
    if (feats.get("entry_mode") or "").strip().upper() == "CARD_NOT_PRESENT":
        return "card"
    return ""


def list_sales(cur):
    """One row per Authorize.net intent (its latest attempt),
    newest first. Plain dicts, JSON-ready."""
    cur.execute(
        """
        SELECT DISTINCT ON (i.id)
               i.id, i.amount, i.currency, i.status, i.created_at,
               a.features, a.psp_transaction_id
        FROM payment_intents i
        JOIN payment_attempts a ON a.payment_intent_id = i.id
        WHERE a.psp_name = 'authorizenet'
        ORDER BY i.id, a.created_at DESC
        """
    )
    rows = []
    for r in cur.fetchall():
        feats = r["features"] or {}
        trans_id = r["psp_transaction_id"] or ""
        email = ""
        if trans_id:
            receipt = vault.load_receipt(trans_id) or {}
            email = receipt.get("email") or ""
        created = r["created_at"]
        rows.append({
            "order_id": str(r["id"]),
            "created_at": created.isoformat() if created else "",
            "product_key": _product_key(feats),
            "amount_minor": r["amount"],
            "currency": r["currency"],
            "rail": _rail(feats),
            "buyer_email": email,
            "status": _STATUS_MAP.get(
                (r["status"] or "").upper(), (r["status"] or "").lower()),
            "intent_status": r["status"],
            "trans_id": trans_id,
        })
    rows.sort(key=lambda row: row["created_at"], reverse=True)
    return rows
