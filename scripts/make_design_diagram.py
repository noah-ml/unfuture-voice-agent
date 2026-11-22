"""Builds docs/design/voice-agent-architecture.html from the architecture-diagram skill template."""
import re
from pathlib import Path

TPL = Path.home() / ".claude/skills/architecture-diagram/assets/template.html"
OUT = Path(__file__).resolve().parent.parent / "docs" / "design" / "voice-agent-architecture.html"
# needs the architecture-diagram skill (proyecto26/system-design-skills) in ~/.claude/skills
T = {  # semantic types (fill, stroke) from the skill
    "front": ("rgba(8,51,68,0.4)", "#22d3ee"), "back": ("rgba(6,78,59,0.4)", "#34d399"),
    "store": ("rgba(76,29,149,0.4)", "#a78bfa"), "cloud": ("rgba(120,53,15,0.3)", "#fbbf24"),
    "ext": ("rgba(30,41,59,0.5)", "#94a3b8"), "queue": ("rgba(251,146,60,0.3)", "#fb923c"),
}
BOX = [  # id, type, x, y, w, h, title, lines
    ("browser", "front", 30, 240, 150, 150, "Browser · React", ["Mic worklet 16 kHz", "Playback 24 kHz", "beUI orb (analysers)", "transcript · topics"]),
    ("rest", "back", 230, 80, 170, 56, "REST API", ["/api/calls · /api/settings"]),
    ("session", "back", 230, 250, 170, 130, "CallSession", ["1 per WebSocket call", "turn assembly · barge-in", "watchdog (never stall)", "latency + cost meter"]),
    ("db", "store", 230, 540, 170, 70, "SQLite", ["calls · messages · settings", "+ JSON fallback"]),
    ("rules", "back", 460, 80, 170, 56, "Interview rules (code)", ["asked · closed · taboo → briefing"]),
    ("endcheck", "back", 460, 170, 170, 56, "End check (D46)", ["done or only pausing?"]),
    ("reply", "back", 460, 260, 170, 56, "Reply streamer", ["Haiku stream → sentences"]),
    ("voice", "back", 460, 350, 170, 56, "Voice pipeline", ["warm-up · fallback · tempo"]),
    ("analyst", "queue", 460, 450, 170, 56, "Analyst (async)", ["topic state after each reply"]),
    ("result", "queue", 460, 540, 170, 56, "save_result tool", ["parallel to the goodbye"]),
    ("stt", "ext", 815, 125, 165, 56, "Deepgram nova-3", ["streaming STT · Finalize"]),
    ("haiku", "cloud", 815, 235, 165, 70, "Claude Haiku 5.5", ["speaks (fast path)", "+ end check"]),
    ("tts", "ext", 815, 340, 165, 66, "ElevenLabs · Maya", ["eleven_v4_turbo stream", "fallback: Deepgram Aura-2"]),
    ("sonnet", "cloud", 815, 470, 165, 70, "Claude Sonnet 5.5", ["analyst (structured out)", "save_result (tool call)"]),
    ("phoenix", "ext", 815, 585, 165, 50, "Phoenix (optional)", ["OTel traces · evals"]),
]
ARROWS = [  # points, color type, dashed, label, label x, y
    ([(180, 285), (228, 285)], "front", False, "1", 204, 278),
    ([(228, 345), (182, 345)], "back", False, "7", 205, 358),
    ([(400, 262), (440, 262), (440, 153), (813, 153)], "back", False, "2 audio ⇄ words", 720, 146),
    ([(400, 285), (458, 205)], "back", False, "3", 436, 238),
    ([(400, 305), (458, 290)], "back", False, "4", 430, 292),
    ([(630, 198), (813, 255)], "back", False, "", 0, 0),
    ([(630, 288), (813, 285)], "back", False, "5 stream", 725, 280),
    ([(545, 316), (545, 348)], "back", False, "6", 556, 336),
    ([(630, 378), (813, 373)], "back", False, "TTS stream", 725, 368),
    ([(458, 385), (402, 365)], "back", False, "", 0, 0),
    ([(400, 370), (458, 470)], "queue", True, "after reply", 412, 430),
    ([(630, 478), (813, 495)], "queue", True, "", 0, 0),
    ([(630, 568), (813, 520)], "queue", True, "", 0, 0),
    ([(460, 470), (445, 470), (445, 108), (458, 108)], "queue", True, "state", 434, 462),
    ([(458, 568), (402, 575)], "queue", True, "store", 430, 563),
    ([(105, 240), (105, 108), (228, 108)], "front", False, "history · settings", 120, 100),
    ([(232, 128), (218, 128), (218, 575), (228, 575)], "back", False, "", 0, 0),
    ([(780, 610), (813, 610)], "ext", True, "spans", 790, 602),
]


def svg():
    out = []
    for pts, typ, dashed, label, lx, ly in ARROWS:   # arrows first: they sit behind the boxes
        d = "M " + " L ".join(f"{x} {y}" for x, y in pts)
        dash = ' stroke-dasharray="5,4"' if dashed else ""
        out.append(f'<path d="{d}" fill="none" stroke="{T[typ][1]}" stroke-width="1.5"{dash} marker-end="url(#arrowhead)"/>')
        if label:
            out.append(f'<text x="{lx}" y="{ly}" fill="#cbd5e1" font-size="8.5" text-anchor="middle">{label}</text>')
    out.append('<rect x="205" y="40" width="590" height="610" rx="12" fill="rgba(52,211,153,0.03)" stroke="#34d399" '
               'stroke-width="1" stroke-dasharray="6,4"/>')
    out.append('<text x="217" y="58" fill="#34d399" font-size="10" font-weight="600">Server · FastAPI + uvicorn · '
               '1 process, asyncio · PC / MacBook</text>')
    out.append('<text x="217" y="72" fill="#64748b" font-size="8.5">1 mic PCM 16 kHz + events · fast path 2 → 7 (median ~1.7 s) '
               '· 7 voice PCM 24 kHz + transcript   ·   slow path: dashed (async)</text>')
    for _, typ, x, y, w, h, title, lines in BOX:
        fill, stroke = T[typ]
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#0f172a"/>')   # mask arrows
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')
        cx = x + w / 2
        out.append(f'<text x="{cx}" y="{y + 20}" fill="white" font-size="11" font-weight="600" text-anchor="middle">{title}</text>')
        for i, line in enumerate(lines):
            out.append(f'<text x="{cx}" y="{y + 36 + i * 14}" fill="#94a3b8" font-size="9" text-anchor="middle">{line}</text>')
    return "\n        ".join(out)


CARDS = """<div class="cards">
      <div class="card"><div class="card-header"><div class="card-dot emerald"></div><h3>Fast path – speaks</h3></div>
        <ul><li>Deepgram endpointing 250 ms + Finalize after confirmed silence</li><li>End check (Haiku) in parallel: done or pausing?</li>
        <li>Haiku streamed, first clause after 4 words → voice starts early</li><li>ElevenLabs Maya, connection pre-warmed: voice 0.14–0.3 s</li>
        <li>Founder's last word → first sound: 1.6–2.1 s (median ~1.7 s)</li></ul></div>
      <div class="card"><div class="card-header"><div class="card-dot amber"></div><h3>Slow path – thinks</h3></div>
        <ul><li>Sonnet analyst after each reply: topic state as structured JSON</li><li>Code rules count questions: follow up once, never repeat</li>
        <li>Briefing per turn: current topic, allowed follow-up, taboo list</li><li>save_result (strict tool call) runs during the goodbye</li>
        <li>~$0.20–0.26 per call, measured per call</li></ul></div>
      <div class="card"><div class="card-header"><div class="card-dot rose"></div><h3>Breaks first at scale</h3></div>
        <ul><li>Provider limits: TTS/STT concurrency, Claude tokens/min</li><li>One process = SPOF; global settings row</li>
        <li>10×: HTTPS/WSS, per-user settings, provider budgets</li><li>100×: N instances + Postgres + shared prioritised rate limiter</li>
        <li>Degrade: analyst every 2nd turn → Haiku analyst → no end check</li></ul></div>
    </div>
    """

html = TPL.read_text(encoding="utf-8")
html = html.replace("[PROJECT NAME] Architecture Diagram", "Mila Voice Agent – Architecture")
html = html.replace("[PROJECT NAME] Architecture", "Mila Voice Agent")
html = html.replace("[Subtitle description]", "As built (branch v2): browser voice agent for startup first calls – "
                    "fast path speaks, slow path thinks")
html = html.replace('<svg viewBox="0 0 1000 680">', '<svg viewBox="0 0 1000 670">')
start = html.index("<!-- Background Grid -->")
start = html.index("/>", start) + 2
end = html.index("</svg>")
html = html[:start] + "\n        " + svg() + "\n      " + html[end:]
c0 = html.index('<div class="cards">')
c1 = html.index('<p class="footer">')
html = html[:c0] + CARDS + html[c1:]
html = re.sub(r'<p class="footer">.*?</p>', '<p class="footer">Mila voice agent · docs/design/voice-agent.md · '
              'decisions D1–D51 in docs/DECISIONS.md · 18.11.2026</p>', html, flags=re.S)
OUT.write_text(html, encoding="utf-8")
print("written", OUT, len(html))
