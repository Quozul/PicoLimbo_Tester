---
name: add-minecraft-version
description: Add and validate a new Minecraft release client in PicoLimbo Tester. Use when the user asks to support, test, list, or select a new Minecraft version, update the backend ALL_VERSIONS or VERSION_WARNINGS, or change API-driven web UI version selection; includes Mojang metadata and client-JAR protocol lookup, the versions API, React data flow, runtime checks, and tests.
compatibility: Requires network access to Mojang for metadata and JAR downloads; Python/uv and pytest for backend checks; Node/npm for web UI checks; unzip, and javap only for fallback JAR inspection.
---

# Add a Minecraft version

Use this workflow for a numeric **release** version such as `1.21.11` or `26.4.1`.
The current `Version` model accepts one to three numeric components. If the requested
ID is a snapshot, release candidate, or has a non-numeric or four-component form, ask
the user before changing the model.

## 1. Inspect the project and preserve existing work

- Read `AGENTS.md` and check `git status` before editing.
- Read `src/versions.py`, `src/main.py`, `src/models.py`,
  `webui/src/lib/api.ts`, `webui/src/components/VersionsProvider.tsx`,
  `webui/src/lib/versions.ts`, and `tests/test_versions.py`.
- Check `README.md` for hard-coded supported-version counts or ranges, and check
  `Dockerfile` plus `src/infrastructure/minecraft_launcher.py` for runtime setup.
- Determine the exact requested Mojang version ID. Do not substitute the latest
  release when the user named a different version.

## 2. Fetch Mojang metadata and read the protocol number

Start with Mojang's version manifest:

```text
https://piston-meta.mojang.com/mc/game/version_manifest_v2.json
```

Find the entry whose `id` is the requested release and whose `type` is `release`.
Fetch that entry's `url`; do not construct a version-metadata URL by guessing.
The response contains `downloads.client.url`, `downloads.client.sha1`, and
`javaVersion`.

The bundled inspector downloads the client JAR into `/tmp/opencode`, verifies its
SHA-1, and reads the protocol number from the JAR's `version.json`. From the repository
root, run it with the requested release ID:

```bash
python .agents/skills/add-minecraft-version/scripts/inspect_minecraft_version.py X.Y.Z
```

Use `--output-dir` to choose a different download directory. The command prints the
version, protocol number, Java metadata, and JAR path as JSON.

`version.json` is the preferred source because it also works when the client's
class names are obfuscated. Do not confuse `protocol_version` with `world_version`,
`pack_version`, or a data/version format number. Keep the downloaded JAR and metadata
out of the repository.

If a client does not contain `version.json`, inspect its constants with a JDK:

```bash
javap -classpath /tmp/opencode/minecraft-X.Y.Z-client.jar -constants net.minecraft.SharedConstants
```

For a release, use `RELEASE_NETWORK_PROTOCOL_VERSION` when present, or the legacy
`PROTOCOL_VERSION` when present. Never use `SNAPSHOT_NETWORK_PROTOCOL_VERSION`,
`WORLD_VERSION`, or a data-pack version. If the class is absent or obfuscated and no
`version.json` is available, use the version's mappings or ask the user rather than
guessing a protocol number.

## 3. Check launcher and Java compatibility

- Record `javaVersion.majorVersion` and `javaVersion.component` from the version
  metadata.
- `MinecraftLauncher` delegates installation to `minecraft-launcher-lib`; that library
  can install the requested Java runtime component. Verify this during a real client
  smoke test, especially for a newly introduced runtime component.
- If the installed launcher library cannot resolve or install the version/runtime,
  ask the user before changing `pyproject.toml`, `uv.lock`, or `Dockerfile`.
- Do not start the API or make network calls from unit tests.

## 4. Write the failing test first

Add focused cases before implementing the version:

- Add the new label to `test_all_versions_contains_expected_entries` in
  `tests/test_versions.py`.
- Assert that the new `ALL_VERSIONS` entry has the protocol number read from the JAR.
  Check the protocol separately because `Version` equality intentionally ignores it.
- Add a `GET /versions` assertion in `tests/test_api.py` for the new label and protocol,
  plus its warning metadata if it has a known warning.

Run the tests and confirm they fail because the version is not registered yet:

```bash
uv run pytest tests/test_versions.py
uv run pytest tests/test_api.py -k ListVersions
```

## 5. Register the version in the API source of truth

In `src/versions.py`, insert an entry into `ALL_VERSIONS` in ascending numeric
`(major, minor, patch)` order, using the integer constructor and the verified protocol:

```python
Version(major=MAJOR, minor=MINOR, patch=PATCH, protocol_version=PROTOCOL)
```

Replace the placeholders with the actual values. Do not use `Version.from_string`
for this registration because it leaves `protocol_version` at its default of `0`.
`PROTOCOL_VERSIONS` is derived from `ALL_VERSIONS`; do not edit it manually.

If the new version has a known compatibility warning, add it to `VERSION_WARNINGS`
in `src/versions.py` using the API field names, for example:

```python
"MAJOR.MINOR[PATCH]": {"only_with_proxy": "velocity"},
```

Use `None` for a general warning. Do not invent warning metadata for a new version.
The `GET /versions` endpoint in `src/main.py` serializes both constants. Do not add
version objects to `webui/src/lib/versions.ts`: the React app fetches `listVersions()`
from `webui/src/lib/api.ts`, and `VersionsProvider` derives the groups and labels from
that response.

Use the same label as `str(Version)`: omit `.0` when `patch` is zero, otherwise include
the patch component. No additional backend registration is needed: job orchestration
already consumes `ALL_VERSIONS` or the requested version strings.

Update hard-coded counts or upper bounds in `README.md` when they are affected so the
documentation does not contradict the registered lists.

## 6. Validate and smoke-test

Run the focused and full backend tests, then the formatter check:

```bash
uv run pytest tests/test_versions.py
uv run pytest tests/test_api.py -k ListVersions
uv run pytest
uv run black --check src/versions.py tests/test_versions.py
```

Run the web UI checks from `webui/`:

```bash
npm test
npm run typecheck
npm run lint
npm run build
```

Report any pre-existing lint or formatting failures separately; do not rewrite
unrelated code to make those checks pass.

If the environment supports it, run one real-client integration test for only the new
version. Confirm that the required Java runtime installs, the client reaches the main
menu, and the multiplayer connection succeeds. This is an integration check, not a
unit test. Inspect `src/application/test_service.py` and `src/config.py` if the new
client has a different menu layout; write tests before changing click coordinates or
reference images, and ask the user before making version-specific UI changes.

Report the verified protocol number, files changed, checks run, and any integration
check that could not be run.
