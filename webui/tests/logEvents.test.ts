import assert from "node:assert/strict"
import test from "node:test"
import {
  emptyLogs,
  reduceLogs,
  subscribeToLogs,
  type LogMessage,
} from "../src/lib/logEvents.ts"

class FakeWebSocket {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSING = 2
  static readonly CLOSED = 3
  static instances: FakeWebSocket[] = []

  readonly url: string
  readyState = FakeWebSocket.CONNECTING
  onopen: (() => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null
  onclose: (() => void) | null = null

  constructor(url: string) {
    this.url = url
    FakeWebSocket.instances.push(this)
  }

  open(): void {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.()
  }

  message(value: unknown): void {
    this.onmessage?.({ data: JSON.stringify(value) } as MessageEvent)
  }

  close(): void {
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.()
  }
}

function installBrowserFake(): void {
  FakeWebSocket.instances = []
  Object.assign(globalThis, {
    WebSocket: FakeWebSocket,
    window: {
      location: { origin: "http://localhost" },
      setTimeout,
      clearTimeout,
    },
  })
}

test("reduces snapshots and live entries into independent tabs", () => {
  const snapshot: LogMessage = {
    type: "snapshot",
    logs: [
      { source: "app", message: "started" },
      { source: "proxy", message: "ready" },
    ],
  }
  const withSnapshot = reduceLogs(emptyLogs, snapshot)
  const withLiveEntry = reduceLogs(withSnapshot, {
    type: "log",
    entry: { source: "app", message: "job started" },
  })

  assert.deepEqual(
    withLiveEntry.app.map((entry) => entry.message),
    ["started", "job started"]
  )
  assert.deepEqual(
    withLiveEntry.proxy.map((entry) => entry.message),
    ["ready"]
  )
  assert.deepEqual(withLiveEntry.picolimbo, [])
  assert.deepEqual(withLiveEntry.minecraft, [])

  const replaced = reduceLogs(withLiveEntry, {
    type: "snapshot",
    logs: [{ source: "minecraft", message: "client ready" }],
  })
  assert.deepEqual(replaced.app, [])
  assert.deepEqual(
    replaced.minecraft.map((entry) => entry.message),
    ["client ready"]
  )
})

test("subscribes to the log socket and ignores malformed messages", () => {
  installBrowserFake()
  const messages: LogMessage[] = []
  const unsubscribe = subscribeToLogs((message) => messages.push(message))
  const socket = FakeWebSocket.instances.at(-1)
  assert.ok(socket)
  assert.equal(socket.url, "ws://localhost/ws/logs")

  socket.open()
  socket.message({
    type: "snapshot",
    logs: [{ source: "app", message: "started" }],
  })
  socket.message({
    type: "log",
    entry: { source: "proxy", message: "ready" },
  })
  socket.message({ type: "log", entry: { source: "unknown", message: "bad" } })

  assert.equal(messages.length, 2)
  assert.equal(messages[0].type, "snapshot")
  assert.equal(messages[1].type, "log")
  unsubscribe()
  assert.equal(socket.readyState, FakeWebSocket.CLOSED)
})
