#!/usr/bin/env python3
"""Auth0 token-exchange probe (Taylor, Dec 18 2026).

Runs INSIDE the live-members container, where the AUTH0_* values
live in the process environment (host .env via docker-compose).
It POSTs a deliberately BOGUS authorization code to the tenant's
/oauth/token endpoint using the container's own client id/secret:

  * Auth0 answers "invalid_grant"  -> the client authenticated
    fine and only the (fake) code was rejected: the deployed
    client id/secret pair MATCHES the tenant.
  * Auth0 answers HTTP 401 "access_denied / Unauthorized" ->
    client authentication itself failed: the deployed secret
    (or id) does NOT match the tenant, so every real callback
    exchange fails the same way. (Verified by control test
    2026-12-18: a deliberately wrong secret sent from outside
    returns this exact response on this tenant, and the live
    container's deployed pair returned it too.)

Only Auth0's error fields and the HTTP status are printed. The
credential values are never printed, logged, or returned — only
whether each is present in the environment.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def main():
    domain = (os.environ.get("AUTH0_DOMAIN") or "").strip()
    for prefix in ("https://", "http://"):
        if domain.startswith(prefix):
            domain = domain[len(prefix):]
    domain = domain.rstrip("/")
    client_id = (os.environ.get("AUTH0_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("AUTH0_CLIENT_SECRET") or "").strip()
    print(
        "env present: AUTH0_DOMAIN=%s AUTH0_CLIENT_ID=%s "
        "AUTH0_CLIENT_SECRET=%s"
        % (
            "yes" if domain else "NO",
            "yes" if client_id else "NO",
            "yes" if client_secret else "NO",
        )
    )
    if not (domain and client_id and client_secret):
        print("PROBE INCONCLUSIVE - Auth0 config incomplete in env")
        return 2
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "client_secret": client_secret,
        "code": "probe-bogus-code-not-a-real-code",
        "redirect_uri": "https://members.911transedu.net/members/auth0/callback",
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://" + domain + "/oauth/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            body = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as err:
        status = err.code
        body = err.read().decode("utf-8", "replace")
    except Exception as exc:  # network failure etc.
        print(f"PROBE ERROR - token endpoint unreachable: {exc!r}")
        return 1
    try:
        doc = json.loads(body)
    except ValueError:
        doc = {}
    error = doc.get("error", "")
    description = doc.get("error_description", "")
    print(f"token endpoint: HTTP {status} error={error!r} "
          f"error_description={description!r}")
    if error == "invalid_grant":
        print("PROBE VERDICT - client authentication OK "
              "(deployed id/secret match the tenant); only the "
              "bogus code was rejected, as expected")
        return 0
    if error == "invalid_client" or (
            status == 401 and error == "access_denied"):
        print("PROBE VERDICT - CLIENT AUTHENTICATION FAILED "
              "(deployed id/secret do NOT match the tenant); "
              "every real callback exchange fails here")
        return 0
    print("PROBE VERDICT - unexpected response, see error fields above")
    return 0


if __name__ == "__main__":
    sys.exit(main())
