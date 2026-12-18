export type ProxyType = "none" | "velocity" | "bungeecord"

export interface VersionWarning {
  only_with_proxy: ProxyType | null
}

export interface MinecraftVersion {
  major: number
  minor: number
  patch: number
  protocol_version: number
  label: string
  warning?: VersionWarning | null
}

export function groupVersions(
  versions: MinecraftVersion[]
): Record<string, MinecraftVersion[]> {
  return versions.reduce<Record<string, MinecraftVersion[]>>((acc, version) => {
    const group =
      version.major === 1
        ? `1.${version.minor}`
        : `${version.major}.${version.minor}`
    if (!acc[group]) acc[group] = []
    acc[group].push(version)
    return acc
  }, {})
}

export function getVersionGroups(
  groupedVersions: Record<string, MinecraftVersion[]>
): string[] {
  return Object.keys(groupedVersions).sort((a, b) => {
    const [aMajor, aMinor] = a.split(".").map(Number)
    const [bMajor, bMinor] = b.split(".").map(Number)
    if (aMajor !== bMajor) return aMajor - bMajor
    return aMinor - bMinor
  })
}
