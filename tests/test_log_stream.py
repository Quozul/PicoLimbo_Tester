"""Tests for application and subprocess log streaming."""

from __future__ import annotations

import io
import logging
import threading
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import src.main as main_mod


def _receive_json(ws, timeout: float = 5.0):
    box: dict = {}

    def receive() -> None:
        try:
            box["message"] = ws.receive_json()
        except BaseException as exc:  # pragma: no cover - reported below
            box["error"] = exc

    thread = threading.Thread(target=receive, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        pytest.fail("Timed out waiting for a log WebSocket message")
    if "error" in box:
        raise box["error"]
    return box["message"]


@pytest.fixture
def log_client(monkeypatch, mock_worker):
    from src.infrastructure.log_stream import LogEventHub

    hub = LogEventHub()
    monkeypatch.setattr(main_mod, "log_events", hub)
    monkeypatch.setattr(main_mod, "worker", mock_worker)
    with TestClient(main_mod.app) as client:
        yield client, hub


def test_hub_retains_entries_for_snapshot() -> None:
    from src.infrastructure.log_stream import LogEventHub

    hub = LogEventHub()
    hub.publish("app", "first")
    hub.publish("proxy", "second\n")

    assert hub.snapshot() == [
        {"source": "app", "message": "first"},
        {"source": "proxy", "message": "second"},
    ]


def test_app_log_handler_formats_records() -> None:
    from src.infrastructure.log_stream import LogEventHub, WebSocketLogHandler

    hub = LogEventHub()
    handler = WebSocketLogHandler(hub)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    record = logging.LogRecord(
        "example", logging.INFO, __file__, 1, "hello %s", ("world",), None
    )

    handler.emit(record)

    assert hub.snapshot() == [{"source": "app", "message": "INFO hello world"}]


def test_pico_limbo_monitor_publishes_each_line() -> None:
    from src.infrastructure.connection_monitor import ProcessLogMonitor
    from src.infrastructure.log_stream import LogEventHub

    hub = LogEventHub()
    process = MagicMock()
    process.stdout = io.StringIO()
    monitor = ProcessLogMonitor(process, log_hub=hub)

    monitor.record_line("server ready\n")

    assert hub.snapshot() == [{"source": "picolimbo", "message": "server ready"}]


def test_process_reader_drains_output_for_its_source() -> None:
    from src.infrastructure.log_stream import LogEventHub, ProcessLogReader

    hub = LogEventHub()
    process = MagicMock()
    process.stdout = io.StringIO("first\nsecond\n")
    reader = ProcessLogReader(process, "minecraft", log_hub=hub)

    reader.start()
    if reader._thread is not None:
        reader._thread.join(timeout=1)
    reader.stop()

    assert hub.snapshot() == [
        {"source": "minecraft", "message": "first"},
        {"source": "minecraft", "message": "second"},
    ]


def test_log_websocket_sends_snapshot_then_live_entries(log_client) -> None:
    client, hub = log_client
    hub.publish("app", "existing")

    with client.websocket_connect("/ws/logs") as ws:
        snapshot = _receive_json(ws)
        assert snapshot == {
            "type": "snapshot",
            "logs": [{"source": "app", "message": "existing"}],
        }

        hub.publish("proxy", "Velocity ready")
        message = _receive_json(ws)

    assert message == {
        "type": "log",
        "entry": {"source": "proxy", "message": "Velocity ready"},
    }
