"""Native sandbox process manifest and supervisor; never loads host .env files."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import shutil
import signal
import sys

ROOT = Path(__file__).resolve().parent.parent
NAMES = ("maclan", "xbox", "wyze", "usb", "aircore", "fmp", "celltower",
         "cport", "members", "specmatrix", "portal", "syncflow")
DIRECTORIES = ("maclan", "xbox-cloud-saves", "wyze-bridge", "usb-sovereign",
               "aircore", "fmp", "cell-tower-lan", "cport-pipeline", "member-site",
               "specmatrix", "portal", "syncflow")
HEALTH = ("/health", "/health", "/health", "/api/status", "/api/state",
          "/api/health", "/api/health", "/metrics", "/health", "/health",
          "/health", "/health")


@dataclass
class Service:
    name: str
    cwd: Path
    argv: tuple
    env: dict
    port: int
    health: str


def manifest(data_root, base_port=5111):
    """Create environments from scratch; no inherited app/cloud credentials."""
    python = str(ROOT / ".pythonlibs/bin/python")
    if not Path(python).exists():
        python = sys.executable
    node = shutil.which("node") or "node"
    shared = {
        "PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1",
        "PYTHONNOUSERSITE": "1", "HOST": "127.0.0.1", "SANDBOX_MODE": "1",
        "NODE_ENV": "production", "AWS_EC2_METADATA_DISABLED": "true",
    }
    services = []
    for index, (name, directory, health) in enumerate(zip(NAMES, DIRECTORIES, HEALTH)):
        data = data_root / name
        data.mkdir(parents=True, exist_ok=True)
        home = data / "home"
        home.mkdir(exist_ok=True)
        port = base_port + index
        env = {**shared, "HOME": str(home), "PORT": str(port),
               "BASE_PATH": f"/{name}"}
        cwd = ROOT / "services" / directory
        if name in ("maclan", "xbox", "wyze"):
            if name == "maclan":
                cwd /= "backend"
                app = "app.main:app"
                env["MACLAN_DB_PATH"] = str(data / "maclan.db")
            elif name == "xbox":
                cwd /= "backend"
                app = "app:app"
                env.update(XSAVE_AUTH="xsts", XSAVE_STORAGE="local",
                           XSAVE_PRESIGN="local", XSAVE_PUBLIC_BASE_URL="",
                           XSAVE_STORAGE_DIR=str(data / "saves"),
                           XSAVE_XSTS_SIGNING_KEY=secrets.token_hex(32),
                           XSAVE_DEV_SECRET=secrets.token_hex(32))
            else:
                app = "backend.main:app"
                env.update(ALERTS_DB_PATH=str(data / "alerts.db"),
                           ARCHIVE_ENABLED="false", ARCHIVE_CONFIGURED="false")
            argv = (python, "-m", "uvicorn", app, "--host", "127.0.0.1",
                    "--port", str(port), "--proxy-headers",
                    "--forwarded-allow-ips", "127.0.0.1", "--no-access-log")
        elif name == "usb":
            env.update(USB_SOV_HOST="127.0.0.1", USB_SOV_PORT=str(port),
                       USB_SOV_PORTS="sim", USB_SOV_AWS_ENABLED="0",
                       USB_SOV_AWS_IOT="0", USB_SOV_AWS_S3="0", USB_SOV_STORE="1",
                       USB_SOV_CONFIG="/dev/null/nonexistent",
                       USB_SOV_LOG_DIR=str(data / "logs"),
                       USB_SOV_STORE_PATH=str(data))
            argv = (python, "backend/main.py")
        elif name == "aircore":
            argv = (python, "backend/server.py")
        elif name == "fmp":
            env.update(FMP_PORT=str(port), FMP_DATA_DIR=str(data / "objects"))
            # Seed only the checked-in local demo, never a Docker volume.
            if not (data / "objects").exists():
                shutil.copytree(cwd / "backend/data", data / "objects")
            argv = (node, "backend/server.js")
        elif name == "celltower":
            env.update(DATA_DIR=str(data), CELL_LAN_MASTER_KEY=secrets.token_hex(32),
                       CELL_LAN_REQUIRE_SQLITE="1",
                       CELL_LAN_UDP_PORT=str(base_port + 20))
            argv = (node, "backend/server.js")
        elif name == "cport":
            env["CPORT_MQTT"] = "0"
            argv = (python, "pipeline.py", "--simulate", "--sim-rate", "5",
                    "--sim-corruption", "0.2", "--flush-interval", "60",
                    "--metrics-port", str(port), "--output-dir", str(data / "batches"))
        else:
            if name == "members":
                env.update(MEMBERS_DB_PATH=str(data / "members.db"),
                           CONTENT_DIR=str(data / "content"),
                           UPLOADS_DIR=str(data / "uploads"),
                           PUBLIC_BASE_URL="", CASHAPP_CASHTAG="SANDBOX-NO-PAYMENTS")
            elif name == "syncflow":
                env["SYNCFLOW_DATA_DIR"] = str(data)
            argv = (python, "app.py")
        path = health if name == "cport" else f"/{name}{health}"
        services.append(Service(name, cwd, argv, env, port, path))
    return services


def gateway_config(services, runtime_dir, port):
    """Adapt the existing routing policy, not a second independent route table."""
    config = (ROOT / "gateway-replit/nginx.conf").read_text()
    nginx = Path(shutil.which("nginx") or "/missing/nginx").resolve()
    mime = nginx.parent.parent / "conf/mime.types"
    if not mime.exists():
        mime = Path("/etc/nginx/mime.types")
    config = config.replace("/etc/nginx/mime.types", str(mime))
    params = runtime_dir / "proxy_params"
    params.write_text((ROOT / "gateway-replit/proxy_params").read_text().replace(
        "$server_port", "$public_port"))
    config = config.replace("/etc/nginx/proxy_params", str(params))
    config = config.replace("pid /tmp/nginx.pid;", f"pid {runtime_dir}/nginx.pid;")
    config = config.replace("error_log /dev/stderr warn;", "error_log stderr warn;")
    config = config.replace("access_log /dev/stdout;", "access_log off;")
    config = config.replace("listen 0.0.0.0:5000;", f"listen 127.0.0.1:{port};")
    # nginx's compiled-in temp paths are not writable by an unprivileged app.
    temp = "\n".join(f"    {name}_temp_path {runtime_dir}/{name}_temp;"
                     for name in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi"))
    config = config.replace("http {", "http {\n" + temp + """
    map $public_proto $public_port {
        default 80;
        https 443;
    }
""")
    for service in services:
        original = 8765 if service.name in ("usb", "aircore") else (
            8787 if service.name == "fmp" else 4173 if service.name == "celltower" else 8000)
        config = config.replace(f"http://{service.name}:{original}",
                                f"http://127.0.0.1:{service.port}")
    config = config.replace("Local demos only.", "Local demos only. Native mode has application-level restrictions, not an outbound firewall. Local saves can reset on republish.")
    config = config.replace('href="/cport/metrics"', 'href="/cport/"')
    config = config.replace("        sub_filter_once off;", """        sub_filter_once off;
        sub_filter 'https://ems.911transedu.net' '/sandbox-unavailable';
        sub_filter 'https://muse.ai' '/sandbox-unavailable';
        sub_filter 'https://cash.app' '/sandbox-unavailable';
        sub_filter 'https://cport.911transedu.net' '/cport';
        sub_filter 'https://portal.911transedu.net' '/portal';
        sub_filter 'https://syncflow.911transedu.net' '/syncflow';
        location /sandbox-unavailable {
            default_type text/plain;
            return 403 'External content is disabled in this sandbox.';
        }""")
    path = runtime_dir / "nginx.conf"
    path.write_text(config)
    return path


class NativeStack:
    def __init__(self, data_root=None, gateway_port=5100, base_port=5111):
        self.data_root = Path(data_root or ROOT / ".sandbox-native").resolve()
        self.gateway_port = gateway_port
        self.base_port = base_port
        self.processes = []
        self.services = []

    def check_children(self):
        for name, child in self.processes:
            if child.returncode is not None:
                raise RuntimeError(f"{name} exited with code {child.returncode}")

    async def spawn(self, name, argv, cwd, env):
        process = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
            start_new_session=True)
        self.processes.append((name, process))
        print(f"Native process started: {name}", flush=True)
        return process

    async def probe(self, port, path="/"):
        async with asyncio.timeout(2):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            try:
                writer.write(f"GET {path} HTTP/1.1\r\nHost: sandbox\r\nConnection: close\r\n\r\n".encode())
                await writer.drain()
                status = await reader.readline()
                if b" 200 " not in status:
                    raise RuntimeError(f"Readiness failed on port {port}")
            finally:
                writer.close()
                await writer.wait_closed()

    async def wait_ready(self, port, path="/", timeout=60):
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            self.check_children()
            try:
                await self.probe(port, path)
                return
            except (OSError, TimeoutError, RuntimeError):
                if asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError(f"Timed out waiting for local service on port {port}") from None
                await asyncio.sleep(0.2)

    async def start(self):
        print("Native sandbox: application restrictions only; no outbound firewall. "
              "Local data is not durable across republishing.", flush=True)
        if not shutil.which("nginx"):
            raise RuntimeError("nginx is missing; install the configured Nix dependencies")
        node = shutil.which("node")
        if not node:
            raise RuntimeError("Node 24 is required")
        # Validate version and actual SQLite support before any backend starts.
        env = {"PATH": os.defpath}
        check = await asyncio.create_subprocess_exec(
            node, "-e", "if(process.versions.node.split('.')[0]!=='24')process.exit(1);"
            "const {DatabaseSync}=require('node:sqlite');new DatabaseSync(':memory:').close()",
            env=env, stdout=asyncio.subprocess.DEVNULL)
        if await check.wait():
            raise RuntimeError("Node 24 with working node:sqlite is required; no fallback allowed")
        self.data_root.mkdir(parents=True, exist_ok=True)
        runtime = self.data_root / "runtime"
        runtime.mkdir(exist_ok=True)
        self.services = manifest(self.data_root, self.base_port)
        for service in self.services:
            await self.spawn(service.name, service.argv, service.cwd, service.env)
            await self.wait_ready(service.port, service.health)
            if service.name == "celltower":
                await self.spawn("celltower-simulator",
                                 (node, "backend/simulator.js",
                                  f"http://127.0.0.1:{service.port}/celltower"),
                                 service.cwd, service.env)
        config = gateway_config(self.services, runtime, self.gateway_port)
        await self.spawn("nginx", (shutil.which("nginx"), "-e", "stderr", "-p", str(runtime),
                                  "-c", str(config), "-g", "daemon off;"),
                         ROOT, {"PATH": os.defpath})
        await self.wait_ready(self.gateway_port)

    async def monitor(self):
        while True:
            self.check_children()
            await self.probe(self.gateway_port)
            await asyncio.sleep(2)

    async def close(self):
        # Process groups include descendants (e.g. workers), not just parents.
        processes, self.processes = self.processes, []
        for _, child in reversed(processes):
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGTERM)
        for _, child in reversed(processes):
            try:
                await asyncio.wait_for(child.wait(), 4)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
                await child.wait()
