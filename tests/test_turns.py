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


def test_pause_after_unfinished_sentence_does_not_end_the_turn():
    t = TurnAssembler()
    events = t.feed(result("meine Mitgründerin kommt aus der Gast", is_final=True, speech_final=True, end=2.0))
    assert [e.kind for e in events] == ["interim"]           # no period -> keep listening
    events = t.feed(result("Gastronomie.", is_final=True, speech_final=True, end=3.1))
    assert [(e.kind, e.text) for e in events] == [
        ("turn_end", "meine Mitgründerin kommt aus der Gast Gastronomie.")]


def test_unfinished_sentence_still_ends_after_utterance_end():
    t = TurnAssembler()
    t.feed(result("und dann", is_final=True, speech_final=True, end=1.0))
    events = t.feed({"type": "UtteranceEnd", "last_word_end": 1.0})
    assert [(e.kind, e.text) for e in events] == [("turn_end", "und dann")]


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
