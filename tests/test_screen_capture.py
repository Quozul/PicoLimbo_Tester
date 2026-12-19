"""Tests for capturing the entire virtual monitor."""

from unittest.mock import MagicMock

import pytest
from PIL import Image

from src.infrastructure.screen_capture import ScreenCapture, ScreenCaptureError


def test_capture_uses_entire_virtual_monitor_and_returns_rgb_image() -> None:
    window_manager = MagicMock()
    window_manager.get_geometry.return_value = {
        "x": 10,
        "y": 20,
        "width": 100,
        "height": 50,
    }
    grabbed = Image.new("RGBA", (1024, 768), "white")
    grabber = MagicMock(return_value=grabbed)

    image, returned_geometry = ScreenCapture(window_manager, grabber).capture("window")

    assert image.mode == "RGB"
    assert image.size == (1024, 768)
    grabber.assert_called_once_with()
    assert returned_geometry == {"x": 0, "y": 0, "width": 1024, "height": 768}
    window_manager.get_geometry.assert_not_called()


def test_capture_does_not_require_window_geometry() -> None:
    window_manager = MagicMock()
    window_manager.get_geometry.return_value = None
    grabbed = Image.new("RGB", (1024, 768), "white")

    image, returned_geometry = ScreenCapture(
        window_manager, MagicMock(return_value=grabbed)
    ).capture("window")

    assert image.size == (1024, 768)
    assert returned_geometry == {"x": 0, "y": 0, "width": 1024, "height": 768}


def test_capture_fails_when_grabber_returns_none() -> None:
    window_manager = MagicMock()
    window_manager.get_geometry.return_value = {
        "x": 0,
        "y": 0,
        "width": 100,
        "height": 50,
    }

    with pytest.raises(ScreenCaptureError, match="Could not capture"):
        ScreenCapture(window_manager, MagicMock(return_value=None)).capture("window")
