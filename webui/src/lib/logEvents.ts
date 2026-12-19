export const LOG_SOURCES = ["picolimbo", "proxy", "minecraft", "app"] as const

export type LogSource = (typeof LOG_SOURCES)[number]

export interface LogEntry {
  source: LogSource
  message: string
}

export type LogMessage =
  | { type: "snapshot"; logs: LogEntry[] }
  | { type: "log"; entry: LogEntry }

export type LogsBySource = Record<LogSource, LogEntry[]>

export const emptyLogs: LogsBySource = {
  picolimbo: [],
  proxy: [],
  minecraft: [],
  app: [],
}

const MAX_LOG_ENTRIES = 1000
const API_BASE: string = import.meta.env?.VITE_API_URL || ""
const INITIAL_RECONNECT_DELAY_MS = 1000
const MAX_RECONNECT_DELAY_MS = 30000

type LogMessageHandler = (message: LogMessage) => void

let socket: WebSocket | null = null
let reconnectTimer: number | undefined
let reconnectDelayMs = INITIAL_RECONNECT_DELAY_MS
const handlers = new Set<LogMessageHandler>()

function parseLogEntry(value: unknown): LogEntry | null {
  if (typeof value !== "object" || value === null) return null
  const entry = value as Record<string, unknown>
  if (
    typeof entry.source !== "string" ||
    !LOG_SOURCES.includes(entry.source as LogSource) ||
    typeof entry.message !== "string"
  ) {
    return null
  }
  return { source: entry.source as LogSource, message: entry.message }
}

function parseLogMessage(value: unknown): LogMessage | null {
  if (typeof value !== "object" || value === null) return null
  const message = value as Record<string, unknown>
  if (message.type === "snapshot" && Array.isArray(message.logs)) {
    const logs = message.logs.map(parseLogEntry)
    if (logs.every((entry) => entry !== null)) {
      return { type: "snapshot", logs: logs as LogEntry[] }
    }
  }
  if (message.type === "log") {
    const entry = parseLogEntry(message.entry)
    if (entry !== null) return { type: "log", entry }
  }
  return null
}

function buildSocketUrl(): string {
  const base = API_BASE
    ? new URL(API_BASE, window.location.origin)
    : new URL(window.location.origin)
  const protocol = base.protocol === "https:" ? "wss:" : "ws:"
  return `${protocol}//${base.host}/ws/logs`
}

function dispatch(message: LogMessage): void {
  handlers.forEach((handler) => handler(message))
}

function handleSocketMessage(event: MessageEvent): void {
  try {
    const message = parseLogMessage(JSON.parse(String(event.data)))
    if (message !== null) dispatch(message)
  } catch {
    // Ignore malformed messages
  }
}

function hasSubscribers(): boolean {
  return handlers.size > 0
}

function connect(): void {
  if (
    socket !== null &&
    (socket.readyState === WebSocket.OPEN ||
      socket.readyState === WebSocket.CONNECTING)
  ) {
    return
  }
  const ws = new WebSocket(buildSocketUrl())
  socket = ws
  ws.onopen = () => {
    reconnectDelayMs = INITIAL_RECONNECT_DELAY_MS
  }
  ws.onmessage = handleSocketMessage
  ws.onclose = () => {
    if (socket !== ws) return
    socket = null
    if (hasSubscribers()) {
      reconnectTimer = window.setTimeout(connect, reconnectDelayMs)
      reconnectDelayMs = Math.min(reconnectDelayMs * 2, MAX_RECONNECT_DELAY_MS)
    }
  }
}

function disconnect(): void {
  window.clearTimeout(reconnectTimer)
  reconnectTimer = undefined
  if (socket !== null) {
    socket.onclose = null
    socket.close()
    socket = null
  }
}

export function reduceLogs(
  state: LogsBySource,
  message: LogMessage
): LogsBySource {
  if (message.type === "snapshot") {
    const next: LogsBySource = {
      picolimbo: [],
      proxy: [],
      minecraft: [],
      app: [],
    }
    message.logs.forEach((entry) => {
      next[entry.source] = [...next[entry.source], entry].slice(
        -MAX_LOG_ENTRIES
      )
    })
    return next
  }

  const next = { ...state }
  const source = message.entry.source
  next[source] = [...next[source], message.entry].slice(-MAX_LOG_ENTRIES)
  return next
}

export function subscribeToLogs(handler: LogMessageHandler): () => void {
  handlers.add(handler)
  connect()
  return () => {
    handlers.delete(handler)
    if (!hasSubscribers()) disconnect()
  }
}
