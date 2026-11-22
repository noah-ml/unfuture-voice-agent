# Startup-Erstgespräch – AI Voice-Agent

Web-basierter Voice-Agent, der ein Erstgespräch mit Startup-Gründern führt
(Coding Challenge unfuture Advisory). Gründer sprechen im Browser, die Agentin „Mila“ antwortet mit Stimme,
arbeitet sechs Themen ab, hakt bei vagen Angaben genau einmal nach, fasst am Ende zusammen und speichert
das Ergebnis strukturiert.

**Schneller Pfad (sprechen):** Browser-Mikrofon → Deepgram Nova-3 (Speech-to-Text) → Claude Haiku 5.5 →
ElevenLabs „Bella“ (eleven_v4_turbo; Fallback: Deepgram Aura-2 „Elara“) → Browser-Lautsprecher.
Alles im Streaming; der erste Satz wird gesprochen, während Claude den Rest schreibt. Ziel < 2 s, gemessen ~1,8 s.

**Langsamer Pfad (mitschreiben):** Nach jeder Antwort aktualisiert Claude Sonnet 5.5 im Hintergrund die
Themen-Checkliste (Structured Output). Am Ende ruft Claude das Tool `save_result` auf.

**Verlauf:** Jedes Gespräch wird in SQLite gespeichert (`data/calls.db`: Gespräch + Nachrichten mit Zeitstempel +
Ergebnis). Knopf „Verlauf“ zeigt alle vergangenen Gespräche mit Transkript, Checkliste und Ergebnis.

**Einstellungen:** Name der Agentin, Anrede (Sie/Du), Sprache des Gesprächs (Deutsch/English), Stimme
(ElevenLabs Bella / Deepgram), Geduld (zügig/normal/geduldig) und Fragenkatalog (Themen an/aus, ändern, eigene
Themen). Gespeichert auf dem Server, gelten ab dem nächsten Gespräch.

**Kosten:** Jedes Gespräch misst, was es verbraucht (Claude-Tokens pro Zweck, Sekunden Spracherkennung, Zeichen
für die Stimme) und rechnet die Kosten aus – sichtbar auf der Ergebnis-Karte und im Verlauf.

**Vor einer Demo:** `scripts/clean_history.py [--keep N]` sichert die Datenbank und löscht alte Testgespräche
(Einstellungen bleiben).

## Starten

1. Python 3.10+ und die Abhängigkeiten:
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements-dev.txt
   ```
2. `.env.example` nach `.env` kopieren und die Keys eintragen (Anthropic, Deepgram, optional ElevenLabs).
3. `start.bat` doppelklicken – oder:
   ```
   .venv\Scripts\python -m uvicorn app.main:app --port 8000
   ```
4. Im Browser (Chrome) `http://127.0.0.1:8000` öffnen → „Gespräch starten“ → Mikrofon erlauben.
   Kopfhörer verhindern, dass die Agentin sich selbst hört.

### Auf dem Mac

Ordner kopieren, dann im Terminal:
```
cd ~/Desktop/unfuture_voice_agent
bash setup-mac.sh     # einmalig: Python-Umgebung, Pakete, Keys, Tests
bash start-mac.sh     # startet den Server und öffnet den Browser (Beenden: Ctrl+C)
```

## Tests

```
.venv\Scripts\python -m pytest                # 85 Tests: Satz-Zerlegung, Turn-Erkennung, Tempo, Uhr, Interview-Regeln, TTS, Wächter, Speicherung, Einstellungen, Kosten
.venv\Scripts\python scripts\e2e_call.py      # komplettes simuliertes Interview gegen den laufenden Server
.venv\Scripts\python scripts\browser_test.py  # echter Chrome mit Fake-Mikrofon: Seite, Checkliste, Stopp, Verlauf, Screenshots
.venv\Scripts\python scripts\browser_test.py --history-only  # nur die Verlaufsansicht (ohne Gespräch, ohne API-Kosten)
.venv\Scripts\python scripts\browser_test.py --english       # englischer Gründer, Einstellung Sprache = English
.venv\Scripts\python scripts\browser_test.py --settings "{\"address\": \"du\"}"  # beliebige Einstellungen für einen Lauf
.venv\Scripts\python scripts\followup_eval.py --topics   # hakt Mila bei vagen Antworten nach, bei klaren nicht? (echte Modelle, < 20 Cent)
```
Geänderte Einstellungen stellt der Browser-Test danach wieder her.
Unten auf der Seite steht die Code-Version; ist ein Browser-Tab älter als der Server, lädt er sich selbst neu.
Für den End-to-End-Test spielt Claude Haiku einen Gründer (Faktenblatt „Greenloop“). Tipp: Server mit
`TTS_PROVIDER=deepgram` starten, um ElevenLabs-Guthaben zu sparen.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `app/main.py` | Webserver: Seite, Verlauf (`/api/calls`), Einstellungen (`/api/settings`) + WebSocket `/ws` pro Gespräch |
| `app/session.py` | ein Gespräch: Ohr → Gehirn → Mund, Unterbrechen, Latenzmessung, Hintergrund-Analyse, Ende |
| `app/stt.py` | Deepgram-Streaming + Erkennen, wann der Gründer fertig ist |
| `app/llm.py` | Claude-Streaming + Zerlegung in Sätze |
| `app/tts.py` | Stimmen-Anbieter (ElevenLabs, Deepgram) + WSOLA-Tempo |
| `app/interview.py` | Themen-Checkliste, Regeln (einmal nachhaken, nichts wiederholen), Briefing pro Antwort |
| `app/analyst.py` | Hintergrund-Analyst (Structured Output) + `save_result` (Tool Calling) |
| `app/prompts.py` | Regeln für die sprechende Agentin, Begrüßung |
| `app/storage.py` | SQLite: Gespräche + Nachrichten speichern, Verlauf lesen/löschen, Einstellungen, JSON-Notfallspeicher |
| `app/user_settings.py` | Einstellungen: prüfen (Pydantic), laden/speichern, in die Settings eines Gesprächs umwandeln |
| `app/usage.py` | Verbrauch pro Gespräch messen (Tokens, Audio-Sekunden, Zeichen) und Kosten ausrechnen |
| `web/` | Quellcode der Oberfläche (React, D48): `cd web; npm install; npm run build` → `static/ui/` |
| `static/` | Ausgelieferte Seite: `index.html`, gebaute App `ui/`, Mikrofon-Worklet |
| `scripts/` | Messungen (Latenz, Stimmen, Tempo), End-to-End- und Browser-Test, Nachhak-Test, Mac-Paket, Verlauf aufräumen |
| `docs/` | Plan, Entscheidungslog (D1–D51), Systemdesign `docs/design/voice-agent.md` + Diagramm `voice-agent-architecture.html` |
