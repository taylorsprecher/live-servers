---
name: Sandbox safety boundaries
description: User-required isolation for the imported project's Replit app.
---

Keep this Replit app a self-contained sandbox. Never fetch or use the real
host `.env`, real fleet keys, USB-SOVEREIGN credentials, or production
certificates. Use fresh dev-only random values in the project's Replit
environment. Do not configure real Wyze account credentials or invent them.
Keep host networking disabled. Do not modify the real AWS host or push
changes to GitHub as part of sandbox setup.

**Why:** The user explicitly required an isolated sandbox, not a connection
to their real fleet.

**How to apply:** Preserve isolation when changing local setup. Report the
Wyze status demo separately from the real credentialed camera bridge.
Production operations require a separate explicit user request.
Any requested publishing must target only the Replit sandbox, never the real
fleet pipeline. Stop if publishing requires payment steps or real host secrets.
