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


# ---------- --topics: every topic, vague answers (follow-up expected) and one clear answer (no follow-up) ----------
TOPIC_CASES = {  # topic: (Mila's question, [vague answers], clear answer from the demo cheat sheet)
    "team": ("Wer steckt hinter Greenloop, wie ist Ihr Team aufgestellt?",
             ["Wir sind ein kleines Team mit viel Erfahrung.", "Ein paar Leute, alle sehr motiviert."],
             "Wir sind zu dritt: ich als Informatiker und CEO, Sara, Gastronomin mit zehn Jahren Kantinenleitung, "
             "und Jonas, unser CTO, fünf Jahre Bilderkennung."),
    "product": ("Wie weit ist das Produkt inzwischen?",
                ["Das Produkt ist schon ziemlich weit.", "Wir haben da was gebaut, das funktioniert eigentlich ganz gut."],
                "Das MVP läuft seit Mai in drei Pilotkantinen: Eine Kamera über dem Abfalleimer erkennt die Speisen, "
                "die Software zeigt, was weggeworfen wird."),
    "traction": ("Wie sieht es mit der Traktion aus: Gibt es schon Kunden oder Piloten?",
                 ["Wir haben schon ein paar Kunden, das läuft ganz gut.", "Die Nachfrage ist groß, viele sind interessiert."],
                 "Drei Piloten seit Mai, zwei Spitäler und eine Uni-Mensa, achtzehn Prozent weniger Abfall, und zwei "
                 "Absichtserklärungen für bezahlte Verträge ab Januar, je neunhundert Franken im Monat."),
    "market": ("Wie groß ist Ihr Markt, und wer sind die wichtigsten Wettbewerber?",
               ["Der Markt ist riesig, das betrifft jede Kantine.", "Konkurrenz gibt es eigentlich kaum."],
               "Rund dreitausend Gemeinschaftsküchen in der Schweiz, vierzigtausend im DACH-Raum. Winnow und Leanpath "
               "sind teurer und auf Hotels ausgerichtet."),
    "funding": ("Wie viel Kapital brauchen Sie, und wofür?",
                ["Wir brauchen schon einiges an Geld.", "Eine Summe im sechsstelligen Bereich, für Wachstum."],
                "Achthunderttausend Franken für zwei Entwickler und den Vertrieb, das reicht achtzehn Monate."),
    "round": ("Was für eine Finanzierungsrunde planen Sie, und bis wann?",
              ["Wir wollen demnächst eine Runde machen.", "Irgendwann nächstes Jahr, mal schauen mit wem."],
              "Pre-Seed als Wandeldarlehen, Abschluss bis Ende März. Ein Business Angel hat hunderttausend Franken "
              "zugesagt."),
}
JUDGE = ("Ein Gespräch zwischen der KI-Analystin Mila und einem Startup-Gründer.\n"
         "Mila fragte zum Thema „{title}“ (Ziel: {goal}).\nDer Gründer antwortete: „{answer}“\n"
         "Milas nächste Antwort: „{reply}“\n\n"
         "Fragt Mila in dieser Antwort noch einmal konkret zum SELBEN Thema „{title}“ nach (eine Nachfrage nach "
         "fehlenden Details), statt zu einem anderen Thema zu wechseln? Antworte nur mit JA oder NEIN.")


def topic_case(topic_id: str, answer: str, s: Settings) -> tuple[str, list[dict]]:
    """Conversation so far: earlier topics answered clearly (cheat sheet), then Mila's question about
    `topic_id` and the founder's `answer`. Notes as the analyst would have them after Mila's question."""
    iv = Interview()
    messages = [{"role": "user", "content": CALL_STARTED}, {"role": "assistant", "content": greeting(s)},
                {"role": "user", "content": "Wir sind Greenloop aus Zürich. Wir bauen eine Kamera-Software für "
                                            "Kantinen, die erkennt, welche Lebensmittel weggeworfen werden."}]
    for tid, (question, _, clear) in TOPIC_CASES.items():
        messages.append({"role": "assistant", "content": f"Danke. {question}"})
        if tid == topic_id:
            messages.append({"role": "user", "content": answer})
            iv.state[tid].asked, iv.current_topic = 1, tid
            break
        messages.append({"role": "user", "content": clear})
        iv.state[tid].status, iv.state[tid].notes, iv.state[tid].asked = "clear", clear[:90], 1
    return system_prompt(s, iv.briefing(founder_turns=len(messages) // 2)), messages


async def judge(client, sem, topic_id: str, answer: str, reply: str) -> bool:
    t = next(t for t in Interview().topics if t.id == topic_id)
    async with sem:
        r = await client.messages.create(
            model="claude-sonnet-5-5", max_tokens=20, output_config={"effort": "low"},
            messages=[{"role": "user", "content": JUDGE.format(title=t.title, goal=t.goal, answer=answer, reply=reply)}])
    return next((b.text for b in r.content if b.type == "text"), "").strip().upper().startswith("JA")


async def main_topics(n: int):
    s, client, sem = Settings(), AsyncAnthropic(), asyncio.Semaphore(8)
    rows = []
    for topic_id, (_, vague, clear) in TOPIC_CASES.items():
        for answer, expect in [*[(v, True) for v in vague], (clear, False)]:
            system, messages = topic_case(topic_id, answer, s)
            replies = await asyncio.gather(*[one(client, sem, s, system, messages) for _ in range(n)])
            verdicts = await asyncio.gather(*[judge(client, sem, topic_id, answer, r) for r in replies])
            rows.append((topic_id, answer, expect, sum(verdicts), replies, verdicts))
    print(f"{'topic':9} {'answer':52} expected   follow-ups")
    for topic_id, answer, expect, hits, replies, verdicts in rows:
        print(f"{topic_id:9} {answer[:50]:52} {'follow-up' if expect else 'move on':10} {hits}/{n}")
    print("\n--- replies (+ = judged as follow-up)")
    for topic_id, answer, expect, hits, replies, verdicts in rows:
        print(f"\n[{topic_id}] {answer[:70]}")
        for r, v in zip(replies, verdicts):
            print(("  + " if v else "  - ") + r.replace("\n", " ")[:160])
    vague_hits = sum(h for _, _, e, h, _, _ in rows if e)
    vague_total = n * sum(1 for _, _, e, _, _, _ in rows if e)
    clear_hits = sum(h for _, _, e, h, _, _ in rows if not e)
    clear_total = n * sum(1 for _, _, e, _, _, _ in rows if not e)
    print(f"\nVAGUE answers followed up: {vague_hits}/{vague_total}   CLEAR answers followed up: {clear_hits}/{clear_total}")
    await client.close()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    count = int(args[0]) if args else 12
    if "--replay" in sys.argv:
        asyncio.run(main_replay(count))
    elif "--topics" in sys.argv:
        asyncio.run(main_topics(count))
    else:
        asyncio.run(main(count))
