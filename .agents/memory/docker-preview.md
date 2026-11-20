---
name: Docker preview detection
description: Non-obvious Docker and Replit workflow networking constraints observed in this workspace.
---

A Docker-published port can answer local requests and still fail Replit's
workflow readiness check because the listener is owned by the Docker
daemon, outside the workflow process. Explicit port forwarding can make
the development URL work without fixing readiness detection.

Docker also did not publish gateway ports on an internal-only network in
this workspace. The workspace could still reach the container's internal IP.

**Why:** Multiple startup attempts timed out despite healthy containers;
the isolated network then made the proposed published-port relay target
unavailable. A workflow-owned TCP listener targeting the container IP
resolved both issues without opening container outbound access.

**How to apply:** Keep the workflow-owned listener when maintaining this
stack. Resolve container IPs anew after recreation; do not hardcode them
or weaken isolation to fix preview detection.

Single-file bind mounts can retain a replaced file's old inode after an
editor saves atomically. Restarting only the workspace workflow does not
guarantee a surviving Docker container sees the new configuration.

**Why:** The workspace nginx file had changed but `nginx -T` inside the
existing container still showed the old file. Recreating the gateway
made it see the update.

**How to apply:** Recreate affected containers after atomic edits to
single-file mounts. For an HTTPS reverse-proxy environment, verify redirects
using the external URL as well as localhost; absolute internal-port
redirects may work locally while failing externally.
