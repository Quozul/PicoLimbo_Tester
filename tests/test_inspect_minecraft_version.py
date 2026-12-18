import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest

SCRIPT_PATH = (
    Path(__file__).parents[1]
    / ".agents/skills/add-minecraft-version/scripts/inspect_minecraft_version.py"
)


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "inspect_minecraft_version", SCRIPT_PATH
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_jar(embedded: dict[str, Any]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as jar:
        jar.writestr("version.json", json.dumps(embedded))
    return buffer.getvalue()


def make_payloads(
    version: str,
    jar: bytes,
    *,
    sha1: str | None = None,
) -> tuple[ModuleType, dict[str, bytes], str]:
    module = load_script()
    metadata_url = f"https://example.test/{version}.json"
    client_url = "https://example.test/client.jar"
    manifest = {
        "versions": [
            {"id": version, "type": "release", "url": metadata_url},
        ]
    }
    metadata = {
        "downloads": {
            "client": {
                "url": client_url,
                "sha1": sha1 or hashlib.sha1(jar).hexdigest(),
            }
        },
        "javaVersion": {"majorVersion": 25, "component": "java-runtime-test"},
    }
    payloads = {
        module.MANIFEST_URL: json.dumps(manifest).encode(),
        metadata_url: json.dumps(metadata).encode(),
        client_url: jar,
    }
    return module, payloads, metadata_url


def test_inspect_version_reads_protocol_from_client_jar(tmp_path: Path) -> None:
    version = "26.4.1"
    jar = make_jar({"id": version, "protocol_version": 779})
    module, payloads, _ = make_payloads(version, jar)

    def fake_read_url(url: str, timeout: int = 30) -> bytes:
        return payloads[url]

    with patch.object(module, "read_url", side_effect=fake_read_url):
        result = module.inspect_version(version, tmp_path)

    jar_path = tmp_path / f"minecraft-{version}-client.jar"
    assert result == {
        "version": version,
        "protocol_version": 779,
        "javaVersion": {"majorVersion": 25, "component": "java-runtime-test"},
        "jar": str(jar_path),
    }
    assert jar_path.read_bytes() == jar


def test_inspect_version_rejects_sha1_mismatch(tmp_path: Path) -> None:
    version = "26.4.1"
    jar = make_jar({"id": version, "protocol_version": 779})
    module, payloads, _ = make_payloads(version, jar, sha1="0" * 40)

    def fake_read_url(url: str, timeout: int = 30) -> bytes:
        return payloads[url]

    with patch.object(module, "read_url", side_effect=fake_read_url):
        with pytest.raises(ValueError, match="SHA-1"):
            module.inspect_version(version, tmp_path)

    assert not (tmp_path / f"minecraft-{version}-client.jar").exists()
