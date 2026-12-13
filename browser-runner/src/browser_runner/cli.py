"""Command-line interface for browser-runner."""

from __future__ import annotations

import argparse
import logging

from . import __version__
from .browser import BrowserManager
from .config import load_config
from .server import BrowserRunner


def _add_config_options(p: argparse.ArgumentParser) -> None:
    """Attach every configuration option to the parser.

    The command (run/status/stop) is a plain positional argument rather than a
    subparser, so flags work whether they appear before or after it
    (``browser-runner --port 9 run`` and ``browser-runner run --port 9``).
    """
    p.add_argument("--host", help="listen address (default 127.0.0.1)")
    p.add_argument("--port", type=int, help="listen port (default 9222)")
    p.add_argument("--browser", help="browser executable (default google-chrome)")
    p.add_argument(
        "--browser-arg",
        action="append",
        dest="browser_args",
        default=None,
        help="extra browser flag (repeatable; use --browser-arg=FLAG for flags starting with -)",
    )
    p.add_argument("--user-data-dir", help="profile directory")
    p.add_argument(
        "--idle-timeout",
        type=float,
        help="seconds idle before the browser is stopped (0 = never)",
    )
    p.add_argument("--startup-timeout", type=float, help="seconds to wait for browser launch")
    headless = p.add_mutually_exclusive_group()
    headless.add_argument(
        "--headless",
        dest="headless",
        action="store_true",
        default=None,
        help="run the browser headless",
    )
    headless.add_argument(
        "--headed",
        dest="headless",
        action="store_false",
        default=None,
        help="run the browser with a visible window (default)",
    )
    sandbox = p.add_mutually_exclusive_group()
    sandbox.add_argument(
        "--no-sandbox",
        dest="no_sandbox",
        action="store_true",
        default=None,
        help="pass --no-sandbox to the browser (default, for restricted environments)",
    )
    sandbox.add_argument(
        "--sandbox",
        dest="no_sandbox",
        action="store_false",
        default=None,
        help="keep the browser sandbox enabled",
    )
    p.add_argument("--config", help="path to a TOML config file")
    p.add_argument("--log-level", help="logging level (default INFO)")
    p.add_argument("--verbose", "-v", action="store_true", help="enable debug logging")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="browser-runner",
        description="On-demand Chrome DevTools Protocol proxy.",
    )
    parser.add_argument("--version", action="version", version=f"browser-runner {__version__}")
    _add_config_options(parser)

    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["run", "status", "stop"],
        help=(
            "run: run the proxy (default); status: show the managed browser's "
            "status; stop: stop the managed browser"
        ),
    )
    return parser


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config(cli=args)
    _setup_logging("DEBUG" if args.verbose else config.log_level)

    command = args.command or "run"

    if command == "run":
        BrowserRunner(config).run()
        return 0

    if command == "status":
        manager = BrowserManager(config)
        if manager.is_alive():
            pid = manager.read_pid()
            port = manager.read_devtools_port()
            print(f"browser-runner: browser running (pid={pid}, debug port={port})")
            print(f"proxy endpoint: http://{config.host}:{config.port}")
        else:
            print("browser-runner: no managed browser running")
        return 0

    if command == "stop":
        manager = BrowserManager(config)
        if manager.is_alive():
            manager.stop()
            print("browser-runner: stopped browser")
        else:
            print("browser-runner: no browser to stop")
        return 0

    return 0
