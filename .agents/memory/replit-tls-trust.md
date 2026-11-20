---
name: Replit TLS trust for verification
description: Why sandbox verification uses the system certificate trust store.
---

Use the system TLS trust store for HTTP verification from this workspace,
without disabling certificate verification.

**Why:** The Replit development HTTPS endpoint was trusted by curl and Python's
default SSL context but not by HTTPX's standalone certifi bundle when
`trust_env=False`. This produced a misleading connection failure despite a
healthy gateway.

**How to apply:** For verification clients that disable environment-derived
proxy settings, explicitly supply `ssl.create_default_context()`. Preserve
certificate validation and same-origin checks; do not work around this with
`verify=False` or real fleet endpoints.
