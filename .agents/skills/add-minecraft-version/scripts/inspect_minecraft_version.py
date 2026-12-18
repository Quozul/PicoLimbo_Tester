#!/usr/bin/env python3
"""Download a Mojang client JAR and report its embedded protocol version."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any
from urllib.request import urlopen

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
DEFAULT_OUTPUT_DIR = Path("/tmp/opencode")


def read_url(url: str, timeout: int = 30) -> bytes:
    with urlopen(url, timeout=timeout) as response:
        return response.read()


def read_json(url: str) -> dict[str, Any]:
    return json.loads(read_url(url))


def read_embedded_version(jar_path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(jar_path) as jar:
            return json.loads(jar.read("version.json"))
    except KeyError as exc:
        raise ValueError(f"{jar_path} does not contain version.json") from exc


def inspect_version(
    version: str,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> dict[str, Any]:
    manifest = read_json(MANIFEST_URL)
    entries = [
        entry
        for entry in manifest["versions"]
        if entry["id"] == version and entry["type"] == "release"
    ]
    if len(entries) != 1:
        raise ValueError(f"Expected one release entry for {version}")

    metadata = read_json(entries[0]["url"])
    client = metadata["downloads"]["client"]
    payload = read_url(client["url"], timeout=120)
    actual_sha1 = hashlib.sha1(payload).hexdigest()
    if actual_sha1 != client["sha1"]:
        raise ValueError("Client JAR SHA-1 mismatch")

    output_dir.mkdir(parents=True, exist_ok=True)
    jar_path = output_dir / f"minecraft-{version}-client.jar"
    jar_path.write_bytes(payload)
    embedded = read_embedded_version(jar_path)
    if embedded.get("id") != version:
        raise ValueError("JAR version.json id does not match the requested version")

    protocol = embedded.get("protocol_version")
    if type(protocol) is not int or protocol <= 0:
        raise ValueError("Invalid protocol_version in version.json")

    return {
        "version": version,
        "protocol_version": protocol,
        "javaVersion": metadata.get("javaVersion"),
        "jar": str(jar_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="Minecraft release ID, for example 1.21.11")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for the downloaded client JAR",
    )
    args = parser.parse_args(argv)
    result = inspect_version(args.version, args.output_dir)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
