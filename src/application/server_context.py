"""Server context manager for proxy + PicoLimbo subprocess lifecycle."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from src.infrastructure.connection_monitor import ProcessLogMonitor
    from src.infrastructure.log_stream import ProcessLogReader
    from src.proxy.base import ProxyManager

__all__ = ["ServerContext"]


class ServerContext:
    """Context manager for proxy + PicoLimbo subprocess lifecycle.

    Parameters
    ----------
    proxy : ProxyManager | None
        The proxy manager instance (may be ``None`` for direct mode).
    proxy_proc : subprocess.Popen | None
        The running proxy process (may be ``None`` for direct mode).
    pico_limbo_proc : subprocess.Popen | None
        The running PicoLimbo subprocess.
    cleanup_fn : Callable[[], None] | None
        Optional cleanup callback invoked on stop.
    """

    def __init__(
        self,
        proxy: "ProxyManager | None",
        proxy_proc: subprocess.Popen[str] | None,
        pico_limbo_proc: subprocess.Popen[str] | None,
        cleanup_fn: Callable[[], None] | None = None,
        connection_monitor: "ProcessLogMonitor | None" = None,
        log_readers: list["ProcessLogReader"] | None = None,
    ) -> None:
        self.proxy = proxy
        self.proxy_proc = proxy_proc
        self.pico_limbo_proc = pico_limbo_proc
        self._cleanup_fn = cleanup_fn
        self.connection_monitor = connection_monitor
        self.log_readers = log_readers or []

    def stop(self) -> None:
        """Stop proxy and PicoLimbo subprocess, run cleanup callback."""
        try:
            if self._cleanup_fn is not None:
                self._cleanup_fn()
        finally:
            if self.connection_monitor is not None:
                self.connection_monitor.stop()
            for reader in self.log_readers:
                reader.stop()

    def __enter__(self) -> "ServerContext":
        return self

    def __exit__(self, *args: object) -> None:
        self.stop()
