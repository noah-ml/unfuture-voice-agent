from app.interview import Interview, transcript_text
from app.prompts import CALL_STARTED


def update(**statuses):
    """Analyst-style update: update(team="clear", traction="vague", question=["traction"])."""
    question = statuses.pop("question", [])   # list for readability; the analyst reports only the main topic
    return {"topics": [{"id": k, "status": v, "notes": f"Notiz {k}", "missing": "Zahlen"} for k, v in statuses.items()],
            "last_question_topic": question[0] if question else "none", "startup": "Greenloop", "sector": "", "stage": "",
            "founder_wants_to_end": False, "conversation_finished": False}


def test_new_interview_has_all_topics_open():
    iv = Interview()
    assert [t.id for t in iv.open_topics()] == ["team", "product", "traction", "market", "funding", "round"]
    assert not iv.should_close(founder_turns=0)


def test_clear_topics_are_closed_and_not_asked_again():
    iv = Interview()
    iv.apply(update(team="clear", product="clear"), agent_turns=1)
    assert [t.id for t in iv.open_topics()][:1] == ["traction"]
    assert "Tabu, dazu nicht mehr fragen: Team, Produkt & Stand." in iv.briefing(2)


def test_follow_up_only_once_then_topic_is_closed_even_if_still_vague():
    iv = Interview()
    iv.apply(update(traction="vague", question=["traction"]), agent_turns=1)   # first question
    assert not iv.closed("traction")
    iv.apply(update(traction="vague", question=["traction"]), agent_turns=2)   # the one follow-up
    assert iv.closed("traction")
    assert iv.state["traction"].status == "vague"


def test_each_agent_message_is_counted_once_even_if_analysed_twice():
    iv = Interview()
    iv.apply(update(question=["market"]), agent_turns=3)
    iv.apply(update(question=["market"]), agent_turns=3)   # same agent message again
    assert iv.state["market"].asked == 1


def test_briefing_names_next_topic_and_missing_info():
    iv = Interview()
    iv.apply(update(team="clear", product="vague"), agent_turns=1)
    text = iv.briefing(founder_turns=2)
    assert "Produkt & Stand: vage – Notiz product (fehlt: Zahlen)" in text
    assert "- Frage nach „Produkt & Stand“" in text


def test_follow_up_is_offered_only_for_the_current_topic():
    iv = Interview()
    iv.apply(update(team="clear", traction="vague", question=["traction"]), agent_turns=1)
    text = iv.briefing(founder_turns=2)
    assert "Prüfe die letzte Antwort zu „Traktion“ am Ziel des Themas (Ziel: Messbare Fortschritte" in text
    assert "(fehlt: Zahlen) –, hake genau einmal konkret nach" in text
    assert "Sind die Kernangaben da, hake nicht nach" in text   # D41: no extra question after a complete answer
    assert "- Sonst frage nach „Produkt & Stand“" in text


def test_after_the_follow_up_the_current_topic_is_taboo():
    iv = Interview()
    iv.apply(update(traction="vague", question=["traction"]), agent_turns=1)
    iv.apply(update(traction="vague", question=["traction"]), agent_turns=2)
    text = iv.briefing(founder_turns=3)
    assert "hake genau einmal" not in text
    assert "- Frage nach „Team“" in text
    assert "Tabu, dazu nicht mehr fragen: Traktion." in text


def test_closing_when_all_topics_done_or_founder_wants_to_end():
    iv = Interview()
    iv.apply(update(team="clear", product="clear", traction="clear", market="clear", funding="clear",
                    round="clear"), agent_turns=5)
    assert iv.should_close(founder_turns=6)
    assert "verabschiede dich" in iv.briefing(6)
    iv2 = Interview()
    iv2.apply({**update(), "founder_wants_to_end": True}, agent_turns=1)
    assert iv2.should_close(founder_turns=1)


def test_safety_net_closes_after_many_turns():
    assert Interview().should_close(founder_turns=20)


def test_transcript_text_uses_names_and_skips_placeholder():
    msgs = [{"role": "user", "content": CALL_STARTED}, {"role": "assistant", "content": "Hallo!"},
            {"role": "user", "content": "Hi."}]
    assert transcript_text(msgs, "Mila") == "Mila: Hallo!\nGründer: Hi."


def test_closed_vague_topic_shows_no_missing_info_so_it_is_not_asked_again():
    iv = Interview()
    iv.apply(update(market="vague", question=["market"]), agent_turns=1)
    assert "Markt & Wettbewerb: vage – Notiz market (fehlt: Zahlen)" in iv.briefing(1)   # still open: hint shown
    iv.apply(update(market="vague", question=["market"]), agent_turns=2)                # follow-up done -> closed
    briefing = iv.briefing(2)
    assert "Markt & Wettbewerb: vage, abgeschlossen (schon nachgehakt)" in briefing
    assert "fehlt: Zahlen" not in briefing.split("## Deine Aufgabe")[0]                # no invitation to ask again


def test_double_question_counts_only_for_its_main_topic():
    """D40: "Wie weit ist das Produkt, und läuft es schon irgendwo?" must not use up traction's follow-up."""
    iv = Interview()
    iv.apply(update(product="clear", traction="vague", question=["product", "traction"]), agent_turns=1)
    assert (iv.state["product"].asked, iv.state["traction"].asked) == (1, 0)
    iv.apply(update(traction="vague", question=["traction"]), agent_turns=2)   # the real traction question
    assert not iv.closed("traction")                                          # the follow-up is still allowed
    assert "Prüfe die letzte Antwort zu „Traktion“" in iv.briefing(founder_turns=2)
