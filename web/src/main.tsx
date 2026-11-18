// Mounts Mila's orb into <div id="orb"> of the existing page (D47). app.js talks to it through the window:
//   window.dispatchEvent(new CustomEvent("orb-state", { detail: "listening" | "thinking" | "talking" | null }))
//   window.orbLevels = { input: 0..1, output: 0..1 }   (founder's mic / Mila's voice, set by the wave loop)
import { useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import { Orb, type AgentState } from "./orb"

declare global {
  interface Window { orbLevels?: { input: number; output: number } }
}

const COLORS: [string, string] = ["#5EEAD4", "#0F766E"]   // Petrol design accent (D42)

function MilaOrb() {
  const [state, setState] = useState<AgentState>(null)
  useEffect(() => {
    const on = (e: Event) => setState((e as CustomEvent<AgentState>).detail)
    window.addEventListener("orb-state", on)
    return () => window.removeEventListener("orb-state", on)
  }, [])
  return (
    <Orb colors={COLORS} agentState={state} className="orb-canvas"
         getInputVolume={() => window.orbLevels?.input ?? 0}
         getOutputVolume={() => window.orbLevels?.output ?? 0} />
  )
}

const el = document.getElementById("orb")
if (el && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
  createRoot(el).render(<MilaOrb />)
  document.body.classList.add("has-orb")
}
