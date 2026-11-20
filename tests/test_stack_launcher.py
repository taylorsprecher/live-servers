"""Local launcher checks: no Docker, fleet access, or secrets required."""

import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

from run_stack import StackLauncher


class LauncherTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.launcher = StackLauncher(port=0)

    async def asyncTearDown(self):
        await self.launcher.close()

    async def request(self, path="/"):
        port = self.launcher.server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET {path} HTTP/1.1\r\nHost: sandbox\r\n\r\n".encode())
        await writer.drain()
        try:
            return await asyncio.wait_for(reader.read(), timeout=2)
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_binds_before_slow_build_and_serves_starting_page(self):
        build_started = asyncio.Event()

        async def slow_build():
            build_started.set()
            await asyncio.Event().wait()

        start = time.monotonic()
        with patch.object(self.launcher, "bootstrap", slow_build):
            await self.launcher.start()
        self.assertLess(time.monotonic() - start, 1)
        await asyncio.wait_for(build_started.wait(), timeout=1)
        response = await self.request("/maclan/")
        self.assertTrue(response.startswith(b"HTTP/1.1 200"))
        self.assertIn(b"Stack starting", response)
        self.assertIn(b"Refresh: 2", response)
        self.assertIn(b"Cache-Control: no-store", response)

    async def test_build_failure_is_reported_without_crashing_listener(self):
        with patch("run_stack.command", AsyncMock(side_effect=RuntimeError("build failed"))):
            await self.launcher.start()
            await self.launcher.background
        response = await self.request()
        self.assertTrue(response.startswith(b"HTTP/1.1 503"))
        self.assertIn(b"Stack failed to start", response)

    async def test_forwards_request_and_response_bytes(self):
        seen = []
        body = b"\x00\x01gateway response"

        async def gateway(reader, writer):
            seen.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
                         + str(len(body)).encode() + b"\r\n\r\n" + body)
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(gateway, "127.0.0.1", 0)
        self.launcher.gateway_port = server.sockets[0].getsockname()[1]
        try:
            with patch.object(self.launcher, "bootstrap", AsyncMock()):
                await self.launcher.start()
            self.launcher.gateway_ip = "127.0.0.1"
            response = await self.request("/xbox/ui/")
            self.assertTrue(response.endswith(body))
            self.assertEqual(seen, [b"GET /xbox/ui/ HTTP/1.1\r\nHost: sandbox\r\n\r\n"])
        finally:
            server.close()
            await server.wait_closed()

    async def test_lost_gateway_returns_starting_page(self):
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        self.launcher.gateway_port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        with patch.object(self.launcher, "bootstrap", AsyncMock()):
            await self.launcher.start()
        self.launcher.gateway_ip = "127.0.0.1"
        self.assertIn(b"Stack starting", await self.request())
        self.assertIsNone(self.launcher.gateway_ip)


if __name__ == "__main__":
    unittest.main()
