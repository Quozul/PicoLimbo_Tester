import { z } from "zod"
import type { MinecraftVersion } from "./versions"

// ─── Zod Schemas ───────────────────────────────────────────────────────────────

export const JobCreateSchema = z.object({
  repo_url: z
    .string()
    .url()
    .optional()
    .default("https://github.com/Quozul/PicoLimbo.git"),
  ref: z.string().min(1).optional().default("master"),
  versions: z.array(z.string()).nullable().optional(),
  proxy: z.string().optional().default("none"),
  forwarding_method: z.string().optional().default("modern"),
  plugins: z.array(z.string()).optional(),
  login_wait_timeout: z.number().int().positive().optional().default(30),
  schematic_file: z.string().nullable().optional(),
  view_distance: z.number().int().positive().nullable().optional(),
})

export const TestResultSchema = z.object({
  version: z.string(),
  passed: z.boolean(),
  screenshot_path: z.string().nullable().optional(),
  duration_seconds: z.number().nullable().optional(),
  error: z.string().nullable().optional(),
})

export const JobInfoSchema = z.object({
  job_id: z.string(),
  status: z.enum(["queued", "building", "testing", "finished", "failed"]),
  repo_url: z.string(),
  ref: z.string(),
  owner: z.string(),
  commit_hash: z.string(),
  current_step: z.string().nullable().optional(),
  versions: z.array(z.string()),
  test_results: z.record(z.string(), TestResultSchema),
  artifact_path: z.string().nullable().optional(),
  error_message: z.string().nullable().optional(),
  eta_seconds: z.number().nullable().optional(),
  created_at: z.string(),
  updated_at: z.string(),
  plugins: z.array(z.string()).optional(),
  login_wait_timeout: z.number().int().positive().optional().default(30),
  schematic_file: z.string().nullable().optional(),
  view_distance: z.number().int().positive().nullable().optional(),
})

export const VersionWarningSchema = z.object({
  only_with_proxy: z.enum(["none", "velocity", "bungeecord"]).nullable(),
})

export const MinecraftVersionSchema = z.object({
  major: z.number().int(),
  minor: z.number().int(),
  patch: z.number().int(),
  protocol_version: z.number().int(),
  label: z.string(),
  warning: VersionWarningSchema.nullable().optional(),
})

export type JobCreateInput = z.infer<typeof JobCreateSchema>

export const ProxyOptions = [
  { value: "none", label: "None" },
  { value: "velocity", label: "Velocity" },
] as const
export type JobInfo = z.infer<typeof JobInfoSchema>
export type TestResult = z.infer<typeof TestResultSchema>

// ─── API Client ────────────────────────────────────────────────────────────────

const API_BASE = import.meta.env.VITE_API_URL || ""

async function request<T>(
  _method: string,
  path: string,
  options?: RequestInit
): Promise<T> {
  const url = `${API_BASE}${path}`
  const response = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options?.headers,
    },
  })

  if (!response.ok) {
    const errorBody = await response.json().catch(() => ({}))
    throw new Error(errorBody.detail || `API error: ${response.status}`)
  }

  const data = await response.json()
  return data
}

// ─── Endpoints ─────────────────────────────────────────────────────────────────

/**
 * GET /versions
 * List all Minecraft versions supported by the API.
 */
export async function listVersions(): Promise<MinecraftVersion[]> {
  const data = await request<unknown>("GET", "/versions")
  return z.array(MinecraftVersionSchema).parse(data)
}

/**
 * POST /jobs
 * Create a new build and test job.
 */
export async function createJob(input: JobCreateInput): Promise<JobInfo> {
  const parsed = JobCreateSchema.parse(input)
  const data = await request<JobInfo>("POST", "/jobs", {
    method: "POST",
    body: JSON.stringify(parsed),
  })
  return JobInfoSchema.parse(data)
}

/**
 * GET /jobs
 * List all jobs, optionally filtered by status.
 */
export async function listJobs(options?: {
  status?: string
  limit?: number
}): Promise<JobInfo[]> {
  const params = new URLSearchParams()
  if (options?.status) params.set("status", options.status)
  if (options?.limit) params.set("limit", String(options.limit))
  const query = params.toString() ? `?${params}` : ""
  const data = await request<JobInfo[]>(`GET`, `/jobs${query}`)
  return data.map((j) => JobInfoSchema.parse(j))
}

/**
 * POST /jobs/{job_id}/retry
 * Retry a failed or finished build.
 */
export async function retryJob(jobId: string): Promise<JobInfo> {
  const data = await request<JobInfo>(`POST`, `/jobs/${jobId}/retry`, {
    method: "POST",
  })
  return JobInfoSchema.parse(data)
}

/**
 * POST /plugins/upload
 * Upload a Velocity plugin .jar file.
 */
export async function uploadPlugin(
  file: File
): Promise<{ name: string; status: string }> {
  const formData = new FormData()
  formData.append("plugin", file)
  const url = `${API_BASE}/plugins/upload`
  const response = await fetch(url, {
    method: "POST",
    body: formData,
  })

  if (!response.ok) {
    const errorBody = await response.json().catch(() => ({}))
    throw new Error(errorBody.detail || `Upload error: ${response.status}`)
  }

  return response.json()
}

/**
 * GET /plugins
 * List all uploaded plugins.
 */
export async function listPlugins(): Promise<
  { name: string; status: string }[]
> {
  const data = await request<{ name: string; status: string }[]>(
    "GET",
    "/plugins"
  )
  return data
}

/**
 * DELETE /plugins/{name}
 * Delete an uploaded plugin.
 */
export async function deletePlugin(
  name: string
): Promise<{ deleted: boolean }> {
  const data = await request<{ deleted: boolean }>(`DELETE`, `/plugins/${name}`)
  return data
}

/**
 * POST /schematics/upload
 * Upload a PicoLimbo world schematic .schem file.
 */
export async function uploadSchematic(
  file: File
): Promise<{ name: string; status: string }> {
  const formData = new FormData()
  formData.append("schematic", file)
  const url = `${API_BASE}/schematics/upload`
  const response = await fetch(url, {
    method: "POST",
    body: formData,
  })

  if (!response.ok) {
    const errorBody = await response.json().catch(() => ({}))
    throw new Error(errorBody.detail || `Upload error: ${response.status}`)
  }

  return response.json()
}

/**
 * GET /schematics
 * List all uploaded schematics.
 */
export async function listSchematics(): Promise<
  { name: string; status: string }[]
> {
  const data = await request<{ name: string; status: string }[]>(
    "GET",
    "/schematics"
  )
  return data
}

/**
 * DELETE /schematics/{name}
 * Delete an uploaded schematic.
 */
export async function deleteSchematic(
  name: string
): Promise<{ deleted: boolean }> {
  const data = await request<{ deleted: boolean }>(
    `DELETE`,
    `/schematics/${name}`
  )
  return data
}

/**
 * GET /health
 * Health check.
 */
export async function healthCheck(): Promise<{ status: string }> {
  return request<{ status: string }>("GET", "/health")
}
