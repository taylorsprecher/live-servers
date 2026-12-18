"""HTTP server bootstrap."""
import threading
import time
from http.server import ThreadingHTTPServer

from .config import BASE, DB_PATH, PORT
from .routes import Handler
from .store import (
    grant_approved_ledger_sales,
    init_db,
    promo_expand_all_access,
)

GRANT_SWEEP_SECONDS = 60


def _ledger_grant_sweep():
    """The card/ACH grant pipeline: every minute, turn newly
    completed Authorize.net sales in the payment ledger's feed
    into member access (grant_approved_ledger_sales). Fail-soft:
    an unreachable feed is logged and retried next sweep — it
    must never take the site down."""
    while True:
        try:
            grants = grant_approved_ledger_sales()
            for member_id, course_key in grants:
                print(
                    f"ledger grant: member {member_id} -> {course_key} "
                    "(approved card/ACH charge)",
                    flush=True,
                )
        except Exception as exc:
            print(f"ledger grant sweep failed: {exc}", flush=True)
        try:
            for member_id, course_key in promo_expand_all_access():
                print(
                    f"promo grant: member {member_id} -> {course_key} "
                    "(buy one, get every package — through "
                    "Dec 31, 2026)",
                    flush=True,
                )
        except Exception as exc:
            print(f"promo expansion sweep failed: {exc}", flush=True)
        time.sleep(GRANT_SWEEP_SECONDS)


def main():
    init_db()
    threading.Thread(target=_ledger_grant_sweep, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"member-site listening on :{PORT} base={BASE} db={DB_PATH}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
