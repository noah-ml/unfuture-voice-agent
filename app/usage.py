"""What one call uses and costs (Phase 7, D32).

Measured during the call, not estimated:
  Claude    tokens per purpose, from the API's own `usage` field of every response
            (reply = Haiku speaks, analyst = Sonnet takes notes, result = Sonnet's save_result call)
  STT       seconds of microphone audio streamed to Deepgram (billed per minute of audio)
  TTS       characters sent to the voice, per provider (billed per character)

Prices in USD from the providers' price lists, checked on 15.11.2026:
  Claude API price list: Haiku 5.5 $0.10 / $0.50, Sonnet 5.5 $2 / $10 per 1M input / output tokens
  deepgram.com/pricing: Nova-3 monolingual streaming $0.0048/min (promo; regular $0.0077), Aura-2 $0.030 / 1k chars
  elevenlabs.io/pricing/api: v4 Turbo $0.04 / 1k chars (free plan: 10,000 characters included)
"""
import logging

log = logging.getLogger("usage")

CLAUDE_PER_MTOK = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00)}  # (input, output)
STT_PER_MIN = 0.0048
TTS_PER_1K_CHARS = {"elevenlabs": 0.04, "deepgram": 0.030}
PURPOSES = ("reply", "analyst", "result")


class UsageMeter:
    def __init__(self):
        self.claude: dict[str, dict] = {}       # purpose -> {"model", "requests", "input", "output"}
        self.tts_chars: dict[str, int] = {}     # provider -> characters
        self.stt_seconds = 0.0

    def add_claude(self, purpose: str, model: str, usage) -> None:
        """`usage` is the API's usage object. Cache tokens count as normal input (we don't use caching,
        so they are 0; if they ever appear, this errs on the expensive side)."""
        if usage is None:
            return
        entry = self.claude.setdefault(purpose, {"model": model, "requests": 0, "input": 0, "output": 0})
        entry["requests"] += 1
        entry["input"] += (usage.input_tokens or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) \
            + (getattr(usage, "cache_read_input_tokens", 0) or 0)
        entry["output"] += usage.output_tokens or 0

    def add_tts(self, provider: str, text: str) -> None:
        self.tts_chars[provider] = self.tts_chars.get(provider, 0) + len(text)

    def cost(self) -> dict:
        """Cost in USD per part and in total."""
        parts = {}
        for purpose, u in self.claude.items():
            price_in, price_out = CLAUDE_PER_MTOK.get(u["model"], CLAUDE_PER_MTOK["claude-sonnet-5-5"])
            if u["model"] not in CLAUDE_PER_MTOK:
                log.warning("no price for %s - using Sonnet prices", u["model"])
            parts[purpose] = (u["input"] * price_in + u["output"] * price_out) / 1_000_000
        parts["stt"] = self.stt_seconds / 60 * STT_PER_MIN
        parts["tts"] = sum(chars / 1000 * TTS_PER_1K_CHARS.get(p, TTS_PER_1K_CHARS["elevenlabs"])
                           for p, chars in self.tts_chars.items())
        parts["total"] = sum(parts.values())
        return {k: round(v, 5) for k, v in parts.items()}

    def summary(self) -> dict:
        """What gets stored with the call."""
        return {"claude": self.claude, "stt_seconds": round(self.stt_seconds, 1), "tts_chars": self.tts_chars,
                "cost_usd": self.cost()}
