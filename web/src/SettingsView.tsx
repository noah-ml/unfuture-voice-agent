// Settings (D48): saved on the server (PUT /api/settings), apply from the next call on.
import { useState } from "react"
import { api, DEEPGRAM_NAME, MAX_TOPICS, PATIENCE_HINT, type Settings, type SettingsTopic } from "./api"

function Seg<T extends string>({ name, value, options, onChange, disabled }:
  { name: string; value: T; options: [T, React.ReactNode][]; onChange: (v: T) => void; disabled?: boolean }) {
  return (
    <div className="inline-flex flex-wrap gap-1 rounded-full bg-paper p-1">
      {options.map(([v, label]) => (
        <label key={v} className={`t-mila cursor-pointer rounded-full px-4 py-1.5 text-sm ${value === v ? "bg-card shadow-sm" : "text-soft"} ${disabled ? "pointer-events-none opacity-40" : ""}`}>
          <input type="radio" name={name} value={v} checked={value === v} disabled={disabled} onChange={() => onChange(v)} className="sr-only" />
          {label}
        </label>
      ))}
    </div>
  )
}

const Field = ({ legend, hint, children }: { legend: string; hint?: React.ReactNode; children: React.ReactNode }) => (
  <fieldset className="field m-0 grid gap-2 border-0 p-0">
    <legend className="mb-2 text-sm font-medium">{legend}</legend>
    {children}
    {hint && <p className="hint m-0 text-xs text-soft">{hint}</p>}
  </fieldset>
)

export function SettingsView({ current, defaults, version, voice, onSaved, onCancel }:
  { current: Settings; defaults: Settings; version: string; voice: string; onSaved: (s: Settings) => void; onCancel: () => void }) {
  const [s, setS] = useState<Settings>(structuredClone(current))
  const [msg, setMsg] = useState<[string, string]>(["", ""])
  const set = (patch: Partial<Settings>) => setS((old) => ({ ...old, ...patch }))
  const setTopic = (i: number, patch: Partial<SettingsTopic>) =>
    set({ topics: s.topics.map((t, k) => (k === i ? { ...t, ...patch } : t)) })
  const english = s.language === "en"

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    const clean = { ...s, agent_name: s.agent_name.trim(), topics: s.topics.map((t) => ({ ...t, title: t.title.trim(), goal: t.goal.trim() })) }
    // the same checks the server makes - with a clear message
    if (!clean.agent_name) return setMsg(["Bitte einen Namen für die Agentin eingeben.", "error"])
    if (clean.topics.some((t) => !t.title)) return setMsg(["Jedes Thema braucht einen Titel.", "error"])
    if (!clean.topics.some((t) => t.enabled)) return setMsg(["Mindestens ein Thema muss aktiv sein.", "error"])
    try {
      const r = await api("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(clean) })
      onSaved(r.settings)
    } catch (err: any) {
      setMsg(["Speichern fehlgeschlagen (" + err.message + ").", "error"])
    }
  }

  return (
    <section id="settings" aria-labelledby="settings-title" className="scroll h-full px-4 pb-10 md:px-8">
      <form id="settings-form" noValidate onSubmit={save} className="card mx-auto grid max-w-2xl gap-7 p-6 sm:p-10">
        <div>
          <div className="flex items-baseline justify-between gap-4">
            <h2 id="settings-title" className="m-0 font-serif text-4xl">Einstellungen</h2>
            <p className="version m-0 text-xs text-faint">Version {version}{voice && ` · Stimme: ${voice}`}</p>
          </div>
          <p className="hint m-0 mt-1 text-sm text-soft">Gelten ab dem nächsten Gespräch und bleiben gespeichert.</p>
        </div>
        <div className="field grid gap-2">
          <label htmlFor="set-name" className="text-sm font-medium">Name der Agentin</label>
          <input id="set-name" name="agent_name" maxLength={20} autoComplete="off" value={s.agent_name}
                 onChange={(e) => set({ agent_name: e.target.value })}
                 className="t-mila max-w-xs rounded-xl border border-line bg-paper px-4 py-2.5 outline-none focus:border-accent" />
        </div>
        <Field legend="Sprache des Gesprächs" hint="Checkliste und Ergebnis bleiben deutsch – so sind alle Ergebnisse im Team einheitlich.">
          <Seg name="language" value={s.language} onChange={(v) => set({ language: v })} options={[["de", "Deutsch"], ["en", "English"]]} />
        </Field>
        <Field legend="Anrede" hint={english ? "Auf Englisch gibt es kein Du/Sie." : "Wie die Agentin den Gründer anspricht."}>
          <Seg name="address" value={s.address} disabled={english} onChange={(v) => set({ address: v })} options={[["sie", "Sie"], ["du", "Du"]]} />
        </Field>
        <Field legend="Stimme" hint="Maya und Bella (ElevenLabs) klingen natürlicher. Fällt ElevenLabs aus, spricht automatisch die Deepgram-Stimme.">
          <Seg name="voice" value={s.voice} onChange={(v) => set({ voice: v })}
               options={[["maya", "Maya · ElevenLabs"], ["elevenlabs", "Bella · ElevenLabs"], ["deepgram", `${DEEPGRAM_NAME[s.language]} · Deepgram`]]} />
        </Field>
        <Field legend="Geduld" hint={PATIENCE_HINT[s.patience]}>
          <Seg name="patience" value={s.patience} onChange={(v) => set({ patience: v })} options={[["fast", "Zügig"], ["normal", "Normal"], ["patient", "Geduldig"]]} />
        </Field>
        <Field legend="Fragenkatalog" hint="Das Ziel sagt der Agentin, was sie wissen muss, bevor ein Thema als geklärt gilt.">
          <ol id="topic-editor" className="m-0 grid list-none gap-2 p-0">
            {s.topics.map((t, i) => {
              const standard = defaults.topics.some((d) => d.id === t.id)
              return (
                <li key={t.id} data-id={t.id} data-off={!t.enabled || undefined}
                    className={`topic-row t-mila grid grid-cols-[auto_1fr_auto] items-start gap-3 rounded-2xl border border-line p-3 ${t.enabled ? "" : "opacity-50"}`}>
                  <input type="checkbox" className="t-on mt-2 size-4 accent-[var(--color-accent)]" checked={t.enabled}
                         aria-label={`Thema „${t.title || "neu"}“ abfragen`} onChange={(e) => setTopic(i, { enabled: e.target.checked })} />
                  <div className="grid gap-1">
                    <input className="t-title rounded-lg bg-transparent px-2 py-1 font-medium outline-none focus:bg-paper" maxLength={40} value={t.title}
                           placeholder="Titel, z. B. Geschäftsmodell" aria-label="Titel des Themas" onChange={(e) => setTopic(i, { title: e.target.value })} />
                    <textarea className="t-goal resize-none rounded-lg bg-transparent px-2 py-1 text-sm text-soft outline-none focus:bg-paper" rows={2} maxLength={240}
                              value={t.goal} placeholder="Was die Agentin wissen muss (optional)" aria-label="Ziel des Themas"
                              onChange={(e) => setTopic(i, { goal: e.target.value })} />
                  </div>
                  {!standard ? <button type="button" className="btn-ghost t-mila remove" onClick={() => set({ topics: s.topics.filter((_, k) => k !== i) })}>Entfernen</button> : <span />}
                </li>
              )
            })}
          </ol>
          <button id="topic-add" type="button" className="btn-ghost t-mila justify-self-start" disabled={s.topics.length >= MAX_TOPICS}
                  onClick={() => set({ topics: [...s.topics, { id: "custom-" + Date.now().toString(36), title: "", goal: "", enabled: true }] })}>
            + Thema hinzufügen
          </button>
        </Field>
        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-6">
          <button id="settings-reset" type="button" className="btn-ghost t-mila"
                  onClick={() => { setS(structuredClone(defaults)); setMsg(["Standard geladen – zum Übernehmen „Speichern“ klicken.", ""]) }}>
            Standard wiederherstellen</button>
          <span className="flex-1" />
          <button id="settings-cancel" type="button" className="btn-ghost t-mila" onClick={onCancel}>Abbrechen</button>
          <button id="settings-save" type="submit" className="t-mila rounded-full bg-ink px-6 py-2.5 text-sm font-medium text-paper hover:opacity-90">Speichern</button>
        </div>
        {msg[0] && <p id="settings-msg" role="status" data-kind={msg[1]} className={`m-0 text-sm ${msg[1] === "error" ? "text-danger" : "text-soft"}`}>{msg[0]}</p>}
      </form>
    </section>
  )
}
