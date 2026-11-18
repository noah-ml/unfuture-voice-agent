"""Optional tracing with Arize Phoenix (V2, D44).

Off by default: the Mac and the demo run exactly as before, without the extra packages.
On with PHOENIX_TRACING=1 in .env - needs `pip install -r requirements-eval.txt` and a running Phoenix
server (start-phoenix.bat, then http://127.0.0.1:6006).

What Phoenix then shows:
- every Claude call (speaking model, analyst, save_result) - recorded automatically by OpenInference's
  AnthropicInstrumentor, with prompt, reply, tokens and duration
- one span "turn" per founder turn: founder text in, Mila's spoken reply out, the latency parts as attributes;
  the Claude call of that reply hangs under it
- all spans of one call carry the same session.id -> the Sessions tab shows a call as one conversation

Spans are sent in a background thread (batch), so a call never waits for Phoenix - also not when it is down.
"""
import contextlib
import logging
import os

log = logging.getLogger("trace")
_tracer = None   # set by setup(); None = tracing off, every helper below does nothing


def enabled() -> bool:
    return _tracer is not None


def setup() -> bool:
    """Called once at server start. Returns True if tracing is on."""
    global _tracer
    if os.environ.get("PHOENIX_TRACING", "").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    try:
        from openinference.instrumentation.anthropic import AnthropicInstrumentor
        from phoenix.otel import register
    except ImportError:
        log.warning("PHOENIX_TRACING is on, but the packages are missing: pip install -r requirements-eval.txt")
        return False
    endpoint = os.environ.get("PHOENIX_COLLECTOR_ENDPOINT", "http://127.0.0.1:6006/v1/traces")
    provider = register(project_name=os.environ.get("PHOENIX_PROJECT", "voice-agent"), endpoint=endpoint,
                        batch=True, verbose=False)
    AnthropicInstrumentor().instrument(tracer_provider=provider)
    _tracer = provider.get_tracer("voice-agent")
    log.info("tracing on -> %s", endpoint)
    return True


@contextlib.contextmanager
def call_session(session_id: str):
    """Everything traced inside (also in tasks started inside) belongs to this call."""
    if _tracer is None:
        yield
        return
    from openinference.instrumentation import using_session
    with using_session(session_id):
        yield


@contextlib.contextmanager
def span(name: str, kind: str = "chain", input: str | None = None, **attributes):
    """A span around a block; Claude calls inside it become its children. Does nothing when tracing is off."""
    if _tracer is None:
        yield
        return
    attrs = {k: v for k, v in attributes.items() if v is not None}
    if input is not None:
        attrs["input.value"] = input
    with _tracer.start_as_current_span(name, attributes=attrs, openinference_span_kind=kind):
        yield


def annotate(output: str | None = None, **attributes):
    """Adds attributes (and the output text) to the span that is current right now."""
    if _tracer is None:
        return
    from opentelemetry import trace
    current = trace.get_current_span()
    if output is not None:
        current.set_attribute("output.value", output)
    for key, value in attributes.items():
        if value is not None:
            current.set_attribute(key, value)
