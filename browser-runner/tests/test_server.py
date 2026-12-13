import asyncio
import json

from aiohttp import ClientSession


async def test_json_version_forwarded_and_rewritten(fake_runner):
    runner, bound, fbm = fake_runner
    async with ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{bound}/json/version") as r:
            assert r.status == 200
            assert "application/json" in r.headers.get("Content-Type", "")
            data = await r.json()
    # The WS URL must point at the proxy (bound), never the fake's internal port.
    assert f":{bound}" in data["webSocketDebuggerUrl"]


async def test_json_list_forwarded_and_rewritten(fake_runner):
    runner, bound, fbm = fake_runner
    async with ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{bound}/json/list") as r:
            targets = await r.json()
    assert len(targets) == 1
    assert f":{bound}" in targets[0]["webSocketDebuggerUrl"]


async def test_ws_relay_round_trip(fake_runner):
    runner, bound, fbm = fake_runner
    async with ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{bound}/json/list") as r:
            targets = await r.json()
        ws_url = targets[0]["webSocketDebuggerUrl"]
        async with session.ws_connect(ws_url) as ws:
            await ws.send_json({"id": 7, "method": "Test.ping"})
            msg = await ws.receive(timeout=5)
            data = json.loads(msg.data)
    assert data["id"] == 7
    assert data["result"]["echo"] == "Test.ping"


async def test_single_flight_launch(fake_runner):
    runner, bound, fbm = fake_runner
    fbm._alive = False
    fbm.start_called = 0
    # Many concurrent readiness checks must spawn the browser exactly once.
    await asyncio.gather(*(runner.ensure_ready() for _ in range(5)))
    assert fbm.start_called == 1


async def test_idle_timeout_stops_browser(idle_runner):
    runner, bound, fbm = idle_runner
    async with ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{bound}/json/version") as r:
            assert r.status == 200
    assert fbm._alive is True
    # No further activity: the idle monitor should stop the browser.
    await asyncio.sleep(1.0)
    assert fbm._alive is False
    assert fbm.stop_called >= 1
