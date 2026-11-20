"""Portal landing-page regressions; never fetches external content."""

import http.client
import importlib.util
import json
from pathlib import Path
import threading
import unittest
from http.server import ThreadingHTTPServer

SPEC = importlib.util.spec_from_file_location(
    "portal_redirect_test_app",
    Path(__file__).resolve().parents[1] / "services/portal/app.py",
)
portal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(portal)
ENTRY_URLS = (
    "https://ems-protocol-decision-tool--taylorsprecher.replit.app/",
    "https://ems.911transedu.net/",
    "https://members.911transedu.net/files/",
)


class PortalLandingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), portal.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self, method, path):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            connection.request(method, path)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_root_presents_all_three_entries_without_redirecting(self):
        for method in ("GET", "HEAD"):
            for suffix in ("", "/", "/?source=sandbox"):
                with self.subTest(method=method, suffix=suffix):
                    status, headers, body = self.request(method, portal.BASE_PATH + suffix)
                    self.assertEqual(status, 200)
                    self.assertNotIn("Location", headers)
                    self.assertEqual(headers["Cache-Control"], "no-store")
                    self.assertEqual(int(headers["Content-Length"]), len(portal.INDEX_HTML))
                    if method == "HEAD":
                        self.assertEqual(body, b"")
                    else:
                        self.assertEqual(body, portal.INDEX_HTML)
                        text = body.decode()
                        for url in ENTRY_URLS:
                            self.assertIn(f'href="{url}"', text)
                        for label in ("EMS", "Teachbacks", "All Files"):
                            self.assertIn(label, text)
                        self.assertNotIn("<iframe", text.lower())
                        self.assertNotIn("http-equiv=\"refresh\"", text.lower())

    def test_health_is_unchanged(self):
        status, headers, body = self.request("GET", portal.BASE_PATH + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok", "service": "portal"})

    def test_company_routes_are_unchanged(self):
        for slug in portal.COMPANIES:
            with self.subTest(slug=slug):
                status, headers, body = self.request("GET", portal.BASE_PATH + "/" + slug)
                self.assertEqual(status, 200)
                self.assertNotIn("Location", headers)
                self.assertEqual(body, portal._company_page(slug))

    def test_unknown_route_remains_not_found(self):
        status, headers, body = self.request("GET", portal.BASE_PATH + "/not-a-company")
        self.assertEqual(status, 404)
        self.assertNotIn("Location", headers)


if __name__ == "__main__":
    unittest.main()
