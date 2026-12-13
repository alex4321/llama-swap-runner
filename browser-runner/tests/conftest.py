"""Shared pytest fixtures and in-memory fakes.

``FakeCDP`` impersonates a Chrome DevTools endpoint (HTTP discovery + a
WebSocket that echoes CDP commands) so the proxy/server can be tested without
launching a real browser. ``FakeBrowserManager`` is a drop-in stand-in for
``BrowserManager`` that points at a ``FakeCDP``.
"""

from __future__ import annotations

import json

import pytest
from aiohttp import WSMsgType, web

from browser_runner.config import Config
from browser_runner.server import BrowserRunner


class FakeCDP:
    """A minimal fake Chrome DevTools endpoint."""

    def __init__(self) -> None:
        self.port: int | None = None
        self._runner: web.AppRunner | None = None
        self.app = web.Application()
        self.app.router.add_get("/json/version", self._version)
        self.app.router.add_get("/json/list", self._list)
        self.app.router.add_route("*", "/devtools/{tail:.*}", self._devtools)

    async def start(self) -> int:
        self._runner = web.AppRunner(self.app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _version(self, request: web.Request) -> web.Response:
        return web.json_response(
            {
                "Browser": "Chrome/Fake",
                "protocolVersion": "1.3",
                "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/devtools/browser/FAKEBROWSER",
            }
        )

    async def _list(self, request: web.Request) -> web.Response:
        return web.json_response(
            [
                {
                    "type": "page",
                    "id": "FAKEPAGE",
                    "url": "about:blank",
                    "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/devtools/page/FAKEPAGE",
                }
            ]
        )

    async def _devtools(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                except json.JSONDecodeError:
                    continue
                if "id" in data:
                    await ws.send_json({"id": data["id"], "result": {"echo": data.get("method")}})
            elif msg.type in (
                WSMsgType.CLOSE,
                WSMsgType.CLOSING,
                WSMsgType.CLOSED,
                WSMsgType.ERROR,
            ):
                break
        return ws


class FakeBrowserManager:
    """Drop-in stand-in for BrowserManager backed by a FakeCDP port."""

    def __init__(self, port: int) -> None:
        self._port = port
        self._alive = True
        self.start_called = 0
        self.stop_called = 0

    def is_alive(self) -> bool:
        return self._alive

    @property
    def internal_port(self) -> int | None:
        return self._port

    async def start(self) -> int:
        self.start_called += 1
        self._alive = True
        return self._port

    def stop(self) -> None:
        self.stop_called += 1
        self._alive = False

    def read_pid(self) -> int | None:
        return 424242

    def read_devtools_port(self) -> int | None:
        return self._port


@pytest.fixture
async def fake_cdp():
    fake = FakeCDP()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def fake_runner(fake_cdp, tmp_path):
    """A running BrowserRunner wired to a FakeCDP (no real browser)."""
    cfg = Config(
        port=0,
        user_data_dir=tmp_path / "profile",
        idle_timeout=0,
        startup_timeout=5,
    )
    fbm = FakeBrowserManager(fake_cdp.port)
    runner = BrowserRunner(cfg, browser_manager=fbm)
    bound = await runner.start()
    try:
        yield runner, bound, fbm
    finally:
        await runner.stop()


@pytest.fixture
async def idle_runner(fake_cdp, tmp_path):
    """Like fake_runner but with a short idle timeout, to exercise teardown."""
    cfg = Config(
        port=0,
        user_data_dir=tmp_path / "profile",
        idle_timeout=0.4,
        startup_timeout=5,
    )
    fbm = FakeBrowserManager(fake_cdp.port)
    runner = BrowserRunner(cfg, browser_manager=fbm)
    bound = await runner.start()
    try:
        yield runner, bound, fbm
    finally:
        await runner.stop()
