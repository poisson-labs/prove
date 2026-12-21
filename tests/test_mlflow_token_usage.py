"""Token counts from MLflow's own span form.

MLflow's tracing, exported over OTLP in its default form, writes a model call's token counts as
JSON text in one attribute, ``mlflow.chat.tokenUsage``
(``{"input_tokens": 67, "output_tokens": 18, "total_tokens": 85, ...}``), and writes no
``gen_ai.usage.*`` attribute. ``from_otel`` reads that text into the span's ``tokens``:

- ``input_tokens`` and ``output_tokens`` fill ``in`` and ``out``;
- a count the span also gives under ``gen_ai.usage.*`` (or an older spelling of it) is read from
  there, count by count: MLflow's text only fills what is missing;
- text that is not JSON, JSON that is not an object, and a count that is not a whole number of
  zero or more read as no count; the span is stored all the same;
- the attribute stays in ``attrs``, and ``[capture]`` keeps it with ``content = false``: it is a
  count, not content.

The capture, ``fixtures/trace/mlflow_native.jsonl``, is a copy of
``tests/fixtures/ingest/otel/mlflow/native-old.jsonl`` in poisson-labs/trace (see the fixtures'
README). ``BY_CONVERSATION`` holds what Trace 0.5.3's ``import otel`` reads from that file for
each conversation, so the two tools agree on it.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest
from conftest import needs_otel
from isolated_support import isolated

from poisson_prove.trace import Trace, from_otel

CAPTURE = Path(__file__).parent / "fixtures" / "trace" / "mlflow_native.jsonl"
KEY = "mlflow.chat.tokenUsage"

#: (case, repeat) to (input tokens, output tokens) as ``poisson-trace import otel`` reads the
#: capture, one conversation a trace, repeats in the order the traces started. None: no call of
#: the conversation recorded a count (its one model call failed).
BY_CONVERSATION: dict[tuple[str, int], tuple[int, int] | None] = {
    ("c01", 0): (440, 49), ("c01", 1): (440, 49),
    ("c02", 0): (440, 50), ("c02", 1): (440, 50),
    ("c03", 0): (221, 33), ("c03", 1): (221, 33),
    ("c04", 0): (440, 46), ("c04", 1): (440, 46),
    ("c05", 0): None, ("c05", 1): None,
    ("c06", 0): (767, 68), ("c06", 1): (767, 68),
    ("c07", 0): (438, 51), ("c07", 1): (438, 51),
    ("c08", 0): (440, 36), ("c08", 1): (440, 36),
}
TOTAL = (6372, 666)


def _raw_spans() -> list[dict[str, Any]]:
    """Every span of the capture as the file holds it."""
    spans = []
    for line in CAPTURE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        for resource_spans in json.loads(line)["resourceSpans"]:
            for scope_spans in resource_spans["scopeSpans"]:
                spans.extend(scope_spans["spans"])
    return spans


def _conversations() -> dict[tuple[str, int], Trace]:
    """One trace a conversation, read by ``from_otel``, keyed by case and repeat."""
    by_trace: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for raw in _raw_spans():
        by_trace[raw["traceId"]].append(raw)
    started = []
    for raws in by_trace.values():
        trace = from_otel(raws)
        assert trace.dropped == 0, trace.dropped
        (root,) = [s for s in trace.spans if s.parent_id is None]
        started.append((root.start_ns, str(root.attrs["case.id"]), trace))
    repeats: dict[str, int] = defaultdict(int)
    out = {}
    for _, case, trace in sorted(started, key=lambda t: t[0]):
        out[(case, repeats[case])] = trace
        repeats[case] += 1
    return out


def _tokens(trace: Trace) -> tuple[int, int] | None:
    counted = [s.tokens for s in trace.spans if s.tokens]
    if not counted:
        return None
    return sum(t.get("in", 0) for t in counted), sum(t.get("out", 0) for t in counted)


def _span(**attributes: Any) -> dict[str, Any]:
    def value(v: Any) -> dict[str, Any]:
        if isinstance(v, bool):
            return {"boolValue": v}
        if isinstance(v, int):
            return {"intValue": str(v)}
        if isinstance(v, float):
            return {"doubleValue": v}
        return {"stringValue": v}

    return {
        "traceId": "41ba941707a18eb30adf85306d4731ed", "spanId": "8435e6823b6cc3e5", "name": "Completions",
        "startTimeUnixNano": "1000", "endTimeUnixNano": "2000",
        "attributes": [{"key": k.replace("__", "."), "value": value(v)} for k, v in attributes.items()],
    }


def _one(attributes: dict[str, Any]) -> Any:
    trace = from_otel([_span(**attributes)])
    assert trace.dropped == 0, trace.dropped
    (span,) = trace.spans
    return span


# ---------- the capture ----------


def test_the_capture_is_mlflows_own_form_with_no_gen_ai_usage_key() -> None:
    """What the other tests rest on: the counts are in MLflow's attribute and nowhere else."""
    raws = _raw_spans()
    keys = [{a["key"] for a in raw.get("attributes", [])} for raw in raws]
    assert len(raws) == 88 and sum(KEY in k for k in keys) == 42
    assert not [k for ks in keys for k in ks if "usage" in k.lower() and k != KEY]


def test_each_conversation_reads_the_tokens_import_otel_reads() -> None:
    read = {key: _tokens(trace) for key, trace in _conversations().items()}
    assert read == BY_CONVERSATION


def test_the_capture_reads_6372_input_and_666_output_tokens_over_16_conversations() -> None:
    conversations = _conversations()
    assert len(conversations) == 16
    counted = [t for t in map(_tokens, conversations.values()) if t is not None]
    assert (sum(t[0] for t in counted), sum(t[1] for t in counted)) == TOTAL


def test_a_span_reads_its_own_counts_and_keeps_the_attribute() -> None:
    text = '{"input_tokens": 67, "output_tokens": 18, "total_tokens": 85, "cache_read_input_tokens": 0}'
    span = _one({KEY: text})
    assert span.tokens == {"in": 67, "out": 18}
    assert span.attrs[KEY] == text


def test_a_stored_trace_keeps_the_counts() -> None:
    (trace,) = [t for key, t in _conversations().items() if key == ("c01", 0)]
    assert _tokens(Trace.from_dict(trace.to_dict())) == BY_CONVERSATION[("c01", 0)]


# ---------- both forms on one span ----------


@pytest.mark.parametrize(
    "attributes, expected",
    [
        ({"gen_ai.usage.input_tokens": 5, "gen_ai.usage.output_tokens": 7}, {"in": 5, "out": 7}),
        ({"gen_ai.usage.prompt_tokens": 5, "gen_ai.usage.completion_tokens": 7}, {"in": 5, "out": 7}),
        ({"llm.usage.prompt_tokens": 5, "llm.usage.completion_tokens": 7}, {"in": 5, "out": 7}),
        ({"gen_ai.usage.input_tokens": 0, "gen_ai.usage.output_tokens": 0}, {"in": 0, "out": 0}),
    ],
)
def test_gen_ai_usage_wins_when_a_span_gives_both(attributes: dict[str, Any], expected: dict[str, int]) -> None:
    text = '{"input_tokens": 67, "output_tokens": 18}'
    for ordered in (
        {KEY: text, **attributes},
        {**attributes, KEY: text},
    ):
        span = _one(ordered)
        assert span.tokens == expected, ordered
        assert span.attrs[KEY] == text


def test_mlflows_text_fills_only_the_count_gen_ai_usage_does_not_give() -> None:
    text = '{"input_tokens": 67, "output_tokens": 18}'
    assert _one({"gen_ai.usage.input_tokens": 5, KEY: text}).tokens == {"in": 5, "out": 18}
    assert _one({"gen_ai.usage.output_tokens": 7, KEY: text}).tokens == {"in": 67, "out": 7}


def test_a_text_with_one_count_gives_that_count_alone() -> None:
    assert _one({KEY: '{"input_tokens": 67}'}).tokens == {"in": 67}
    assert _one({KEY: '{"output_tokens": 18, "total_tokens": 18}'}).tokens == {"out": 18}
    assert _one({KEY: '{"input_tokens": 0, "output_tokens": 0}'}).tokens == {"in": 0, "out": 0}


# ---------- text that cannot be read ----------

MALFORMED = [
    "",
    "not json",
    '{"input_tokens": 67',
    "[67, 18]",
    '"67"',
    "67",
    "null",
    "true",
    "{}",
    '{"total_tokens": 85}',
    '{"input_tokens": null, "output_tokens": null}',
    '{"input_tokens": "67", "output_tokens": "18"}',
    '{"input_tokens": 67.5, "output_tokens": 1e400}',
    '{"input_tokens": -1, "output_tokens": -18}',
    '{"input_tokens": true, "output_tokens": false}',
    '{"input_tokens": [67], "output_tokens": {"n": 18}}',
    '{"input_tokens": NaN, "output_tokens": Infinity}',
    '{"prompt_tokens": 67, "completion_tokens": 18}',
    "[" * 100_000,
]


@pytest.mark.parametrize("text", MALFORMED, ids=lambda t: t[:40] or "empty")
def test_a_text_that_cannot_be_read_is_no_count_and_never_an_error(text: str) -> None:
    span = _one({KEY: text})
    assert span.tokens is None
    assert span.attrs[KEY] == text


@pytest.mark.parametrize("value", [67, 67.0, True])
def test_a_value_that_is_not_text_is_no_count(value: Any) -> None:
    span = _one({KEY: value})
    assert span.tokens is None
    assert span.attrs[KEY] == value


def test_a_text_that_cannot_be_read_leaves_the_gen_ai_counts_alone() -> None:
    span = _one({"gen_ai.usage.input_tokens": 5, "gen_ai.usage.output_tokens": 7, KEY: "not json"})
    assert span.tokens == {"in": 5, "out": 7}


def test_one_readable_count_beside_an_unreadable_one_is_kept() -> None:
    assert _one({KEY: '{"input_tokens": 67, "output_tokens": -1}'}).tokens == {"in": 67}


# ---------- through [capture] ----------

RUN_ID = "r-mlflow-token-usage"
USAGE = '{"input_tokens": 67, "output_tokens": 18, "total_tokens": 85, "cache_read_input_tokens": 0}'


def child_capture_one_span(content: bool) -> dict[str, Any]:
    """One span carrying MLflow's count, emitted inside a capture block; the stored trace."""
    from opentelemetry import trace as otel_trace

    from poisson_prove.capture import CaptureSpec, capture, install

    status = install(CaptureSpec(max_observation_bytes=4096, content=content))
    tracer = otel_trace.get_tracer("test.instrumentation", "0.1.0")
    with capture(RUN_ID, "cfg-1:0") as recorder:
        with tracer.start_as_current_span("Completions") as span:
            span.set_attribute("mlflow.spanType", '"CHAT_MODEL"')
            span.set_attribute(KEY, USAGE)
    return {"active": status.active, "meta": recorder.to_meta()}


@needs_otel
@pytest.mark.parametrize("content", [False, True])
def test_capture_keeps_the_attribute_and_stores_its_counts(content: bool) -> None:
    result = isolated(child_capture_one_span, content)
    assert result["active"] is True
    (span,) = Trace.from_dict(result["meta"]).spans
    assert span.tokens == {"in": 67, "out": 18}
    assert span.attrs[KEY] == USAGE
