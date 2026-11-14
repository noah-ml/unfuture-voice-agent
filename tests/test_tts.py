from app import tts
from app.config import Settings


def test_without_key_or_voice_elevenlabs_falls_back_to_deepgram(monkeypatch):
    monkeypatch.setattr(tts, "ELEVENLABS_API_KEY", "")
    assert isinstance(tts.make_tts(None, Settings(elevenlabs_voice="abc")), tts.DeepgramTTS)
    monkeypatch.setattr(tts, "ELEVENLABS_API_KEY", "key")
    assert isinstance(tts.make_tts(None, Settings(elevenlabs_voice="")), tts.DeepgramTTS)
    assert isinstance(tts.make_tts(None, Settings(elevenlabs_voice="abc")), tts.ElevenLabsTTS)


def test_fallback_voice_is_labelled_so_the_page_can_show_it(monkeypatch):
    monkeypatch.setattr(tts, "ELEVENLABS_API_KEY", "")
    voice = tts.make_tts(None, Settings(tts_provider="elevenlabs"))
    assert "ElevenLabs-Key fehlt" in voice.label
    assert "fehlt" not in tts.make_tts(None, Settings(tts_provider="deepgram")).label


def test_speed_is_native_for_elevenlabs_and_wsola_for_deepgram():
    s = Settings(tts_speed=1.16, elevenlabs_voice="abc")
    assert tts.ElevenLabsTTS(None, s).stretch == 1.0
    assert tts.DeepgramTTS(None, s).stretch == 1.16


def test_elevenlabs_request_body():
    s = Settings(tts_speed=1.1, elevenlabs_voice="abc", elevenlabs_model="eleven_flash_v2_5", language="de")
    body = tts.ElevenLabsTTS(None, s).body("Wie viele Kunden?", previous="Spannend.")
    assert body["model_id"] == "eleven_flash_v2_5"
    assert body["voice_settings"]["speed"] == 1.1
    assert body["language_code"] == "de"
    assert body["previous_text"] == "Spannend."
    multi = tts.ElevenLabsTTS(None, Settings(elevenlabs_model="eleven_multilingual_v2")).body("Hallo")
    assert "language_code" not in multi and "previous_text" not in multi
    v4 = tts.ElevenLabsTTS(None, Settings(elevenlabs_model="eleven_v4_turbo")).body("Hallo")
    assert "speed" not in v4["voice_settings"]
