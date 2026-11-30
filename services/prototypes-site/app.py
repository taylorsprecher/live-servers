#!/usr/bin/env python3
"""Apple Air Prototypes microsite — prototypes.911transedu.net.

Built 2026-11-30 at Taylor's direction ("Remove the prototypes
from the member store and launch a standalone microsite for
purchasing them"). A deliberately tiny stdlib-only service: one
page presenting the Apple Air Prototypes set, the pitch PDF, and
the Cash App purchase instructions. It takes no payments and
holds no accounts — buying runs on the standing manual Cash App
rail, and delivery stays on the member site, whose purchase-
gated download unlocks when Taylor confirms receipt (exactly
how manual-rail sales already work there).

Routes:
  GET /health    -> 200 "ok" (deploy + gateway check battery)
  GET /          -> index.html
  GET /index.html-> index.html
  GET /pitch.pdf -> the Apple Air product pitch PDF (attachment)
  anything else  -> 404
"""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("PORT", "8000"))

FILES = {
    "/": ("index.html", "text/html; charset=utf-8", None),
    "/index.html": ("index.html", "text/html; charset=utf-8", None),
    "/pitch.pdf": (
        "apple-air-product-pitch.pdf",
        "application/pdf",
        'attachment; filename="Apple_Air_Product_Pitch.pdf"',
    ),
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _serve(self, head=False):
        if self.path == "/health":
            body = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        entry = FILES.get(self.path)
        if entry is None:
            body = b"Not found\n"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        fname, ctype, disposition = entry
        with open(os.path.join(HERE, fname), "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if disposition:
            self.send_header("Content-Disposition", disposition)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def do_GET(self):
        self._serve()

    def do_HEAD(self):
        self._serve(head=True)

    def log_message(self, fmt, *args):
        # Keep the container log useful but quiet: requests only.
        super().log_message(fmt, *args)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
