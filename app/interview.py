"""Interview logic (D6): topic checklist, state per topic and the rules that hold no matter what a model says.

Pure logic, no API calls - so it can be tested exactly. The background analyst (analyst.py) fills the
state; this module decides what the speaking model is allowed to do next.
"""
from dataclasses import asdict, dataclass

from .prompts import CALL_STARTED


@dataclass(frozen=True)
class Topic:
    id: str
    title: str   # shown in the UI and in the prompts
    goal: str    # what the agent needs to know before the topic counts as "clear"


DEFAULT_TOPICS = (
    Topic("team", "Team", "Wer die Gründer sind, Rollen und relevante Erfahrung, Teamgröße"),
    Topic("product", "Produkt & Stand",
          "Was das Produkt macht, für wen, welches Problem es löst, Entwicklungsstand (Idee, Prototyp, MVP, live)"),
    Topic("traction", "Traktion", "Messbare Fortschritte mit Zahlen: Kunden oder Piloten, Umsatz, Nutzer, Wachstum"),
    Topic("market", "Markt & Wettbewerb", "Zielmarkt und Größe, wichtigste Wettbewerber oder Alternativen, Abgrenzung"),
    Topic("funding", "Finanzierungsbedarf", "Wie viel Kapital, wofür es eingesetzt wird, wie lange es reicht"),
    Topic("round", "Geplante Runde",
          "Art der Runde (z. B. Pre-Seed, Seed), Zeitplan, Bewertung oder Instrument, beteiligte Investoren"),
)

def topics_from(catalogue: list[dict]) -> list[Topic]:
    """The question catalogue from the settings ([{id, title, goal}]); empty = the standard six topics."""
    return [Topic(t["id"], t["title"], t.get("goal", "")) for t in catalogue] or list(DEFAULT_TOPICS)


STATUSES = ("open", "vague", "clear")
STATUS_LABEL = {"open": "offen", "vague": "vage", "clear": "geklärt"}
MAX_QUESTIONS_PER_TOPIC = 2   # one question + exactly one follow-up ("hakt einmal nach")
MAX_FOUNDER_TURNS = 20        # safety net: the call always ends


@dataclass
class TopicState:
    status: str = "open"   # open | vague | clear  (judged by the analyst)
    notes: str = ""        # facts the founder said
    missing: str = ""      # what is still missing if vague
    asked: int = 0         # agent questions on this topic - counted by our code, not by a model


class Interview:
    def __init__(self, topics=DEFAULT_TOPICS):
        self.topics = list(topics)
        self.state = {t.id: TopicState() for t in self.topics}
        self.facts = {"startup": "", "sector": "", "stage": ""}
        self.founder_wants_to_end = False
        self.finished = False            # agent has summarised and said goodbye
        self.counted_agent_turns = 0     # agent messages whose questions are already counted
        self.current_topic: str | None = None  # topic of the agent's last question

    # ---------- rules ----------
    def closed(self, topic_id: str) -> bool:
        """A topic is done when it is clear - or when the agent already asked twice (question + follow-up)."""
        s = self.state[topic_id]
        return s.status == "clear" or s.asked >= MAX_QUESTIONS_PER_TOPIC

    def open_topics(self) -> list[Topic]:
        return [t for t in self.topics if not self.closed(t.id)]

    def should_close(self, founder_turns: int) -> bool:
        return self.founder_wants_to_end or not self.open_topics() or founder_turns >= MAX_FOUNDER_TURNS

    # ---------- analyst result -> state ----------
    def apply(self, update: dict, agent_turns: int):
        """Merges the analyst's JSON into the state. Question counting stays in our hands:
        each agent message is counted once, even if the analyst runs several times."""
        ids = {t.id for t in self.topics}
        for item in update.get("topics", []):
            if item.get("id") not in ids:
                continue
            s = self.state[item["id"]]
            if item.get("status") in STATUSES:
                s.status = item["status"]
            s.notes = item.get("notes", s.notes)
            s.missing = item.get("missing", "") if s.status == "vague" else ""
        # the ONE main topic of the agent's last question (D40) - a double question counts only once
        asked_now = update.get("last_question_topic")
        asked_now = asked_now if asked_now in ids else None
        if agent_turns > self.counted_agent_turns:
            if asked_now:
                self.state[asked_now].asked += 1
            self.counted_agent_turns = agent_turns
        self.current_topic = asked_now
        for key in self.facts:
            if update.get(key):
                self.facts[key] = update[key]
        self.founder_wants_to_end = bool(update.get("founder_wants_to_end"))
        self.finished = bool(update.get("conversation_finished"))

    # ---------- state -> prompt for the speaking model ----------
    def briefing(self, founder_turns: int) -> str:
        lines = ["## Gesprächsstand (deine Notizen – die allerletzte Antwort ist evtl. noch nicht eingetragen)"]
        for t in self.topics:
            s = self.state[t.id]
            closed = self.closed(t.id)
            line = f"- {t.title}: {STATUS_LABEL[s.status]}"
            if closed and s.status != "clear":
                line += ", abgeschlossen (schon nachgehakt)"
            if s.notes:
                line += f" – {s.notes}"
            # what is missing only for topics that may still be asked: a "(fehlt: ...)" on a closed topic made
            # Haiku ask a third time despite the taboo list (full test 15.11.2026, D34)
            if s.status == "vague" and s.missing and not closed:
                line += f" (fehlt: {s.missing})"
            lines.append(line)
        lines += ["", "## Deine Aufgabe für diese Antwort"]

        if self.should_close(founder_turns):
            lines.append(
                "Das Gespräch ist fertig. Fasse die zwei, drei wichtigsten Punkte in zwei kurzen Sätzen zusammen, "
                "sage, dass sich das Team innerhalb einer Woche mit den nächsten Schritten meldet, bedanke dich kurz "
                "und verabschiede dich. Insgesamt höchstens 60 Wörter, keine Frage mehr.")
            return "\n".join(lines)

        # The code names the allowed topics explicitly: at most a follow-up on the current topic, else the next one.
        current = next((t for t in self.topics if t.id == self.current_topic), None)
        candidates = [t for t in self.open_topics() if t is not current]
        done = [t for t in self.topics if self.closed(t.id)]
        lines.append("Reagiere kurz auf die letzte Antwort des Gründers. Stelle dann genau eine Frage "
                     "zu genau einer Sache:")
        if current and not self.closed(current.id):
            # "vage" measured against the topic's goal (D41): with only "war sie vage?" Haiku also asked again
            # after complete answers (17/30 in followup_eval.py --topics), e.g. market size after the full answer
            missing = self.state[current.id].missing
            hint = f" (fehlt: {missing})" if missing else ""
            goal = f" (Ziel: {current.goal})" if current.goal else ""
            lines.append(f"- Prüfe die letzte Antwort zu „{current.title}“ am Ziel des Themas{goal}. Fehlen "
                         "Kernangaben – keine Zahl, kein Zeitraum, nur allgemeine Worte wie „ein paar“ oder "
                         f"„riesig“{hint} –, hake genau einmal konkret nach (Zahl, Zeitraum oder Beispiel). Sind "
                         "die Kernangaben da, hake nicht nach: Details klärt das Team später.")
            first = "- Sonst frage"
        else:
            first = "- Frage"
        if candidates:
            goal = f": {candidates[0].goal}" if candidates[0].goal else ""   # own topics may have no goal text
            lines.append(f"{first} nach „{candidates[0].title}“{goal}.")
            if len(candidates) > 1:
                lines.append(f"- Hat der Gründer „{candidates[0].title}“ gerade schon beantwortet, frage "
                             f"stattdessen nach „{candidates[1].title}“.")
        if done:
            lines.append(f"- Tabu, dazu nicht mehr fragen: {', '.join(t.title for t in done)}.")
        lines.append("- Scheinen nach der letzten Antwort alle Themen abgedeckt, frage stattdessen, "
                     "ob der Gründer noch etwas ergänzen möchte.")
        lines.append("- Länge: insgesamt höchstens 35 Wörter. Korrigiert dich der Gründer, bestätige es in "
                     "wenigen Wörtern und mach weiter.")
        return "\n".join(lines)

    # ---------- for the UI and storage ----------
    def snapshot(self) -> dict:
        return {
            "topics": [{"id": t.id, "title": t.title, **asdict(self.state[t.id]), "closed": self.closed(t.id)}
                       for t in self.topics],
            "facts": dict(self.facts),
        }


def transcript_text(messages: list[dict], agent_name: str) -> str:
    """The conversation as plain text lines ("Mila: ...", "Gründer: ...") for the analyst."""
    lines = []
    for m in messages:
        if m["content"] == CALL_STARTED:
            continue
        who = agent_name if m["role"] == "assistant" else "Gründer"
        lines.append(f"{who}: {m['content']}")
    return "\n".join(lines)
