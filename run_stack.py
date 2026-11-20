"""Stdlib-only, immediate-listening launcher for the Replit sandbox."""

import asyncio
import argparse
from contextlib import suppress
import os
from pathlib import Path
import secrets
import signal

ROOT = Path(__file__).resolve().parent
COMPOSE = ("docker", "compose", "--env-file", "/dev/null",
           "-f", str(ROOT / "docker-compose.replit.yml"))
DOCKER_ENV = {
    "PATH": os.environ.get("PATH", os.defpath),
    **{name: secrets.token_hex(32) for name in (
        "XSAVE_XSTS_SIGNING_KEY", "XSAVE_DEV_SECRET", "CELL_LAN_MASTER_KEY")},
}


async def command(*args, capture=False):
    process = await asyncio.create_subprocess_exec(
        *args, cwd=ROOT, env=DOCKER_ENV,
        stdout=asyncio.subprocess.PIPE if capture else None,
    )
    try:
        output, _ = await process.communicate()
    except asyncio.CancelledError:
        if process.returncode is None:
            process.terminate()
        await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(f"Sandbox command failed with exit code {process.returncode}")
    return output.decode().strip() if output else ""


class StackLauncher:
    def __init__(self, port=5000, gateway_port=None, runtime="docker",
                 data_root=None, base_port=5111):
        self.port = port
        self.runtime = runtime
        self.gateway_port = gateway_port or (5100 if runtime == "native" else 5000)
        self.native = None
        self.data_root = data_root
        self.base_port = base_port
        self.gateway_ip = None
        self.failed = False
        self.server = None
        self.background = None
        self.connections = set()

    async def start(self):
        # This is intentionally before any Docker call, build, or inspection.
        self.server = await asyncio.start_server(self.handle, "0.0.0.0", self.port)
        print(f"Replit listener open on port {self.server.sockets[0].getsockname()[1]}; "
              "starting sandbox stack", flush=True)
        self.background = asyncio.create_task(self.bootstrap())

    async def bootstrap(self):
        if self.runtime == "native":
            await self.bootstrap_native()
            return
        try:
            await command(*COMPOSE, "up", "--build", "-d")
            # Refresh single-file bind mounts after atomic editor saves.
            await command(*COMPOSE, "up", "-d", "--no-deps",
                          "--force-recreate", "gateway")
            while True:
                try:
                    container = await command(*COMPOSE, "ps", "--quiet", "gateway",
                                              capture=True)
                    if not container:
                        raise RuntimeError("Gateway container is unavailable")
                    address = await command(
                        "docker", "inspect", "--format",
                        "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
                        container, capture=True,
                    )
                    async with asyncio.timeout(3):
                        reader, writer = await asyncio.open_connection(
                            address, self.gateway_port
                        )
                        try:
                            writer.write(b"GET / HTTP/1.1\r\nHost: sandbox\r\n"
                                         b"Connection: close\r\n\r\n")
                            await writer.drain()
                            status = await reader.readline()
                            if not status.startswith(b"HTTP/1.1 200"):
                                raise RuntimeError("Gateway is not ready")
                        finally:
                            writer.close()
                            await writer.wait_closed()
                    if self.gateway_ip != address:
                        print("Sandbox gateway ready; forwarding traffic", flush=True)
                    self.gateway_ip = address
                except (OSError, RuntimeError, TimeoutError):
                    self.gateway_ip = None
                await asyncio.sleep(2)
        except (OSError, RuntimeError) as exc:
            self.failed = True
            self.gateway_ip = None
            print(f"Sandbox startup failed: {exc}. See the Docker output above.",
                  flush=True)

    async def bootstrap_native(self):
        from scripts.native_stack import NativeStack
        self.native = NativeStack(self.data_root, self.gateway_port, self.base_port)
        try:
            await self.native.start()
            self.gateway_ip = "127.0.0.1"
            print("Native sandbox ready; forwarding traffic", flush=True)
            await self.native.monitor()
        except (OSError, RuntimeError, TimeoutError) as exc:
            self.failed = True
            self.gateway_ip = None
            print(f"Native sandbox failed: {exc}. Check the service output above.", flush=True)
        finally:
            self.gateway_ip = None
            await self.native.close()

    async def status_page(self, reader, writer):
        # Consume the request headers before closing, so clients get the page
        # rather than a TCP reset. Never read or log request credentials.
        with suppress(TimeoutError, asyncio.IncompleteReadError,
                      asyncio.LimitOverrunError):
            async with asyncio.timeout(3):
                await reader.readuntil(b"\r\n\r\n")
        title = "Stack failed to start" if self.failed else "Stack starting"
        detail = ("Check the Run console for the build error, then restart Run."
                  if self.failed else
                  "Starting the sandbox services. This page refreshes "
                  "automatically when the gateway is ready.")
        body = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{title}</title></head><body><h1>{title}</h1>'
                f'<p>{detail}</p></body></html>').encode()
        status = b"503 Service Unavailable" if self.failed else b"200 OK"
        writer.write(b"HTTP/1.1 " + status + b"\r\n"
                     b"Content-Type: text/html; charset=utf-8\r\n"
                     b"Cache-Control: no-store\r\nRefresh: 2\r\n"
                     b"Retry-After: 2\r\nConnection: close\r\n"
                     b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        await writer.drain()

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.connections.add(task)
        upstream = None
        try:
            address = self.gateway_ip
            if not address:
                await self.status_page(reader, writer)
                return
            try:
                remote, upstream = await asyncio.wait_for(
                    asyncio.open_connection(address, self.gateway_port), timeout=3
                )
            except (OSError, TimeoutError):
                self.gateway_ip = None
                await self.status_page(reader, writer)
                return

            async def copy(source, target):
                while data := await source.read(65536):
                    target.write(data)
                    await target.drain()
                if target.can_write_eof():
                    target.write_eof()

            # Byte-for-byte forwarding preserves uploads, WebSockets, SSE,
            # original Host headers, methods, and nginx prefix routing.
            await asyncio.gather(copy(reader, upstream), copy(remote, writer))
        except (ConnectionError, OSError):
            pass  # A client may disconnect during a refresh or live stream.
        finally:
            self.connections.discard(task)
            writer.close()
            if upstream:
                upstream.close()

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        if self.background:
            self.background.cancel()
            with suppress(asyncio.CancelledError):
                await self.background
        connections = list(self.connections)
        for connection in connections:
            connection.cancel()
        if connections:
            await asyncio.gather(*connections, return_exceptions=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", choices=("docker", "native"), default="docker")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--gateway-port", type=int)
    parser.add_argument("--base-port", type=int, default=5111)
    parser.add_argument("--data-root", type=Path)
    args = parser.parse_args()
    launcher = StackLauncher(port=args.port, gateway_port=args.gateway_port,
                             runtime=args.runtime, data_root=args.data_root,
                             base_port=args.base_port)
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    try:
        await launcher.start()
        await stopped.wait()
    finally:
        await launcher.close()
        # Preserve all sandbox data volumes.
        if args.runtime == "docker":
            await command(*COMPOSE, "stop", "--timeout", "3")


if __name__ == "__main__":
    asyncio.run(main())
