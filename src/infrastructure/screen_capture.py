"""Capture the visible Minecraft window using its screen geometry."""

from __future__ import annotations

from typing import Callable

from PIL import Image


class ScreenCaptureError(RuntimeError):
    """Raised when a screenshot cannot be captured safely."""


class ScreenCapture:
    """Capture screen regions through an injected screenshot grabber."""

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
        """Return an RGB screenshot and the geometry used to capture it."""
        geometry = self._window_manager.get_geometry(window_id)  # type: ignore[attr-defined]
        if not geometry:
            raise ScreenCaptureError(f"Window geometry is unavailable for {window_id}")

        left = geometry["x"]
        top = geometry["y"]
        bbox = (left, top, left + geometry["width"], top + geometry["height"])
        try:
            image = self._grabber(bbox=bbox)
        except Exception as exc:
            raise ScreenCaptureError(f"Could not capture window {window_id}") from exc
        if image is None:
            raise ScreenCaptureError(f"Could not capture window {window_id}")
        return image.convert("RGB"), geometry
