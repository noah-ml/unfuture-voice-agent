# UX-Analyse hark.com (Inspiration, 18.11.2026)

Statische Analyse der öffentlichen CSS/JS-Dateien (Next.js-Seite). Ziel: Muster verstehen und ein **eigenes** Design
in diesem Geist bauen – keine Übernahme von Code, Schriften, Logos, Bildern oder Texten (Hark Pro = KI-Assistent-App).

## Bewegung (Motion-System)
- **Eine einzige Kurve für fast alles:** `cubic-bezier(.24, .42, .42, .92)` (60×), Dauer **0,24 s**, als CSS-Variablen
  (`--transition-duration`, `--transition-easing-function`, `--transition-delay`) → jede Komponente kann sie übersteuern,
  der Grundrhythmus bleibt gleich. Animiert werden fast nur `opacity`, `visibility`, `transform`, Farben.
- **Mikro-Interaktionen schneller:** `scale .12s ease-out` (Knopf drücken), `box-shadow .12s ease-out`.
- **Federn (Framer Motion):** `stiffness 500 / damping 25` (knackig, für Klick/Toggle), `stiffness 100 / damping 10`
  (weich, nachschwingend). Dazu Kurven `cubic-bezier(.85,0,.15,1)` (starkes Ein-/Ausblenden) und `(.3,1.5,.5,1)`
  (leichtes Überschwingen).
- **GSAP:** `Observer` (Wisch-/Scroll-Gesten), `ScrollTrigger` mit `scrub` (Animation folgt dem Scrollen), `Flip`
  (Layout-Wechsel weich animiert), `Draggable` (Karussells), `ScrollSmoother`, `CustomEase`; Framer `whileInView`
  für Einblenden beim Scrollen.
- **Endlos-Laufbänder:** `logo-ticker` / `feature-ticker` = `translateX(-50%)` in Schleife (Inhalt doppelt).
- **Einblenden von unten:** z. B. Cookie-Banner `opacity 0→1` + `translateY(100%)→0`.
- **Ambient-Hintergrund:** animierte „Wallpaper“/„Sky“-Fläche hinter dem Hero (Canvas), ruhig, nicht interaktiv.
- **Reduced Motion ernst genommen:** 43 Stellen im CSS, 12 im JS.

## Gestaltung (Tokens)
- **Farben:** fast schwarz `#1d1d1f` + fast weiß `#f5f5f7` (Apple-artig neutral), kühle Grautöne
  (`#8994aa`, `#b1bcd2`, `#2a2b34`), **ein** kräftiger Akzent (Orange `#ff4d00`). Hell als Standard, Dunkelmodus vorhanden.
- **Schrift:** eine Grotesk in drei optischen Größen (S/M/L) + Mono + eine **Serife für Akzente** (Überschriften-Wörter).
  Frei verfügbarer Ersatz: z. B. *Inter Tight / Geist* + *Instrument Serif* + *Geist Mono*.
- **Radien:** groß und weich – 2–2,4 rem für Karten, 0,8–1,2 rem für Elemente, Pillen/Kreise (50 %).
- **Glas:** viele `backdrop-filter: blur()`-Stufen (0,04–1,6 rem, 50 px) mit `color-mix(... transparent ...)`.
  Für Mila nur sparsam/statisch (D43: Unschärfe hinter bewegten Teilen bremste die Antworten).
- **Abstände:** 5 Stufen (`0,4 / 1,2 / 1,6 / 2,4 / 4,4 rem`); Breakpoints 768 / 1024 px, Mobile first.

## Komponenten (aus den CSS-Modulen)
hero · intro / split-intro · feature · feature-ticker · feature-video-carousel · transparent-video · two-up ·
image-grid · cta-box · **floating-cta** · faq / collapsible-sections · dialog · pricing · app-download-banner ·
cookie-banner · header / user-menu · footer · loader · pagination-dots · animated-width.

## UX-Muster
- Einspaltige Erzählung: kurze Überschrift → ein Satz → großes Produktbild, Abschnitt für Abschnitt.
- Beispiel-Anfragen als Chat-Feed (Laufband) zeigen, was der Assistent kann.
- Schwebender Haupt-Knopf (floating CTA) bleibt beim Scrollen erreichbar.
- Ruhe: wenig Farbe, viel Weißraum, Bewegung nur als Bestätigung oder Atmosphäre.

## Übertrag auf Mila (Vorschlag)
- Motion-Tokens übernehmen *als Prinzip* (eine Kurve, 0,24 s, nur opacity/transform, Federn für Klicks).
- Hero = Orb (beUI Voice Orb) auf ruhigem Ambient-Hintergrund; Status als serifenbetontes Wort („hört zu“).
- Live-Untertitel statt Chatwand; Themen als ruhige Pillen-Leiste; schwebende Steuerleiste (floating CTA).
- Ergebnis/Verlauf als weiche Karten mit großem Radius; Einblenden von unten mit kleinem Versatz.
