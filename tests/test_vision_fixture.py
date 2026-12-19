"""Validate the built-in visual marker schematic."""

from pathlib import Path

import nbtlib


def test_builtin_fixture_contains_visible_marker_sign() -> None:
    path = Path(__file__).resolve().parent.parent / "fixtures" / "vision_marker.schem"
    schematic = nbtlib.load(path)

    assert schematic["Version"] == 2
    assert schematic["Width"] == 1
    assert schematic["Height"] == 3
    assert schematic["Length"] == 4
    assert "minecraft:oak_sign[rotation=8,waterlogged=false]" in schematic["Palette"]
    assert any(
        "PICO_LIMBO_OK"
        in [str(message) for message in entity["front_text"]["messages"]]
        and list(entity["Pos"]) == [0, 2, 3]
        for entity in schematic["BlockEntities"]
    )
