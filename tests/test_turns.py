from app.stt import TurnAssembler


def result(text, is_final=False, speech_final=False, end=None, window=(0.0, 0.0), from_finalize=False):
    words = [{"word": w, "start": 0.0, "end": end} for w in text.split()] if end is not None else []
    return {"type": "Results", "is_final": is_final, "speech_final": speech_final, "from_finalize": from_finalize,
            "start": window[0], "duration": window[1],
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
    # D36: not answered yet -> the same turn grows, the next turn_end carries the whole sentence
    assert [(e.kind, e.text, e.complete) for e in events] == [
        ("turn_end", "meine Mitgründerin kommt aus der Gast Gastronomie.", True)]


def test_after_commit_the_next_words_start_a_new_turn():
    t = TurnAssembler()
    t.feed(result("Wir sind zu dritt.", is_final=True, speech_final=True, end=1.0))
    t.commit()                                   # the agent answered this turn
    events = t.feed(result("Und zwei Werkstudenten.", is_final=True, speech_final=True, end=5.0))
    assert [e.text for e in events] == ["Und zwei Werkstudenten."]


def test_words_after_the_turn_end_survive_the_commit():
    t = TurnAssembler()   # race: the agent starts answering just as the founder adds something
    t.feed(result("Wir sind zu dritt.", is_final=True, speech_final=True, end=1.0))
    t.feed(result("Und", is_final=True, end=1.8))
    t.commit()
    assert t.parts == ["Und"] and t.has_open_words()


def test_live_text_shows_the_whole_turn_while_it_is_not_answered():
    t = TurnAssembler()
    t.feed(result("ich als Informatiker und", is_final=True, speech_final=True, end=1.0))
    assert [e.text for e in t.feed(result("eine"))] == ["ich als Informatiker und eine"]


def test_second_end_signal_without_new_words_is_ignored():
    t = TurnAssembler()
    t.feed(result("Wir sind zu dritt.", is_final=True, speech_final=True, end=1.0))
    assert t.feed({"type": "UtteranceEnd", "last_word_end": 1.0}) == []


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


def test_watchdog_close_keeps_an_unfinished_sentence_unfinished():
    t = TurnAssembler()   # D39: Deepgram may just be slow while the founder is still talking
    t.feed(result("und dann haben wir", is_final=True, end=1.0))
    assert [(e.via, e.complete) for e in t.force_close()] == [("watchdog", False)]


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


def test_quiet_after_words_is_processed_audio_after_the_last_recognised_word():
    t = TurnAssembler()   # D37: Deepgram's own judgement of a pause, measured on its result windows
    t.feed(result("Wir sind zu dritt", end=1.9, window=(0.0, 2.2)))           # interim: words up to 1.9 s
    assert round(t.quiet_after_words(), 2) == 0.3 and t.has_pending_speech()
    t.feed(result("Wir sind zu dritt", end=1.9, window=(0.0, 3.2)))          # same text, 1.3 s further processed
    assert round(t.quiet_after_words(), 2) == 1.3


def test_answer_to_finalize_ends_the_turn():
    t = TurnAssembler()
    t.feed(result("Wir sind zu dritt", end=1.9, window=(0.0, 2.2)))
    events = t.feed(result("Wir sind zu dritt.", is_final=True, end=1.9, window=(0.0, 2.5), from_finalize=True))
    assert [(e.kind, e.via, e.complete) for e in events] == [("turn_end", "finalize", True)]
    assert not t.has_pending_speech()
