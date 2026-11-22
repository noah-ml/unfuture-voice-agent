"""Semantic end-of-turn check (D46): is the founder done in content, or only pausing between sentences?

Runs next to the reply (no extra waiting when the answer is done). "Continues" -> the prepared reply waits for
confirmed silence like an unfinished sentence (D35/D39); if the founder goes on, it is dropped unheard.
Errors and slow answers count as "done" - the check may never stall a call.
"""
from anthropic import AsyncAnthropic

MODEL = "claude-haiku-5-5"
SYSTEM = (
    "Ein Startup-Gründer beantwortet am Telefon die Frage einer Analystin. Die Spracherkennung meldet gerade eine "
    "Pause nach einem vollständigen Satz. Entscheide: Ist seine Antwort inhaltlich abgeschlossen (FERTIG), oder "
    "spricht er wahrscheinlich gleich weiter (WEITER) – etwa weil er erst einen Teil der Frage beantwortet hat, "
    "eine Aufzählung oder Erklärung angefangen hat, mitten in einer Geschichte ist oder der Satz erkennbar etwas "
    "einleitet? Hat er die Frage beantwortet – bei zweiteiligen Fragen beide Teile –, ist es FERTIG, auch wenn die "
    "Antwort kurz oder vage ist. Antworte nur mit FERTIG oder WEITER."
)


async def founder_done(client: AsyncAnthropic, question: str, answer: str) -> bool:
    try:
        r = await client.messages.create(
            model=MODEL, max_tokens=5, system=SYSTEM, thinking={"type": "disabled"},
            messages=[{"role": "user", "content": f"Frage der Analystin: {question}\nAntwort bisher: {answer}"}])
        return not r.content[-1].text.strip().upper().startswith("WEITER")
    except Exception:  # noqa: BLE001 - never block a call on this check
        return True
