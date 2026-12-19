"""Deterministic execution of one-shot vision navigation decisions."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Collection

from PIL import Image

from .vision import MIN_WAIT_SECONDS, NavigationAction, validate_action


class NavigationError(RuntimeError):
    """Raised when vision navigation cannot reach the join flow safely."""


@dataclass(frozen=True)
class NavigationResult:
    """Result of navigating through the server selection and join flow."""

    join_initiated: bool
    actions: tuple[NavigationAction, ...]
    reached_multiplayer: bool = True


class VisionNavigator:
    """Execute validated vision actions in order."""

    def __init__(
        self,
        agent: object,
        input_controller: object,
        capture: object,
        *,
        sleep: Callable[[float], None] = time.sleep,
        transition_timeout: float = 2.0,
        poll_interval: float = 0.5,
        max_turns: int = 20,
    ) -> None:
        self._agent = agent
        self._input = input_controller
        self._capture = capture
        self._sleep = sleep
        self._transition_timeout = transition_timeout
        self._poll_interval = poll_interval
        self._max_turns = max_turns
        self._max_actions = max_turns * 4

    def navigate(
        self,
        window_id: str,
        *,
        server_name: str = "pico_limbo",
        server_address: str = "127.0.0.1:25565",
        should_stop: Callable[[], bool] | None = None,
    ) -> NavigationResult:
        """Navigate through startup and server selection to Join Server."""
        actions: list[NavigationAction] = []
        previous_screen = "startup"
        repeated_actions = 0
        last_signature: tuple[object, ...] | None = None

        for _ in range(self._max_turns):
            screenshot, geometry = self._capture.capture(window_id)  # type: ignore[attr-defined]
            if self._transition_timeout > 0:
                screenshot, geometry = self._wait_for_stable_screen(
                    window_id, screenshot, geometry
                )

            if should_stop is not None and should_stop():
                return NavigationResult(True, tuple(actions))

            state = previous_screen
            decision = self._agent.decide(  # type: ignore[attr-defined]
                screenshot,
                state,
                server_name,
                server_address,
                self._allowed_tools(state),
            )
            if should_stop is not None and should_stop():
                return NavigationResult(True, tuple(actions))
            if isinstance(decision, NavigationAction):
                decisions = (decision,)
            elif isinstance(decision, (tuple, list)):
                decisions = tuple(decision)
            else:
                raise NavigationError("Vision returned an invalid action batch")
            if len(decisions) == 1:
                action = decisions[0]
                screen = self._normalize_screen(action.screen) or state
                if screen in {"in_game", "game", "playing"}:
                    if action.tool != "wait":
                        raise NavigationError(
                            "Vision requested navigation after the in-game screen"
                        )
                    actions.append(action)
                    return NavigationResult(True, tuple(actions))
            if not decisions or len(decisions) > 4:
                raise NavigationError("Vision returned an invalid action batch size")
            if len(actions) + len(decisions) > self._max_actions:
                raise NavigationError(
                    "Vision navigation exceeded the maximum number of actions"
                )

            offered_tools = self._allowed_tools(state)
            prepared: list[tuple[NavigationAction, str]] = []
            batch_signature: list[object] = []
            for action in decisions:
                screen = self._normalize_screen(action.screen) or state
                allowed = (
                    offered_tools if len(decisions) > 1 else self._allowed_tools(screen)
                )
                validate_action(
                    action,
                    allowed_tools=allowed,
                    server_name=server_name,
                    server_address=server_address,
                )
                if "disconnect" in screen or "disconnected" in screen:
                    raise NavigationError(
                        f"Minecraft showed a disconnect screen: {action.reason}"
                    )
                if screen in {"in_game", "game", "playing"} and (
                    len(decisions) != 1 or action.tool != "wait"
                ):
                    raise NavigationError(
                        "Vision requested navigation after the in-game screen"
                    )
                prepared.append((action, screen))
                batch_signature.append(
                    (
                        screen,
                        action.tool,
                        action.x,
                        action.y,
                        action.key,
                        action.text,
                        action.seconds,
                    )
                )

            signature = tuple(batch_signature)
            repeated_actions = (
                repeated_actions + 1 if signature == last_signature else 1
            )
            if repeated_actions > 2 and any(
                action.tool != "wait" for action, _ in prepared
            ):
                screen = prepared[-1][1]
                raise NavigationError(
                    f"Vision repeated the same action on {screen}: {prepared[-1][0].reason}"
                )
            last_signature = signature

            if prepared[0][1] in {"in_game", "game", "playing"}:
                action = prepared[0][0]
                self._sleep(self._wait_duration(action))
                actions.append(action)
                return NavigationResult(True, tuple(actions))

            for index, (action, screen) in enumerate(prepared):
                initiates_join = screen in {"join_server", "join"} and (
                    action.tool == "click"
                    or (action.tool == "key" and action.key in {"enter", "return"})
                )
                if initiates_join and index != len(prepared) - 1:
                    raise NavigationError("Join action must be last in a vision batch")
                if should_stop is not None and should_stop():
                    return NavigationResult(True, tuple(actions))
                self._execute(action, geometry)
                actions.append(action)
                if initiates_join:
                    return NavigationResult(True, tuple(actions))

                previous_screen = screen
                if action.tool == "wait":
                    self._sleep(self._wait_duration(action))
                elif index < len(prepared) - 1:
                    self._sleep(0.2)
                    screenshot, geometry = self._capture.capture(window_id)  # type: ignore[attr-defined]
                else:
                    self._wait_for_transition(window_id, screenshot)

        raise NavigationError("Vision navigation exceeded the maximum number of turns")

    @staticmethod
    def _normalize_screen(screen: str) -> str:
        normalized = (
            screen.strip().lower().replace(" ", "_").replace("-", "_")
        ).removesuffix("_screen")
        is_picolimbo_game = (
            "picolimbo" in normalized or "pico_limbo" in normalized
        ) and any(
            marker in normalized
            for marker in ("welcome", "joining", "joined", "tutorial")
        )
        if (
            normalized == "connected"
            or normalized.startswith("connected_to_")
            or is_picolimbo_game
        ):
            return "in_game"
        if "add_server" in normalized:
            return "add_server"
        if "server_address" in normalized:
            return "server_address"
        if "server_name" in normalized:
            return "server_name"
        return normalized

    @staticmethod
    def _allowed_tools(state: str) -> Collection[str]:
        normalized = VisionNavigator._normalize_screen(state)
        if normalized in {"server_address", "server_name"}:
            return {"click", "type", "key", "wait"}
        if normalized == "add_server":
            return {"click", "type", "key", "wait"}
        if normalized in {
            "server_list",
            "multiplayer",
            "main_menu",
            "accessibility",
            "startup",
            "join_server",
            "join",
        }:
            return {"click", "key", "wait"}
        return {"click", "key", "wait"}

    @staticmethod
    def _wait_duration(action: NavigationAction) -> float:
        if action.seconds is None:
            return 0.5
        return max(MIN_WAIT_SECONDS, action.seconds)

    def _execute(self, action: NavigationAction, geometry: dict[str, int]) -> None:
        if action.tool == "wait":
            return
        if action.tool == "click":
            assert action.x is not None and action.y is not None
            x = geometry["x"] + round(action.x * (geometry["width"] - 1))
            y = geometry["y"] + round(action.y * (geometry["height"] - 1))
            self._input.click(x, y)  # type: ignore[attr-defined]
        elif action.tool == "key":
            self._input.key(action.key)  # type: ignore[attr-defined]
        elif action.tool == "type":
            self._input.type_text(action.text)  # type: ignore[attr-defined]

    def _wait_for_stable_screen(
        self,
        window_id: str,
        screenshot: Image.Image,
        geometry: dict[str, int],
    ) -> tuple[Image.Image, dict[str, int]]:
        """Wait for two identical frames without making another vision call."""
        deadline = time.monotonic() + self._transition_timeout
        while time.monotonic() < deadline:
            self._sleep(self._poll_interval)
            current, current_geometry = self._capture.capture(window_id)  # type: ignore[attr-defined]
            if (
                current.size == screenshot.size
                and current.tobytes() == screenshot.tobytes()
            ):
                return current, current_geometry
            screenshot, geometry = current, current_geometry
        return screenshot, geometry

    def _wait_for_transition(self, window_id: str, previous: Image.Image) -> None:
        if self._transition_timeout <= 0:
            return
        deadline = time.monotonic() + self._transition_timeout
        while time.monotonic() < deadline:
            self._sleep(self._poll_interval)
            current, _ = self._capture.capture(window_id)  # type: ignore[attr-defined]
            if current.size != previous.size or current.tobytes() != previous.tobytes():
                return
