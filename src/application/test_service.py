"""Test service — domain service for testing Minecraft versions.

Orchestrates MinecraftLauncher, WindowManager, ScreenRegionMatcher, and
VirtualInputController to test a single version of PicoLimbo.
"""

from __future__ import annotations

import logging
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

from src.config import SERVER_ADDRESS
from src.domain.value_objects import TestResult, Version
from src.infrastructure.connection_monitor import ProcessLogMonitor
from src.infrastructure.minecraft_launcher import MinecraftLauncher
from src.infrastructure.log_stream import ProcessLogReader
from src.infrastructure.screen_capture import ScreenCapture
from src.infrastructure.screen_region import ScreenRegionMatcher
from src.infrastructure.window_manager import WindowManager
from src.minecraft.input import VirtualInputController
from src.minecraft.navigation import NavigationResult, VisionNavigator
from src.minecraft.vision import LangChainVisionAgent, VisualAssessment
from src.versions import VersionSupport

if TYPE_CHECKING:
    from src.application.server_context import ServerContext

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

__all__ = ["TestService", "TestContext"]

VISUAL_MARKER = "PICO_LIMBO_OK"
MINIMUM_VISUAL_SCHEMATIC_VERSION = Version.from_string("1.16")


@dataclass
class TestContext:
    """Context for a test session."""

    __test__ = False  # pyright: ignore[reportGeneralTypeIssues]

    process: subprocess.Popen | None = None
    window_id: str | None = None
    log_reader: ProcessLogReader | None = None


class TestService:
    """Domain service for testing Minecraft versions.

    Uses :class:`MinecraftLauncher`, :class:`WindowManager`,
    :class:`ScreenRegionMatcher`, and :class:`VirtualInputController`
    to test a single version of PicoLimbo.

    Parameters
    ----------
    minecraft : MinecraftLauncher
        Launcher adapter for minecraft_launcher_lib.
    window_manager : WindowManager
        Window manager adapter for xdotool.
    screen_matcher : ScreenRegionMatcher
        Screen region matcher for detecting UI elements.
    input_controller : VirtualInputController
        Virtual input controller for mouse/keyboard automation.
    screenshots_dir : Path
        Directory where screenshots are saved.
    """

    __test__ = False  # pyright: ignore[reportGeneralTypeIssues]

    def __init__(
        self,
        minecraft: MinecraftLauncher,
        window_manager: WindowManager,
        screen_matcher: ScreenRegionMatcher,
        input_controller: VirtualInputController,
        screenshots_dir: Path,
        navigator: VisionNavigator | None = None,
        visual_agent: LangChainVisionAgent | None = None,
        screen_capture: ScreenCapture | None = None,
        connection_monitor: ProcessLogMonitor | None = None,
        keep_alive_observation_seconds: float = 35.0,
    ) -> None:
        self._minecraft = minecraft
        self._wm = window_manager
        self._screen = screen_matcher
        self._input = input_controller
        self._screenshots_dir = screenshots_dir
        self._navigator = navigator
        self._visual_agent = visual_agent
        self._screen_capture = screen_capture
        self._connection_monitor = connection_monitor
        self._keep_alive_observation_seconds = keep_alive_observation_seconds
        self._version_support = VersionSupport()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def test_version(
        self,
        version_str: str,
        commit_hash: str,
        login_wait_timeout: int = 30,
        *,
        server_context: "ServerContext | None" = None,
        schematic_file: str | None = None,
        use_builtin_visual_fixture: bool = False,
    ) -> TestResult:
        """Test a single Minecraft version.

        Parameters
        ----------
        version_str : str
            Minecraft version string (e.g. ``"1.21.1"``).
        commit_hash : str
            Commit hash being tested (used in screenshot filenames).
        login_wait_timeout : int
            Timeout in seconds for waiting for the player to log in.

        Returns
        -------
        TestResult
            Contains pass/fail status, screenshot path, and error details.
        """
        version = Version.from_string(version_str)
        context = TestContext()
        vision_requested = server_context is not None or self._navigator is not None

        try:
            # Start Minecraft
            cmd = self._minecraft.get_command(version_str)
            context.process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
            context.log_reader = ProcessLogReader(context.process, "minecraft")
            context.log_reader.start()

            # Wait for game window and position it
            window_id = self._wait_for_game(version, use_vision=vision_requested)
            context.window_id = window_id

            # Set window and navigate to multiplayer
            self._input.set_window(window_id)
            if vision_requested:
                return self._run_vision_flow(
                    version=version,
                    commit_hash=commit_hash,
                    login_wait_timeout=login_wait_timeout,
                    window_id=window_id,
                    context=context,
                    server_context=server_context,
                    schematic_file=schematic_file,
                    use_builtin_visual_fixture=use_builtin_visual_fixture,
                )

            self._log_to_multiplayer(version)

            # Wait for server to be ready
            time.sleep(login_wait_timeout)

            # Capture screenshot
            screenshot_path = self._capture_screenshot(
                version, commit_hash, context.window_id
            )

            return TestResult(
                version=version,
                passed=True,
                screenshot_path=screenshot_path,
            )

        except Exception as e:
            return TestResult(
                version=version,
                passed=False,
                error=str(e),
            )
        finally:
            self._cleanup(context)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _run_vision_flow(
        self,
        *,
        version: Version,
        commit_hash: str,
        login_wait_timeout: int,
        window_id: str,
        context: TestContext,
        server_context: "ServerContext | None",
        schematic_file: str | None,
        use_builtin_visual_fixture: bool,
    ) -> TestResult:
        if self._navigator is None or self._screen_capture is None:
            raise RuntimeError("Vision navigation dependencies are not configured")
        monitor = (
            server_context.connection_monitor
            if server_context is not None
            else self._connection_monitor
        )
        if monitor is None:
            raise RuntimeError("PicoLimbo connection monitoring is not configured")

        marker = monitor.mark()

        def join_observed() -> bool:
            return any(event.kind == "joined" for event in monitor.events[marker:])

        navigation: NavigationResult = self._navigator.navigate(
            window_id,
            server_name="pico_limbo",
            server_address=SERVER_ADDRESS,
            should_stop=join_observed,
        )
        if not navigation.join_initiated:
            raise RuntimeError("Vision navigation did not initiate a server join")

        joined = monitor.wait_for_join(marker, timeout=login_wait_timeout)
        if joined is None:
            raise RuntimeError("PicoLimbo join event was not observed")
        if not monitor.connection_held(
            joined.sequence,
            duration=self._keep_alive_observation_seconds,
        ):
            raise RuntimeError(
                "Connection keep-alive failed or the client disconnected"
            )
        if context.process is not None and context.process.poll() is not None:
            raise RuntimeError("Minecraft client exited during the connection check")

        screenshot, _ = self._screen_capture.capture(window_id)
        screenshot_path = self._save_vision_screenshot(screenshot, version, commit_hash)

        should_assess = schematic_file is None and (
            not use_builtin_visual_fixture
            or version >= MINIMUM_VISUAL_SCHEMATIC_VERSION
        )
        if should_assess:
            if self._visual_agent is None:
                raise RuntimeError("Visual assessment dependency is not configured")
            assessment: VisualAssessment = self._visual_agent.assess(
                screenshot,
                expected_text=VISUAL_MARKER if use_builtin_visual_fixture else None,
            )
            self._validate_visual_assessment(
                assessment,
                require_marker=use_builtin_visual_fixture,
            )

        return TestResult(
            version=version,
            passed=True,
            screenshot_path=screenshot_path,
        )

    @staticmethod
    def _validate_visual_assessment(
        assessment: VisualAssessment,
        *,
        require_marker: bool,
    ) -> None:
        if not 0.0 <= assessment.confidence <= 1.0:
            raise RuntimeError("Visual assessment confidence must be between 0 and 1")
        if assessment.disconnect:
            raise RuntimeError(f"Minecraft client disconnected: {assessment.reason}")
        if not assessment.in_game:
            raise RuntimeError(f"Minecraft client is not in-game: {assessment.reason}")
        if assessment.rendered is False:
            raise RuntimeError("Minecraft world was not rendered")
        if require_marker:
            if assessment.rendered is not True:
                raise RuntimeError("Built-in marker schematic was not rendered")
            if VISUAL_MARKER not in (assessment.observed_text or ""):
                raise RuntimeError("Built-in visual marker was not observed")

    def _save_vision_screenshot(
        self,
        screenshot: Image.Image,
        version: Version,
        commit_hash: str,
    ) -> Path:
        screenshot_dir = self._screenshots_dir / commit_hash[:8]
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = screenshot_dir / f"screenshot_{version}.png"
        screenshot.save(str(screenshot_path))
        return screenshot_path

    def _wait_for_game(self, version: Version, *, use_vision: bool = False) -> str:
        """Wait for Minecraft main menu.

        Returns the window ID of the Minecraft window.

        Raises
        ------
        RuntimeError
            If the Minecraft window cannot be found.
        """
        # Search for the window with a timeout (Minecraft takes time to start).
        # Older versions (LWJGL 2) create transient splash/init windows that
        # disappear before xdotool can query them, so we need the geometry
        # check inside the loop.
        deadline = time.time() + 120
        window_id = None
        window_info = None
        while time.time() < deadline:
            window_id = self._wm.search_by_name("Minecraft")
            if window_id is None:
                window_id = self._wm.search_by_name("Minecraft*")
            if window_id is None:
                window_id = self._wm.search_by_name("Minecraft 1.13")
            if window_id is None:
                window_id = self._wm.search_by_class("com.mojang.minecraft")
            if window_id is None:
                window_id = self._wm.search_by_class("java")

            if window_id:
                logger.info("Found Minecraft window: %s", window_id)
                window_info = self._wm.get_geometry(window_id)
                if window_info:
                    logger.info("Found window geometry: %s", window_info)
                    break
                logger.debug("Window %s has no geometry, retrying...", window_id)
            else:
                logger.debug("No window found, retrying...")
            time.sleep(1)

        if not window_id or not window_info:
            raise RuntimeError(f"Minecraft window not found for version {version}")

        # Position window for LWJGL2 versions
        if self._version_support.is_lwjgl2(version):
            self._wm.move_to(window_id, 0, 0)

        if not use_vision:
            # Legacy callers retain the reference-image readiness check.
            quit_region = self._get_quit_region(version)
            logger.info("Waiting for quit button region: %s", quit_region)
            matched = self._screen.wait_for_region(
                "quit_button", quit_region, timeout=15.0
            )
            logger.info("Quit button region matched: %s", matched)

        return window_id

    def _log_to_multiplayer(self, version: Version) -> None:
        """Navigate to multiplayer menu.

        Performs 3 sequential clicks:
        1. "Multiplayer" button (507, 438)
        2. Server button (507, 146 for 1.8+, 507, 264 for 1.7.x)
        3. "Join Server" button (201, 630)
        """
        from src.config import CLICK_JOIN_SERVER, CLICK_MULTIPLAYER

        # Click "Multiplayer" button
        logger.info("_log_to_multiplayer: clicking Multiplayer button at (507, 438)")
        self._input.click(507, 438)
        time.sleep(0.5)

        # Click server button
        server_click = self._get_multiplayer_click(version)
        logger.info("_log_to_multiplayer: clicking server button at %s", server_click)
        self._input.click(server_click[0], server_click[1])
        time.sleep(0.5)

        # Click "Join Server" button
        logger.info(
            "_log_to_multiplayer: clicking Join Server button at %s", CLICK_JOIN_SERVER
        )
        self._input.click(CLICK_JOIN_SERVER[0], CLICK_JOIN_SERVER[1])

    def _capture_screenshot(
        self,
        version: Version,
        commit_hash: str,
        window_id: str | None,
    ) -> Path | None:
        """Capture a full-screen screenshot of the game.

        Parameters
        ----------
        version : Version
            The Minecraft version being tested.
        commit_hash : str
            Commit hash used for screenshot directory naming.
        window_id : str | None
            Window ID (unused; full screen capture is used).

        Returns
        -------
        Path | None
            Path to the saved screenshot, or ``None`` on failure.
        """
        try:
            import pyscreenshot as ImageGrab  # type: ignore[import-not-found]

            screenshot = ImageGrab.grab()
            screenshot_dir = self._screenshots_dir / commit_hash[:8]
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            screenshot_path = screenshot_dir / f"screenshot_{version}.png"
            screenshot.save(str(screenshot_path))
            return screenshot_path
        except Exception:
            pass
        return None

    def _cleanup(self, context: TestContext | None) -> None:
        """Clean up test resources (terminate Minecraft process)."""
        if context and context.process and context.process.poll() is None:
            context.process.terminate()
            try:
                context.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                context.process.kill()
        if context and context.log_reader is not None:
            context.log_reader.stop()

    def _get_quit_region(self, version: Version) -> tuple[int, int, int, int]:
        """Get the quit button region for a version.

        Returns the newer region for 1.14+ and the older region for 1.13 and below.
        """
        from src.config import _QUIT_REGION_NEWER, _QUIT_REGION_OLDER

        if version >= Version.from_string("1.14.0"):
            return _QUIT_REGION_NEWER
        return _QUIT_REGION_OLDER

    def _get_multiplayer_click(self, version: Version) -> tuple[int, int]:
        """Get the multiplayer menu click coordinates.

        Returns coordinates for 1.7.x servers (different UI layout)
        or 1.8+ servers.
        """
        from src.config import (
            CLICK_SERVER_BUTTON_1_7,
            CLICK_SERVER_BUTTON_1_8_PLUS,
        )

        if version < Version.from_string("1.8.0"):
            return CLICK_SERVER_BUTTON_1_7
        return CLICK_SERVER_BUTTON_1_8_PLUS
