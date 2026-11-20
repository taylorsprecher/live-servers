"""Check the sandbox through an explicitly supplied development/deployment URL."""

import argparse
import asyncio
import ssl
from urllib.parse import urlsplit

import httpx
from websockets.asyncio.client import connect

ROUTES = ("/", "/maclan/", "/xbox/", "/wyze/", "/usb/", "/aircore/",
          "/fmp/", "/celltower/", "/cport/", "/members/", "/specmatrix/",
          "/portal/", "/syncflow/")


async def verify(base):
    async def same_origin(request):
        target = urlsplit(str(request.url))
        origin = urlsplit(base)
        if (target.scheme, target.netloc) != (origin.scheme, origin.netloc):
            raise RuntimeError("Refusing a request outside this sandbox origin")

    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=20,
                                verify=ssl.create_default_context(),
                                event_hooks={"request": [same_origin]}) as client:
        for route in ROUTES:
            if route == "/portal/":
                response = await client.get(route, follow_redirects=False)
                if response.status_code != 200 or "location" in response.headers:
                    raise RuntimeError("Portal must display its three-entry landing page")
                for url in ("https://ems-protocol-decision-tool--taylorsprecher.replit.app/",
                            "https://ems.911transedu.net/",
                            "https://members.911transedu.net/files/"):
                    if f'href="{url}"' not in response.text:
                        raise RuntimeError("Portal is missing an approved destination link")
            else:
                response = await client.get(route, follow_redirects=True)
            response.raise_for_status()
            if response.url.host != urlsplit(base).hostname:
                raise RuntimeError(f"Cross-origin redirect at {route}")
            if "connect-src 'self'" not in response.headers.get("content-security-policy", ""):
                raise RuntimeError(f"Missing browser policy at {route}")
            if route != "/":
                redirect = await client.get(route.rstrip("/"))
                if redirect.status_code not in (301, 307) or not redirect.headers.get("location", "").startswith("/"):
                    raise RuntimeError(f"Non-relative gateway redirect at {route}")
            print(f"PASS {route}")
        cell = (await client.get("/celltower/api/health")).json()
        if cell.get("storage") != "sqlite":
            raise RuntimeError("Cell Tower is not using SQLite")
        for path in ("/usb/ws", "/fmp/api/events/ws?speed=50"):
            wsbase = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
            async with connect(wsbase + path, proxy=None, open_timeout=15) as ws:
                await asyncio.wait_for(ws.recv(), 15)
            print(f"PASS WebSocket {path}")
        async with client.stream("GET", "/fmp/api/events/stream?speed=50") as response:
            response.raise_for_status()
            found = False
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    found = True
                    break
            if not found:
                raise RuntimeError("FMP SSE ended without an event")
        print("PASS FMP SSE")
        login = (await client.post("/xbox/auth/dev-login",
                                   json={"gamertag": "NativeSandboxCheck"})).json()
        auth = {"Authorization": login["authorization"]}
        name = "native-verification.dat"
        up = (await client.post(f"/xbox/saves/{name}/upload-url",
                                json={}, headers=auth)).json()
        # Never follow a transfer link to another origin.
        for key in ("uploadUrl",):
            target = urlsplit(up[key])
            if (target.scheme, target.netloc) != (urlsplit(base).scheme, urlsplit(base).netloc):
                raise RuntimeError("Xbox transfer URL left this origin")
        payload = b"native sandbox verification\x00\x01"
        (await client.put(up["uploadUrl"], content=payload)).raise_for_status()
        try:
            down = (await client.get(f"/xbox/saves/{name}/download-url", headers=auth)).json()
            target = urlsplit(down["downloadUrl"])
            if (target.scheme, target.netloc) != (urlsplit(base).scheme, urlsplit(base).netloc):
                raise RuntimeError("Xbox download URL left this origin")
            got = await client.get(down["downloadUrl"])
            got.raise_for_status()
            if got.content != payload:
                raise RuntimeError("Xbox save did not round trip")
            listing = (await client.get("/xbox/saves", headers=auth)).json()
            if name not in [save["name"] for save in listing["saves"]]:
                raise RuntimeError("Xbox save was not listed")
        finally:
            (await client.delete(f"/xbox/saves/{name}", headers=auth)).raise_for_status()
        print("PASS Xbox login/upload/download/list/delete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    base = args.base.rstrip("/")
    parsed = urlsplit(base)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.path or parsed.username:
        parser.error("Use an HTTP(S) origin without a path or credentials")
    if parsed.hostname == "52.41.84.116" or parsed.hostname.endswith("911transedu.net"):
        parser.error("Real fleet addresses are not sandbox verification targets")
    try:
        asyncio.run(verify(base))
    except Exception as exc:
        # HTTP client errors can embed signed transfer URLs. Do not print them.
        raise SystemExit(f"Sandbox verification failed ({type(exc).__name__}); "
                         "request credentials and transfer URLs were not logged.") from None


if __name__ == "__main__":
    main()
