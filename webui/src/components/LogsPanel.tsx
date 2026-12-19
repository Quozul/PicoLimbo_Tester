import { useEffect, useRef, useState } from "react"
import {
  emptyLogs,
  reduceLogs,
  subscribeToLogs,
  type LogSource,
} from "@/lib/logEvents"

const tabs: { source: LogSource; label: string }[] = [
  { source: "picolimbo", label: "PicoLimbo logs" },
  { source: "proxy", label: "Proxy logs" },
  { source: "minecraft", label: "Minecraft client logs" },
  { source: "app", label: "App logs" },
]

export function LogsPanel() {
  const [activeSource, setActiveSource] = useState<LogSource>("picolimbo")
  const [logs, setLogs] = useState(emptyLogs)
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(
    () =>
      subscribeToLogs((message) => {
        setLogs((current) => reduceLogs(current, message))
      }),
    []
  )

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "nearest" })
  }, [activeSource, logs])

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label="Logs">
      <div
        role="tablist"
        aria-label="Log sources"
        className="flex shrink-0 overflow-x-auto border-b border-border bg-background"
      >
        {tabs.map((tab) => (
          <button
            key={tab.source}
            type="button"
            role="tab"
            aria-selected={activeSource === tab.source}
            className={`shrink-0 px-3 py-2 text-xs whitespace-nowrap ${
              activeSource === tab.source
                ? "border-b-2 border-primary text-foreground"
                : "text-muted-foreground hover:text-foreground"
            }`}
            onClick={() => setActiveSource(tab.source)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        className="min-h-0 flex-1 overflow-auto bg-muted/20 p-2 text-xs"
      >
        <div className="break-words whitespace-pre-wrap">
          {logs[activeSource].map((entry, index) => (
            <div key={`${index}-${entry.message}`}>{entry.message}</div>
          ))}
          <div ref={endRef} />
        </div>
      </div>
    </section>
  )
}
