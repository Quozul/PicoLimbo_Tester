/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react"
import { listVersions } from "@/lib/api"
import {
  getVersionGroups,
  groupVersions,
  type MinecraftVersion,
} from "@/lib/versions"

interface VersionsContextValue {
  versions: MinecraftVersion[]
  groupedVersions: Record<string, MinecraftVersion[]>
  versionGroups: string[]
  allVersionLabels: string[]
  loading: boolean
  error: string | null
}

const VersionsContext = createContext<VersionsContextValue | null>(null)

export function VersionsProvider({ children }: { children: ReactNode }) {
  const [versions, setVersions] = useState<MinecraftVersion[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    listVersions()
      .then((list) => {
        if (cancelled) return
        setVersions(list)
        setLoading(false)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        setError(err instanceof Error ? err.message : "Failed to load versions")
        setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const groupedVersions = useMemo(() => groupVersions(versions), [versions])
  const versionGroups = useMemo(
    () => getVersionGroups(groupedVersions),
    [groupedVersions]
  )
  const allVersionLabels = useMemo(
    () => versions.map((version) => version.label),
    [versions]
  )
  const value = useMemo<VersionsContextValue>(
    () => ({
      versions,
      groupedVersions,
      versionGroups,
      allVersionLabels,
      loading,
      error,
    }),
    [versions, groupedVersions, versionGroups, allVersionLabels, loading, error]
  )

  return (
    <VersionsContext.Provider value={value}>
      {children}
    </VersionsContext.Provider>
  )
}

export function useVersions(): VersionsContextValue {
  const context = useContext(VersionsContext)
  if (!context) {
    throw new Error("useVersions must be used within VersionsProvider")
  }
  return context
}
