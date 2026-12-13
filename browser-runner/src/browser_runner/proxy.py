"""Pure helpers for rewriting CDP discovery payloads.

Chrome's ``/json/version`` and ``/json/list`` responses embed
``webSocketDebuggerUrl`` values that point at the browser's *internal* debug
port. When a client talks to browser-runner instead of Chrome directly, those
URLs must be repointed at the proxy or the client would bypass it. Everything
here is a stateless function so it can be unit-tested without a browser.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

#: JSON keys whose string values are WebSocket URLs we need to repoint.
#: Only ``webSocketDebuggerUrl`` — ``devtoolsFrontendUrl`` is a ``devtools://``
#: URL whose "netloc" is the literal ``devtools`` and must not be rewritten.
WS_URL_KEYS: frozenset[str] = frozenset({"webSocketDebuggerUrl"})


def rewrite_netloc(url: str, host: str, port: int) -> str:
    """Replace the ``host:port`` of *url* while preserving scheme and path."""
    parts = urlsplit(url)
    return urlunsplit(parts._replace(netloc=f"{host}:{port}"))


def rewrite_cdp_urls(obj: Any, host: str, port: int) -> Any:
    """Recursively rewrite WebSocket URLs inside a decoded CDP JSON payload.

    Non-string, non-container values pass through untouched, so the function is
    safe to apply to arbitrary JSON.
    """
    if isinstance(obj, dict):
        return {
            key: (
                rewrite_netloc(value, host, port)
                if key in WS_URL_KEYS and isinstance(value, str)
                else rewrite_cdp_urls(value, host, port)
            )
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [rewrite_cdp_urls(item, host, port) for item in obj]
    return obj
