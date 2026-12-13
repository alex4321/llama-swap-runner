"""End-to-end test: launch a real Chrome through browser-runner, open a real
page, and read the page content back out over the proxy.

This is the hero test — it proves the whole value proposition in one assertion:
on-demand launch -> HTTP+WS proxying -> real navigation -> content retrievable.

Marked ``integration`` (needs a real browser); excluded from the default run.
"""

from __future__ import annotations

import asyncio
import json
import shutil

import pytest
from aiohttp import ClientSession, WSMsgType, web

from browser_runner.config import Config
from browser_runner.server import BrowserRunner

pytestmark = pytest.mark.integration

TITLE = "browser-runner integration page"
SENTINEL = "integration sentinel"
SENTINEL_EXPR = "document.getElementById('sentinel')?.textContent || null"


def _browser_available(browser: str) -> bool:
    return shutil.which(browser) is not None


@pytest.mark.skipif(not _browser_available("google-chrome"), reason="google-chrome not installed")
async def test_open_page_and_read_it_back(tmp_path):
    # 1. The "resource": a local fixture page (deterministic, offline).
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

    # 2. browser-runner: temp profile, ephemeral port, idle disabled.
    cfg = Config(
        port=0,
        user_data_dir=tmp_path / "profile",
        idle_timeout=0,
        startup_timeout=30,
        headless=True,
    )
    runner = BrowserRunner(cfg)
    bound = await runner.start()
    try:
        # 3. Drive a real page load through the proxy.
        async with ClientSession() as session:
            async with session.get(f"http://127.0.0.1:{bound}/json/list") as r:
                targets = await r.json()
            page = next(t for t in targets if t.get("type") == "page")
            ws_url = page["webSocketDebuggerUrl"]
            # Rewritten to point at the proxy, not Chrome's internal port.
            assert f":{bound}" in ws_url

            async with session.ws_connect(ws_url) as ws:
                mid = 0

                async def cdp(method: str, params: dict | None = None, timeout: float = 15.0):
                    nonlocal mid
                    mid += 1
                    my_id = mid
                    await ws.send_json({"id": my_id, "method": method, "params": params or {}})
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + timeout
                    while loop.time() < deadline:
                        msg = await ws.receive(timeout=max(0.1, deadline - loop.time()))
                        if msg.type == WSMsgType.TEXT:
                            data = json.loads(msg.data)
                            if data.get("id") == my_id:
                                if "error" in data:
                                    raise RuntimeError(f"CDP error: {data['error']}")
                                return data.get("result", {})
                    raise TimeoutError(f"no CDP response for {method}")

                await cdp("Page.enable")
                await cdp("Page.navigate", {"url": fixture_url})

                # Poll until the fixture's sentinel is present in the DOM.
                loaded = False
                for _ in range(100):
                    try:
                        val = await cdp(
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
                assert loaded, "fixture page never loaded through the proxy"

                title = await cdp(
                    "Runtime.evaluate",
                    {"expression": "document.title", "returnByValue": True},
                )
                title_val = title.get("result", {}).get("value")

        # 4. The page was really fetched, and we read it back correctly.
        assert "/" in seen, f"fixture server never served the page (saw {seen})"
        assert title_val == TITLE
    finally:
        await runner.stop()


@pytest.mark.skipif(not _browser_available("google-chrome"), reason="google-chrome not installed")
async def test_stale_devtools_port_does_not_break_relaunch(tmp_path):
    # Regression: a previous run left a DevToolsActivePort file behind pointing at
    # a dead port. A fresh launch must NOT read that stale port — it has to discard
    # it and wait for the new browser to write its own.
    profile = tmp_path / "profile"
    profile.mkdir(parents=True)
    (profile / "DevToolsActivePort").write_text("9\n/devtools/browser/stale")

    cfg = Config(
        port=0,
        user_data_dir=profile,
        idle_timeout=0,
        startup_timeout=30,
        headless=True,
    )
    runner = BrowserRunner(cfg)
    bound = await runner.start()
    try:
        async with ClientSession() as session:
            async with session.get(f"http://127.0.0.1:{bound}/json/version") as r:
                assert r.status == 200
                data = await r.json()
        # The port we reached must be the live browser's, rewritten to the proxy.
        assert f":{bound}" in data["webSocketDebuggerUrl"]
    finally:
        await runner.stop()
