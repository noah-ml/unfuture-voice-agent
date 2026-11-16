"""The slow path (D6): a background analyst (Claude Sonnet) that nobody waits for.

1. analyze()     after every agent reply: reads the whole conversation, returns the topic state as JSON
                 (structured output = the answer is guaranteed to match our schema).
2. save_result() at the end: Claude calls the tool `save_result` with the structured result (tool calling).

Both requests use the server-side refusal fallback: if Sonnet's safety filter wrongly declines,
the API re-runs the request on a fallback model instead of returning nothing.
"""
import json
import logging

from anthropic import AsyncAnthropic

from .config import Settings
from .interview import STATUSES, Interview, transcript_text

log = logging.getLogger("analyst")

FALLBACK = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}

ANALYST_SYSTEM = (
    "Du protokollierst ein Erstgespräch zwischen einer KI-Analystin und einem Startup-Gründer. "
    "Bewerte jedes Thema nur anhand dessen, was der Gründer gesagt hat:\n"
    "- open: noch nichts Relevantes gesagt\n"
    "- vague: etwas gesagt, aber Kerninformationen fehlen (z. B. keine Zahlen, kein Zeitraum)\n"
    "- clear: genug für ein belastbares Bild\n"
    "notes: die Fakten des Gründers in wenigen Stichworten – nichts erfinden, nichts bewerten. "
    "missing: was bei 'vague' noch fehlt, sonst leer.\n"
    "last_question_topic: das EINE Hauptthema der LETZTEN Frage der Analystin. Fragt sie nach zwei Dingen "
    "(z. B. 'Wie weit ist das Produkt, und läuft es schon irgendwo?'), das Thema, um das es zuerst bzw. "
    "hauptsächlich geht. 'none', wenn sie nichts gefragt hat.\n"
    "founder_wants_to_end: true, wenn der Gründer das Gespräch beenden möchte.\n"
    "conversation_finished: true, wenn die Analystin zusammengefasst und sich verabschiedet hat.\n"
    "startup, sector, stage: Name, Branche und Phase des Startups, soweit genannt, sonst leer."
)


def update_schema(topic_ids: list[str]) -> dict:
    topic = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "enum": topic_ids},
            "status": {"type": "string", "enum": list(STATUSES)},
            "notes": {"type": "string"},
            "missing": {"type": "string"},
        },
        "required": ["id", "status", "notes", "missing"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "topics": {"type": "array", "items": topic},
            # ONE main topic per question (D40): a double question counted for both topics closed traction
            # before its real question -> no follow-up on "ein paar Kunden"
            "last_question_topic": {"type": "string", "enum": [*topic_ids, "none"]},
            "startup": {"type": "string"},
            "sector": {"type": "string"},
            "stage": {"type": "string"},
            "founder_wants_to_end": {"type": "boolean"},
            "conversation_finished": {"type": "boolean"},
        },
        "required": ["topics", "last_question_topic", "startup", "sector", "stage",
                     "founder_wants_to_end", "conversation_finished"],
        "additionalProperties": False,
    }


def _topic_list(interview: Interview) -> str:
    return "\n".join(f"- {t.id} ({t.title}): {t.goal}" for t in interview.topics)


async def analyze(client: AsyncAnthropic, settings: Settings, interview: Interview,
                  messages: list[dict], usage=None) -> dict | None:
    prompt = (f"Themen:\n{_topic_list(interview)}\n\n"
              f"Gespräch bisher:\n{transcript_text(messages, settings.agent_name)}")
    response = await client.beta.messages.create(
        model=settings.analyst_model, max_tokens=4000, system=ANALYST_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "low",
                       "format": {"type": "json_schema", "schema": update_schema([t.id for t in interview.topics])}},
        **FALLBACK)
    if usage is not None:
        usage.add_claude("analyst", response.model, response.usage)
    if response.stop_reason in ("refusal", "max_tokens"):
        log.warning("analyst returned no usable state (%s)", response.stop_reason)
        return None
    text = next((b.text for b in response.content if b.type == "text"), "")
    return json.loads(text)


SAVE_RESULT_TOOL = {
    "name": "save_result",
    "description": "Speichert das strukturierte Ergebnis eines Startup-Erstgesprächs in der Datenbank.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "startup": {"type": "string", "description": "Name des Startups"},
            "sector": {"type": "string", "description": "Branche, z. B. FoodTech, B2B SaaS, HealthTech"},
            "stage": {"type": "string", "description": "Phase/Entwicklungsstand, z. B. Idee, Pilot, MVP, Umsatz"},
            "team": {"type": "string"},
            "product": {"type": "string"},
            "traction": {"type": "string"},
            "market": {"type": "string", "description": "Markt und Wettbewerb"},
            "funding_need": {"type": "string", "description": "Betrag und Verwendung"},
            "round": {"type": "string", "description": "Art der Runde, Zeitplan, Investoren"},
            "further_topics": {"type": "string",
                               "description": "Ergebnisse zu eigenen Themen aus dem Fragenkatalog (je Thema: "
                                              "Titel und Ergebnis); „keine“, wenn es keine gab"},
            "open_points": {"type": "array", "items": {"type": "string"},
                            "description": "Was vage oder offen geblieben ist"},
            "next_step": {"type": "string", "description": "Empfohlener nächster Schritt für das Investment-Team"},
            "summary": {"type": "string", "description": "Zusammenfassung in 3 bis 5 Sätzen"},
        },
        "required": ["startup", "sector", "stage", "team", "product", "traction", "market", "funding_need",
                     "round", "further_topics", "open_points", "next_step", "summary"],
        "additionalProperties": False,
    },
}

RESULT_SYSTEM = (
    "Du bist Analyst bei einem Startup-Investor. Werte das Erstgespräch aus und speichere das Ergebnis, "
    "indem du das Tool save_result genau einmal aufrufst. Nutze nur, was der Gründer gesagt hat; "
    "Unbekanntes trägst du als „nicht genannt“ ein. Felder zu Themen, die nicht im Fragenkatalog dieses "
    "Gesprächs standen, füllst du mit „nicht abgefragt“. Schreibe knapp und sachlich auf Deutsch – "
    "auch wenn das Gespräch auf Englisch war."
)

# result fields that belong to the standard topics; any other topic in the catalogue is an "own topic"
STANDARD_FIELDS = {"team": "team", "product": "product", "traction": "traction", "market": "market",
                   "funding": "funding_need", "round": "round"}


async def save_result(client: AsyncAnthropic, settings: Settings, interview: Interview,
                      messages: list[dict], usage=None) -> dict | None:
    """Claude decides the field values and calls the tool; our code then executes it (stores the result)."""
    notes = "\n".join(f"- {t['title']}: {t['status']} – {t['notes']}" for t in interview.snapshot()["topics"])
    own = [t.title for t in interview.topics if t.id not in STANDARD_FIELDS]
    catalogue = ", ".join(t.title for t in interview.topics)
    prompt = (f"Fragenkatalog dieses Gesprächs: {catalogue}.\n"
              f"Eigene Themen (gehören in further_topics): {', '.join(own) if own else 'keine'}.\n\n"
              f"Notizen aus dem Gespräch:\n{notes}\n\n"
              f"Vollständiges Gespräch:\n{transcript_text(messages, settings.agent_name)}\n\n"
              "Speichere jetzt das Ergebnis mit save_result.")
    response = await client.beta.messages.create(
        model=settings.analyst_model, max_tokens=4000, system=RESULT_SYSTEM, tools=[SAVE_RESULT_TOOL],
        messages=[{"role": "user", "content": prompt}], output_config={"effort": "low"}, **FALLBACK)
    if usage is not None:
        usage.add_claude("result", response.model, response.usage)
    for block in response.content:
        if block.type == "tool_use" and block.name == "save_result":
            return apply_catalogue(dict(block.input), interview)
    log.warning("save_result was not called (stop_reason=%s)", response.stop_reason)
    return None


def apply_catalogue(result: dict, interview: Interview) -> dict:
    """Fields of topics that were not in this call's catalogue are set by our code, not left to the model
    (in the test it wrote "nicht genannt" instead of "nicht abgefragt")."""
    asked = {t.id for t in interview.topics}
    for topic_id, key in STANDARD_FIELDS.items():
        if topic_id not in asked:
            result[key] = "nicht abgefragt"
    if not any(t.id not in STANDARD_FIELDS for t in interview.topics):
        result["further_topics"] = "keine"
    return result
