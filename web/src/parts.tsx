// Building blocks used by the live view and the history (D48). Class names/ids are the hooks of the browser tests.
import { motion } from "motion/react"
import { costLine, NO_VALUE, RESULT_FIELDS, TOPIC_STATUS, type Latency, type Result, type Topic } from "./api"

export const EASE = [0.24, 0.42, 0.42, 0.92] as const
export const enter = { initial: { opacity: 0, y: 8 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0, y: -4 },
                       transition: { duration: 0.24, ease: EASE } }
export const SPRING_SNAP = { type: "spring", stiffness: 500, damping: 25 } as const   // clicks, small state changes
export const SPRING_SOFT = { type: "spring", stiffness: 260, damping: 30 } as const   // layout moves (orb, rows)
export const stagger = { animate: { transition: { staggerChildren: 0.045, delayChildren: 0.08 } } }
export const rise = { initial: { opacity: 0, y: 10 }, animate: { opacity: 1, y: 0, transition: SPRING_SOFT } }

export function TopicList({ topics, compact = false, id }: { topics: Topic[]; compact?: boolean; id?: string }) {
  return (
    <motion.ol id={id} variants={stagger} initial="initial" animate="animate"
               className={compact ? "scroll-x m-0 flex min-w-0 flex-1 list-none flex-nowrap gap-1.5 p-0" : "grid gap-2"}>
      {topics.map((t) => {
        const tag = TOPIC_STATUS[t.status] + (t.status === "vague" && t.closed ? " · nachgehakt" : "")
        const tone = t.status === "clear" ? "bg-accent-soft text-accent border-transparent"
          : t.status === "vague" ? "bg-vague-soft text-vague border-transparent" : "bg-card text-soft border-line"
        return (
          <motion.li key={t.title} variants={rise} data-status={t.status} title={t.notes || tag}
                     className={`topic t-mila shrink-0 border ${tone} ${compact ? "rounded-full px-2.5 py-1 text-xs" : "rounded-2xl px-4 py-3 text-sm"}`}>
            <div className="name flex items-center gap-1.5 whitespace-nowrap">
              <motion.span key={t.status} className="ico inline-block w-3 text-center" aria-hidden
                           initial={{ scale: 0.2, rotate: -45 }} animate={{ scale: 1, rotate: 0 }} transition={SPRING_SNAP}>
                {t.status === "clear" ? "✓" : t.status === "vague" ? "~" : "·"}</motion.span>
              <span className="t font-medium">{t.title}</span>
              {!compact && <span className="tag ml-auto text-xs opacity-80">{tag}</span>}
            </div>
            {!compact && t.notes && <div className="notes mt-1 text-xs text-soft">{t.notes}</div>}
          </motion.li>
        )
      })}
    </motion.ol>
  )
}

export function Msg({ role, who, text, meta, interim, current, cut }:
  { role: "agent" | "user"; who: string; text: string; meta?: string; interim?: boolean; current?: boolean; cut?: boolean }) {
  const mine = role === "user"
  return (
    <motion.div initial={{ opacity: 0, y: 14, x: mine ? 16 : -16, scale: 0.97 }} animate={{ opacity: 1, y: 0, x: 0, scale: 1 }}
                transition={{ type: "spring", stiffness: 380, damping: 30 }} style={{ originX: mine ? 1 : 0 }} className={`msg ${role}${interim ? " interim" : ""}${current ? " current" : ""}${cut ? " cut" : ""} flex ${mine ? "justify-end" : ""}`}>
      <div className={`max-w-[80%] ${mine ? "text-right" : ""}`}>
        <div className="who mb-1 text-xs text-faint">{who}</div>
        <div className={`bubble t-mila inline-block rounded-3xl px-4 py-2.5 text-[15px] leading-relaxed text-left ${mine
          ? "bg-ink text-paper" : "bg-card border border-line"} ${interim ? "opacity-60" : ""} ${cut ? "opacity-70 line-through decoration-faint/40" : ""}`}>
          {text}
        </div>
        {meta && <div className="meta mt-1 text-[11px] text-faint">{meta}</div>}
      </div>
    </motion.div>
  )
}

export function ResultCard({ result, title, cost, children }:
  { result: Result; title: string; cost?: Record<string, number> | null; children?: React.ReactNode }) {
  return (
    <motion.section {...enter} className="result card p-6 sm:p-8">
      <h2 className="font-serif text-3xl leading-tight">{title}</h2>
      {!result ? <p className="mt-2 text-soft">Das Gespräch war zu kurz für eine Auswertung.</p> : (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            {[result.sector, result.stage].filter(Boolean).map((v: string) => <span key={v} className="chip">{v}</span>)}
          </div>
          <p className="mt-4 text-[15px] leading-relaxed">{result.summary}</p>
          <motion.dl variants={stagger} initial="initial" animate="animate" className="mt-5 grid gap-x-6 gap-y-3 sm:grid-cols-[11rem_1fr]">
            {RESULT_FIELDS.filter(([k]) => !(k === "further_topics" && NO_VALUE.has((result[k] || "").trim())))
              .map(([k, label]) => (
                <motion.div key={k} variants={rise} className="grid gap-1 sm:col-span-2 sm:grid-cols-subgrid">
                  <dt className="text-sm text-soft">{label}</dt>
                  <dd className="m-0 text-[15px]">{result[k]}</dd>
                </motion.div>
              ))}
            {result.open_points?.length > 0 && (
              <div className="contents">
                <dt className="text-sm text-soft">Offene Punkte</dt>
                <dd className="m-0"><ul className="m-0 list-disc pl-5 text-[15px]">
                  {result.open_points.map((p: string) => <li key={p}>{p}</li>)}</ul></dd>
              </div>
            )}
          </motion.dl>
        </>
      )}
      {cost && <p className="hint cost mt-5 text-xs text-faint">{costLine(cost)}</p>}
      {children}
    </motion.section>
  )
}

// response time of every answer: one bar per answer, split into where the time went (validated palette, D43)
const LAT_PARTS: [keyof Latency, string, string][] = [["endpointing", "Pause erkennen", "#3987e5"], ["llm", "Claude", "#199e70"],
                                                      ["tts", "Stimme", "#d95926"], ["held", "Warten auf Satzende", "#9085e9"]]
export function LatencyChart({ latencies }: { latencies: Latency[] }) {
  if (!latencies?.length) return null
  const sec = (x: number) => x.toFixed(2).replace(".", ",") + " s"
  const parts = LAT_PARTS.filter(([k]) => latencies.some((l) => (l[k] || 0) > 0.05))
  const max = Math.max(3, ...latencies.map((l) => l.total || 0))
  return (
    <section className="lat-card card p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="m-0 text-base font-semibold">Antwortzeiten <span className="font-normal text-soft">letztes Wort → erster Ton</span></h3>
        <ul className="m-0 flex list-none flex-wrap gap-3 p-0 text-xs text-soft">
          {parts.map(([, label, color]) => <li key={label} className="flex items-center gap-1.5"><i className="size-2.5 rounded-sm" style={{ background: color }} />{label}</li>)}
          <li className="flex items-center gap-1.5"><i className="h-3 border-l-2 border-dashed border-ink/40" />Grenze 2 s</li>
        </ul>
      </div>
      <ol className="relative m-0 mt-4 grid list-none gap-1.5 p-0">
        {latencies.map((l, i) => {
          const label = `Antwort ${i + 1}: ${sec(l.total || 0)} – ` + parts.map(([k, n]) => `${n} ${sec(Math.max(0, l[k] || 0))}`).join(" · ")
          return (
            <li key={i} className="lat-row grid grid-cols-[1.5rem_1fr_3.5rem] items-center gap-2 text-xs" tabIndex={0} title={label} aria-label={label}>
              <span className="text-faint">{i + 1}</span>
              <span className="relative flex h-3 overflow-hidden rounded-full bg-paper">
                {parts.map(([k, , color]) => <i key={k} style={{ width: `${(Math.max(0, l[k] || 0) / max) * 100}%`, background: color }} />)}
                <span className="absolute inset-y-0 border-l-2 border-dashed border-ink/40" style={{ left: `${(2 / max) * 100}%` }} />
              </span>
              <span className={`text-right tabular-nums ${(l.total || 0) > 2 ? "text-danger" : ""}`}>{sec(l.total || 0)}</span>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
