"""Does Mila follow up on a vague traction answer ("ein paar Kunden")? Offline check against Claude Haiku.

The founder's last answer is always the vague one from the demo cheat sheet. Four situations differ only in
what the background notes (Interview state) say at that moment - exactly what the briefing is built from:

  asked      Mila's last question was about traction, the notes are up to date   (the normal case)
  combined   Mila asked about product AND customers in one question -> notes: current topic = product
  stale      Mila asked about traction, but the analyst has not finished yet -> notes: current topic = team
  volunteer  Mila asked about the team, the founder brings up customers by himself

Each situation is sent N times to the same model with the same prompt the app uses (system_prompt + briefing).
A reply counts as follow-up if it asks for numbers/details about customers or pilots.

Run:  .venv\\Scripts\\python scripts\\followup_eval.py [N]      (~48 short Haiku calls, well under 1 cent)
"""
import asyncio
import re
import sys
from pathlib import Path

from anthropic import AsyncAnthropic
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from app.config import Settings  # noqa: E402
from app.interview import Interview  # noqa: E402
from app.llm import thinking_params  # noqa: E402
from app.prompts import CALL_STARTED, greeting, system_prompt  # noqa: E402

VAGUE = "Wir haben schon ein paar Kunden, das läuft ganz gut."
INTRO = ("Wir sind Greenloop aus Zürich. Wir bauen eine Kamera-Software für Kantinen, die erkennt, welche "
         "Lebensmittel weggeworfen werden. Das MVP läuft seit Mai.")
TEAM_Q = "Spannend, weniger Abfall in Kantinen. Wer steckt hinter Greenloop, wie ist Ihr Team aufgestellt?"
TEAM_A = ("Wir sind zu dritt: ich als Informatiker und CEO, Sara, Gastronomin mit zehn Jahren Kantinenleitung, "
          "und Jonas, unser CTO, fünf Jahre Bilderkennung.")
SCENARIOS = {
    #            Mila's last question                                                   current  asked: traction
    "asked":     ("Starkes Team. Wie sieht es mit der Traktion aus: Gibt es schon Kunden oder Piloten?",
                  "traction", 1),
    "combined":  ("Starkes Team. Wie weit ist das Produkt inzwischen, und gibt es schon erste Kunden?",
                  "product", 1),
    "stale":     ("Starkes Team. Wie sieht es mit der Traktion aus: Gibt es schon Kunden oder Piloten?",
                  "team", 0),
    "volunteer": ("Starkes Team. Wie sind die Rollen zwischen Ihnen dreien verteilt?",
                  "team", 0),
}
FOLLOW_UP = re.compile(r"(wie viele|wieviele|anzahl|genau|konkret|zahl|umsatz|zahlend|bezahl)", re.I)
CUSTOMERS = re.compile(r"(kunde|pilot|kantine|mensa|standort|vertr)", re.I)


def interview_for(current: str, traction_asked: int) -> Interview:
    iv = Interview()
    iv.state["team"].status, iv.state["team"].notes, iv.state["team"].asked = (
        "clear", "3 Gründer: CEO Informatiker, Gastronomin (10 J. Kantinen), CTO Bilderkennung (5 J.)", 1)
    iv.state["product"].status, iv.state["product"].notes = "clear", "Kamera-Software gegen Lebensmittelabfall, MVP seit Mai"
    iv.state["traction"].asked = traction_asked
    iv.current_topic = current
    iv.counted_agent_turns = 3
    return iv


def messages_for(question: str, s: Settings) -> list[dict]:
    return [{"role": "user", "content": CALL_STARTED}, {"role": "assistant", "content": greeting(s)},
            {"role": "user", "content": INTRO}, {"role": "assistant", "content": TEAM_Q},
            {"role": "user", "content": TEAM_A}, {"role": "assistant", "content": question},
            {"role": "user", "content": VAGUE}]


async def one(client, sem, s, system, messages) -> str:
    async with sem:
        r = await client.messages.create(model=s.llm_model, max_tokens=300, system=system, messages=messages,
                                         **thinking_params(s.llm_model))
        return next((b.text for b in r.content if b.type == "text"), "").strip()


REPLAY = [  # (agent line, founder answer) - the double question pulls "customers" into the product question
    (None, "Wir sind Greenloop aus Zürich. Wir bauen eine Kamera-Software für Kantinen, die erkennt, welche "
           "Lebensmittel weggeworfen werden, damit Kantinen weniger einkaufen."),
    ("Spannende Idee. Wie weit ist das Produkt inzwischen, und läuft es schon irgendwo im Einsatz?",
     "Das MVP läuft seit Mai in drei Pilotkantinen."),
    ("Gut. Wie sieht es bisher mit Kunden aus, gibt es schon zahlende Nutzer?", VAGUE),
]


async def replay(client, s: Settings) -> tuple[str, str, int, str]:
    """Real analyst after every agent line (as in the app), then Mila's reply to the vague answer."""
    from app.analyst import analyze
    iv = Interview()
    messages = [{"role": "user", "content": CALL_STARTED}, {"role": "assistant", "content": greeting(s)}]
    double_topic = ""
    for agent_turns, (agent, founder) in enumerate(REPLAY, start=1):
        if agent:
            messages.append({"role": "assistant", "content": agent})
        update = await analyze(client, s, iv, messages)
        iv.apply(update or {}, agent_turns)
        if agent_turns == 2:
            double_topic = (update or {}).get("last_question_topic", "?")
        messages.append({"role": "user", "content": founder})
    tr = iv.state["traction"]
    system = system_prompt(s, iv.briefing(founder_turns=len(REPLAY)))
    r = await client.messages.create(model=s.llm_model, max_tokens=300, system=system, messages=messages,
                                     **thinking_params(s.llm_model))
    return double_topic, f"{tr.status}/asked {tr.asked}", int(iv.closed("traction")), r.content[-1].text.strip()


async def main_replay(n: int):
    s, client = Settings(), AsyncAnthropic()
    results = await asyncio.gather(*[replay(client, s) for _ in range(n)])
    hits = 0
    for double_topic, traction, closed, reply in results:
        ok = bool(FOLLOW_UP.search(reply) and CUSTOMERS.search(reply))
        hits += ok
        print(f"{'+' if ok else '-'} double question counted as: {double_topic:9} traction before reply: {traction}"
              f"{' CLOSED' if closed else ''}\n    Mila: {reply[:170]}")
    print(f"\nREPLAY follow-up {hits}/{n}")
    await client.close()


async def main(n: int):
    s = Settings()
    client, sem = AsyncAnthropic(), asyncio.Semaphore(6)
    total = 0
    for name, (question, current, asked) in SCENARIOS.items():
        iv = interview_for(current, asked)
        system = system_prompt(s, iv.briefing(founder_turns=3))
        replies = await asyncio.gather(*[one(client, sem, s, system, messages_for(question, s)) for _ in range(n)])
        hits = [r for r in replies if FOLLOW_UP.search(r) and CUSTOMERS.search(r)]
        total += len(hits)
        print(f"\n=== {name}: follow-up {len(hits)}/{n}")
        for r in replies:
            print(("  + " if r in hits else "  - ") + r.replace("\n", " ")[:170])
    print(f"\nTOTAL follow-up {total}/{n * len(SCENARIOS)}")
    await client.close()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--replay"]
    count = int(args[0]) if args else 12
    asyncio.run(main_replay(count) if "--replay" in sys.argv else main(count))
