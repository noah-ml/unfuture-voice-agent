"""Central configuration: API keys from .env plus the settings of one call.

`Settings` is what a running call uses. Its defaults are the standard setup; the values a user can change
in the page (name, address, language, voice, patience, question catalogue) come from user_settings.py.
"""
import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _code_version() -> str:
    """Short fingerprint of the code: changes whenever a server or browser file changes.
    The page compares it with the server and reloads itself if it is outdated."""
    h = hashlib.sha1()
    for path in sorted([*ROOT.glob("app/*.py"), *ROOT.glob("static/**/*")]):   # incl. static/orb (D47)
        if path.is_file():
            h.update(path.name.encode())
            h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:8]


APP_VERSION = _code_version()

DEEPGRAM_API_KEY = os.environ.get("DEEPGRAM_API_KEY", "")
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")

# Audio formats on the two legs of the pipeline
MIC_SAMPLE_RATE = 16000   # browser -> server -> Deepgram STT (16-bit mono PCM)
TTS_SAMPLE_RATE = 24000   # TTS -> server -> browser (16-bit mono PCM)


@dataclass
class Settings:
    agent_name: str = "Mila"
    language: str = "de"                    # language of the conversation: STT, voice, what the agent speaks
    address: str = "sie"                    # "sie" | "du" - how the agent addresses the founder (German only)
    topics: list = field(default_factory=list)  # question catalogue [{id, title, goal}]; empty = standard six
    patience: str = "fast"                  # name of the pause preset (user_settings.PATIENCE); "zügig" is standard (D38)
    llm_model: str = "claude-haiku-5-5"     # D8: fastest first sentence (fast path: speaking)
    analyst_model: str = "claude-sonnet-5-5"  # D6: background note-taker + final result (quality over speed)
    # falls back to Deepgram if key or voice is missing; TTS_PROVIDER=deepgram saves ElevenLabs credits in tests
    tts_provider: str = os.environ.get("TTS_PROVIDER", "elevenlabs")
    tts_speed: float = 1.16                 # Deepgram: WSOLA (D10); ElevenLabs Flash: native; v4: not supported
    deepgram_voice: str = "aura-2-elara-de"     # D9: fallback voice
    elevenlabs_voice: str = "hpp4J3VqNfWAUOO0d1Us"  # "Bella - Professional, Bright, Warm" (listening test D14)
    elevenlabs_model: str = "eleven_v4_turbo"       # most expressive real-time model; ~0.2 s to first audio
    # the four pause values below = the "fast" preset; for_call() always sets them from user_settings.PATIENCE
    endpointing_ms: int = 250               # silence that ends a founder's turn (unfinished sentences wait longer)
    utterance_end_ms: int = 1000            # backup end-of-turn signal (word-timing based)
    unfinished_silence_s: float = 1.0       # sentence without . ? ! -> prepared answer waits for this much silence (D35)
    end_check: bool = True                  # D46: semantic end-of-turn check before speaking
    finalize_gap_s: float = 0.7             # processed audio after the last word -> ask Deepgram to finalize (D37, D39)
