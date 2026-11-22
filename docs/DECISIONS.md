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

## D6 – Schneller Pfad / langsamer Pfad für die Gesprächsführung · umgesetzt (Phase 2, Details D15–D17)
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

## D8 – LLM-Modell für die Antworten · entschieden (Haiku 5.5)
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
- **Phase 2:** Der simulierte Gründer ist jetzt Claude Haiku mit einem Faktenblatt („Greenloop“). Er antwortet live auf
  jede Frage, die erste Traktions-Antwort absichtlich vage → testet Nachhaken, Themenwechsel, Abschluss und Ergebnis.

---

# Phase 2 – Gesprächsführung

## D15 – Themen-Checkliste mit Zähler im Code · umgesetzt (Phase 2)
- **Was:** Sechs Themen (Team, Produkt & Stand, Traktion, Markt & Wettbewerb, Finanzierungsbedarf, Geplante Runde),
  jedes mit Status *offen / vage / geklärt*, Notizen und einem **Frage-Zähler**. Ein Thema ist abgeschlossen, wenn es
  geklärt ist **oder** zweimal danach gefragt wurde (Frage + genau eine Nachfrage).
- **Warum:** „Hakt einmal nach“ und „wiederholt sich nicht“ sind Regeln, die immer gelten müssen. Ein Zähler im Code
  ist verlässlich; eine Bitte im Prompt nicht. Die Themen sind Daten → in Phase 4 als Fragenkatalog einstellbar.
- **Wer zählt?** Das Hintergrund-Modell sagt nur, *welches* Thema die letzte Frage hatte. Gezählt wird im Code – jede
  Agent-Nachricht genau einmal, auch wenn die Analyse zweimal läuft (Test vorhanden).
- **Kompromiss:** Eine Frage, die zwei Themen berührt, zählt für beide. *(Abgelöst durch D40: Seit 16.11. zählt nur das Hauptthema einer Frage.)*

## D16 – Explizite Anweisung pro Antwort statt weicher Regeln · umgesetzt (Phase 2)
- **Problem (Test 1):** Mit allgemeinen Regeln („nicht nach Geklärtem fragen“) fragte Haiku viermal nach Traktion.
- **Lösung:** Der Code baut vor jeder Antwort ein Briefing mit Namen: „War die letzte Antwort zu *Traktion* vage, hake
  einmal nach; sonst frage nach *Markt & Wettbewerb*. Tabu: Team, Produkt.“ Dazu: max. 35 Wörter, keine Doppelfragen,
  keine erfundenen Namen, Korrekturen nur kurz bestätigen.
- **Ergebnis (Test 2–4):** Jedes Thema höchstens zweimal gefragt (Ausnahme: Fragen, die zwei Themen berühren).
- **Kompromiss:** Der Code entscheidet die Reihenfolge; das Modell entscheidet nur, ob nachgehakt wird (es sieht die
  neueste Antwort, der Code noch nicht).

## D17 – Hintergrund-Analyst mit strukturierter Ausgabe · umgesetzt (Phase 2)
- **Was:** Nach jeder Agent-Antwort liest Claude **Sonnet 5.5** das ganze Gespräch und gibt den Stand als JSON zurück
  (Structured Output mit JSON-Schema → Format garantiert). Dauer ~3 s; niemand wartet darauf, weil der Gründer erst
  zuhört und dann antwortet.
- **Warum Sonnet:** Hier zählt Qualität (vage vs. geklärt richtig erkennen), nicht Tempo.
- **Absicherung:** Server-seitiger Fallback (`fallbacks: "default"`): Lehnt Sonnets Sicherheitsfilter fälschlich ab,
  läuft dieselbe Anfrage automatisch auf einem Ersatzmodell.
- **Kompromiss:** Der Stand hinkt eine Antwort hinterher → im Briefing steht das ausdrücklich, und das sprechende Modell
  sieht die neueste Antwort selbst. Kosten: ein zusätzlicher Sonnet-Aufruf pro Runde.

## D18 – Ergebnis per Tool Calling, parallel zur Verabschiedung · umgesetzt (Phase 2)
- **Was:** Am Ende ruft Claude das Tool `save_result` auf (Startup, Sektor, Stage, Team, Produkt, Traktion, Markt,
  Finanzierungsbedarf, Runde, offene Punkte, nächster Schritt, Zusammenfassung). `strict: true` garantiert das Schema;
  mein Code führt das Tool aus (speichert, zeigt die Ergebnis-Karte).
- **Messung:** ~7 s. Deshalb startet der Aufruf **gleichzeitig mit der Verabschiedung** (die ~10 s dauert) → das Ergebnis
  ist fertig, wenn die Stimme verstummt.
- **Hinweis:** Erzwingen eines Tools (`tool_choice`) ist bei Sonnet 5.5 nicht erlaubt → Steuerung über den Prompt,
  Prüfung im Code, ob das Tool wirklich aufgerufen wurde.

## D19 – Weiterreden erkennen, bevor man ins Wort fällt · umgesetzt (Phase 2)
- **Problem:** Mehrere Sätze mit Pausen („Hallo Mila. … Danke für die Zeit. … Wir sind Green Loop.“) → jede Pause nach
  einem vollständigen Satz beendet den Turn → Agent fängt an, wird unterbrochen.
- **Lösung:** Solange noch **kein Ton** der Antwort abgespielt wurde, wird die vorbereitete Antwort leise verworfen, sobald
  der Gründer weiterredet. Signal 1: erstes Wort im Zwischenergebnis (~1 s). Signal 2 (schneller): Deepgrams
  Sprachaktivitäts-Erkennung `SpeechStarted` (~0,2 s). Sicherheitsnetz: Kommen nach `SpeechStarted` keine Wörter
  (Rauschen), antwortet der Agent nach 1,5 s trotzdem → das Gespräch kann nie hängen bleiben.
- **Ergebnis:** Test 4: 6 Antworten leise verworfen, nur 2 hörbare Unterbrechungen (Test 3: 5); Latenz unverändert.
- **Kompromiss:** Verworfene Antworten kosten ein paar Tokens.

## D20 – Gesprächsende und Speichern · umgesetzt (Phase 2)
- **Automatisch:** Sind alle Themen abgeschlossen (oder will der Gründer aufhören), fasst der Agent zusammen und
  verabschiedet sich; danach legt der Server auf, sobald die Verabschiedung zu Ende gespielt ist.
- **Stopp-Knopf:** Erst Spracherkennung sauber schließen, dann Ergebnis erstellen, dann auflegen. (Gefundener Fehler:
  Während des Speicherns kam kein Audio mehr bei Deepgram an → nach 10 s trennte Deepgram → falsche Fehlermeldung.)
- **Tab geschlossen:** Gespräch wird trotzdem gespeichert.
- **Speicherort Phase 2:** eine JSON-Datei pro Gespräch in `data/calls/` (Transkript mit Zeitstempeln, Checkliste,
  Ergebnis, Latenzen). Phase 3: SQLite + Verlaufsansicht.

## D21 – Zahlen als Wörter statt Deepgram-Formatierung · umgesetzt (Phase 2)
- **Problem:** Mit `smart_format` wurden deutsche Zahlen zerstückelt („achthunderttausend“ → „8000000 0 0“) → der Agent
  fragte nach, der Gründer korrigierte.
- **Lösung:** `smart_format` aus, `punctuate` an (Satzzeichen braucht die Turn-Erkennung). Zahlen kommen als Wörter –
  Claude liest „achthunderttausend“ problemlos und schreibt in Notizen „800'000 CHF“.

## D22 – Versionsprüfung, Wächter und Test im echten Browser · umgesetzt (14.11.2026)
- **Anlass:** Test auf dem Mac: keine Checkliste, Stopp ohne Wirkung, Unterbrechungen. Im echten Browser (Chrome mit
  Fake-Mikrofon, `scripts/browser_test.py`) funktionierte dieselbe Version: Checkliste aktualisiert sich, Stopp zeigt nach
  7 s die Ergebnis-Karte. Wahrscheinliche Ursache: alter Browser-Tab oder alter Server mit altem Code.
- **Versionsprüfung:** Der Server berechnet einen Fingerabdruck des Codes (`APP_VERSION`). Die Seite trägt ihn mit;
  beim Verbinden vergleicht `app.js` beide und lädt sich bei Abweichung selbst neu. Die Version steht unten auf der Seite.
- **start-mac.sh:** Läuft noch ein alter Server dieses Projekts, wird er beendet und neu gestartet.
- **Wächter (ersetzt die Einzel-Lösung aus D19):** Hat der Gründer zuletzt gesprochen, antwortet niemand und ist es
  2 s still, antwortet die Agentin; liegen Wörter ohne Turn-Ende vor, schließt er den Turn. Garantiert: das Gespräch
  bleibt nie hängen – egal welches Signal fehlt. 5 Tests.
- **Test im echten Browser:** Chrome headless mit WAV-Datei als Mikrofon, gesteuert über das DevTools-Protokoll,
  Screenshots. Prüft das, was der Python-Test nicht sieht: Seite, Mikrofon-Worklet, Wiedergabe, Checkliste, Stopp-Knopf.

## D23 – Echtes Mikrofon: Sprachaktivität verwirft nichts mehr, Denkpausen bekommen 3 s · umgesetzt (14.11.2026)
- **Befund (Server-Log vom Mac):** Antworten brauchten über 3 s. Drei Ursachen:
  1. Nach „… mit Masterabschluss.“ wurde die vorbereitete Antwort zweimal verworfen, obwohl der Gründer nichts mehr
     sagte – Deepgrams Sprachaktivität (`SpeechStarted`) reagierte auf Atmen/Raumgeräusche. Erst der Wächter antwortete
     nach 2 s → 3,33 s. Im Test war das Fake-Mikrofon digital still, darum fiel es dort nicht auf.
  2. Denkpause mitten im Satz („… und ich bringe Erfahrung in“ – 2 s – „Computer Science“): Die Agentin wartete 2,2 s,
     fing an und wurde unterbrochen.
  3. Auf dem Mac fehlte der ElevenLabs-Key → Ersatzstimme.
- **Lösung:** (1) Sprachaktivität verlängert nur noch die Stille-Uhr, verwirft aber nichts; verworfen wird nur bei
  echten Wörtern. (2) Ein Satz ohne . ? ! wird weder von `speech_final` noch von `UtteranceEnd` beendet, sondern erst
  nach 3 s Stille (Wächter). Vollständige Sätze werden weiter sofort beantwortet. (3) Die aktive Stimme steht unten auf
  der Seite, inklusive Hinweis, wenn die Ersatzstimme läuft.
- **Lehre:** Simulierte Tests sind sauberer als die Wirklichkeit. Das Server-Log mit Latenz pro Schritt und „via“ hat
  die Ursache in Minuten gezeigt.
- **Kompromiss:** Unvollständige Sätze kosten bis zu 3 s Wartezeit – bewusst, weil dort fast immer noch etwas kommt.

## D24 – Stimmen-Ausfall: automatisch auf die Ersatzstimme umschalten · umgesetzt (14.11.2026)
- **Befund (Mac):** Nach dem Eintragen des ElevenLabs-Keys blieb die Seite bei „Verbinde …“ stehen. Ursache: Schlägt
  die Stimmen-Anfrage fehl (falscher Key, Kontingent leer, Ausfall), brach die Antwort mit einer Exception ab, die
  niemand auffing – keine Begrüßung, kein Status, die Seite wartete ewig.
- **Lösung:** `_say_safely()`: Fehlt die Stimme, schaltet das Gespräch auf Deepgram Elara um, wiederholt den Satz und
  zeigt den Grund an („ElevenLabs HTTP 401: Invalid API key – Ersatzstimme spricht weiter“). Fällt auch die
  Ersatzstimme aus, erscheint eine Fehlermeldung statt eines stillen Hängers.
- **Test:** Unit-Test mit einer absichtlich kaputten Stimme + Browser-Test mit absichtlich falschem Key: Gespräch läuft
  weiter (1,78 s), Hinweis sichtbar.
- **Lehre:** Jeder externe Dienst kann ausfallen. Ausfall eines Dienstes darf das Gespräch nicht stoppen – das ist der
  praktische Nutzen der gemeinsamen Schnittstelle aus D4.

## D25 – Speicherung in SQLite: zwei Tabellen, Details als JSON · umgesetzt (15.11.2026)
- **Anforderung:** vergangene Gespräche mit Zeitstempel ansehen; Ergebnis strukturiert speichern.
- **Lösung:** eine Datei `data/calls.db` (SQLite, in Python eingebaut – kein Datenbank-Server nötig).
  - Tabelle `calls`: eine Zeile pro Gespräch. Eigene Spalten für alles, was die Verlaufsliste zeigt und sortiert
    (Start, Ende, Grund des Endes, Startup-Name, Themen geklärt x/6, Antwortzeit Ø/max). Die verschachtelten Teile
    (Ergebnis, Checkliste, Einstellungen, Latenzen) als JSON-Text.
  - Tabelle `messages`: eine Zeile pro Wortbeitrag (wer, was, wann), verknüpft über `call_id`
    (ein Gespräch – viele Nachrichten). Löschen eines Gesprächs löscht seine Nachrichten mit (`ON DELETE CASCADE`).
- **Warum Ergebnis als JSON und nicht in eigenen Spalten?** Die Felder kommen aus dem Tool-Schema von `save_result` und
  ändern sich, sobald der Fragenkatalog einstellbar ist (Phase 4). JSON braucht dafür keine Tabellenänderung. Was
  gefiltert oder sortiert wird, liegt dagegen in echten Spalten – die Liste ist eine einzige SQL-Abfrage.
- **Warum SQLite und nicht weiter JSON-Dateien?** Liste sortiert in einer Abfrage statt alle Dateien zu lesen;
  Transaktion: ein Gespräch wird ganz oder gar nicht gespeichert; später Suche/Auswertung per SQL möglich.
  Warum nicht Postgres? Ein Nutzer, eine Maschine, Demo – ein Server wäre nur zusätzlicher Betriebsaufwand.
- **Gemessen:** Speichern eines Gesprächs mit 30 Nachrichten ~7 ms (max. 20 ms), Liste ~2 ms, ein Gespräch laden ~2 ms.
- **Nie das Gespräch blockieren:** SQLite arbeitet blockierend. Darum speichert die Session über
  `asyncio.to_thread(...)`, und die REST-Endpunkte sind normale `def`-Funktionen (FastAPI führt sie in einem
  Thread aus). So stockt ein laufendes Gespräch nie, auch wenn gleichzeitig jemand den Verlauf öffnet.
- **REST:** `GET /api/calls` (Liste), `GET /api/calls/{id}` (ein Gespräch komplett), `DELETE /api/calls/{id}`.

## D26 – Kein Gespräch geht verloren: JSON-Notfallspeicher + Übernahme beim Start · umgesetzt (15.11.2026)
- **Übernahme:** Beim Serverstart werden JSON-Dateien aus `data/calls/` in die Datenbank übernommen und nach
  `data/calls/imported/` verschoben (nie doppelt; Doppelt-Schutz zusätzlich über den Startzeitpunkt). So landen die
  7 Gespräche aus Phase 2 – und auf dem Mac dessen eigene Testgespräche – automatisch im Verlauf.
- **Notfall:** Schlägt das Schreiben in die Datenbank fehl (Datei gesperrt, Platte voll), speichert `save_call` das
  Gespräch als JSON-Datei. Beim nächsten Start übernimmt der Import sie automatisch. Ein kaputtes JSON bleibt liegen
  und wird im Log gemeldet.
- **Tests:** 6 Unit-Tests (`tests/test_storage.py`): Gespräch kommt unverändert zurück, Liste neueste zuerst,
  Name ohne Ergebnis, Löschen inkl. Nachrichten, Import nur einmal, Notfall-JSON wird später übernommen.

## D27 – Verlauf im Browser · umgesetzt (15.11.2026)
- **Bedienung:** Knopf „Verlauf“ oben rechts → links die Liste (Datum, Uhrzeit, Dauer, Startup, Themen geklärt,
  Ende), rechts das gewählte Gespräch: Ergebnis-Karte, Transkript mit Uhrzeit jeder Nachricht, Checkliste am Ende,
  Antwortzeit Ø/max, Löschen (mit Rückfrage). Nach jedem Gespräch führt „Im Verlauf öffnen“ direkt dorthin.
- **Wiederverwendung:** Sprechblasen, Checkliste und Ergebnis-Karte sind dieselben Funktionen wie im Live-Gespräch –
  ein gespeichertes Gespräch sieht aus wie ein gerade beendetes.
- **Während eines Gesprächs** ist der Verlauf gesperrt: Die Live-Ansicht muss sichtbar bleiben.
- **Nebenbei behoben:** `display: flex` überstimmte das `hidden`-Attribut – die Latenz-Zeile stand schon vor der ersten
  Antwort da („–“). Globale Regel `[hidden] { display: none !important }`.
- **Test:** `scripts/browser_test.py` öffnet nach dem Gespräch den Verlauf und prüft, dass das neue Gespräch oben steht;
  `--history-only` prüft nur den Verlauf (ohne Gespräch, ohne API-Kosten). Handybreite 390 px geprüft.

## D28 – Einstellungen: sechs Stück, auf dem Server gespeichert, geprüft, ab dem nächsten Gespräch · umgesetzt (15.11.2026)
- **Anforderung:** mindestens zwei Einstellungen. Umgesetzt sind sechs: Name der Agentin, Anrede (Sie/Du), Sprache
  des Gesprächs (Deutsch/English), Stimme (ElevenLabs Bella / Deepgram), Geduld (zügig/normal/geduldig),
  Fragenkatalog (Themen an/aus, Titel und Ziel ändern, eigene Themen).
- **Wo gespeichert?** Auf dem Server in derselben SQLite-Datei (Tabelle `settings`, ein JSON-Eintrag) – nicht im
  Browser. So gelten sie für jeden Browser auf dem Rechner und überleben einen Neustart.
- **Prüfung:** `UserSettings` (Pydantic) beschreibt jede erlaubte Eingabe: Name 1–20 Zeichen, Sprache nur de/en,
  mindestens ein aktives Thema, eindeutige Themen-IDs, keine unbekannten Felder. FastAPI prüft jede Anfrage
  automatisch dagegen und antwortet bei Fehlern mit HTTP 422 – Ungültiges wird nie gespeichert. Die Seite prüft
  dasselbe vorher, damit die Meldung verständlich ist und der Cursor im richtigen Feld steht.
- **Wann gelten sie?** Ab dem nächsten Gespräch: Beim Start lädt der Server die gespeicherten Einstellungen und
  macht daraus `Settings` für genau dieses Gespräch (`user_settings.for_call`). Ein laufendes Gespräch ändert sich
  nie; während eines Gesprächs sind Einstellungen und Verlauf gesperrt.
- **Nachvollziehbar:** Jedes Gespräch speichert seine Einstellungen mit; der Verlauf zeigt sie an
  („Lea · Deutsch · Du · Geduld geduldig“).
- **Für Tests:** Die Umgebungsvariable `TTS_PROVIDER=deepgram` gewinnt gegen die gewählte Stimme (spart Guthaben).

## D29 – Sprache: Gespräch auf Englisch, Regeln und Auswertung bleiben deutsch · umgesetzt (15.11.2026)
- **Was wechselt:** Spracherkennung (Deepgram `language=en`), Begrüßung, Stimme (ElevenLabs `language_code=en`;
  Deepgram-Stimme Thalia statt Elara) und eine zusätzliche Regel im Prompt: „Sprich ausschließlich Englisch, auch wenn
  diese Anweisungen deutsch sind.“ Satz-Zerlegung kennt jetzt auch englische Abkürzungen (e.g., Mr., vs.).
- **Was bleibt deutsch:** Regeln, Briefing, Checkliste, Ergebnis. Grund: eine Regel-Sammlung statt zwei, die
  auseinanderlaufen; und die Ergebnisse aller Gespräche sind für das (deutschsprachige) Team einheitlich.
- **Test:** Englisches Gespräch im Browser – die Agentin sprach durchgehend Englisch, Ergebnis deutsch, Antwort
  nach 1,99–2,02 s.
- **Kompromiss:** Ein Prompt in der Zielsprache wäre minimal robuster; die Mischung hat im Test nicht gestört.
  Anrede Du/Sie gibt es nur auf Deutsch.

## D30 – Geduld: drei Stufen statt Millisekunden · umgesetzt (15.11.2026)
| Stufe | Pause bis Antwort (Endpointing) | Ersatzsignal | Warten mitten im Satz |
|---|---|---|---|
| zügig | 250 ms | 1,0 s | 2,0 s |
| normal | 300 ms | 1,0 s | 3,0 s |
| geduldig | 600 ms | 1,5 s | 4,5 s |
- **Warum Stufen?** Niemand weiß, was „endpointing 600“ bedeutet; „geduldig – für Gründer, die beim Sprechen
  nachdenken“ versteht jeder. Die Seite erklärt jede Stufe in einem Satz.
- **Gemessen (geduldig):** Pause 1,0 s statt 0,7 s → jede Antwort ~0,3 s später; einmal kam nur das Ersatzsignal
  (1,5 s) → 3,7 s. Genau der Kompromiss: weniger ins Wort fallen, dafür langsamer.

## D31 – Fragenkatalog: Themen sind Daten · umgesetzt (15.11.2026)
- Themen an/aus, Titel und Ziel ändern, bis zu 10 Themen inkl. eigener (z. B. „Geschäftsmodell“). Checkliste,
  Briefing und Analyst arbeiten ohnehin mit der Themenliste – sie bekommen jetzt einfach die aus den Einstellungen.
- **Ergebnis:** Das Tool `save_result` hat ein neues Feld `further_topics` für eigene Themen. Felder abgewählter
  Standard-Themen setzt der Code nach dem Tool Call auf „nicht abgefragt“ (`apply_catalogue`) – im Test hatte das
  Modell „nicht genannt“ geschrieben. Wieder: Was immer gelten muss, steht im Code.
- **Test:** Gespräch mit „Lea“, Du, geduldig, ohne „Runde“, mit „Geschäftsmodell“ → Begrüßung und Fragen im Du,
  eigenes Thema in Checkliste und Ergebnis.

## D32 – Kosten pro Gespräch: gemessen, nicht geschätzt · umgesetzt (15.11.2026)
- **Was gezählt wird** (`app/usage.py`, `UsageMeter`): Claude-Tokens pro Zweck aus dem `usage`-Feld jeder Antwort
  (Antworten = Haiku, Mitschreiben = Sonnet, Ergebnis = Sonnet), Sekunden Mikrofon-Audio an Deepgram, Zeichen an die
  Stimme pro Anbieter. Auch abgebrochene Antworten (Unterbrechen) zählen: Der Stream liefert die Tokens bis dahin.
- **Preise** (Preislisten vom 15.11.2026, USD): Haiku 5.5 $0,10 / $0,50 und Sonnet 5.5 $2 / $10 pro 1 Mio. Eingabe- /
  Ausgabe-Tokens; Deepgram Nova-3 Streaming $0,0048/min (Aktionspreis, regulär $0,0077), Aura-2 $0,030 / 1000 Zeichen;
  ElevenLabs v4 Turbo $0,04 / 1000 Zeichen (Gratisplan: 10.000 Zeichen inklusive).
- **Gespeichert:** pro Gespräch `usage` (JSON) und `cost_usd` – zwei neue Spalten. Ältere Datenbanken (z. B. auf dem
  Mac) bekommen sie beim Öffnen automatisch (`_migrate`: `ALTER TABLE … ADD COLUMN`, eine kleine Schema-Migration).
- **Sichtbar:** Ergebnis-Karte („Kosten dieses Gesprächs ≈ …“, aufgeteilt) und Verlauf.
- **Gemessen** (vollständiges simuliertes Interview, 19 Gründer-Antworten, 7 min 14 s, Stimme Deepgram): Antworten (Haiku, 19 Anfragen, 53.805 / 1.503 Tokens) $0,006 · Mitschreiben (Sonnet, 10 Anfragen, 27.433 / 6.050) $0,115 · Ergebnis (Sonnet, 1 Tool Call) $0,026 · Spracherkennung 7,2 min $0,035 · Stimme 3.300 Zeichen $0,099 → **$0,28 pro Gespräch** (≈ 3,9 Cent pro Minute); mit ElevenLabs Bella ≈ $0,31.
- **Erkenntnis:** Das schnelle Modell ist fast gratis (2 %); den größten Teil kosten das Mitschreiben mit Sonnet (41 %) und die Stimme (35 %). Nächste Hebel: Prompt-Caching für den wachsenden Verlauf beim Analysten, den Analysten seltener laufen lassen. **Wichtig für die Demo:** Der ElevenLabs-Gratisplan (10.000 Zeichen pro Monat) reicht nur für rund drei ganze Gespräche – Guthaben vorher prüfen, sonst spricht die Ersatzstimme.
- **Kompromiss:** Die Kosten des simulierten Gründers (Test-Werkzeug) zählen nicht mit; ein Fallback-Modell nach einer
  Ablehnung würde mit Sonnet-Preisen gerechnet.

## D33 – Demo-Vorbereitung · umgesetzt (15.11.2026)
- **Vollständiger Test des automatischen Endes** (`scripts/e2e_call.py`) nach Phase 3 und 4: Lauf 1 endete automatisch nach 7 min 14 s (`completed`), 12 Antworten, Median 1,82 s, 10 von 12 unter 2 s, $0,28 – und fand Fehler D34. Lauf 2 (nach der Korrektur): Antworten 1,42–2,40 s (Median 1,65 s). Mittendrin fiel das Internet dieses PCs rund 20 Sekunden aus (DNS): Antworten scheiterten, der Wächter versuchte es im Sekundentakt erneut, danach lief das Gespräch weiter (eine Antwort nach 21 s). Das Testskript brach danach wegen Zeitüberschreitung ab – das Gespräch wurde trotzdem gespeichert („Verbindung getrennt“, $0,21). Ein unfreiwilliger, aber guter Test für D22 (Wächter) und D20/D26 (nichts geht verloren).
- **Demo-Ablauf, Spickzettel und Plan B** stehen im (privaten) Lernguide, Abschnitt „Demo“.
- **`scripts/clean_history.py [--keep N]`:** sichert die Datenbank (SQLite-Backup, auch bei laufendem Server
  konsistent) und löscht alte Testgespräche; Einstellungen bleiben. Damit zeigt der Verlauf in der Demo nur echte
  Gespräche statt „Green Newb“ und „Greenhouse“.

## D34 – Abgeschlossene Themen zeigen nicht mehr, was fehlt · umgesetzt (15.11.2026)
- **Befund (Lauf 1):** dritte Frage zum Markt („Eine Frage noch zum Markt: Wie groß ist das Marktvolumen …?“), obwohl
  Markt nach Frage und Nachfrage abgeschlossen war und auf der Tabu-Liste stand.
- **Ursache:** Der Gesprächsstand im Briefing zeigte bei dem abgeschlossenen Thema noch „(fehlt: Marktvolumen …)“ –
  zwei widersprüchliche Signale im selben Prompt; Haiku folgte dem konkreteren.
- **Lösung:** Abgeschlossene, nicht geklärte Themen stehen als „vage, abgeschlossen (schon nachgehakt)“ ohne „fehlt“.
  Was fehlt, landet weiterhin in den offenen Punkten des Ergebnisses. Unit-Test dazu.
- **Lauf 2:** Markt nur einmal gefragt. Die „3“ bei Traktion war keine Wiederholung: Die Frage nach dem Preismodell im
  Verhältnis zu den Absichtserklärungen berührte Markt und Traktion und zählt für beide (Kompromiss aus D15).
- **Lehre:** Bricht ein Modell eine Regel, zuerst im eigenen Prompt nach dem Widerspruch suchen, statt die Regel lauter
  zu formulieren.

## D35 – Antwort schon vorbereiten, während der Gründer vielleicht nur nachdenkt · umgesetzt (15.11.2026)
- **Befund (Noah, Mac):** Antworten über 4 s. Ursache war D23: Nach einem Satz ohne . ? ! wurde der Turn erst nach
  3 s Stille geschlossen – und erst *dann* begann Claude mit der Antwort (+ ~1,2 s). Das verletzt die Anforderung
  (Antwort nach höchstens 1–2 s). Mit echter Stimme fehlt das Satzzeichen am Ende offenbar oft.
- **Lösung (Noahs Idee):** Jede kurze Pause beendet den Turn – auch nach einem unvollständigen Satz, dann markiert als
  `complete=False`. Die Antwort wird **sofort** vorbereitet (Claude + Stimme). Nur ihr erster Ton wartet, bis seit dem
  letzten Wort `unfinished_silence_s` Stille herrscht (normal 1,5 s; zügig 1,0; geduldig 2,0). Redet der Gründer vorher
  weiter, wird die vorbereitete Antwort leise verworfen (Mechanismus aus D19) – niemand hört etwas.
- **Gemessen (Browser-Test mit Denkpausen):** „… ich als Informatiker und“ – 0,8 s Pause – weiter: Antwort vorbereitet,
  verworfen, keine Unterbrechung; Antwort auf den ganzen Satz nach 1,64 s. „… in Spitälern, und“ – dann Stille:
  Antwort nach 1,82 s (vorher ≈ 4,3 s). Weil die Vorbereitung selbst ~1,5–1,8 s dauert, muss meist gar nicht gewartet
  werden.
- **Kompromiss:** Eine Denkpause von mehr als ~1,5–1,8 s mitten im Satz wird jetzt beantwortet – redet der Gründer
  dann weiter, unterbricht er die Agentin (Barge-in ab 2 Wörtern) und sie antwortet danach auf alles. Lieber gelegentlich
  ein kurzes Überlappen als jedes Mal 4 s Stille. Wer mehr Geduld will: Einstellung „geduldig“ (2 s).
- **Für Produktion:** ein Modell, das das Turn-Ende am Inhalt erkennt (z. B. Deepgram Flux mit „eager end of turn“ oder
  ein Smart-Turn-Modell) statt nur an Pausen und Satzzeichen.
- **Sichtbar:** Die Latenz-Zeile zeigt „Warten auf Satzende“, wenn gehalten wurde; das Terminal-Log markiert
  unvollständige Sätze mit „[unfinished - answer prepared, held]“. D23 („3 s Denkpause“) ist damit abgelöst; die
  Geduld-Stufen aus D30 sind jetzt 1,0 / 1,5 / 2,0 s.

## D36 – Ein Gründer-Beitrag bleibt eine Nachricht, auch mit Denkpausen · umgesetzt (15.11.2026)
- **Befund (Noah, Mac, nach D35):** Eine kurze Pause mitten im Satz teilte den Satz in mehrere Nachrichten
  (zwei Sprechblasen, zwei Einträge im Verlauf). Grund: Seit D35 beendet jede Pause einen Turn; redete der Gründer
  weiter, wurde zwar die vorbereitete Antwort verworfen, das Satzstück blieb aber eine eigene Nachricht.
- **Lösung:** Ein Gründer-Beitrag ist erst endgültig, wenn die Agentin wirklich anfängt zu antworten
  („Commit“ beim ersten Ton). Bis dahin behält der `TurnAssembler` die Satzstücke; redet der Gründer weiter, enthält
  das nächste Turn-Ende den ganzen Text, und die Session ersetzt die letzte Gründer-Nachricht, statt eine neue
  anzuhängen (`_record_founder_turn`). Im Browser bleibt die Sprechblase offen (Zwischenstand) und wird erst beim
  Commit abgeschlossen (`user_final`).
- **Sicherheit:** `commit()` entfernt nur die Stücke, die das letzte Turn-Ende enthielt – Wörter, die genau in dem
  Moment dazukommen, gehen nicht verloren. 6 neue Tests.
- **Gemessen (Browser-Test):** „Wir sind zu dritt, ich als Informatiker und“ – 0,8 s Pause – „eine Gastronomin …“ →
  eine Nachricht, eine Sprechblase, Antwort auf den ganzen Satz.

## D37 – Nicht auf Deepgrams Ende-Signal warten: nach 0,5 s ohne Wort „Finalize“ schicken · umgesetzt (15.11.2026)
- **Befund (Noahs Log, Mac):** Antworten nach 4,0 und 4,7 s. Die Agentin selbst war schnell (Claude 0,9–1,0 s, Stimme
  0,15 s); verloren ging die Zeit **vor** der Antwort: Deepgrams Ende-Signal kam 2,8 s (`utterance_end`, das schnelle
  `speech_final` kam gar nicht) bzw. 3,7 s nach dem letzten Wort. In einem echten Raum erkennt Deepgrams Pausen-Erkennung
  die Stille oft spät; seine Ergebnisse kommen außerdem nur etwa alle 1,2 s.
- **Lösung:** Jedes Ergebnis sagt, bis zu welcher Sekunde Deepgram das Audio verarbeitet hat (`start + duration`) und
  wo das letzte erkannte Wort endet. Hat Deepgram ≥ 0,5 s nach dem letzten Wort verarbeitet, ohne ein neues zu finden,
  schickt die Session `{"type": "Finalize"}` – Deepgram liefert den endgültigen Text nach ~0,1 s (`from_finalize`), der
  Turn endet. Einmal pro Pause. Ein Fehlalarm kostet nichts: Redet der Gründer weiter, greifen D35/D36.
- **Gemessen** (Deepgram direkt, Rauschen, schnelles Ende-Signal abgeschaltet wie im lauten Raum): Turn-Ende 0,94 bzw.
  1,21 s nach dem letzten Wort statt 1,89 bzw. 2,15 s (`UtteranceEnd`). Kommt das schnelle Signal rechtzeitig (~0,6 s),
  ändert sich nichts (Browser-Test: Antworten 1,75–1,96 s).
- **Verworfen:** eine eigene Lautstärke-Erkennung (Stille = deutlich leiser als das Raumrauschen). Bei leisem Rauschen
  traf sie das Satzende nach ~0,5 s, bei lauterem Rauschen schlug sie **mitten im Satz** an (an Kommas) und verpasste das
  Ende; jedes zu frühe Finalize zerschnitt den Satz und verschlechterte die Erkennung („Pilotkantinen“ →
  „Pilotkanzleien“). Die Wort-Lücke stammt aus der Spracherkennung selbst und ist unabhängig vom Raumrauschen.
- **Kompromiss:** Schneller als Deepgrams Ergebnis-Takt (~1,2 s) geht es so nicht; im schlechtesten Fall ~1,3 s Pause.
  Für Produktion: ein Modell, das das Turn-Ende am Inhalt erkennt (Smart-Turn), oder ein Anbieter mit dichterem Takt.

## D38 – „Zügig“ ist Standard; Pausenwerte gemessen statt geschätzt · umgesetzt (16.11.2026)
- **Wunsch (Noah):** Die Agentin soll schneller antworten; „zügig“ wird die Standard-Einstellung. Ein erster Entwurf
  (15.11. abends, nicht committet) verkürzte alle Stufen: Pause 150 / 200 / 400 ms, Finalize nach 0,35 / 0,4 / 0,6 s.
- **Gemessen (7 Browser-Gespräche, 16.11.):**
  - Mit 150 ms sprach die Agentin in „… und ein CTO ‖ aus der Bilderkennung“ hinein: Deepgram beendete den Turn an
    einer Mikropause und setzte einen Punkt („CTO.“) – der Satz galt als fertig, die Antwort kam sofort.
  - Finalize nach 0,35 s schlug mitten in langen Wörtern an („eine ‖ Gastronomin“, der Firmenname): Deepgram meldet ein
    Wort erst, wenn es fast fertig gesprochen ist – bis dahin sieht es nach Stille aus (siehe D39).
- **Entscheidung:**

| Stufe | Pause (Deepgram `endpointing`) | Finalize nach Wortlücke | Halbsatz wartet auf Stille |
|---|---|---|---|
| **zügig (Standard)** | 250 ms | 0,7 s | 1,0 s |
| normal | 300 ms | 0,7 s | 1,5 s |
| geduldig | 600 ms | 0,8 s | 2,0 s |

- **Ergebnis (Endstand, 2 Browser-Gespräche):** 6 Antworten in 1,62–1,95 s (vorher „normal“: 1,76–2,12 s), keine hörbare
  Unterbrechung. Der Gewinn von „zügig“ liegt vor allem bei Halbsätzen (1,0 statt 1,5 s).
- **Gespeicherte Einstellungen bleiben gespeichert:** Wer früher „Speichern“ gedrückt hat, behält „normal“ – einmal
  „Zügig“ wählen oder „Standard wiederherstellen“ → „Speichern“. Die Startseite zeigt die aktive Stufe („Geduld zügig“).
- **Live-Ansicht ruhiger (Noah, 15.11.):** Der Gesprächsstand zeigt während des Gesprächs nur Titel und Symbol; die
  Notizen des Analysten stehen im Verlauf.
- **Kompromiss:** Schneller als ~250 ms Pause geht mit Deepgrams Pausen-Erkennung nicht, ohne in Mikropausen
  hineinzusprechen. Für Produktion: Turn-Ende am Inhalt erkennen (Smart-Turn, siehe D35).

## D39 – Eine gehaltene Antwort spricht erst, wenn Deepgram die Stille bestätigt · umgesetzt (16.11.2026)
- **Befund (Browser-Test mit „zügig“):** „Ich als Informatiker, eine ‖ Gastronomin …“ – ein Fehl-Ende nach „eine“, der
  Halbsatz wurde gehalten (D35), und nach 1,0 s **nach der Uhr** sprach die Agentin – obwohl der Gründer längst
  weiterredete. Deepgram meldet neue Wörter bis zu ~1,2 s später; nach der Uhr war es still, in Wahrheit nicht.
  Der Gründer musste sie unterbrechen.
- **Lösung:** Die gehaltene Antwort spricht erst, wenn (a) seit dem letzten Wort `hold_s` vergangen ist **und**
  (b) Deepgram selbst `hold_s` Audio nach dem letzten Wort verarbeitet hat, ohne ein neues Wort zu finden
  (`quiet_after_words`, D37) – also **bestätigte** Stille. Kommen keine Ergebnisse (Störung), spricht sie spätestens
  1,2 s später trotzdem (`HOLD_CONFIRM_MAX_S`) – das Gespräch hängt nie.
- **Wächter:** Schließt er einen Turn (1,0 s keine Ergebnisse), gilt der Turn jetzt immer als „nicht sicher fertig“ –
  auch nach einem Punkt. Grund: Im Test schloss er nach „Wir sind zu dritt.“, während der Gründer weitersprach; Deepgrams
  Ergebnisse kamen nur gerade zu selten. Die Antwort wird vorbereitet und wartet auf die Bestätigung.
- **Finalize-Lücke 0,5 → 0,7 s (D37):** Fehlalarme mitten im Wort bei 0,35 s in 2 von 3 Gesprächen, bei 0,5 s in 1 von 2,
  bei 0,7 s in 0 von 2 (kleine Stichprobe). Preis: Kommt Deepgrams eigenes Ende-Signal zu spät (lauter Raum, D37),
  endet der Turn ~0,2 s später als mit 0,5 s – immer noch weit vor den 2,8–3,7 s ohne Finalize.
- **Log ehrlich:** Wird eine Antwort abgebrochen, bevor ein Ton lief, steht im Log jetzt „prepared answer dropped –
  founder kept talking (nothing was played)“ statt „agent interrupted by founder“. Nur echtes Hineinreden heißt
  „interrupted“.
- **Kosten:** Ein Fehl-Ende kostet einen abgebrochenen Claude-Aufruf (Bruchteil eines Cents); hörbar ist nichts.
- **Kompromiss:** Halbsätze („…, eine“) bekommen ihre Antwort etwas später, wenn Deepgram langsam bestätigt (bis +1,2 s).
- **Beobachtung:** Der Firmenname „Greenloop“ wurde in 7 Läufen nur zweimal richtig erkannt („Queen und Opers“,
  „Nächste“, „Preen Noob“ …) – unabhängig von diesen Regeln; Deepgrams deutsches Modell kennt das Wort nicht. Für
  Produktion: Nova-3 „keyterm prompting“ mit dem Firmennamen aus der Anmeldung.
- **Tests:** 5 neue (84).

## D40 – Eine Frage zählt nur für ihr Hauptthema · umgesetzt (16.11.2026)
- **Befund (Noahs Generalprobe, Mac):** Auf „Wir haben schon ein paar Kunden“ hakte Mila nicht nach, sondern ging zum
  nächsten Thema – gegen die Anforderung „hakt bei vagen Antworten einmal nach“.
- **Ursache (Kompromiss aus D15):** Eine Doppelfrage wie „Wie weit ist das Produkt, und läuft es schon irgendwo im
  Einsatz?“ zählte für Produkt **und** Traktion. Nach der eigentlichen Kundenfrage stand Traktion damit auf „zweimal
  gefragt“ = abgeschlossen und im Briefing auf der Tabu-Liste – für die Nachfrage war kein Platz mehr. Derselbe Verlauf
  steht im Browser-Test vom 15.11. (Gespräch 14: Traktion „vage, 2× gefragt“ direkt nach der ersten Kundenfrage).
- **Lösung:** Der Analyst meldet pro Frage nur noch **ein** Hauptthema (`last_question_topic`, statt einer Liste);
  nur dieses wird gezählt. Eine Doppelfrage verbraucht die Nachfrage des Nebenthemas nicht mehr.
- **Gemessen** (`scripts/followup_eval.py`, echte Modelle):
  - Nachgespielt mit echtem Analysten (Sonnet) und Mila (Haiku): Begrüßung → Doppelfrage Produkt/Einsatz → „MVP seit Mai
    in drei Pilotkantinen“ → Kundenfrage → „ein paar Kunden“. **Alter Code: 0 von 5** Nachfragen (Traktion
    abgeschlossen, Mila springt zum Team). **Neuer Code: 5 von 5** („Wie viele zahlende Kunden haben Sie, und seit wann?“);
    der Analyst wählte bei der Doppelfrage jedes Mal „product“.
  - Das Briefing selbst war nicht das Problem: Ist Traktion noch offen, hakt Mila in 48 von 48 Fällen nach (vier
    Situationen: direkt gefragt, Doppelfrage, Notizen hinken nach, Gründer bringt Kunden selbst ein).
  - Browser-Test danach: Nachfrage auf „ein paar Kunden“, Antworten 1,79–1,84 s.
- **Kompromiss:** Ein Thema kann jetzt in bis zu drei Fragen vorkommen (einmal als Nebenthema, dann Frage + Nachfrage).
  Lieber einmal mehr nachfragen als eine vage Antwort stehen lassen – die Nachfrage ist eine Pflicht-Anforderung.
- **Tests:** 1 neuer Unit-Test (85).

## D41 – „Vage“ heißt: Zum Ziel des Themas fehlen Kernangaben · umgesetzt (16.11.2026)
- **Frage (Noah):** Hakt Mila auch bei anderen vagen Antworten nach – nicht nur bei „ein paar Kunden“?
- **Gemessen** (`scripts/followup_eval.py --topics`: jedes der sechs Themen mit zwei vagen Antworten und, als Gegenprobe,
  der klaren Antwort vom Spickzettel; je 5 Versuche; ein zweites Modell urteilt „Nachfrage zum selben Thema?“, die
  Antworten zusätzlich selbst gelesen):
  - Vage Antworten („Der Markt ist riesig“, „Wir brauchen schon einiges an Geld“, „demnächst eine Runde“ …):
    **60 von 60** nachgehakt.
  - Gegenprobe: Auch nach **klaren** Antworten fragte Mila oft noch einmal nach (**17 von 30**), z. B. nach „3.000
    Küchen in der Schweiz, Winnow und Leanpath teurer“ noch „Wie viele davon realistisch in zwei Jahren?“. Grund: Das
    Briefing sagte nur „War die Antwort vage, hake nach“ – ohne Maßstab hält Haiku fast alles für vertiefungswürdig.
- **Lösung:** Das Briefing misst „vage“ am Ziel des Themas: „Prüfe die letzte Antwort am Ziel des Themas (Ziel: …).
  Fehlen Kernangaben – keine Zahl, kein Zeitraum, nur allgemeine Worte wie ‚ein paar‘ oder ‚riesig‘ –, hake genau
  einmal konkret nach. Sind die Kernangaben da, hake nicht nach: Details klärt das Team später.“ Dieselbe Definition
  wie beim Analysten („Kerninformationen fehlen“).
- **Ergebnis:** vage weiterhin **60 von 60**; nach klaren Antworten **7 von 30** laut Urteil – davon 2 Fehlurteile
  (Mila wechselte richtig zur Runde), echt bleiben **5 von 30**, alle bei der Runde: Nach „Pre-Seed als
  Wandeldarlehen“ fragt sie nach Bewertungsobergrenze oder Abschlag. Das lassen wir: Die Obergrenze ist eine
  Kernbedingung eines Wandeldarlehens, und die Runde ist das letzte Thema – es kostet eine Runde vor der Verabschiedung.
  Gegenprüfungen unverändert: Traktion 48 von 48, Nachspielen mit echtem Analysten 5 von 5, Browser-Test mit
  Nachfrage auf „ein paar Kunden“ (1,78–1,93 s).
- **Kompromiss:** Ein kleines Modell entscheidet „vage oder nicht“ – der Maßstab im Prompt verschiebt die Quote, garantiert
  sie nicht. Die Obergrenze („höchstens einmal nachhaken“) bleibt im Code.

## D42 – Neues Design „Petrol“: dunkles Glas, Themen oben, schwebende Steuerleiste · umgesetzt (16.11.2026)
- **Wunsch (Noah):** „super clean and modern UX“. Vorgehen: drei Richtungen als Entwürfe auf einer Design-Leinwand
  (A ruhig & hell, B Stimme im Mittelpunkt, C Analysten-Cockpit) → Noah wählte A, aber dunkel, gläsern, mit Verlauf →
  zwei Farbwelten (Mitternacht, Petrol) → **Petrol**.
- **Was sich ändert (nur `static/`):** fast schwarzer Grund mit drei weichen Petrol-/Grün-Lichtern; Kopfzeile und
  Steuerleiste aus Glas (Unschärfe); die sechs Themen als Schritte oben („2 von 6 Themen geklärt“), offene Nachfrage
  bernsteinfarben; Transkript als ruhige Mittelspalte – Mila ohne Sprechblase mit Avatar (die neueste Antwort in Mint),
  der Gründer auf Glas rechts; unten eine schwebende Leiste mit Wellenanzeige (bewegt sich, solange Mila spricht),
  „Letzte Antwort nach …“ und dem Start-/Stopp-Knopf; die Aufschlüsselung (Pause · Claude · Stimme) darunter. Verlauf,
  Einstellungen und Ergebnis-Karte im selben Stil. Nur noch dunkel.
- **Bewusst:** Echte Unschärfe (`backdrop-filter`) nur auf Kopfzeile und Steuerleiste – auf jeder Sprechblase würde sie
  den Browser bei langen Gesprächen bremsen (MacBook Air), optisch macht sie über dem ruhigen Verlauf kaum einen
  Unterschied. Alle IDs und Klassen, die `app.js` und die Tests benutzen, sind gleich geblieben; `app.js` hat nur fünf
  kleine Ergänzungen (Avatar-Buchstabe, neueste Antwort markiert, Themenfortschritt, Status am `body` für die Welle,
  Aufschlüsselung unter der Leiste).
- **Gefunden beim Testen:** Die Seite selbst ließ sich in langen Gesprächen ein Stück scrollen (Kopfzeile rutschte weg).
  Ursache: das unsichtbare Namensfeld („Sie“) der Gründer-Nachrichten war an der Seite statt an der Nachricht
  ausgerichtet. Fix: `position: relative` an jeder Nachricht. Der Browser-Test meldet jetzt „PAGE SCROLLS“, falls das
  wieder passiert; `scripts/ui_screens.py` macht kostenlos Bildschirmfotos (Start, Einstellungen, Gespräch, Handy).
- **Kontraste:** Fließtext und Hinweise ≥ 6,5:1 auf dem dunklen Grund, Stopp-Knopf 4,6:1; Handy-Breite ohne
  seitliches Scrollen, Kopfzeilen-Knöpfe dort nur als Symbol (Name bleibt für Screenreader).

## D43 – Welle folgt der echten Stimme; Hauptseite ohne Technik-Zahlen; keine Unschärfe · umgesetzt (16.11.2026)
- **Wunsch (Noah, nach Installation von D42 auf dem Mac):** schickere Animation, wenn Mila spricht; Versionsnummer und
  Antwortzeit weg von der Hauptseite – Version in die Einstellungen, Antwortzeiten in den Verlauf.
- **Animation:** Die 24 Balken in der Steuerleiste zeigen die **echte** Lautstärke pro Frequenzband (Web-Audio
  `AnalyserNode`): Milas Stimme (helles Mint mit Leuchten, die Leiste „atmet“ mit ihrer Lautstärke) bzw. das Mikrofon
  des Gründers (gedämpftes Mint) – also nebenbei der Mikrofon-Pegel aus Phase 5. Um Milas Avatar laufen Wellenringe,
  solange sie spricht. Bei „Bewegung reduzieren“ im Betriebssystem bleibt alles ruhig.
- **Hauptseite:** keine Version, keine Antwortzeit mehr. **Einstellungen:** Version als kleines Abzeichen oben rechts.
  **Verlauf:** neues Diagramm „Antwortzeiten“ – ein Balken pro Antwort, aufgeteilt in Pause erkennen · Claude · Stimme
  (· Warten auf Satzende), gestrichelte Linie bei 2 s, Wert rechts, Tooltip mit allen Zahlen. Farben aus einer geprüften
  Palette (Kontrast, Farbsehschwäche, Helligkeit – per Validator, nicht nach Auge).
- **Gemessen – die Animation hat die Antworten verlangsamt (Browser-Test ohne Grafikkarte):**

| Aufbau | Antworten | Pause erkennen |
|---|---|---|
| Welle an, mit Glas-Unschärfe | 1,49–2,85 s (7) | 2× spätes Ende-Signal (1,51 / 1,87 s), 1× 0,79 s |
| Welle aus | 1,56–1,66 s (6) | 0,56–0,60 s |
| **Welle an, ohne Unschärfe** | **1,51–1,85 s (6)** | **0,51–0,59 s** |

- **Ursache und Lösung:** Jedes Animationsbild zwang den Browser, die Unschärfe (`backdrop-filter`) unter der Leiste
  neu zu berechnen – Rechenzeit, die beim Weiterreichen des Mikrofons fehlte. Kopfzeile und Leiste liegen aber in eigenen
  Zeilen, dahinter ist nur der gleichmäßige Farbverlauf: Unschärfe ändert dort nichts Sichtbares. Also weg damit; das
  Glas entsteht aus halbtransparenter Fläche und feiner Kante. Zusätzlich: Das Leuchten ist eine eigene Ebene, von der
  nur die Deckkraft wechselt, und die Balken werden 30× statt 60× pro Sekunde gesetzt (CSS glättet dazwischen).
- **Kompromiss:** Gemessen auf dem PC ohne Grafikkarte (schlechtester Fall); der Mac rechnet so etwas auf der
  Grafikkarte. Lehre: Auch „nur Optik“ an der Latenz-Anforderung messen.
- **Tests:** Browser-Test setzt Chrome-Flags über `CHROME_FLAGS` (z. B. `--force-prefers-reduced-motion` = ohne Welle);
  `ui_screens.py` fotografiert jetzt auch das Antwortzeiten-Diagramm.

## D44 – Messen statt raten: Phoenix-Tracing + Bewertung mit LLM-as-a-Judge · umgesetzt (18.11.2026, V2)
- **Wunsch (Noah, nach der Präsentation):** das System mit Arize Phoenix auswerten, mit LLM-as-a-Judge prüfen und den
  System-Prompt verbessern. **Reihenfolge bewusst: erst messen, dann ändern** – sonst gibt es kein Vorher/Nachher.
- **Tracing (`app/tracing.py`):** Phoenix läuft lokal (`start-phoenix.bat`, eigene Umgebung `.venv-phoenix`, Daten in
  `data/phoenix`, nichts verlässt den PC). Mit `PHOENIX_TRACING=1` zeichnet der Server jeden Claude-Aufruf auf
  (OpenInference `AnthropicInstrumentor`: Prompt, Antwort, Tokens, Dauer) plus je Gründer-Antwort einen Span „turn“
  (Gründer-Text rein, Milas gesprochene Antwort raus, Latenz-Teile als Attribute) und Spans für Analyst und
  `save_result`. Alle Spans eines Gesprächs tragen dieselbe `session.id` → Phoenix zeigt das Gespräch unter
  *Sessions* als Chat. Ohne Schalter passiert nichts (keine Pakete nötig) – Mac und Demo bleiben unverändert.
  Gesendet wird im Hintergrund-Thread: Ein Gespräch wartet nie auf Phoenix.
- **Bewertung einzelner Antworten (`scripts/eval_turns.py`, Fälle in `eval_cases.py`):** 29 Momente aus einem
  Gespräch (6 Themen × 2 vage Antworten → nachhaken; 6 klare → weitergehen; 11 Sonderfälle: Rückfrage, will
  beenden, zwei Themen auf einmal, Weigerung, Korrektur, Abschluss, Englisch, Du, lange Antwort, Abschweifen,
  erste Antwort). Milas Antwort entsteht genau wie in der App (gleicher Prompt, gleiches Modell). Bewertet wird
  doppelt: **Regeln im Code** (≤ 35 Wörter, genau eine Frage, keine Formatierung, Sie/Du, Englisch bleibt Englisch,
  Abschluss ≤ 70 Wörter) und **ein Richter-Modell** (Claude Sonnet, feste Rubrik, strukturierte Ausgabe):
  Soll-Verhalten erfüllt, schon Beantwortetes gefragt, etwas erfunden, KI-typische Muster (10 Muster nach der Idee
  des „Humanizer“-Skills, auf gesprochenes Deutsch übertragen), Menschlichkeit 1–5. Jeder Lauf ist ein
  **Phoenix-Experiment** auf demselben Datensatz → Vorher/Nachher nebeneinander.
- **Bewertung ganzer Gespräche (`scripts/eval_calls.py`, Gründer in `personas.py`):** fünf simulierte Gründer über
  den echten Server (Spracherkennung, Stimme, Analyst): Lukas (Traktion zuerst vage), Tobias (redet ausschweifend),
  Petra (sehr knapp), David (Rückfrage, will keine Zahl nennen, muss früher weg), Alex (Englisch). Regeln: Latenz
  (Median, p90, Anteil < 2 s), alle Themen gefragt, nie mehr als 2 Fragen pro Thema, Mila beendet das Gespräch.
  Richter: Umgang mit diesem Gründer, Nachhaken, Wiederholungen, Natürlichkeit, abwechslungsreiche Einstiege,
  **falsche/erfundene/fehlende Angaben im gespeicherten Ergebnis** (gegen das Faktenblatt).
- **Richter kalibriert, bevor ihm geglaubt wird** (die Antworten selbst gelesen): (1) Test „Runde klar“ widersprach
  D41 (Nachfrage zum Cap ist gewollt) → Erwartung korrigiert; (2) Länge beurteilte der Richter uneinheitlich
  (gleiche 6 Sätze einmal ok, einmal nicht) → Länge prüft jetzt eine Regel im Code; (3) „Zwei Themen auf einmal“
  war zu streng → eine Frage nach fehlender Kernangabe (bezahlt?) ist erlaubt; (4) Richter wertete Milas
  Anweisungswissen („Team meldet sich in einer Woche“) als erfunden → Richter v2 kennt es. Grundsatz: **Zählbares
  im Code, Urteile beim Richter.**
- **Ausgangslage (alter Prompt, 87 Antworten, `baseline-v3`):** Soll-Verhalten 82/87, vage Antworten 36/36
  nachgehakt – aber Menschlichkeit nur **3,38 / 5**, **nur 20/87 Antworten ohne KI-Muster** (am häufigsten:
  generische Reaktion 29, Lob als Einstieg 25, Meta-Kommentar 22), 14× schon Beantwortetes gefragt, und **„Das …“
  (meist „Das klingt nach …“) eröffnet 44 % der Antworten**. Laufschwankung zwischen zwei Läufen desselben Prompts:
  ±0,02 bei der Menschlichkeit, ±3 bei „ohne Muster“.
- **Kosten:** ~1 Cent pro bewerteter Antwort (Haiku + Sonnet-Richter), ein Lauf (87) ≈ 1 $; ein ganzes Gespräch ≈ 0,30 $
  + Richter.

## D45 – Humanizer als Prompt-Regeln: klingt menschlicher, ohne Zusatz-Latenz · umgesetzt (18.11.2026, V2)
- **Wunsch (Noah):** Mila soll menschlicher klingen („Humanizer“). Gewählt: **nur Prompt-Regeln** – ein zweites Modell,
  das jede Antwort umschreibt, kostete 0,3–0,8 s pro Antwort und bräche die < 2 s. Quelle der Regeln: die Muster des
  Claude-Skills „humanizer“ (Wikipedia „Signs of AI writing“), auf gesprochenes Deutsch übertragen, plus Tipps aus dem
  ElevenLabs-Prompting-Guide (kurze Bestätigungen, gesprochene Sprache).
- **Zusätzlich behoben:** Rückfrage „Was passiert mit meinen Infos?“ → Mila wusste es nicht und wich defensiv aus;
  jetzt kennt sie den Satz „Notizen + Zusammenfassung gehen ans Investment-Team, das sich innerhalb einer Woche
  meldet“. Keine erfundene Anrede („Herr Gründer“, kam im Abschluss vor). Abschluss höchstens 60 Wörter (war 90–100).
  Regel: nie nach etwas fragen, das nebenbei schon gesagt wurde.
- **Vier Varianten gemessen** (gleicher Datensatz, je 87 Antworten, Phoenix-Experimente):

| Variante | Menschlich (1–5) | ohne KI-Muster | Soll-Verhalten | häufigster Einstieg |
|---|---|---|---|---|
| Ausgangslage (alter Prompt) | 3,38 | 20/87 | 82/87 | „Das …“ 44 % |
| A: Anleitung + Beispiele | **4,07** | **61/87** | 82/87 | „Verstehe“ 34 % |
| B: A + Verbotsliste | 4,11 | 59/87 | 81/87 | „Okay“ 34 % |
| C: A, Beispiele aus fremder Branche | 3,95 | 46/87 | 82/87 | „Das“/„Verstehe“ je 18 % |
| **D: C + Detail ohne Wertung (gewählt)** | **4,13** | **67/87** | **85/87** | „Verstehe“ 51 % (s. u.) |
- **Gelernt:** (1) Die **Verbotsliste bringt nichts** (B ≈ A, dafür mehr Doppelfragen) – die positive Anleitung macht
  die Arbeit. (2) **Beispiele werden kopiert:** A's Beispiel „Achtzehn Prozent weniger Abfall, okay.“ stammte aus dem
  Demo-Gründer und tauchte wörtlich in den Testantworten auf (Test-Leck, A ist dadurch geschönt); „Okay./Verstehe.“
  im Beispiel → „Verstehe“ eröffnet ein Drittel der Antworten. Darum Beispiele aus fremder Branche (C/D).
  (3) Ohne Wertungsverbot kommt Lob zurück („das ist Gold wert“).
- **Ganze Gespräche als Text (`scripts/sim_text.py`, ohne Sprache = ohne Sprecherwechsel-Probleme, 4 Gründer):**
  In Einzeltests sieht Mila ihre früheren Antworten nicht – im echten Gespräch schon, dort greift „nie zweimal
  gleich anfangen“: häufigster Einstieg alt 42–57 % → D 10–40 %, gleicher Einstieg direkt hintereinander alt 1–3 → D
  0–1 pro Gespräch. Der Gesprächs-Richter gibt beiden 2–3/5 „natürlich“ (bei 4 Gesprächen kein messbarer
  Unterschied). Bei beiden Prompts enthält das gespeicherte Ergebnis 1–3 falsche Angaben → betrifft Analyst/
  `save_result`, nicht den Sprech-Prompt; eigener nächster Prüfpunkt.
- **Wichtigster Befund der Gesprächs-Tests (alter Prompt, 3 von 5 Gesprächen, dann Guthaben leer):** Nicht die
  Wortwahl, sondern der **Sprecherwechsel** ist die größte Schwäche: Mila übernimmt in Pausen **zwischen** den Sätzen
  einer längeren Antwort (Stimme des Test-Gründers: 0,5–1,2 s Pause zwischen Sätzen). Tobias (ausschweifend):
  29× unterbrochen (dazu 23 vorbereitete Antworten verworfen), in 320 s nur 1 von 6 Themen gefragt; Lukas 4×, Petra 2×. Lukas: Antwort unterbrochen → Mila klang nach Abschluss →
  „das war's von meiner Seite“ → Gespräch nach 168 s ohne Markt, Finanzierung, Runde beendet. Latenz dabei gut
  (Median 1,56–1,71 s). Teils Test-Artefakt (lange TTS-Pausen), aber echte Menschen machen solche Pausen auch.
  Lösungsideen (Entscheidung Noah): semantische Ende-Erkennung („ist die Antwort inhaltlich fertig?“), bei vollständigem
  Satz kurz auf bestätigte Stille warten (wie D39, kostet Latenz), oder Deepgram Flux (Turn-Erkennung im Modell).

## D46 – Inhaltliche Ende-Erkennung: Ist der Gründer fertig oder macht er nur eine Pause? · umgesetzt (18.11.2026, V2)
- **Befund (D45, Gesprächs-Tests):** Mila übernahm in Pausen zwischen den Sätzen einer längeren Antwort.
- **Lösung (Noahs Wahl):** Endet ein Turn mit vollständigem Satz, prüft parallel zur Antwort ein kleiner
  Haiku-Aufruf (`app/endcheck.py`, ~0,56 s): „FERTIG oder WEITER?“ (nur Teil der Frage beantwortet, Aufzählung oder
  Geschichte angefangen …). WEITER → die vorbereitete Antwort wartet wie bei einem unvollständigen Satz auf von
  Deepgram bestätigte Stille (D35/D39); spricht der Gründer weiter, wird sie ungehört verworfen. Das Ergebnis liegt
  vor, bevor die Antwort klingen könnte → **bei FERTIG keine Zusatz-Latenz**. Fehler/zu langsam (> 0,4 s Restwartezeit)
  zählt als FERTIG – die Prüfung blockiert nie. Abschaltbar: `Settings.end_check`.
- **Gemessen:** Offline 20 Fälle × 3 (`scripts/endcheck_eval.py`): 6/33 fertige Antworten zurückgehalten (langsamer),
  4/27 Pausen als Ende gewertet (≈ 83 % richtig). Ganze Gespräche (alter Prompt → D + Ende-Erkennung):

| Gründer | Unterbrechungen | Themen gefragt | Antworten < 2 s |
|---|---|---|---|
| Tobias (ausschweifend) | 29 → 14 | 1/6 → 3/6 | 90 % → 81 % |
| Lukas | 4 → 3, Gespräch brach nach 168 s ab → läuft durch | 3/6 → 6/6 | 100 % → 83 % |
| Petra (knapp) | 2 → 0 | 6/6 → 6/6 | 83 % → 100 % |

- **Kompromiss:** Zurückgehaltene Antworten kommen später (p90 bis 3,5 s bei Lukas) – lieber einmal später als dem
  Gründer ins Wort fallen. Tobias bleibt schwer (redet ohne Ende weiter). Offen: Das gespeicherte Ergebnis übernimmt
  Hörfehler der Spracherkennung („CIO“ statt CEO, „Shared Point“ statt Chargepoint) → nächster Prüfpunkt.

## D47 – Milas Orb (ElevenLabs UI) als React-Insel · umgesetzt (18.11.2026, V2)
- **Wunsch (Noah):** ein „Agent-Orb“ für die sprechende Assistentin; Wahl: Frontend auf React, um den ElevenLabs-Orb
  (React + three.js, MIT) zu nutzen.
- **Umsetzung, Schritt 1:** Der Orb läuft als kleine React-Insel in der bestehenden Seite (`web/` → Vite-Build →
  `static/orb/orb.js`, 1,1 MB, einmal gebaut; Mac braucht kein Node). Quelle unverändert aus `elevenlabs/ui`
  übernommen (Lizenz in `web/`), nur die Rausch-Textur liegt lokal (`static/orb/`, kein Abruf von ElevenLabs-Servern).
  `app.js` meldet den Zustand (hört zu / denkt / spricht) per Event und die echte Lautstärke (Mikrofon, Milas Stimme)
  über `window.orbLevels` aus den vorhandenen Analysern (D43). Bei „Bewegung reduzieren“ bleibt die Welle.
- **Warum nicht gleich alles auf React:** Das Design kommt als Nächstes aus Figma – die alte Oberfläche erst nach React
  zu übertragen und dann neu zu gestalten wäre doppelte Arbeit. Der komplette Umbau folgt mit dem Figma-Entwurf.
- **Gemessen (Browser-Test, Grafik ohne Grafikkarte = schlechtester Fall):** Antworten 1,68 / 1,60 / 2,06 s (2,06 s:
  Claude langsam, 1,13 s); Pause erkennen 0,59–0,71 s (D43 ohne Orb 0,51–0,59 s).

## D48 – Neue Oberfläche in React: hell, ruhig, Orb als Mittelpunkt (hark-inspiriert) · umgesetzt (18.11.2026, V2)
- **Wunsch (Noah):** Oberfläche im Stil von hark.com, als Orb der beUI „Voice Orb“, komplett auf React; hell gewählt.
- **Analyse statt Kopie** (`docs/UX_INSPIRATION_HARK.md`): aus den öffentlichen CSS/JS-Dateien gelesen – eine einzige
  Bewegungskurve `cubic-bezier(.24,.42,.42,.92)` mit 0,24 s, nur opacity/transform/Farben, Federn für Klicks
  (500/25), neutrale Fast-Schwarz/Fast-Weiß-Töne + ein Akzent, Grotesk + Serife für Akzente, große Radien, ruhiger
  Ambient-Hintergrund, schwebender Hauptknopf. Übernommen werden **Prinzipien**, keine Schriften, Farben, Texte oder
  Code von Hark (deren Schrift ist kommerziell → frei: Inter Tight + Instrument Serif; Akzent Mila-Grün `#2f6b5a`).
- **Aufbau:** `web/` (Vite + React + Tailwind v4 + motion) → `npm run build` → `static/ui/ui.js` + `ui.css` (440 KB,
  im Git, der Mac braucht kein Node). `engine.ts` = die Gesprächslogik aus dem alten `app.js` 1:1 (Mikrofon,
  WebSocket, Wiedergabe, Analyser, Versionsprüfung); React zeigt nur an. Alle Kennungen der Browser-Tests bleiben
  (`#call`, `#status-text`, `.topic`, `.msg`, `.result`, `.call-item`, `.lat-card` …).
- **Orb:** beUI Voice Orb (MIT, eigener WebGL-Shader, kein three.js) ersetzt den ElevenLabs-Orb (D47) – kleiner, wärmer,
  passt zum hellen Design; Aktivität = echte Lautstärke (Milas Stimme bzw. Mikrofon), „denkt nach“ = leichtes Pulsieren.
- **Ansicht:** Start = Orb + große Serifen-Zeile + Einstellungen als Chips; im Gespräch: Orb kleiner, „Mila *hört zu*“,
  letzter Satz als Untertitel, Themen als Pillen, Transkript darunter, schwebender Knopf. Dunkelmodus folgt dem System.
  Keine Hintergrund-Unschärfe (D43).
- **Gemessen:** Browser-Gespräch end-to-end (Transkript, Themen, Stopp → Ergebnis, Verlauf) ok; Antworten 2,05 / 1,69 /
  1,63 s (Pause erkennen 0,60–0,71 s, wie mit dem alten Orb). Seite scrollt nie. `ui_screens.py` spielt ein Gespräch
  jetzt über `window.__mila.inject` (gleicher Weg wie Server-Ereignisse) und zeigt standardmäßig das helle Design.

## D49 – Mehr Platz fürs Gespräch, Animationen mit Motion · umgesetzt (18.11.2026, V2)
- **Wunsch (Noah, Mac-Test):** Im Gespräch war das Transkript nur ein kleines Fenster unten; Themen in **eine** Zeile,
  kleiner; moderne Animationen mit Motion.
- **Umsetzung:** Beim Start fliegt der Orb per Layout-Animation aus der Bildmitte in eine kompakte Zeile („Orb + Mila
  *hört zu*“); der Untertitel entfällt (stand doppelt im Transkript). Themen = eine Zeile kleiner Pillen, seitlich
  scrollbar mit ausgeblendeten Rändern, Zähler „2/6 geklärt“ rollt. Animationen: Statuswort gleitet beim Wechsel,
  Sprechblasen federn von ihrer Seite herein, Themen-Symbol springt bei Statuswechsel, Ergebnis-Felder und
  Verlaufsliste erscheinen gestaffelt, Hauptknopf passt seine Breite weich an und reagiert auf Hover/Druck.
  Federn: knackig 500/25 (Klicks), weich 260/30 (Bewegungen). Nur transform/opacity.
- **Gemessen:** Browser-Gespräch 1,73 / 1,68 / 1,76 s (Pause erkennen 0,61–0,76 s) – keine Verlangsamung.

## D50 – Echter Humanizer-Skill installiert, Richter v3, erneut gemessen · umgesetzt (18.11.2026, V2)
- **Wunsch (Noah):** den echten Skill installieren und neu bewerten. Installiert: `blader/humanizer` 4.0.0 (MIT) in
  `~/.claude/skills/humanizer` (in Claude Code als `/humanizer` nutzbar). Er kennt 26 Muster in 6 Gruppen; Kernsatz:
  „Jeder Satz muss etwas bringen, das der Leser noch nicht hatte.“
- **Richter v3:** statt meiner 10 selbst formulierten Muster die **14 Skill-Muster, die zu gesprochener Sprache passen**
  (§1 nicht X sondern Y, §2 Schlusssatz, §4 Anlauf, §5 gegen niemand, §6 Dreier, §9 Absicherungen, §11 Schriftsprache,
  §12 KI-Wörter, §13/16 Aufblasen, §14 vage, §22 Chatbot-Reste, §23 Wissensgrenzen, §25 Meta, §26 Nacherzählen);
  Formatierungs-Muster (Fett, Überschriften, Anführungszeichen) entfallen beim Sprechen. Strenger als v2.
- **Gemessen (je 87 Antworten, Richter v3):**

| Prompt | Menschlich (1–5) | ohne KI-Muster | Soll-Verhalten | häufigster Einstieg |
|---|---|---|---|---|
| alt (vor V2) | 3,18 | 8/87 | 80/87 | – |
| **D (aktuell, behalten)** | **3,87** | **54/87** | **82/87** | „Verstehe“ 51 % |
| E: Skill-Prinzip „nur Neues“, Reaktion optional | 3,83 | 35/87 | 80/87 | „Danke“/„Das“ je 21 % |

- **Gelernt:** Das Skill-Prinzip wörtlich umgesetzt (keine Reaktion nötig, Detail nur in der Frage) schadet beim
  Sprechen: Ohne Anleitung zur Reaktion fällt Haiku in „Danke, das …“ zurück (Chatbot-Reste 16, Aufblasen 13).
  Eine kurze, konkrete Reaktion ohne Wertung (D) klingt menschlicher. D bleibt; E verworfen.
- **Offen:** „Verstehe“ als häufigster Einstieg in Einzeltests (im echten Gespräch abwechslungsreicher, D45);
  Kalibrierung des Richters mit ~20 Bewertungen von Noah.

## D51 – Neue Standardstimme: Maya (ElevenLabs) · umgesetzt (18.11.2026, V2)
- **Wunsch (Noah, jetzt mit ElevenLabs-Abo):** Stimme „Maya“ (`MGG5Irb57ATHvyIeTEYo`) verwenden.
- **Umsetzung:** neue Auswahl „Maya · ElevenLabs“ in den Einstellungen und **Standard** für neue Installationen;
  „Bella · ElevenLabs“ und Deepgram bleiben wählbar. Der gespeicherte Wert `elevenlabs` bedeutet weiter Bella, damit
  alte Einstellungen und Gespräche ihre Stimme behalten. Modell unverändert `eleven_v4_turbo`; Ersatz bei Ausfall
  weiterhin Deepgram (D24). Auf dem PC ist Maya jetzt eingestellt.
- **Gemessen:** erster Ton 0,72 s bei kalter Verbindung, 0,14 s warm (die App wärmt die Verbindung vor, während Claude
  denkt). Browser-Gespräch mit Maya: 1,69 / 1,65 / 1,59 s (Stimme 0,14–0,17 s). 1 neuer Test (88).

## D52 – Deployment auf Cloudflare Containers, Verlauf in D1 · vorbereitet (22.11.2026, V2)
- **Wunsch (Noah):** die App öffentlich erreichbar machen, auf Cloudflare (gegenüber Fly.io bewusst gewählt: mehr
  zu lernen – Container, Worker, Durable Objects, D1, zustandsloses Design).
- **Aufbau:** Worker (`cloudflare/src/index.ts`) → **ein** Durable Object `MilaContainer` (fester Name
  `mila-weur`, Ortshinweis Westeuropa) → startet unseren Docker-Container (`Dockerfile`, Python 3.13 slim,
  uvicorn auf Port 8080) und leitet alle Anfragen inkl. Gesprächs-WebSocket weiter. Keys kommen als Cloudflare-Secrets
  und werden beim Start als Umgebungsvariablen in den Container gegeben. Instanz `standard-1` (½ vCPU, 4 GiB) –
  `lite` (1/16 vCPU) würde jede Antwort bremsen. 10 min ohne Anfrage → Container schläft (kostet nichts).
- **Warum D1:** die Platte des Containers ist flüchtig („fresh disk“ nach jedem Schlafen), die SQLite-Datei wäre weg.
  D1 ist SQLite bei Cloudflare – gleiches SQL. `storage.py` schickt alle Statements über `_run()` entweder an die
  Datei (Standard, PC/Mac) oder per REST an D1 (`STORAGE_BACKEND=d1`, `app/d1.py`, nur Standardbibliothek).
- **Kompromisse:** Nachrichten finden ihren Call per `(SELECT MAX(id) FROM calls)` in derselben Transaktion → ein
  Request statt zwei. Lesen wird bei 429/5xx bis zu 3× wiederholt, Schreiben nicht (sonst Gefahr doppelter Calls)
  → JSON-Notkopie wie D26 (im Container flüchtig). Löschen löscht Nachrichten ausdrücklich (nicht nur per CASCADE).
- **Tests:** alle Speicher-Tests laufen doppelt (SQLite + gefälschtes D1, `tests/fake_d1.py`); `scripts/d1_smoke.py`
  prüft einmal das echte D1. Produktions-Image ohne Testpakete (`requirements-dev.txt`).

## D53 – Passwort, Kostenbremsen, Health-Check · umgesetzt (22.11.2026, V2)
- **Problem:** öffentlich erreichbar heisst: jeder mit dem Link könnte Gespräche starten (Kosten ~0,30 $ pro Call)
  und den Verlauf mit Gründerdaten lesen.
- **Passwort (Noahs Wahl: ein gemeinsames Passwort):** `app/auth.py`, nur aktiv wenn `APP_PASSWORD` gesetzt ist
  (PC/Mac unverändert). Login-Seite → Cookie `mila_session` = Ablaufzeit + HMAC-Signatur (Secret `SESSION_SECRET`,
  Passwort-Hash eingemischt: neues Passwort meldet alle ab), HttpOnly, SameSite=Lax, Secure hinter https, 7 Tage.
  Middleware schützt alles ausser `/login` und `/health`; der WebSocket prüft Cookie **und** Origin (gegen
  Cross-Site-WebSocket-Hijacking). 5 Fehlversuche pro IP in 15 min → gesperrt.
- **Kostenbremsen (`app/limits.py`):** `MAX_CONCURRENT_CALLS` (Cloud 1), `DAILY_BUDGET_USD` (Cloud 3 $, rollende
  24 h über `julianday()`, damit Zeitzonen korrekt verglichen werden; bei Datenbankfehler wird der Call abgelehnt =
  „fail closed“), `MAX_CALL_MINUTES` (15, Sicherheitsnetz). Ablehnung erscheint als normale Fehlermeldung im Browser.
- **`/health`:** der Durable Object fragt ihn nach dem Start ab und schickt erst dann echte Anfragen.
- **Tests:** 17 neue (`tests/test_deploy_guards.py`), insgesamt 115 + 1 übersprungen.

## D54 – Live auf Render Free statt Cloudflare Containers · umgesetzt (22.11.2026, V2)
- **Problem:** Cloudflare Containers brauchen Workers Paid (5 $/Monat); Noah wollte gratis bleiben.
- **Entscheid:** dasselbe Image läuft auf **Render Free** (Frankfurt, ~0,1 CPU, 512 MB), D1 bleibt die Datenbank
  (REST-Client aus D52 geht von jedem Host aus). Image liegt **privat auf Docker Hub** (`noahml/mila:<version>`),
  Render holt es mit einem Read-only-Token. Versionstag = App-Version → Rollback = alten Tag wieder eintragen.
  `cloudflare/` bleibt als Weg für später (IDs eingetragen).
- **Vorher gemessen:** Free-Tier lokal simuliert (`docker run --cpus=0.1 --memory=512m`): 1,61–1,99 s,
  CPU max 7 % (Limit 10 %), RAM max 121 MiB. Auf Render mit Browser-Test (`MILA_URL`, Passwort aus `.env`):
  1,58 / 1,69 / 2,73 s (Ausreisser = Claude selbst), Pause 0,65–0,73 s wie lokal → Hosting kostet keine Zeit.
  iPhone-Call: Pause 1,76 s via `finalize` → echtes Mikrofon/Raum, nicht das Hosting (wie D37).
- **Sicherheit geprüft:** Render steht hinter Cloudflare; selbst gesetztes `CF-Connecting-IP` → 403 (Fehler 1000),
  gefälschtes `X-Forwarded-For` ändert die geloggte IP nicht → Login-Sperre nicht umgehbar.
- **Kompromisse:** schläft nach 15 min ohne Besuch, Aufwachen ~1 min (vor einer Demo Seite früh öffnen);
  Fehlversuch-Zähler nur im Speicher (nach Neustart wieder 0).
- **Orb:** Pixeldichte-Grenze 2 → 3 (`renderer.ts`), auf dem iPhone (3×) war der Orb mit ⅔ Auflösung gezeichnet.
