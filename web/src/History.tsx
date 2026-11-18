// Past calls (D48): list left, the selected call right. GET /api/calls, GET/DELETE /api/calls/<id>.
import { motion } from "motion/react"
import { useEffect, useState } from "react"
import { api, callSettingsText, costLine, costText, duration, END_REASON, fmtClock, fmtDay, fmtLongDay, fmtTime } from "./api"
import { LatencyChart, Msg, ResultCard, rise, stagger, TopicList } from "./parts"

export function History({ selected, onSelect }: { selected: number | null; onSelect: (id: number | null) => void }) {
  const [calls, setCalls] = useState<any[] | null>(null)
  const [detail, setDetail] = useState<any>(null)
  const [message, setMessage] = useState("")

  const loadList = async () => {
    try {
      const list = await api<any[]>("/api/calls")
      setCalls(list)
      if (!list.length) return setMessage("Noch keine Gespräche gespeichert. Nach dem ersten Gespräch erscheint es hier.")
      onSelect(list.some((c) => c.id === selected) ? selected : list[0].id)   // newest by default
    } catch (err: any) {
      setCalls([])
      setMessage("Der Verlauf konnte nicht geladen werden (" + err.message + ").")
    }
  }
  useEffect(() => { loadList() }, [])
  useEffect(() => {
    if (selected == null) return
    let alive = true   // another call clicked while this one loads -> ignore the old answer
    api(`/api/calls/${selected}`).then((c) => alive && (setDetail(c), setMessage("")))
      .catch((err) => alive && setMessage("Das Gespräch konnte nicht geladen werden (" + err.message + ")."))
    return () => { alive = false }
  }, [selected])

  const remove = async (c: any) => {
    const start = new Date(c.started_at)
    if (!confirm(`Gespräch „${c.startup || "Ohne Namen"}“ vom ${fmtDay.format(start)}, ${fmtTime.format(start)} Uhr endgültig löschen?`)) return
    try { await api(`/api/calls/${c.id}`, { method: "DELETE" }) } catch (err: any) { return alert("Löschen fehlgeschlagen (" + err.message + ").") }
    setDetail(null)
    onSelect(null)
    loadList()
  }

  return (
    <section id="history" aria-label="Vergangene Gespräche" className="mx-auto grid h-full w-full max-w-6xl gap-6 px-4 pb-6 md:grid-cols-[18rem_1fr] md:px-8">
      <nav aria-label="Gesprächsliste" className="scroll min-h-0 md:h-full">
        <div className="mb-3 px-2 text-xs font-medium uppercase tracking-wider text-faint">Vergangene Gespräche</div>
        <motion.ol id="call-list" variants={stagger} initial="initial" animate={calls ? "animate" : "initial"} className="m-0 grid list-none gap-1.5 p-0">
          {(calls || []).map((c) => {
            const start = new Date(c.started_at)
            return (
              <motion.li key={c.id} variants={rise}>
                <button type="button" data-id={c.id} aria-current={c.id === selected} onClick={() => onSelect(c.id)}
                        className="call-item t-mila w-full rounded-2xl px-4 py-3 text-left hover:bg-card aria-[current=true]:bg-card aria-[current=true]:shadow-sm">
                  <span className="flex justify-between text-xs text-faint"><span className="ci-when">{fmtDay.format(start)} · {fmtTime.format(start)}</span>
                    <span className="ci-dur">{duration(c.started_at, c.ended_at)}</span></span>
                  <span className="ci-name mt-0.5 block font-medium">{c.startup || "Ohne Namen"}</span>
                  <span className="ci-meta block text-xs text-soft">{c.topics_clear}/{c.topics_total} Themen geklärt · {END_REASON[c.end_reason] || c.end_reason}</span>
                </button>
              </motion.li>
            )
          })}
        </motion.ol>
      </nav>
      <div id="call-detail" className="scroll grid min-h-0 content-start gap-5 md:h-full">
        {message ? <p className="detail-message text-soft">{message}</p> : detail && <Detail c={detail} onDelete={() => remove(detail)} />}
      </div>
    </section>
  )
}

function Detail({ c, onDelete }: { c: any; onDelete: () => void }) {
  const start = new Date(c.started_at)
  const sec = (x: number) => x.toFixed(1).replace(".", ",") + " s"
  const facts = [`${c.transcript.filter((m: any) => m.role === "founder").length} Antworten des Gründers`, `${c.topics_clear}/${c.topics_total} Themen geklärt`]
  if (c.avg_latency != null) facts.push(`Antwortzeit Ø ${sec(c.avg_latency)} · max ${sec(c.max_latency)}`)
  if (c.settings) facts.push(callSettingsText(c.settings))
  if (c.cost_usd != null) facts.push(`Kosten ≈ ${costText(c.cost_usd)}`)
  const agent = c.settings?.agent_name || "Agent"
  return (
    <>
      <header className="detail-head flex items-start justify-between gap-4">
        <div>
          <h2 className="m-0 font-serif text-4xl leading-tight">{c.startup || "Ohne Namen"}</h2>
          <div className="detail-meta mt-1 text-sm text-soft">{fmtLongDay.format(start)} · {fmtTime.format(start)}–{fmtTime.format(new Date(c.ended_at))} Uhr ·{" "}
            {duration(c.started_at, c.ended_at)} · {END_REASON[c.end_reason] || c.end_reason}</div>
        </div>
        <button type="button" onClick={onDelete} className="btn-ghost t-mila text-danger">Löschen</button>
      </header>
      <div className="flex flex-wrap gap-2">{facts.map((f) => <span key={f} className="chip">{f}</span>)}</div>
      {c.usage?.cost_usd && <p className="hint cost m-0 text-xs text-faint">{costLine(c.usage.cost_usd)}</p>}
      <ResultCard result={c.result} title="Ergebnis" />
      <LatencyChart latencies={c.latencies} />
      <div className="grid gap-5 lg:grid-cols-[1fr_17rem]">
        <div className="past-transcript card grid gap-3 p-6">
          <div className="text-xs font-medium uppercase tracking-wider text-faint">Transkript</div>
          {c.transcript.map((m: any, i: number) => (
            <Msg key={i} role={m.role === "agent" ? "agent" : "user"} who={m.role === "agent" ? agent : "Gründer"} text={m.text} meta={fmtClock.format(new Date(m.at))} />
          ))}
        </div>
        <aside className="grid content-start gap-3">
          <div className="text-xs font-medium uppercase tracking-wider text-faint">Gesprächsstand am Ende</div>
          <TopicList topics={c.interview.topics} />
        </aside>
      </div>
    </>
  )
}
