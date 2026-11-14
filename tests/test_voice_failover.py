import asyncio

from app.config import Settings
from app.session import CallSession
from app.tts import DeepgramTTS


class BrokenVoice:
    """Stands in for ElevenLabs with a wrong key."""
    stretch = 1.0
    label = "ElevenLabs"

    async def stream(self, text, previous=""):
        raise RuntimeError("ElevenLabs TTS HTTP 401: invalid api key")
        yield  # makes this an async generator


def test_failing_voice_switches_to_fallback_and_tells_the_user():
    s = CallSession(ws=None, http=None, claude=None, settings=Settings(tts_provider="deepgram"))
    s.tts = BrokenVoice()
    events = []

    async def collect(event):
        events.append(event)

    s._send = collect
    asyncio.run(s._say_safely("Hallo.", None))   # the fallback has no network here, so it fails too
    assert isinstance(s.tts, DeepgramTTS)
    assert "Ersatz" in s.tts.label
    types = [e["type"] for e in events]
    assert types[0] == "voice"
    assert any("HTTP 401" in e.get("text", "") for e in events)   # the reason is shown on the page
    assert types[-1] == "error"                                  # and nothing hangs silently
