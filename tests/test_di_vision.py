"""Tests for production vision dependency wiring."""

from unittest.mock import MagicMock, patch

from src import di


def test_test_service_shares_input_and_vision_dependencies(monkeypatch) -> None:
    di.reset()
    input_controller = MagicMock()
    navigator = MagicMock()
    visual_agent = MagicMock()
    screen_capture = MagicMock()
    monkeypatch.setattr(di, "get_virtual_input", lambda: input_controller)
    monkeypatch.setattr(di, "get_navigator", lambda: navigator)
    monkeypatch.setattr(di, "get_vision_agent", lambda: visual_agent)
    monkeypatch.setattr(di, "get_screen_capture", lambda: screen_capture)
    monkeypatch.setattr(di, "get_minecraft", lambda: MagicMock())
    monkeypatch.setattr(di, "get_window_manager", lambda: MagicMock())
    monkeypatch.setattr(di, "get_screen_matcher", lambda: MagicMock())

    service = di.get_test_service()

    assert service._input is input_controller
    assert service._navigator is navigator
    assert service._visual_agent is visual_agent
    assert service._screen_capture is screen_capture


def test_vision_agent_uses_debug_directory() -> None:
    di.reset()
    agent = MagicMock()
    try:
        with patch("src.di.LangChainVisionAgent", return_value=agent) as agent_cls:
            assert di.get_vision_agent() is agent
        agent_cls.assert_called_once_with(
            debug_dir=di.config.SCREENSHOTS_DIR / "vision_debug"
        )
    finally:
        di.reset()
