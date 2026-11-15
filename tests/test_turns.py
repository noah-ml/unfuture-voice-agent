from app.stt import TurnAssembler


def result(text, is_final=False, speech_final=False, end=None):
    words = [{"word": w, "start": 0.0, "end": end} for w in text.split()] if end is not None else []
    return {"type": "Results", "is_final": is_final, "speech_final": speech_final,
            "channel": {"alternatives": [{"transcript": text, "words": words}]}}


def test_interim_results_only_update_the_live_text():
    t = TurnAssembler()
    events = t.feed(result("wir sind"))
    assert [(e.kind, e.text) for e in events] == [("interim", "wir sind")]


def test_speech_final_ends_the_turn_with_all_final_pieces():
    t = TurnAssembler()
    t.feed(result("Wir sind Greenloop.", is_final=True, end=1.2))
    events = t.feed(result("Aus Zürich.", is_final=True, speech_final=True, end=2.5))
    assert [(e.kind, e.text, e.speech_end) for e in events] == [
        ("turn_end", "Wir sind Greenloop. Aus Zürich.", 2.5)]


def test_pause_after_unfinished_sentence_ends_the_turn_marked_incomplete():
    t = TurnAssembler()   # D35: answer is prepared at once, the session holds its sound until longer silence
    events = t.feed(result("meine Mitgründerin kommt aus der Gast", is_final=True, speech_final=True, end=2.0))
    assert [(e.kind, e.text, e.complete) for e in events] == [
        ("turn_end", "meine Mitgründerin kommt aus der Gast", False)]
    events = t.feed(result("Gastronomie.", is_final=True, speech_final=True, end=3.1))
    assert [(e.kind, e.text, e.complete) for e in events] == [("turn_end", "Gastronomie.", True)]


def test_finished_sentence_is_complete():
    t = TurnAssembler()
    events = t.feed(result("Wir sind zu dritt.", is_final=True, speech_final=True, end=1.0))
    assert [(e.kind, e.complete, e.via) for e in events] == [("turn_end", True, "speech_final")]


def test_utterance_end_closes_an_unfinished_sentence_as_incomplete():
    t = TurnAssembler()   # Mac test: "... ich bringe Erfahrung in" (thinking pause) - no speech_final came
    t.feed(result("ich bringe Erfahrung in", is_final=True, end=1.0))
    events = t.feed({"type": "UtteranceEnd", "last_word_end": 1.0})
    assert [(e.kind, e.text, e.complete, e.via) for e in events] == [
        ("turn_end", "ich bringe Erfahrung in", False, "utterance_end")]


def test_watchdog_close_counts_as_complete():
    t = TurnAssembler()   # it has already waited long enough
    t.feed(result("und dann haben wir", is_final=True, end=1.0))
    assert [(e.via, e.complete) for e in t.force_close()] == [("watchdog", True)]


def test_utterance_end_closes_a_turn_when_speech_final_never_came():
    t = TurnAssembler()
    t.feed(result("Wir sind zu dritt.", is_final=True, end=3.0))
    events = t.feed({"type": "UtteranceEnd", "last_word_end": 3.0})
    assert [(e.kind, e.text) for e in events] == [("turn_end", "Wir sind zu dritt.")]


def test_nothing_happens_without_words():
    t = TurnAssembler()
    assert t.feed(result("", is_final=True, speech_final=True)) == []
    assert t.feed({"type": "UtteranceEnd", "last_word_end": 1.0}) == []
    assert t.feed({"type": "Metadata"}) == []


def test_voice_activity_is_reported_as_speech_started():
    events = TurnAssembler().feed({"type": "SpeechStarted", "timestamp": 4.2})
    assert [(e.kind, e.speech_end) for e in events] == [("speech_started", 4.2)]
