"""LangChain vision decisions with deterministic action validation."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Collection

from PIL import Image
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool

logger = logging.getLogger(__name__)


class VisionError(RuntimeError):
    """Raised when a vision response cannot be used safely."""


@dataclass(frozen=True)
class NavigationAction:
    """A single action requested by the vision model."""

    tool: str
    x: float | None = None
    y: float | None = None
    key: str | None = None
    text: str | None = None
    seconds: float | None = None
    screen: str = "unknown"
    confidence: float = 0.0
    reason: str = ""


@dataclass(frozen=True)
class VisualAssessment:
    """Visual result used only after the connection has been established."""

    in_game: bool
    disconnect: bool
    rendered: bool | None = None
    observed_text: str | None = None
    confidence: float = 0.0
    reason: str = ""


_ALLOWED_KEYS = frozenset({"enter", "return", "escape", "tab"})
_DEFAULT_BASE_URL = "https://litellm.quozul.dev"
_DEFAULT_MODEL = "openai/gpt-6.1-terra"
MIN_WAIT_SECONDS = 0.1
MAX_WAIT_SECONDS = 30.0


def image_to_data_url(image: Image.Image) -> str:
    """Encode a PIL image for an OpenAI-compatible vision message."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def validate_action(
    action: NavigationAction,
    *,
    allowed_tools: Collection[str],
    server_name: str,
    server_address: str,
) -> None:
    """Validate model output without performing any side effects."""
    if action.tool not in allowed_tools:
        raise VisionError(f"Vision action '{action.tool}' is not allowed")
    if not 0.0 <= action.confidence <= 1.0:
        raise VisionError("Vision confidence must be between 0 and 1")

    if action.tool == "click":
        if action.x is None or action.y is None:
            raise VisionError("Click action requires coordinates")
        if not (0.0 <= action.x <= 1.0 and 0.0 <= action.y <= 1.0):
            raise VisionError("Click coordinates must be normalized between 0 and 1")
    elif action.tool == "key":
        if action.key not in _ALLOWED_KEYS:
            raise VisionError(f"Unsupported key: {action.key}")
    elif action.tool == "type":
        if action.text not in {server_name, server_address}:
            raise VisionError("Typed text must be the expected server name or address")
    elif action.tool == "wait":
        if action.seconds is None or not 0.0 <= action.seconds <= MAX_WAIT_SECONDS:
            raise VisionError("Wait duration must be between 0 and 30 seconds")
    else:
        raise VisionError(f"Unsupported vision action: {action.tool}")


def _tool(function: Any, name: str, description: str) -> StructuredTool:
    return StructuredTool.from_function(
        func=function, name=name, description=description
    )


def _click(x: float, y: float, screen: str, confidence: float, reason: str) -> str:
    """Click normalized coordinates in the current Minecraft window."""
    return ""


def _key(key: str, screen: str, confidence: float, reason: str) -> str:
    """Press a keyboard key: enter, return, escape, or tab."""
    return ""


def _type(text: str, screen: str, confidence: float, reason: str) -> str:
    """Type only the expected server name or server address."""
    return ""


def _wait(seconds: float, screen: str, confidence: float, reason: str) -> str:
    """Wait for the current screen to settle, for at most 30 seconds."""
    return ""


def navigation_tools() -> list[StructuredTool]:
    """Return tool schemas; the Python controller executes the selected tool."""
    return [
        _tool(
            _click, "click", "Click normalized x/y coordinates in the Minecraft window."
        ),
        _tool(_key, "key", "Press enter, return, escape, or tab."),
        _tool(
            _type,
            "type",
            "Type the expected server name or address when adding a server.",
        ),
        _tool(_wait, "wait", "Wait for the screen to settle; do not click repeatedly."),
    ]


def _response_content(response: Any) -> str:
    content = getattr(response, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part) for part in content)
    return str(content or "")


def _parse_json_object(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
        if text.startswith("json"):
            text = text[4:]
    try:
        value = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        raise VisionError("Vision response was not valid JSON") from exc
    if not isinstance(value, dict):
        raise VisionError("Vision response must be a JSON object")
    return value


def _assessment_bool(values: dict[str, Any], key: str) -> bool:
    value = values[key]
    if not isinstance(value, bool):
        raise VisionError(f"Visual assessment field '{key}' must be boolean")
    return value


class LangChainVisionAgent:
    """One-shot LangChain vision call; never executes tools itself."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        chat_model: Any | None = None,
        debug_dir: Path | None = None,
    ) -> None:
        self._model = chat_model
        self._debug_dir = debug_dir
        self._debug_sequence = 0
        if chat_model is not None:
            return

        load_local_env()
        self._base_url = (
            base_url
            or os.environ.get("LITELLM_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or _DEFAULT_BASE_URL
        )
        self._api_key = (
            api_key
            or os.environ.get("LITELLM_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
        )
        self._model_name = (
            model
            or os.environ.get("LITELLM_MODEL")
            or os.environ.get("OPENAI_MODEL")
            or _DEFAULT_MODEL
        )

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        if not self._api_key:
            raise VisionError("LITELLM_API_KEY must be configured in the local .env")
        base_url = self._base_url.rstrip("/")
        if not base_url.endswith("/v1"):
            base_url += "/v1"
        if base_url != _DEFAULT_BASE_URL + "/v1":
            raise VisionError("Vision requests must use https://litellm.quozul.dev/v1")
        if self._model_name != _DEFAULT_MODEL:
            raise VisionError(f"Unsupported vision model: {self._model_name}")
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise VisionError(
                "Install langchain-openai to use vision navigation"
            ) from exc
        self._model = ChatOpenAI(
            base_url=base_url,
            api_key=self._api_key,
            model=self._model_name,
            temperature=0,
        )
        return self._model

    def _save_debug_screenshot(
        self, screenshot: Image.Image, operation: str
    ) -> Path | None:
        if self._debug_dir is None:
            return None
        self._debug_dir.mkdir(parents=True, exist_ok=True)
        self._debug_sequence += 1
        path = self._debug_dir / (
            f"{time.time_ns()}_{self._debug_sequence:04d}_{operation}.png"
        )
        screenshot.save(path)
        logger.info("Saved vision debug screenshot: %s", path)
        return path

    def decide(
        self,
        screenshot: Image.Image,
        current_state: str,
        server_name: str,
        server_address: str,
        allowed_tools: Collection[str],
    ) -> NavigationAction | tuple[NavigationAction, ...]:
        """Request one action or a bounded batch for the current screen."""
        allowed = set(allowed_tools)
        tools = [tool for tool in navigation_tools() if tool.name in allowed]
        if not tools:
            raise VisionError("No navigation tools are allowed for this state")
        prompt = (
            "You are navigating a Minecraft integration test. Return one to four tool calls. "
            "Do not declare test success; Python executes the validated actions sequentially. "
            f"The screenshot is {screenshot.width}x{screenshot.height} pixels. "
            "Coordinates x and y MUST be normalized fractions in the inclusive range "
            "0.0 to 1.0, never pixels and never a 0-1000 scale. Convert pixel coordinates "
            "by dividing x by screenshot width and y by screenshot height; for example, "
            "the center is x=0.5,y=0.5. "
            "On the Add Server screen, you MUST return exactly three tool calls in one response, "
            "in this order: click the Server Address field, type only the expected server address, "
            "then click Done. Do not split this sequence across responses. Include the field click "
            "exactly once even if it appears selected. Do not click or type in the Server Name field. "
            "On other screens, return one action. Use type, not key, for server name or address text. "
            "The key argument must be enter, return, escape, or tab. "
            f"Current controller state: {current_state}. Expected server name: {server_name}. "
            f"Expected server address: {server_address}. Allowed tools: {', '.join(sorted(allowed))}. "
            "Handle accessibility/startup screens before the main menu. Continue through the "
            "server list and Join Server; waiting on Multiplayer or the server list is not completion. "
            "On the server list, first check for a server named PicoLimbo or pico_limbo. "
            "If found, click the entry once. A white border around the entry means it is selected. "
            "If it is not selected, return exactly two tool calls in one response: click the entry, "
            "then click Join Server with screen 'join_server' for the second call. If it is already "
            "selected, return only the Join Server click. Never click the same entry more than once. "
            "If not found, check for an entry with "
            f"address {server_address}, regardless of its displayed name. If found, join it; "
            "Do not add another server. You may click Edit to inspect the IP if needed. If neither "
            "a matching name nor address is present, navigate to Add Server and use only the "
            "address-field batch above. Use normalized coordinates in the Minecraft window. Describe "
            "the current screen in the screen argument, and provide confidence and a short reason."
        )
        message = HumanMessage(
            content=[
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": image_to_data_url(screenshot)},
                },
            ]
        )
        model = self._get_model().bind_tools(tools)
        self._save_debug_screenshot(screenshot, "navigation")
        logger.info("Requesting vision navigation in state %s", current_state)
        response = model.invoke([message])
        tool_calls = getattr(response, "tool_calls", []) or []
        logger.info("Vision model navigation tool calls: %s", tool_calls)
        if not tool_calls:
            logger.info(
                "Vision model returned no navigation tool calls; content=%s",
                _response_content(response),
            )
            raise VisionError("Vision response contained no tool call")
        if len(tool_calls) > 4:
            raise VisionError("Vision response must contain at most four tool calls")
        actions: list[NavigationAction] = []
        for call in tool_calls:
            if not isinstance(call, dict):
                raise VisionError("Vision tool calls must be objects")
            name = call.get("name")
            args = call.get("args") or {}
            if not isinstance(args, dict):
                raise VisionError("Vision tool arguments must be an object")
            try:
                action = NavigationAction(
                    tool=str(name),
                    x=float(args["x"]) if args.get("x") is not None else None,
                    y=float(args["y"]) if args.get("y") is not None else None,
                    key=str(args["key"]) if args.get("key") is not None else None,
                    text=str(args["text"]) if args.get("text") is not None else None,
                    seconds=(
                        float(args["seconds"])
                        if args.get("seconds") is not None
                        else None
                    ),
                    screen=str(args.get("screen", "unknown")),
                    confidence=float(args.get("confidence", 0.0)),
                    reason=str(args.get("reason", "")),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise VisionError("Vision tool arguments are invalid") from exc
            validate_action(
                action,
                allowed_tools=allowed,
                server_name=server_name,
                server_address=server_address,
            )
            actions.append(action)
        if len(actions) == 1:
            return actions[0]
        return tuple(actions)

    def assess(
        self,
        screenshot: Image.Image,
        *,
        expected_text: str | None = None,
    ) -> VisualAssessment:
        """Make a separate one-shot visual assessment after connection."""
        expectation = (
            expected_text
            or "No specific text is required; verify that the client is in-game."
        )
        prompt = (
            "Inspect this Minecraft screenshot. Return only a JSON object with keys "
            "in_game (boolean), disconnect (boolean), rendered (boolean or null), "
            "observed_text (string or null), confidence (number 0 to 1), and reason (string). "
            f"Expected visual content: {expectation}. Do not navigate or click."
        )
        message = HumanMessage(
            content=[
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": image_to_data_url(screenshot)},
                },
            ]
        )
        model = self._get_model()
        self._save_debug_screenshot(screenshot, "assessment")
        logger.info("Requesting vision visual assessment")
        response = model.invoke([message])
        content = _response_content(response)
        logger.info("Vision model visual response: %s", content)
        if not content.strip():
            raise VisionError("Vision returned an empty visual assessment")
        values = _parse_json_object(content)
        try:
            in_game = _assessment_bool(values, "in_game")
            disconnect = _assessment_bool(values, "disconnect")
            rendered_value = values.get("rendered")
            if rendered_value is not None and not isinstance(rendered_value, bool):
                raise VisionError(
                    "Visual assessment field 'rendered' must be boolean or null"
                )
            confidence = float(values.get("confidence", 0.0))
            if not 0.0 <= confidence <= 1.0:
                raise VisionError(
                    "Visual assessment confidence must be between 0 and 1"
                )
            assessment = VisualAssessment(
                in_game=in_game,
                disconnect=disconnect,
                rendered=rendered_value,
                observed_text=(
                    str(values["observed_text"])
                    if values.get("observed_text") is not None
                    else None
                ),
                confidence=confidence,
                reason=str(values.get("reason", "")),
            )
            logger.info("Vision model visual assessment: %s", assessment)
            return assessment
        except (KeyError, TypeError, ValueError) as exc:
            raise VisionError("Visual assessment fields are invalid") from exc


def load_local_env(path: str | Path = ".env") -> None:
    """Load simple KEY=VALUE entries without overriding real environment variables."""
    env_path = Path(path)
    if not env_path.is_file():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())
