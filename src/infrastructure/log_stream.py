"""In-process log history and WebSocket delivery for application and subprocess output."""

from __future__ import annotations

import asyncio
import io
import logging
import subprocess
import threading
from collections import deque
from typing import Literal, TypeAlias

LogSource: TypeAlias = Literal["picolimbo", "proxy", "minecraft", "app"]
LogEntry: TypeAlias = dict[str, str]

logger = logging.getLogger(__name__)


class LogEventHub:
    """Thread-safe log history with per-client asynchronous subscriber queues."""

    def __init__(self, queue_size: int = 1000, history_size: int = 1000) -> None:
        self._queue_size = queue_size
        self._history_size = history_size
        self._history: deque[LogEntry] = deque(maxlen=history_size)
        self._subscribers: set[asyncio.Queue[LogEntry]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def snapshot(self) -> list[LogEntry]:
        """Return the retained entries in their original order."""
        with self._lock:
            return [dict(entry) for entry in self._history]

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(
        self,
    ) -> tuple[asyncio.Queue[LogEntry], list[LogEntry]]:
        """Register a subscriber and atomically capture its initial snapshot."""
        self.bind_loop(asyncio.get_running_loop())
        queue: asyncio.Queue[LogEntry] = asyncio.Queue(maxsize=self._queue_size)
        with self._lock:
            snapshot = [dict(entry) for entry in self._history]
            self._subscribers.add(queue)
        return queue, snapshot

    def unsubscribe(self, queue: asyncio.Queue[LogEntry]) -> None:
        with self._lock:
            self._subscribers.discard(queue)

    def publish(self, source: LogSource, message: str) -> None:
        """Retain and deliver one log line from any thread."""
        entry: LogEntry = {"source": source, "message": message.rstrip("\r\n")}
        with self._lock:
            self._history.append(entry)
            subscribers = list(self._subscribers)
        loop = self._loop
        if loop is None or loop.is_closed() or not subscribers:
            return

        def deliver() -> None:
            for queue in subscribers:
                try:
                    queue.put_nowait(entry)
                except asyncio.QueueFull:
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        queue.put_nowait(entry)
                    except asyncio.QueueFull:
                        pass

        loop.call_soon_threadsafe(deliver)


log_events = LogEventHub()


class WebSocketLogHandler(logging.Handler):
    """Publish formatted Python log records to the application log stream."""

    def __init__(self, hub: LogEventHub = log_events) -> None:
        super().__init__()
        self._hub = hub

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._hub.publish("app", self.format(record))
        except Exception:
            self.handleError(record)


class ProcessLogReader:
    """Continuously drain a subprocess stdout pipe into the log hub."""

    def __init__(
        self,
        process: subprocess.Popen[str],
        source: LogSource,
        log_hub: LogEventHub = log_events,
    ) -> None:
        self._process = process
        self._source = source
        self._log_hub = log_hub
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running or not isinstance(self._process.stdout, io.TextIOBase):
            return
        self._thread = threading.Thread(
            target=self._read_loop,
            name=f"{self._source}-log-reader",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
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
                self._log_hub.publish(self._source, line)
        except (OSError, ValueError):
            if not self._stop_event.is_set():
                logger.exception("Subprocess log reader failed")
