"""Tracing (D44): does nothing when off; when on, a turn span carries input, output, latency and the call's session."""
import pytest

from app import tracing


def test_off_by_default_everything_is_a_no_op(monkeypatch):
    monkeypatch.delenv("PHOENIX_TRACING", raising=False)
    monkeypatch.setattr(tracing, "_tracer", None)
    assert tracing.setup() is False
    with tracing.call_session("call-x"), tracing.span("turn", input="hi", **{"turn.number": 1}):
        tracing.annotate(output="hello", **{"latency.total": 1.2})
    assert not tracing.enabled()


def test_turn_span_has_session_input_output_and_latency(monkeypatch):
    pytest.importorskip("opentelemetry.sdk")
    pytest.importorskip("openinference.instrumentation")
    from openinference.instrumentation import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(tracing, "_tracer", provider.get_tracer("test"))

    with tracing.call_session("call-20261118-1"):
        with tracing.span("turn", input="Wir sind zu dritt.", **{"turn.number": 2, "turn.via": None}):
            tracing.annotate(output="Danke. Wie weit ist das Produkt?", **{"latency.total": 1.7})

    (span,) = exporter.get_finished_spans()
    attrs = dict(span.attributes)
    assert span.name == "turn"
    assert attrs["session.id"] == "call-20261118-1"
    assert attrs["input.value"] == "Wir sind zu dritt."
    assert attrs["output.value"] == "Danke. Wie weit ist das Produkt?"
    assert attrs["latency.total"] == 1.7 and attrs["turn.number"] == 2
    assert "turn.via" not in attrs                      # None values are left out
    assert attrs["openinference.span.kind"] == "CHAIN"
