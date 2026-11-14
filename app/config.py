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

# Audio formats on the two legs of the pipeline
MIC_SAMPLE_RATE = 16000   # browser -> server -> Deepgram STT (16-bit mono PCM)
TTS_SAMPLE_RATE = 24000   # TTS -> server -> browser (16-bit mono PCM)


@dataclass
class Settings:
    agent_name: str = "Mila"
    language: str = "de"                    # STT language + prompt language
    llm_model: str = "claude-haiku-5-5"     # D8: fastest first sentence
    tts_provider: str = "deepgram"
    tts_voice: str = "aura-2-elara-de"      # D9: listening test winner
    tts_tempo: float = 1.16                 # D10: WSOLA speed-up, pitch unchanged
    endpointing_ms: int = 300               # silence that ends a founder's turn (unfinished sentences wait longer)
    utterance_end_ms: int = 1000            # backup end-of-turn signal (word-timing based)
