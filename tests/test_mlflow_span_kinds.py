"""Span kinds, and content with capture's ``content = false``, for MLflow's own span form.

MLflow's tracing, exported over OTLP in its default form, says what a span is in
``mlflow.spanType``, as JSON text (``"CHAT_MODEL"``, ``"TOOL"``, ``"UNKNOWN"``), and carries a
span's input and output in ``mlflow.spanInputs`` and ``mlflow.spanOutputs``, as JSON text too.

The kind. ``from_otel`` reads ``mlflow.spanType`` the way it reads the other two vendor kinds,
below a recognized ``gen_ai.operation.name``, below ``openinference.span.kind`` and
``traceloop.span.kind``:

- ``CHAT_MODEL`` and ``LLM`` are ``llm``; ``TOOL`` is ``tool``; ``RETRIEVER``, ``EMBEDDING`` and
  ``RERANKER`` are ``retrieval``; ``AGENT``, ``CHAIN``, ``WORKFLOW`` and ``TASK`` are ``agent``:
  each word as the OpenInference and Traceloop tables already read it;
- any other type (``UNKNOWN``, ``PARSER``, ``MEMORY``, ``GUARDRAIL``, ``EVALUATOR``, a type of the
  app's own) claims no kind and the span falls to the rest of the ladder;
- the type is read with or without its JSON quotes, in any case; a value that is not text, or
  text that opens a JSON string and does not close it, claims nothing;
- the type is also the span's ``operation`` when no other convention names one, lower case;
- the attribute stays in ``attrs`` as written, and sets no ``gate``.

So a model call's tokens are counted where ``llm`` spans are: by ``sweep --try``, and by a reader
of a stored run that sums over the ``llm`` spans, as poisson-trace does. On the capture
(``fixtures/trace/mlflow_native.jsonl``, 16 conversations) that is 44 model calls, 6372 input and
666 output tokens, and 28 tool calls.

The content. With ``content = false`` a model call stores neither ``mlflow.spanInputs`` nor
``mlflow.spanOutputs``; a model call is a span ``from_otel`` stores as ``llm``. Every other span
keeps the two, as it keeps OpenInference's ``input.value`` and ``output.value``. With
``content = true`` every span keeps them.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import test_pf11_setup_agent as pf11
from conftest import needs_otel
from isolated_support import isolated

from poisson_prove import trace as trace_module
from poisson_prove.capture import _is_model_call
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import ALIAS_MAP_VERSION, KINDS, Trace, from_otel

CAPTURE = Path(__file__).parent / "fixtures" / "trace" / "mlflow_native.jsonl"
TYPE = "mlflow.spanType"
INPUTS = "mlflow.spanInputs"
OUTPUTS = "mlflow.spanOutputs"
USAGE = "mlflow.chat.tokenUsage"

#: Every span type MLflow 3.18.0 defines (``mlflow.entities.SpanType``), and the kind each
#: claims. None: no kind of its own, so the rest of the ladder decides.
MLFLOW_TYPES: dict[str, str | None] = {
    "LLM": "llm",
    "CHAT_MODEL": "llm",
    "TOOL": "tool",
    "RETRIEVER": "retrieval",
    "EMBEDDING": "retrieval",
    "RERANKER": "retrieval",
    "AGENT": "agent",
    "CHAIN": "agent",
    "WORKFLOW": "agent",
    "TASK": "agent",
    "PARSER": None,
    "MEMORY": None,
    "UNKNOWN": None,
    "GUARDRAIL": None,
    "EVALUATOR": None,
}

#: (model calls, input tokens, output tokens, tool calls) of each conversation of the capture, by
#: case; each case ran twice and reads the same both times. The first three are what
#: poisson-trace 0.5.3's ``import otel`` reads from the same file.
BY_CASE: dict[str, tuple[int, int | None, int | None, int]] = {
    "c01": (3, 440, 49, 2),
    "c02": (3, 440, 50, 2),
    "c03": (2, 221, 33, 1),
    "c04": (3, 440, 46, 2),
    "c05": (1, None, None, 0),
    "c06": (4, 767, 68, 3),
    "c07": (3, 438, 51, 2),
    "c08": (3, 440, 36, 2),
}
TOTAL = (44, 6372, 666, 28)


def _raw_spans() -> list[dict[str, Any]]:
    spans = []
    for line in CAPTURE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        for resource_spans in json.loads(line)["resourceSpans"]:
            for scope_spans in resource_spans["scopeSpans"]:
                spans.extend(scope_spans["spans"])
    return spans


def _conversations() -> list[tuple[str, int, Trace]]:
    """One trace a conversation, read by ``from_otel``: (case, repeat, trace), repeats in the
    order the traces started."""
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
    out = []
    for _, case, trace in sorted(started, key=lambda t: t[0]):
        out.append((case, repeats[case], trace))
        repeats[case] += 1
    return out


def _value(v: Any) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, list):
        return {"arrayValue": {"values": [_value(item) for item in v]}}
    return {"stringValue": v}


def _span(attributes: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "traceId": "41ba941707a18eb30adf85306d4731ed", "spanId": "8435e6823b6cc3e5", "name": "Completions",
        "startTimeUnixNano": "1000", "endTimeUnixNano": "2000",
        "attributes": [{"key": k, "value": _value(v)} for k, v in attributes.items()],
    }


def _one(attributes: Mapping[str, Any]) -> Any:
    trace = from_otel([_span(attributes)])
    assert trace.dropped == 0, trace.dropped
    (span,) = trace.spans
    return span


def _quoted(span_type: str) -> str:
    """A span type as MLflow writes it: JSON text."""
    return json.dumps(span_type)


def _numbers(spans: list[Mapping[str, Any]]) -> tuple[int, int | None, int | None, int]:
    """A stored trace's model calls, tokens and tool calls, as a reader of the store that goes by
    the stored kind counts them: the ``llm`` spans, the tokens those spans carry (None when none
    of them carries a count), and the ``tool`` spans."""
    calls = [s for s in spans if s["kind"] == "llm"]
    counted = [s["tokens"] for s in calls if s["tokens"]]
    tokens_in = sum(t.get("in", 0) for t in counted) if counted else None
    tokens_out = sum(t.get("out", 0) for t in counted) if counted else None
    return len(calls), tokens_in, tokens_out, sum(1 for s in spans if s["kind"] == "tool")


# ---------- the table ----------


def test_the_table_names_every_span_type_mlflow_defines_and_only_proves_kinds() -> None:
    assert len(MLFLOW_TYPES) == 15
    assert {k for k in MLFLOW_TYPES.values() if k is not None} <= set(KINDS)


@pytest.mark.parametrize("span_type, kind", list(MLFLOW_TYPES.items()))
def test_each_mlflow_span_type_is_stored_as_its_kind(span_type: str, kind: str | None) -> None:
    span = _one({TYPE: _quoted(span_type)})
    assert span.kind == (kind or "other"), (span_type, span.kind)


@pytest.mark.parametrize("span_type, kind", [(t, k) for t, k in MLFLOW_TYPES.items() if k is None])
def test_a_type_with_no_kind_of_its_own_leaves_the_span_to_the_rest_of_the_ladder(span_type: str, kind: None) -> None:
    assert _one({TYPE: _quoted(span_type), "db.system": "postgresql"}).kind == "db"
    assert _one({TYPE: _quoted(span_type), "http.request.method": "GET"}).kind == "http"
    assert _one({TYPE: _quoted(span_type), "url.full": "https://example.test/"}).kind == "http"


@pytest.mark.parametrize("span_type", ["MY_OWN_TYPE", "model", "chat", "execute_tool", "CHAT MODEL", "CHAT-MODEL", ""])
def test_a_type_mlflow_does_not_define_claims_no_kind(span_type: str) -> None:
    assert _one({TYPE: _quoted(span_type)}).kind == "other"
    assert _one({TYPE: _quoted(span_type), "db.system": "postgresql"}).kind == "db"


@pytest.mark.parametrize("span_type, kind", [(t, k) for t, k in MLFLOW_TYPES.items() if k is not None])
def test_a_type_that_claims_a_kind_wins_over_what_the_span_talked_to(span_type: str, kind: str) -> None:
    assert _one({TYPE: _quoted(span_type), "db.system": "postgresql", "http.request.method": "GET"}).kind == kind


# ---------- how the type is written ----------


@pytest.mark.parametrize(
    "written",
    ['"CHAT_MODEL"', "CHAT_MODEL", '"chat_model"', "chat_model", '"Chat_Model"', '  "CHAT_MODEL"  ', " CHAT_MODEL\n", '" CHAT_MODEL "'],
)
def test_the_type_is_read_with_or_without_its_json_quotes_in_any_case(written: str) -> None:
    span = _one({TYPE: written})
    assert span.kind == "llm", written
    assert span.attrs[TYPE] == written


@pytest.mark.parametrize(
    "written",
    ['"CHAT_MODEL', 'CHAT_MODEL"', '"CHAT_MODEL" extra', '["CHAT_MODEL"]', '{"type": "CHAT_MODEL"}', "null", "12", '""', "", "'CHAT_MODEL'", '"\\ud800'],
)
def test_text_that_is_not_one_type_claims_nothing_and_is_never_an_error(written: str) -> None:
    span = _one({TYPE: written})
    assert span.kind == "other", written
    assert span.attrs[TYPE] == written


@pytest.mark.parametrize("value", [1, 1.5, True, ["CHAT_MODEL"]])
def test_a_type_that_is_not_text_claims_nothing(value: Any) -> None:
    span = _one({TYPE: value})
    assert span.kind == "other"
    assert span.attrs[TYPE] == value


def test_a_span_with_no_type_is_read_as_before() -> None:
    assert _one({}).kind == "other"
    assert _one({"db.system": "postgresql"}).kind == "db"
    assert _one({"gen_ai.operation.name": "chat"}).kind == "llm"
    assert _one({"openinference.span.kind": "TOOL"}).kind == "tool"


# ---------- the ladder ----------


@pytest.mark.parametrize(
    "attributes, kind",
    [
        # A recognized operation decides, whatever MLflow's type says.
        ({"gen_ai.operation.name": "chat", TYPE: '"TOOL"'}, "llm"),
        ({"gen_ai.operation.name": "execute_tool", TYPE: '"CHAT_MODEL"'}, "tool"),
        ({"llm.request.type": "chat", TYPE: '"TOOL"'}, "llm"),
        # An operation outside the list decides nothing, so MLflow's type does.
        ({"gen_ai.operation.name": "summarize", TYPE: '"CHAT_MODEL"'}, "llm"),
        # The two conventions read before this one come first where they claim a kind.
        ({"openinference.span.kind": "TOOL", TYPE: '"CHAT_MODEL"'}, "tool"),
        ({"openinference.span.kind": "LLM", TYPE: '"TOOL"'}, "llm"),
        ({"traceloop.span.kind": "tool", TYPE: '"CHAT_MODEL"'}, "tool"),
        ({"traceloop.span.kind": "workflow", TYPE: '"CHAT_MODEL"'}, "agent"),
        # Where they claim none, MLflow's type is read.
        ({"openinference.span.kind": "GUARDRAIL", TYPE: '"CHAT_MODEL"'}, "llm"),
        ({"openinference.span.kind": "EVALUATOR", TYPE: '"TOOL"'}, "tool"),
        ({"traceloop.span.kind": "unheard_of", TYPE: '"RETRIEVER"'}, "retrieval"),
    ],
)
def test_mlflows_type_is_read_below_the_operation_and_the_two_other_vendor_kinds(attributes: dict[str, Any], kind: str) -> None:
    for ordered in (attributes, dict(reversed(list(attributes.items())))):
        assert _one(ordered).kind == kind, ordered


@pytest.mark.parametrize(
    "attributes",
    [
        {TYPE: '"CHAT_MODEL"'}, {TYPE: '"LLM"'}, {TYPE: "llm"}, {TYPE: '"TOOL"'}, {TYPE: '"UNKNOWN"'}, {TYPE: '"CHAT_MODEL'},
        {TYPE: 7}, {},
        {"gen_ai.operation.name": "chat", TYPE: '"TOOL"'},
        {"gen_ai.operation.name": "execute_tool", TYPE: '"CHAT_MODEL"'},
        {"gen_ai.operation.name": "summarize", TYPE: '"CHAT_MODEL"'},
        {"llm.request.type": "chat", TYPE: '"TOOL"'},
        {"llm.request.type": "rerank", TYPE: '"CHAT_MODEL"'},
        {"openinference.span.kind": "TOOL", TYPE: '"CHAT_MODEL"'},
        {"openinference.span.kind": "LLM", TYPE: '"TOOL"'},
        {"openinference.span.kind": "GUARDRAIL", TYPE: '"CHAT_MODEL"'},
        {"openinference.span.kind": 3, TYPE: '"CHAT_MODEL"'},
        {"traceloop.span.kind": "tool", TYPE: '"CHAT_MODEL"'},
        {"traceloop.span.kind": "unheard_of", TYPE: '"CHAT_MODEL"'},
        {"traceloop.span.kind": "task"},
        {"openinference.span.kind": "llm", "traceloop.span.kind": "tool"},
        {"openinference.span.kind": "chain", "traceloop.span.kind": "tool", TYPE: '"LLM"'},
    ],
)
def test_captures_model_call_test_agrees_with_the_kind_from_otel_stores(attributes: dict[str, Any]) -> None:
    """Capture decides what to drop before the span is read, on the span's own attributes; it must
    call a span a model call exactly when ``from_otel`` stores it as ``llm``."""
    assert _is_model_call(attributes) is (_one(attributes).kind == "llm"), attributes


@pytest.mark.parametrize(
    "attributes, model_call",
    [
        ({TYPE: '"CHAT_MODEL"'}, True),
        ({TYPE: '"LLM"'}, True),
        ({TYPE: "chat_model"}, True),
        ({TYPE: '"TOOL"'}, False),
        ({TYPE: '"AGENT"'}, False),
        ({TYPE: '"UNKNOWN"'}, False),
        ({TYPE: '"CHAT_MODEL'}, False),
        ({TYPE: 7}, False),
        ({"gen_ai.operation.name": "execute_tool", TYPE: '"CHAT_MODEL"'}, False),
        ({"openinference.span.kind": "TOOL", TYPE: '"CHAT_MODEL"'}, False),
        ({"traceloop.span.kind": "tool", TYPE: '"CHAT_MODEL"'}, False),
        ({"gen_ai.operation.name": "chat", TYPE: '"TOOL"'}, True),
        ({"gen_ai.operation.name": "summarize", TYPE: '"CHAT_MODEL"'}, True),
        ({"openinference.span.kind": "GUARDRAIL", TYPE: '"CHAT_MODEL"'}, True),
    ],
)
def test_captures_model_call_test_by_case(attributes: dict[str, Any], model_call: bool) -> None:
    assert _is_model_call(attributes) is model_call, attributes


# ---------- what else the type sets, and what it leaves ----------


@pytest.mark.parametrize("span_type", list(MLFLOW_TYPES))
def test_the_type_stays_in_attrs_as_written(span_type: str) -> None:
    assert _one({TYPE: _quoted(span_type)}).attrs[TYPE] == _quoted(span_type)


@pytest.mark.parametrize("span_type", [*MLFLOW_TYPES, "MY_OWN_TYPE"])
def test_the_type_is_the_operation_lower_case_when_no_other_convention_names_one(span_type: str) -> None:
    assert _one({TYPE: _quoted(span_type)}).operation == span_type.lower()
    assert _one({TYPE: f"  {span_type.lower()} "}).operation == span_type.lower()


@pytest.mark.parametrize(
    "attributes, operation",
    [
        ({"gen_ai.operation.name": "chat", TYPE: '"TOOL"'}, "chat"),
        ({"gen_ai.operation.name": "summarize", TYPE: '"CHAT_MODEL"'}, "summarize"),
        ({"openinference.span.kind": "GUARDRAIL", TYPE: '"CHAT_MODEL"'}, "guardrail"),
        ({"traceloop.span.kind": "task", TYPE: '"CHAT_MODEL"'}, "task"),
        ({TYPE: '"CHAT_MODEL'}, None),
        ({TYPE: '""'}, None),
        ({TYPE: 7}, None),
        ({}, None),
    ],
)
def test_another_conventions_operation_comes_first_and_an_unreadable_type_is_none(attributes: dict[str, Any], operation: str | None) -> None:
    assert _one(attributes).operation == operation, attributes


@pytest.mark.parametrize("span_type", list(MLFLOW_TYPES))
def test_no_mlflow_type_sets_a_gate(span_type: str) -> None:
    assert _one({TYPE: _quoted(span_type)}).gate is None


def test_a_model_span_keeps_its_name_tokens_and_other_attributes() -> None:
    text = '{"input_tokens": 67, "output_tokens": 18, "total_tokens": 85}'
    span = _one({TYPE: '"CHAT_MODEL"', USAGE: text, INPUTS: '{"messages": []}', "mlflow.llm.model": "m-1"})
    assert (span.kind, span.name, span.tokens) == ("llm", "Completions", {"in": 67, "out": 18})
    assert span.attrs[USAGE] == text and span.attrs[INPUTS] == '{"messages": []}' and span.attrs["mlflow.llm.model"] == "m-1"


def test_a_stored_trace_keeps_the_kind_and_the_operation() -> None:
    trace = from_otel([_span({TYPE: '"CHAT_MODEL"'})])
    (span,) = Trace.from_dict(json.loads(json.dumps(trace.to_dict()))).spans
    assert (span.kind, span.operation, span.attrs[TYPE]) == ("llm", "chat_model", '"CHAT_MODEL"')


def test_the_alias_map_version_moved_with_the_vendor_kinds() -> None:
    """The module's rule: a change to the vendor kind tables moves the version, so a reader can
    tell a trace read before MLflow's type was read from one read after."""
    assert ALIAS_MAP_VERSION == "2"
    assert from_otel([_span({TYPE: '"CHAT_MODEL"'})]).alias_map_version == "2"
    assert TYPE in [key for key, _ in trace_module._VENDOR_KIND_MAPS]
    # Kept in attrs, so it is not one of the keys that leave attrs for a field.
    assert TYPE not in trace_module._LIFTED_KEYS


# ---------- the capture ----------


def test_the_capture_is_mlflows_own_form_with_no_other_kind_attribute() -> None:
    """What the tests below rest on: the kind is in MLflow's attribute and nowhere else."""
    raws = _raw_spans()
    attributes = [{a["key"]: a["value"].get("stringValue") for a in raw.get("attributes", [])} for raw in raws]
    assert Counter(a.get(TYPE) for a in attributes) == {'"CHAT_MODEL"': 44, '"TOOL"': 28, '"UNKNOWN"': 16}
    others = ("gen_ai.operation.name", "llm.request.type", "openinference.span.kind", "traceloop.span.kind")
    assert not [key for a in attributes for key in a if key in others]
    assert sum(INPUTS in a for a in attributes) == 88 and sum(OUTPUTS in a for a in attributes) == 74


def test_every_span_of_the_capture_is_stored_as_the_kind_its_type_says() -> None:
    kinds: Counter[tuple[str, str]] = Counter()
    for _, _, trace in _conversations():
        for span in trace.spans:
            kinds[(span.attrs[TYPE], span.kind)] += 1
    assert kinds == {('"CHAT_MODEL"', "llm"): 44, ('"TOOL"', "tool"): 28, ('"UNKNOWN"', "other"): 16}


def test_each_conversation_reads_its_model_calls_tokens_and_tool_calls() -> None:
    conversations = _conversations()
    assert sorted((case, repeat) for case, repeat, _ in conversations) == sorted((c, r) for c in BY_CASE for r in (0, 1))
    for case, repeat, trace in conversations:
        assert _numbers(trace.to_dict()["spans"]) == BY_CASE[case], (case, repeat)


def test_the_tool_spans_of_the_capture_carry_their_tools_names() -> None:
    names: Counter[str] = Counter()
    for _, _, trace in _conversations():
        names.update(span.name for span in trace.spans if span.kind == "tool")
    assert names == {"check_stock": 16, "search_docs": 12}


def test_a_stored_run_of_the_capture_reads_44_model_calls_6372_input_and_666_output_tokens(tmp_path: Path) -> None:
    """A run whose every try is one conversation, written to a store and read back as another
    tool reads it: the spans as stored, counted by their stored kind."""
    store = Store(tmp_path / "swept")
    store.create_run(RunManifest(run_id="swept", target_id="t", t_unit="steps", run_salt="s", axis_types={},
                                 backend="local", environment={}))
    records, cases = [], {}
    for case, repeat, trace in _conversations():
        config = {"case": case}
        cases[(config_hash(config), repeat)] = case
        records.append(EpisodeRecord(
            run_id="swept", config_hash=config_hash(config), config=config, seed=0, replicate_index=repeat,
            outcome="pass", t=1, horizon=10, confidence=None, meta={"trace": trace.to_dict()}, error=None,
            wall_time=1.0, backend_meta={},
        ))
    store.append("swept", records)
    rows = list(store.read("swept").to_dict("records"))
    assert len(rows) == 16
    read = []
    for row in rows:
        stored = row["meta"]["trace"]
        assert stored["alias_map_version"] == ALIAS_MAP_VERSION
        numbers = _numbers(stored["spans"])
        assert numbers == BY_CASE[cases[(row["config_hash"], row["replicate_index"])]], row["config"]
        read.append(numbers)
    assert tuple(sum(n[at] or 0 for n in read) for at in range(4)) == TOTAL
    # The envelope, the part of a stored trace read without its observation bodies, says the same.
    envelopes = [row["trace"] for row in store.read("swept", trace="envelope").to_dict("records")]
    assert tuple(sum(_numbers(e["spans"])[at] or 0 for e in envelopes) for at in range(4)) == TOTAL


# ---------- sweep --try ----------

ROLLOUT = """\
import json, os
from collections import defaultdict

from poisson_prove import Episode
from poisson_prove.trace import from_otel


def conversation(case):
    by_trace = defaultdict(list)
    with open(os.environ["MLFLOW_CAPTURE"], encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            for resource_spans in json.loads(line)["resourceSpans"]:
                for scope_spans in resource_spans["scopeSpans"]:
                    for raw in scope_spans["spans"]:
                        by_trace[raw["traceId"]].append(raw)
    for raws in by_trace.values():
        trace = from_otel(raws)
        (root,) = [s for s in trace.spans if s.parent_id is None]
        if root.attrs["case.id"] == case:
            return trace
    raise LookupError(case)


def rollout(cfg, seed):
    return Episode(outcome="resolved", t=7, horizon=20, meta={"trace": conversation(cfg["case"]).to_dict()})
"""

SPEC = """\
target = "prove_rollout:rollout"
target_id = "mlflow"
t_unit = "steps"
replicates = 200

[axes.case]
type = "categorical"
values = ["c06", "c05"]

[declare]
outcomes = ["resolved", "unresolved"]
failures = ["unresolved"]
successes = ["resolved"]
"""


def _tried(base: Path, *argv: str) -> pf11.Child:
    repo = base / "repo"
    repo.mkdir(parents=True)
    (repo / "prove_rollout.py").write_text(ROLLOUT, encoding="utf-8")
    (repo / "prove.toml").write_text(SPEC, encoding="utf-8")
    return pf11.run_child(repo, base, "sweep", "--try", "--yes", *argv, extra={"MLFLOW_CAPTURE": str(CAPTURE)})


def test_sweep_try_counts_the_model_calls_and_tokens_of_a_trace_in_mlflows_form(tmp_path: Path) -> None:
    """The trial runs the spec's first condition, the conversation of four model calls: 767 input
    and 68 output tokens, a count on each of the four."""
    child = _tried(tmp_path)
    assert child.code == 0, (child.out, child.err)
    (calls,) = pf11.detail(child.out, "model calls")
    assert re.match(r"^4\b", calls), calls
    (tokens,) = pf11.detail(child.out, "tokens")
    assert re.search(r"\b767 in\b", tokens) and re.search(r"\b68 out\b", tokens) and re.search(r"\b4 of 4\b", tokens), tokens


def test_sweep_try_json_gives_the_same_count(tmp_path: Path) -> None:
    child = _tried(tmp_path, "--json")
    assert child.code == 0, (child.out, child.err)
    trial = json.loads(child.out)["try"]
    assert trial["model_calls"] == 4, trial
    assert trial["tokens"] == {"input": 767, "output": 68, "calls_with_tokens": 4}, trial


# ---------- content = false, through [capture] ----------

RUN_ID = "r-mlflow-span-kinds"
PROMPT = '{"messages": [{"role": "user", "content": "the prompt"}]}'
ANSWER = '{"choices": [{"message": {"content": "the answer"}}]}'
COUNTS = '{"input_tokens": 67, "output_tokens": 18, "total_tokens": 85}'


def child_capture(content: bool, spans: list[dict[str, Any]], live: bool = False) -> dict[str, Any]:
    """Each mapping of attributes as one span of its own, emitted inside a capture block; the
    stored trace. ``live``: the trace as a snapshot takes it, while the last span is still open."""
    from opentelemetry import trace as otel_trace

    from poisson_prove.capture import CaptureSpec, capture, install

    status = install(CaptureSpec(max_observation_bytes=None, content=content))
    tracer = otel_trace.get_tracer("test.instrumentation", "0.1.0")
    snapshot = None
    with capture(RUN_ID, "cfg-1:0") as recorder:
        for at, attributes in enumerate(spans):
            with tracer.start_as_current_span(f"span-{at}") as span:
                for key, value in attributes.items():
                    span.set_attribute(key, value)
                if live and at == len(spans) - 1:
                    snapshot = recorder._snapshot("timeout")
    return {"active": status.active, "meta": recorder.to_meta(), "snapshot": snapshot}


def _captured(content: bool, *spans: dict[str, Any]) -> list[Any]:
    result = isolated(child_capture, content, list(spans))
    assert result["active"] is True
    stored = Trace.from_dict(result["meta"]).spans
    assert len(stored) == len(spans)
    return sorted(stored, key=lambda s: int(s.attrs.get("at", 0)))


MODEL_CALLS = [
    {TYPE: '"CHAT_MODEL"'},
    {TYPE: '"LLM"'},
    {TYPE: "CHAT_MODEL"},
    {TYPE: '"chat_model"'},
    {"gen_ai.operation.name": "chat"},
    {"gen_ai.operation.name": "chat", TYPE: '"TOOL"'},
    {"openinference.span.kind": "LLM"},
    {"openinference.span.kind": "GUARDRAIL", TYPE: '"CHAT_MODEL"'},
]
OTHER_SPANS = [
    {TYPE: '"TOOL"'},
    {TYPE: '"AGENT"'},
    {TYPE: '"CHAIN"'},
    {TYPE: '"RETRIEVER"'},
    {TYPE: '"UNKNOWN"'},
    {TYPE: '"CHAT_MODEL'},
    {},
    {"gen_ai.operation.name": "execute_tool", TYPE: '"CHAT_MODEL"'},
    {"openinference.span.kind": "TOOL", TYPE: '"CHAT_MODEL"'},
    {"traceloop.span.kind": "tool", TYPE: '"CHAT_MODEL"'},
]


def _carrying(kinds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**kind, "at": at, INPUTS: PROMPT, OUTPUTS: ANSWER, USAGE: COUNTS, "mlflow.llm.model": "m-1"} for at, kind in enumerate(kinds)]


@needs_otel
def test_with_content_off_a_model_call_stores_neither_its_mlflow_inputs_nor_its_outputs() -> None:
    stored = _captured(False, *_carrying(MODEL_CALLS))
    for span, kind in zip(stored, MODEL_CALLS, strict=True):
        assert span.kind == "llm", kind
        assert INPUTS not in span.attrs and OUTPUTS not in span.attrs, (kind, sorted(span.attrs))
        # What is not content stays: the type, the counts, the model's name.
        assert span.tokens == {"in": 67, "out": 18}, kind
        assert span.attrs[USAGE] == COUNTS and span.attrs["mlflow.llm.model"] == "m-1", kind
        assert span.attrs.get(TYPE) == kind.get(TYPE), kind
    assert "the prompt" not in json.dumps([s.to_dict() for s in stored])
    assert "the answer" not in json.dumps([s.to_dict() for s in stored])


@needs_otel
def test_with_content_off_a_span_that_is_no_model_call_keeps_its_mlflow_inputs_and_outputs() -> None:
    stored = _captured(False, *_carrying(OTHER_SPANS))
    for span, kind in zip(stored, OTHER_SPANS, strict=True):
        assert span.kind != "llm", kind
        assert span.attrs[INPUTS] == PROMPT and span.attrs[OUTPUTS] == ANSWER, kind


@needs_otel
def test_with_content_on_every_span_keeps_its_mlflow_inputs_and_outputs() -> None:
    kinds = [*MODEL_CALLS, *OTHER_SPANS]
    stored = _captured(True, *_carrying(kinds))
    for span, kind in zip(stored, kinds, strict=True):
        assert span.attrs[INPUTS] == PROMPT and span.attrs[OUTPUTS] == ANSWER, kind


@needs_otel
def test_with_content_off_a_model_call_with_one_of_the_two_keys_loses_that_one() -> None:
    only_in, only_out = _captured(
        False,
        {"at": 0, TYPE: '"CHAT_MODEL"', INPUTS: PROMPT},
        {"at": 1, TYPE: '"CHAT_MODEL"', OUTPUTS: ANSWER},
    )
    assert INPUTS not in only_in.attrs and OUTPUTS not in only_out.attrs
    assert only_in.kind == only_out.kind == "llm"


@needs_otel
def test_with_content_off_a_model_call_still_open_at_a_snapshot_stores_neither_key() -> None:
    """A snapshot reads a span that has not ended; the same keys are dropped from it."""
    result = isolated(child_capture, False, _carrying([{TYPE: '"TOOL"'}, {TYPE: '"CHAT_MODEL"'}]), True)
    assert result["active"] is True and result["snapshot"] is not None
    tool, model = sorted(Trace.from_dict(result["snapshot"]).spans, key=lambda s: int(s.attrs["at"]))
    assert (tool.kind, model.kind) == ("tool", "llm") and model.end_ns is None
    assert tool.attrs[INPUTS] == PROMPT and tool.attrs[OUTPUTS] == ANSWER
    assert INPUTS not in model.attrs and OUTPUTS not in model.attrs
    assert model.attrs[USAGE] == COUNTS


def _conversation_attributes(case: str) -> list[dict[str, Any]]:
    """The attributes of each span of the capture's first conversation of a case, as text."""
    by_trace: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for raw in _raw_spans():
        by_trace[raw["traceId"]].append(raw)
    for raws in by_trace.values():
        held = [{a["key"]: a["value"]["stringValue"] for a in raw["attributes"] if "stringValue" in a["value"]} for raw in raws]
        if any(a.get("case.id") == case for a in held):
            return held
    raise LookupError(case)


@needs_otel
@pytest.mark.parametrize("content", [False, True])
def test_a_conversation_of_the_capture_through_capture(content: bool) -> None:
    """The eight spans of the four-call conversation, emitted again inside a capture block: the
    four model calls store no input and no output with content off, and all of it with content
    on; the tool spans and the root keep theirs either way; the counts are read either way."""
    spans = _conversation_attributes("c06")
    result = isolated(child_capture, content, spans)
    assert result["active"] is True
    stored = Trace.from_dict(result["meta"]).spans
    assert Counter(s.kind for s in stored) == {"llm": 4, "tool": 3, "other": 1}
    assert _numbers([s.to_dict() for s in stored]) == BY_CASE["c06"]
    for span in stored:
        dropped = span.kind == "llm" and not content
        assert (INPUTS in span.attrs) is (not dropped), (span.kind, sorted(span.attrs))
    carried = Counter(key for a in spans for key in (INPUTS, OUTPUTS) if key in a)
    kept = Counter(key for s in stored for key in (INPUTS, OUTPUTS) if key in s.attrs)
    model = Counter(key for a in spans if a[TYPE] == '"CHAT_MODEL"' for key in (INPUTS, OUTPUTS) if key in a)
    assert kept == (carried if content else carried - model)
