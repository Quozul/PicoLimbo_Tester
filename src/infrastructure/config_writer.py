"""Anti-corruption layer for configuration file generation.

Wraps nbtlib for NBT files, handles file I/O with shared helpers,
and provides TOML serialization (via tomli-w if available, otherwise
manual fallback).

Replaces direct nbtlib, TOML, and file I/O in env.py and velocity.py.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Sequence

from nbtlib import Compound as NbtCompound
from nbtlib import File as NbtFile
from nbtlib import List as NbtList
from nbtlib import String as NbtString
from nbtlib import Byte as NbtByte

from ..versions import Version

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Option definitions — data-driven mapping
# ---------------------------------------------------------------------------

# Each entry: (option_name, value, introduced_version)
_OPTION_DEFINITIONS: list[tuple[str, str, tuple[int, ...]]] = [
    ("skipMultiplayerWarning", "true", (1, 15, 2)),
    ("tutorialStep", "none", (1, 12, 0)),
    ("joinedFirstServer", "true", (1, 16, 4)),
]

# ---------------------------------------------------------------------------
# Server entry data class
# ---------------------------------------------------------------------------


class ServerEntry:
    """A single server entry for servers.dat."""

    __slots__ = ("_address", "_ip", "_name", "_hidden")

    def __init__(
        self,
        ip: str | None = None,
        name: str = "Minecraft Server",
        hidden: bool = False,
        address: str | None = None,
    ) -> None:
        """Create a server entry.

        Args:
            ip: Server IP address (optional if *address* is provided).
            name: Server display name.
            hidden: Whether the server is hidden.
            address: Full address string (e.g. ``"127.0.0.1:25565"``).
                     If provided, *ip* is derived from it.
        """
        self._name = name
        self._hidden = hidden

        if address is not None:
            self._address = address
            # Parse IP from address (strip port if present)
            if ":" in address:
                self._ip = address.rsplit(":", 1)[0]
            else:
                self._ip = address
        else:
            self._address = ip or ""
            self._ip = ip or ""

    @property
    def ip(self) -> str:
        """Server IP address."""
        return self._ip

    @property
    def name(self) -> str:
        """Server display name."""
        return self._name

    @property
    def hidden(self) -> bool:
        """Whether the server is hidden."""
        return self._hidden

    @property
    def address(self) -> str:
        """Full address string."""
        return self._address

    @classmethod
    def from_tuple(cls, data: tuple[str, str, bool]) -> ServerEntry:
        """Create from (ip, name, hidden) tuple."""
        return cls(ip=data[0], name=data[1], hidden=data[2])

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ServerEntry:
        """Create from a dict with ip/name/hidden keys."""
        return cls(
            ip=data.get("ip"),
            name=data.get("name", "Minecraft Server"),
            hidden=data.get("hidden", False),
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _ensure_parent_dir(path: Path) -> None:
    """Create parent directories for *path* if they don't exist."""
    parent = path.parent
    if parent and str(parent) != "":
        os.makedirs(parent, exist_ok=True)


def _version_gte(version: Version, target: tuple[int, ...]) -> bool:
    """Check if *version* is greater than or equal to *target*."""
    return (version.major, version.minor, version.patch) >= target


def _toml_escape(value: str) -> str:
    """Escape a string for TOML basic string (double-quoted)."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _toml_value(value: Any) -> str:
    """Convert a Python value to a TOML-literal string."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        items = ", ".join(_toml_value(v) for v in value)
        return f"[{items}]"
    if isinstance(value, str):
        return _toml_escape(value)
    return str(value)


def _manual_toml_dump(data: dict[str, Any], table_path: str = "") -> str:
    """Serialize a dict to a TOML string (fallback when tomli-w is unavailable).

    Emits valid TOML: scalar keys before sub-table headers, and sub-tables
    as dotted ``[table.path]`` headers at column zero (TOML requires table
    headers to start at the beginning of the line). Keys are emitted
    verbatim — callers are responsible for using the correct key style
    (kebab-case for Velocity, snake_case for PicoLimbo).
    """
    lines: list[str] = []

    if table_path:
        lines.append(f"[{table_path}]")

    # Scalar keys first — once a sub-table header is open, any further
    # keys would belong to that sub-table.
    for key, value in data.items():
        if not isinstance(value, dict):
            lines.append(f"{key} = {_toml_value(value)}")

    for key, value in data.items():
        if isinstance(value, dict):
            path = f"{table_path}.{key}" if table_path else key
            lines.append(_manual_toml_dump(value, path))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# PicoLimbo server.toml
# ---------------------------------------------------------------------------

# Default view distance in chunks (matches PicoLimbo's built-in default)
DEFAULT_VIEW_DISTANCE = 2


def build_server_config(
    schematic_file: str | None = None,
    view_distance: int | None = None,
    bind: str | None = None,
    spawn_position: tuple[float, float, float] | None = None,
    spawn_rotation: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Build the configuration dict for PicoLimbo's ``server.toml``.

    Only the keys that differ from PicoLimbo's built-in defaults are
    emitted; omitted keys fall back to ``Config::default()`` on load.
    Note that ``[world.experimental]`` must always contain all three
    keys (``view_distance``, ``schematic_file``, ``lock_time``) because
    PicoLimbo defines no per-field defaults for that table.

    Args:
        schematic_file: Filename of a ``.schem`` to load at spawn,
            or ``None``/empty to disable schematic loading.
        view_distance: Number of chunks sent to clients.
            Defaults to :data:`DEFAULT_VIEW_DISTANCE`.
        bind: Socket address the server should bind to
            (e.g. ``"127.0.0.1:30066"``). Omitted when ``None``.
        spawn_position: Player spawn coordinates. Omitted when ``None``.
        spawn_rotation: Player spawn yaw and pitch. Omitted when ``None``.

    Returns:
        Dict serializable to TOML via :meth:`ConfigWriter.write_server_toml`.
    """
    config: dict[str, Any] = {}
    if bind is not None:
        config["bind"] = bind
    world: dict[str, Any] = {}
    if spawn_position is not None:
        world["spawn_position"] = list(spawn_position)
    if spawn_rotation is not None:
        world["spawn_rotation"] = list(spawn_rotation)
    world["experimental"] = {
        "view_distance": (
            view_distance if view_distance is not None else DEFAULT_VIEW_DISTANCE
        ),
        "schematic_file": schematic_file or "",
        "lock_time": False,
    }
    config["world"] = world
    return config


# ---------------------------------------------------------------------------
# ConfigWriter
# ---------------------------------------------------------------------------


class ConfigWriter:
    """Anti-corruption layer for configuration file generation.

    Wraps nbtlib for NBT files, handles file I/O with shared helpers,
    and provides TOML serialization.

    Args:
        version_support: A VersionSupport instance for version checks.
            Defaults to a fresh ``Version`` lookup.
    """

    def __init__(self, version: Version | None = None) -> None:
        self._version = version

    # -- servers.dat --------------------------------------------------------

    def write_servers_dat(
        self,
        output_path: Path,
        servers: Sequence[ServerEntry],
    ) -> None:
        """Write servers.dat using nbtlib.

        Args:
            output_path: Path to write the NBT file to.
            servers: Sequence of server entries to include.
        """
        logger.debug("Generating servers.dat with %d server(s)", len(servers))

        nbt_file = NbtFile(
            NbtCompound(
                {
                    "servers": NbtList[NbtCompound](
                        [
                            NbtCompound(
                                {
                                    "hidden": NbtByte(1 if s.hidden else 0),
                                    "ip": NbtString(s.address),
                                    "name": NbtString(s.name),
                                }
                            )
                            for s in servers
                        ]
                    )
                }
            )
        )

        _ensure_parent_dir(output_path)
        nbt_file.save(str(output_path))

        logger.debug("Wrote servers.dat to %s", output_path)

    # -- options.txt --------------------------------------------------------

    def write_options_txt(self, output_path: Path, version: Version) -> None:
        """Write options.txt with version-appropriate options.

        Args:
            output_path: Path to write the options file to.
            version: Minecraft version to determine supported options.
        """
        logger.debug("Generating options.txt for Minecraft %s", version)

        options: list[str] = []
        for option_name, option_value, introduced in _OPTION_DEFINITIONS:
            if _version_gte(version, introduced):
                logger.debug("  %s: %s", option_name, option_value)
                options.append(f"{option_name}:{option_value}")

        _ensure_parent_dir(output_path)
        with open(output_path, "w") as f:
            f.write("\n".join(options))

        logger.debug("Wrote %d options to %s", len(options), output_path)

    # -- velocity.toml ------------------------------------------------------

    def write_velocity_toml(self, output_path: Path, config: dict[str, Any]) -> None:
        """Write velocity.toml using tomli-w or manual fallback.

        Args:
            output_path: Path to write the TOML file to.
            config: Configuration dict to serialize.
        """
        logger.debug("Generating velocity.toml")
        self._write_toml(output_path, config)
        logger.debug("Wrote velocity.toml to %s", output_path)

    # -- server.toml (PicoLimbo) --------------------------------------------

    def write_server_toml(self, output_path: Path, config: dict[str, Any]) -> None:
        """Write PicoLimbo's server.toml using tomli-w or manual fallback.

        Args:
            output_path: Path to write the TOML file to.
            config: Configuration dict to serialize, typically produced
                by :func:`build_server_config`.
        """
        logger.debug("Generating PicoLimbo server.toml")
        self._write_toml(output_path, config)
        logger.debug("Wrote server.toml to %s", output_path)

    # -- shared TOML output ---------------------------------------------------

    def _write_toml(self, output_path: Path, data: dict[str, Any]) -> None:
        """Serialize *data* to *output_path* as TOML.

        Uses ``tomli_w`` when available, otherwise falls back to
        :func:`_manual_toml_dump`.
        """
        _ensure_parent_dir(output_path)

        try:
            import tomli_w

            with open(output_path, "wb") as f:
                tomli_w.dump(data, f)
        except ImportError:
            content = _manual_toml_dump(data)
            with open(output_path, "w") as f:
                f.write(content)
