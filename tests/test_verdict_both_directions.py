"""The comparison's verdict counts rows by Holm over both directions: the frozen tests of the code
tier.

From 0.7.0 a comparison's word reads Holm's step-down over the one-sided p-values of every row, a
rise and a fall tested apart, the rule an attribution's gate uses. These tests hold what a reader of
the documents, the saved files, the pages and the terminal app sees of that:

- ``verdict_rule`` reads ``holm-one-sided`` in every document that carries it: ``diff``, ``check``
  and ``report`` as JSON, each method's document under ``--methods all``, the page's summary, and
  the saved ``comparison.json`` and ``check.json``.
- Each cell keeps ``q_holm`` and ``holm`` (Holm over the two-sided p-values) and carries three more
  keys: ``q_holm_one_sided`` (a number, or null where ``q_holm`` is), ``holm_one_sided`` (true or
  false) and ``holm_one_sided_direction`` (``higher``, ``lower`` or null).
- The word, ``check --fail-on`` and the counts that describe the word follow the three new keys.
- On the same two runs a comparison under the paired test and an attribution's gate give one word.
- The dashboard's conditions table and condition view, the terminal app's condition screen and the
  saved table show the value the word read; for a comparison saved before 0.7.0, which has no such
  value, they show its ``q_holm``.
- The stability page, the format page, the continuous-integration recipe and the CHANGELOG say so.

The worked example throughout: two paired conditions of 40 pairs. In ``c00`` ten pairs gained the
event and none lost it; in ``c01`` one gained it and eight lost it. Two-sided p: 0.001953125 and
0.0390625. Holm over the two two-sided p-values gives 0.00390625 and 0.0390625, both below 0.05, a
rise and a fall. Holm over the four one-sided p-values gives the rise 4 x 0.0009765625 = 0.00390625
and the fall 3 x 0.01953125 = 0.05859375: only the rise counts.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

import attribution_support as support
from attribution_support import EVENT, OTHER, condition, ended, whole, write_arm
from pf6_support import Session, drive
from pf6_support import shows_number as screen_shows
from poisson_prove.attribution import Attributed, GateAnswer, attribute, gate
from poisson_prove.store import Store
from test_pf4_surfaces import A_ID, B_ID, STANDARD_A, STANDARD_B, _cli, _json, write_pair

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SAVED_BEFORE = Path(__file__).resolve().parent / "fixtures" / "stability-0.5.0" / "work" / "words-runs"
SAVED_BEFORE_ID = "2d53dd70124094e0"

RULE = "holm-one-sided"
NEW_KEYS = ("q_holm_one_sided", "holm_one_sided", "holm_one_sided_direction")
METHODS = ("fisher_bh", "logrank_bh", "mcnemar_bh")


def _pairs(n01: int, n10: int, n: int = 40) -> tuple[list[tuple[int, str, float]], list[tuple[int, str, float]]]:
    """A paired condition's two arms: ``n10`` pairs had the event before only, ``n01`` after only."""
    before = [(i, "fell", 1.0) if i < n10 else (i, "ok", 10.0) for i in range(n)]
    after = [(i, "fell", 1.0) if n10 <= i < n10 + n01 else (i, "ok", 10.0) for i in range(n)]
    return before, after


def _write_example(root: Path) -> Path:
    (a0, b0), (a1, b1) = _pairs(10, 0), _pairs(1, 8)
    return write_pair(root, {"c00": a0, "c01": a1}, {"c00": b0, "c01": b1})


@pytest.fixture(scope="module")
def example(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _write_example(tmp_path_factory.mktemp("example") / "prove-runs")


@pytest.fixture(scope="module")
def standard(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Six conditions under one event: a clear rise, a clear fall and four that did not move."""
    return write_pair(tmp_path_factory.mktemp("standard") / "prove-runs", STANDARD_A, STANDARD_B)


@pytest.fixture
def saved_example(tmp_path: Path) -> tuple[Path, str, str]:
    """The example in its own store with the comparison and a check saved: the store, the saved
    comparison's id and the saved check's."""
    root = _write_example(tmp_path / "prove-runs")
    assert _cli(root, "diff", A_ID, B_ID, "--event", "fell:failure", "--save").code == 0
    assert _cli(root, "check", A_ID, B_ID, "--event", "fell:failure", "--fail-on", "worse", "--save").code == 4
    (comparison,) = [p.name for p in (root / ".poisson" / "artifacts" / "comparison").iterdir()]
    (check,) = [p.name for p in (root / ".poisson" / "artifacts" / "check").iterdir()]
    return root, comparison, check


def _cells(doc: dict[str, Any], event: str = "fell") -> dict[str, dict[str, Any]]:
    return {str(c["config"]["cell"]): c for c in doc["by_event"][event]["cells"]}


def _rules_in(node: Any) -> list[Any]:
    """Every ``verdict_rule`` a document carries, at any depth."""
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == "verdict_rule"] + [r for v in node.values() for r in _rules_in(v)]
    if isinstance(node, list):
        return [r for v in node for r in _rules_in(v)]
    return []


# ---------- the rule's name ----------


@pytest.mark.parametrize("method", METHODS)
def test_every_document_of_a_comparison_names_the_rule_the_word_follows(method: str, standard: Path, tmp_path: Path) -> None:
    ev = ("--event", "fell:failure", "--method", method)
    documents = {
        "diff": _json(_cli(standard, "diff", A_ID, B_ID, *ev, "--json")),
        "check": _json(_cli(standard, "check", A_ID, B_ID, *ev, "--fail-on", "any", "--json")),
        "report": _json(_cli(standard, "report", A_ID, B_ID, *ev, "--x", "cell", "--out", str(tmp_path / "r"), "--json")),
        "page": _json(_cli(standard, "serve", A_ID, B_ID, *ev, "--x", "cell", "--json")),
    }
    for name, doc in documents.items():
        rules = _rules_in(doc)
        assert rules and set(rules) == {RULE}, (name, rules)
    for name in ("diff", "check", "report"):
        assert (documents[name]["flag_rule"], documents[name]["verdict_rule"]) == ("benjamini-hochberg", RULE), name
    assert documents["page"]["summary"]["verdict_rule"] == RULE


def test_every_methods_document_under_methods_all_names_the_rule(example: Path) -> None:
    doc = _json(_cli(example, "diff", A_ID, B_ID, "--event", "fell:failure", "--methods", "all", "--json"))
    rules = _rules_in(doc)
    assert len(rules) >= 3 and set(rules) == {RULE}, rules


def test_the_saved_comparison_and_the_saved_check_name_the_rule(saved_example: tuple[Path, str, str]) -> None:
    root, comparison, check = saved_example
    artifacts = root / ".poisson" / "artifacts"
    saved_comparison = json.loads((artifacts / "comparison" / comparison / "comparison.json").read_text(encoding="utf-8"))
    saved_check = json.loads((artifacts / "check" / check / "check.json").read_text(encoding="utf-8"))
    assert saved_comparison["verdict_rule"] == RULE and _rules_in(saved_comparison) == [RULE]
    assert saved_check["verdict_rule"] == RULE and _rules_in(saved_check) == [RULE]
    for doc in (saved_comparison, saved_check):
        fall = _cells(doc)["c01"]
        assert (fall["q_holm"], fall["holm"]) == (0.0390625, True)
        assert (fall["q_holm_one_sided"], fall["holm_one_sided"], fall["holm_one_sided_direction"]) == (0.05859375, False, None)


# ---------- the cell's keys ----------


@pytest.mark.parametrize("method", METHODS)
def test_each_cell_keeps_its_two_sided_keys_and_carries_the_three_the_word_reads(method: str, standard: Path, tmp_path: Path) -> None:
    ev = ("--event", "fell:failure", "--method", method)
    documents = {
        "diff": _json(_cli(standard, "diff", A_ID, B_ID, *ev, "--json")),
        "check": _json(_cli(standard, "check", A_ID, B_ID, *ev, "--fail-on", "any", "--json")),
        "report": _json(_cli(standard, "report", A_ID, B_ID, *ev, "--x", "cell", "--out", str(tmp_path / "r"), "--json")),
    }
    for name, doc in documents.items():
        cells = _cells(doc)
        assert set(cells) == set(STANDARD_A), name
        for cell_name, cell in cells.items():
            what = (name, cell_name)
            assert set(NEW_KEYS) <= set(cell) and {"q_holm", "holm"} <= set(cell), what
            assert isinstance(cell["holm"], bool) and isinstance(cell["holm_one_sided"], bool), what
            if cell["q_holm"] is None:
                assert cell["q_holm_one_sided"] is None and cell["holm_one_sided"] is False, what
            else:
                assert isinstance(cell["q_holm"], float) and isinstance(cell["q_holm_one_sided"], float), what
                assert cell["holm"] is (cell["q_holm"] < doc["q"]), what
                assert cell["holm_one_sided"] is (cell["q_holm_one_sided"] < doc["q"]), what
                assert cell["q_holm_one_sided"] >= cell["q_holm"] - 1e-15, what
            assert cell["holm_one_sided_direction"] in ("higher", "lower", None), what
            assert (cell["holm_one_sided_direction"] is not None) is cell["holm_one_sided"], what
        ways = {n: c["holm_one_sided_direction"] for n, c in cells.items()}
        assert ways == {"up": "higher", "down": "lower", "same": None, "top": None, "near_top": None, "zero": None}, name
        counts = doc["by_event"]["fell"]
        assert (counts["n_holm_higher"], counts["n_holm_lower"], counts["n_holm_worse"], counts["n_holm_safer"]) == (1, 1, 1, 1), name
        assert doc["comparison_verdict"] == "trade", name


# ---------- the word, the check and the counts on the worked example ----------


@pytest.mark.parametrize("kind,word", [("failure", "worse"), ("success", "safer"), (None, "higher")])
def test_the_worked_example_reads_one_way_on_every_surface(kind: str | None, word: str, example: Path, tmp_path: Path) -> None:
    event = "fell" if kind is None else f"fell:{kind}"
    doc = _json(_cli(example, "diff", A_ID, B_ID, "--event", event, "--json"))
    assert doc["method"] == "mcnemar_bh" and doc["comparison_verdict"] == word and doc["verdict"] == word
    cells = _cells(doc)
    assert (cells["c00"]["q_holm"], cells["c01"]["q_holm"]) == (0.00390625, 0.0390625)
    assert cells["c00"]["holm"] is True and cells["c01"]["holm"] is True
    assert [cells["c00"][k] for k in NEW_KEYS] == [0.00390625, True, "higher"]
    assert [cells["c01"][k] for k in NEW_KEYS] == [0.05859375, False, None]
    counts = doc["by_event"]["fell"]
    assert (counts["n_higher"], counts["n_lower"], counts["n_holm_higher"], counts["n_holm_lower"]) == (1, 1, 1, 0)
    assert doc["n_flagged_only"] == 1
    if kind is not None:
        worse = 1 if kind == "failure" else 0
        assert (counts["n_holm_worse"], counts["n_holm_safer"]) == (worse, 1 - worse)
    text = _cli(example, "diff", A_ID, B_ID, "--event", event)
    assert text.code == 0 and text.out.split("  ", 1)[0] == word
    assert "trade" not in text.out.split("\n", 1)[0] and "mixed" not in text.out.split("\n", 1)[0]
    out = tmp_path / "r"
    report = _json(_cli(example, "report", A_ID, B_ID, "--event", event, "--x", "cell", "--out", str(out), "--json"))
    page = _json(_cli(example, "serve", A_ID, B_ID, "--event", event, "--x", "cell", "--json"))
    assert report["comparison_verdict"] == word and page["summary"]["verdict"] == word
    assert re.search(rf"\b{word}\b", (out / "report.md").read_text(encoding="utf-8"))


def test_the_limits_line_names_a_row_with_no_limit_that_the_word_did_not_count(example: Path) -> None:
    """The example's second condition fell at a two-sided Holm value below ``q`` and does not count
    for the word; no fall of it has a detectable size. The ``limits`` line counts it among the rows
    that did not count and have no limit on their fall. In 0.6.0 the row counted and the line said
    nothing of it."""
    doc = _json(_cli(example, "diff", A_ID, B_ID, "--event", "fell:failure", "--json"))
    cell = _cells(doc)["c01"]
    assert (cell["holm"], cell["holm_one_sided"]) == (True, False)
    assert cell["mde_fall"] is None and cell["mde_fall_note"] == "none detectable" and cell["mde_rise"] is not None
    text = _cli(example, "diff", A_ID, B_ID, "--event", "fell:failure")
    assert text.code == 0, text.err
    line = next(line for line in text.out.splitlines() if line.startswith("  limits  "))
    clause = line.split(";", 1)[1] if ";" in line else ""
    assert re.search(r"\b1\b[^;]*\bfall\b", clause) and "none detectable" in clause, line
    assert not re.search(r"\brise\b", clause) and "no change of any size" not in clause, clause


@pytest.mark.parametrize(
    "kind,fail_on,passed",
    [
        ("failure", "worse", False), ("failure", "any", False), ("failure", "higher", False), ("failure", "lower", True),
        ("success", "worse", True), ("success", "higher", False), ("success", "lower", True),
    ],
)
def test_check_fails_on_the_rows_that_count_for_the_word(kind: str, fail_on: str, passed: bool, example: Path) -> None:
    """The fall in ``c01`` has ``holm`` true and is flagged, and does not count for the word: a check
    that fails on a fall passes, and no check's sentence names ``c01`` among the conditions it
    failed in."""
    result = _cli(example, "check", A_ID, B_ID, "--event", f"fell:{kind}", "--fail-on", fail_on, "--json")
    assert result.code == (0 if passed else 4), (result.code, result.err)
    doc = _json(result)
    assert doc["passed"] is passed and doc["verdict_rule"] == RULE
    assert doc["comparison_verdict"] == ("worse" if kind == "failure" else "safer")
    failed_in = doc["sentence"].split("; failed in ", 1)[1] if "; failed in " in doc["sentence"] else ""
    assert ("c00" in failed_in, "c01" in failed_in) == (not passed, False), doc["sentence"]


# ---------- a comparison and an attribution's gate ----------


def test_a_comparison_of_the_gates_two_runs_gives_the_gates_word(tmp_path: Path) -> None:
    """Two conditions of 24 pairs: in the first ten gained the event and none lost it; in the second
    eight lost it and one gained it. The gate reads ``worse``. A comparison of the same two runs
    under the paired test, with the plan's event and accepted change, reads the same word, counts
    the same rows the same way and carries the gate's adjusted values."""
    one, two = support.scenarios(2)
    later_two: dict[int, str | None] = {k: (EVENT if k == 8 else OTHER) for k in range(24)}
    store = Store(tmp_path / "runs")
    before = write_arm(store, 1, "all-before", [(condition(one), ended(0)), (condition(two), ended(8))])
    after = write_arm(store, 2, "all-after", [(condition(one), ended(10)), (condition(two), later_two)])
    plan = support.plan(["pricing"], scenario_names=[one, two])
    assert gate(store, plan=plan, all_before=before, all_after=after) == GateAnswer(moved=True, word="worse")
    answer = attribute(store, plan=plan, arms={"all-before": whole(before), "all-after": whole(after)})
    assert isinstance(answer, Attributed)
    root = Path(tmp_path / "runs")
    saved = json.loads((root / ".poisson" / "artifacts" / "attribution" / answer.id / "attribution.json").read_text(encoding="utf-8"))
    doc = _json(_cli(root, "diff", before, after, "--event", f"{EVENT}:failure", "--method", "mcnemar_bh", "--json"))
    assert doc["comparison_verdict"] == saved["gate"]["word"] == "worse"
    assert doc["n_flagged_only"] == saved["gate"]["n_flagged_only"] == 1
    cells = {c["config_hash"]: c for c in doc["by_event"][EVENT]["cells"]}
    assert len(saved["gate"]["rows"]) == len(cells) == 2
    for row in saved["gate"]["rows"]:
        cell = cells[row["config_hash"]]
        assert cell["holm_one_sided"] is row["holm"], row
        assert cell["holm_one_sided_direction"] == {"rise": "higher", "fall": "lower", None: None}[row["direction"]], row
        assert cell["q_holm_one_sided"] == pytest.approx(row["q_holm"], abs=1e-12), row
    assert sorted(bool(c["holm"]) for c in cells.values()) == [True, True]
    assert sorted(bool(c["holm_one_sided"]) for c in cells.values()) == [False, True]


# ---------- the value the dashboard, the terminal app and the saved table show ----------


def _view(root: Path, address: str) -> dict[str, Any]:
    from poisson_prove import core

    raw = core.view(core.open_store(root), address).to_json()
    doc = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    assert isinstance(doc, dict)
    return doc


def _shown_after(html: str, before: str, key: str) -> list[tuple[str, float | None, str]]:
    """The facts a page prints right after ``before`` (a table cell's opening tag, or a word of a
    sentence): each one's key, the value behind it and the text printed."""
    found = re.findall(rf'{before}<span data-fact="[^"]*/({key})" data-value="([^"]*)">([^<]*)<', html)
    return [(name, None if value == "null" else float(value), text) for name, value, text in found]


HOLM_KEYS = "q_holm|q_holm_one_sided"
CELL = '<td class="num">'


def test_the_saved_views_and_the_dashboard_show_the_value_the_word_read(saved_example: tuple[Path, str, str]) -> None:
    root, comparison, _ = saved_example
    view = _view(root, f"comparisons/{comparison}.html")
    rows = {str(r["config"]["cell"]): r for r in view["rows"]}
    assert (rows["c01"]["q_holm"], rows["c01"]["q_holm_one_sided"]) == (0.0390625, 0.05859375)
    assert (rows["c00"]["q_holm"], rows["c00"]["q_holm_one_sided"]) == (0.00390625, 0.00390625)
    fall_hash = str(rows["c01"]["config_hash"])
    condition_view = _view(root, f"comparisons/{comparison}/{fall_hash}.html")
    (block,) = condition_view["events"]
    assert (block["test"]["q_holm"], block["test"]["q_holm_one_sided"]) == (0.0390625, 0.05859375)
    assert _cli(root, "ui").code == 0
    ui = root / ".poisson" / "ui"
    table = (ui / "comparisons" / f"{comparison}.html").read_text(encoding="utf-8")
    assert sorted(_shown_after(table, CELL, HOLM_KEYS)) == [("q_holm_one_sided", 0.00390625, "0.004"), ("q_holm_one_sided", 0.05859375, "0.059")]
    page = (ui / "comparisons" / comparison / f"{fall_hash}.html").read_text(encoding="utf-8")
    assert _shown_after(page, "Holm ", HOLM_KEYS) == [("q_holm_one_sided", 0.05859375, "0.059")]


def test_the_saved_table_carries_the_value_the_word_read_beside_the_two_sided_one(saved_example: tuple[Path, str, str]) -> None:
    import pandas as pd

    root, comparison, check = saved_example
    for kind, identity in (("comparison", comparison), ("check", check)):
        table = pd.read_parquet(root / ".poisson" / "artifacts" / kind / identity / "conditions.parquet")
        both = table[table["arm"] == "both"]
        got = {
            (json.loads(r["condition"])["cell"], r["metric"]): r["value"]
            for r in both.to_dict(orient="records")
            if r["metric"] in ("q_holm", "q_holm_one_sided")
        }
        assert got == {("c00", "q_holm"): 0.00390625, ("c00", "q_holm_one_sided"): 0.00390625,
                       ("c01", "q_holm"): 0.0390625, ("c01", "q_holm_one_sided"): 0.05859375}, kind


def _after_holms_p(screen: str) -> list[str]:
    """What a condition screen prints after each ``Holm's p``, a wrapped line joined."""
    return re.findall(r"Holm's p\s+([^\s,;]+)", " ".join(screen.split()))


def test_the_terminal_apps_condition_screen_shows_the_value_the_word_read(tmp_path: Path) -> None:
    from test_pf6_app import BIG, reach

    folder = tmp_path / "w"
    _write_example(folder / "prove-runs")

    async def scenario(s: Session) -> dict[str, str]:
        await reach(s, "conditions")
        seen: dict[str, str] = {}
        for i in range(2):
            await s.press("home", *(["down"] * i), "enter")
            g = await s.wait_title("condition")
            seen[" ".join(g.header.split())] = await s.read_through()
            await s.press("escape")
            await s.wait_title("conditions")
        return seen

    _, seen = drive(scenario, cwd=folder, size=BIG)
    (fall,) = [text for header, text in seen.items() if re.search(r"\bc01\b", header)]
    shown = set(_after_holms_p(fall))
    assert len(shown) == 1, shown
    (value,) = shown
    assert screen_shows(value, 0.05859375) and not screen_shows(value, 0.0390625), value


def test_a_comparison_saved_before_0_7_0_shows_its_two_sided_value(tmp_path: Path) -> None:
    """A comparison saved by 0.5.0 has ``q_holm`` and none of the three later keys; its word read
    ``q_holm``. Its views carry null for the value it does not have, and its pages show ``q_holm``."""
    root = tmp_path / "prove-runs"
    shutil.copytree(SAVED_BEFORE, root, symlinks=True)
    saved = json.loads((root / ".poisson" / "artifacts" / "comparison" / SAVED_BEFORE_ID / "comparison.json").read_text(encoding="utf-8"))
    cells = saved["by_event"]["violated"]["cells"]
    assert not any(k in c for c in cells for k in NEW_KEYS)
    (cell,) = [c for c in cells if c["q_holm"] == 0.109375]
    view = _view(root, f"comparisons/{SAVED_BEFORE_ID}.html")
    assert view["verdict"] == saved["comparison_verdict"] == "worse"
    (row,) = [r for r in view["rows"] if r["config_hash"] == cell["config_hash"] and r["event"] == "violated"]
    assert (row["q_holm"], row["q_holm_one_sided"]) == (0.109375, None)
    condition_view = _view(root, f"comparisons/{SAVED_BEFORE_ID}/{cell['config_hash']}.html")
    (block,) = [b for b in condition_view["events"] if b["event"] == "violated"]
    assert (block["test"]["q_holm"], block["test"]["q_holm_one_sided"]) == (0.109375, None)
    assert _cli(root, "ui").code == 0
    ui = root / ".poisson" / "ui" / "comparisons"
    table = (ui / f"{SAVED_BEFORE_ID}.html").read_text(encoding="utf-8")
    shown = _shown_after(table, CELL, HOLM_KEYS)
    assert len(shown) == len(view["rows"]) and {name for name, _, _ in shown} == {"q_holm"}, shown
    assert ("q_holm", 0.109375, "0.109") in shown, shown
    page = (ui / SAVED_BEFORE_ID / f"{cell['config_hash']}.html").read_text(encoding="utf-8")
    on_page = _shown_after(page, "Holm ", HOLM_KEYS)
    assert ("q_holm", 0.109375, "0.109") in on_page and {name for name, _, _ in on_page} == {"q_holm"}, on_page


def test_the_terminal_app_shows_the_two_sided_value_of_a_comparison_saved_before_0_7_0(tmp_path: Path) -> None:
    """Three condition screens, each beside that condition's own cells: after ``Holm's p`` each event
    shows its own ``q_holm``. One of the three has 0.109375, and no event but ``timeout`` has 1."""
    from test_pf6_app import BIG, reach

    folder = tmp_path / "w"
    shutil.copytree(SAVED_BEFORE, folder / "prove-runs", symlinks=True)
    saved = json.loads((folder / "prove-runs" / ".poisson" / "artifacts" / "comparison" / SAVED_BEFORE_ID / "comparison.json").read_text(encoding="utf-8"))
    own: dict[tuple[str, ...], dict[str, float]] = {}
    for event in saved["events"]:
        for cell in saved["by_event"][event]["cells"]:
            own.setdefault(tuple(sorted(map(str, cell["config"].values()))), {})[event] = cell["q_holm"]

    async def scenario(s: Session) -> dict[str, str]:
        await reach(s, "conditions", saved=True)
        seen: dict[str, str] = {}
        for i in range(3):
            await s.press("home", *(["down"] * i), "enter")
            g = await s.wait_title("condition")
            seen[" ".join(g.header.split())] = await s.read_through()
            await s.press("escape")
            await s.wait_title("conditions")
        return seen

    _, seen = drive(scenario, cwd=folder, size=BIG)
    visited = []
    for header, text in seen.items():
        (condition_,) = [values for values in own if set(values) <= set(header.split())]
        visited.append(own[condition_])
        # each event's own line, up to its value: never over the start of another event's
        shown = re.findall(r"had (\S+) only after(?:(?! only after).)*?Holm's p\s+([^\s,;]+)", " ".join(text.split()))
        assert {event for event, _ in shown} == set(own[condition_]), (header, shown)
        for event, value in shown:
            assert screen_shows(value, own[condition_][event]), (header, event, value, own[condition_][event])
    assert len(visited) == 3 and 0.109375 in [cells["violated"] for cells in visited], visited
    assert all(cells["violated"] < 1.0 == cells["timeout"] for cells in visited), visited


# ---------- the pages that describe it ----------


def _table_rows(page: str) -> list[list[str]]:
    return [[c.strip() for c in line.strip().strip("|").split("|")] for line in page.splitlines() if line.lstrip().startswith("|")]


def test_the_stability_page_lists_the_three_cell_keys_as_added_in_0_7_0() -> None:
    rows = _table_rows((DOCS / "stability.md").read_text(encoding="utf-8"))
    types = {"q_holm_one_sided": ("number", "null"), "holm_one_sided": ("true", "false"), "holm_one_sided_direction": ("`higher`", "`lower`", "null")}
    for key, words in types.items():
        found = [r for r in rows if re.search(rf"`{key}`", r[0])]
        assert len(found) == 1, (key, found)
        (row,) = found
        assert "cell" in row[0] and all(w in row[1] for w in words), row
        assert "always" in row[-1] and "0.7.0" in row[-1], row


def test_the_format_page_names_the_rule_and_the_three_cell_keys() -> None:
    page = (DOCS / "artifact-format.md").read_text(encoding="utf-8")
    rows = _table_rows(page)
    rules = [r for r in rows if "`verdict_rule`" in r[0]]
    assert rules and all(f"`{RULE}`" in r[1] for r in rules), rules
    (rule,) = [r for r in rules if "`comparison_verdict`" in r[0]]
    assert "0.7.0" in rule[1] and "`holm`" in rule[1], rule
    (new,) = [r for r in rows if all(f"`{k}`" in r[0] for k in NEW_KEYS)]
    assert "`higher`" in new[1] and "`lower`" in new[1] and "null" in new[1] and "0.7.0" in new[1], new
    (old,) = [r for r in rows if "`q_holm`" in r[0] and "`holm`" in r[0]]
    assert "two-sided" in old[1], old
    assert not re.search(r"whether the condition counted for the verdict", old[1]), old
    saved_table = page[page.index("conditions.parquet"):]
    assert "`q_holm_one_sided`" in saved_table


def test_the_recipe_that_counts_the_rows_reads_the_key_the_word_follows() -> None:
    page = (DOCS / "recipes" / "in-ci.md").read_text(encoding="utf-8")
    assert "holm_one_sided" in page
    assert not re.search(r"""if cell\[["']holm["']\]""", page), "the recipe counts rows by the two-sided key alone"


def test_the_attribution_page_says_a_comparison_gives_the_gates_word() -> None:
    page = " ".join((DOCS / "attribution.md").read_text(encoding="utf-8").split())
    assert re.search(r"`diff`[^.]*\bgate's word\b|\bgate's word\b[^.]*`diff`", page), "no sentence says diff gives the gate's word"


def test_the_changelog_says_what_changed_under_0_7_0() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    start = re.search(r"^## 0\.7\.0\b.*$", text, re.MULTILINE)
    assert start, "CHANGELOG.md has no 0.7.0 section"
    rest = text[start.end():]
    following = re.search(r"^## ", rest, re.MULTILINE)
    section = rest[: following.start()] if following else rest
    entries = [" ".join(e.split()) for e in re.split(r"\n(?=- )", section)]
    found = [e for e in entries if f"`{RULE}`" in e]
    assert len(found) == 1, found
    (entry,) = found
    assert re.search(r"`worse`.{0,40}where.{0,40}`trade`", entry), entry
    assert "gate" in entry and "both directions" in entry, entry
    for key in (*NEW_KEYS, "q_holm", "holm"):
        assert f"`{key}`" in entry, key
    assert re.search(r"`q_holm` and `holm` keep", entry), entry
    assert "check --fail-on" in entry and "`n_flagged_only`" in entry, entry
