"""The lab release, module M1, part 2: the Python names a tool may rely on. The frozen tests for
invariants N1 to N9 (Lab Release Spec section 3; LR-13 to LR-17 as ruled 2026-11-28).

What this part promises, in one line: ``Store.read`` and ``Store.manifest`` are documented with
their columns and fields as the way to read stored conversations, ``poisson_prove.plain`` is
public for its two constants, and ``poisson_prove.stats.DEFAULT_Q`` is the level the commands
read a comparison at. No test here calls a model, a cloud account or any paid service.

**Readings, named here.**

- (a) *The columns table is the list* (N1, LR-16). ``docs/python.md``'s ``poisson_prove.store``
  section holds one table whose first three columns are ``Column``, ``Type`` and ``Null``. A type
  cell opens with the Python type in backticks; a null cell opens ``never``, or names ``None`` in
  backticks, or says ``NaN``. The test reads the table and holds every row of every run it reads
  to it, so the page and the reader cannot drift.
- (b) *Rows are read as a tool reads them*: ``Store(root).read(run)`` and then
  ``to_dict("records")``. A column whose null is ``None`` never holds NaN, on pandas 2 and on
  pandas 3 alike (measured on 2.3.3 and 3.1.1 with 0.5.0; ``test_a22_pandas3.py`` holds the same
  rule for the readers inside Prove).
- (c) *Stored order* (N2): the spans of ``meta["trace"]["spans"]`` are in the order the rollout
  recorded them, whatever their names.
- (d) *No extra* (N5): the store imports and reads in a process where no module of an optional
  extra is loaded, and pandas is a requirement of the package itself. That a fresh install from
  the wheel works is the packaging tests' (slow), unchanged.
- (e) *The serve page's label* (N6): each row of the page's summary that says how sure it is
  carries the label the table gives for that condition's ``q``.
- (f) *The same object* (N7): the core's default level is ``stats.DEFAULT_Q`` itself, the two
  commands' help prints it as the default of ``--q``, and a comparison with no ``--q`` prints it.
- (h) *The values* (LR-14): the three pairs of ``CONFIDENCE_THRESHOLDS``, ``TOO_SMALL_TO_TELL``
  and ``DEFAULT_Q`` are held as 0.5.0 has them. A value may change with a ``Changed`` entry; the
  test that holds it then moves with it, by ruling.
- (g) *The docs* are pinned by facts, not sentences (N8).

**Seams.** The public sets of every module, and that ``docs/python.md`` lists each name with its
meaning, are PF5.1's and PF5.2's, moved by LR-13 in ``test_pf5_api_core.py``. What a stored trace
is and how it is cut are A7's and A8's. The contract tests of the four documents are in
``test_lr_m1_contract.py``.

**Suite.** The code suite.

**Invariant-to-test map**

| invariant | tests |
|---|---|
| N1 the fourteen columns, their order, their types and nulls | ``test_n1_*`` |
| N2 ``trace="full"`` is the default; a stored trace reads back in order; none stored, no key | ``test_n2_*`` |
| N3 a span's ``outcome`` and ``outcome_by`` | ``test_n3_*`` |
| N4 the manifest's salt and target | ``test_n4_*`` |
| N5 no extra is needed | ``test_n5_*`` |
| N6 ``plain``'s two constants | ``test_n6_*`` |
| N7 ``stats.DEFAULT_Q`` | ``test_n7_*`` |
| N8 ``docs/python.md`` | ``test_n8_*``, and PF5.1 and PF5.2 (moved) |
| N9 the docstring | ``test_n9_*`` |
"""

from __future__ import annotations

import dataclasses
import importlib.metadata
import math
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from test_lr_m1_contract import (
    COMMANDS,
    DOCS,
    TICK,
    Ran,
    child_env,
    prove,
    replayed,  # noqa: F401
    tables,
    work,  # noqa: F401
)

from poisson_prove import compare
from poisson_prove.store import RunManifest, Store

PYTHON_MD = DOCS / "python.md"

#: Section 3.2, as measured on 0.5.0 with pandas 2.3.3 and pandas 3.1.1: the column, its type in a
#: row, and what a row with no value holds.
COLUMNS: list[tuple[str, type, str]] = [
    ("run_id", str, "never"),
    ("config_hash", str, "never"),
    ("config", dict, "never"),
    ("seed", int, "never"),
    ("replicate_index", int, "never"),
    ("outcome", str, "None"),
    ("t", float, "NaN"),
    ("horizon", float, "NaN"),
    ("confidence", float, "NaN"),
    ("meta", dict, "never"),
    ("error", str, "None"),
    ("wall_time", float, "never"),
    ("backend_meta", dict, "never"),
    ("case_id", str, "None"),
]
_TYPES = {"str": str, "int": int, "float": float, "dict": dict}

#: Section 3.1: the fields of a run's manifest the page lists.
MANIFEST_FIELDS = (
    "run_id", "target_id", "t_unit", "run_salt", "axis_types", "backend", "environment", "retain_traces_for",
    "status", "created_at", "poisson_prove_version", "schema_version", "declared", "name", "note",
)

SPEC = """\
target = "traced:{function}"
target_id = "traced"
t_unit = "steps"
replicates = 3

[axes.scenario]
type = "categorical"
values = ["refund", "search"]
"""
#: A rollout that records four spans in an order that is not their names', two of them judged.
TRACED = '''\
from poisson_prove import Episode, record
from poisson_prove.trace import collect


def rollout(cfg, seed):
    with collect() as held:
        with record("tool", "zeta"):
            pass
        with record("llm", "judge") as span:
            span.outcome = "pass"
            span.outcome_by = "llm"
        with record("tool", "alpha"):
            pass
        with record("tool", "mid") as span:
            span.outcome = "refused"
            span.outcome_by = "code"
    meta = {"trace": held.trace.to_dict(), "case_id": f"case-{seed % 3}"}
    return Episode(outcome="completed", t=4.0, horizon=8.0, meta=meta)


def bare(cfg, seed):
    return Episode(outcome="completed", t=1.0, horizon=8.0)
'''


def store_section() -> str:
    text = PYTHON_MD.read_text(encoding="utf-8")
    body = re.split(r"^## .*`poisson_prove\.store`.*$", text, maxsplit=1, flags=re.MULTILINE)
    assert len(body) == 2, "docs/python.md has no section for poisson_prove.store"
    return re.split(r"^## ", body[1], maxsplit=1, flags=re.MULTILINE)[0]


def page_columns() -> list[tuple[str, type, str]]:
    """Reading (a): the columns table of ``docs/python.md``."""
    heads = ("column", "type", "null")
    found = [t for t in tables(store_section()) if len(t[0]) >= 3 and all(cell.lower().startswith(head) for cell, head in zip(t[0], heads, strict=False))]
    assert len(found) == 1, f"{len(found)} tables headed Column, Type, Null under poisson_prove.store"
    out = []
    for name, kind, null, *_ in found[0][1:]:
        named, kinds = TICK.findall(name), TICK.findall(kind)
        assert len(named) == 1 and kinds and kinds[0] in _TYPES and kind.startswith("`"), (name, kind)
        if null.lower().startswith("never"):
            holds = "never"
        elif "`None`" in null and "NaN" not in null:
            holds = "None"
        else:
            assert null.startswith("NaN"), (name, null)
            holds = "NaN"
        out.append((named[0], _TYPES[kinds[0]], holds))
    return out


def records(store: Path, run: str, **how: Any) -> list[dict[str, Any]]:
    """Reading (b)."""
    return list(Store(store).read(compare.resolve(store, run), **how).to_dict("records"))


def not_a_number(value: object) -> bool:
    return isinstance(value, float) and math.isnan(value)


def without_nan(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key: None if not_a_number(value) else value for key, value in row.items()} for row in rows]


@pytest.fixture
def traced(work: Path) -> Path:  # noqa: F811
    """A store swept by this build: one run whose rows each hold a trace and name a case, one
    whose rows hold neither, and one paired with the first at fewer replicates."""
    (work / "traced.py").write_text(TRACED, encoding="utf-8")
    swept = ("sweep", "--yes", "--json", "--max-mde", "1", "--store", "traced-runs")
    for function in ("rollout", "bare"):
        (work / f"{function}.toml").write_text(SPEC.format(function=function), encoding="utf-8")
        ran = prove(work, *swept, f"{function}.toml", "--name", function)
        assert ran.code == 0, ran.err[-800:]
    ran = prove(work, *swept, "bare.toml", "--name", "fewer", "--pair-with", "rollout", "--replicates", "2")
    assert ran.code == 0, ran.err[-800:]
    return work / "traced-runs"


# ---------- N1 ----------


def test_n1_the_pages_columns_table_is_the_specs_fourteen_in_their_order() -> None:
    """N1, LR-16, reading (a): ``docs/python.md`` gives the fourteen columns in the reader's
    order, each with its type in a row and what a row with no value holds."""
    assert page_columns() == COLUMNS


#: The corpus's runs read here: every rollout returned, every rollout raised, a run stopped
#: short, and a run whose rows hold traces.
READ = [("listing-runs", "noted"), ("listing-runs", "raised"), ("listing-runs", "partial"), ("quickstart-runs", "latest")]


@pytest.mark.parametrize(("store", "run"), READ, ids=[run for _, run in READ])
def test_n1_a_stored_run_reads_as_the_pages_columns_in_order_sorted_with_none_never_nan(store: str, run: str, work: Path) -> None:  # noqa: F811
    """N1, readings (a) and (b): the frame has exactly the page's columns in that order, sorted by
    condition and then replicate; each value has its column's type or its column's null, and a
    column whose null is ``None`` never holds NaN. ``meta=False`` reads every column but ``meta``
    and ``backend_meta``."""
    columns = page_columns()
    root = work / store
    run_id = compare.resolve(root, run)
    frame = Store(root).read(run_id)
    assert list(frame.columns) == [name for name, _, _ in columns]
    rows = list(frame.to_dict("records"))
    assert rows and [(r["config_hash"], r["replicate_index"]) for r in rows] == sorted((r["config_hash"], r["replicate_index"]) for r in rows)
    wrong = []
    for row in rows:
        for name, kind, null in columns:
            value = row[name]
            right = type(value) is kind and not not_a_number(value)
            if not right and not (null == "None" and value is None) and not (null == "NaN" and not_a_number(value)):
                wrong.append((name, value))
    assert not wrong, wrong[:10]
    assert {row["run_id"] for row in rows} == {run_id} and all(re.fullmatch(r"[0-9a-f]{16}", row["config_hash"]) for row in rows)
    if run == "raised":
        assert all(row["outcome"] is None and isinstance(row["error"], str) and not_a_number(row["t"]) for row in rows)
    else:
        assert all(isinstance(row["outcome"], str) and row["error"] is None and row["t"] >= 0 for row in rows)
    assert list(Store(root).read(run_id, meta=False).columns) == [name for name, _, _ in columns if name not in ("meta", "backend_meta")]


def test_n1_a_case_the_rollout_named_reads_as_a_string_in_case_id(traced: Path) -> None:
    """N1: ``case_id`` is the case the rollout named, a ``str``; ``None`` when it named none."""
    assert {row["case_id"] for row in records(traced, "rollout")} <= {"case-0", "case-1", "case-2"}
    assert {row["case_id"] for row in records(traced, "bare")} == {None}


# ---------- N2 ----------


def test_n2_trace_full_is_the_default_and_a_stored_trace_reads_back_in_the_order_recorded(traced: Path) -> None:
    """N2, reading (c): ``read(run, trace="full")`` is ``read(run)``; a row stored with a trace
    has ``meta["trace"]["spans"]`` as a list, its spans in the order the rollout recorded them."""
    rows = records(traced, "rollout")
    assert without_nan(records(traced, "rollout", trace="full")) == without_nan(rows)
    assert len(rows) == 6
    for row in rows:
        spans = row["meta"]["trace"]["spans"]
        assert isinstance(spans, list)
        assert [span["name"] for span in spans] == ["zeta", "judge", "alpha", "mid"]
        assert [span["name"] for span in spans if span["kind"] == "tool"] == ["zeta", "alpha", "mid"]


def test_n2_a_row_stored_without_a_trace_has_no_trace_key_in_meta(traced: Path, work: Path) -> None:  # noqa: F811
    """N2: for a row stored without a trace, ``"trace" not in meta``: steps not recorded, which
    is not a trace with no step."""
    for store, run in ((traced, "bare"), (work / "listing-runs", "noted")):
        rows = records(store, run)
        assert rows and all(isinstance(row["meta"], dict) and "trace" not in row["meta"] for row in rows)


# ---------- N3 ----------


def test_n3_a_span_reads_back_with_its_outcome_and_who_judged_it_or_with_neither(traced: Path) -> None:
    """N3, LR-17: a span stored with ``outcome`` and ``outcome_by`` reads back with both,
    ``outcome_by`` one of ``OUTCOME_BY``; a span stored without reads back with both ``None``.
    Every span has the keys the page gives a span."""
    from poisson_prove.trace import OUTCOME_BY

    assert set(OUTCOME_BY) == {"code", "llm", "self", "human"}
    for row in records(traced, "rollout"):
        spans = {span["name"]: span for span in row["meta"]["trace"]["spans"]}
        assert (spans["judge"]["outcome"], spans["judge"]["outcome_by"]) == ("pass", "llm")
        assert (spans["mid"]["outcome"], spans["mid"]["outcome_by"]) == ("refused", "code")
        assert {span["outcome_by"] for span in spans.values()} - {None} <= set(OUTCOME_BY)
        for name in ("zeta", "alpha"):
            assert (spans[name]["outcome"], spans[name]["outcome_by"]) == (None, None)
        needed = {"span_id", "parent_id", "kind", "name", "start_ns", "end_ns", "error", "outcome", "outcome_by"}
        assert all(needed <= set(span) for span in spans.values())


# ---------- N4 ----------


def test_n4_the_manifest_gives_the_salt_a_pair_shares_and_the_target_the_sweep_ran(work: Path, traced: Path) -> None:  # noqa: F811
    """N4: ``Store.manifest(run).run_salt`` is the string the two runs of a pair share, and a run
    swept apart has another; ``environment["import_path"]`` is the target the sweep ran and
    ``environment["sweep"]["replicates"]`` its replicates; the manifest has the page's fields.
    Read on runs 0.5.0 wrote and on runs this build wrote."""
    ours = Store(traced)
    first, apart, fewer = (ours.manifest(compare.resolve(traced, name)) for name in ("rollout", "bare", "fewer"))
    assert first.run_salt == fewer.run_salt != apart.run_salt
    assert (first.environment["import_path"], fewer.environment["import_path"]) == ("traced:rollout", "traced:bare")
    assert (first.environment["sweep"]["replicates"], fewer.environment["sweep"]["replicates"]) == (3, 2)
    root = work / "words-runs"
    store = Store(root)
    assert set(store.runs()) >= {compare.resolve(root, name) for name in ("base", "safer", "fresh")}
    base, safer, fresh, fewer = (store.manifest(compare.resolve(root, name)) for name in ("base", "safer", "fresh", "fewer-replicates"))
    assert isinstance(base, RunManifest) and isinstance(base.run_salt, str) and base.run_salt
    assert base.run_salt == safer.run_salt == fewer.run_salt != fresh.run_salt
    assert base.environment["import_path"] == "stability_targets:rollout"
    assert safer.environment["import_path"] == "stability_targets:rollout_safer"
    assert (base.environment["sweep"]["replicates"], fewer.environment["sweep"]["replicates"]) == (200, 100)
    assert set(MANIFEST_FIELDS) <= {field.name for field in dataclasses.fields(RunManifest)}
    assert (base.status, base.t_unit, base.target_id, base.name) == ("complete", "steps", "stability", "base")


# ---------- N5 ----------

NO_EXTRA = """\
import sys
from poisson_prove.store import Store
from poisson_prove import compare

rows = Store(sys.argv[1]).read(compare.resolve(sys.argv[1], sys.argv[2])).to_dict("records")
extras = sorted(name for name in sys.modules if name.split(".")[0] in ("modal", "burla", "botocore", "openai", "opentelemetry"))
print(len(rows), "pandas" in sys.modules, extras)
"""


def test_n5_the_store_imports_and_reads_with_no_module_of_an_extra_and_pandas_is_required(work: Path) -> None:  # noqa: F811
    """N5, reading (d): reading rows loads pandas, which the package requires with no extra, and
    no module of the ``modal``, ``cloud`` or ``agent`` extras."""
    done = subprocess.run(
        [sys.executable, "-c", NO_EXTRA, "listing-runs", "noted"], cwd=work, env=child_env(work.parent / "home", work),
        capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stderr[-800:]
    assert done.stdout.strip() == "20 True []", done.stdout
    required = [r for r in importlib.metadata.requires("poisson-prove") or [] if re.match(r"pandas\b", r)]
    assert required and all("extra" not in r for r in required), required


# ---------- N6 ----------


def test_n6_plain_exports_exactly_its_two_constants_and_the_table_is_ascending_pairs() -> None:
    """N6, LR-13, LR-14: ``plain.__all__`` is the two constants; ``CONFIDENCE_THRESHOLDS`` is a
    tuple of ``(float, str)`` pairs with strictly ascending bounds; ``TOO_SMALL_TO_TELL`` is a
    fraction; ``build_summary`` is still there for the page that uses it, and private. The values
    are held as 0.5.0 has them, so that one moves only on purpose, with its CHANGELOG entry."""
    from poisson_prove import plain

    assert plain.CONFIDENCE_THRESHOLDS == ((0.001, "very sure"), (0.01, "sure"), (0.05, "fairly sure"))
    assert plain.TOO_SMALL_TO_TELL == 0.5

    assert sorted(plain.__all__) == ["CONFIDENCE_THRESHOLDS", "TOO_SMALL_TO_TELL"]
    table = plain.CONFIDENCE_THRESHOLDS
    assert isinstance(table, tuple) and table
    assert all(isinstance(pair, tuple) and len(pair) == 2 and type(pair[0]) is float and type(pair[1]) is str and pair[1] for pair in table)
    bounds = [bound for bound, _ in table]
    assert bounds == sorted(set(bounds)) and 0.0 < bounds[0] and bounds[-1] <= 1.0
    assert type(plain.TOO_SMALL_TO_TELL) is float and 0.0 < plain.TOO_SMALL_TO_TELL <= 1.0
    assert callable(plain.build_summary)


def label(q: float) -> str | None:
    """The table's rule: a ``q`` strictly below a bound takes that bound's label, first match; at
    or above the last bound, none."""
    from poisson_prove.plain import CONFIDENCE_THRESHOLDS

    return next((word for bound, word in CONFIDENCE_THRESHOLDS if q < bound), None)


def test_n6_the_label_the_serve_page_prints_for_a_q_is_the_one_the_table_gives(work: Path) -> None:  # noqa: F811
    """N6, reading (e): on a pair whose conditions got worse at every level the table names, each
    row of the page's summary carries the table's label for its condition's ``q``; and the rule
    is the page's at each bound."""
    from poisson_prove.plain import CONFIDENCE_THRESHOLDS

    for bound, word in CONFIDENCE_THRESHOLDS:
        assert label(math.nextafter(bound, 0.0)) == word and label(bound) != word
    assert label(CONFIDENCE_THRESHOLDS[-1][0]) is None
    ran = prove(work, "serve", "base", "graded", "--x", "scenario", "--y", "difficulty", "--json", "--store", "words-runs")
    assert ran.code == 0, ran.err[-800:]
    document = ran.doc
    q = {(panel["event"], cell["config_hash"]): cell["q"] for panel in document["panels"] for cell in panel["cells"]}
    rows = [(event["event"], row) for event in document["summary"]["events"] for row in event["worse"]]
    assert all(row["confidence"] == label(q[event, row["config_hash"]]) for event, row in rows), rows
    assert {row["confidence"] for _, row in rows} == {word for _, word in CONFIDENCE_THRESHOLDS}, rows


# ---------- N7 ----------


def test_n7_default_q_is_public_and_is_the_level_the_commands_read_a_comparison_at(replayed: Callable[[str], Ran], tmp_path: Path) -> None:  # noqa: F811
    """N7, LR-15, reading (f): ``stats.DEFAULT_Q`` is public, a level; it is the object the core
    defaults to; ``diff --help`` and ``check --help`` print it as the default of ``--q``; and a
    ``diff/1`` and a ``check/1`` printed with no ``--q`` carry it as ``q``."""
    from poisson_prove import core, stats

    assert "DEFAULT_Q" in stats.__all__
    assert type(stats.DEFAULT_Q) is float and stats.DEFAULT_Q == 0.05
    assert core.DEFAULT_Q is stats.DEFAULT_Q
    for command in ("diff", "check"):
        text = " ".join(prove(tmp_path, command, "--help").out.decode("utf-8").split())
        option = text.split(" --q Q ", 2)[-1].split(" --", 1)[0]
        assert f"(default: {stats.DEFAULT_Q})" in option, option
    for name in ("diff-quickstart", "check-worse-passed"):
        assert "--q" not in COMMANDS[name]["argv"]
        assert replayed(name).doc["q"] == stats.DEFAULT_Q
    assert replayed("diff-quickstart-q").doc["q"] == 0.01


# ---------- N8 ----------

#: What the store section says, as the backticked names it must hold (section 3.1, items 1 and 2).
STORE_FACTS = (
    "Store(root)", "Store.runs()", "Store.manifest(run_id)", "Store.read(run_id, *, meta=True, keys=None, trace=None)",
    'trace="full"', '"envelope"', '"none"', 'to_dict("records")', "meta=False",
    *MANIFEST_FIELDS, "import_path", "sweep.replicates",
    'config["<axis name>"]', 'meta["trace"]["spans"]', '"trace" in meta', "tool", "t_unit", "outcome_by", "OUTCOME_BY",
    "span_id", "parent_id", "kind", "start_ns", "end_ns",
)


def test_n8_the_store_section_documents_the_reader_its_manifest_and_where_each_fact_is_in_a_row() -> None:
    """N8, LR-16, LR-17, reading (g): the ``poisson_prove.store`` section names the reader's four
    calls with their signatures, the manifest's fields, the three trace choices, how to get plain
    dicts, where each fact a tool wants is in a row, and that reading needs pandas and no extra."""
    body = store_section()
    named = set(TICK.findall(body))
    assert set(STORE_FACTS) <= named, sorted(set(STORE_FACTS) - named)
    assert any("pandas" in sentence and "no extra" in sentence for sentence in re.split(r"(?<=[.!?])\s+", " ".join(body.split())))


def test_n8_plain_is_off_the_private_list_and_build_summary_is_said_to_be_private() -> None:
    """N8, LR-13: the paragraph that lists the private modules no longer names ``plain``, and the
    page says ``build_summary`` is private."""
    text = PYTHON_MD.read_text(encoding="utf-8")
    private = text.split("\n## Private modules\n", 1)
    assert len(private) == 2
    assert "plain" not in TICK.findall(private[1])
    assert "`executor`" in private[1] and "`core`" in private[1]
    said = [p for p in re.split(r"\n\s*\n|\n- ", text) if "`build_summary`" in p]
    assert said and any("private" in p.lower() for p in said), said


def test_n8_the_promise_lists_the_python_names_and_the_readers_columns() -> None:
    """Section 3.1, item 5: ``docs/stability.md`` lists the Python names under its own heading,
    the reader's fourteen columns among them, and says a value of the two constants changes only
    with a ``Changed`` entry."""
    from test_lr_m1_contract import page, section

    body = section(page(), "python names")
    named = set(TICK.findall(body))
    wanted = {
        "Store", "Store.read", "Store.manifest", "RunManifest", "poisson_prove.trace.OUTCOME_BY", "outcome", "outcome_by",
        "poisson_prove.plain.CONFIDENCE_THRESHOLDS", "poisson_prove.stats.DEFAULT_Q", "CONFIDENCE_THRESHOLDS", "DEFAULT_Q",
        "Changed", *(name for name, _, _ in COLUMNS),
    }
    assert wanted <= named, sorted(wanted - named)


# ---------- N9 ----------


def test_n9_the_docstring_of_read_counts_fourteen_columns() -> None:
    """N9: ``Store.read``'s docstring says fourteen columns, and no longer thirteen."""
    doc = " ".join((Store.read.__doc__ or "").split())
    assert "fourteen columns" in doc and "thirteen" not in doc, doc[:300]
