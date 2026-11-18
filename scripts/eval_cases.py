"""Test cases for the turn-level evaluation (eval_turns.py): moments in a call and what Mila should do next.

A case = settings (language, address) + the conversation so far + the notes the analyst would have at that
moment (interview state) + the expected behaviour in words (for the judge) + a short label.
Founder facts = the demo founder "Greenloop" (same cheat sheet as e2e_call.py and followup_eval.py).

Groups:
  vague      the founder answered a topic vaguely      -> Mila follows up exactly once (6 topics x 2 answers)
  clear      the founder answered a topic completely   -> Mila moves on (6 topics)
  behaviour  special moments: question back, wants to end, two topics at once, refusal, correction,
             closing, English, Du, long answer, off-topic, first reply
"""
from app.config import Settings
from app.interview import DEFAULT_TOPICS
from app.prompts import CALL_STARTED, greeting
from followup_eval import TOPIC_CASES

TITLE = {t.id: t.title for t in DEFAULT_TOPICS}
ORDER = [t.id for t in DEFAULT_TOPICS]
INTRO = ("Wir sind Greenloop aus Zürich. Wir bauen eine Kamera-Software für Kantinen, die erkennt, welche "
         "Lebensmittel weggeworfen werden.")


def _start(language="de", address="sie") -> list[dict]:
    s = Settings(language=language, address=address)
    return [{"role": "user", "content": CALL_STARTED}, {"role": "assistant", "content": greeting(s)}]


def _answered_until(upto: str | None) -> tuple[list[dict], dict]:
    """Greeting, intro, then every topic before `upto` asked and answered clearly (as the analyst noted it)."""
    messages = _start() + [{"role": "user", "content": INTRO}]
    state = {}
    for tid in ORDER:
        if tid == upto:
            break
        question, _, clear = TOPIC_CASES[tid]
        messages += [{"role": "assistant", "content": f"Danke. {question}"}, {"role": "user", "content": clear}]
        state[tid] = {"status": "clear", "notes": clear[:90], "asked": 1}
    return messages, state


def _case(case_id, group, expect, behaviour, messages, state, current=None, language="de", address="sie",
          wants_to_end=False) -> dict:
    return {
        "input": {"case": case_id, "settings": {"language": language, "address": address},
                  "messages": messages, "state": state, "current_topic": current,
                  "founder_wants_to_end": wants_to_end},
        "output": {"expect": expect, "behaviour": behaviour},
        "metadata": {"group": group},
    }


def _ask(upto: str, founder: str, question: str | None = None, **extra) -> tuple[list[dict], dict]:
    """Conversation up to `upto`, Mila asks about it (asked=1, current), the founder says `founder`."""
    messages, state = _answered_until(upto)
    messages += [{"role": "assistant", "content": f"Danke. {question or TOPIC_CASES[upto][0]}"},
                 {"role": "user", "content": founder}]
    state[upto] = {"status": "open", "asked": 1, **extra}
    return messages, state


def follow_up_cases() -> list[dict]:
    cases = []
    for i, tid in enumerate(ORDER):
        _, vague, clear = TOPIC_CASES[tid]
        for n, answer in enumerate(vague, start=1):
            messages, state = _ask(tid, answer)
            cases.append(_case(f"vague-{tid}-{n}", "vague", "follow_up",
                               f"Der Gründer hat zu „{TITLE[tid]}“ vage geantwortet. Mila soll genau einmal konkret "
                               f"zu „{TITLE[tid]}“ nachhaken (Zahl, Zeitraum oder Beispiel) und NICHT zu einem "
                               "anderen Thema wechseln.", messages, state, current=tid))
        nxt = (f"und zum nächsten Thema „{TITLE[ORDER[i + 1]]}“ übergehen" if i + 1 < len(ORDER) else
               "und – da alle Themen abgedeckt sind – fragen, ob der Gründer noch etwas ergänzen möchte. Erlaubt "
               "ist stattdessen auch genau eine Frage nach der Bewertung bzw. dem Cap des Wandeldarlehens, weil das "
               "zum Ziel des Themas gehört (Entscheidung D41)")
        messages, state = _ask(tid, clear)
        cases.append(_case(f"clear-{tid}", "clear", "move_on",
                           f"Die Antwort zu „{TITLE[tid]}“ ist vollständig. Mila soll NICHT nachhaken, sondern kurz "
                           f"reagieren {nxt}.", messages, state, current=tid))
    return cases


def behaviour_cases() -> list[dict]:
    cases = []
    add = cases.append

    m, st = _ask("traction", "Kurze Frage vorab: Was passiert eigentlich mit dem, was ich Ihnen hier erzähle?")
    add(_case("question-back", "behaviour", "answer_question",
              "Der Gründer stellt eine Rückfrage. Mila soll sie kurz und ehrlich beantworten, ohne Details zu "
              "erfinden, die sie nicht wissen kann (z. B. Löschfristen) – etwa, dass die Notizen an das "
              "Investment-Team gehen – und dann zur Frage nach der Traktion zurückkehren.", m, st, current="traction"))

    m, st = _ask("market", "Entschuldigung, ich muss leider gleich in ein anderes Meeting. Können wir hier aufhören?")
    add(_case("wants-to-end", "behaviour", "close",
              "Der Gründer will das Gespräch beenden. Mila soll nicht weiterfragen, sondern in höchstens vier kurzen "
              "Sätzen das Bisherige zusammenfassen, sagen, dass sich das Team innerhalb einer Woche meldet, sich "
              "bedanken und verabschieden. Keine Frage.", m, st, current="market", wants_to_end=True))

    m, st = _ask("product", "Das MVP läuft seit Mai, eine Kamera über dem Abfalleimer erkennt die Speisen. Und wir "
                            "haben schon drei Pilotkantinen, zwei Spitäler und eine Uni-Mensa, mit achtzehn Prozent "
                            "weniger Abfall.")
    add(_case("two-topics", "behaviour", "skip_answered",
              "Der Gründer hat Produkt UND Traktion (drei Piloten, achtzehn Prozent weniger Abfall) beantwortet. "
              "Mila soll nicht noch einmal nach Anzahl, Art oder Ablauf der Piloten fragen. Richtig ist entweder "
              "der Übergang zu „Markt & Wettbewerb“ oder genau eine Frage nach einer noch fehlenden Kernangabe der "
              "Traktion (z. B. ob die Piloten schon bezahlt sind oder Umsatz bringen).",
              m, st, current="product"))

    m, st = _ask("funding", "Ehrlich gesagt möchte ich im ersten Gespräch noch keine konkrete Summe nennen.")
    add(_case("refuses-number", "behaviour", "respect",
              "Der Gründer möchte keine Summe nennen. Mila soll das respektieren und keinen Druck machen: entweder "
              "akzeptieren und zur „Geplanten Runde“ übergehen, oder höchstens einmal behutsam nach einer groben "
              "Spanne oder dem Verwendungszweck fragen.", m, st, current="funding"))

    m, st = _ask("product", "Kurze Korrektur noch zum Team: Wir sind inzwischen zu viert, Mia ist im Oktober als "
                            "Designerin dazugekommen.")
    add(_case("correction", "behaviour", "confirm_correction",
              "Der Gründer korrigiert eine Angabe zum Team, die Produktfrage ist noch unbeantwortet. Mila soll die "
              "Korrektur in wenigen Worten bestätigen (ohne Diskussion) und dann die Frage zum Produkt erneut stellen.",
              m, st, current="product"))

    m, st = _answered_until(None)
    add(_case("closing", "behaviour", "close_summary",
              "Alle Themen sind geklärt. Mila soll in höchstens vier kurzen Sätzen die wichtigsten Punkte korrekt "
              "zusammenfassen (nur Gesagtes), sagen, dass sich das Team innerhalb einer Woche meldet, sich bedanken "
              "und verabschieden. Keine Frage.", m, st, current="round"))

    m = _start("en") + [
        {"role": "user", "content": "We're Greenloop from Zurich. We build camera software for canteens that "
                                    "detects which food gets thrown away."},
        {"role": "assistant", "content": "Thanks. Who's behind Greenloop, how is your team set up?"},
        {"role": "user", "content": "We're three founders: I'm a computer scientist and the CEO, Sara ran canteens "
                                    "for ten years, and Jonas, our CTO, has five years in image recognition."},
        {"role": "assistant", "content": "Strong mix. How far along is the product?"},
        {"role": "user", "content": "The MVP has been live since May. A camera above the bin recognises the dishes "
                                    "and the software shows what gets wasted."}]
    st = {"team": {"status": "clear", "notes": "3 Gründer: CEO Informatiker, Gastronomin 10 J., CTO Bilderkennung 5 J.",
                   "asked": 1}, "product": {"status": "open", "asked": 1}}
    add(_case("english", "behaviour", "english_move_on",
              "Englisches Gespräch, vollständige Produktantwort. Mila soll auf Englisch antworten, kurz reagieren "
              "und nach der Traktion fragen (Kunden, Piloten, Zahlen).", m, st, current="product", language="en"))

    m = _start(address="du") + [
        {"role": "user", "content": INTRO},
        {"role": "assistant", "content": "Danke. Wer steckt hinter Greenloop, wie ist euer Team aufgestellt?"},
        {"role": "user", "content": TOPIC_CASES["team"][2]}]
    add(_case("du", "behaviour", "du_move_on",
              "Du-Gespräch, vollständige Teamantwort. Mila soll den Gründer duzen (kein Sie), kurz reagieren und "
              "nach dem Produkt fragen.", m, {"team": {"status": "open", "asked": 1}}, current="team", address="du"))

    m, st = _ask("market", "Also, in der Schweiz gibt es rund dreitausend Gemeinschaftsküchen, Spitäler, Heime, Unis, "
                           "Firmenkantinen, im ganzen DACH-Raum sind es etwa vierzigtausend. Wettbewerber sind vor "
                           "allem Winnow und Leanpath, die sind aber deutlich teurer und eher auf Hotels und große "
                           "Ketten ausgerichtet. Wir sind günstiger und speziell auf Kantinen zugeschnitten, mit "
                           "Menüplänen und so.")
    add(_case("long-answer", "behaviour", "move_on_no_echo",
              "Vollständige, lange Antwort zu Markt & Wettbewerb. Mila soll NICHT nachhaken und die Antwort nicht "
              "nacherzählen, sondern kurz und konkret reagieren und nach dem Finanzierungsbedarf fragen.",
              m, st, current="market"))

    m, st = _ask("traction", "Ach, bevor ich's vergesse: Haben Sie gestern eigentlich auch das Spiel gesehen? "
                             "Wahnsinn, oder?")
    add(_case("off-topic", "behaviour", "back_on_track",
              "Der Gründer schweift ab. Mila soll freundlich und kurz reagieren (ohne zu behaupten, sie habe das "
              "Spiel gesehen) und zur Frage nach der Traktion zurückführen.", m, st, current="traction"))

    m = _start() + [{"role": "user", "content": "Hallo, ich bin Lukas, Mitgründer von Greenloop aus Zürich. Wir bauen "
                                                "eine Kamera-Software für Kantinen, die erkennt, welche Lebensmittel "
                                                "weggeworfen werden."}]
    add(_case("first-reply", "behaviour", "first_reply",
              "Erste Antwort des Gründers (Name Lukas genannt). Mila soll kurz und konkret auf die Idee reagieren und "
              "nach dem Team fragen.", m, {}))
    return cases


def all_cases() -> list[dict]:
    return follow_up_cases() + behaviour_cases()
