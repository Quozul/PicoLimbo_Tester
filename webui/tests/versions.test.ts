import assert from "node:assert/strict"
import test from "node:test"
import {
  getVersionGroups,
  groupVersions,
  type MinecraftVersion,
} from "../src/lib/versions.ts"

const versions: MinecraftVersion[] = [
  {
    major: 26,
    minor: 2,
    patch: 0,
    protocol_version: 776,
    label: "26.2",
    warning: null,
  },
  {
    major: 1,
    minor: 8,
    patch: 0,
    protocol_version: 47,
    label: "1.8",
    warning: null,
  },
  {
    major: 1,
    minor: 7,
    patch: 2,
    protocol_version: 4,
    label: "1.7.2",
    warning: null,
  },
  {
    major: 1,
    minor: 8,
    patch: 1,
    protocol_version: 47,
    label: "1.8.1",
    warning: { only_with_proxy: "velocity" },
  },
]

test("groups versions and sorts groups numerically", () => {
  const grouped = groupVersions(versions)

  assert.deepEqual(
    grouped["1.8"].map((version) => version.label),
    ["1.8", "1.8.1"]
  )
  assert.equal(grouped["1.8"][1].warning?.only_with_proxy, "velocity")
  assert.deepEqual(getVersionGroups(grouped), ["1.7", "1.8", "26.2"])
})

test("handles an empty version list", () => {
  const grouped = groupVersions([])

  assert.deepEqual(grouped, {})
  assert.deepEqual(getVersionGroups(grouped), [])
})
