"""Tests for LangChain vision decisions and deterministic navigation."""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.minecraft.navigation import NavigationError, VisionNavigator
from src.minecraft.vision import (
    LangChainVisionAgent,
    NavigationAction,
    VisionError,
    image_to_data_url,
    validate_action,
)


def _image() -> Image.Image:
    return Image.new("RGB", (100, 50), "gray")


def _action(tool: str = "click", **overrides: object) -> NavigationAction:
    values: dict[str, object] = {
        "tool": tool,
        "x": 0.5 if tool == "click" else None,
        "y": 0.5 if tool == "click" else None,
        "key": "enter" if tool == "key" else None,
        "text": "pico_limbo" if tool == "type" else None,
        "seconds": 1.0 if tool == "wait" else None,
        "screen": "main_menu",
        "confidence": 0.9,
        "reason": "test",
    }
    values.update(overrides)
    return NavigationAction(**values)  # type: ignore[arg-type]


def test_image_to_data_url_contains_png_base64() -> None:
    result = image_to_data_url(_image())
    prefix = "data:image/png;base64,"
    assert result.startswith(prefix)
    assert base64.b64decode(result[len(prefix) :]).startswith(b"\x89PNG")


def test_validate_action_accepts_normalized_click() -> None:
    action = _action()
    validate_action(
        action,
        allowed_tools={"click"},
        server_name="pico_limbo",
        server_address="127.0.0.1:25565",
    )
    assert action.x == 0.5


@pytest.mark.parametrize("x,y", [(-0.1, 0.5), (1.1, 0.5), (0.5, -0.1), (0.5, 1.1)])
def test_validate_action_rejects_out_of_bounds_click(x: float, y: float) -> None:
    with pytest.raises(VisionError, match="coordinates"):
        validate_action(
            _action(x=x, y=y),
            allowed_tools={"click"},
            server_name="pico_limbo",
            server_address="127.0.0.1:25565",
        )


def test_validate_action_accepts_bounded_startup_wait() -> None:
    validate_action(
        _action("wait", seconds=10.0),
        allowed_tools={"wait"},
        server_name="pico_limbo",
        server_address="127.0.0.1:25565",
    )


def test_validate_action_rejects_unallowed_tool() -> None:
    with pytest.raises(VisionError, match="not allowed"):
        validate_action(
            _action("key"),
            allowed_tools={"click"},
            server_name="pico_limbo",
            server_address="127.0.0.1:25565",
        )


def test_validate_action_rejects_unexpected_key() -> None:
    with pytest.raises(VisionError, match="key"):
        validate_action(
            _action("key", key="rm"),
            allowed_tools={"key"},
            server_name="pico_limbo",
            server_address="127.0.0.1:25565",
        )


def test_validate_action_restricts_typed_text_to_server_fields() -> None:
    with pytest.raises(VisionError, match="text"):
        validate_action(
            _action("type", text="rm -rf /"),
            allowed_tools={"type"},
            server_name="pico_limbo",
            server_address="127.0.0.1:25565",
        )


def test_agent_parses_exactly_one_tool_call(monkeypatch: pytest.MonkeyPatch) -> None:
    response = MagicMock()
    response.tool_calls = [
        {
            "name": "click",
            "args": {
                "x": 0.25,
                "y": 0.75,
                "screen": "main_menu",
                "confidence": 0.8,
                "reason": "Multiplayer",
            },
        }
    ]
    model = MagicMock()
    model.bind_tools.return_value.invoke.return_value = response
    agent = LangChainVisionAgent(chat_model=model)

    action = agent.decide(
        _image(), "main_menu", "pico_limbo", "127.0.0.1:25565", {"click", "wait"}
    )

    assert action.tool == "click"
    assert action.x == 0.25
    model.bind_tools.return_value.invoke.assert_called_once()
    # The gateway/model must not receive the max_tokens parameter that caused empty responses.
    assert "max_tokens" not in model.bind_tools.call_args.kwargs
    message = model.bind_tools.return_value.invoke.call_args.args[0][0]
    prompt = message.content[0]["text"]
    assert "100x50 pixels" in prompt
    assert "0.0 to 1.0" in prompt
    assert "never pixels" in prompt
    assert "Use type, not key, for server name or address text" in prompt
    assert "enter, return, escape, or tab" in prompt
    assert "Do not click or type in the Server Name field" in prompt
    assert "exactly three tool calls in one response" in prompt
    assert "regardless of its displayed name" in prompt
    assert "Do not add another server" in prompt
    assert "first check for a server named PicoLimbo or pico_limbo" in prompt
    assert "You may click Edit to inspect the IP" in prompt
    assert "white border" in prompt
    assert "exactly two tool calls" in prompt
    assert "Never click the same entry more than once" in prompt


def test_agent_parses_bounded_tool_batch() -> None:
    response = MagicMock()
    response.tool_calls = [
        {
            "name": "click",
            "args": {"x": 0.5, "y": 0.4, "screen": "add_server"},
        },
        {
            "name": "type",
            "args": {
                "text": "127.0.0.1:25565",
                "screen": "add_server",
            },
        },
        {
            "name": "click",
            "args": {"x": 0.5, "y": 0.8, "screen": "add_server"},
        },
    ]
    model = MagicMock()
    model.bind_tools.return_value.invoke.return_value = response
    agent = LangChainVisionAgent(chat_model=model)

    actions = agent.decide(
        _image(),
        "add_server",
        "pico_limbo",
        "127.0.0.1:25565",
        {"click", "type"},
    )

    assert isinstance(actions, tuple)
    assert len(actions) == 3
    assert actions[1].text == "127.0.0.1:25565"


def test_agent_saves_navigation_debug_artifacts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    response = MagicMock()
    response.tool_calls = [
        {
            "name": "click",
            "args": {
                "x": 0.5,
                "y": 0.5,
                "screen": "main_menu",
                "confidence": 0.9,
                "reason": "Multiplayer",
            },
        }
    ]
    model = MagicMock()
    model.bind_tools.return_value.invoke.return_value = response
    agent = LangChainVisionAgent(chat_model=model, debug_dir=tmp_path)

    with caplog.at_level(logging.INFO, logger="src.minecraft.vision"):
        agent.decide(_image(), "main_menu", "pico_limbo", "127.0.0.1:25565", {"click"})

    screenshots = list(tmp_path.glob("*_navigation.png"))
    assert len(screenshots) == 1
    with Image.open(screenshots[0]) as saved:
        assert saved.size == (100, 50)
    assert "click" in caplog.text
    assert "main_menu" in caplog.text


def test_agent_saves_assessment_debug_artifacts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    response = MagicMock()
    response.content = (
        '{"in_game": true, "disconnect": false, "rendered": true, '
        '"observed_text": "PICO_LIMBO_OK", "confidence": 0.9}'
    )
    model = MagicMock()
    model.invoke.return_value = response
    agent = LangChainVisionAgent(chat_model=model, debug_dir=tmp_path)

    with caplog.at_level(logging.INFO, logger="src.minecraft.vision"):
        agent.assess(_image())

    screenshots = list(tmp_path.glob("*_assessment.png"))
    assert len(screenshots) == 1
    with Image.open(screenshots[0]) as saved:
        assert saved.size == (100, 50)
    assert "visual assessment" in caplog.text.lower()
    assert "in_game" in caplog.text


def test_agent_rejects_empty_response() -> None:
    response = MagicMock()
    response.tool_calls = []
    response.content = ""
    model = MagicMock()
    model.bind_tools.return_value.invoke.return_value = response
    agent = LangChainVisionAgent(chat_model=model)

    with pytest.raises(VisionError, match="no tool call"):
        agent.decide(
            _image(), "main_menu", "pico_limbo", "127.0.0.1:25565", {"click", "wait"}
        )


def test_agent_defers_credentials_until_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.minecraft.vision.load_local_env", lambda: None)
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = LangChainVisionAgent()

    with pytest.raises(VisionError, match="API_KEY"):
        agent.decide(_image(), "main_menu", "pico_limbo", "127.0.0.1:25565", {"wait"})


def test_agent_normalizes_gateway_v1_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.minecraft.vision.load_local_env", lambda: None)
    with patch("langchain_openai.ChatOpenAI") as chat_model:
        agent = LangChainVisionAgent(
            base_url="https://litellm.quozul.dev/v1/",
            api_key="test-key",
            model="openai/gpt-6.1-terra",
        )
        agent._get_model()

    assert chat_model.call_args.kwargs["base_url"] == "https://litellm.quozul.dev/v1"


def test_agent_rejects_invalid_visual_assessment_types() -> None:
    response = MagicMock()
    response.content = (
        '{"in_game": "false", "disconnect": false, "rendered": true, '
        '"observed_text": "PICO_LIMBO_OK", "confidence": 0.9}'
    )
    model = MagicMock()
    model.invoke.return_value = response
    agent = LangChainVisionAgent(chat_model=model)

    with pytest.raises(VisionError, match="in_game"):
        agent.assess(_image())


def test_agent_rejects_out_of_range_visual_confidence() -> None:
    response = MagicMock()
    response.content = (
        '{"in_game": true, "disconnect": false, "rendered": true, '
        '"observed_text": "PICO_LIMBO_OK", "confidence": 1.5}'
    )
    model = MagicMock()
    model.invoke.return_value = response
    agent = LangChainVisionAgent(chat_model=model)

    with pytest.raises(VisionError, match="confidence"):
        agent.assess(_image())


def test_add_server_screen_label_allows_typing() -> None:
    assert "type" in VisionNavigator._allowed_tools("Add Server screen")


def test_navigator_handles_accessibility_then_reaches_join() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        _action(screen="accessibility"),
        _action(screen="main_menu"),
        _action(screen="server_list"),
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 10, "y": 20, "width": 100, "height": 50},
    )
    input_controller = MagicMock()
    navigator = VisionNavigator(
        agent, input_controller, capture, sleep=lambda _: None, transition_timeout=0
    )

    result = navigator.navigate(
        "window", server_name="pico_limbo", server_address="127.0.0.1:25565"
    )

    assert result.join_initiated is True
    assert result.reached_multiplayer is True
    assert input_controller.click.call_count == 4
    assert agent.decide.call_count == 4


def test_navigator_can_type_server_fields_when_adding_server() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        _action(screen="server_list"),
        _action(tool="type", screen="add_server", text="pico_limbo"),
        _action(tool="key", screen="add_server", key="enter"),
        _action(screen="server_list"),
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    input_controller = MagicMock()
    navigator = VisionNavigator(
        agent, input_controller, capture, sleep=lambda _: None, transition_timeout=0
    )

    result = navigator.navigate(
        "window", server_name="pico_limbo", server_address="127.0.0.1:25565"
    )

    assert result.join_initiated is True
    input_controller.type_text.assert_called_once_with("pico_limbo")
    input_controller.key.assert_called_once_with("enter")


def test_navigator_executes_add_server_batch_in_order() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        _action(screen="add_server"),
        (
            _action(screen="add_server", x=0.5, y=0.4),
            _action(
                tool="type",
                screen="add_server",
                text="127.0.0.1:25565",
            ),
            _action(screen="add_server", x=0.5, y=0.8),
        ),
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    input_controller = MagicMock()
    navigator = VisionNavigator(
        agent, input_controller, capture, sleep=lambda _: None, transition_timeout=0
    )

    result = navigator.navigate("window")

    assert result.join_initiated is True
    assert len(result.actions) == 5
    input_controller.type_text.assert_called_once_with("127.0.0.1:25565")
    assert input_controller.click.call_count == 4


def test_navigator_executes_server_selection_and_join_batch() -> None:
    agent = MagicMock()
    agent.decide.return_value = (
        _action(screen="server_list", x=0.3, y=0.35),
        _action(screen="join_server", x=0.19, y=0.83),
    )
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    input_controller = MagicMock()
    navigator = VisionNavigator(
        agent, input_controller, capture, sleep=lambda _: None, transition_timeout=0
    )

    result = navigator.navigate("window")

    assert result.join_initiated is True
    assert input_controller.click.call_count == 2
    assert agent.decide.call_count == 1


def test_navigator_can_click_done_from_server_address_field() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        _action(screen="server_list"),
        _action(tool="type", screen="server_address", text="127.0.0.1:25565"),
        _action(screen="server_address"),
        _action(screen="server_list"),
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    input_controller = MagicMock()
    navigator = VisionNavigator(
        agent, input_controller, capture, sleep=lambda _: None, transition_timeout=0
    )

    result = navigator.navigate("window")

    assert result.join_initiated is True
    input_controller.type_text.assert_called_once_with("127.0.0.1:25565")
    assert input_controller.click.call_count == 4


def test_navigator_default_allows_twenty_turns() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        *[
            _action(tool="wait", screen=f"waiting_{index}", seconds=0.0)
            for index in range(19)
        ],
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    navigator = VisionNavigator(
        agent,
        MagicMock(),
        capture,
        sleep=lambda _: None,
        transition_timeout=0,
    )

    result = navigator.navigate("window")

    assert result.join_initiated is True
    assert agent.decide.call_count == 20


def test_navigator_standardizes_zero_second_wait() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        _action(tool="wait", screen="main_menu", seconds=0.0),
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    sleeps: list[float] = []
    navigator = VisionNavigator(
        agent,
        MagicMock(),
        capture,
        sleep=sleeps.append,
        transition_timeout=0,
    )

    result = navigator.navigate("window")

    assert result.join_initiated is True
    assert sleeps == [0.1]


@pytest.mark.parametrize(
    "screen",
    [
        "connected_to_picolimbo_with_welcome_banner_and_movement_tutorial_visible",
        "picolimbo_welcome_screen_after_joining,_with_movement_tutorial_overlay",
    ],
)
def test_navigator_recognizes_connected_game_screen(screen: str) -> None:
    agent = MagicMock()
    agent.decide.return_value = _action(
        tool="wait",
        screen=screen,
        seconds=30.0,
    )
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )

    result = VisionNavigator(
        agent,
        MagicMock(),
        capture,
        sleep=lambda _: None,
        transition_timeout=0,
    ).navigate("window")

    assert result.join_initiated is True
    assert agent.decide.call_count == 1


def test_navigator_stops_without_executing_after_join_is_observed() -> None:
    agent = MagicMock()
    agent.decide.return_value = _action(screen="main_menu")
    input_controller = MagicMock()
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    should_stop = MagicMock(side_effect=[False, True])

    result = VisionNavigator(
        agent,
        input_controller,
        capture,
        sleep=lambda _: None,
        transition_timeout=0,
    ).navigate("window", should_stop=should_stop)

    assert result.join_initiated is True
    input_controller.click.assert_not_called()


def test_navigator_rejects_disconnect_screen() -> None:
    agent = MagicMock()
    agent.decide.return_value = _action(tool="wait", screen="disconnect")
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )

    with pytest.raises(NavigationError, match="disconnect"):
        VisionNavigator(
            agent, MagicMock(), capture, sleep=lambda _: None, transition_timeout=0
        ).navigate("window")


def test_navigator_continues_through_join_server() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        _action(screen="main_menu"),
        _action(screen="server_list"),
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    input_controller = MagicMock()
    navigator = VisionNavigator(
        agent, input_controller, capture, sleep=lambda _: None, transition_timeout=0
    )

    result = navigator.navigate("window")

    assert result.join_initiated is True
    assert result.reached_multiplayer is True
    assert input_controller.click.call_count == 3


def test_navigator_wait_on_multiplayer_does_not_finish_navigation() -> None:
    agent = MagicMock()
    agent.decide.side_effect = [
        _action(tool="wait", screen="multiplayer"),
        _action(screen="server_list"),
        _action(screen="join_server"),
    ]
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    navigator = VisionNavigator(
        agent, MagicMock(), capture, sleep=lambda _: None, transition_timeout=0
    )

    result = navigator.navigate("window")

    assert result.join_initiated is True
    assert agent.decide.call_count == 3


def test_navigator_allows_repeated_waits_until_join_is_observed() -> None:
    agent = MagicMock()
    agent.decide.return_value = _action(tool="wait", screen="loading", seconds=0.0)
    capture = MagicMock()
    capture.capture.return_value = (
        _image(),
        {"x": 0, "y": 0, "width": 100, "height": 50},
    )
    navigator = VisionNavigator(
        agent,
        MagicMock(),
        capture,
        sleep=lambda _: None,
        transition_timeout=0,
        max_turns=5,
    )

    result = navigator.navigate(
        "window", should_stop=lambda: agent.decide.call_count >= 4
    )

    assert result.join_initiated is True
    assert agent.decide.call_count == 4
