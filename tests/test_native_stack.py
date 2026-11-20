"""Real native stack checks, using only local processes and disposable data."""

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

import httpx
from websockets.asyncio.client import connect

from run_stack import StackLauncher
from scripts.native_stack import NativeStack, ROOT, manifest


class ManifestTests(unittest.TestCase):
    def test_explicit_environment_and_separate_data(self):
        (ROOT / "generated-artifacts").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "generated-artifacts") as directory:
            with patch.dict(os.environ, {"SESSION_SECRET": "must-not-inherit",
                                         "AWS_ACCESS_KEY_ID": "must-not-inherit",
                                         "USB_SOV_AWS_ENABLED": "1"}):
                services = manifest(Path(directory))
            self.assertEqual(len(services), 12)
            self.assertEqual(len({s.port for s in services}), 12)
            for service in services:
                self.assertNotIn("SESSION_SECRET", service.env)
                self.assertNotIn("AWS_ACCESS_KEY_ID", service.env)
                self.assertEqual(service.env["HOST"], "127.0.0.1")
                self.assertTrue(service.env["HOME"].startswith(directory))
            self.assertEqual(services[3].env["USB_SOV_AWS_ENABLED"], "0")
            self.assertEqual(services[6].env["CELL_LAN_REQUIRE_SQLITE"], "1")
            self.assertEqual(services[7].env["CPORT_MQTT"], "0")


class NativeIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        (ROOT / "generated-artifacts").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "generated-artifacts")
        self.launcher = StackLauncher(port=0, gateway_port=15600, runtime="native",
                                      base_port=15611, data_root=Path(self.temp.name))
        await self.launcher.start()
        self.port = self.launcher.server.sockets[0].getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.client = httpx.AsyncClient(base_url=self.base, timeout=10, trust_env=False)

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.launcher.close()
        self.temp.cleanup()

    async def ready(self):
        async with asyncio.timeout(90):
            while not self.launcher.gateway_ip:
                if self.launcher.failed:
                    self.fail("Native stack failed; inspect the service output")
                await asyncio.sleep(.1)

    async def test_real_routes_streams_save_failure_cleanup_and_restart(self):
        await self.ready()
        routes = ("/", "/maclan/", "/xbox/", "/wyze/", "/usb/", "/aircore/",
                  "/fmp/", "/celltower/", "/cport/", "/members/", "/specmatrix/",
                  "/portal/", "/syncflow/")
        for route in routes:
            response = await self.client.get(route, follow_redirects=True)
            self.assertEqual(response.status_code, 200, route)
            self.assertGreater(len(response.content), 30, route)
            if route == "/portal/":
                self.assertEqual(response.headers["cache-control"], "no-store")
                for url in ("https://ems-protocol-decision-tool--taylorsprecher.replit.app/",
                            "https://ems.911transedu.net/",
                            "https://members.911transedu.net/files/"):
                    self.assertIn(f'href="{url}"', response.text)
            self.assertIn("connect-src 'self'", response.headers["content-security-policy"])
            self.assertEqual(response.url.host, "127.0.0.1")
            if route != "/":
                redirect = await self.client.get(route.rstrip("/"),
                                                 headers={"X-Forwarded-Proto": "https"})
                self.assertIn(redirect.status_code, (301, 307))
                self.assertTrue(redirect.headers["location"].startswith("/"))
        self.assertIn("pipeline_", (await self.client.get("/cport/")).text)
        cell = (await self.client.get("/celltower/api/health")).json()
        self.assertEqual(cell["storage"], "sqlite")
        self.assertGreater(cell["readings_stored"], 0)
        self.assertEqual((await self.client.get("/sandbox-unavailable/")).status_code, 403)
        feed = await self.client.get("/members/apps/data")
        self.assertEqual(feed.status_code, 200)
        self.assertNotIn("https://members.911transedu.net", feed.text)
        for site in feed.json()["websites"][:2]:
            self.assertIn("disabled", site["live_check"]["error"])
        for path in ("/usb/ws", "/fmp/api/events/ws?speed=50"):
            async with connect(f"ws://127.0.0.1:{self.port}{path}",
                               proxy=None, open_timeout=5) as ws:
                message = await asyncio.wait_for(ws.recv(), 10)
                self.assertTrue(message)
        async with self.client.stream("GET", "/fmp/api/events/stream?speed=50") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/event-stream", response.headers["content-type"])
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    json.loads(line[5:])
                    break
        login = (await self.client.post("/xbox/auth/dev-login",
                                       json={"gamertag": "NativeSandboxTest"})).json()
        auth = {"Authorization": login["authorization"]}
        up = (await self.client.post("/xbox/saves/native-test.dat/upload-url",
                                    json={}, headers=auth)).json()
        payload = b"native sandbox save\x00\x01"
        self.assertEqual(up["expiresIn"], 900)
        self.assertTrue(up["uploadUrl"].startswith(self.base + "/xbox/"))
        self.assertEqual((await self.client.put(up["uploadUrl"], content=payload)).status_code, 200)
        down = (await self.client.get("/xbox/saves/native-test.dat/download-url", headers=auth)).json()
        self.assertEqual((await self.client.get(down["downloadUrl"])).content, payload)
        listing = (await self.client.get("/xbox/saves", headers=auth)).json()
        self.assertIn("native-test.dat", [save["name"] for save in listing["saves"]])
        self.assertEqual((await self.client.delete("/xbox/saves/native-test.dat", headers=auth)).status_code, 200)
        # Fail a real backend. The listener must return an honest 503, not a
        # healthy gateway index masking a dead app; all children must stop.
        children = list(self.launcher.native.processes)
        children[0][1].terminate()
        await asyncio.wait_for(self.launcher.background, 10)
        response = await self.client.get("/")
        self.assertEqual(response.status_code, 503)
        self.assertIn("Stack failed", response.text)
        self.assertTrue(all(p.returncode is not None for _, p in children))
        for port in [15600, *range(15611, 15623)]:
            with socket.socket() as probe:
                self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)
        # A second start uses the same ports and local files without orphans.
        await self.launcher.close()
        self.launcher = StackLauncher(port=self.port, gateway_port=15600,
                                      runtime="native", base_port=15611,
                                      data_root=Path(self.temp.name))
        await self.launcher.start()
        await self.ready()
        self.assertEqual((await self.client.get("/")).status_code, 200)


class NativeFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_listens_during_delayed_startup(self):
        launcher = StackLauncher(port=0, runtime="native")
        entered = asyncio.Event()

        async def delayed_start(_):
            entered.set()
            await asyncio.Event().wait()

        try:
            with patch.object(NativeStack, "start", delayed_start):
                await launcher.start()
                await asyncio.wait_for(entered.wait(), 1)
                port = launcher.server.sockets[0].getsockname()[1]
                async with httpx.AsyncClient(trust_env=False) as client:
                    response = await client.get(f"http://127.0.0.1:{port}/usb/")
                self.assertEqual(response.status_code, 200)
                self.assertIn("Stack starting", response.text)
        finally:
            await launcher.close()

    async def test_native_start_failure_keeps_listener(self):
        launcher = StackLauncher(port=0, runtime="native")
        try:
            with patch.object(NativeStack, "start", side_effect=RuntimeError("test child failed")):
                await launcher.start()
                await asyncio.wait_for(launcher.background, 5)
            port = launcher.server.sockets[0].getsockname()[1]
            async with httpx.AsyncClient(trust_env=False) as client:
                self.assertEqual((await client.get(f"http://127.0.0.1:{port}/")).status_code, 503)
        finally:
            await launcher.close()


if __name__ == "__main__":
    unittest.main()
