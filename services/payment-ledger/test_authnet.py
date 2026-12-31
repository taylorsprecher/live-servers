#!/usr/bin/env python3
"""Offline unit checks for the Authorize.net processor module
(app_pkg/authnet.py). No network, no database, no real credentials:
gateway traffic is a fake transport returning canned Authorize.net
responses, the ledger write path is a fake module capturing the
canonical event, and the database cursor is a fake implementing
exactly the statements authnet_charge issues.

Mirrors the standalone pipeline script's self-test
(~/workspace/user/files/authorize_net_pipeline.py): payload shape,
$6,000 cap guard, plain-language error translation — plus the
fleet-specific gates: disabled-by-default, fail-closed behavior,
credential-missing behavior, idempotent charge recording.

Run: python3 test_authnet.py   (exit 1 on any FAIL)
"""

import contextlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app_pkg import authnet  # noqa: E402
from app_pkg.authnet import (  # noqa: E402
    AuthNetConfig,
    ProcessorDisabled,
    ProcessorError,
)

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


DUMMY_ENV = {
    "AUTHNET_API_LOGIN_ID": "dummy-login-id",
    "AUTHNET_TRANSACTION_KEY": "dummy-transaction-key",
    "AUTHNET_ENV": "production",
    "AUTHNET_ENABLED": "1",
}


def cfg_from(env):
    return AuthNetConfig(environ=env)


def env_without(*drop):
    return {k: v for k, v in DUMMY_ENV.items() if k not in drop}


# Canned gateway responses (Authorize.net JSON shapes).
OK_MESSAGES = {"resultCode": "Ok", "message": [{"code": "I00001", "text": "Successful."}]}
AUTH_OK = {"messages": OK_MESSAGES}
AUTH_BAD = {"messages": {"resultCode": "Error", "message": [
    {"code": "E00007", "text": "User authentication failed due to invalid authentication values."}]}}
CHARGE_OK = {
    "messages": OK_MESSAGES,
    "transactionResponse": {
        "responseCode": "1", "authCode": "ABC123", "transId": "1234567890",
        "messages": [{"code": "1", "description": "This transaction has been approved."}],
    },
}
CHARGE_DECLINE = {
    "messages": OK_MESSAGES,
    "transactionResponse": {
        "responseCode": "2", "transId": "1234567891",
        "errors": [{"errorCode": "27", "errorText": "The transaction resulted in an AVS mismatch."}],
    },
}
STATUS_OK = {
    "messages": OK_MESSAGES,
    "transaction": {
        "transId": "1234567890", "transactionStatus": "capturedPendingSettlement",
        "transactionType": "authCaptureTransaction", "responseCode": 1,
        "authAmount": 15.0, "settleAmount": 15.0,
    },
}


def transport_returning(resp, calls=None):
    def _t(cfg, payload):
        if calls is not None:
            calls.append(payload)
        return resp
    return _t


def transport_forbidden(cfg, payload):
    raise AssertionError("gateway transport must not be called in this state")


# ------------------------------------------------------------------ gates

cfg = cfg_from({})
check("disabled by default: no env at all -> not enabled", not cfg.enabled())
check("disabled by default: reason names AUTHNET_ENABLED",
      "AUTHNET_ENABLED" in (cfg.disabled_reason() or ""))

cfg = cfg_from(env_without("AUTHNET_ENABLED"))
check("credentials present but flag off -> still disabled", not cfg.enabled())

cfg = cfg_from(env_without("AUTHNET_API_LOGIN_ID", "AUTHNET_TRANSACTION_KEY"))
check("flag on but credentials missing -> disabled (fail closed)", not cfg.enabled())
check("missing-credential reason names both variables",
      "AUTHNET_API_LOGIN_ID" in cfg.disabled_reason()
      and "AUTHNET_TRANSACTION_KEY" in cfg.disabled_reason())
check("missing() reports both variables",
      cfg.missing() == ["AUTHNET_API_LOGIN_ID", "AUTHNET_TRANSACTION_KEY"])

cfg = cfg_from(DUMMY_ENV)
check("flag on + credentials present -> enabled", cfg.enabled())
check("status(): enabled/configured true, no credential values anywhere",
      authnet.status(cfg)["enabled"] is True
      and authnet.status(cfg)["configured"] is True
      and "dummy-login-id" not in json.dumps(authnet.status(cfg))
      and "dummy-transaction-key" not in json.dumps(authnet.status(cfg)))

# Operations refuse while disabled, without touching the gateway.
for name, fn in (
    ("authenticate_check", lambda c: authnet.authenticate_check(c, transport=transport_forbidden)),
    ("execute_charge", lambda c: authnet.execute_charge(c, 1500, "nonce-x", transport=transport_forbidden)),
    ("transaction_status", lambda c: authnet.transaction_status(c, "123", transport=transport_forbidden)),
):
    try:
        fn(cfg_from({}))
        check(f"{name} refuses while disabled", False, "no exception raised")
    except ProcessorDisabled as exc:
        check(f"{name} refuses while disabled", "disabled" in str(exc))
    except Exception as exc:  # noqa: BLE001
        check(f"{name} refuses while disabled", False, f"wrong exception: {exc!r}")

# Boot log line never carries a credential value.
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    authnet.log_state(cfg_from(DUMMY_ENV))
out = buf.getvalue()
check("log_state (enabled) prints one line, no credential values",
      out.count("\n") == 1 and "ENABLED" in out
      and "dummy-login-id" not in out and "dummy-transaction-key" not in out)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    authnet.log_state(cfg_from({}))
check("log_state (disabled) states the refusal plainly",
      "DISABLED" in buf.getvalue() and "fail closed" in buf.getvalue())

# ------------------------------------------------------------------ credential check

res = authnet.authenticate_check(cfg_from(DUMMY_ENV), transport=transport_returning(AUTH_OK))
check("authenticate_check succeeds on Ok response", res["ok"] is True and res["env"] == "production")
try:
    authnet.authenticate_check(cfg_from(DUMMY_ENV), transport=transport_returning(AUTH_BAD))
    check("authenticate_check translates E00007", False, "no exception raised")
except ProcessorError as exc:
    check("authenticate_check translates E00007",
          "regenerated" in str(exc) and "E00007" in str(exc), str(exc))

# ------------------------------------------------------------------ payload shape

calls = []
cfg = cfg_from(DUMMY_ENV)
payload = authnet.build_charge_payload(
    cfg, authnet.parse_amount("15.00"), "COMMON.ACCEPT.INAPP.PAYMENT",
    "nonce-123", "CCCE-TEST", "CCCE course", "buyer@example.com")
req = payload["createTransactionRequest"]
check("charge payload carries merchant auth",
      req["merchantAuthentication"]["name"] == "dummy-login-id")
check("charge payload uses opaqueData, never a card number",
      "opaqueData" in req["transactionRequest"]["payment"]
      and "creditCard" not in json.dumps(payload))
check("CCCE $15.00 formats as 15.00", req["transactionRequest"]["amount"] == "15.00")
# Authorize.net validates transactionRequest children in schema
# order: payment first (position 3), then order, customer,
# transactionSettings. The gateway's E00003 texts proved it twice
# on 2026-12-01 (order-last refused 'order'; order-before-payment
# refused 'payment'). Pin the emitted key order.
check("charge payload emits transactionRequest keys in schema order",
      list(req["transactionRequest"].keys()) == [
          "transactionType", "amount", "payment", "order",
          "customer", "transactionSettings"],
      str(list(req["transactionRequest"].keys())))

res = authnet.execute_charge(cfg, 1500, "nonce-123", invoice="CCCE-TEST",
                             transport=transport_returning(CHARGE_OK, calls))
check("execute_charge approves on responseCode 1",
      res["approved"] is True and res["trans_id"] == "1234567890"
      and res["auth_code"] == "ABC123")
sent = calls[0]["createTransactionRequest"]["transactionRequest"]
check("execute_charge sent the nonce, amount in dollars",
      sent["payment"]["opaqueData"]["dataValue"] == "nonce-123"
      and sent["amount"] == "15.00")

res = authnet.execute_charge(cfg, 1500, "nonce-123",
                             transport=transport_returning(CHARGE_DECLINE))
check("execute_charge decline is not approved, wording flags processing gate",
      res["approved"] is False and "Transaction Processing is likely still off" in res["message"],
      res.get("message", ""))

# ------------------------------------------------------------------ cap guard

def raises_value_error(fn):
    try:
        fn()
        return False
    except ValueError:
        return True


check("EMSPR $6,000 exactly at cap is allowed (dollars)",
      authnet.parse_amount("6000") == 6000)
check("$6,000.01 is refused by the cap guard (dollars)",
      raises_value_error(lambda: authnet.parse_amount("6000.01")))
check("non-numeric amount is refused",
      raises_value_error(lambda: authnet.parse_amount("abc")))
check("EMSPR 600000 minor exactly at cap is allowed",
      authnet.parse_amount_minor(600000) == (600000, authnet.Decimal("6000.00")))
check("600001 minor is refused by the cap guard",
      raises_value_error(lambda: authnet.parse_amount_minor(600001)))
check("zero / negative minor refused",
      raises_value_error(lambda: authnet.parse_amount_minor(0))
      and raises_value_error(lambda: authnet.parse_amount_minor(-5)))
check("fractional minor units refused",
      raises_value_error(lambda: authnet.parse_amount_minor("1500.5")))
check("cap guard fires before the gateway is touched",
      raises_value_error(lambda: authnet.execute_charge(
          cfg, 600001, "nonce-x", transport=transport_forbidden)))
check("missing nonce refused before the gateway is touched",
      raises_value_error(lambda: authnet.execute_charge(
          cfg, 1500, "", transport=transport_forbidden)))

# ------------------------------------------------------------------ transaction status

res = authnet.transaction_status(cfg, "1234567890", transport=transport_returning(STATUS_OK))
check("transaction_status summarizes the gateway response",
      res["status"] == "capturedPendingSettlement" and res["type"] == "authCaptureTransaction")

# ------------------------------------------------------------------ ledger recording seam


class FakeLedger:
    """Stands in for app_pkg.ledger: captures the canonical event and
    emulates the state walk, so the adapter's use of the existing
    write path is verified without a database."""

    def __init__(self, cursor):
        self.cursor = cursor
        self.events = []

    def process_event(self, cur, event):
        self.events.append(event)
        p = event["payload"]
        row = self.cursor.intent_by_id(p["payment_intent_id"])
        row["status"] = "CAPTURED"
        return "captured; journal posted"

    def get_intent(self, cur, intent_id):
        return self.cursor.intent_by_id(intent_id)

    def move_status(self, cur, intent, target, trigger_attempt_id=None):
        # The real move_status UPDATEs the stored row; emulate that,
        # since record_charge re-reads the intent afterwards.
        row = self.cursor.intent_by_id(intent["id"])
        if row is not None:
            row["status"] = target
        intent["status"] = target
        return [target]


class FakeCursor:
    """Implements exactly the statements authnet_charge issues."""

    def __init__(self):
        self.intents = {}   # idempotency_key -> row
        self.attempts = {}  # attempt id -> row
        self._row = None

    def intent_by_id(self, intent_id):
        for row in self.intents.values():
            if row["id"] == intent_id:
                return row
        return None

    def execute(self, sql, params=None):
        s = " ".join(sql.split())
        self._row = None
        if s.startswith("SELECT * FROM payment_intents WHERE idempotency_key"):
            self._row = self.intents.get(params[0])
        elif s.startswith("INSERT INTO payment_intents"):
            self.intents[params[1]] = {
                "id": params[0], "idempotency_key": params[1],
                "merchant_id": params[2], "amount": params[3],
                "currency": params[4], "status": "CREATED",
            }
        elif s.startswith("INSERT INTO payment_state_transitions"):
            pass
        elif s.startswith("INSERT INTO payment_attempts"):
            # Placeholders: id, payment_intent_id, psp_name, features
            # ('AUTHORIZATION', NULL, 'PENDING', NULL are literals).
            self.attempts[params[0]] = {
                "id": params[0], "payment_intent_id": params[1],
                "psp_name": params[2], "status": "PENDING",
                "features": params[3],
            }
        elif s.startswith("UPDATE payment_attempts"):
            self.attempts[params[1]]["status"] = "DECLINED"
            self.attempts[params[1]]["raw_response_code"] = params[0]
        else:
            raise AssertionError(f"unexpected SQL: {s}")

    def fetchone(self):
        return self._row


real_ledger = authnet._ledger
cur = FakeCursor()
fake = FakeLedger(cur)
authnet._ledger = lambda: fake  # noqa: E731
try:
    calls = []
    out = authnet.authnet_charge(
        cur, {"amount": 1500, "nonce": "nonce-123", "invoice": "CCCE-TEST",
              "idempotency_key": "test-1"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_returning(CHARGE_OK, calls))
    check("approved charge is recorded and intent lands CAPTURED",
          out["approved"] is True and out["intent"]["status"] == "CAPTURED")
    check("recording used the canonical captured event via process_event",
          len(fake.events) == 1
          and fake.events[0]["payload"]["kind"] == "captured"
          and fake.events[0]["payload"]["psp_name"] == "authorizenet"
          and fake.events[0]["payload"]["network_rrn"] == "1234567890"
          and fake.events[0]["payload"]["amount"] == 1500)
    check("attempt was created for the authorizenet PSP",
          len(cur.attempts) == 1
          and list(cur.attempts.values())[0]["psp_name"] == "authorizenet")

    out2 = authnet.authnet_charge(
        cur, {"amount": 1500, "nonce": "nonce-123", "invoice": "CCCE-TEST",
              "idempotency_key": "test-1"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_returning(CHARGE_OK, calls))
    check("repeat idempotency key deduplicates — gateway not called again",
          out2["deduplicated"] is True and len(calls) == 1 and len(fake.events) == 1)

    out3 = authnet.authnet_charge(
        cur, {"amount": 1500, "nonce": "nonce-123", "idempotency_key": "test-2"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_returning(CHARGE_DECLINE))
    check("declined charge: intent FAILED, attempt DECLINED, no journal event",
          out3["approved"] is False and out3["intent"]["status"] == "FAILED"
          and len(fake.events) == 1
          and [a for a in cur.attempts.values() if a["status"] == "DECLINED"])

    try:
        authnet.authnet_charge(
            cur, {"amount": 1500, "nonce": "nonce-123", "idempotency_key": "test-3"},
            cfg=cfg_from({}), transport=transport_forbidden)
        check("charge refuses while disabled before any DB write", False, "no exception")
    except ProcessorDisabled:
        check("charge refuses while disabled before any DB write",
              "authnet:test-3" not in cur.intents)
finally:
    authnet._ledger = real_ledger

# ------------------------------------------------------------------ eCheck gates

ECHECK_ENV = dict(DUMMY_ENV, AUTHNET_ECHECK_ENABLED="1")

cfg = cfg_from(DUMMY_ENV)
check("eCheck off by default: card-enabled config is not eCheck-enabled",
      not cfg.echeck_enabled())
check("eCheck off reason names AUTHNET_ECHECK_ENABLED",
      "AUTHNET_ECHECK_ENABLED" in (cfg.echeck_disabled_reason() or ""))

cfg = cfg_from(env_without("AUTHNET_ENABLED") | {"AUTHNET_ECHECK_ENABLED": "1"})
check("eCheck flag on but processor switch off -> eCheck disabled (base gate first)",
      not cfg.echeck_enabled()
      and "AUTHNET_ENABLED" in (cfg.echeck_disabled_reason() or ""))

cfg = cfg_from(ECHECK_ENV)
check("both switches on + credentials present -> eCheck enabled", cfg.echeck_enabled())
st = authnet.status(cfg)
check("status() reports eCheck state, no credential values anywhere",
      st["echeck_enabled"] is True and st["echeck_disabled_reason"] is None
      and "dummy-login-id" not in json.dumps(st)
      and "dummy-transaction-key" not in json.dumps(st))
st = authnet.status(cfg_from(DUMMY_ENV))
check("status() reports eCheck disabled reason while the flag is off",
      st["echeck_enabled"] is False
      and "AUTHNET_ECHECK_ENABLED" in (st["echeck_disabled_reason"] or ""))

try:
    authnet.execute_echeck_charge(cfg_from(DUMMY_ENV), 1500, "nonce-x",
                                  transport=transport_forbidden)
    check("execute_echeck_charge refuses while the eCheck switch is off",
          False, "no exception raised")
except ProcessorDisabled as exc:
    check("execute_echeck_charge refuses while the eCheck switch is off",
          "AUTHNET_ECHECK_ENABLED" in str(exc))

check("eCheck cap guard fires before the gateway is touched",
      raises_value_error(lambda: authnet.execute_echeck_charge(
          cfg_from(ECHECK_ENV), 600001, "nonce-x", transport=transport_forbidden)))

calls = []
res = authnet.execute_echeck_charge(cfg_from(ECHECK_ENV), 1500, "bank-nonce-1",
                                    invoice="CCCE-TEST",
                                    transport=transport_returning(CHARGE_OK, calls))
sent = calls[0]["createTransactionRequest"]["transactionRequest"]
check("execute_echeck_charge approves on responseCode 1, spends the nonce as opaqueData",
      res["approved"] is True
      and sent["payment"]["opaqueData"]["dataValue"] == "bank-nonce-1"
      and sent["amount"] == "15.00"
      and "bankAccount" not in json.dumps(calls[0]))

# ------------------------------------------------------------------ eCheck recording

cur2 = FakeCursor()
fake2 = FakeLedger(cur2)
authnet._ledger = lambda: fake2  # noqa: E731
try:
    try:
        authnet.authnet_echeck_charge(
            cur2, {"amount": 1500, "nonce": "bank-nonce-1",
                   "idempotency_key": "echeck-noauth"},
            cfg=cfg_from(ECHECK_ENV), transport=transport_forbidden)
        check("eCheck charge without buyer authorization is refused", False,
              "no exception raised")
    except ValueError as exc:
        check("eCheck charge without buyer authorization is refused",
              "authorize" in str(exc) and "authnet:echeck-noauth" not in cur2.intents)

    calls = []
    out = authnet.authnet_echeck_charge(
        cur2, {"amount": 1500, "nonce": "bank-nonce-1", "authorization": True,
               "account_type": "checking", "invoice": "CCCE-TEST",
               "idempotency_key": "echeck-1"},
        cfg=cfg_from(ECHECK_ENV), transport=transport_returning(CHARGE_OK, calls))
    check("approved eCheck charge records CAPTURED with pending-settlement state",
          out["approved"] is True and out["intent"]["status"] == "CAPTURED"
          and out["payment_method"] == "ECHECK"
          and out["settlement_state"] == "PENDING_SETTLEMENT")
    check("eCheck recording used the canonical captured event, marked eCheck + pending",
          len(fake2.events) == 1
          and fake2.events[0]["payload"]["kind"] == "captured"
          and fake2.events[0]["payload"]["payment_method"] == "ECHECK"
          and fake2.events[0]["payload"]["settlement_state"] == "PENDING_SETTLEMENT")
    feats = json.loads(list(cur2.attempts.values())[0]["features"])
    check("eCheck attempt features mark method, WEB type, pending settlement",
          feats["payment_method"] == "ECHECK" and feats["echeck_type"] == "WEB"
          and feats["settlement_state"] == "PENDING_SETTLEMENT"
          and feats["account_type"] == "checking")

    out = authnet.authnet_echeck_charge(
        cur2, {"amount": 1500, "nonce": "bank-nonce-2", "authorization": True,
               "idempotency_key": "echeck-2"},
        cfg=cfg_from(ECHECK_ENV), transport=transport_returning(CHARGE_DECLINE))
    check("declined eCheck charge: intent FAILED, no journal event",
          out["approved"] is False and out["intent"]["status"] == "FAILED"
          and out["settlement_state"] is None and len(fake2.events) == 1)

    try:
        authnet.authnet_echeck_charge(
            cur2, {"amount": 1500, "nonce": "bank-nonce-3", "authorization": True,
                   "idempotency_key": "echeck-3"},
            cfg=cfg_from(DUMMY_ENV), transport=transport_forbidden)
        check("eCheck charge refuses while the switch is off, before any DB write",
              False, "no exception")
    except ProcessorDisabled:
        check("eCheck charge refuses while the switch is off, before any DB write",
              "authnet:echeck-3" not in cur2.intents)

    # Public checkout: the amount comes from the catalog, never the request.
    calls = []
    out = authnet.checkout_echeck(
        cur2, {"product": "ccce", "nonce": "bank-nonce-9", "email": "buyer@example.com",
               "authorization": True, "amount": 1, "idempotency_key": "co-1"},
        cfg=cfg_from(ECHECK_ENV), transport=transport_returning(CHARGE_OK, calls))
    sent = calls[0]["createTransactionRequest"]["transactionRequest"]
    check("checkout charges the catalog price, not the requested amount",
          out["approved"] is True and out["amount_minor"] == 1500
          and sent["amount"] == "15.00")
    check("checkout result is buyer-safe: no intent internals",
          "intent" not in out and out["payment_method"] == "ECHECK"
          and out["settlement_state"] == "PENDING_SETTLEMENT")

    try:
        authnet.checkout_echeck(
            cur2, {"product": "nope", "nonce": "bank-nonce-9",
                   "email": "buyer@example.com", "authorization": True},
            cfg=cfg_from(ECHECK_ENV), transport=transport_forbidden)
        check("checkout refuses an unknown product", False, "no exception")
    except ValueError as exc:
        check("checkout refuses an unknown product", "unknown product" in str(exc))

    # Retired product (prototypes, 2026-11-30 — moved to its own
    # microsite): the checkout refuses it before any intent or
    # gateway call, while the catalog entry itself survives so
    # historical PROTOTYPES- invoices still resolve in sales.py.
    try:
        authnet.checkout_echeck(
            cur2, {"product": "prototypes", "nonce": "bank-nonce-9",
                   "email": "buyer@example.com", "authorization": True,
                   "idempotency_key": "co-retired"},
            cfg=cfg_from(ECHECK_ENV), transport=transport_forbidden)
        check("checkout refuses the retired prototypes product",
              False, "no exception")
    except ValueError as exc:
        check("checkout refuses the retired prototypes product",
              "no longer sold" in str(exc)
              and "authnet:co-retired" not in cur2.intents)
    check("retired prototypes entry keeps its invoice prefix (sales history)",
          authnet.ECHECK_PRODUCTS["prototypes"]["invoice_prefix"] == "PROTOTYPES"
          and authnet.ECHECK_PRODUCTS["prototypes"].get("retired") is True)

    try:
        authnet.checkout_echeck(
            cur2, {"product": "ccce", "nonce": "bank-nonce-9",
                   "email": "buyer@example.com", "authorization": True},
            cfg=cfg_from(DUMMY_ENV), transport=transport_forbidden)
        check("checkout refuses 503-style while eCheck is disabled", False, "no exception")
    except ProcessorDisabled as exc:
        check("checkout refuses 503-style while eCheck is disabled",
              "eCheck is disabled" in str(exc))
finally:
    authnet._ledger = real_ledger

# ------------------------------------------------------------------ card checkout

# The card checkout (Taylor, 2026-11-30: "Or Card ACH" — card
# purchases process and grant automatically, no confirmation):
# gated on the BASE processor switch only (never the eCheck
# switch), catalog-priced, recorded through the same canonical
# captured event, and mapped by the sales feed as rail "card"
# (entry_mode CARD_NOT_PRESENT + the invoice prefix).
cur3 = FakeCursor()
fake3 = FakeLedger(cur3)
authnet._ledger = lambda: fake3  # noqa: E731
try:
    calls = []
    out = authnet.checkout_card(
        cur3, {"product": "packet", "nonce": "card-nonce-1",
               "email": "buyer@example.com", "amount": 1,
               "idempotency_key": "card-1"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_returning(CHARGE_OK, calls))
    sent = calls[0]["createTransactionRequest"]["transactionRequest"]
    check("card checkout approves WITHOUT the eCheck switch (base gate only)",
          out["approved"] is True and out["payment_method"] == "CARD")
    check("card checkout charges the catalog price, not the requested amount",
          out["amount_minor"] == 1500 and sent["amount"] == "15.00")
    check("card checkout spends the nonce as opaqueData, never a card number",
          sent["payment"]["opaqueData"]["dataValue"] == "card-nonce-1"
          and "creditCard" not in json.dumps(calls[0]))
    check("approved card charge records CAPTURED via the canonical event",
          len(fake3.events) == 1
          and fake3.events[0]["payload"]["kind"] == "captured"
          and out["trans_id"] == "1234567890")
    feats = json.loads(list(cur3.attempts.values())[0]["features"])
    check("card attempt features feed the sales rail/product mapping",
          feats["entry_mode"] == "CARD_NOT_PRESENT"
          and feats["invoice"].startswith("PACKET-"))
    check("card checkout result is buyer-safe: no intent internals",
          "intent" not in out and out["settlement_state"] is None)

    out = authnet.checkout_card(
        cur3, {"product": "packet", "nonce": "card-nonce-2",
               "email": "buyer@example.com", "idempotency_key": "card-2"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_returning(CHARGE_DECLINE))
    check("declined card charge: not approved, intent FAILED, no journal event",
          out["approved"] is False and len(fake3.events) == 1
          and cur3.intent_by_id(out and list(cur3.intents.values())[-1]["id"])["status"] == "FAILED")

    out = authnet.checkout_card(
        cur3, {"product": "packet", "nonce": "card-nonce-1",
               "email": "buyer@example.com", "idempotency_key": "card-1"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_forbidden)
    check("card checkout deduplicates a retried submission (no second charge)",
          out["deduplicated"] is True and len(fake3.events) == 1)

    try:
        authnet.checkout_card(
            cur3, {"product": "ccce", "nonce": "card-nonce-3",
                   "email": "buyer@example.com", "idempotency_key": "card-3"},
            cfg=cfg_from({}), transport=transport_forbidden)
        check("card checkout refuses while the processor is disabled",
              False, "no exception")
    except ProcessorDisabled:
        check("card checkout refuses while the processor is disabled",
              "authnet:card-3" not in cur3.intents)

    try:
        authnet.checkout_card(
            cur3, {"product": "prototypes", "nonce": "card-nonce-4",
                   "email": "buyer@example.com", "idempotency_key": "card-4"},
            cfg=cfg_from(DUMMY_ENV), transport=transport_forbidden)
        check("card checkout refuses the retired prototypes product",
              False, "no exception")
    except ValueError as exc:
        check("card checkout refuses the retired prototypes product",
              "no longer sold" in str(exc)
              and "authnet:card-4" not in cur3.intents)

    try:
        authnet.checkout_card(
            cur3, {"product": "nope", "nonce": "card-nonce-5",
                   "email": "buyer@example.com"},
            cfg=cfg_from(DUMMY_ENV), transport=transport_forbidden)
        check("card checkout refuses an unknown product", False, "no exception")
    except ValueError as exc:
        check("card checkout refuses an unknown product",
              "unknown product" in str(exc))

    # Phonolium add-on products (Taylor, 2026-12-11: Phonolium is
    # a $5 add-on to the EMS Package, per person): the bundle
    # sells both for $20, the add-on alone sells for $5 to a
    # member who already owns the EMS Package, and standalone
    # phonolium at the old $15 is refused on both rails — while
    # its catalog entry keeps the PHONOLIUM prefix so historical
    # invoices still resolve in the sales feed.
    calls = []
    out = authnet.checkout_card(
        cur3, {"product": "emsbundle", "nonce": "card-nonce-6",
               "email": "buyer@example.com", "amount": 1,
               "idempotency_key": "card-6"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_returning(CHARGE_OK, calls))
    sent = calls[0]["createTransactionRequest"]["transactionRequest"]
    check("bundle card checkout charges $20, not the requested amount",
          out["approved"] is True and out["amount_minor"] == 2000
          and sent["amount"] == "20.00")
    feats = json.loads(list(cur3.attempts.values())[-1]["features"])
    check("bundle attempt invoice carries the EMSBUNDLE prefix",
          feats["invoice"].startswith("EMSBUNDLE-"))

    calls = []
    out = authnet.checkout_card(
        cur3, {"product": "phonoliumaddon", "nonce": "card-nonce-7",
               "email": "buyer@example.com",
               "idempotency_key": "card-7"},
        cfg=cfg_from(DUMMY_ENV), transport=transport_returning(CHARGE_OK, calls))
    sent = calls[0]["createTransactionRequest"]["transactionRequest"]
    check("add-on card checkout charges $5",
          out["approved"] is True and out["amount_minor"] == 500
          and sent["amount"] == "5.00")

    try:
        authnet.checkout_card(
            cur3, {"product": "phonolium", "nonce": "card-nonce-8",
                   "email": "buyer@example.com",
                   "idempotency_key": "card-8"},
            cfg=cfg_from(DUMMY_ENV), transport=transport_forbidden)
        check("card checkout refuses standalone phonolium",
              False, "no exception")
    except ValueError as exc:
        check("card checkout refuses standalone phonolium",
              "included with the EMS Package" in str(exc)
              and "authnet:card-8" not in cur3.intents)
    check("phonolium entry keeps its invoice prefix (sales history)",
          authnet.ECHECK_PRODUCTS["phonolium"]["invoice_prefix"] == "PHONOLIUM"
          and authnet.ECHECK_PRODUCTS["phonolium"].get("addon_only") is True)
finally:
    authnet._ledger = real_ledger

# The add-on refusal and prices hold on the ACH rail too.
cur4 = FakeCursor()
fake4 = FakeLedger(cur4)
authnet._ledger = lambda: fake4  # noqa: E731
try:
    calls = []
    out = authnet.checkout_echeck(
        cur4, {"product": "emsbundle", "nonce": "bank-nonce-20",
               "email": "buyer@example.com", "authorization": True,
               "idempotency_key": "co-bundle"},
        cfg=cfg_from(ECHECK_ENV), transport=transport_returning(CHARGE_OK, calls))
    sent = calls[0]["createTransactionRequest"]["transactionRequest"]
    check("bundle eCheck checkout charges $20",
          out["approved"] is True and out["amount_minor"] == 2000
          and sent["amount"] == "20.00")
    try:
        authnet.checkout_echeck(
            cur4, {"product": "phonolium", "nonce": "bank-nonce-21",
                   "email": "buyer@example.com", "authorization": True,
                   "idempotency_key": "co-phon"},
            cfg=cfg_from(ECHECK_ENV), transport=transport_forbidden)
        check("eCheck checkout refuses standalone phonolium",
              False, "no exception")
    except ValueError as exc:
        check("eCheck checkout refuses standalone phonolium",
              "included with the EMS Package" in str(exc)
              and "authnet:co-phon" not in cur4.intents)
    from app_pkg import sales as _sales
    check("sales feed resolves the new invoice prefixes",
          _sales._product_key({"invoice": "EMSBUNDLE-ab12cd34"}) == "emsbundle"
          and _sales._product_key(
              {"invoice": "PHONOLIUMADDON-ab12cd34"}) == "phonoliumaddon"
          and _sales._product_key(
              {"invoice": "PHONOLIUM-ab12cd34"}) == "phonolium")
finally:
    authnet._ledger = real_ledger

# ------------------------------------------------------------------ summary

if failures:
    print(f"\n{len(failures)} FAILURES")
    sys.exit(1)
print("\nall authnet checks passed")
