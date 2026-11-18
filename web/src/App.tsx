// Mila's browser app (D48): live call, history, settings. Calm and light; the orb is the hero.
import { AnimatePresence, motion, useMotionValue } from "motion/react"
import { useEffect, useRef, useState } from "react"
import { VoiceOrb } from "./beui/voice-orb"
import { api, isDu, listText, settingsText, startTopics, STATUS_TEXT, type Result, type Settings, type Topic } from "./api"
import { CallEngine, type ServerEvent } from "./engine"
import { History } from "./History"
import { enter, Msg, ResultCard, SPRING_SNAP, SPRING_SOFT, TopicList } from "./parts"
import { SettingsView } from "./SettingsView"

type Message = { role: "agent" | "user"; text: string; turn?: number; interim?: boolean; cut?: boolean }
type View = "call" | "history" | "settings"
const VERSION = document.body.dataset.version || ""
const ORB_COLORS = ["#e8754d", "#ffe0ac", "#2f6b5a"] as const   // warm pigment, light highlight, Mila green shadow

export function App() {
  const [view, setView] = useState<View>("call")
  const [settings, setSettings] = useState<{ current: Settings; defaults: Settings } | null>(null)
  const [status, setStatus] = useState("idle")
  const [mode, setMode] = useState<"start" | "stop" | "busy">("start")
  const [started, setStarted] = useState(false)          // a call happened on this page (start screen gone)
  const [topics, setTopics] = useState<Topic[]>(startTopics(null))
  const [messages, setMessages] = useState<Message[]>([])
  const [result, setResult] = useState<{ result: Result; callId?: number; cost?: any } | null>(null)
  const [error, setError] = useState("")
  const [voice, setVoice] = useState("")
  const [selected, setSelected] = useState<number | null>(null)
  const activity = useMotionValue(0)
  const agentOpen = useRef(false)                        // next agent sentence continues the current bubble
  const engine = useRef<CallEngine | null>(null)
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    api("/api/settings").then((r) => {
      setSettings({ current: r.settings, defaults: r.defaults })
      setTopics(startTopics(r.settings))
    }).catch((err) => setError("Einstellungen konnten nicht geladen werden (" + err.message + ")."))
  }, [])
  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" }) }, [messages, result])

  // the orb follows the real audio: Mila's voice while she speaks, else the founder's microphone
  useEffect(() => {
    if (mode === "start") { activity.set(0); return }
    let frame = 0
    const tick = (now: number) => {
      frame = requestAnimationFrame(tick)
      const lv = engine.current?.levels() ?? { input: 0, output: 0 }
      const thinking = document.body.dataset.state === "thinking" ? 0.12 + 0.08 * Math.sin(now / 260) : 0
      activity.set(Math.max(lv.output, lv.input * 0.8, thinking))
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [mode])

  const onEvent = (ev: ServerEvent) => {
    switch (ev.type) {
      case "_open":
        setStarted(true); setMessages([]); setResult(null); agentOpen.current = false
        setTopics(startTopics(settings?.current ?? null)); setMode("stop"); break
      case "hello": case "voice": if (ev.voice) setVoice(ev.voice); break
      case "status": setStatus(ev.state); document.body.dataset.state = ev.state; break
      case "user_interim": case "user_final": {
        const interim = ev.type === "user_interim"
        setMessages((m) => {
          const last = m[m.length - 1]
          if (last?.role === "user" && last.interim) return [...m.slice(0, -1), { role: "user", text: ev.text, interim }]
          return [...m, { role: "user", text: ev.text, interim }]
        })
        if (!interim) agentOpen.current = false
        break
      }
      case "agent":
        setMessages((m) => {
          const last = m[m.length - 1]
          if (agentOpen.current && last?.role === "agent" && last.turn === ev.turn)
            return [...m.slice(0, -1), { ...last, text: (last.text + " " + ev.text).trim() }]
          return [...m, { role: "agent", text: ev.text, turn: ev.turn }]
        })
        agentOpen.current = true
        break
      case "state": setTopics(ev.topics); break
      case "result": setTopics(ev.topics); setResult({ result: ev.result, callId: ev.call_id, cost: ev.cost }); break
      case "interrupt":
        setMessages((m) => m.map((x, i) => (i === m.length - 1 && x.role === "agent" ? { ...x, cut: true } : x))); break
      case "error": setError(ev.text); break
    }
  }
  const onClosed = () => { setMode("start"); setStatus("ended"); document.body.dataset.state = "ended" }
  ;(window as any).__mila = { inject: onEvent }   // lets ui_screens.py play a call without a server

  const toggleCall = async () => {
    if (mode === "stop") {
      engine.current?.stop(); setMode("busy"); setStatus("saving"); document.body.dataset.state = "saving"
      return
    }
    setError(""); setMode("busy"); setStatus("connecting")
    engine.current = new CallEngine(VERSION, onEvent, onClosed)
    try { await engine.current.start() } catch (err: any) {
      setError("Kein Mikrofonzugriff: " + err.message); setMode("start"); setStatus("idle")
    }
  }

  const s = settings?.current
  const du = s ? isDu(s) : false
  const name = s?.agent_name || "Mila"
  const clearCount = topics.filter((t) => t.status === "clear").length
  const idle = mode === "start"

  return (
    <div className="relative flex h-dvh flex-col overflow-clip">
      <div className="ambient" aria-hidden><i /><i /></div>
      <header className="relative z-10 flex items-center gap-3 px-4 py-4 md:px-8">
        <div className="flex items-baseline gap-2">
          <span className="font-serif text-3xl leading-none">{name.toLowerCase()}</span>
          <span id="agent-name" className="sr-only">{name}</span>
          <span className="hidden text-sm text-soft sm:inline">Erstgespräche mit Startups</span>
        </div>
        <span className="flex-1" />
        <div id="status" data-state={status} className="chip t-mila hidden sm:inline-flex">
          <span className={`size-1.5 rounded-full ${status === "speaking" ? "bg-[#e8754d]" : status === "listening" ? "bg-accent" : "bg-faint"}`} />
          <span id="status-text">{STATUS_TEXT[status] ?? status}</span>
        </div>
        <button id="history-btn" type="button" aria-pressed={view === "history"} disabled={!idle} className="btn-ghost t-mila"
                onClick={() => setView(view === "history" ? "call" : "history")}>{view === "history" ? "Zum Gespräch" : "Verlauf"}</button>
        <button id="settings-btn" type="button" aria-pressed={view === "settings"} disabled={!idle || !settings} className="btn-ghost t-mila"
                onClick={() => setView(view === "settings" ? "call" : "settings")}>Einstellungen</button>
      </header>

      <main className="relative z-10 min-h-0 flex-1">
        <AnimatePresence mode="wait">
          {view === "call" && (
            <motion.div key="call" {...enter} className="stage mx-auto flex h-full max-w-4xl flex-col items-center px-4 md:px-8">
              {/* hero: big orb on the start screen; in a call it flies into one compact row - the conversation gets the space */}
              <motion.div layout transition={SPRING_SOFT}
                          className={`flex w-full items-center ${started ? "flex-row justify-center gap-4 pt-1" : "flex-col pt-[8vh]"}`}>
                <motion.div layout transition={SPRING_SOFT} className={started ? "w-16 md:w-[72px]" : "w-44 md:w-56"}>
                  <VoiceOrb activity={activity} colors={ORB_COLORS} active={!idle || !started} className="w-full"
                            aria-label={`${name}: ${STATUS_TEXT[status] ?? status}`} />
                </motion.div>
                {started && (
                  <motion.p layout initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} transition={SPRING_SOFT}
                            className="m-0 flex items-baseline gap-2 text-xl md:text-2xl" aria-live="polite">
                    <span className="text-soft">{name}</span>
                    <span className="relative inline-grid overflow-hidden">
                      <AnimatePresence mode="popLayout" initial={false}>
                        <motion.span key={status} className="font-serif italic" transition={SPRING_SNAP}
                                     initial={{ y: "90%", opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: "-90%", opacity: 0 }}>
                          {STATUS_TEXT[status] ?? status}</motion.span>
                      </AnimatePresence>
                    </span>
                  </motion.p>
                )}
              </motion.div>

              <nav aria-label="Gesprächsstand" className="mt-3 flex w-full items-center gap-3" hidden={!started}>
                <TopicList id="topic-list" topics={topics} compact />
                <span id="topic-progress" className="shrink-0 text-xs text-faint tabular-nums">
                  <AnimatePresence mode="popLayout" initial={false}>
                    <motion.span key={clearCount} className="inline-block" transition={SPRING_SNAP}
                                 initial={{ y: 8, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -8, opacity: 0 }}>{clearCount}</motion.span>
                  </AnimatePresence>/{topics.length} geklärt</span>
              </nav>

              <div ref={scroller} id="transcript" aria-live="polite" className={`transcript scroll grid ${started ? "mt-4" : "mt-2"} min-h-0 w-full flex-1 content-start gap-3 pb-32`}>
                {!started && s && (
                  <motion.div id="empty" {...enter} className="mx-auto max-w-lg text-center">
                    <h1 id="empty-title" className="m-0 font-serif text-4xl font-normal leading-tight md:text-5xl">
                      {du ? "Erzähl von deinem Startup" : "Erzählen Sie von Ihrem Startup"}</h1>
                    <p id="empty-intro" className="mt-3 text-soft">{name} stellt Fragen zu {listText(s.topics.filter((t) => t.enabled).map((t) => t.title))} und
                      hakt nach, wenn etwas offen bleibt.</p>
                    <p id="empty-hint" className="hint text-sm text-faint">{du
                      ? "Klick auf „Gespräch starten“ und erlaube den Mikrofonzugriff. Am besten mit Kopfhörern sprechen."
                      : "Klicken Sie auf „Gespräch starten“ und erlauben Sie den Mikrofonzugriff. Am besten mit Kopfhörern sprechen."}</p>
                    <p className="setup mt-4 flex flex-wrap items-center justify-center gap-1.5">
                      <span id="setup-summary" className="contents">{settingsText(s).map((t) => <span key={t} className="chip">{t}</span>)}</span>
                      <button id="setup-change" type="button" className="btn-ghost t-mila underline-offset-4 hover:underline" onClick={() => setView("settings")}>ändern</button>
                    </p>
                  </motion.div>
                )}
                {messages.map((m, i) => (
                  <Msg key={i} role={m.role} who={m.role === "agent" ? name : du ? "Du" : "Sie"} text={m.text} interim={m.interim} cut={m.cut}
                       current={m.role === "agent" && i === messages.map((x) => x.role).lastIndexOf("agent")} />
                ))}
                {result && (
                  <ResultCard result={result.result} title={result.result ? `Ergebnis gespeichert: ${result.result.startup}` : "Kein Ergebnis"} cost={result.cost}>
                    {result.callId && <div className="mt-5"><button type="button" className="btn-ghost t-mila border border-line"
                      onClick={() => { setSelected(result.callId!); setView("history") }}>Im Verlauf öffnen</button></div>}
                  </ResultCard>
                )}
              </div>
            </motion.div>
          )}
          {view === "history" && (
            <motion.div key="history" {...enter} className="h-full"><History selected={selected} onSelect={setSelected} /></motion.div>
          )}
          {view === "settings" && settings && (
            <motion.div key="settings" {...enter} className="h-full">
              <SettingsView current={settings.current} defaults={settings.defaults} version={VERSION} voice={voice} onCancel={() => setView("call")}
                            onSaved={(next) => { setSettings({ ...settings, current: next }); setTopics(startTopics(next)); setView("call") }} />
            </motion.div>
          )}
        </AnimatePresence>
      </main>

      {/* floating control: always reachable, the one big action */}
      {view === "call" && (
        <footer className="bottom pointer-events-none absolute inset-x-0 bottom-0 z-20 flex flex-col items-center gap-2 pb-6">
          <AnimatePresence>{error && <motion.div id="error" role="alert" {...enter}
            className="pointer-events-auto max-w-md rounded-2xl bg-danger px-4 py-2 text-sm text-white">{error}</motion.div>}</AnimatePresence>
          <motion.button layout id="call" type="button" data-mode={mode} disabled={mode === "busy"} onClick={toggleCall}
                         whileTap={{ scale: 0.95 }} whileHover={{ y: -2 }} transition={SPRING_SNAP}
                         className={`pointer-events-auto t-mila flex items-center gap-2.5 rounded-full px-7 py-4 text-[15px] font-medium shadow-[0_12px_40px_rgb(0_0_0/0.14)]
                           ${mode === "stop" ? "bg-danger text-white" : "bg-ink text-paper"} disabled:opacity-60`}>
            <span className={`size-2 rounded-full ${mode === "stop" ? "bg-white" : "bg-[#e8754d]"}`} />
            <span id="call-label">{mode === "busy" ? (status === "saving" ? "Ergebnis wird erstellt …" : "Verbinde …")
              : mode === "stop" ? "Gespräch beenden" : started ? "Neues Gespräch starten" : "Gespräch starten"}</span>
          </motion.button>
        </footer>
      )}
    </div>
  )
}

