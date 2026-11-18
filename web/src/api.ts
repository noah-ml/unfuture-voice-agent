// Server API + texts/formatting shared by the views (ported from the old app.js, D48).
export type Topic = { id?: string; title: string; status: "open" | "vague" | "clear"; notes: string; asked: number; closed: boolean }
export type SettingsTopic = { id: string; title: string; goal: string; enabled: boolean }
export type Settings = { agent_name: string; language: "de" | "en"; address: "sie" | "du"; voice: "maya" | "elevenlabs" | "deepgram";
                         patience: "fast" | "normal" | "patient"; topics: SettingsTopic[] }
export type Result = Record<string, any> | null
export type Latency = { total: number; endpointing: number; llm: number; tts: number; held?: number }

export async function api<T = any>(url: string, options?: RequestInit): Promise<T> {
  const r = await fetch(url, options)
  if (!r.ok) {
    // FastAPI explains what was wrong: a text (404) or a list of checks that failed (422)
    let detail = ""
    try {
      const body = await r.json()
      detail = typeof body.detail === "string" ? body.detail : (body.detail || []).map((d: any) => d.msg).join("; ")
    } catch { /* no JSON body */ }
    throw new Error(`Fehler ${r.status}${detail ? ": " + detail : ""}`)
  }
  return r.json()
}

export const STATUS_TEXT: Record<string, string> = {
  idle: "bereit", connecting: "verbindet", listening: "hört zu", thinking: "denkt nach",
  speaking: "spricht", saving: "speichert", ended: "fertig",
}
export const TOPIC_STATUS = { open: "offen", vague: "vage", clear: "geklärt" }
export const END_REASON: Record<string, string> = { completed: "abgeschlossen", stopped: "gestoppt", disconnected: "Verbindung getrennt" }
export const RESULT_FIELDS: [string, string][] = [
  ["team", "Team"], ["product", "Produkt"], ["traction", "Traktion"], ["market", "Markt & Wettbewerb"],
  ["funding_need", "Finanzierungsbedarf"], ["round", "Runde"], ["further_topics", "Weitere Themen"],
  ["next_step", "Nächster Schritt"],
]
export const NO_VALUE = new Set(["", "keine", "Keine", "keine."])
export const COST_PARTS: [string, string][] = [["reply", "Antworten"], ["analyst", "Mitschreiben"], ["result", "Ergebnis"],
                                               ["stt", "Spracherkennung"], ["tts", "Stimme"]]
export const LANGUAGE_NAME: Record<string, string> = { de: "Deutsch", en: "English" }
export const PATIENCE_NAME: Record<string, string> = { fast: "zügig", normal: "normal", patient: "geduldig" }
export const PATIENCE_HINT: Record<string, string> = {
  fast: "Standard. Antwortet nach 0,25 s Pause; mitten im Satz spricht sie nach 1 s Stille. Am schnellsten – fällt aber eher ins Wort.",
  normal: "Antwortet nach 0,3 s Pause; mitten im Satz („… und ich bringe Erfahrung in“) spricht sie nach 1,5 s Stille.",
  patient: "Antwortet nach 0,6 s Pause; mitten im Satz spricht sie nach 2 s Stille. Für Gründer, die beim Sprechen " +
           "nachdenken – jede Antwort kommt dafür etwas später.",
}
export const DEEPGRAM_NAME: Record<string, string> = { de: "Elara", en: "Thalia" }
export const MAX_TOPICS = 10

export const fmtDay = new Intl.DateTimeFormat("de-CH", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" })
export const fmtLongDay = new Intl.DateTimeFormat("de-CH", { weekday: "long", day: "numeric", month: "long", year: "numeric" })
export const fmtTime = new Intl.DateTimeFormat("de-CH", { hour: "2-digit", minute: "2-digit" })
export const fmtClock = new Intl.DateTimeFormat("de-CH", { hour: "2-digit", minute: "2-digit", second: "2-digit" })

export function duration(from: string, to: string) {
  const s = Math.max(0, Math.round((+new Date(to) - +new Date(from)) / 1000))
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`
}
export function costText(usd: number) {
  return usd < 0.1 ? `${(usd * 100).toFixed(1).replace(".", ",")} US-Cent` : `${usd.toFixed(2).replace(".", ",")} USD`
}
export function costLine(cost: Record<string, number>) {
  const parts = COST_PARTS.filter(([k]) => cost[k]).map(([k, label]) => `${label} ${costText(cost[k])}`)
  return `Kosten dieses Gesprächs ≈ ${costText(cost.total)} (${parts.join(" · ")})`
}
export const isDu = (s: Settings) => s.language === "de" && s.address === "du"
export function listText(items: string[]) {
  return items.length <= 1 ? items.join("") : `${items.slice(0, -1).join(", ")} und ${items[items.length - 1]}`
}
export function settingsText(s: Settings) {
  const parts = [LANGUAGE_NAME[s.language]]
  if (s.language === "de") parts.push(s.address === "du" ? "Du" : "Sie")
  parts.push(`Stimme ${s.voice === "maya" ? "Maya" : s.voice === "elevenlabs" ? "Bella" : DEEPGRAM_NAME[s.language]}`)
  parts.push(`Geduld ${PATIENCE_NAME[s.patience]}`)
  parts.push(`${s.topics.filter((t) => t.enabled).length} Themen`)
  return parts
}
export function callSettingsText(cs: Record<string, any>) {   // older calls lack some fields
  const lang = cs.language || "de"
  const parts = [cs.agent_name || "Mila", LANGUAGE_NAME[lang] || lang]
  if (lang === "de") parts.push(cs.address === "du" ? "Du" : "Sie")
  parts.push(`Geduld ${PATIENCE_NAME[cs.patience] || "normal"}`)
  return parts.join(" · ")
}
export const startTopics = (s: Settings | null): Topic[] =>
  (s ? s.topics.filter((t) => t.enabled).map((t) => t.title)
     : ["Team", "Produkt & Stand", "Traktion", "Markt & Wettbewerb", "Finanzierungsbedarf", "Geplante Runde"])
    .map((title) => ({ title, status: "open", notes: "", asked: 0, closed: false }))
