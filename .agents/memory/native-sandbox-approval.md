---
name: Native sandbox approval
description: Approved isolation and storage limits for the Docker-free Replit sandbox.
---

The user approved implementing the Docker-free sandbox with application-level
restrictions, despite the absence of Docker-equivalent outbound network blocking
and the possibility that deployment-local SQLite/files reset on republish.

**Why:** The user chose “Approve application-level restrictions” after those
limitations were explained. This is permission to implement, not to publish,
purchase compute, connect to the real fleet, or migrate existing data.

**How to apply:** Keep integrations disabled, use fresh sandbox-only values and
separate native data, and describe the native runtime honestly. Preserve the
Docker option. Publication remains user-controlled.
