# Startup-Erstgespräch – AI Voice-Agent

Web-basierter Voice-Agent, der ein Erstgespräch mit Startup-Gründern führt
(Coding Challenge unfuture Advisory). Gründer sprechen im Browser, der Agent antwortet mit Stimme.

**Kette:** Browser-Mikrofon → Deepgram Nova-3 (Speech-to-Text) → Claude Haiku 5.5 (Antwort) →
Deepgram Aura-2 „Elara“ (Text-to-Speech, per WSOLA auf 1,16× beschleunigt) → Browser-Lautsprecher.
Alles läuft im Streaming; der erste Satz wird gesprochen, während Claude den Rest schreibt.

## Starten

1. Python 3.11+ und die Abhängigkeiten:
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. `.env.example` nach `.env` kopieren und die Keys eintragen (Anthropic, Deepgram).
3. `start.bat` doppelklicken – oder:
   ```
   .venv\Scripts\python -m uvicorn app.main:app --port 8000
   ```
4. Im Browser (Chrome) `http://127.0.0.1:8000` öffnen → „Gespräch starten“ → Mikrofon erlauben.
   Kopfhörer verhindern, dass der Agent sich selbst hört.

### Auf dem Mac

Ordner kopieren, dann im Terminal:
```
cd ~/Desktop/unfuture_voice_agent
bash setup-mac.sh     # einmalig: Python-Umgebung, Pakete, Keys, Tests
bash start-mac.sh     # startet den Server und öffnet den Browser (Beenden: Ctrl+C)
```

## Tests

```
.venv\Scripts\python -m pytest            # Logik: Satz-Zerlegung, Turn-Erkennung, Tempo, Uhr
.venv\Scripts\python scripts\e2e_call.py  # simuliertes Gespräch gegen den laufenden Server (kostet Cent-Beträge)
```

## Aufbau

| Datei | Aufgabe |
|---|---|
| `app/main.py` | Webserver: Seite + WebSocket `/ws` pro Gespräch |
| `app/session.py` | ein Gespräch: verbindet Ohr → Gehirn → Mund, Unterbrechen, Latenzmessung |
| `app/stt.py` | Deepgram-Streaming + Erkennen, wann der Gründer fertig ist |
| `app/llm.py` | Claude-Streaming + Zerlegung in Sätze |
| `app/tts.py` | Stimmen-Anbieter + WSOLA-Tempo |
| `app/prompts.py` | System-Prompt und Begrüßung |
| `static/` | Browser: Mikrofon (AudioWorklet), Wiedergabe, Transkript |
| `docs/` | Plan und Entscheidungslog |
