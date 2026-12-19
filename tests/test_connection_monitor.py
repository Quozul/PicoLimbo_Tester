"""Tests for deterministic PicoLimbo connection events."""

from __future__ import annotations

import io
import time
from unittest.mock import MagicMock

from src.infrastructure.connection_monitor import ProcessLogMonitor


def _process(lines: list[str]) -> MagicMock:
    process = MagicMock()
    process.stdout = io.StringIO("".join(lines))
    process.poll.return_value = None
    return process


def test_monitor_parses_join_and_leave_events() -> None:
    monitor = ProcessLogMonitor(
        _process(
            [
                "2026-01-01 INFO PlayerOne joined the game\n",
                "2026-01-01 INFO PlayerOne left the game\n",
            ]
        )
    )

    monitor.read_available()

    assert [(event.kind, event.username) for event in monitor.events] == [
        ("joined", "PlayerOne"),
        ("left", "PlayerOne"),
    ]


def test_monitor_waits_for_join_after_marker() -> None:
    monitor = ProcessLogMonitor(_process(["PlayerOne joined the game\n"]))
    marker = monitor.mark()
    monitor.read_available()

    event = monitor.wait_for_join(marker, timeout=0.1)

    assert event is not None
    assert event.kind == "joined"


def test_monitor_detects_leave_during_connection_hold() -> None:
    monitor = ProcessLogMonitor(
        _process(
            [
                "PlayerOne joined the game\n",
                "PlayerOne left the game\n",
            ]
        )
    )
    marker = monitor.mark()
    monitor.read_available()
    joined = monitor.wait_for_join(marker, timeout=0.1)
    assert joined is not None

    assert monitor.connection_held(joined.sequence, duration=0) is False


def test_monitor_holds_connection_when_process_and_events_are_healthy() -> None:
    monitor = ProcessLogMonitor(_process(["PlayerOne joined the game\n"]))
    marker = monitor.mark()
    monitor.read_available()
    joined = monitor.wait_for_join(marker, timeout=0.1)
    assert joined is not None

    assert monitor.connection_held(joined.sequence, duration=0.01) is True


def test_monitor_fails_when_server_process_exits() -> None:
    process = _process(["PlayerOne joined the game\n"])
    process.poll.return_value = 1
    monitor = ProcessLogMonitor(process)
    marker = monitor.mark()
    monitor.read_available()
    joined = monitor.wait_for_join(marker, timeout=0.1)
    assert joined is not None

    assert monitor.connection_held(joined.sequence, duration=0) is False


def test_monitor_stop_is_idempotent() -> None:
    monitor = ProcessLogMonitor(_process([]))
    monitor.start()
    monitor.stop()
    monitor.stop()
    assert not monitor.is_running
