# Entscheidungslog

Jede Entscheidung: was, welche Alternativen, warum, welcher Kompromiss.
Status: **entschieden** (umgesetzt oder fest geplant) · **offen** (wird gemessen).

---

## D1 – Kaskade (STT → LLM → TTS) statt Speech-to-Speech-Modell · entschieden
- **Alternativen:** Speech-to-Speech (z. B. OpenAI Realtime, Gemini Live); gehostete Plattform (VAPI); Framework (LiveKit Agents, Pipecat).
- **Warum:** Volle Kontrolle über jede Stufe: echtes Transkript, eigener Gesprächsstand, Tool Calls, beste Komponente pro Stufe
  (z. B. deutsche Stimme frei wählbar). Ich kann jede Zeile erklären und jede Stufe einzeln messen.
- **Kompromiss:** Drei Netzwerk-Hops statt einem → mehr Latenz. Gegenmittel: Streaming in jeder Stufe, Satz-für-Satz-TTS.
  Turn-Erkennung und Unterbrechen muss ich selbst bauen (ein Framework würde das mitbringen).

## D2 – Python (FastAPI) + schlichtes HTML/JS · entschieden
- **Alternativen:** TypeScript/Next.js; Pipecat (Python-Framework).
- **Warum:** Python kenne ich am besten; ein Prozess, keine Build-Tools; WebSocket für Audio in beide Richtungen.
  FastAPI ist Standard, gut lesbar.
- **Kompromiss:** Kein React-Komfort im UI; dafür weniger bewegliche Teile.

## D3 – Speech-to-Text: Deepgram Nova-3 (Streaming) · entschieden
- **Alternativen:** AssemblyAI, Whisper (OpenAI), Browser-Web-Speech-API.
- **Warum:** Echtes Streaming mit Zwischenergebnissen, Endpointing (erkennt Sprechpause) und `UtteranceEnd`-Signal;
  gutes Deutsch; Schlüssel vorhanden. Web-Speech-API wäre gratis, aber browserabhängig und nicht kontrollierbar.
- **Kompromiss:** Abhängigkeit von einem Anbieter; Endpointing-Zeit ist ein Abwägen zwischen „unterbricht Denkpausen" und „wirkt langsam".

## D4 – Text-to-Speech umschaltbar: Deepgram und ElevenLabs · entschieden
- **Alternativen:** nur ein Anbieter; OpenAI TTS; Google Cloud TTS.
- **Warum:** ElevenLabs klingt am natürlichsten (Anforderung „möglichst wenig nach Maschine"); Deepgram ist schnell,
  günstig, deutsch (Aura-2 seit Dez. 2025, neuer: Flux TTS auf `/v2/speak`), Schlüssel schon vorhanden.
  Gemeinsame Schnittstelle → Anbieter ist eine Einstellung, und ich kann beide im Vergleich zeigen. Zweiter Anbieter = Fallback in der Demo.
- **Kompromiss:** Etwas mehr Code (zwei Adapter).

## D5 – Sprache: Deutsch als Standard, Englisch als Einstellung · entschieden
- **Warum:** Challenge und Firma sind deutschsprachig; Sprache ist zugleich eine der geforderten Einstellungen.
- **Kompromiss:** Prompts, Stimmen und STT-Sprache müssen pro Sprache gepflegt werden.

## D6 – Schneller Pfad / langsamer Pfad für die Gesprächsführung · entschieden (Umsetzung Phase 2)
- **Alternativen:** Alles im Prompt (LLM merkt sich selbst, was geklärt ist); Tool Call im Antwortpfad.
- **Warum:** Das Antwort-Modell soll nur schnell sprechen. Ein zweiter Aufruf im Hintergrund extrahiert nach jeder
  Gründer-Antwort die Fakten in ein JSON (Thema → offen/vage/geklärt, Nachfrage gestellt ja/nein).
  „Hakt einmal nach" wird dadurch eine Regel im Code (Zähler), nicht nur eine Bitte im Prompt → verlässlich.
- **Kompromiss:** Zwei LLM-Aufrufe pro Turn (Kosten) und der Stand hinkt ggf. eine Antwort hinterher, falls der Extraktor
  langsamer ist als der Gründer.

## D7 – Speicherung: SQLite · entschieden
- **Alternativen:** JSON-Dateien; Postgres.
- **Warum:** Eine Datei, keine Infrastruktur, trotzdem echte Abfragen (Liste mit Zeitstempel, Detailansicht).
- **Kompromiss:** Nicht für viele gleichzeitige Nutzer gedacht – für eine Demo/PoC richtig dimensioniert.

## D8 – LLM-Modell für die Antworten · offen (Messung Phase 0)
- **Kandidaten:** Claude Opus 5.5, Sonnet 5.5, Haiku 5.5 (jeweils niedriger Effort).
- **Kriterium:** Zeit bis zum ersten ganzen Satz (Latenz) vs. Gesprächsqualität (gute Nachfragen).
- **Messung 14.11.2026** (`scripts/bench_latency.py`, deutscher Interview-Prompt, 5 Läufe, Median):

  | Konfiguration | erstes Token | erster Satz | komplett |
  |---|---|---|---|
  | Opus 5.5, effort low | 1,25 s | 1,65 s | 1,96 s |
  | Sonnet 5.5, effort low | 0,88 s | 1,22 s | 1,87 s |
  | Sonnet 5.5, Thinking aus (`between_tools`) | 0,74 s | 1,08 s | 1,75 s |
  | Haiku 5.5, effort low | 0,64 s | 0,85 s | 1,12 s |
  | Haiku 5.5, Thinking aus | 0,59 s | 0,79 s | 1,04 s |

  Beobachtung: Opus allein frisst schon fast das ganze Budget → raus. Haiku (Thinking an) wechselte einmal
  ungefragt von „Sie" zu „ihr" → Tonalität muss als feste Regel in den Prompt.
- **Ergebnis (14.11.2026):** Antworten mit **Haiku 5.5, Thinking aus** (≈ 0,8 s bis zum ersten Satz).
  Hintergrund-Aufgaben (Gesprächsstand, Zusammenfassung) ab Phase 2 mit Sonnet 5.5 – dort zählt Qualität, nicht Tempo.
  Wird nach echten Testgesprächen überprüft; das Modell bleibt eine Einstellung.

## D9 – TTS-Stimme/Modell · offen (Messung Phase 0/1)
- **Kandidaten:** Deepgram Aura-2 (deutsch), Deepgram Flux TTS (deutsch), ElevenLabs Flash.
- **Kriterium:** Zeit bis zum ersten Audio + Natürlichkeit (Hörtest).
- **Messung 14.11.2026** (REST-Streaming, linear16 24 kHz, 5 Läufe, Median, Satz mit ~6 s Audio):

  | Stimme | erstes Audio | komplett |
  |---|---|---|
  | Deepgram Aura-2 julius-de | 0,25 s | 3,0 s |
  | Deepgram Aura-2 elara-de | 0,25 s | 3,4 s |
  | Deepgram Flux tobias-de | 0,32 s | 3,9 s |
  | Deepgram Flux verena-de | 0,32 s | 4,0 s |

  Audio wird schneller erzeugt als abgespielt → nur „erstes Audio" zählt für die Latenz. ElevenLabs folgt, sobald ein Key da ist.
- **Ergebnis (Hörtest 14.11.2026):** Deepgram **Aura-2 Elara** (`aura-2-elara-de`) klingt am natürlichsten. Wunsch: etwas schneller sprechen → D10.

## D10 – Sprechtempo: Zeitstreckung (WSOLA) auf dem Server · entschieden, Faktor 1,16 (Hörtest 14.11.2026)
- **Problem:** Deepgram-Parameter `speed` gibt es, aber nicht für deutsche Aura-2-Stimmen.
  Test: `HTTP 400 – "Requested model does not support the 'speed' parameter."`
- **Alternativen:** Flux-Stimme (hat `speed`, klingt aber weniger gut); Wiedergabe im Browser schneller abspielen
  (`playbackRate` → Mickey-Maus-Effekt, Tonhöhe steigt); ElevenLabs (hat `speed`, später als Option).
- **Lösung:** WSOLA (Waveform Similarity Overlap-Add) über die Bibliothek `audiotsm`: Das Audio wird in kleine,
  überlappende Stücke (~20–50 ms) geschnitten und dichter wieder zusammengesetzt; an jeder Naht wird die Stelle
  gesucht, an der die Wellenformen am besten zusammenpassen. Ergebnis: schneller, Tonhöhe bleibt gleich.
  Läuft stückweise (Streaming) → praktisch keine zusätzliche Latenz.
- **Kompromiss:** Ab ca. 1,15× hörbare Artefakte möglich; etwas CPU auf dem Server; eine Abhängigkeit mehr.
- **Gefundener Fehler (Phase 1):** WSOLA gibt nur ganze Blöcke aus und verschluckt die letzten ~70 ms.
  Lösung: vor dem Abschluss 100 ms Stille anhängen → abgeschnitten wird nur Stille, nie das Wortende (Test vorhanden).

## D11 – Latenz im echten Gesprächsfluss · entschieden (Phase 1, 14.11.2026)
Gemessen mit `scripts/e2e_call.py`: ein künstlicher Gründer (Deepgram-Stimme Julius) spricht in Echtzeit
mit dem Server; gemessen wird vom Ende des letzten Wortes bis zum ersten Ton des Agenten.

| Schritt | Problem | Maßnahme | Wirkung |
|---|---|---|---|
| Stimme | Deepgram schließt Verbindungen nach ~2 s Leerlauf → jede Antwort zahlt ~0,35 s Verbindungsaufbau | Kostenlose Vorwärm-Anfrage, sobald der Gründer fertig ist – läuft parallel, während Claude denkt | 0,64 s → 0,19–0,33 s |
| Claude | Langer erster Satz verzögert den Start der Stimme | Erster Teil darf schon am Komma enden (ab 4 Wörtern); Prompt: kurze Reaktion zuerst | Stimme startet früher |
| Pause erkennen | 400 ms Stille + Verarbeitung ≈ 0,75–1,1 s | 300 ms; dafür Schutz vor Abschneiden (siehe D12) | 0,64–0,82 s |

Ergebnis (4 Antworten): 2,41 / 2,46 / 1,86 / 1,76 s. Größter verbleibender Posten: Claudes erstes Token
schwankt zwischen 0,67 und 1,38 s (Anbieter-seitig). Nächster Hebel: spekulativ starten (Claude + Stimme schon
beim Satzende im Zwischenergebnis vorbereiten, Ton aber erst nach bestätigtem Turn-Ende abspielen).
- **Kompromiss:** Vorwärm-Anfrage = eine zusätzliche (kostenlose) Anfrage pro Turn; Komma-Split kann die Betonung
  minimal verändern.

## D12 – Turn-Ende und Unterbrechen · entschieden (Phase 1)
- **Problem:** Deepgram meldete eine Pause mitten im Wort („… aus der Gast | ronomie“) → Agent fiel ins Wort.
- **Lösung:** Eine Pause zählt nur, wenn der Satz mit . ? ! endet. Sonst warten auf `UtteranceEnd`
  (~1 s ohne neue Wörter). Billig, erklärbar, mit Tests abgesichert.
- **Barge-in:** Spricht der Gründer ≥ 2 Wörter, während der Agent spricht oder denkt → Agent verstummt sofort,
  Browser leert die Audio-Warteschlange, im Verlauf bleibt nur das tatsächlich Gesagte.
- **Kompromiss:** Unfertige Sätze kosten ~0,4 s mehr Wartezeit; Echo über Lautsprecher kann ein falsches
  Unterbrechen auslösen → Browser-Echo-Unterdrückung an, Demo mit Kopfhörern.

## D14 – Stimme gewechselt: ElevenLabs „Bella“ mit eleven_v4_turbo · entschieden (14.11.2026)
- **Anlass:** Test auf dem Mac – Tempo gut, aber Elara klang zu wenig natürlich.
- **Hürde:** ElevenLabs-Gratisplan erlaubt Bibliotheks-Stimmen (native deutsche Stimmen) nicht per API
  (`HTTP 402: Free users cannot use library voices via the API`). Die Standard-Stimmen funktionieren gratis;
  sie sind englische Muttersprachler, die Modelle sprechen damit aber Deutsch.
- **Hörtest:** 5 Standard-Stimmen × 2 Modelle (`scripts/elevenlabs_voices.py`). Gewählt: Bella mit v4 Turbo.

  | Modell | erstes Audio (Median) | Bemerkung |
  |---|---|---|
  | eleven_flash_v2_5 | 0,17 s | schnellstes, halber Preis, `speed` wirkt |
  | eleven_v4_turbo | 0,21 s | ausdrucksstärker; ignoriert `speed` (getestet: gleiche Länge bei 1,0 und 1,16) |
- **Im Gespräch gemessen** (E2E, 4 Antworten): **1,68 / 1,76 / 1,76 / 1,77 s** – alle unter 2 s;
  Stimme bis erstes Audio 0,12–0,18 s (Elara: ~0,27 s).
- **Architektur:** Gemeinsame Schnittstelle (`stream`, `warm_up`, `stretch`) → Anbieterwechsel = eine Einstellung.
  Fehlt Key oder Stimme, fällt die App automatisch auf Deepgram Elara zurück (= Fallback für die Demo).
  `previous_text` gibt ElevenLabs den vorigen Satz mit → gleichmäßigere Betonung über Satzgrenzen.
- **Kompromiss:** Leichter englischer Akzent möglich; Gratisplan hat ein Monatskontingent und ist nur für
  private Nutzung; native deutsche Stimme bräuchte den Starter-Plan (~5–6 $/Monat).

## D13 – Testen ohne Mikrofon · entschieden (Phase 1)
- **Unit-Tests** (`pytest`, 16 Tests) für die reine Logik: Satz-Zerlegung, Turn-Erkennung, Tempo, Uhr.
- **End-to-End-Test** (`scripts/e2e_call.py`): synthetischer Gründer über den echten WebSocket – prüft die ganze
  Kette inklusive Latenz, reproduzierbar, ohne dass jemand sprechen muss.
- **Kompromiss:** TTS-Stimme als Gründer ist sauberer als echte Sprache (keine Ähs, kein Raumhall) → echte Tests im Browser bleiben nötig.
