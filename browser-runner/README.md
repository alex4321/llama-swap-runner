# browser-runner

On-demand **Chrome DevTools Protocol (CDP)** proxy.

It owns a single port (default `9222`). When a CDP client connects, browser-runner
makes sure a browser is running — launching one with a dedicated profile if needed —
and forwards both the HTTP `/json/*` discovery endpoints and the `/devtools/*`
WebSockets to it. Clients never manage the browser lifecycle themselves.

> **Status:** implemented and tested (unit + real-browser integration tests).
> Design record: `docs/plans/2026-12-13-browser-runner.md`.
>
> **The browser is headed by default** so you can watch and manually intervene
> in partially-automated sessions; pass `--headless` for unattended runs.

## Why

Browser automation pipelines usually assume "a debuggable browser is already up on
:9222." If it isn't, everything fails and a human has to intervene. browser-runner
removes that dependency: point your tooling at `http://127.0.0.1:9222` and the
browser appears on first use, is torn down when idle, and comes back on the next
request — with no manual state-checking.

## Quick start

```bash
make install     # creates .venv (uv) and installs the package + dev tools
make run         # run the proxy in the foreground on :9222
make test        # unit tests (no browser required)
make test-integration   # end-to-end tests that launch a real browser
make smoke       # quick live check against a real browser (scripts/smoke.sh)
```

Then, from any CDP client:

```bash
curl http://127.0.0.1:9222/json/version
```

## CLI

`browser-runner [options] [command]` where the command is `run` (default),
`status`, or `stop`. Options may appear **before or after** the command:

```bash
browser-runner run --port 9222        # headed by default (visible window)
browser-runner --port 9222 run
browser-runner run --headless         # opt out: run without a window
browser-runner status
browser-runner stop
```

Extra browser flags are repeatable; because flag values start with `-`, use the
`--browser-arg=FLAG` (equals) form:

```bash
browser-runner run --browser-arg=--lang=en --browser-arg=--window-size=1280,720
```

Run as a service (systemd `--user`). Headed (the default) needs a display
environment systemd won't set for you; for unattended runs prefer `--headless`
(see the unit file for details):

```bash
make install-service
```

## Layout

```
src/browser_runner/
  cli.py       # argparse entry point: run | status | stop
  config.py    # CLI + env + TOML configuration
  browser.py   # launch / liveness / DevToolsActivePort discovery
  proxy.py     # HTTP forwarding + webSocketDebuggerUrl rewrite + WS relay
  server.py    # asyncio listener, single-flight launch, idle timeout
packaging/     # systemd --user unit template
scripts/       # spike.py (Phase-0 validation), smoke.sh (live e2e check)
tests/         # unit + integration tests
```

## Configuration

Precedence: **CLI flag > environment variable > TOML file > default.**

Environment variables are prefixed `BROWSER_RUNNER_` (e.g. `BROWSER_RUNNER_PORT`).

See `browser-runner run --help` for the full flag list.
