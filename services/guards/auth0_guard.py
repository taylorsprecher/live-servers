#!/usr/bin/env python3
"""Auth0 email-path checks — the fleet-host guard suite's fourth
check (detection only).

Added 2026-12-22 at Taylor's direction ("Automate fixes" /
"Wrap with 24 hour protection"), after the morning's repair: the
member site's Auth0 email codes were not arriving because Auth0's
own sending never delivered; the fix wired Auth0's email provider
to Amazon SES (domain identity 911transedu.net, us-west-2, From
"911 Trans Edu" <no-reply@911transedu.net>) and the SES test email
landed in Gmail at 1214 PST the same day.

This check watches the path that broke, from the fleet host, and
NEVER changes anything — no Auth0 or AWS configuration is touched
from here (the fleet host holds no AWS credentials, by design, so
the SES identity itself is not API-checkable from the fleet; what
is checkable is everything around it):

  1. sign_in_page — the member sign-in page that starts the
     password + Auth0 flow loads:
     GET https://members.911transedu.net/members/ -> HTTP 200.

  2. auth0_tenant — the Auth0 tenant that issues the email codes
     answers its discovery document:
     GET https://dev-cmpuzneequgkj0jy.us.auth0.com/.well-known/
     openid-configuration -> HTTP 200 and the issuer matches the
     tenant URL.

A failure of either is recorded as data in the pass line under
the "auth0" key with an "all_ok" flag — the same failure-is-a-
status rule as every other guard section — and surfaces through
the 24-hour protection report. Detection only: the report is
the follow-up route, never an automatic change.

Python standard library only.
"""
import urllib.error
import urllib.request

TIMEOUT = 15

SIGN_IN_URL = "https://members.911transedu.net/members/"
TENANT = "https://dev-cmpuzneequgkj0jy.us.auth0.com"
DISCOVERY_URL = TENANT + "/.well-known/openid-configuration"


def _get(url):
    """One GET reduced to (status, body). Raises on transport
    failure; callers convert to status dicts."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def sign_in_page_check():
    """Member sign-in page loads. Never raises."""
    try:
        status, _body = _get(SIGN_IN_URL)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "http": exc.code,
                "detail": f"page reachable, HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "http": None,
                "error": f"{type(exc).__name__}: {exc}"}
    if status == 200:
        return {"ok": True, "http": status, "detail": "ok"}
    return {"ok": False, "http": status, "detail": f"HTTP {status}"}


def auth0_tenant_check():
    """Auth0 tenant discovery document answers with its own
    issuer. Never raises."""
    try:
        status, body = _get(DISCOVERY_URL)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "http": exc.code,
                "detail": f"page reachable, HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "http": None,
                "error": f"{type(exc).__name__}: {exc}"}
    if status != 200:
        return {"ok": False, "http": status, "detail": f"HTTP {status}"}
    if TENANT not in body:
        return {"ok": False, "http": status,
                "detail": "discovery document does not name the tenant issuer"}
    return {"ok": True, "http": status, "detail": "ok"}


def auth0_checks():
    """All Auth0 email-path checks as one log-ready dict.
    Never raises."""
    try:
        sign_in = sign_in_page_check()
        tenant = auth0_tenant_check()
        return {"sign_in_page": sign_in, "auth0_tenant": tenant,
                "all_ok": sign_in["ok"] and tenant["ok"]}
    except Exception as exc:  # a guard bug is data too, not a crash
        return {"all_ok": False,
                "error": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__":
    import json
    print(json.dumps(auth0_checks(), indent=2, sort_keys=True))
