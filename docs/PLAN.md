# Plan – AI Voice-Agent (unfuture Advisory Coding Challenge)

Stand: 16.11.2026 · Präsentation: 17.11.2026 · Mac bestätigt auf a9d61af8; **Eingefroren:** Version 55154d0d auf dem Mac bestätigt (Noah, 16.11.) – bis zur Präsentation keine Code-Änderungen

## Fortschritt (16.11.2026)

| Phase | Status | Ergebnis |
|---|---|---|
| 0 Setup + Messung | ✅ | Modelle/Stimmen gemessen, Haiku 5.5 gewählt (D8) |
| 1 Voice-Loop | ✅ | Streaming-Kette, Unterbrechen, Latenz pro Antwort sichtbar |
| Stimme | ✅ | ElevenLabs Bella (v4 Turbo), Ersatz Deepgram Elara mit automatischem Umschalten (D14, D24) |
| 2 Gesprächsführung | ✅ | Checkliste, einmal nachhaken, Hintergrund-Analyst, `save_result`-Tool, Auto-Ende (D15–D20) |
| Robustheit (echtes Mikrofon, Mac) | ✅ | Versionsprüfung, Wächter, Denkpausen 3 s, Stimmen-Ausfall (D22–D24) |
| 3 Speicherung + Verlauf | ✅ | SQLite (`calls` + `messages`), REST `/api/calls`, Verlaufsansicht mit Zeitstempeln, JSON-Notfallspeicher (D25–D27) |
| 4 Einstellungen | ✅ | 6 Einstellungen (Name, Sie/Du, Sprache DE/EN, Stimme, Geduld, Fragenkatalog), in SQLite, geprüft (D28–D31) |
| 7 Tests + Demo | ✅ Vorbereitung | Kosten gemessen (~$0,28–0,31 pro Gespräch), 2 komplette Interviews, Demo-Ablauf im Lernguide, `clean_history.py` (D32–D34) |
| Latenz bei Denkpausen | ✅ | Antwort wird schon in der Pause vorbereitet, spricht nach 1,5 s Stille (statt >4 s, D35); Satz mit Pause bleibt eine Nachricht (D36); bei spätem Deepgram-Ende-Signal nach Wortlücke „Finalize“ (D37) |
| Zügig als Standard | ✅ | Pausenwerte in 7 Browser-Gesprächen gemessen, „zügig“ Standard, Live-Ansicht ruhiger (D38); gehaltene Antwort spricht erst bei von Deepgram bestätigter Stille (D39) – 1,62–1,95 s, keine hörbare Unterbrechung |
| Nachhaken bei „ein paar Kunden“ | ✅ | Generalprobe auf dem Mac ✅; Doppelfrage verbrauchte die Nachfrage – eine Frage zählt jetzt nur für ihr Hauptthema (D40), nachgespielt 0/5 → 5/5 |
| Nachhaken bei allen Themen | ✅ | vage Antworten 60/60 nachgehakt; nach klaren Antworten nicht mehr unnötig (17/30 → 5/30, nur Runde), Maßstab = Ziel des Themas (D41) |
| 5 UI/UX: Design „Petrol“ | ✅ | 3 Entwürfe auf Design-Leinwand → Noah wählt A dunkel/Glas „Petrol“; nur `static/` geändert, Seite scrollt nie mehr (D42) |
| Welle + Hauptseite aufgeräumt | ✅ | Balken folgen echter Stimme/Mikrofon, Version in Einstellungen, Antwortzeiten-Diagramm im Verlauf; Unschärfe entfernt, weil sie die Antworten bremste (D43) |
| Generalprobe | ✅ Noah auf dem Mac (16.11.) | lief gut bis auf das fehlende Nachhaken → D40 |
| 5 UI/UX | ✅ Design (D42) | Mikrofon-Pegel bewusst nicht gebaut |
| 6 Bonus | wenn Zeit | Websuche zum Startup, Export |

Alle Pflicht-Anforderungen sind erfüllt, die Demo ist vorbereitet. Mit Restzeit: Export (6), Mikrofon-Pegel (5).

Tests: 85 Unit-Tests · `scripts/e2e_call.py` (simulierter Gründer) · `scripts/browser_test.py` (echter Chrome, inkl. Verlauf;
`--history-only` ohne API-Kosten, `--english`, `--settings`) · Test mit echter Stimme auf dem Mac.

## 1. Ziel in einem Satz
Ein Gründer spricht im Browser mit einem KI-Agenten, der ein strukturiertes Erstgespräch führt
(Team, Produkt/Stand, Traktion, Markt/Wettbewerb, Finanzierungsbedarf/Runde), bei vagen Angaben
einmal nachhakt, sich nicht wiederholt, am Ende zusammenfasst und das Ergebnis strukturiert speichert.

## 2. Anforderungen → Umsetzung

| Anforderung (PDF) | Umsetzung | Phase |
|---|---|---|
| Latenz < 1–2 s (Ende Eingabe → Beginn Audio) | Streaming in jeder Stufe; erster Satz geht schon in die TTS, während das LLM weiterschreibt; Latenz pro Turn wird gemessen und im UI angezeigt | 1 |
| Natürliche Sprachausgabe | TTS umschaltbar: Deepgram (Aura-2 / Flux TTS, Deutsch) und ElevenLabs | 1, 4 |
| Start/Stopp per Button | Start/Stopp-Button; zusätzlich Unterbrechen (Barge-in) | 1, 5 |
| Fragt nach, hakt einmal nach | Themen-Checkliste mit Status pro Thema; Nachfrage-Zähler im Code (max. 1 pro Thema) | 2 |
| Roter Faden, keine Wiederholung | Strukturierter Gesprächsstand („was ist geklärt") wird in jeden Turn gegeben | 2 |
| Gesprächsverlauf sichtbar | Live-Transkript mit Sprecher-Labels | 1 |
| Vergangene Gespräche mit Zeitstempel | SQLite + Verlaufsansicht | 3 |
| Mind. 2 Einstellungen | Agent-Name, Tonalität (Du/Sie), Sprache (DE/EN), Stimme/TTS-Anbieter, Fragenkatalog, System-Prompt | 4 |
| Bonus: Tool Calling | `save_result` (strukturiertes Ergebnis), Websuche zum Startup | 2, 6 |
| Bonus: Streaming | durchgehend | 1 |
| Bonus: gutes UI/UX | Status-Anzeige, Live-Checkliste, Latenz-Badge, Ergebniskarte | 5 |

## 3. Architektur

```
Browser (index.html + app.js)          Python-Server (FastAPI)                 Externe APIs
───────────────────────────            ───────────────────────                 ────────────
Mikrofon → PCM 16 kHz ──WebSocket──►   Audio weiterleiten ───────────────────► Deepgram STT (Streaming)
                                       ◄── Text + „Gründer ist fertig" ───────
                                       Claude schreibt Antwort (Streaming)
                                       erster ganzer Satz ───────────────────► TTS (Streaming)
Lautsprecher ◄── Audio-Chunks ◄────────┘
Transkript/Checkliste ◄── JSON-Events
                                       parallel: Extraktor aktualisiert Gesprächsstand (JSON)
                                       Ende: Zusammenfassung + save_result ──► SQLite
```

Zwei Pfade (Kern der Gesprächslogik):
- **Schneller Pfad** – Antwort-Modell: spricht nur (kurz: 1–2 Sätze + eine Frage). Bekommt den aktuellen Gesprächsstand mit.
- **Langsamer Pfad** – Extraktor: läuft nach jeder Gründer-Antwort im Hintergrund, zieht Fakten in ein JSON
  (pro Thema: offen / vage / geklärt + Nachfrage gestellt ja/nein). Kostet keine Wartezeit, ist bis zur nächsten Antwort fertig.

## 4. Ordnerstruktur (Ziel)

```
unfuture_voice_agent/
  app/
    main.py        FastAPI: Seiten, REST (Verlauf, Einstellungen), WebSocket /ws
    session.py     ein Gespräch: verbindet STT → LLM → TTS, Turn-Logik, Unterbrechung
    stt.py         Deepgram-Streaming-Client
    llm.py         Claude-Streaming + Satz-Zerlegung
    tts.py         TTS-Anbieter (Deepgram, ElevenLabs) hinter einer gemeinsamen Schnittstelle
    interview.py   Fragenkatalog, Gesprächsstand, Extraktor, Prompts
    storage.py     SQLite (Tabellen calls + messages), Verlauf lesen, JSON-Notfallspeicher
    user_settings.py  Einstellungen prüfen (Pydantic), laden/speichern, in Settings fürs Gespräch umwandeln
  static/          index.html, app.js, styles.css, mic-worklet.js
  scripts/         bench_latency.py (Messungen)
  tests/
  docs/            PLAN.md, DECISIONS.md, später INTERVIEW_PREP.md
```

## 5. Latenzbudget (Ziel ≈ 1,2 s)

| Stufe | Ziel |
|---|---|
| Ende der Sprache erkennen (Endpointing) | 0,3–0,5 s |
| Claude bis erster ganzer Satz | 0,6–0,9 s |
| TTS bis erstes Audio | 0,1–0,25 s |
| **Summe** | **≈ 1,0–1,6 s** |

Gemessen wird pro Turn: `t_sprache_ende → t_transkript_final → t_llm_erstes_token → t_erster_satz → t_erstes_audio`.

## 6. Phasen (jede endet mit etwas Testbarem + Git-Commit + Erklärung)

| # | Inhalt | Fertig wenn … | Zeit |
|---|---|---|---|
| 0 | Setup + Latenzmessung (LLM-Modelle, TTS-Anbieter) | Zahlen in DECISIONS.md, Modell gewählt | 0,5 h |
| 1 | Voice-Loop MVP | Ich spreche → höre Antwort; Start/Stopp; Transkript; Latenz sichtbar | 2–3 h |
| 2 | Gesprächslogik | Agent arbeitet Themen ab, hakt max. 1× nach, wiederholt nichts, fasst zusammen, `save_result` | 2 h |
| 3 | Speicherung + Verlauf | Alte Gespräche mit Zeitstempel, Transkript + Ergebnis ansehbar | 1 h |
| 4 | Einstellungen | Name, Tonalität, Sprache, Stimme, Fragenkatalog, System-Prompt im UI änderbar | 1 h |
| 5 | UI/UX + Barge-in | Status-Anzeige, Live-Checkliste, Ergebniskarte, Unterbrechen | 1–2 h |
| 6 | Bonus | Websuche zum Startup, Export (JSON/Markdown) | 1 h |
| 7 | Tests + Demo | Testszenarien (vager / redseliger / unterbrechender Gründer), Demo-Skript, INTERVIEW_PREP.md | 1–2 h |

## 7. Risiken und Gegenmaßnahmen

| Risiko | Gegenmaßnahme |
|---|---|
| Echo: Agent hört sich selbst (Lautsprecher → Mikro) | Browser-Echo-Cancellation an; Barge-in erst ab echten Wörtern; Demo mit Headset |
| Gründer macht Denkpause → Agent unterbricht | Endpointing-Zeit konfigurierbar; Satzende-Signal von Deepgram nutzen |
| LLM antwortet zu lang → hohe Latenz, wirkt wie Vortrag | Prompt: max. 2 Sätze + 1 Frage; Satzweise TTS |
| API-Ausfall in der Live-Demo | Fehlermeldung im UI; zweiter TTS-Anbieter als Fallback; Demo-Video als Backup |
| Kosten | Haiku für Extraktor; kurze Antworten; Prompt-Caching des System-Prompts |
