"""Tests for capturing the Minecraft window in screen coordinates."""

from unittest.mock import MagicMock

import pytest
from PIL import Image

from src.infrastructure.screen_capture import ScreenCapture, ScreenCaptureError


def test_capture_uses_window_geometry_and_returns_rgb_image() -> None:
    geometry = {"x": 10, "y": 20, "width": 100, "height": 50}
    window_manager = MagicMock()
    window_manager.get_geometry.return_value = geometry
    grabbed = Image.new("RGBA", (100, 50), "white")
    grabber = MagicMock(return_value=grabbed)

    image, returned_geometry = ScreenCapture(window_manager, grabber).capture("window")

    assert image.mode == "RGB"
    grabber.assert_called_once_with(bbox=(10, 20, 110, 70))
    assert returned_geometry == geometry


def test_capture_fails_when_window_geometry_is_unavailable() -> None:
    window_manager = MagicMock()
    window_manager.get_geometry.return_value = None

    with pytest.raises(ScreenCaptureError, match="geometry"):
        ScreenCapture(window_manager, MagicMock()).capture("window")
