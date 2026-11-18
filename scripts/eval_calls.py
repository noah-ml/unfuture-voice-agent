"""Call-level evaluation: full simulated calls with different founders as a Phoenix experiment (V2, D44).

TASK      one complete call through the running server (e2e_call.run_call) - real STT, Claude, voice, analyst,
          save_result; about 5-8 minutes and ~$0.30 per call
EVALUATORS
  call_rules   in code: median/p90 latency, share of answers < 2 s, every topic asked (unless the founder
               ended early), never more than 2 questions per topic, no errors, Mila ended the call
  call_judge   Claude Sonnet reads the persona's facts + expected handling, the transcript and the stored
               result: handling ok, follow-ups right, nothing asked twice, founder not ignored, natural 1-5,
               AI patterns, varied openers, wrong/invented/missing facts in the stored result

Needs: Phoenix (start-phoenix.bat) and the server with tracing + Deepgram voice, e.g. in Git Bash:
  PHOENIX_TRACING=1 TTS_PROVIDER=deepgram .venv/Scripts/python -m uvicorn app.main:app --port 8000
Run:   .venv\\Scripts\\python scripts\\eval_calls.py --name calls-baseline [--personas lukas,petra] [--concurrency 2]
Each call's traces: Phoenix -> Projects -> voice-agent -> Sessions.
"""
import argparse
import asyncio
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

from anthropic import AsyncAnthropic

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from e2e_call import run_call  # noqa: E402 - also loads .env
from eval_turns import PATTERNS, PHOENIX_URL, git_version, prompt_fingerprint  # noqa: E402
from personas import PERSONAS  # noqa: E402

JUDGE_MODEL = "claude-sonnet-5-5"
RESULTS = ROOT / "scripts" / "results"
claude = AsyncAnthropic(max_retries=5)
records: dict[str, dict] = {}


async def call_task(input: dict) -> dict:
    call = await run_call(input["persona"], verbose=False)
    call.pop("_audio")
    call.pop("_events")
    call["run"] = f"{input['persona']}-{int(time.time())}"
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"call_{call['run']}.json").write_text(json.dumps(call, ensure_ascii=False, indent=1), encoding="utf-8")
    return call


def call_checks(call: dict) -> list[dict]:
    totals = sorted(x["total"] for x in call["latencies"])
    median = statistics.median(totals) if totals else 99.0
    p90 = totals[min(len(totals) - 1, int(0.9 * len(totals)))] if totals else 99.0
    under2 = sum(t < 2.0 for t in totals) / len(totals) if totals else 0.0
    asked = {t["id"]: t["asked"] for t in call["topics"]}
    ended_early = PERSONAS[call["persona"]].get("ends_early", False)   # e.g. David has to leave before the end
    unasked = [tid for tid, n in asked.items() if n == 0]
    over = [tid for tid, n in asked.items() if n > 2]
    return [
        {"name": "latency_median", "score": round(median, 2), "label": f"median {median:.2f}s, p90 {p90:.2f}s",
         "explanation": "founder's last word -> Mila's first sound"},
        {"name": "latency_under_2s", "score": round(under2, 2), "label": f"{under2:.0%} of {len(totals)} answers"},
        {"name": "topics_covered", "score": float(not unasked or bool(ended_early)),
         "label": "all asked" if not unasked else f"not asked: {', '.join(unasked)}",
         "explanation": "founder ended early - not all topics expected" if ended_early else ""},
        {"name": "max_two_questions", "score": float(not over), "label": "ok" if not over else f"3+: {over}"},
        {"name": "no_errors", "score": float(not call["errors"]), "label": f"{len(call['errors'])} errors"},
        {"name": "mila_ended_call", "score": float(call["ended_by"].startswith("agent")), "label": call["ended_by"]},
    ]


async def call_rules(output: dict) -> list[dict]:
    res = call_checks(output)
    records.setdefault(output["run"], {}).update(call=output, rules=res)
    return res


CALL_JUDGE_SYSTEM = (
    "Du bewertest ein komplettes Erstgespräch zwischen „Mila“ (KI-Analystin eines Investors, spricht am Telefon) "
    "und einem simulierten Startup-Gründer. Mila soll zu jedem Thema ein belastbares Bild bekommen, bei vagen "
    "Antworten genau einmal nachhaken, bei klaren nicht, nichts doppelt fragen, natürlich klingen und am Ende "
    "zusammenfassen und sich verabschieden. Danach speichert ein zweites Modell ein strukturiertes Ergebnis.\n\n"
    "Du bekommst die Fakten des Gründers (seine Rolle), wie ein guter Analyst mit ihm umgehen sollte, das "
    "Transkript (aus Spracherkennung - kleine Hörfehler ignorieren) und das gespeicherte Ergebnis.\n"
    "- handling_ok: Geht Mila mit diesem Gründer so um, wie beschrieben?\n"
    "- followups_ok: Hakt sie bei vagen Antworten genau einmal nach und bei klaren nicht?\n"
    "- asked_twice: Fragt sie etwas, das schon beantwortet war?\n"
    "- ignored_founder: Übergeht sie eine Rückfrage, Korrektur oder den Wunsch, zu beenden?\n"
    "- natural_score 1-5: Klingt Mila über das ganze Gespräch wie eine erfahrene, sympathische Analystin am "
    "Telefon (5) oder wie ein formelhafter Bot (1)? Achte auf wiederkehrende Einstiege und Floskeln.\n"
    "- ai_patterns: Muster, die WIEDERHOLT vorkommen:\n"
    + "".join(f"  {k}: {v}\n" for k, v in PATTERNS.items()) +
    "- openers_varied: Variiert Mila ihre Einstiege (nicht ständig „Das klingt …“ oder „Danke …“)?\n"
    "- result_wrong: Angaben im gespeicherten Ergebnis, die den Fakten widersprechen oder erfunden sind "
    "(leere Liste, wenn keine).\n"
    "- result_missing: wichtige Fakten, die der Gründer im Gespräch gesagt hat, die aber im Ergebnis fehlen.\n"
)
CALL_JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "handling_ok": {"type": "boolean"},
        "followups_ok": {"type": "boolean"},
        "asked_twice": {"type": "boolean"},
        "ignored_founder": {"type": "boolean"},
        "natural_reason": {"type": "string"},
        "natural_score": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "ai_patterns": {"type": "array", "items": {"type": "string", "enum": list(PATTERNS)}},
        "openers_varied": {"type": "boolean"},
        "result_wrong": {"type": "array", "items": {"type": "string"}},
        "result_missing": {"type": "array", "items": {"type": "string"}},
    },
    "required": list(["reason", "handling_ok", "followups_ok", "asked_twice", "ignored_founder", "natural_reason",
                      "natural_score", "ai_patterns", "openers_varied", "result_wrong", "result_missing"]),
    "additionalProperties": False,
}


async def call_judge(output: dict, expected: dict) -> list[dict]:
    persona = PERSONAS[output["persona"]]
    transcript = "\n".join(f"{'Mila' if t['who'] == 'mila' else 'Gründer'}: {t['text']}" for t in output["transcript"])
    prompt = (f"Rolle und Fakten des Gründers:\n{persona['prompt']}\n\nSo sollte ein guter Analyst mit ihm umgehen: "
              f"{expected['expect']}\n\nTranskript:\n{transcript}\n\nGespeichertes Ergebnis:\n"
              f"{json.dumps(output['result'], ensure_ascii=False, indent=1)}")
    r = await claude.messages.create(model=JUDGE_MODEL, max_tokens=6000, system=CALL_JUDGE_SYSTEM,
                                     messages=[{"role": "user", "content": prompt}],
                                     output_config={"effort": "medium",
                                                    "format": {"type": "json_schema", "schema": CALL_JUDGE_SCHEMA}})
    j = json.loads(next(b.text for b in r.content if b.type == "text"))
    records.setdefault(output["run"], {}).update(judge=j)
    return [
        {"name": "judge_handling", "score": float(j["handling_ok"]), "label": "pass" if j["handling_ok"] else "fail",
         "explanation": j["reason"]},
        {"name": "judge_followups", "score": float(j["followups_ok"])},
        {"name": "judge_no_repeat", "score": float(not j["asked_twice"])},
        {"name": "judge_founder_heard", "score": float(not j["ignored_founder"])},
        {"name": "judge_natural", "score": float(j["natural_score"]), "label": f"{j['natural_score']}/5",
         "explanation": j["natural_reason"]},
        {"name": "judge_openers_varied", "score": float(j["openers_varied"])},
        {"name": "judge_result_correct", "score": float(not j["result_wrong"]),
         "label": f"{len(j['result_wrong'])} wrong", "explanation": "; ".join(j["result_wrong"])},
        {"name": "judge_result_complete", "score": float(not j["result_missing"]),
         "label": f"{len(j['result_missing'])} missing", "explanation": "; ".join(j["result_missing"])},
    ]


def summary(name: str, code: str, prompt: str):
    rows = [r for r in records.values() if "judge" in r and "rules" in r]
    print(f"\n=== {name}: {len(rows)} calls, code {code}, prompt {prompt}")
    for r in sorted(rows, key=lambda r: r["call"]["persona"]):
        c, j, rules = r["call"], r["judge"], {x["name"]: x for x in r["rules"]}
        print(f"\n[{c['persona']}] {c['seconds']}s, {len(c['latencies'])} turns, cost {c['cost']}, {c['ended_by']}")
        print(f"  latency {rules['latency_median']['label']}, <2s {rules['latency_under_2s']['label']}; "
              f"topics {rules['topics_covered']['label']}; {rules['max_two_questions']['label']}")
        print(f"  handling {'ok' if j['handling_ok'] else 'FAIL'}, follow-ups {'ok' if j['followups_ok'] else 'FAIL'}, "
              f"asked twice {j['asked_twice']}, ignored {j['ignored_founder']}, natural {j['natural_score']}/5, "
              f"openers varied {j['openers_varied']}")
        print(f"  patterns: {', '.join(j['ai_patterns']) or 'none'}")
        print(f"  result wrong: {j['result_wrong'] or '-'}\n  result missing: {j['result_missing'] or '-'}")
        print(f"  judge: {j['reason'][:300]}")
    path = RESULTS / f"eval_calls_{name}.json"
    path.write_text(json.dumps({"name": name, "code": code, "prompt": prompt,
                                "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nSaved: {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=f"calls-{time.strftime('%Y%m%d-%H%M')}")
    ap.add_argument("--personas", default=",".join(PERSONAS))
    ap.add_argument("--concurrency", type=int, default=2)
    a = ap.parse_args()
    names = a.personas.split(",")
    code, prompt = git_version(), prompt_fingerprint()   # fixed at start: the server runs this version
    examples = [{"input": {"persona": n}, "output": {"expect": PERSONAS[n]["expect"]}, "metadata": {"persona": n}}
                for n in names]

    async def go():
        from phoenix.client import AsyncClient
        px = AsyncClient(base_url=PHOENIX_URL)
        digest = hashlib.sha1(json.dumps([PERSONAS[n] for n in names], sort_keys=True).encode()).hexdigest()[:6]
        ds_name = f"mila-calls-{digest}"
        try:
            dataset = await px.datasets.get_dataset(dataset=ds_name)
        except Exception:  # noqa: BLE001
            dataset = await px.datasets.create_dataset(
                name=ds_name, inputs=[e["input"] for e in examples], outputs=[e["output"] for e in examples],
                metadata=[e["metadata"] for e in examples],
                dataset_description="Simulated founders for full calls (scripts/personas.py)")
        await px.experiments.run_experiment(
            dataset=dataset, task=call_task, evaluators=[call_rules, call_judge], experiment_name=a.name,
            experiment_description=f"code {code}, prompt {prompt}",
            experiment_metadata={"code": code, "prompt": prompt, "judge": JUDGE_MODEL},
            concurrency=a.concurrency, print_summary=False, timeout=900, retries=0)
        print(f"\nPhoenix: {PHOENIX_URL} -> Datasets -> {ds_name} -> Experiments -> {a.name}")
        await claude.close()

    asyncio.run(go())
    summary(a.name, code, prompt)


if __name__ == "__main__":
    main()
