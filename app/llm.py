"""The brain: stream Claude's reply and cut it into sentences, so speech can start after the first one."""
import re
import time

from anthropic import AsyncAnthropic

from .config import Settings

# Sentence end = . ! ? … followed by whitespace. Exceptions below avoid cutting "z. B." or "3. Quartal".
_END = re.compile(r"[.!?…](?=\s)")
_ABBREVIATIONS = {"z", "b", "d", "h", "bzw", "ca", "dr", "etc", "evtl", "ggf", "inkl", "mio", "mrd",
                  "nr", "u", "a", "usw", "vgl", "co", "prof", "st", "e", "v",
                  "e.g", "i.e", "mr", "mrs", "ms", "vs", "approx", "inc"}   # English calls (Phase 4)


_COMMA = re.compile(r",(?=\s)")


class SentenceSplitter:
    """Collects streamed text pieces and hands out complete sentences.

    Latency trick: the very first piece of a reply may already end at a comma once it has
    `first_clause_words` words - the voice can start while Claude is still finishing the sentence.
    """

    def __init__(self, first_clause_words: int = 4):
        self.buf = ""
        self.first_clause_words = first_clause_words
        self.emitted = 0

    def feed(self, piece: str) -> list[str]:
        self.buf += piece
        out = []
        start = 0
        for m in _END.finditer(self.buf):
            end = m.end()
            if m.group() == "." and self._is_abbreviation(self.buf[start:end]):
                continue
            sentence = self.buf[start:end].strip()
            if sentence:
                out.append(sentence)
            start = end
        self.buf = self.buf[start:]
        if not out and self.emitted == 0 and self.first_clause_words:
            for m in _COMMA.finditer(self.buf):
                clause = self.buf[:m.end()]
                if len(clause.split()) >= self.first_clause_words:
                    out.append(clause.strip())
                    self.buf = self.buf[m.end():]
                    break
        self.emitted += len(out)
        return out

    def flush(self) -> list[str]:
        rest, self.buf = self.buf.strip(), ""
        return [rest] if rest else []

    @staticmethod
    def _is_abbreviation(text: str) -> bool:
        words = text[:-1].split()
        if not words:
            return False
        last = words[-1]
        if last.isdigit():
            return len(last) <= 2   # "3. Quartal" is an ordinal, "seit 2023." ends a sentence
        return last.lower().rstrip(".") in _ABBREVIATIONS


def thinking_params(model: str) -> dict:
    """Turn thinking off where the model allows it - short spoken replies don't need it (D8)."""
    if model.startswith("claude-haiku"):
        return {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}}
    if model.startswith("claude-sonnet"):
        return {"thinking": {"type": "between_tools"}, "output_config": {"effort": "low"}}
    return {"output_config": {"effort": "low"}}  # Opus 5.5: thinking can't be switched off


async def stream_sentences(client: AsyncAnthropic, settings: Settings, system: str,
                           messages: list[dict], metrics: dict, on_usage=None):
    """Async generator: yields the reply sentence by sentence while Claude is still writing.

    Writes timing into `metrics` (perf_counter timestamps): llm_start, llm_first_token.
    on_usage(model, usage) is called once with the tokens used - also when the reply is cut off
    (barge-in, dropped answer): then the input is counted fully, the output so far.
    """
    splitter = SentenceSplitter()
    metrics["llm_start"] = time.perf_counter()
    async with client.messages.stream(model=settings.llm_model, max_tokens=1024, system=system,
                                      messages=messages, **thinking_params(settings.llm_model)) as stream:
        try:
            async for piece in stream.text_stream:
                metrics.setdefault("llm_first_token", time.perf_counter())
                for sentence in splitter.feed(piece):
                    yield sentence
            final = await stream.get_final_message()
            metrics["stop_reason"] = final.stop_reason
        finally:
            _report_usage(stream, on_usage)
    for sentence in splitter.flush():
        yield sentence


def _report_usage(stream, on_usage):
    """Reads the token count from the stream's message so far; never raises (it runs while cleaning up)."""
    if on_usage is None:
        return
    try:
        message = stream.current_message_snapshot   # raises AssertionError before the first event arrived
        on_usage(message.model, message.usage)
    except Exception:  # noqa: BLE001 - usage tracking must never break a reply
        pass
