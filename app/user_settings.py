"""What the user can change in the page (Phase 4, D28): checked, stored, turned into the Settings of one call.

  UserSettings   the form in the page. Pydantic checks every value the browser sends: wrong values are
                 rejected (HTTP 422) before anything is stored.
  load / save    stored as JSON in the SQLite table `settings`.
  for_call()     turns them into config.Settings for one call (pause preset, fallback voice per language ...).

Settings apply from the next call on: a running call keeps the settings it started with.
"""
import logging
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import storage
from .config import Settings
from .interview import DEFAULT_TOPICS

log = logging.getLogger("settings")

# "Geduld": how long the agent waits before it answers (D30, D35, D38). Deepgram's utterance_end_ms must be >= 1000.
# endpointing_ms: silence after which Deepgram reports "speech_final" (150 ms was measured too short: the agent
#                 answered into "... ein CTO | aus der Bilderkennung", D38)
# finalize_gap_s: Deepgram processed this much audio after the last word -> we ask it for the final text (D37;
#                 0.35 and 0.5 s fired while a long word was still being spoken and spoilt the recognition, D39)
# unfinished_silence_s: after a sentence without . ? ! the prepared answer waits this long for confirmed silence (D35, D39)
PATIENCE = {
    "fast":    {"endpointing_ms": 250, "utterance_end_ms": 1000, "finalize_gap_s": 0.7, "unfinished_silence_s": 1.0},
    "normal":  {"endpointing_ms": 300, "utterance_end_ms": 1000, "finalize_gap_s": 0.7, "unfinished_silence_s": 1.5},
    "patient": {"endpointing_ms": 600, "utterance_end_ms": 1500, "finalize_gap_s": 0.8, "unfinished_silence_s": 2.0},
}
# ElevenLabs voices to choose from (D51): "elevenlabs" stays Bella so older stored settings keep their voice
ELEVENLABS_VOICES = {"maya": "MGG5Irb57ATHvyIeTEYo", "elevenlabs": "hpp4J3VqNfWAUOO0d1Us"}
DEEPGRAM_VOICE = {"de": "aura-2-elara-de", "en": "aura-2-thalia-en"}   # voice of the Deepgram option / fallback
MAX_TOPICS = 10


class TopicSetting(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z0-9_-]{1,24}$")
    title: str = Field(min_length=1, max_length=40)
    goal: str = Field(default="", max_length=240)   # what the agent must know before the topic counts as clear
    enabled: bool = True


def _standard_topics() -> list[TopicSetting]:
    return [TopicSetting(id=t.id, title=t.title, goal=t.goal) for t in DEFAULT_TOPICS]


class UserSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    agent_name: str = Field(default="Mila", min_length=1, max_length=20)
    address: Literal["sie", "du"] = "sie"
    language: Literal["de", "en"] = "de"
    voice: Literal["maya", "elevenlabs", "deepgram"] = "maya"
    patience: Literal["fast", "normal", "patient"] = "fast"   # "zügig" is the standard since D38
    topics: list[TopicSetting] = Field(default_factory=_standard_topics, max_length=MAX_TOPICS)

    @model_validator(mode="after")
    def check_topics(self):
        if not any(t.enabled for t in self.topics):
            raise ValueError("Mindestens ein Thema muss aktiv sein.")
        ids = [t.id for t in self.topics]
        if len(ids) != len(set(ids)):
            raise ValueError("Themen-IDs müssen eindeutig sein.")
        return self


def load() -> UserSettings:
    """The saved settings - or the standard ones if nothing is saved or the saved data is no longer valid."""
    data = storage.load_settings()
    if data:
        try:
            return UserSettings.model_validate(data)
        except ValidationError:
            log.warning("stored settings are invalid - using the standard settings")
    return UserSettings()


def save(user: UserSettings):
    storage.save_settings(user.model_dump())


def for_call(user: UserSettings) -> Settings:
    """The runtime settings for one call. TTS_PROVIDER in the environment wins (tests save ElevenLabs credits)."""
    return Settings(
        agent_name=user.agent_name,
        language=user.language,
        address=user.address,
        topics=[{"id": t.id, "title": t.title, "goal": t.goal} for t in user.topics if t.enabled],
        patience=user.patience,
        tts_provider=os.environ.get("TTS_PROVIDER") or ("elevenlabs" if user.voice in ELEVENLABS_VOICES else user.voice),
        elevenlabs_voice=ELEVENLABS_VOICES.get(user.voice, ELEVENLABS_VOICES["elevenlabs"]),
        deepgram_voice=DEEPGRAM_VOICE[user.language],
        **PATIENCE[user.patience],
    )
