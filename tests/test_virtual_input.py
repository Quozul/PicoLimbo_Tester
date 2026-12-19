"""Tests for virtual keyboard input used by vision navigation."""

from unittest.mock import call, patch

from src.minecraft.input import VirtualInputController


def test_key_uses_xdotool_key() -> None:
    controller = VirtualInputController()
    with patch("src.minecraft.input.subprocess.run") as run:
        controller.key("enter")
    run.assert_called_once_with(["xdotool", "key", "enter"], capture_output=True)


def test_type_text_uses_argument_list_not_shell() -> None:
    controller = VirtualInputController()
    with patch("src.minecraft.input.subprocess.run") as run:
        controller.type_text("pico_limbo")
    run.assert_called_once_with(
        ["xdotool", "type", "--clearmodifiers", "--", "pico_limbo"],
        capture_output=True,
    )


def test_type_text_activates_target_window_first() -> None:
    controller = VirtualInputController()
    controller.set_window("123")
    with (
        patch("src.minecraft.input.subprocess.run") as run,
        patch("src.minecraft.input.time.sleep"),
    ):
        controller.type_text("127.0.0.1:25565")

    assert run.call_args_list == [
        call(["xdotool", "windowactivate", "--sync", "123"], capture_output=True),
        call(
            ["xdotool", "type", "--clearmodifiers", "--", "127.0.0.1:25565"],
            capture_output=True,
        ),
    ]


def test_click_activates_target_window_first() -> None:
    controller = VirtualInputController()
    controller.set_window("123")
    with (
        patch("src.minecraft.input.subprocess.run") as run,
        patch("src.minecraft.input.time.sleep"),
    ):
        controller.click(10, 20)

    assert run.call_args_list[0] == call(
        ["xdotool", "windowactivate", "--sync", "123"], capture_output=True
    )
