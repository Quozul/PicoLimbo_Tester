"""Capture the entire virtual monitor for vision and screenshots."""

from __future__ import annotations

from typing import Callable

from PIL import Image


class ScreenCaptureError(RuntimeError):
    """Raised when a screenshot cannot be captured safely."""


class ScreenCapture:
    """Capture the virtual monitor through an injected screenshot grabber."""

    def __init__(
        self,
        window_manager: object,
        grabber: Callable[..., Image.Image] | None = None,
    ) -> None:
        self._window_manager = window_manager
        if grabber is None:
            import pyscreenshot as ImageGrab  # type: ignore[import-not-found]

            grabber = ImageGrab.grab
        self._grabber = grabber

    def capture(self, window_id: str) -> tuple[Image.Image, dict[str, int]]:
        """Return a full-monitor RGB screenshot and its coordinate geometry."""
        try:
            image = self._grabber()
        except Exception as exc:
            raise ScreenCaptureError(f"Could not capture window {window_id}") from exc
        if image is None:
            raise ScreenCaptureError(f"Could not capture window {window_id}")

        rgb_image = image.convert("RGB")
        geometry = {
            "x": 0,
            "y": 0,
            "width": rgb_image.width,
            "height": rgb_image.height,
        }
        return rgb_image, geometry
