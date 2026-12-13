# browser-runner — Implementation Plan & Design Record

> **Status:** implemented. This document records the design, the decisions, and
> the task breakdown that were agreed before building. It doubles as the
> architecture reference.

**Goal:** an on-demand Chrome DevTools Protocol (CDP) proxy that removes the
"is a debuggable browser already running?" dependency from browser pipelines.

**Architecture:** a small daemon owns one port (default `9222`). When a CDP
client connects, it ensures a Chrome is running — launching one with a dedicated
profile if needed — and forwards both the HTTP `/json/*` discovery endpoints and
the `/devtools/*` WebSockets to it. An idle monitor tears the browser down once
no client has been active for a while; the next request brings it back.

**Tech stack:** Python 3.11+ (developed on 3.14), aiohttp (HTTP + WebSocket
server/client), uv (venv + deps), pytest + pytest-asyncio (tests), ruff (lint).

---

## Why a proxy instead of "just keep Chrome running"

The pipeline should *get* a browser, not require one. A persistent always-on
Chrome is another service to babysit and wastes RAM when idle. Owning the port
and spawning on demand means:

- Nothing to pre-check — point tooling at `http://127.0.0.1:9222` and it works.
- Chrome only runs while something is actually using it (idle timeout).
- One universal entry point for Hermes **and** any raw CDP client.

The trade-off: something small (this daemon) must be running to catch the
connection. That is a lightweight listener, not "keep a browser alive forever."

## Key design decisions

| Area | Decision | Rationale |
|---|---|---|
| Port ownership | Daemon owns the public port; Chrome gets an **ephemeral** internal port (`--remote-debugging-port=0`) | No port conflicts; real port discovered from `<profile>/DevToolsActivePort` |
| URL rewriting | `webSocketDebuggerUrl` in `/json/*` responses is repointed to the proxy | Otherwise clients bypass the proxy and hit Chrome's random internal port, breaking lifecycle management |
| Liveness | PID file **validated against `/proc/<pid>/cmdline`** | A recycled PID or unrelated process is never mistaken for our browser |
| Concurrent starts | Single-flight via `asyncio.Lock` | N simultaneous clients spawn exactly one Chrome (profile-lock safe) |
| Profile | Dedicated `--user-data-dir` (default `~/.local/share/browser-runner/profile`) | Never collides with the user's real Chrome profile |
| Idle teardown | Stop Chrome after `idle_timeout` of no activity; relaunch on demand | Frees RAM; `0` disables |
| Config | CLI > env (`BROWSER_RUNNER_*`) > TOML > defaults | Scriptable + persistent + editable |
| JSON handling | Detect JSON by content, present as `application/json` | Chrome may serve `/json/*` as `text/plain`, which breaks clients' `.json()` |

## Layout

```
src/browser_runner/
  config.py     # Config dataclass + layering (defaults<TOML<env<CLI)
  browser.py    # BrowserManager: launch, PID/liveness, DevToolsActivePort, stop
  proxy.py      # pure helpers: rewrite_netloc / rewrite_cdp_urls
  server.py     # BrowserRunner: aiohttp listener, single-flight, idle monitor, relay
  cli.py        # argparse: run | status | stop
packaging/browser-runner.service   # systemd --user unit template
scripts/spike.py                   # Phase-0 validation (throwaway, kept for reference)
tests/                             # unit + integration
```

## Request flow

1. Client dials `http://host:port/json/list` (or a `/devtools/*` WebSocket).
2. `BrowserRunner.ensure_ready()` touches activity, checks liveness; if the
   browser is down it takes the launch lock and starts Chrome, then reads the
   internal debug port.
3. **HTTP:** the request is forwarded to `http://127.0.0.1:<internal><path>`;
   JSON bodies get their `webSocketDebuggerUrl`s rewritten to the proxy and are
   served as `application/json`.
4. **WebSocket:** the proxy accepts the client connection, opens a matching
   connection to Chrome, and pumps frames both ways until either side closes.
5. Idle monitor: when no WebSocket is open and no request has arrived for
   `idle_timeout`, Chrome is stopped.

## Task breakdown (as executed)

1. **Phase 0 — spike.** Throwaway script proving on this machine: on-demand
   launch → `DevToolsActivePort` discovery → proxy `/json/*` with URL rewrite →
   relay a CDP WebSocket → load a real page and read it back. *Result: success;
   surfaced two real bugs (charset-in-Content-Type, JSON-as-text/plain).*
2. **Skeleton.** `pyproject.toml`, `.gitignore`, `Makefile`, `README`, venv via uv.
3. **Core modules** (config → proxy → browser → server → cli), each backed by tests.
4. **Tests.** Unit (config precedence, argv construction, PID/liveness, URL
   rewrite, forwarding, single-flight, idle) + one real-browser integration test.
5. **Packaging.** systemd `--user` unit template + `make install-service`.

## Test strategy

- **Unit (fast, no browser):** config precedence/coercion; `build_argv`;
  `cmdline_matches` incl. the recycled-PID guard; `DevToolsActivePort` parsing;
  `rewrite_netloc`/`rewrite_cdp_urls`; HTTP forwarding + rewrite against a fake
  CDP server; WebSocket relay round-trip; single-flight launch; idle teardown.
- **Integration (`-m integration`, needs a real browser):** the hero test —
  launch Chrome through the proxy, `Page.navigate` to a local fixture page, wait
  for load, `Runtime.evaluate` the title/sentinel, assert they match. Proves the
  whole chain end-to-end. Auto-skipped if no browser is installed.
- **Not tested:** Chrome internals, GPU/rendering, anything off-localhost.

## Usage

```bash
make install                 # uv venv + editable install with dev extras
make run                     # foreground proxy on :9222
make test                    # unit tests
make test-integration        # real-browser end-to-end
make install-service         # systemd --user autostart
```

Any CDP client then targets `http://127.0.0.1:9222`.

## Risks / follow-ups

- **WebSocket relay fidelity** is the most delicate path (large frames, close
  handling). Validated by the spike + integration test; keep an eye on it if a
  client misbehaves.
- **`--no-sandbox`** defaults to on for reliability in restricted environments;
  flip with `--sandbox` / `no_sandbox=false` if you prefer the sandbox.
- **Headed by default** so the user can intervene manually. Headed under systemd
  needs the desktop display env (systemd doesn't set it), and on Wayland a
  detached service often can't reach the compositor — so for headed, launching
  from the desktop session (or XDG autostart) is more reliable. Use `--headless`
  for unattended/background runs.
- Possible future add: `--open <url>` convenience, metrics, or a `restart` command.
