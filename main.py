"""Replit entry point — wraps the build at the starting point.

Taylor directed 2026-12-16: "Build script to fix" + "And wrap build at
the starting point", after the Replit deployment of this repo at
live-servers.replit.app returned 503 "Stack failed to start".

Why it failed: this repo is a docker-compose fleet. It has no root
entry point, so Replit had nothing to run. This wrapper IS the starting
point: Replit runs main.py, and main.py prepares the environment and
launches the fleet's member-site app (services/member-site/app.py,
Python 3 stdlib only — no pip installs) directly.

What the wrapper sets, only when the variable is not already set:
- BASE_PATH        "" (serve at the root on Replit; the fleet gateway
                   serves the same app under /members)
- MEMBERS_DB_PATH  <repo>/.data/members.db (Replit has no /data volume;
                   a fresh local database is created on first run —
                   this Replit instance is standalone and does NOT share
                   the fleet's member database)
- CONTENT_DIR      <repo>/.data/content
- UPLOADS_DIR      <repo>/.data/uploads
- PUBLIC_BASE_URL  https://live-servers.replit.app
- PORT             Replit's own $PORT when provided, else 5000
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(ROOT, "services", "member-site")
DATA_DIR = os.path.join(ROOT, ".data")


def main():
    os.makedirs(os.path.join(DATA_DIR, "content"), exist_ok=True)
    os.makedirs(os.path.join(DATA_DIR, "uploads"), exist_ok=True)

    os.environ.setdefault("BASE_PATH", "")
    os.environ.setdefault(
        "MEMBERS_DB_PATH", os.path.join(DATA_DIR, "members.db")
    )
    os.environ.setdefault("CONTENT_DIR", os.path.join(DATA_DIR, "content"))
    os.environ.setdefault("UPLOADS_DIR", os.path.join(DATA_DIR, "uploads"))
    os.environ.setdefault(
        "PUBLIC_BASE_URL", "https://live-servers.replit.app"
    )
    os.environ.setdefault("PORT", "5000")

    os.chdir(APP_DIR)
    sys.path.insert(0, APP_DIR)

    from app_pkg.server import main as serve

    serve()


if __name__ == "__main__":
    main()
