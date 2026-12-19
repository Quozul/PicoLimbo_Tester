"""Integration tests for vision navigation in TestService."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.application.test_service import TestService, VISUAL_MARKER
from src.infrastructure.connection_monitor import ConnectionEvent
from src.minecraft.navigation import NavigationResult
from src.minecraft.vision import VisualAssessment


def _service(
    tmp_path: Path,
    *,
    navigator: MagicMock,
    visual_agent: MagicMock,
    capture: MagicMock,
    monitor: MagicMock,
) -> TestService:
    window_manager = MagicMock()
    window_manager.search_by_name.return_value = "window"
    window_manager.get_geometry.return_value = {
        "x": 0,
        "y": 0,
        "width": 100,
        "height": 50,
    }
    return TestService(
        minecraft=MagicMock(),
        window_manager=window_manager,
        screen_matcher=MagicMock(),
        input_controller=MagicMock(),
        screenshots_dir=tmp_path,
        navigator=navigator,
        visual_agent=visual_agent,
        screen_capture=capture,
        connection_monitor=monitor,
    )


def _context(monitor: MagicMock) -> MagicMock:
    context = MagicMock()
    context.connection_monitor = monitor
    return context


def _monitor() -> MagicMock:
    monitor = MagicMock()
    monitor.mark.return_value = 4
    monitor.wait_for_join.return_value = ConnectionEvent(
        "joined", "PlayerOne", 4, time.monotonic()
    )
    monitor.connection_held.return_value = True
    return monitor


def _navigator() -> MagicMock:
    navigator = MagicMock()
    navigator.navigate.return_value = NavigationResult(join_initiated=True, actions=())
    return navigator


def _visual_agent() -> MagicMock:
    agent = MagicMock()
    agent.assess.return_value = VisualAssessment(
        in_game=True,
        disconnect=False,
        rendered=True,
        observed_text="PICO_LIMBO_OK",
        confidence=0.95,
        reason="marker visible",
    )
    return agent


def _capture() -> MagicMock:
    capture = MagicMock()
    capture.capture.return_value = (
        Image.new("RGB", (100, 50), "gray"),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    return capture


def _run(
    service: TestService, monitor: MagicMock, version: str = "1.21.8", **kwargs: object
):
    process = MagicMock()
    process.poll.return_value = None
    with (
        patch("subprocess.Popen", return_value=process),
        patch("time.sleep", return_value=None),
    ):
        return service.test_version(
            version,
            "abc123def456",
            server_context=_context(monitor),
            **kwargs,
        )


def test_builtin_visual_marker_fits_single_sign_line() -> None:
    assert len(VISUAL_MARKER) <= 16


def test_vision_flow_requires_join_and_held_connection(tmp_path: Path) -> None:
    monitor = _monitor()
    navigator = _navigator()
    visual_agent = _visual_agent()
    service = _service(
        tmp_path,
        navigator=navigator,
        visual_agent=visual_agent,
        capture=_capture(),
        monitor=monitor,
    )

    result = _run(service, monitor, use_builtin_visual_fixture=True)

    assert result.passed is True
    navigator.navigate.assert_called_once()
    monitor.wait_for_join.assert_called_once()
    monitor.connection_held.assert_called_once()
    visual_agent.assess.assert_called_once()
    assert result.screenshot_path is not None


def test_vision_flow_fails_when_connection_drops(tmp_path: Path) -> None:
    monitor = _monitor()
    monitor.connection_held.return_value = False
    service = _service(
        tmp_path,
        navigator=_navigator(),
        visual_agent=_visual_agent(),
        capture=_capture(),
        monitor=monitor,
    )

    result = _run(service, monitor)

    assert result.passed is False
    assert "keep-alive" in result.error.lower()


def test_vision_flow_fails_when_join_event_is_missing(tmp_path: Path) -> None:
    monitor = _monitor()
    monitor.wait_for_join.return_value = None
    service = _service(
        tmp_path,
        navigator=_navigator(),
        visual_agent=_visual_agent(),
        capture=_capture(),
        monitor=monitor,
    )

    result = _run(service, monitor)

    assert result.passed is False
    assert "join" in result.error.lower()


def test_uploaded_schematic_skips_automated_content_assertion(tmp_path: Path) -> None:
    monitor = _monitor()
    visual_agent = _visual_agent()
    service = _service(
        tmp_path,
        navigator=_navigator(),
        visual_agent=visual_agent,
        capture=_capture(),
        monitor=monitor,
    )

    result = _run(service, monitor, schematic_file="spawn.schem")

    assert result.passed is True
    visual_agent.assess.assert_not_called()


def test_pre_116_skips_schematic_assertion_but_not_connection_check(
    tmp_path: Path,
) -> None:
    monitor = _monitor()
    visual_agent = _visual_agent()
    service = _service(
        tmp_path,
        navigator=_navigator(),
        visual_agent=visual_agent,
        capture=_capture(),
        monitor=monitor,
    )

    result = _run(service, monitor, version="1.15.2", use_builtin_visual_fixture=True)

    assert result.passed is True
    visual_agent.assess.assert_not_called()
    monitor.connection_held.assert_called_once()


def test_vision_flow_rejects_disconnect_assessment(tmp_path: Path) -> None:
    monitor = _monitor()
    visual_agent = _visual_agent()
    visual_agent.assess.return_value = VisualAssessment(
        in_game=False,
        disconnect=True,
        rendered=False,
        observed_text=None,
        confidence=0.99,
        reason="disconnected",
    )
    service = _service(
        tmp_path,
        navigator=_navigator(),
        visual_agent=visual_agent,
        capture=_capture(),
        monitor=monitor,
    )

    result = _run(service, monitor, use_builtin_visual_fixture=True)

    assert result.passed is False
    assert "disconnect" in result.error.lower()


def test_vision_flow_rejects_invalid_assessment_confidence(tmp_path: Path) -> None:
    monitor = _monitor()
    visual_agent = _visual_agent()
    visual_agent.assess.return_value = VisualAssessment(
        in_game=True,
        disconnect=False,
        rendered=True,
        observed_text="PICO_LIMBO_OK",
        confidence=1.5,
        reason="invalid",
    )
    service = _service(
        tmp_path,
        navigator=_navigator(),
        visual_agent=visual_agent,
        capture=_capture(),
        monitor=monitor,
    )

    result = _run(service, monitor, use_builtin_visual_fixture=True)

    assert result.passed is False
    assert "confidence" in result.error.lower()


def test_keepalive_observation_does_not_capture_or_call_vision(tmp_path: Path) -> None:
    monitor = _monitor()
    capture = _capture()
    visual_agent = _visual_agent()

    def hold_connection(join_sequence: int, duration: float) -> bool:
        capture.capture.assert_not_called()
        visual_agent.assess.assert_not_called()
        return True

    monitor.connection_held.side_effect = hold_connection
    service = _service(
        tmp_path,
        navigator=_navigator(),
        visual_agent=visual_agent,
        capture=capture,
        monitor=monitor,
    )

    result = _run(service, monitor, use_builtin_visual_fixture=True)

    assert result.passed is True
    capture.capture.assert_called_once()
    visual_agent.assess.assert_called_once()
