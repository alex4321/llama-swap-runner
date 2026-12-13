#!/usr/bin/env python3
"""Throwaway spike for browser-runner (Phase 0 validation).

Proves the whole risky chain on this exact machine before the real build:

  1. launch Chrome on demand (headless, dedicated profile, --remote-debugging-port=0)
  2. discover the real debug port from <profile>/DevToolsActivePort
  3. serve a tiny CDP proxy (aiohttp) that forwards /json/* and relays /devtools/* WebSockets
  4. rewrite webSocketDebuggerUrl so clients stay on the proxy
  5. drive a real page load through the proxy and read the page back via Runtime.evaluate

Run:  .venv/bin/python scripts/spike.py
Exit codes: 0 = success, 1 = assertion failed, 2 = unexpected error.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from aiohttp import ClientSession, WSMsgType, web

BROWSER = os.environ.get("BROWSER_RUNNER_BROWSER", "google-chrome")
TITLE = "browser-runner spike page"
SENTINEL = "spike was here"
SENTINEL_EXPR = "document.getElementById('sentinel')?.textContent || null"


def log(msg: str) -> None:
    print(f"[spike] {msg}", flush=True)


# ------------------------------------------------------------------ browser --


def build_argv(profile: str) -> list[str]:
    return [
        BROWSER,
        "--remote-debugging-port=0",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "about:blank",
    ]


def read_devtools_port(profile: str, timeout: float = 30.0) -> int:
    path = Path(profile) / "DevToolsActivePort"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            try:
                first = path.read_text().strip().splitlines()[0]
                return int(first)
            except (IndexError, ValueError, OSError):
                pass
        time.sleep(0.1)
    raise TimeoutError(f"DevToolsActivePort never appeared at {path}")


# ------------------------------------------------------------------- rewrite --


def rewrite_netloc(url: str, host: str, port: int) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(netloc=f"{host}:{port}"))


def rewrite_cdp_urls(obj, host: str, port: int):
    keys = {"webSocketDebuggerUrl", "devtoolsFrontendUrl"}
    if isinstance(obj, dict):
        return {
            k: (
                rewrite_netloc(v, host, port)
                if k in keys and isinstance(v, str)
                else rewrite_cdp_urls(v, host, port)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [rewrite_cdp_urls(i, host, port) for i in obj]
    return obj


# ----------------------------------------------------------------------- main --


async def main() -> int:
    profile = tempfile.mkdtemp(prefix="browser-runner-spike-")
    proc: subprocess.Popen | None = None
    try:
        # 1. launch chrome on demand
        log(f"launching {BROWSER!r} with profile {profile}")
        stderr_path = Path(profile) / "chrome.log"
        errf = open(stderr_path, "wb")
        proc = subprocess.Popen(build_argv(profile), stdout=subprocess.DEVNULL, stderr=errf)
        errf.close()  # child keeps its own fd

        try:
            internal_port = read_devtools_port(profile)
        except TimeoutError:
            log("Chrome never exposed DevToolsActivePort. Its stderr was:")
            try:
                log(stderr_path.read_text(errors="replace")[-4000:])
            except OSError:
                log("(no chrome log)")
            raise

        log(f"chrome up: pid={proc.pid} internal debug port={internal_port}")

        # 2. fixture server = the 'resource' we will open
        html = (
            f"<html><head><title>{TITLE}</title></head>"
            f"<body><div id='sentinel'>{SENTINEL}</div></body></html>"
        ).encode()
        seen: list[str] = []

        async def fixture(request: web.Request) -> web.Response:
            seen.append(request.path)
            return web.Response(body=html, content_type="text/html")

        fixture_app = web.Application()
        fixture_app.router.add_get("/", fixture)
        fixture_runner = web.AppRunner(fixture_app)
        await fixture_runner.setup()
        fixture_site = web.TCPSite(fixture_runner, "127.0.0.1", 0)
        await fixture_site.start()
        fixture_port = fixture_site._server.sockets[0].getsockname()[1]
        fixture_url = f"http://127.0.0.1:{fixture_port}/"
        log(f"fixture server at {fixture_url}")

        # 3. the CDP proxy
        async def proxy_http(request: web.Request) -> web.Response:
            target = f"http://127.0.0.1:{internal_port}{request.path_qs}"
            async with ClientSession() as session:
                async with session.get(target) as upstream:
                    body = await upstream.read()
                    ctype = upstream.headers.get("Content-Type") or "application/octet-stream"
                    # Detect JSON by content: Chrome sometimes serves /json/* as text/plain,
                    # and we must both rewrite it and present it as application/json.
                    if body.lstrip()[:1] in (b"{", b"["):
                        try:
                            data = rewrite_cdp_urls(
                                json.loads(body),
                                request.url.host,
                                request.url.port or public_port,
                            )
                            body = json.dumps(data).encode()
                            ctype = "application/json"
                        except (json.JSONDecodeError, TypeError, ValueError):
                            pass
                    return web.Response(
                        body=body,
                        status=upstream.status,
                        headers={"Content-Type": ctype},
                    )

        async def proxy_ws(request: web.Request) -> web.Response:
            ws_server = web.WebSocketResponse()
            await ws_server.prepare(request)
            target = f"ws://127.0.0.1:{internal_port}{request.path_qs}"
            async with ClientSession() as session:
                async with session.ws_connect(target) as ws_client:

                    async def pump(src, dst) -> None:
                        try:
                            async for msg in src:
                                if msg.type == WSMsgType.BINARY:
                                    await dst.send_bytes(msg.data)
                                elif msg.type == WSMsgType.TEXT:
                                    await dst.send_str(msg.data)
                                elif msg.type in (
                                    WSMsgType.CLOSE,
                                    WSMsgType.CLOSING,
                                    WSMsgType.CLOSED,
                                    WSMsgType.ERROR,
                                ):
                                    break
                        except Exception as exc:  # noqa: BLE001
                            log(f"pump error: {exc!r}")

                    t1 = asyncio.create_task(pump(ws_server, ws_client))
                    t2 = asyncio.create_task(pump(ws_client, ws_server))
                    await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
                    for t in (t1, t2):
                        if not t.done():
                            t.cancel()
            return ws_server

        proxy_app = web.Application()
        proxy_app.router.add_route("*", "/json/{tail:.*}", proxy_http)
        proxy_app.router.add_route("*", "/devtools/{tail:.*}", proxy_ws)
        proxy_runner = web.AppRunner(proxy_app)
        await proxy_runner.setup()
        proxy_site = web.TCPSite(proxy_runner, "127.0.0.1", 0)
        await proxy_site.start()
        public_port = proxy_site._server.sockets[0].getsockname()[1]
        proxy_base = f"http://127.0.0.1:{public_port}"
        log(f"proxy listening on {proxy_base}")

        # 4. drive a real page load through the proxy
        async with ClientSession() as session:
            async with session.get(f"{proxy_base}/json/list") as r:
                targets = await r.json()
            log(f"/json/list via proxy -> {len(targets)} target(s)")

            page = next((t for t in targets if t.get("type") == "page"), None)
            if page is None:
                log("no page target present; creating one via PUT /json/new")
                async with session.put(f"{proxy_base}/json/new?url=about:blank") as r:
                    page = await r.json()

            ws_url = page["webSocketDebuggerUrl"]
            log(f"page webSocketDebuggerUrl = {ws_url}")
            assert f":{public_port}" in ws_url, (
                "webSocketDebuggerUrl was NOT rewritten to the proxy!"
            )

            msg_id = 0

            async def cdp(ws, method: str, params: dict | None = None, timeout: float = 15.0):
                nonlocal msg_id
                msg_id += 1
                mid = msg_id
                await ws.send_json({"id": mid, "method": method, "params": params or {}})
                loop = asyncio.get_running_loop()
                deadline = loop.time() + timeout
                while loop.time() < deadline:
                    msg = await ws.receive(timeout=max(0.1, deadline - loop.time()))
                    if msg.type == WSMsgType.TEXT:
                        data = json.loads(msg.data)
                        if data.get("id") == mid:
                            if "error" in data:
                                raise RuntimeError(f"CDP error for {method}: {data['error']}")
                            return data.get("result", {})
                    # else: an event, ignore
                raise TimeoutError(f"no CDP response for {method}")

            async with session.ws_connect(ws_url) as ws:
                await cdp(ws, "Page.enable")
                nav = await cdp(ws, "Page.navigate", {"url": fixture_url})
                log(f"Page.navigate -> {nav}")

                # Wait until the fixture's sentinel is present in the DOM.
                loaded = False
                for _ in range(100):
                    try:
                        val = await cdp(
                            ws,
                            "Runtime.evaluate",
                            {
                                "expression": SENTINEL_EXPR,
                                "returnByValue": True,
                            },
                            timeout=5,
                        )
                        if val.get("result", {}).get("value") == SENTINEL:
                            loaded = True
                            break
                    except Exception:
                        pass  # execution context can transiently die mid-navigation
                    await asyncio.sleep(0.1)
                if not loaded:
                    log("WARN: sentinel never appeared; navigation may have failed")

                title = await cdp(
                    ws,
                    "Runtime.evaluate",
                    {"expression": "document.title", "returnByValue": True},
                )
                title_val = title.get("result", {}).get("value")

        log(f"fixture saw requests: {seen}")
        log(f"document.title = {title_val!r}")

        ok = True
        if title_val != TITLE:
            log(f"FAIL: title mismatch (expected {TITLE!r}, got {title_val!r})")
            ok = False
        if not seen:
            log("FAIL: fixture server never received a request")
            ok = False

        if ok:
            log(
                "SUCCESS: proxy launched Chrome, proxied CDP, loaded a real page, and read it back."
            )
            return 0
        log("FAILED: see above")
        return 1

    except Exception as exc:  # noqa: BLE001
        log(f"ERROR: {exc!r}")
        traceback.print_exc()
        return 2
    finally:
        if proc is not None and proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
