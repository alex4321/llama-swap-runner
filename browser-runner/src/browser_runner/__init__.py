"""browser-runner: an on-demand Chrome DevTools Protocol proxy.

Owns a port, launches a browser when a client connects, and forwards CDP
traffic (HTTP ``/json/*`` and ``/devtools/*`` WebSockets) to it.
"""

__version__ = "0.1.0"
