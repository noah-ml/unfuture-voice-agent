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


def test_unfinished_sentence_gets_a_longer_thinking_pause():
    s = session()
    s.turns.parts = ["und ich bringe Erfahrung in"]
    assert s._watchdog_action(100.0 + WATCHDOG_SILENCE_S + 0.5) is None     # 2.5 s: still waiting
    assert s._watchdog_action(100.0 + s.s.unfinished_silence_s + 0.1) == "close_turn"


def test_patient_setting_waits_longer_for_unfinished_sentences():
    s = session(unfinished_silence_s=4.5)             # "Geduld: geduldig"
    s.turns.parts = ["und ich bringe Erfahrung in"]
    assert s._watchdog_action(100.0 + 4.0) is None
    assert s._watchdog_action(100.0 + 4.6) == "close_turn"


def test_nothing_to_do_at_the_very_start():
    assert session()._watchdog_action(200.0) is None
