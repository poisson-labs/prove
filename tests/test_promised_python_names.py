"""The Python names other tools call, held to the stability page's own tables.

``docs/stability.md``'s "The Python names" carries two tables these tests read:

- **Promised names**, headed ``Name | Promise``: one row per name, its full dotted import path in
  backticks in the first cell. A promise cell that opens ``kept`` puts the name under the page's
  rule (within ``/1`` it only gains); one that opens ``warned`` gives the weaker promise: the name
  stays where it is, and a move or rename is warned of one release before it lands.
- **Calls**, headed ``Call | Takes | Gives``: one row per call, the first cell a backticked call
  such as ``poisson_prove.stats.wilson(k, n, level=)``. A bare name is a parameter given by place,
  ``name=`` a parameter given by keyword, in the order written.

Each test reads the row it holds and checks it against the installed build, so a renamed name, a
renamed keyword, a flipped sign or a changed edge fails by its name. The behaviour tests also read
the row's own words for the fact they hold (each fact in backticks or as a plain phrase), so the
page and the build cannot drift apart.

Also here: the page bundle files another tool reads, and the saved table's nine key columns, which
extra columns may follow. The stored spans' promise is ``test_promised_stored_spans.py``; the
version line's start is ``test_version_without_numeric_stack.py``.

Amendment 2026-12-10 (PR-1 to PR-5, PR-7, PR-12): written for 0.7.1's promises.
"""

from __future__ import annotations

import importlib
import importlib.resources
import inspect
import math
import re
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from test_lr_m1_contract import DOCS, TICK, page, section, tables

# ---------- the page, read ----------

#: The names the page must promise under its rule, by the module a caller imports them from.
KEPT = (
    "poisson_prove.stats.wilson",
    "poisson_prove.stats.WilsonInterval",
    "poisson_prove.stats.fisher_test",
    "poisson_prove.stats.interval_rd",
    "poisson_prove.stats.mde_two_proportion",
    "poisson_prove.stats.holm",
    "poisson_prove.stats.kaplan_meier",
    "poisson_prove.stats.KMCurve",
    "poisson_prove.stats.POWER",
    "poisson_prove.stats.WILSON_LEVEL",
    "poisson_prove.sampler.SweepSpec",
    "poisson_prove.store.EpisodeRecord",
    "poisson_prove.store.StoreError",
    # The store's write path another tool writes runs through.
    "poisson_prove.store.Store.create_run",
    "poisson_prove.store.Store.append",
    "poisson_prove.store.Store.mark_complete",
    "poisson_prove.store.Store.count",
    "poisson_prove.store.Store.runs",
    "poisson_prove.store.Store.tally",
    "poisson_prove.store.EpisodeRecord.from_episode",
    "poisson_prove.store.EpisodeRecord.errored",
    "poisson_prove.store.RunManifest",
    "poisson_prove.store.RunTally",
    # The chaos position the lab declares a step with.
    "poisson_prove.chaos.position",
    # The trace import another tool reads spans through.
    "poisson_prove.trace.from_otel",
    "poisson_prove.trace.KINDS",
    # What a run declares, which a tool that writes its own runs puts in the manifest.
    "poisson_prove.trace.Declaration",
    # Amended 2026-12-14: what a rollout returns, and the warning category a reader may filter on
    # (the page's cell for it opens "kept as a warning category").
    "poisson_prove.Episode",
    "poisson_prove.diff.UnpairedAnalysis",
)

#: The names with the weaker promise: where they are, with a release's warning before a move.
WARNED = ("poisson_prove.executor.plan",)

#: The calls the page must give, each with the parameters as a caller passes them.
CALLS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "poisson_prove.stats.wilson": (("k", "n"), ("level",)),
    "poisson_prove.stats.fisher_test": (("events_a", "n_a", "events_b", "n_b"), ()),
    "poisson_prove.stats.interval_rd": (("events_a", "n_a", "events_b", "n_b"), ("alpha",)),
    "poisson_prove.stats.mde_two_proportion": (("p_a", "n_a", "n_b"), ("alpha", "power")),
    "poisson_prove.stats.holm": (("p", "q"), ()),
    "poisson_prove.stats.kaplan_meier": (("t", "observed"), ()),
    "poisson_prove.stats.KMCurve.at": (("t",), ()),
    "poisson_prove.store.Store.create_run": (("manifest",), ("produced_by",)),
    "poisson_prove.chaos.position": (("name",), ("attempt",)),
    "poisson_prove.trace.from_otel": (("payload",), ()),
    "poisson_prove.trace.Declaration": ((), ("steps", "outcomes", "gates", "failures", "successes")),
    # Amended 2026-12-14: building the Episode a rollout returns is a promised call.
    "poisson_prove.Episode": (("outcome", "t", "horizon"), ("confidence", "meta")),
}

CALL = re.compile(r"\A(?P<name>[\w.]+)\((?P<params>[^)]*)\)\Z")


def names_body() -> str:
    return section(page(), "python names")


def table_headed(*heads: str) -> list[list[str]]:
    """The one table under "The Python names" whose header cells open with ``heads``."""
    found = [
        t for t in tables(names_body())
        if len(t[0]) == len(heads) and all(cell.lower().startswith(h) for cell, h in zip(t[0], heads, strict=True))
    ]
    assert len(found) == 1, f"{len(found)} tables headed {' | '.join(heads)} under The Python names"
    return found[0][1:]


def promised() -> dict[str, str]:
    """The promised-names table: each backticked name to its promise cell."""
    out: dict[str, str] = {}
    for name_cell, promise in table_headed("name", "promise"):
        (name,) = TICK.findall(name_cell)
        assert name not in out, f"{name} is twice in the promised names"
        out[name] = promise
    return out


def calls() -> dict[str, tuple[list[str], list[str], str, str]]:
    """The calls table: each call's dotted name to its places, its keywords, and its two cells."""
    out: dict[str, tuple[list[str], list[str], str, str]] = {}
    for call_cell, takes, gives in table_headed("call", "takes", "gives"):
        (written,) = TICK.findall(call_cell)[:1]
        found = CALL.match(written)
        assert found, f"{written!r} is not written as a call"
        params = [p.strip() for p in found.group("params").split(",") if p.strip()]
        places = [p for p in params if not p.endswith("=")]
        keywords = [p[:-1] for p in params if p.endswith("=")]
        assert params == [*places, *(f"{k}=" for k in keywords)], f"{written}: a place after a keyword"
        out[found.group("name")] = (places, keywords, takes, gives)
    return out


def resolve(dotted: str) -> Any:
    """The object a dotted path names, importing the longest module prefix it holds."""
    parts = dotted.split(".")
    for cut in range(len(parts), 0, -1):
        try:
            obj: Any = importlib.import_module(".".join(parts[:cut]))
        except ModuleNotFoundError:
            continue
        for attr in parts[cut:]:
            obj = getattr(obj, attr)
        return obj
    raise ModuleNotFoundError(dotted)


def flat(text: str) -> str:
    return " ".join(text.split())


def row_of(name: str) -> tuple[list[str], list[str], str, str]:
    rows = calls()
    assert name in rows, f"the calls table has no row for {name}"
    return rows[name]


# ---------- the promised names ----------


@pytest.mark.parametrize("name", KEPT)
def test_each_kept_name_is_on_the_page_under_the_rule_and_imports_as_written(name: str) -> None:
    rows = promised()
    assert name in rows, f"{name} is not among the promised names"
    assert rows[name].lower().startswith("kept"), (name, rows[name])
    assert resolve(name) is not None


@pytest.mark.parametrize("name", WARNED)
def test_each_warned_name_is_on_the_page_with_the_weaker_promise_and_imports_as_written(name: str) -> None:
    rows = promised()
    assert name in rows, f"{name} is not among the promised names"
    words = flat(rows[name]).lower()
    assert words.startswith("warned"), (name, rows[name])
    assert "one release" in words and "warn" in words, rows[name]
    assert callable(resolve(name))


def test_every_name_the_page_promises_imports_from_the_module_it_names() -> None:
    """A row added later is held too: no promised name may be one the build lacks."""
    missing = []
    for name in promised():
        try:
            resolve(name)
        except (ImportError, AttributeError):
            missing.append(name)
    assert not missing, missing


def test_the_stats_names_are_the_ones_stats_exports() -> None:
    """A promised ``stats`` name is in ``stats.__all__``, so ``from poisson_prove.stats import *``
    and the API page carry it."""
    stats = importlib.import_module("poisson_prove.stats")
    ours = [n.rsplit(".", 1)[1] for n in promised() if n.startswith("poisson_prove.stats.") and n.count(".") == 2]
    assert ours and not [n for n in ours if n not in stats.__all__], ours


def test_a_kept_stats_name_is_the_object_the_comparisons_compute_with() -> None:
    """Re-exported, not copied: the promised ``holm``, ``interval_rd``, ``mde_two_proportion`` and
    ``kaplan_meier`` are the functions the comparisons run."""
    stats = importlib.import_module("poisson_prove.stats")
    diff = importlib.import_module("poisson_prove.diff")
    survival = importlib.import_module("poisson_prove.survival")
    assert stats.holm is diff.holm and stats.interval_rd is diff.interval_rd
    assert stats.mde_two_proportion is diff.mde_two_proportion
    assert stats.kaplan_meier is survival.kaplan_meier and stats.KMCurve is survival.KMCurve


def test_the_page_says_its_rule_reaches_the_promised_names() -> None:
    """The names table is introduced by the page's rule: within ``/1`` a name only gains, none is
    renamed or removed or changes its meaning."""
    words = flat(names_body()).lower()
    assert "renamed" in words and "removed" in words and "meaning" in words, words[:400]


def test_the_private_paragraph_of_the_api_page_names_the_promised_exceptions() -> None:
    """``sampler`` and ``executor`` stay private modules on the API page, and the paragraph that
    says so names ``SweepSpec`` and ``plan`` as the names in them that are promised."""
    text = (DOCS / "python.md").read_text(encoding="utf-8")
    private = text.split("\n## Private modules\n", 1)
    assert len(private) == 2
    body = flat(private[1].split("\n## ", 1)[0])
    named = set(TICK.findall(body))
    assert {"sampler", "executor"} <= named, sorted(named)
    assert {"SweepSpec", "plan"} <= {n.rsplit(".", 1)[-1] for n in named}, sorted(named)


# ---------- the calls ----------


@pytest.mark.parametrize("name", sorted(CALLS))
def test_each_call_is_on_the_page_with_its_parameters_by_place_and_by_keyword(name: str) -> None:
    places, keywords, _, _ = row_of(name)
    want_places, want_keywords = CALLS[name]
    assert tuple(places) == want_places, (name, places)
    assert tuple(keywords) == want_keywords, (name, keywords)


@pytest.mark.parametrize("name", sorted(CALLS))
def test_each_call_the_page_writes_is_the_installed_signature(name: str) -> None:
    """Every place the page writes is a parameter given by place, at that place, by that name;
    every keyword is one a caller may give by name; every parameter the build requires is on the
    page."""
    places, keywords, _, _ = row_of(name)
    parameters = [p for p in inspect.signature(resolve(name)).parameters.values() if p.name != "self"]
    by_place = [p for p in parameters if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    assert [p.name for p in by_place[: len(places)]] == places, (name, [p.name for p in by_place])
    by_name = {p.name for p in parameters if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)}
    assert set(keywords) <= by_name, (name, sorted(set(keywords) - by_name))
    required = {p.name for p in parameters if p.default is p.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)}
    assert required <= {*places, *keywords}, (name, sorted(required - {*places, *keywords}))


def test_every_call_row_names_a_function_the_build_has() -> None:
    missing = []
    for name in calls():
        try:
            if not callable(resolve(name)):
                missing.append(name)
        except (ImportError, AttributeError):
            missing.append(name)
    assert not missing, missing


# ---------- what each call gives, held by behaviour ----------


def test_wilson_gives_a_wilson_interval_with_lo_hi_level_and_method() -> None:
    _, _, _, gives = row_of("poisson_prove.stats.wilson")
    said = set(TICK.findall(gives))
    assert {"WilsonInterval", "lo", "hi", "level", "method"} <= said, gives
    stats = importlib.import_module("poisson_prove.stats")
    got = stats.wilson(3, 20, level=0.9)
    assert isinstance(got, stats.WilsonInterval)
    assert got.level == 0.9 and got.method == "wilson"
    assert 0.0 < got.lo < 3 / 20 < got.hi < 1.0
    assert stats.wilson(3, 20).level == stats.WILSON_LEVEL == 0.95


def test_fisher_test_gives_a_pair_whose_second_item_is_the_two_sided_p_value() -> None:
    _, _, _, gives = row_of("poisson_prove.stats.fisher_test")
    words = flat(gives).lower()
    assert "pair" in words and "second" in words and "p-value" in words, gives
    stats = importlib.import_module("poisson_prove.stats")
    got = stats.fisher_test(2, 20, 9, 20)
    assert isinstance(got, tuple) and len(got) == 2
    # The two-sided p of these counts, from the hypergeometric by hand.
    from math import comb

    def prob(x: int) -> float:
        return comb(20, x) * comb(20, 11 - x) / comb(40, 11)

    seen = prob(2)
    want = sum(prob(x) for x in range(0, 12) if prob(x) <= seen * (1 + 1e-7))
    assert got[1] == pytest.approx(want, rel=1e-9), got
    assert got[0] < 1.0  # a's odds are the smaller: the first item is not the p-value


def test_interval_rd_gives_lo_and_hi_on_the_share_of_b_minus_the_share_of_a() -> None:
    _, _, _, gives = row_of("poisson_prove.stats.interval_rd")
    words = flat(gives).lower()
    assert "(lo, hi)" in words.replace("`", "") and "b minus" in words, gives
    stats = importlib.import_module("poisson_prove.stats")
    lo, hi = stats.interval_rd(2, 20, 9, 20, alpha=0.05)
    assert 0.0 < lo < 9 / 20 - 2 / 20 < hi <= 1.0, (lo, hi)
    back_lo, back_hi = stats.interval_rd(9, 20, 2, 20, alpha=0.05)
    assert -1.0 <= back_lo < -0.35 < back_hi < 0.0, (back_lo, back_hi)
    assert back_lo == pytest.approx(-hi, abs=1e-9) and back_hi == pytest.approx(-lo, abs=1e-9)


def test_holm_gives_one_adjusted_value_per_input_in_the_inputs_order() -> None:
    _, _, takes, gives = row_of("poisson_prove.stats.holm")
    assert "order" in flat(gives).lower() and "one per" in flat(gives).lower(), gives
    stats = importlib.import_module("poisson_prove.stats")
    p = [0.04, 0.001, 0.03, 0.2]
    # Holm by hand: sorted 0.001, 0.03, 0.04, 0.2 times 4, 3, 2, 1, running maximum, put back.
    want = [0.09, 0.004, 0.09, 0.2]
    got = stats.holm(p, 0.05)
    assert len(got) == len(p)
    assert [float(x) for x in got] == pytest.approx(want, abs=1e-12)
    assert [float(x) for x in stats.holm(list(reversed(p)), 0.05)] == pytest.approx(list(reversed(want)), abs=1e-12)


def test_holm_takes_its_second_argument_by_place() -> None:
    stats = importlib.import_module("poisson_prove.stats")
    assert [float(x) for x in stats.holm([0.01, 0.04, 0.03], 0.05)] == pytest.approx([0.03, 0.06, 0.06])


def test_kaplan_meier_gives_a_km_curve_whose_at_takes_one_number_and_gives_a_float() -> None:
    _, _, _, gives = row_of("poisson_prove.stats.kaplan_meier")
    assert "KMCurve" in TICK.findall(gives), gives
    _, _, _, at_gives = row_of("poisson_prove.stats.KMCurve.at")
    assert "float" in flat(at_gives).lower(), at_gives
    stats = importlib.import_module("poisson_prove.stats")
    curve = stats.kaplan_meier(np.array([1.0, 2.0, 3.0, 4.0, 5.0]), np.array([True, False, True, True, False]))
    assert isinstance(curve, stats.KMCurve)
    for t, want in ((0, 1.0), (1, 0.8), (2.5, 0.8), (3, 0.8 * 2 / 3), (4, 0.8 * 2 / 3 * 0.5)):
        got = curve.at(t)
        assert type(got) is float and got == pytest.approx(want, abs=1e-12), (t, got)


@pytest.mark.parametrize("name", ["poisson_prove.stats.holm", "poisson_prove.stats.kaplan_meier"])
def test_the_page_says_holm_and_kaplan_meier_take_tuples_of_plain_python_values(name: str) -> None:
    _, _, takes, _ = row_of(name)
    assert "tuple" in flat(takes).lower(), takes


def test_holm_takes_a_tuple_of_plain_python_numbers() -> None:
    stats = importlib.import_module("poisson_prove.stats")
    got = stats.holm((0.04, 0.001, 0.03, 0.2), 0.05)
    assert [float(x) for x in got] == pytest.approx([0.09, 0.004, 0.09, 0.2])
    assert [float(x) for x in stats.holm((1, 0), 0.05)] == [1.0, 0.0]


def test_kaplan_meier_takes_tuples_of_plain_python_numbers_and_bools() -> None:
    stats = importlib.import_module("poisson_prove.stats")
    from_tuples = stats.kaplan_meier((1, 2.0, 3, 4, 5), (True, False, True, 1, 0))
    from_arrays = stats.kaplan_meier(np.array([1.0, 2.0, 3.0, 4.0, 5.0]), np.array([True, False, True, True, False]))
    for t in (0, 1, 2, 3, 4, 5, 6):
        assert from_tuples.at(t) == from_arrays.at(t), t


def test_mde_two_proportion_gives_nan_at_a_share_of_one() -> None:
    _, _, _, gives = row_of("poisson_prove.stats.mde_two_proportion")
    assert "NaN" in gives, gives
    stats = importlib.import_module("poisson_prove.stats")
    got = stats.mde_two_proportion(1.0, 20, 20)
    assert isinstance(got, float) and math.isnan(got)


@pytest.mark.parametrize(("p_a", "n_a", "n_b"), [(0.3, 2, 2), (0.0, 1, 1), (0.55, 3, 3), (0.9, 2, 5)])
def test_mde_two_proportion_gives_exactly_one_minus_the_share_when_no_rise_would_be_caught(p_a: float, n_a: int, n_b: int) -> None:
    _, _, _, gives = row_of("poisson_prove.stats.mde_two_proportion")
    assert "1.0 - p_a" in TICK.findall(gives), gives
    stats = importlib.import_module("poisson_prove.stats")
    assert stats.mde_two_proportion(p_a, n_a, n_b) == 1.0 - p_a


def test_mde_two_proportion_gives_less_than_the_headroom_when_a_rise_would_be_caught() -> None:
    """The control of the edge above: at 200 a side a rise from 0.1 is caught well under 0.9."""
    stats = importlib.import_module("poisson_prove.stats")
    got = stats.mde_two_proportion(0.1, 200, 200, alpha=0.05, power=0.8)
    assert 0.0 < got < 0.2, got
    assert stats.mde_two_proportion(0.1, 200, 200, alpha=0.01, power=0.9) > got


def test_the_two_settings_keep_their_values() -> None:
    stats = importlib.import_module("poisson_prove.stats")
    assert (stats.POWER, stats.WILSON_LEVEL) == (0.8, 0.95)


# ---------- the store's write path, held by behaviour ----------


def test_a_run_written_through_the_promised_path_reads_back(tmp_path: Any) -> None:
    """``create_run(manifest, produced_by=)``, ``EpisodeRecord.from_episode`` and ``errored``,
    ``append``, ``mark_complete``, ``count``, ``runs``, ``tally`` and ``manifest``, as another
    tool writes a run."""
    from poisson_prove import Episode
    from poisson_prove.store import EpisodeRecord, RunManifest, RunTally, Store, config_hash

    store = Store(tmp_path / "runs")
    manifest = RunManifest(
        run_id="written", target_id="elsewhere", t_unit="steps", run_salt="s", axis_types={"a": "categorical"},
        backend="local", environment={},
    )
    store.create_run(manifest, produced_by={"tool": "another"})
    config = {"a": "x"}
    kept = EpisodeRecord.from_episode(
        Episode(outcome="done", t=1.0, horizon=2.0), run_id="written", config=config, seed=7, replicate_index=0, wall_time=0.0
    )
    failed = EpisodeRecord.errored(run_id="written", config=config, seed=8, replicate_index=1, error="boom", wall_time=0.0)
    assert store.append("written", [kept, failed]) == 2
    store.mark_complete("written")
    assert store.runs() == ["written"] and store.count("written") == 2
    assert store.manifest("written").status == "complete"
    assert store.manifest_extras("written")["produced_by"] == {"tool": "another"}
    tally = store.tally("written")
    assert isinstance(tally, RunTally) and (tally.rows, tally.with_outcome) == (2, 1)
    rows = store.read("written").to_dict("records")
    assert {r["config_hash"] for r in rows} == {config_hash(config)}
    assert sorted(str(r["outcome"]) for r in rows) == ["None", "done"]


def test_the_chaos_position_is_a_block_keyed_on_a_name_and_a_one_based_attempt() -> None:
    chaos = importlib.import_module("poisson_prove.chaos")
    with chaos.position("model_call"):
        pass
    with chaos.position("model_call", attempt=2):
        pass
    with pytest.raises(chaos.ChaosError):
        with chaos.position("model_call", attempt=0):
            pass


# ---------- the page bundle and the saved table ----------

BUNDLE = ("style.css", "ui.js")


def test_the_page_names_the_bundle_files_and_the_package_carries_them() -> None:
    """The page names the folder and its two files; the installed package holds both as package
    resources, where another tool's report reads them."""
    body = flat(page())
    named = set(TICK.findall(body))
    assert {"style.css", "ui.js"} <= named and any("_ui_bundle" in n for n in named), sorted(n for n in named if "." in n)[:40]
    folder = importlib.resources.files("poisson_prove") / "_ui_bundle"
    for name in BUNDLE:
        assert (folder / name).is_file(), name
        assert (folder / name).read_bytes(), name


NINE = ("artifact_id", "event", "condition", "condition_hash", "arm", "metric", "value", "note", "level")


def test_the_page_says_extra_columns_may_follow_the_saved_tables_nine_key_columns() -> None:
    body = flat(page()).lower()
    assert "nine key columns" in body, "the page does not name the saved table's nine key columns"
    sentence = [s for s in re.split(r"(?<=[.!?])\s+", body) if "nine key columns" in s]
    assert any("extra columns" in s and "follow" in s for s in sentence), sentence


def test_the_saved_table_prove_writes_has_the_nine_key_columns_first_in_their_order(tmp_path: Any) -> None:
    pq = pytest.importorskip("pyarrow.parquet")
    from poisson_prove.core._artifacts import write_table

    path = tmp_path / "conditions.parquet"
    write_table(path, [dict.fromkeys(NINE)])
    assert tuple(pq.read_schema(path).names[: len(NINE)]) == NINE


def test_the_artifact_format_lists_the_nine_key_columns_in_their_order() -> None:
    text = (DOCS / "artifact-format.md").read_text(encoding="utf-8")
    body = text.split("The nine key columns come first", 1)
    assert len(body) == 2
    (table, *_) = tables(body[1])
    assert tuple(TICK.findall(row[0])[0] for row in table[1:]) == NINE


# ---------- the planted names, held by their failure ----------


def test_a_promised_name_the_build_lacks_fails_by_its_name() -> None:
    """The reading itself: a row naming a function the build does not have is reported."""
    with pytest.raises((ImportError, AttributeError)):
        resolve("poisson_prove.stats.wilson_renamed")


def _signature_problems(name: str, call: Callable[..., Any], places: list[str], keywords: list[str]) -> list[str]:
    parameters = list(inspect.signature(call).parameters.values())
    by_place = [p.name for p in parameters if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    by_name = {p.name for p in parameters if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)}
    out = []
    if by_place[: len(places)] != places:
        out.append(f"{name}: places {by_place}")
    out += [f"{name}: no keyword {k}" for k in keywords if k not in by_name]
    return out


def test_a_renamed_keyword_fails_by_its_name() -> None:
    def wilson(k: int, n: int, *, confidence: float | None = None) -> None: ...

    assert _signature_problems("wilson", wilson, ["k", "n"], ["level"]) == ["wilson: no keyword level"]
