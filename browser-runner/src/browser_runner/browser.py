"""Launch and lifecycle management for the managed browser process."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import subprocess
from pathlib import Path

from .config import Config


def default_read_cmdline(pid: int) -> str | None:
    """Return ``/proc/<pid>/cmdline`` as a space-separated string, or None."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    return raw.replace(b"\0", b" ").decode(errors="replace")


class BrowserManager:
    """Starts the browser on demand and tracks it across daemon restarts.

    Liveness is decided by a PID file *validated against* ``/proc/<pid>/cmdline``
    so a recycled PID (or an unrelated process) is never mistaken for our browser.
    """

    def __init__(
        self,
        config: Config,
        logger: logging.Logger | None = None,
        *,
        read_cmdline=default_read_cmdline,
    ):
        self.config = config
        self.log = logger or logging.getLogger(__name__)
        self._read_cmdline = read_cmdline
        self._proc: subprocess.Popen | None = None
        self._internal_port: int | None = None

    @property
    def user_data_dir(self) -> Path:
        return Path(self.config.user_data_dir)

    @property
    def pidfile(self) -> Path:
        return self.user_data_dir / "browser-runner.pid"

    # -- command construction -------------------------------------------------
    def build_argv(self) -> list[str]:
        argv = [
            self.config.browser,
            "--remote-debugging-port=0",
            f"--user-data-dir={self.user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if self.config.headless:
            argv += ["--headless=new", "--disable-gpu", "--disable-dev-shm-usage"]
        if self.config.no_sandbox:
            argv.append("--no-sandbox")
        argv += list(self.config.browser_args)
        argv.append("about:blank")
        return argv

    # -- pid file / liveness --------------------------------------------------
    def read_pid(self) -> int | None:
        try:
            return int(self.pidfile.read_text().strip())
        except (OSError, ValueError):
            return None

    def write_pid(self, pid: int) -> None:
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        self.pidfile.write_text(str(pid))

    def remove_pid(self) -> None:
        try:
            self.pidfile.unlink()
        except OSError:
            pass

    def _remove_devtools_port_file(self) -> None:
        try:
            (self.user_data_dir / "DevToolsActivePort").unlink()
        except OSError:
            pass

    def cmdline_matches(self, cmdline: str) -> bool:
        """True iff *cmdline* looks like the browser we manage."""
        return "--remote-debugging-port" in cmdline and str(self.user_data_dir) in cmdline

    def is_alive(self) -> bool:
        pid = self.read_pid()
        if pid is None:
            return False
        cmdline = self._read_cmdline(pid)
        if cmdline is None:
            return False
        return self.cmdline_matches(cmdline)

    # -- DevTools port discovery ---------------------------------------------
    def read_devtools_port(self) -> int | None:
        try:
            first = (self.user_data_dir / "DevToolsActivePort").read_text().strip().splitlines()[0]
            return int(first)
        except (OSError, IndexError, ValueError):
            return None

    @property
    def internal_port(self) -> int | None:
        if self._internal_port is None:
            self._internal_port = self.read_devtools_port()
        return self._internal_port

    async def wait_for_devtools_port(self, timeout: float) -> int:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            port = self.read_devtools_port()
            if port is not None:
                self._internal_port = port
                return port
            if self._proc is not None and self._proc.poll() is not None:
                raise RuntimeError(f"browser exited early (code {self._proc.returncode})")
            await asyncio.sleep(0.1)
        raise TimeoutError(f"DevToolsActivePort did not appear within {timeout}s")

    # -- lifecycle ------------------------------------------------------------
    async def start(self) -> int:
        """Ensure a browser is running; return its internal debug port."""
        if self.is_alive():
            pid = self.read_pid()
            port = self.read_devtools_port()
            if port is not None:
                self._internal_port = port
                self.log.info("adopting existing browser pid=%s port=%s", pid, port)
                return port

        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        # A previous run may have left a DevToolsActivePort file behind. Remove it
        # (and any cached port) so we never read the OLD browser's port and mistake
        # it for the new one's — Chrome picks a fresh port because of :0.
        self._remove_devtools_port_file()
        self._internal_port = None
        argv = self.build_argv()
        self.log.info("launching browser: %s", " ".join(argv))
        errf = open(self.user_data_dir / "browser-runner-browser.log", "wb")
        try:
            self._proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=errf)
        finally:
            errf.close()
        self.write_pid(self._proc.pid)

        port = await self.wait_for_devtools_port(self.config.startup_timeout)
        self.log.info("browser ready pid=%s internal_port=%s", self._proc.pid, port)
        return port

    def stop(self) -> None:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        else:
            pid = self.read_pid()
            if pid is not None:
                try:
                    os.kill(pid, signal.SIGTERM)
                    self.log.info("sent SIGTERM to pid=%s", pid)
                except OSError:
                    pass
        self._proc = None
        self._internal_port = None
        self.remove_pid()
