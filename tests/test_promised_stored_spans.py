"""What a stored span holds, held to the stability page's own tables.

``docs/stability.md``'s "The Python names" carries, for stored spans:

- a table headed ``Span field | Holds``: one row per field a stored span keeps, the field in
  backticks first, then what it holds, with each Python type in backticks (``str``, ``int``,
  ``dict``, ``None``); the ``kind`` row says ``KINDS``; the ``error`` row says what it holds, the
  span's status message ahead of ``error.type``;
- a table headed ``Key | Where it goes``: one row per attribute key the store reads by name. A row
  whose second cell opens ``field`` names a key read into a span field and so never in ``attrs``
  (the field in backticks); one that opens ``out`` names a key routed out of the envelope, a key
  ending ``.`` standing for every key under that prefix; one that opens ``stays`` names a key that
  stays in ``attrs`` whatever its size;
- the call ``Store.read(run, meta=False, trace="envelope")``, its ``trace`` column, what the
  envelope is, and the size, 8,192 bytes, over which any other attribute is routed out.

The spans are read two ways another tool reads them: from a run a sweep stored, whose rollout
records its spans, and from an OpenTelemetry trace imported with ``from_otel``. The expected
envelope is computed from the page's own routing table, so a page and a build that disagree fail.

Amendment 2026-12-10 (PR-8, PR-10, PR-12 P-8): written for 0.7.1's promises.

Amended 2026-12-10 (PA-2): the observation keys stay a closed list within ``/1``; the lifted keys
are an open list under one rule the page states, that a key lifted into a field in a later release
is also kept in ``attrs``. The lifted-key test now holds that every key the build lifts is on the
page and that the page states that rule; a new test holds the rule for today's build, a key on
neither list staying in ``attrs``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from test_lr_m1_contract import TICK, page, prove, section, tables

from poisson_prove import compare, trace
from poisson_prove.store import Store

#: The fields another tool reads from a stored span.
FIELDS = (
    "kind", "name", "parent_id", "span_id", "start_ns", "end_ns", "error", "operation", "step_name", "attrs", "tokens",
    "attempt",
)
#: Short attributes nobody named, which must stay in ``attrs``.
SHORT = {"poisson.simulated_user": "alice", "tool.name": "lookup", "graph.node.id": "n1", "agent.name": "planner"}
LIMIT = 8192
ROUTING = "the routing size"

ROLLOUTS = '''\
from poisson_prove import Episode, record
from poisson_prove.trace import TRUNCATED_KEY, collect, from_otel

SHORT = {short!r}
AT = "a" * {limit}
OVER = "o" * ({limit} + 1)
WRAPPED = {{TRUNCATED_KEY: {{"head": "h", "tail": "t", "bytes_original": 99}}}}


def payload():
    def text(key, value):
        return {{"key": key, "value": {{"stringValue": value}}}}

    return {{"resourceSpans": [{{"scopeSpans": [{{"spans": [
        {{"traceId": "0af7651916cd43dd8448eb211c80319c", "spanId": "b7ad6b7169203331", "name": "execute_tool lookup",
          "startTimeUnixNano": "1000", "endTimeUnixNano": "2000",
          "status": {{"code": 2, "message": "HTTP 400: bad request"}},
          "attributes": [
              text("gen_ai.operation.name", "execute_tool"), text("gen_ai.tool.name", "lookup_order"),
              text("error.type", "BadRequest"), text("gen_ai.tool.call.arguments", "{{}}"),
              text("poisson_prove.step_name", "find"), {{"key": "poisson_prove.attempt", "value": {{"intValue": "2"}}}},
              text("poisson_prove.episode", "e-1"), text("at.limit", AT), text("over.limit", OVER),
              *[text(k, v) for k, v in SHORT.items()],
          ]}},
        {{"traceId": "0af7651916cd43dd8448eb211c80319c", "spanId": "c7ad6b7169203331", "parentSpanId": "b7ad6b7169203331",
          "name": "chat", "startTimeUnixNano": "1100", "endTimeUnixNano": "1900", "status": {{"code": 2}},
          "attributes": [text("gen_ai.operation.name", "chat"), text("error.type", "Timeout"),
                         text("gen_ai.request.model", "m-1")]}},
    ]}}]}}]}}


def recorded(cfg, seed):
    with collect() as held:
        with record("agent", "plan", step_name="plan", attempt=1):
            with record("tool", "lookup", input={{"q": 1}}, step_name="find", attempt=1,
                        attrs={{**SHORT, "at.limit": AT, "over.limit": OVER, "gen_ai.input.messages": "hi",
                                "gen_ai.prompt.0.content": "hi", "cut.value": WRAPPED}}) as span:
                span.output = {{"a": 2}}
                span.tokens = {{"in": 3, "out": 4}}
                span.error = "boom"
    return Episode(outcome="completed", t=1.0, horizon=2.0, meta={{"trace": held.trace.to_dict()}})


def imported(cfg, seed):
    return Episode(outcome="completed", t=1.0, horizon=2.0, meta={{"trace": from_otel(payload()).to_dict()}})
'''

SPEC = """\
target = "spans:{function}"
target_id = "spans"
t_unit = "steps"
replicates = 2

[axes.scenario]
type = "categorical"
values = ["a"]
"""

HOW = ("recorded", "imported")


@pytest.fixture(scope="module")
def swept(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A store a sweep of this build wrote: one run whose rollout records its spans, one whose
    rollout imports an OpenTelemetry trace."""
    work = tmp_path_factory.mktemp("spans") / "work"
    work.mkdir()
    (work / "spans.py").write_text(ROLLOUTS.format(short=SHORT, limit=LIMIT), encoding="utf-8")
    for function in HOW:
        (work / f"{function}.toml").write_text(SPEC.format(function=function), encoding="utf-8")
        ran = prove(work, "--store", "runs", "sweep", "--yes", "--json", "--max-mde", "1", f"{function}.toml", "--name", function)
        assert ran.code == 0, ran.err[-1500:]
    return work / "runs"


def rows(store: Path, name: str, **how: Any) -> list[dict[str, Any]]:
    return list(Store(store).read(compare.resolve(store, name), **how).to_dict("records"))


def by_id(spans: list[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {span["span_id"]: span for span in spans}


# ---------- the page, read ----------


def body() -> str:
    return section(page(), "python names")


def flat(text: str) -> str:
    return " ".join(text.split())


def table_headed(*heads: str) -> list[list[str]]:
    found = [
        t for t in tables(body())
        if len(t[0]) == len(heads) and all(cell.lower().startswith(h) for cell, h in zip(t[0], heads, strict=True))
    ]
    assert len(found) == 1, f"{len(found)} tables headed {' | '.join(heads)} under The Python names"
    return found[0][1:]


def page_fields() -> dict[str, str]:
    out = {}
    for field, holds in table_headed("span field", "holds"):
        (name,) = TICK.findall(field)
        out[name] = holds
    return out


def page_keys() -> dict[str, str]:
    """The routing table: each key to ``field``, ``out`` or ``stays``."""
    out = {}
    for key, where in table_headed("key", "where it goes"):
        (name,) = TICK.findall(key)
        word = where.strip().split()[0].lower().strip(":,")
        assert word in ("field", "out", "stays"), (name, where)
        out[name] = word
    return out


def page_says_out(key: str, keys: Mapping[str, str]) -> bool:
    return any(where == "out" and (key == name or (name.endswith(".") and key.startswith(name))) for name, where in keys.items())


_PY = {"str": str, "int": int, "dict": dict}


def holds_types(cell: str) -> tuple[set[type], bool]:
    named = TICK.findall(cell)
    return {_PY[n] for n in named if n in _PY}, "None" in named


def expected_envelope_attrs(attrs: Mapping[str, Any], keys: Mapping[str, str]) -> dict[str, Any]:
    """The attributes the page says stay in the envelope: not routed out by key, not a cut value's
    wrapper, not over the routing size, but a ``stays`` key always."""

    def routed(key: str, value: Any) -> bool:
        if keys.get(key) == "stays":
            return False
        if page_says_out(key, keys):
            return True
        if isinstance(value, Mapping) and set(value) == {trace.TRUNCATED_KEY}:
            return True
        size = len(value.encode("utf-8")) if isinstance(value, str) else len(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        return size > LIMIT

    return {k: v for k, v in attrs.items() if not routed(k, v)}


# ---------- (1) the fields ----------


@pytest.mark.parametrize("field", FIELDS)
def test_each_span_field_another_tool_reads_is_on_the_page(field: str) -> None:
    assert field in page_fields(), f"{field} is not in the stored span's fields"


@pytest.mark.parametrize("how", HOW)
def test_every_field_the_page_lists_is_on_each_stored_span_with_the_type_it_says(how: str, swept: Path) -> None:
    fields = page_fields()
    for row in rows(swept, how, meta=False, trace="envelope"):
        for span in row["trace"]["spans"]:
            for field, holds in fields.items():
                assert field in span, (how, field)
                types, nullable = holds_types(holds)
                value = span[field]
                if value is None:
                    assert nullable, (how, field, holds)
                else:
                    assert types and isinstance(value, tuple(types)) and not isinstance(value, bool), (how, field, value, holds)


def test_the_kind_row_says_kinds_and_every_stored_kind_is_one_of_them(swept: Path) -> None:
    assert "KINDS" in TICK.findall(page_fields()["kind"])
    assert set(trace.KINDS) >= {"llm", "tool", "retrieval", "db", "http", "agent", "other"}
    for how in HOW:
        for row in rows(swept, how, meta=False, trace="envelope"):
            assert {span["kind"] for span in row["trace"]["spans"]} <= set(trace.KINDS)


def test_a_recorded_spans_fields_are_stored_as_recorded(swept: Path) -> None:
    for row in rows(swept, "recorded", meta=False, trace="envelope"):
        spans = {span["name"]: span for span in row["trace"]["spans"]}
        plan, lookup = spans["plan"], spans["lookup"]
        assert (plan["kind"], plan["name"], plan["parent_id"]) == ("agent", "plan", None)
        assert (lookup["kind"], lookup["name"], lookup["parent_id"]) == ("tool", "lookup", plan["span_id"])
        assert (lookup["step_name"], lookup["attempt"], lookup["error"]) == ("find", 1, "boom")
        assert lookup["tokens"] == {"in": 3, "out": 4}
        assert isinstance(lookup["start_ns"], int) and lookup["end_ns"] >= lookup["start_ns"]


# ---------- (2) the envelope ----------


def test_the_page_gives_the_envelope_call_and_its_trace_column() -> None:
    said = TICK.findall(body())
    assert 'Store.read(run, meta=False, trace="envelope")' in said, [s for s in said if "read" in s]
    assert "trace" in said
    assert "envelope" in flat(body()).lower()


def test_the_page_says_the_envelope_lacks_each_spans_input_and_output() -> None:
    """The envelope is the full trace less the observation values: each span's ``input`` and
    ``output`` as well as the attributes routed out."""
    paragraphs = [p for p in re.split(r"\n\s*\n|\n(?=- )", body()) if "envelope" in p]
    assert any({"input", "output"} <= set(TICK.findall(p)) for p in paragraphs), paragraphs


@pytest.mark.parametrize("how", HOW)
def test_the_envelope_call_gives_a_trace_column_last_and_meta_without_a_trace(how: str, swept: Path) -> None:
    frame = Store(swept).read(compare.resolve(swept, how), meta=False, trace="envelope")
    assert list(frame.columns)[-1] == "trace"
    for row in frame.to_dict("records"):
        assert isinstance(row["trace"], dict) and isinstance(row["trace"]["spans"], list)


@pytest.mark.parametrize("how", HOW)
def test_the_envelope_is_the_full_trace_less_input_output_and_the_attributes_the_page_routes_out(how: str, swept: Path) -> None:
    keys = page_keys()
    full = rows(swept, how)
    envelope = rows(swept, how, meta=False, trace="envelope")
    assert len(full) == len(envelope) == 2
    for whole, cut in zip(full, envelope, strict=True):
        whole_trace, cut_trace = whole["meta"]["trace"], cut["trace"]
        assert {k: v for k, v in whole_trace.items() if k != "spans"} == {k: v for k, v in cut_trace.items() if k != "spans"}
        assert [s["span_id"] for s in whole_trace["spans"]] == [s["span_id"] for s in cut_trace["spans"]]
        for w, c in zip(whole_trace["spans"], cut_trace["spans"], strict=True):
            assert c["input"] is None and c["output"] is None
            assert c["attrs"] == expected_envelope_attrs(w["attrs"], keys), (how, sorted(w["attrs"]), sorted(c["attrs"]))
            rest = {k for k in w if k not in ("input", "output", "attrs")}
            assert {k: w[k] for k in rest} == {k: c[k] for k in rest}


# ---------- (3) what stays in attrs ----------


@pytest.mark.parametrize("how", HOW)
def test_a_short_attribute_nobody_named_stays_in_the_envelope(how: str, swept: Path) -> None:
    for row in rows(swept, how, meta=False, trace="envelope"):
        carrying = [s for s in row["trace"]["spans"] if "tool.name" in s["attrs"] or s["name"] in ("lookup", "lookup_order")]
        assert carrying
        for span in carrying:
            assert {k: span["attrs"].get(k) for k in SHORT} == SHORT, (how, span["attrs"])


@pytest.mark.parametrize("how", HOW)
def test_an_attribute_of_exactly_the_routing_size_stays_and_one_byte_more_goes(how: str, swept: Path) -> None:
    for row in rows(swept, how, meta=False, trace="envelope"):
        (span,) = [s for s in row["trace"]["spans"] if "agent.name" in s["attrs"]]
        assert span["attrs"].get("at.limit") == "a" * LIMIT
        assert "over.limit" not in span["attrs"]
    for row in rows(swept, how):
        (span,) = [s for s in row["meta"]["trace"]["spans"] if "agent.name" in s["attrs"]]
        assert span["attrs"]["over.limit"] == "o" * (LIMIT + 1)


def test_the_page_names_the_routing_size_and_the_build_routes_at_it() -> None:
    words = flat(body())
    assert "8,192 bytes" in words or "8192 bytes" in words, "the page does not give the routing size"
    assert "OBSERVATION_ROUTING_BYTES" in TICK.findall(body())
    assert trace.OBSERVATION_ROUTING_BYTES == LIMIT


def test_a_cut_values_wrapper_leaves_the_envelope(swept: Path) -> None:
    for row in rows(swept, "recorded", meta=False, trace="envelope"):
        assert all("cut.value" not in s["attrs"] for s in row["trace"]["spans"])
    whole = [s for row in rows(swept, "recorded") for s in row["meta"]["trace"]["spans"] if "cut.value" in s["attrs"]]
    assert whole and all(set(s["attrs"]["cut.value"]) == {trace.TRUNCATED_KEY} for s in whole)


def test_the_page_routes_every_observation_key_of_the_build_out() -> None:
    """The observation keys are a closed list on the page: every exact key and every prefix the
    build routes out by key is a row, and no row says ``out`` for a key the build keeps."""
    keys = page_keys()
    out = {k for k, where in keys.items() if where == "out"}
    exact = set(trace.OBSERVATION_KEYS)
    prefixes = {k for k in out if k.endswith(".")}
    assert exact <= out, sorted(exact - out)
    assert {k for k in out if not k.endswith(".")} <= exact, sorted({k for k in out if not k.endswith(".")} - exact)
    for prefix in prefixes:
        assert f"{prefix}x" in trace.OBSERVATION_KEYS, prefix
    for probe in ("gen_ai.prompt.0.content", "gen_ai.completion.0.content", "llm.input_messages.0", "llm.output_messages.0"):
        assert probe in trace.OBSERVATION_KEYS and page_says_out(probe, keys), probe


def test_the_page_lists_every_key_the_build_reads_into_a_field_and_states_the_copy_rule() -> None:
    """The lifted keys are an open list on the page: every key the build lifts today is on it (a
    key the build lifts that the page does not name, or one the page says is lifted that the build
    keeps, fails by its name), and the page says that a key lifted into a field in a later release
    is also kept in ``attrs``."""
    lifted = {k for k, where in page_keys().items() if where == "field"}
    build = set(trace._LIFTED_KEYS)
    assert lifted == build, {"not on the page": sorted(build - lifted), "not lifted": sorted(lifted - build)}
    sentences = re.split(r"(?<=[.:;])\s+", flat(body()))
    rule = [
        s for s in sentences
        if "later release" in s.lower() and "lifted" in s.lower() and "`attrs`" in s and re.search(r"\balso\b", s)
    ]
    assert rule, "the page does not say a key lifted in a later release is also kept in attrs"


#: Keys on neither of the page's lists, as another tool might set them.
NEITHER = {"llm.token_count.prompt": 12, "agent.name": "planner", "custom.flag": True, "graph.node.id": "n1"}


def test_a_key_on_neither_list_stays_in_attrs_of_the_span_and_of_the_envelope() -> None:
    """The copy rule as today's build can hold it: a key the page neither lifts nor routes out is
    kept in ``attrs`` when imported and stays in the envelope."""
    keys = page_keys()
    for key in NEITHER:
        assert key not in keys and not page_says_out(key, keys), key
        assert key not in trace._LIFTED_KEYS and key not in trace.OBSERVATION_KEYS, key

    def value(v: Any) -> dict[str, Any]:
        if isinstance(v, bool):
            return {"boolValue": v}
        return {"intValue": str(v)} if isinstance(v, int) else {"stringValue": v}

    imported = trace.from_otel([{"spanId": "aa", "name": "s", "startTimeUnixNano": "1", "endTimeUnixNano": "2",
                                 "attributes": [{"key": k, "value": value(v)} for k, v in NEITHER.items()]}])
    assert {k: imported.spans[0].attrs.get(k) for k in NEITHER} == NEITHER
    envelope, _ = trace.split(imported)
    assert {k: envelope["spans"][0]["attrs"].get(k) for k in NEITHER} == NEITHER


def test_the_routing_stamps_stay_whatever_their_size() -> None:
    keys = page_keys()
    assert keys.get("poisson_prove.episode") == "stays" and keys.get("poisson_prove.run_id") == "stays", keys
    big = "e" * (LIMIT + 10)
    imported = trace.from_otel([{"spanId": "aa", "name": "s", "startTimeUnixNano": "1", "endTimeUnixNano": "2",
                                 "attributes": [{"key": "poisson_prove.episode", "value": {"stringValue": big}}]}])
    envelope, _ = trace.split(imported)
    assert envelope["spans"][0]["attrs"]["poisson_prove.episode"] == big


@pytest.mark.parametrize(
    ("key", "field", "value", "stored"),
    [
        ("poisson_prove.step_name", "step_name", {"stringValue": "find"}, "find"),
        ("poisson_prove.attempt", "attempt", {"intValue": "3"}, 3),
        ("poisson_prove.outcome", "outcome", {"stringValue": "pass"}, "pass"),
        ("gen_ai.tool.name", "name", {"stringValue": "lookup_order"}, "lookup_order"),
    ],
)
def test_a_prove_span_attribute_becomes_the_field_the_page_names(key: str, field: str, value: Any, stored: Any) -> None:
    keys = page_keys()
    assert keys.get(key) == "field", (key, keys.get(key))
    (row,) = [r for r in table_headed("key", "where it goes") if TICK.findall(r[0]) == [key]]
    assert field in TICK.findall(row[1]), row
    span = trace.from_otel([{"spanId": "aa", "name": "raw", "startTimeUnixNano": "1", "endTimeUnixNano": "2",
                             "attributes": [{"key": key, "value": value}]}]).spans[0]
    assert getattr(span, field) == stored and key not in span.attrs


# ---------- (4) and (5): the import ----------


def test_from_otel_and_kinds_are_the_trace_modules_public_names() -> None:
    assert {"from_otel", "KINDS"} <= set(trace.__all__)
    assert isinstance(trace.from_otel({"resourceSpans": []}), trace.Trace)


def test_the_tool_name_of_an_imported_span_is_its_name(swept: Path) -> None:
    for row in rows(swept, "imported", meta=False, trace="envelope"):
        names = [s["name"] for s in row["trace"]["spans"]]
        assert names == ["lookup_order", "m-1"], names


# ---------- what error holds, stated as it is ----------


def test_the_error_row_says_the_status_message_comes_ahead_of_error_type() -> None:
    holds = page_fields()["error"]
    words = flat(holds).lower()
    assert "error.type" in TICK.findall(holds) and "message" in words, holds
    assert words.index("message") < words.index("error.type"), holds


def test_an_imported_spans_error_is_its_status_message_and_else_its_error_type(swept: Path) -> None:
    for row in rows(swept, "imported", meta=False, trace="envelope"):
        tool, chat = row["trace"]["spans"]
        assert tool["error"] == "HTTP 400: bad request"
        assert chat["error"] == "Timeout"
