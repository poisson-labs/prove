"""``trace.from_otel`` takes an OpenTelemetry trace parsed from JSON, and refuses JSON text.

Iterated, a string is its characters, none of them a span, so JSON text handed to ``from_otel``
used to come back as an empty trace with nothing said. It is refused with ``TypeError``, whose
words say to parse the text first; the same payload parsed, as an OTLP/JSON mapping or as a list
of span mappings, still gives its spans.
"""

from __future__ import annotations

import json

import pytest

from poisson_prove.trace import from_otel

SPAN = {
    "traceId": "a" * 32,
    "spanId": "b" * 16,
    "name": "call",
    "startTimeUnixNano": "1",
    "endTimeUnixNano": "2",
}
OTLP = {"resourceSpans": [{"scopeSpans": [{"spans": [SPAN]}]}]}


@pytest.mark.parametrize("payload", [OTLP, [SPAN]], ids=["otlp mapping", "list of spans"])
@pytest.mark.parametrize("as_text", [str, bytes], ids=["str", "bytes"])
def test_json_text_is_refused_and_says_to_parse_it(payload: object, as_text: type) -> None:
    text = json.dumps(payload)
    with pytest.raises(TypeError, match="json.loads"):
        from_otel(text if as_text is str else text.encode())


@pytest.mark.parametrize("payload", [OTLP, [SPAN]], ids=["otlp mapping", "list of spans"])
def test_the_parsed_payload_still_gives_its_spans(payload: object) -> None:
    trace = from_otel(json.loads(json.dumps(payload)))
    assert [(span.span_id, span.name) for span in trace.spans] == [("b" * 16, "call")]
    assert trace.dropped == 0
