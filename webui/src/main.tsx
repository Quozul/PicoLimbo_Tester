import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import "./index.css"
import App from "./App.tsx"
import { ThemeProvider } from "@/components/theme-provider.tsx"
import { TooltipProvider } from "@/components/ui/tooltip"
import { VersionsProvider } from "@/components/VersionsProvider"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TooltipProvider>
      <ThemeProvider>
        <VersionsProvider>
          <App />
        </VersionsProvider>
      </ThemeProvider>
    </TooltipProvider>
  </StrictMode>
)
