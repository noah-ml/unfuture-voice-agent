import pytest
import os
from pydantic import ValidationError

from app import storage, user_settings
from app.interview import DEFAULT_TOPICS, Interview, topics_from
from app.prompts import greeting, system_prompt
from app.session import CallSession


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "calls.db")
    monkeypatch.delenv("TTS_PROVIDER", raising=False)


def test_defaults_are_the_standard_setup():
    s = user_settings.for_call(user_settings.UserSettings())
    assert (s.agent_name, s.language, s.address, s.tts_provider) == ("Mila", "de", "sie", "elevenlabs")
    assert s.patience == "fast"
    assert (s.endpointing_ms, s.unfinished_silence_s, s.finalize_gap_s) == (250, 1.0, 0.7)
    assert [t["id"] for t in s.topics] == [t.id for t in DEFAULT_TOPICS]


def test_saved_settings_come_back_and_nothing_saved_means_defaults():
    assert user_settings.load() == user_settings.UserSettings()
    new = user_settings.UserSettings(agent_name="Lea", address="du", language="en", patience="patient")
    user_settings.save(new)
    assert user_settings.load() == new


@pytest.mark.parametrize("bad", [
    {"agent_name": ""},                                   # name missing
    {"agent_name": "x" * 21},                             # name too long
    {"language": "fr"},                                   # not offered
    {"patience": "slow"},
    {"topics": [{"id": "team", "title": "Team", "enabled": False}]},          # no topic active
    {"topics": [{"id": "a", "title": "A"}, {"id": "a", "title": "B"}]},       # same id twice
    {"topics": [{"id": "Böse ID!", "title": "A"}]},                           # id with forbidden characters
    {"unknown_field": 1},                                                     # typo / unknown setting
])
def test_invalid_values_are_rejected(bad):
    with pytest.raises(ValidationError):
        user_settings.UserSettings(**bad)


def test_broken_stored_settings_fall_back_to_defaults():
    storage.save_settings({"language": "klingonisch"})
    assert user_settings.load() == user_settings.UserSettings()


def test_patience_and_language_change_the_call_settings():
    s = user_settings.for_call(user_settings.UserSettings(patience="patient", language="en", voice="deepgram"))
    assert (s.endpointing_ms, s.utterance_end_ms, s.unfinished_silence_s, s.finalize_gap_s) == (600, 1500, 2.0, 0.8)
    assert (s.language, s.tts_provider, s.deepgram_voice) == ("en", "deepgram", "aura-2-thalia-en")


def test_environment_override_for_tests_wins(monkeypatch):
    monkeypatch.setenv("TTS_PROVIDER", "deepgram")
    assert user_settings.for_call(user_settings.UserSettings(voice="elevenlabs")).tts_provider == "deepgram"


def test_question_catalogue_disabled_and_own_topics_reach_the_interview():
    topics = [t.model_copy() for t in user_settings.UserSettings().topics]
    topics[5].enabled = False                                            # no "Geplante Runde"
    topics.append(user_settings.TopicSetting(id="custom-1", title="Geschäftsmodell", goal=""))
    s = user_settings.for_call(user_settings.UserSettings(topics=topics))
    session = CallSession(ws=None, http=None, claude=None, settings=s)
    ids = [t.id for t in session.interview.topics]
    assert "round" not in ids and ids[-1] == "custom-1"
    assert "Geschäftsmodell" in session.interview.briefing(0)          # listed in the state from the start
    iv = Interview(topics_from([{"id": "custom-1", "title": "Geschäftsmodell", "goal": ""}]))
    assert "nach „Geschäftsmodell“." in iv.briefing(1)                  # own topic without goal text


def test_empty_catalogue_means_standard_topics():
    assert [t.id for t in topics_from([])] == [t.id for t in DEFAULT_TOPICS]


def test_address_and_language_shape_greeting_and_rules():
    sie = user_settings.for_call(user_settings.UserSettings(agent_name="Lea"))
    du = user_settings.for_call(user_settings.UserSettings(address="du"))
    en = user_settings.for_call(user_settings.UserSettings(language="en", address="du"))
    assert "Lea" in greeting(sie) and "Ihr Startup" in greeting(sie)
    assert "dein Startup" in greeting(du) and "Duze" in system_prompt(du, "")
    assert "„Sie“" in system_prompt(sie, "") and "ENGLISCH" not in system_prompt(sie, "")
    assert greeting(en).startswith("Hi, I'm Mila")
    assert "ENGLISCH" in system_prompt(en, "") and "Duze" not in system_prompt(en, "")


def test_result_fields_of_topics_not_in_the_catalogue_are_set_by_code():
    from app.analyst import apply_catalogue
    iv = Interview(topics_from([{"id": "team", "title": "Team", "goal": ""},
                                {"id": "custom-gm", "title": "Geschäftsmodell", "goal": ""}]))
    result = apply_catalogue({"team": "3 Gründer", "round": "nicht genannt", "funding_need": "x",
                              "further_topics": "Geschäftsmodell: Abo"}, iv)
    assert result["team"] == "3 Gründer"                         # asked -> the model's answer stays
    assert result["round"] == result["funding_need"] == "nicht abgefragt"
    assert result["further_topics"] == "Geschäftsmodell: Abo"    # own topic present -> kept
    standard = apply_catalogue({"further_topics": "irgendwas"}, Interview())
    assert standard["further_topics"] == "keine"                 # no own topics -> always "keine"


def test_runtime_defaults_match_the_standard_preset():
    """config.Settings() (scripts, tests) waits exactly like the standard 'Geduld' of the page (D38)."""
    from app.config import Settings
    preset = user_settings.PATIENCE[user_settings.UserSettings().patience]
    assert Settings().patience == user_settings.UserSettings().patience
    assert {k: getattr(Settings(), k) for k in preset} == preset


def test_maya_is_the_default_voice_and_bella_stays_selectable():
    """D51: Maya (ElevenLabs) is the standard voice; "elevenlabs" still means Bella for older stored settings."""
    maya = user_settings.for_call(user_settings.UserSettings())
    bella = user_settings.for_call(user_settings.UserSettings(voice="elevenlabs"))
    if os.environ.get("TTS_PROVIDER"):
        return   # environment override (tests saving credits) decides the provider
    assert (maya.tts_provider, maya.elevenlabs_voice) == ("elevenlabs", "MGG5Irb57ATHvyIeTEYo")
    assert (bella.tts_provider, bella.elevenlabs_voice) == ("elevenlabs", "hpp4J3VqNfWAUOO0d1Us")
