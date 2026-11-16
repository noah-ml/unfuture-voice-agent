import pytest

from app.config import Settings
from app.session import WATCHDOG_SILENCE_S, CallSession


def session(**settings) -> CallSession:
    s = CallSession(ws=None, http=None, claude=None, settings=Settings(tts_provider="deepgram", **settings))
    s.last_activity = 100.0
    return s


def test_founder_spoke_last_and_silence_means_reply():
    s = session()
    s.turn_no = 1
    s.messages.append({"role": "user", "content": "Wir sind zu dritt."})
    assert s._watchdog_action(100.0 + WATCHDOG_SILENCE_S - 0.1) is None   # not quiet long enough yet
    assert s._watchdog_action(100.0 + WATCHDOG_SILENCE_S + 0.1) == "reply"


def test_no_reply_when_the_agent_spoke_last():
    s = session()
    s.turn_no = 1
    s.messages.append({"role": "assistant", "content": "Wie viele Kunden haben Sie?"})
    assert s._watchdog_action(200.0) is None


def test_no_reply_while_audio_is_still_playing():
    s = session()
    s.turn_no = 1
    s.messages.append({"role": "user", "content": "Ja."})
    s.browser_playing = True
    assert s._watchdog_action(200.0) is None


def test_words_without_end_signal_get_closed():
    s = session()
    s.turns.parts = ["und dann haben wir"]
    assert s._watchdog_action(200.0) == "close_turn"
    events = s.turns.force_close()
    assert [(e.kind, e.text, e.via) for e in events] == [("turn_end", "und dann haben wir", "watchdog")]
    assert events[0].complete is False   # unfinished: held until Deepgram confirms the silence (D39)


def test_watchdog_close_waits_for_confirmed_silence_even_after_a_full_stop():
    s = session()   # browser test: "Wir sind zu dritt." closed by the watchdog - the founder was still talking
    s.turns.parts = ["Wir sind zu dritt."]
    assert s.turns.force_close()[0].complete is False


def test_words_without_any_end_signal_are_closed_after_the_thinking_pause():
    s = session()
    s.turns.parts = ["und ich bringe Erfahrung in"]
    assert s._watchdog_action(100.0 + s.s.unfinished_silence_s - 0.1) is None
    assert s._watchdog_action(100.0 + s.s.unfinished_silence_s + 0.1) == "close_turn"


def test_patient_setting_waits_longer_for_unfinished_sentences():
    s = session(unfinished_silence_s=2.0)             # "Geduld: geduldig"
    s.turns.parts = ["und ich bringe Erfahrung in"]
    assert s._watchdog_action(100.0 + 1.6) is None
    assert s._watchdog_action(100.0 + 2.1) == "close_turn"


@pytest.mark.asyncio
async def test_unfinished_sentence_answer_is_held_until_the_silence_is_long_enough():
    import time
    s = session(unfinished_silence_s=0.3)
    s.turns.heard_until, s.turns.processed_until = 10.0, 11.0   # Deepgram confirms 1 s without a word
    now = time.perf_counter()
    held = {"speech_end": now - 0.1, "hold_s": 0.3}           # last word 0.1 s ago -> wait ~0.2 s
    await s._hold_until_released(held)
    assert 0.15 < held["held"] < 0.3
    assert time.perf_counter() - now >= 0.18
    late = {"speech_end": time.perf_counter() - 1.0, "hold_s": 0.3}   # silence already long enough
    await s._hold_until_released(late)
    assert "held" not in late
    complete = {"speech_end": time.perf_counter(), "hold_s": 0.0}     # finished sentence: never held
    await s._hold_until_released(complete)
    assert "held" not in complete


@pytest.mark.asyncio
async def test_held_answer_waits_until_deepgram_confirms_the_silence():
    """D39: by the clock the founder is quiet, but Deepgram has not yet processed that audio - wait for it."""
    import asyncio
    import time
    s = session()
    s.turns.heard_until, s.turns.processed_until = 10.0, 10.2   # only 0.2 s confirmed so far
    m = {"speech_end": time.perf_counter() - 1.0, "hold_s": 0.5}  # 1 s by the clock

    async def deepgram_result_arrives():
        await asyncio.sleep(0.2)
        s.turns.processed_until = 10.6                            # now 0.6 s confirmed

    asyncio.create_task(deepgram_result_arrives())
    await s._hold_until_released(m)
    assert 0.18 < m["held"] < 0.35


@pytest.mark.asyncio
async def test_held_answer_is_released_if_deepgram_never_confirms():
    import time
    from app.session import HOLD_CONFIRM_MAX_S
    s = session()
    s.turns.heard_until, s.turns.processed_until = 10.0, 10.0   # no result after the last word at all
    m = {"speech_end": time.perf_counter() - 0.5, "hold_s": 0.5}
    await s._hold_until_released(m)
    assert HOLD_CONFIRM_MAX_S - 0.05 < m["held"] < HOLD_CONFIRM_MAX_S + 0.15


def test_nothing_to_do_at_the_very_start():
    assert session()._watchdog_action(200.0) is None


def test_founder_turn_in_pieces_stays_one_message_until_the_agent_answers():
    s = session()
    users = lambda: [m["content"] for m in s.messages if m["role"] == "user"][1:]   # without "(Gespräch beginnt)"
    assert s._record_founder_turn("Wir sind zu dritt, ich als Informatiker und") is False
    assert s._record_founder_turn("Wir sind zu dritt, ich als Informatiker und eine Gastronomin.") is True
    assert users() == ["Wir sind zu dritt, ich als Informatiker und eine Gastronomin."]
    assert [t["text"] for t in s.transcript] == users() and s.turn_no == 1


@pytest.mark.asyncio
async def test_once_the_agent_answers_a_new_founder_turn_starts():
    s = session()
    s._record_founder_turn("Wir sind zu dritt.")
    await s._commit_turn()                       # agent starts speaking
    s._add_message("assistant", "Wer macht was?")
    assert s._record_founder_turn("Ich bin der CEO.") is False
    assert s.turn_no == 2 and s.messages[-1]["content"] == "Ich bin der CEO."


def test_finalize_is_requested_once_per_pause_after_the_word_gap():
    from tests.test_turns import result
    s = session()                                                      # finalize_gap_s 0.7 (D39)
    s.turns.feed(result("Wir sind zu dritt", end=1.9, window=(0.0, 2.4)))
    assert not s._should_finalize()                                    # only 0.5 s after the last word
    s.turns.feed(result("Wir sind zu dritt", end=1.9, window=(0.0, 2.7)))   # Deepgram repeats the segment's text
    assert s._should_finalize()                                        # 0.8 s processed without a new word
    s.finalized_at = s.turns.heard_until
    assert not s._should_finalize()                                    # already asked for this pause
    s.turns.feed(result("Wir sind zu dritt und", end=3.0, window=(0.0, 3.8)))
    assert s._should_finalize()                                        # new words, new pause -> ask again


@pytest.mark.asyncio
async def test_cancelling_an_answer_nobody_heard_is_not_logged_as_an_interruption(caplog):
    import asyncio
    import logging
    s = session()
    s.reply_task = asyncio.create_task(asyncio.sleep(10))   # answer still prepared/held, no audio yet
    with caplog.at_level(logging.INFO, logger="call"):
        await s._interrupt()
    assert "nothing was played" in caplog.text
    s.browser_playing = True                                  # audio is playing: a real barge-in
    with caplog.at_level(logging.INFO, logger="call"):
        await s._interrupt()
    assert "agent interrupted by founder" in caplog.text
