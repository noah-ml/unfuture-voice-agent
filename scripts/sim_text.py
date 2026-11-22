"""Whole conversations as text only: Mila (app prompt + briefing) <-> persona founder (Haiku) + real analyst.

No speech, no turn-taking - so it measures only the prompt: opener variety over a whole call, coverage, the
call-level judge (eval_calls.call_judge) and the stored result. A few cents per conversation.
Run: .venv\\Scripts\\python scripts\\sim_text.py [--personas lukas,petra,tobias,david] [--runs 1]
"""
import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from anthropic import AsyncAnthropic  # noqa: E402

from app.analyst import analyze, save_result  # noqa: E402
from app.config import Settings  # noqa: E402
from app.interview import Interview  # noqa: E402
from app.llm import thinking_params  # noqa: E402
from app.prompts import CALL_STARTED, greeting, system_prompt  # noqa: E402
from eval_calls import call_judge  # noqa: E402
from eval_turns import prompt_fingerprint  # noqa: E402
from personas import PERSONAS, founder_prompt  # noqa: E402

claude = AsyncAnthropic(max_retries=5)


def opener(text: str) -> str:
    return text.split()[0].strip(",.!?").lower() if text.split() else ""


async def conversation(name: str) -> dict:
    s = Settings(**PERSONAS[name]["settings"])
    iv, founder_sys = Interview(), founder_prompt(name)
    messages = [{"role": "user", "content": CALL_STARTED}, {"role": "assistant", "content": greeting(s)}]
    for turn in range(1, 21):
        founder_view = [{"role": "user" if m["role"] == "assistant" else "assistant", "content": m["content"]}
                        for m in messages[1:]]
        r = await claude.messages.create(model="claude-haiku-5-5", max_tokens=300, system=founder_sys,
                                         messages=founder_view, thinking={"type": "disabled"})
        messages.append({"role": "user", "content": r.content[-1].text.strip()})
        closing = iv.should_close(turn)
        r = await claude.messages.create(model=s.llm_model, max_tokens=1024, messages=messages,
                                         system=system_prompt(s, iv.briefing(turn)), **thinking_params(s.llm_model))
        messages.append({"role": "assistant", "content": r.content[-1].text.strip()})
        if closing:
            break
        iv.apply(await analyze(claude, s, iv, messages) or {}, sum(m["role"] == "assistant" for m in messages))
    result = await save_result(claude, s, iv, messages)
    mila = [m["content"] for m in messages[3:] if m["role"] == "assistant"]   # without greeting
    firsts = [opener(m) for m in mila]
    return {"persona": name, "run": name, "result": result, "topics": iv.snapshot()["topics"],
            "transcript": [{"who": "mila" if m["role"] == "assistant" else "founder", "text": m["content"]}
                           for m in messages[1:]],
            "openers": firsts, "same_as_previous": sum(a == b for a, b in zip(firsts, firsts[1:])),
            "top_opener_share": Counter(firsts).most_common(1)[0][1] / len(firsts) if firsts else 0}


async def main(names: list[str], runs: int):
    calls = await asyncio.gather(*[conversation(n) for n in names for _ in range(runs)])
    print(f"prompt {prompt_fingerprint()}")
    for c in calls:
        j = await call_judge(c, {"expect": PERSONAS[c["persona"]]["expect"]})
        v = {x["name"]: x for x in j}
        print(f"\n[{c['persona']}] {len(c['openers'])} replies, openers: {' '.join(c['openers'])}")
        print(f"  same opener twice in a row: {c['same_as_previous']}, top opener share {c['top_opener_share']:.0%}, "
              f"asked: {[(t['id'], t['asked']) for t in c['topics']]}")
        print("  judge: " + ", ".join(f"{k.removeprefix('judge_')} {x['label'] if 'label' in x else x['score']}"
                                      for k, x in v.items()))
        print(f"  {v['judge_handling']['explanation'][:240]}")
    out = ROOT / "scripts" / "results" / f"sim_text_{prompt_fingerprint()}.json"
    out.write_text(json.dumps(calls, ensure_ascii=False, indent=1), encoding="utf-8")
    await claude.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--personas", default="lukas,petra,tobias,david")
    ap.add_argument("--runs", type=int, default=1)
    a = ap.parse_args()
    asyncio.run(main(a.personas.split(","), a.runs))
