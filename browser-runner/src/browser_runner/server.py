"""The aiohttp listener: CDP proxying + browser lifecycle orchestration."""

from __future__ import annotations

import asyncio
import json
import logging
import signal

from aiohttp import ClientSession, WSMsgType, web

from .browser import BrowserManager
from .config import Config
from .proxy import rewrite_cdp_urls


class BrowserRunner:
    """Owns the public listener, the browser lifecycle, and CDP forwarding.

    Flow: a client dials ``host:port``; :meth:`ensure_ready` makes sure a browser
    is up (single-flight, so N concurrent clients spawn exactly one) and returns
    its internal debug port; the request is then forwarded (HTTP) or relayed
    (WebSocket). An idle monitor stops the browser once no client has been active
    for ``config.idle_timeout`` seconds.
    """

    def __init__(
        self,
        config: Config,
        browser_manager: BrowserManager | None = None,
    ):
        self.config = config
        self.log = logging.getLogger(f"{__name__}.runner")
        self.bm = (
            browser_manager if browser_manager is not None else BrowserManager(config, self.log)
        )
        self._launch_lock = asyncio.Lock()
        self._last_activity = 0.0
        self._active_ws = 0
        self._idle_task: asyncio.Task | None = None
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self.bound_port: int | None = None

    # -- lifecycle ------------------------------------------------------------
    def _touch(self) -> None:
        self._last_activity = asyncio.get_running_loop().time()

    async def ensure_ready(self) -> int:
        """Ensure the browser is running and return its internal debug port."""
        self._touch()
        port = self.bm.internal_port
        if self.bm.is_alive() and port is not None:
            return port
        async with self._launch_lock:
            if not self.bm.is_alive():
                await self.bm.start()
            port = self.bm.internal_port
            if port is None:
                raise RuntimeError("browser is running but exposes no debug port")
            return port

    def ws_opened(self) -> None:
        self._active_ws += 1
        self._touch()

    def ws_closed(self) -> None:
        self._active_ws = max(0, self._active_ws - 1)
        self._touch()

    async def _idle_loop(self) -> None:
        timeout = self.config.idle_timeout
        if timeout <= 0:
            return
        interval = min(5.0, max(0.1, timeout / 4))
        while True:
            await asyncio.sleep(interval)
            try:
                now = asyncio.get_running_loop().time()
                if (
                    self._active_ws == 0
                    and self.bm.is_alive()
                    and (now - self._last_activity) >= timeout
                ):
                    self.log.info("idle for %.0fs; stopping browser", timeout)
                    await asyncio.to_thread(self.bm.stop)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.log.warning("idle loop error: %r", exc)

    # -- app / handlers -------------------------------------------------------
    def build_app(self) -> web.Application:
        app = web.Application()
        app.router.add_route("*", "/json/{tail:.*}", self._handle_json)
        app.router.add_route("*", "/devtools/{tail:.*}", self._handle_devtools)
        return app

    async def _handle_json(self, request: web.Request) -> web.Response:
        port = await self.ensure_ready()
        target = f"http://127.0.0.1:{port}{request.path_qs}"
        async with ClientSession() as session:
            async with session.get(target) as upstream:
                body = await upstream.read()
                ctype = upstream.headers.get("Content-Type") or "application/octet-stream"
                # Detect JSON by content: Chrome may serve /json/* as text/plain,
                # and we must both rewrite it and present it as application/json.
                if body.lstrip()[:1] in (b"{", b"["):
                    try:
                        data = rewrite_cdp_urls(
                            json.loads(body),
                            request.url.host,
                            request.url.port or self.bound_port or self.config.port,
                        )
                        body = json.dumps(data).encode()
                        ctype = "application/json"
                    except (json.JSONDecodeError, TypeError, ValueError):
                        pass
                return web.Response(
                    body=body, status=upstream.status, headers={"Content-Type": ctype}
                )

    async def _handle_devtools(self, request: web.Request) -> web.Response:
        port = await self.ensure_ready()
        ws_server = web.WebSocketResponse()
        await ws_server.prepare(request)
        self.ws_opened()
        target = f"ws://127.0.0.1:{port}{request.path_qs}"
        try:
            async with ClientSession() as session:
                async with session.ws_connect(target) as ws_client:

                    async def pump(src, dst) -> None:
                        try:
                            async for msg in src:
                                if msg.type == WSMsgType.BINARY:
                                    await dst.send_bytes(msg.data)
                                elif msg.type == WSMsgType.TEXT:
                                    await dst.send_str(msg.data)
                                    self._touch()
                                elif msg.type in (
                                    WSMsgType.CLOSE,
                                    WSMsgType.CLOSING,
                                    WSMsgType.CLOSED,
                                    WSMsgType.ERROR,
                                ):
                                    break
                        except Exception:  # noqa: BLE001
                            pass

                    t1 = asyncio.create_task(pump(ws_server, ws_client))
                    t2 = asyncio.create_task(pump(ws_client, ws_server))
                    await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
                    for task in (t1, t2):
                        if not task.done():
                            task.cancel()
        finally:
            self.ws_closed()
        return ws_server

    # -- run ------------------------------------------------------------------
    async def start(self) -> int:
        """Bind the listener and start the idle monitor. Returns the bound port."""
        self._last_activity = asyncio.get_running_loop().time()
        app = self.build_app()
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.config.host, self.config.port)
        await self._site.start()
        self.bound_port = self._site._server.sockets[0].getsockname()[1]
        self.log.info("listening on http://%s:%s", self.config.host, self.bound_port)
        self._idle_task = asyncio.create_task(self._idle_loop())
        return self.bound_port

    async def stop(self) -> None:
        if self._idle_task is not None:
            self._idle_task.cancel()
            try:
                await self._idle_task
            except asyncio.CancelledError:
                pass
            self._idle_task = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._site = None
        await asyncio.to_thread(self.bm.stop)

    def run(self) -> None:
        """Blocking entry point used by the CLI (foreground, signal-driven)."""

        async def _main() -> None:
            await self.start()
            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop_event.set)
                except NotImplementedError:
                    pass
            await stop_event.wait()
            await self.stop()

        asyncio.run(_main())
