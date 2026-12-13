#!/usr/bin/env python3
"""Mint a one-time owner password-reset link (Taylor, 2026-12-13:
"Build the fix").

Runs INSIDE the live members container (fed over stdin by
ops/owner-reset.sh). Creates a single-use reset token through the
deployed app code — only the token's SHA-256 hash and a 24-hour
expiry are stored — and prints exactly one line: the reset URL.
The token itself is never stored anywhere; once the link is used
(or 24 hours pass) it is dead.
"""
import sys

sys.path.insert(0, "/app")

from app_pkg.config import BASE, PUBLIC_BASE_URL  # noqa: E402
from app_pkg.store import create_owner_reset_token  # noqa: E402


def main():
    token = create_owner_reset_token()
    print(
        f"{PUBLIC_BASE_URL}{BASE}/owner/reset-password?token={token}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
