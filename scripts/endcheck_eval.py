"""Accuracy and speed of the semantic end check (D46). ~60 tiny Haiku calls, < 1 cent.
Run: .venv\\Scripts\\python scripts\\endcheck_eval.py"""
import asyncio
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anthropic import AsyncAnthropic  # noqa: E402

from app.endcheck import founder_done  # noqa: E402
from app import config  # noqa: E402,F401 - loads .env (API key)

Q_TEAM = "Wer steckt hinter dem Startup, wie ist Ihr Team aufgestellt?"
Q_TRACTION = "Wie sieht es mit der Traktion aus: Gibt es schon Kunden oder Piloten?"
Q_MARKET = "Wie groß ist Ihr Markt, und wer sind die wichtigsten Wettbewerber?"
Q_FUNDING = "Wie viel Kapital brauchen Sie, und wofür?"
Q_PRODUCT = "Wie weit ist das Produkt inzwischen?"
CASES = [  # (question, answer so far, founder is done?)
    (Q_TEAM, "Wir sind zu dritt: ich als CEO, Sara aus der Gastronomie und Jonas als CTO.", True),
    (Q_TEAM, "Wir sind zu dritt als Gründer.", False),
    (Q_TEAM, "Also, das ist eine gute Frage, da muss ich kurz ausholen.", False),
    (Q_TRACTION, "Drei Piloten seit Mai, zwei Spitäler und eine Uni-Mensa, noch unbezahlt.", True),
    (Q_TRACTION, "Wir haben aktuell drei Piloten, die seit Mai laufen.", False),
    (Q_TRACTION, "Wir haben schon ein paar Kunden, das läuft ganz gut.", True),
    (Q_TRACTION, "Da gibt es eine schöne Geschichte mit einem Schreiner aus dem Zürcher Oberland.", False),
    (Q_MARKET, "Rund dreitausend Küchen in der Schweiz, Wettbewerber sind Winnow und Leanpath, beide teurer.", True),
    (Q_MARKET, "In der Schweiz gibt es rund dreitausend Gemeinschaftsküchen.", False),
    (Q_MARKET, "Der Markt ist riesig.", True),
    (Q_FUNDING, "Achthunderttausend Franken für zwei Entwickler und Vertrieb, reicht achtzehn Monate.", True),
    (Q_FUNDING, "Wir brauchen achthunderttausend Franken.", False),
    (Q_FUNDING, "Dazu möchte ich im ersten Gespräch noch keine Summe nennen.", True),
    (Q_FUNDING, "Das hängt von zwei Dingen ab.", False),
    (Q_PRODUCT, "Das MVP läuft seit Mai in drei Pilotkantinen.", True),
    (Q_PRODUCT, "Live seit März.", True),
    (Q_PRODUCT, "Also, wir haben im Januar angefangen, erst mit einem Prototyp.", False),
    (Q_PRODUCT, "Beta seit August.", True),
    ("Möchten Sie noch etwas ergänzen?", "Nein, das war alles von meiner Seite.", True),
    ("Möchten Sie noch etwas ergänzen?", "Ja, eine Sache noch.", False),
]


async def main(reps: int = 3):
    client = AsyncAnthropic()

    async def one(q, a):
        t = time.perf_counter()
        done = await founder_done(client, q, a)
        return done, time.perf_counter() - t

    results = await asyncio.gather(*[one(q, a) for q, a, _ in CASES for _ in range(reps)])
    await client.close()
    wrong_done = wrong_cont = 0
    for i, (q, a, expect) in enumerate(CASES):
        got = [r[0] for r in results[i * reps:(i + 1) * reps]]
        bad = sum(g != expect for g in got)
        wrong_cont += bad if expect else 0     # finished answer held back -> slower reply
        wrong_done += bad if not expect else 0  # pause taken as end -> interruption
        if bad:
            print(f"  {bad}/{reps} wrong ({'done' if expect else 'continues'} expected): {a}")
    n_done = sum(e for *_, e in CASES) * reps
    n_cont = len(CASES) * reps - n_done
    secs = sorted(r[1] for r in results)
    print(f"finished answers held back: {wrong_cont}/{n_done} | pauses treated as end: {wrong_done}/{n_cont} | "
          f"check time median {statistics.median(secs):.2f}s, p90 {secs[int(0.9 * len(secs))]:.2f}s")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
