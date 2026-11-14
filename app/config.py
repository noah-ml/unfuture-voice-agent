"""Central configuration: API keys from .env plus the call settings.

Phase 4 makes the settings editable in the UI; until then these defaults are used.
"""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DEEPGRAM_API_KEY = os.environ.get("DEEPGRAM_API_KEY", "")
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")

# Audio formats on the two legs of the pipeline
MIC_SAMPLE_RATE = 16000   # browser -> server -> Deepgram STT (16-bit mono PCM)
TTS_SAMPLE_RATE = 24000   # TTS -> server -> browser (16-bit mono PCM)


@dataclass
class Settings:
    agent_name: str = "Mila"
    language: str = "de"                    # STT language + prompt language
    llm_model: str = "claude-haiku-5-5"     # D8: fastest first sentence (fast path: speaking)
    analyst_model: str = "claude-sonnet-5-5"  # D6: background note-taker + final result (quality over speed)
    # falls back to Deepgram if key or voice is missing; TTS_PROVIDER=deepgram saves ElevenLabs credits in tests
    tts_provider: str = os.environ.get("TTS_PROVIDER", "elevenlabs")
    tts_speed: float = 1.16                 # Deepgram: WSOLA (D10); ElevenLabs Flash: native; v4: not supported
    deepgram_voice: str = "aura-2-elara-de"     # D9: fallback voice
    elevenlabs_voice: str = "hpp4J3VqNfWAUOO0d1Us"  # "Bella - Professional, Bright, Warm" (listening test D14)
    elevenlabs_model: str = "eleven_v4_turbo"       # most expressive real-time model; ~0.2 s to first audio
    endpointing_ms: int = 300               # silence that ends a founder's turn (unfinished sentences wait longer)
    utterance_end_ms: int = 1000            # backup end-of-turn signal (word-timing based)
