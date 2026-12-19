"""Background PicoLimbo log monitoring for deterministic connection checks."""

from __future__ import annotations

import io
import logging
import re
import subprocess
import threading
import time
from dataclasses import dataclass

from .log_stream import LogEventHub, log_events

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConnectionEvent:
    """A join or leave event parsed from PicoLimbo output."""

    kind: str
    username: str
    sequence: int
    timestamp: float


class ProcessLogMonitor:
    """Drain a process stdout pipe and expose connection events safely."""

    _JOIN = re.compile(r"(?P<username>[A-Za-z0-9_]{1,16}) joined the game")
    _LEAVE = re.compile(r"(?P<username>[A-Za-z0-9_]{1,16}) left the game")

    def __init__(
        self,
        process: subprocess.Popen[str],
        log_hub: LogEventHub = log_events,
    ) -> None:
        self._process = process
        self._log_hub = log_hub
        self._events: list[ConnectionEvent] = []
        self._condition = threading.Condition()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def events(self) -> tuple[ConnectionEvent, ...]:
        with self._condition:
            return tuple(self._events)

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the daemon reader if stdout is available."""
        if self.is_running or not isinstance(self._process.stdout, io.TextIOBase):
            return
        self._thread = threading.Thread(
            target=self._read_loop, name="picolimbo-log-monitor", daemon=True
        )
        self._thread.start()

    def read_available(self) -> None:
        """Read currently available lines; useful for deterministic tests."""
        if self._process.stdout is None:
            return
        for line in self._process.stdout:
            self.record_line(line)

    def record_line(self, line: str) -> None:
        """Parse one server log line and notify waiters."""
        line = line.rstrip("\r\n")
        self._log_hub.publish("picolimbo", line)
        if line:
            logger.info("PicoLimbo: %s", line)
        with self._condition:
            for kind, pattern in (("joined", self._JOIN), ("left", self._LEAVE)):
                match = pattern.search(line)
                if match:
                    self._events.append(
                        ConnectionEvent(
                            kind=kind,
                            username=match.group("username"),
                            sequence=len(self._events),
                            timestamp=time.monotonic(),
                        )
                    )
                    self._condition.notify_all()
                    break

    def mark(self) -> int:
        """Return a sequence marker for a subsequent connection attempt."""
        with self._condition:
            return len(self._events)

    def wait_for_join(self, marker: int, timeout: float) -> ConnectionEvent | None:
        """Wait for a join event appended after *marker*."""
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                for event in self._events[marker:]:
                    if event.kind == "joined":
                        return event
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(remaining)

    def connection_held(self, join_sequence: int, duration: float) -> bool:
        """Return true only if no leave/event or process exit occurs while held."""
        deadline = time.monotonic() + duration
        with self._condition:
            while True:
                if self._process.poll() is not None:
                    return False
                for event in self._events:
                    if event.sequence > join_sequence and event.kind == "left":
                        return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self._process.poll() is None
                self._condition.wait(min(remaining, 0.1))

    def stop(self) -> None:
        """Stop the reader; idempotent and safe during process cleanup."""
        self._stop_event.set()
        if self._process.stdout is not None:
            try:
                self._process.stdout.close()
            except (OSError, ValueError):
                pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _read_loop(self) -> None:
        try:
            if self._process.stdout is None:
                return
            for line in self._process.stdout:
                if self._stop_event.is_set():
                    break
                self.record_line(line)
        except (OSError, ValueError):
            if not self._stop_event.is_set():
                logger.exception("PicoLimbo log reader failed")
