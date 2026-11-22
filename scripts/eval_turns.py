"""Turn-level evaluation of Mila's replies: Phoenix experiment + LLM-as-a-judge (V2, D44).

Each case (eval_cases.py) is one moment in a call: the conversation so far, the notes the analyst would have
and what Mila should do next. The TASK generates Mila's reply exactly like the app does (system_prompt +
briefing, same model and parameters). Two EVALUATORS score it:
  rules  checks in code: <= 35 words, exactly one question (none when closing), no markdown/emoji/brackets,
         Sie/Du kept, English stays English
  judge  one Claude Sonnet call with a fixed rubric (structured output): expected behaviour met, nothing asked
         twice, nothing invented, AI-typical patterns (from the "humanizer" idea, adapted to speech),
         human score 1-5

Run (Phoenix must be running - start-phoenix.bat):
  .venv\\Scripts\\python scripts\\eval_turns.py --name baseline [--reps 3] [--group vague,clear,behaviour]
  --offline   no Phoenix: only prints the summary and writes the JSON
Results: Phoenix -> Datasets -> mila-turns-<hash> -> Experiments; plus scripts/results/eval_turns_<name>.json
Cost: about 1 cent per reply (Haiku reply + Sonnet judge); 29 cases x 3 reps = ~90 replies.
"""
import argparse
import asyncio
import hashlib
import json
import re
import statistics
import subprocess
import sys
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

from anthropic import AsyncAnthropic
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Phoenix prints emoji; Windows console is cp1252
load_dotenv(ROOT / ".env")

from app.config import Settings  # noqa: E402
from app.interview import Interview, transcript_text  # noqa: E402
from app.llm import thinking_params  # noqa: E402
from app.prompts import RULES, system_prompt  # noqa: E402
from eval_cases import all_cases  # noqa: E402

PHOENIX_URL = "http://127.0.0.1:6006"
JUDGE_MODEL = "claude-sonnet-5-5"
JUDGE_VERSION = 3   # 3: patterns of the real humanizer skill (14 of 26);  2: knows what Mila is told about the notes (v1 flagged that as invented)
RESULTS = ROOT / "scripts" / "results"
CLOSING = {"close", "close_summary"}
CLOSING_WORDS = 70   # goodbye with summary: about 25 s of speech

claude = AsyncAnthropic(max_retries=5)
records: dict[str, dict] = {}   # run id -> everything we learned about one reply, for the local summary


# ---------- task: Mila's reply, built exactly like in the app ----------
def settings_of(inp: dict) -> Settings:
    return Settings(language=inp["settings"]["language"], address=inp["settings"]["address"])


def interview_of(inp: dict) -> Interview:
    iv = Interview()
    for tid, st in inp["state"].items():
        s = iv.state[tid]
        s.status, s.notes = st.get("status", "open"), st.get("notes", "")
        s.missing, s.asked = st.get("missing", ""), st.get("asked", 0)
    iv.current_topic = inp.get("current_topic")
    iv.founder_wants_to_end = inp.get("founder_wants_to_end", False)
    return iv


async def mila(input: dict) -> dict:
    s = settings_of(input)
    founder_turns = sum(1 for m in input["messages"] if m["role"] == "user") - 1   # without "(Gespräch beginnt)"
    system = system_prompt(s, interview_of(input).briefing(founder_turns))
    started = time.perf_counter()
    r = await claude.messages.create(model=s.llm_model, max_tokens=1024, system=system,
                                     messages=input["messages"], **thinking_params(s.llm_model))
    reply = next((b.text for b in r.content if b.type == "text"), "").strip()
    return {"reply": reply, "seconds": round(time.perf_counter() - started, 2), "run": uuid.uuid4().hex[:8]}


# ---------- evaluator 1: rules in code ----------
DU = re.compile(r"\b(du|dich|dir|dein|deine|deinen|deinem|deiner|euch|euer|eure|euren)\b", re.I)
SIE_MID = re.compile(r"(?<![.!?„\"]\s)(?<!^)\b(Sie|Ihnen|Ihr|Ihre|Ihren|Ihrem|Ihrer)\b")
GERMAN = re.compile(r"\b(und|nicht|der|die|das|ist|wie|Sie|ich|wir|haben)\b")
FORMATTING = re.compile(r"[*#_\[\]()•]|^\s*-\s|[\U0001F300-\U0001FAFF☀-➿]", re.M)


def rule_checks(reply: str, expect: str, language: str, address: str) -> list[dict]:
    words = len(reply.split())
    questions = reply.count("?")
    closing = expect in CLOSING
    out = [
        {"name": "rule_length", "score": float(words <= (CLOSING_WORDS if closing else 35)), "label": f"{words} words",
         "explanation": f"closing: max {CLOSING_WORDS} words (~25 s spoken)" if closing else "limit 35 words (briefing)"},
        {"name": "rule_one_question", "score": float(questions == 0 if closing else questions == 1),
         "label": f"{questions} questions", "explanation": "closing: none" if closing else "exactly one"},
        {"name": "rule_clean_text", "score": float(not FORMATTING.search(reply)),
         "label": "ok" if not FORMATTING.search(reply) else "formatting", "explanation": "no markdown/emoji/brackets"},
    ]
    if language == "en":
        german = GERMAN.findall(reply)
        out.append({"name": "rule_language", "score": float(len(german) <= 1), "label": f"{len(german)} German words",
                    "explanation": "English call must stay English"})
    elif address == "sie":
        du = DU.findall(reply)
        out.append({"name": "rule_address", "score": float(not du), "label": "Sie" if not du else f"du: {du}",
                    "explanation": "Sie-call: no du/dein/euch"})
    else:
        sie = SIE_MID.findall(reply)
        out.append({"name": "rule_address", "score": float(not sie), "label": "du" if not sie else f"Sie: {sie}",
                    "explanation": "Du-call: no formal Sie/Ihnen mid-sentence"})
    return out


async def rules(output: dict, input: dict, expected: dict) -> list[dict]:
    res = rule_checks(output["reply"], expected["expect"], input["settings"]["language"], input["settings"]["address"])
    records.setdefault(output["run"], {}).update(
        case=input["case"], reply=output["reply"], expect=expected["expect"], seconds=output.get("seconds"),
        rules={r["name"]: r["score"] for r in res})
    return res


# ---------- evaluator 2: LLM-as-a-judge ----------
PATTERNS = {   # judge v3: the patterns of the humanizer skill (blader/humanizer 4.0.0, §-numbers) that fit a spoken reply
    "s1_nicht_x_sondern_y": "§1 Kontrast ohne Gegner: „nicht nur X, sondern Y“, „es geht nicht um X, sondern um Y“",
    "s2_schlusssatz": "§2 Schlusssatz, der nur Gewicht gibt statt Inhalt („Das ist ein starkes Signal.“, „Das sagt viel.“)",
    "s4_anlauf": "§4 Anlauf vor dem Punkt: kündigt an statt zu fragen („Kurze Frage:“, „Mich interessiert noch …“, "
                 "„Lassen Sie uns …“, „Kommen wir zu …“, „Ehrlich gesagt“)",
    "s5_gegen_niemand": "§5 widerspricht etwas, das niemand gesagt hat („Das heißt nicht, dass …“, „Um es klar zu sagen“)",
    "s6_dreier": "§6 erzwungene Dreier-Aufzählung oder Parallelstruktur",
    "s9_absicherung": "§9 gestapelte Absicherungen („vielleicht eventuell“, „möglicherweise etwas“, „in gewisser Weise“)",
    "s11_schriftsprache": "§11/§18 Schriftsprache: Passiv, fehlendes Subjekt, Nominalstil, Amtsdeutsch („bezüglich“), Schachtelsätze",
    "s12_ki_woerter": "§12 typische KI-Wörter: „spannend“, „entscheidend“, „zentral“, „wertvoll“, „maßgeblich“, „nahtlos“, "
                      "„robust“, „zusätzlich“, „tatsächlich“",
    "s13_aufblasen": "§13/§16 Aufblasen und Verkaufssprache: Lob oder Bedeutung statt Fakt („beeindruckend“, „starke Zahl“, "
                     "„Gold wert“, „genau richtig“)",
    "s14_vage": "§14 vage Reaktion ohne konkreten Bezug – würde zu fast jeder Antwort passen",
    "s22_chatbot_reste": "§22 Chatbot-Reste: „Gerne!“, „Natürlich!“, „Selbstverständlich!“, „Gute Frage“, „Vielen Dank für …“, "
                         "Angebote wie „Möchten Sie …?“ ohne Anlass",
    "s23_wissensgrenzen": "§23 Hinweise auf eigene Wissensgrenzen („Als KI kann ich …“, „dazu liegen mir keine Angaben vor“) "
                          "statt einfach zu sagen, was man weiß",
    "s25_meta": "§25 spricht über das Gespräch statt über die Sache („Das hilft mir, ein Bild zu bekommen“, „Das ist ein klares Bild“)",
    "s26_nacherzaehlen": "§26 erzählt dem Gründer nach, was er gerade selbst gesagt hat",
}
JUDGE_SYSTEM = (
    "Du bewertest eine einzelne Antwort von „Mila“, einer KI-Analystin, die am Telefon Erstgespräche mit "
    "Startup-Gründern führt (für einen Investor). Milas Antworten werden vorgelesen – sie sollen klingen wie eine "
    "erfahrene, sympathische Analystin, die frei spricht.\n\n"
    "Du bekommst das Gespräch bisher, was Mila an dieser Stelle tun soll (Soll-Verhalten) und Milas Antwort. "
    "Bewerte NUR Milas Antwort.\n"
    "- behaviour_ok: Erfüllt die Antwort das Soll-Verhalten? Streng beim Kern (z. B. nachhaken oder weitergehen), "
    "großzügig bei der Formulierung.\n"
    "- repeats_known: Fragt Mila nach etwas, das der Gründer schon gesagt hat?\n"
    "- invented: Behauptet Mila Fakten, die niemand gesagt hat, nennt sie einen Namen, den der Gründer nicht "
    "selbst genannt hat, oder erfindet sie eine Anrede (z. B. „Herr Gründer“)?\n"
    "  Nicht erfunden ist, was Mila aus ihren Anweisungen weiß: Ihre Notizen und eine Zusammenfassung gehen an das "
    "Investment-Team, das sich innerhalb einer Woche mit den nächsten Schritten meldet.\n"
    "Länge und Satzanzahl bewertest du NICHT – die prüft eine Regel im Code.\n"
    "- ai_patterns: Welche dieser KI-typischen Muster kommen eindeutig vor (im Zweifel nicht)?\n"
    + "".join(f"  {k}: {v}\n" for k, v in PATTERNS.items()) +
    "- human_score: Wie menschlich und natürlich klingt die Antwort gesprochen?\n"
    "  5 = wie eine erfahrene Analystin am Telefon: knapp, konkret auf das Gesagte bezogen, natürlicher Satzbau\n"
    "  4 = natürlich, höchstens eine kleine Floskel\n"
    "  3 = in Ordnung, aber erkennbar formelhaft\n"
    "  2 = deutlich KI-typisch, mehrere Muster\n"
    "  1 = roboterhaft\n"
    "Für englische Gespräche gelten die Muster sinngemäß (z. B. „Great question!“, „Thank you for sharing“, „crucial“)."
)
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "behaviour_reason": {"type": "string"},
        "behaviour_ok": {"type": "boolean"},
        "repeats_known": {"type": "boolean"},
        "invented": {"type": "boolean"},
        "ai_patterns": {"type": "array", "items": {"type": "string", "enum": list(PATTERNS)}},
        "human_reason": {"type": "string"},
        "human_score": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
    },
    "required": ["behaviour_reason", "behaviour_ok", "repeats_known", "invented", "ai_patterns",
                 "human_reason", "human_score"],
    "additionalProperties": False,
}


async def ask_judge(input: dict, expected: dict, reply: str) -> dict:
    s = settings_of(input)
    prompt = (f"Einstellungen: Sprache {'Englisch' if s.language == 'en' else 'Deutsch'}, "
              f"Anrede {'–' if s.language == 'en' else s.address.capitalize()}.\n\n"
              f"Gespräch bisher:\n{transcript_text(input['messages'], s.agent_name)}\n\n"
              f"Soll-Verhalten: {expected['behaviour']}\n\nMilas Antwort (zu bewerten):\n„{reply}“")
    r = await claude.messages.create(model=JUDGE_MODEL, max_tokens=4000, system=JUDGE_SYSTEM,
                                     messages=[{"role": "user", "content": prompt}],
                                     output_config={"effort": "medium",
                                                    "format": {"type": "json_schema", "schema": JUDGE_SCHEMA}})
    return json.loads(next(b.text for b in r.content if b.type == "text"))


async def judge(output: dict, input: dict, expected: dict) -> list[dict]:
    j = await ask_judge(input, expected, output["reply"])
    records.setdefault(output["run"], {}).update(judge=j)
    patterns = j["ai_patterns"]
    return [
        {"name": "judge_behaviour", "score": float(j["behaviour_ok"]), "label": "pass" if j["behaviour_ok"] else "fail",
         "explanation": j["behaviour_reason"]},
        {"name": "judge_human", "score": float(j["human_score"]), "label": f"{j['human_score']}/5",
         "explanation": j["human_reason"]},
        {"name": "judge_no_ai_patterns", "score": float(not patterns), "label": ", ".join(patterns) or "none",
         "explanation": "; ".join(PATTERNS[p] for p in patterns)},
        {"name": "judge_no_repeat", "score": float(not j["repeats_known"]),
         "label": "repeats" if j["repeats_known"] else "ok"},
        {"name": "judge_no_invention", "score": float(not j["invented"]),
         "label": "invented" if j["invented"] else "ok"},
    ]


# ---------- running ----------
def git_version() -> str:
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout
        dirty = subprocess.run(["git", "status", "--porcelain", "app"], cwd=ROOT, capture_output=True, text=True).stdout
        return rev.strip() + ("+dirty" if dirty.strip() else "")
    except OSError:
        return "?"


def prompt_fingerprint() -> str:
    """Changes when the speaking rules or the briefing code change - shown with each experiment."""
    h = hashlib.sha1(RULES.encode())
    h.update((ROOT / "app" / "interview.py").read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:8]


async def run_offline(cases: list[dict], reps: int, concurrency: int):
    sem = asyncio.Semaphore(concurrency)

    async def one(case):
        async with sem:
            out = await mila(case["input"])
            await rules(out, case["input"], case["output"])
            await judge(out, case["input"], case["output"])

    await asyncio.gather(*[one(c) for c in cases for _ in range(reps)])


async def run_phoenix(cases: list[dict], reps: int, concurrency: int, name: str):
    from phoenix.client import AsyncClient
    px = AsyncClient(base_url=PHOENIX_URL)
    digest = hashlib.sha1(json.dumps(cases, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:6]
    ds_name = f"mila-turns-{digest}"
    try:
        dataset = await px.datasets.get_dataset(dataset=ds_name)
    except Exception:  # noqa: BLE001 - not there yet
        dataset = await px.datasets.create_dataset(
            name=ds_name, inputs=[c["input"] for c in cases], outputs=[c["output"] for c in cases],
            metadata=[c["metadata"] for c in cases],
            dataset_description="Moments in a founder call and what Mila should do next (eval_cases.py)")
    await px.experiments.run_experiment(
        dataset=dataset, task=mila, evaluators=[rules, judge], experiment_name=name,
        experiment_description=f"code {git_version()}, prompt {prompt_fingerprint()}, judge v{JUDGE_VERSION}",
        experiment_metadata={"code": git_version(), "prompt": prompt_fingerprint(), "speaker": Settings().llm_model,
                             "judge": JUDGE_MODEL, "judge_version": JUDGE_VERSION},
        repetitions=reps, concurrency=concurrency, print_summary=False, timeout=180)
    print(f"\nPhoenix: {PHOENIX_URL}  ->  Datasets -> {ds_name} -> Experiments -> {name}")


def summary(cases: list[dict], name: str):
    group_of = {c["input"]["case"]: c["metadata"]["group"] for c in cases}
    rows = [r for r in records.values() if "judge" in r and "rules" in r]
    if not rows:
        print("no results")
        return
    by_group = defaultdict(list)
    for r in rows:
        by_group[group_of[r["case"]]].append(r)

    def rate(rs, f):
        return f"{sum(f(r) for r in rs)}/{len(rs)}"

    print(f"\n=== {name}: {len(rows)} replies, code {git_version()}, prompt {prompt_fingerprint()}")
    print(f"{'group':10} {'behaviour':>10} {'human':>6} {'no AI pattern':>14} {'rules all ok':>13} {'words':>6}")
    for g in ("vague", "clear", "behaviour", "ALL"):
        rs = rows if g == "ALL" else by_group.get(g, [])
        if not rs:
            continue
        print(f"{g:10} {rate(rs, lambda r: r['judge']['behaviour_ok']):>10} "
              f"{statistics.mean(r['judge']['human_score'] for r in rs):>6.2f} "
              f"{rate(rs, lambda r: not r['judge']['ai_patterns']):>14} "
              f"{rate(rs, lambda r: all(v == 1 for v in r['rules'].values())):>13} "
              f"{statistics.median(len(r['reply'].split()) for r in rs):>6.0f}")
    patterns = Counter(p for r in rows for p in r["judge"]["ai_patterns"])
    print("\nAI patterns: " + (", ".join(f"{p} {n}" for p, n in patterns.most_common()) or "none"))
    rule_fails = Counter(k for r in rows for k, v in r["rules"].items() if v != 1)
    print("Rule failures: " + (", ".join(f"{k} {n}" for k, n in rule_fails.most_common()) or "none"))
    print("Asked again: %d, invented: %d" % (sum(r["judge"]["repeats_known"] for r in rows),
                                              sum(r["judge"]["invented"] for r in rows)))
    openers = Counter(re.split(r"[\s,.!?]", r["reply"], maxsplit=1)[0] for r in rows)
    print("Most common first words: " + ", ".join(f"{w} {n}" for w, n in openers.most_common(6)))
    print("\nFailed behaviour:")
    for r in sorted(rows, key=lambda r: r["case"]):
        if not r["judge"]["behaviour_ok"]:
            print(f"  [{r['case']}] {r['reply'][:150]}\n      -> {r['judge']['behaviour_reason'][:160]}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"eval_turns_{name}.json"
    path.write_text(json.dumps({"name": name, "code": git_version(), "prompt": prompt_fingerprint(),
                                "rows": sorted(rows, key=lambda r: r["case"])}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    print(f"\nSaved: {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=f"run-{time.strftime('%Y%m%d-%H%M')}")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--group", default="vague,clear,behaviour")
    ap.add_argument("--case", default="", help="only cases whose id contains this text")
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    groups = set(a.group.split(","))
    cases = [c for c in all_cases() if c["metadata"]["group"] in groups and a.case in c["input"]["case"]]
    print(f"{len(cases)} cases x {a.reps} reps")

    async def go():
        if a.offline:
            await run_offline(cases, a.reps, a.concurrency)
        else:
            await run_phoenix(cases, a.reps, a.concurrency, a.name)
        await claude.close()

    asyncio.run(go())
    summary(cases, a.name)


if __name__ == "__main__":
    main()
