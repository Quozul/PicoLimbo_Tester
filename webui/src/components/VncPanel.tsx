import { LogsPanel } from "@/components/LogsPanel"
import { VncViewer } from "@/components/VncViewer"

export function VncPanel() {
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="min-h-0 flex-1">
        <VncViewer />
      </div>
      <div className="h-64 shrink-0 border-t border-border">
        <LogsPanel />
      </div>
    </div>
  )
}
