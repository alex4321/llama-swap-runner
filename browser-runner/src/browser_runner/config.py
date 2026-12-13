"""Configuration for browser-runner.

Precedence (lowest to highest): built-in defaults < TOML file < environment
variables < CLI flags. Environment variables use the ``BROWSER_RUNNER_`` prefix.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ENV_PREFIX = "BROWSER_RUNNER_"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9222
DEFAULT_BROWSER = "google-chrome"
DEFAULT_IDLE_TIMEOUT = 300.0
DEFAULT_STARTUP_TIMEOUT = 30.0
DEFAULT_LOG_LEVEL = "INFO"
# Headed by default so the user can watch and manually intervene in
# partially-automated sessions (logins, captchas, consent walls).
# Pass --headless (or set headless = false) for unattended runs.
DEFAULT_HEADLESS = False

#: Config fields, in a stable order.
FIELD_NAMES: tuple[str, ...] = (
    "host",
    "port",
    "browser",
    "browser_args",
    "user_data_dir",
    "idle_timeout",
    "startup_timeout",
    "headless",
    "no_sandbox",
    "log_level",
)


def default_user_data_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "browser-runner" / "profile"


def default_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "browser-runner" / "config.toml"


@dataclass(frozen=True)
class Config:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    browser: str = DEFAULT_BROWSER
    browser_args: tuple[str, ...] = ()
    user_data_dir: Path = field(default_factory=default_user_data_dir)
    idle_timeout: float = DEFAULT_IDLE_TIMEOUT  # seconds; <= 0 disables
    startup_timeout: float = DEFAULT_STARTUP_TIMEOUT
    headless: bool = DEFAULT_HEADLESS
    no_sandbox: bool = True
    log_level: str = DEFAULT_LOG_LEVEL


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _coerce(name: str, value: Any) -> Any:
    """Convert a raw TOML/env/CLI value into the type Config expects."""
    if name == "browser_args":
        if isinstance(value, str):
            return tuple(value.split())
        return tuple(value)
    if name == "port":
        return int(value)
    if name in ("idle_timeout", "startup_timeout"):
        return float(value)
    if name in ("headless", "no_sandbox"):
        return _coerce_bool(value)
    if name == "user_data_dir":
        return Path(value)
    return value


def _defaults() -> dict[str, Any]:
    return {
        "host": DEFAULT_HOST,
        "port": DEFAULT_PORT,
        "browser": DEFAULT_BROWSER,
        "browser_args": (),
        "user_data_dir": default_user_data_dir(),
        "idle_timeout": DEFAULT_IDLE_TIMEOUT,
        "startup_timeout": DEFAULT_STARTUP_TIMEOUT,
        "headless": DEFAULT_HEADLESS,
        "no_sandbox": True,
        "log_level": DEFAULT_LOG_LEVEL,
    }


def load_config(
    cli: Any = None,
    env: dict[str, str] | None = None,
    config_path: str | Path | None = None,
) -> Config:
    """Build a Config by layering TOML < environment < CLI over the defaults."""
    env = os.environ if env is None else env
    values = _defaults()

    # 1. TOML file (explicit path, --config, or the XDG default if present).
    toml_path: Path | None = None
    if config_path is not None:
        toml_path = Path(config_path)
    elif cli is not None and getattr(cli, "config", None):
        toml_path = Path(cli.config)
    else:
        candidate = default_config_path()
        if candidate.exists():
            toml_path = candidate
    if toml_path is not None and toml_path.exists():
        try:
            data = tomllib.loads(toml_path.read_text())
        except (tomllib.TOMLDecodeError, OSError):
            data = {}
        section = data.get("browser_runner", data)
        for key, value in section.items():
            if key in values:
                values[key] = _coerce(key, value)

    # 2. Environment variables.
    for name in FIELD_NAMES:
        env_key = ENV_PREFIX + name.upper()
        if env_key in env:
            values[name] = _coerce(name, env[env_key])

    # 3. CLI flags (highest precedence).
    if cli is not None:
        for name in FIELD_NAMES:
            value = getattr(cli, name, None)
            if value is not None:
                values[name] = _coerce(name, value)

    return Config(**values)
