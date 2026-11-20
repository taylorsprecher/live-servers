"""Offline build checks; Python dependencies are installed from uv.lock by build."""

import importlib
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def main():
    for module in ("fastapi", "uvicorn", "boto3", "pandas", "pyreadstat",
                   "serial", "prometheus_client", "paho.mqtt"):
        importlib.import_module(module)
    node = shutil.which("node")
    nginx = shutil.which("nginx")
    if not node or not nginx:
        raise SystemExit("Build requires the configured Node 24 module and nginx package")
    subprocess.run([node, "-e",
                    "if(process.versions.node.split('.')[0]!=='24')process.exit(1);"
                    "const {DatabaseSync}=require('node:sqlite');"
                    "new DatabaseSync(':memory:').close()"], check=True)
    # MacLAN ships a committed production build (also used by its Dockerfile).
    # Do not fetch npm packages or compile on startup. Fail if the build is absent.
    dist = ROOT / "services/maclan/frontend/dist"
    html = (dist / "index.html").read_text()
    assets = re.findall(r'(?:src|href)="(/maclan/assets/[^"]+)"', html)
    if not assets or any(not (dist / asset.removeprefix("/maclan/")).is_file()
                         for asset in assets):
        raise SystemExit("MacLAN production assets are missing; build with VITE_BASE_PATH=/maclan/")
    print("Native build checks passed: Python dependencies, Node 24 SQLite, nginx, production UI assets.")


if __name__ == "__main__":
    main()
