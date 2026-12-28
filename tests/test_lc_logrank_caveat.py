"""Under the log-rank test, a condition whose two runs differ much in size says that the level its
verdict was counted at is approximate.

The log-rank p is a normal approximation, and half of it is too small on one side when one run has
far more episodes than the other. The build marks such a row and changes nothing else.

**The rule.** A row is inside the line when its comparison's method is ``logrank_bh`` and, with
``small`` and ``large`` the smaller and the larger of its own ``n_a`` and ``n_b``::

    large >= 5 * small    or    (small <= 10 and large >= 2 * small)

Whole numbers only. Either run may be the larger. Nothing else is read: not the events, not the
times, not ``q``, not whether the row counts.

**What a row inside the line gains.**

- ``holm_one_sided_note`` in its cell, directly after ``holm_one_sided_direction``: the string
  ``approximate level``. Every other cell of every document carries the key with null.
- ``n_approximate_level`` at the top of the comparison, directly after ``n_flagged_only``: the count
  of cells whose note is not null.
- One ``log-rank level`` line in the verdict block of ``diff`` and ``check``, after ``test`` and
  ``competing`` and before ``limits``, which names each such condition once with its two sizes, in
  the order of the plain table. ``report``, ``serve``, a saved comparison, the dashboard's pages
  and the terminal app show the same line.

**What does not move.** No number, no verdict word, no count and no exit code: with the two keys
taken out, every document is the one the build before printed, and with the one line taken out so
is every text. Those documents and texts are committed under ``tests/fixtures/logrank-caveat``.

**What is pinned.** LC.1 to LC.25, each by the tests named ``test_lc<N>_``. Every fixture is rows
written to a scratch store (``tests/lc_support.py``); no rollout runs. No test here measures the
log-rank test's error rate at unequal sizes: a test that held the rate would hold the defect.

**Readings this file fixes.**

- **r1** The sizes are the cell's own ``n_a`` and ``n_b``: episodes with an outcome, those read as
  still running at the horizon included.
- **r2** The line names conditions, not rows, and writes each as the plain table's ``condition``
  column does, with its cells' ``n_a against n_b``.
- **r3** The dashboard's condition page shows the line only on the page of a condition inside the
  line; its comparison page and its could-not-detect page show it whenever the comparison has it.
- **r4** A float in a committed document is held to nine significant digits, as the stability
  corpus is; keys and their order are held exactly.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
import shlex
import shutil
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from poisson_prove import _facts
from poisson_prove.diff import CELLS_COLUMNS, MultiDiffResult, diff, multi_diff
from poisson_prove.store import Store
from poisson_prove.survival import censor

import lc_support as lc
from lc_support import A_ID, B_ID, EVENT, HORIZON, arm, prove, strict, write_pair
from wording_support import block_since, group_limit_since, one_of_each

pytestmark = pytest.mark.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "logrank-caveat"
QUICKSTART = Path(__file__).resolve().parent / "fixtures" / "stability-0.5.0" / "work" / "quickstart-runs"

NOTE = "holm_one_sided_note"
COUNT = "n_approximate_level"
WORD = "approximate level"
LABEL = "log-rank level"
LOGRANK = "logrank_bh"
FAILURE = f"{EVENT}:failure"


def line_text(named: str, n: int, q: str = "0.05") -> str:
    """The ``log-rank level`` line for ``n`` conditions, ``named`` as ``<condition> (<n_a> against
    <n_b>)`` joined by commas."""
    return (
        f"approximate in {n} condition{'' if n == 1 else 's'}, where one run has far more episodes than the other: "
        f"{named}; at sizes like these the log-rank verdict can count a change that is not there more often than "
        f"q {q} allows; nothing printed here is changed by it"
    )


@pytest.fixture(autouse=True)
def _empty_home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.delenv("POISSON_PROVE_STORE", raising=False)
    monkeypatch.delenv("PROOFLOAD_STORE", raising=False)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)


# ---------- the rule, written a second time, and what every document is held to ----------


def inside(n_a: int, n_b: int) -> bool:
    small, large = min(n_a, n_b), max(n_a, n_b)
    return large >= 5 * small or (small <= 10 and large >= 2 * small)


def comparisons(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The comparison a document is, or under ``--methods all`` the one of each method."""
    if "method" in document:
        return [document]
    return [document[m] for m in lc.METHODS if isinstance(document.get(m), dict)]


def cells_of(comparison: Mapping[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for event, entry in comparison["by_event"].items():
        for cell in entry["cells"]:
            yield event, cell


def held(document: dict[str, Any]) -> dict[str, Any]:
    """LC.7 on one document: every cell carries the note, and it is the word exactly when the
    comparison's method is the log-rank test and the cell's own two sizes are inside the line."""
    found = comparisons(document)
    assert found, list(document)
    for comparison in found:
        for event, cell in cells_of(comparison):
            where = (comparison["method"], event, cell["config"], cell["n_a"], cell["n_b"])
            assert NOTE in cell, ("the cell has no " + NOTE, where)
            want = WORD if comparison["method"] == LOGRANK and inside(cell["n_a"], cell["n_b"]) else None
            assert cell[NOTE] == want and type(cell[NOTE]) is type(want), (cell[NOTE], where)
    return document


def raw(root: Path | str, *argv: str, codes: tuple[int, ...] = (0,)) -> dict[str, Any]:
    """A printed document as it is, with nothing held."""
    ran = prove(root, *argv)
    assert ran.code in codes, (ran.code, ran.err)
    return strict(ran.out)


def doc(root: Path | str, *argv: str, codes: tuple[int, ...] = (0,)) -> dict[str, Any]:
    """A printed document, held to LC.7: every document this file reads for the caveat passes here."""
    return held(raw(root, *argv, codes=codes))


def diff_doc(root: Path, *more: str, method: str = LOGRANK, events: tuple[str, ...] = (FAILURE,)) -> dict[str, Any]:
    return doc(root, "diff", A_ID, B_ID, *[w for e in events for w in ("--event", e)], "--method", method, "--json", *more)


def check_doc(root: Path, *more: str, method: str = LOGRANK, events: tuple[str, ...] = (FAILURE,)) -> dict[str, Any]:
    return doc(root, "check", A_ID, B_ID, *[w for e in events for w in ("--event", e)], "--method", method,
               "--fail-on", "any", "--json", *more, codes=(0, 4))


def text_of(root: Path, verb: str, *more: str, method: str = LOGRANK, events: tuple[str, ...] = (FAILURE,)) -> str:
    extra = ("--fail-on", "any") if verb == "check" else ()
    ran = prove(root, verb, A_ID, B_ID, *[w for e in events for w in ("--event", e)], "--method", method, *extra, *more)
    assert ran.code in (0, 4), (ran.code, ran.err)
    return ran.out


def by_name(document: Mapping[str, Any], event: str = EVENT) -> dict[str, dict[str, Any]]:
    """An event's cells by their condition's name (the one axis the stores here have)."""
    return {str(c["config"]["cell"]): c for c in document["by_event"][event]["cells"]}


def block(text: str) -> list[tuple[str, str]]:
    """The verdict block's detail lines, ``(label, text)`` in order."""
    out = []
    for line in text.split("\n\n", 1)[0].splitlines()[1:]:
        m = re.match(r"^  (\S(?:.*?\S)?)  (\S.*)$", line)
        assert m, line
        out.append((m.group(1), m.group(2)))
    return out


def level_lines(text: str) -> list[str]:
    return [words for label, words in block(text) if label == LABEL]


def plain_table(text: str) -> list[list[str]]:
    """The plain reading's table, a list of cells per row, its header first."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(r"^condition\s{2,}event\s{2,}before\b", line))
    rows = []
    for line in lines[start:]:
        if not line.strip():
            break
        rows.append(re.split(r"\s{2,}", line.strip()))
    return rows


def conditions_in_table_order(text: str) -> list[str]:
    """Each condition as the plain table writes it, once, in the order its first row appears."""
    return list(dict.fromkeys(row[0] for row in plain_table(text)[1:]))


def table_lines(text: str) -> list[str]:
    """Every line of a table in ``diff``'s text: the plain reading's rows and each markdown row."""
    lines = text.splitlines()
    out = [line for line in lines if line.startswith("|")]
    starts = [i for i, line in enumerate(lines) if re.match(r"^condition\s{2,}event\s{2,}before\b", line)]
    for start in starts:
        for line in lines[start:]:
            if not line.strip():
                break
            out.append(line)
    return out


def pair(tmp_path: Path, a: lc.Cells, b: lc.Cells, **kw: Any) -> Path:
    return write_pair(tmp_path / "prove-runs", a, b, **kw)


# ---------- the stores more than one test reads ----------

#: A condition per pair of sizes: its name, the first run's size, the second's, and whether the
#: pair is inside the line. The first eleven are the line's edges; the rest are more worked sizes
#: and the three where the second run is the larger.
SIZES: list[tuple[str, int, int, bool]] = [
    ("55v11", 55, 11, True),
    ("54v11", 54, 11, False),
    ("150v30", 150, 30, True),
    ("149v30", 149, 30, False),
    ("20v10", 20, 10, True),
    ("19v10", 19, 10, False),
    ("22v11", 22, 11, False),
    ("10v10", 10, 10, False),
    ("6v3", 6, 3, True),
    ("5v3", 5, 3, False),
    ("4000v100", 4000, 100, True),
    ("50v10", 50, 10, True),
    ("500v100", 500, 100, True),
    ("60v30", 60, 30, False),
    ("200v100", 200, 100, False),
    ("100v100", 100, 100, False),
    ("10v50", 10, 50, True),
    ("10v20", 10, 20, True),
    ("10v19", 10, 19, False),
]
EDGES = SIZES[:11]
SECOND_LARGER = SIZES[16:]


@pytest.fixture(scope="module")
def sizes(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Every pair of ``SIZES`` as one condition of one comparison, each arm with one event: once
    with two salts and once with one, for the paired test."""
    base = tmp_path_factory.mktemp("sizes")
    a = {name: arm(n_a, 1) for name, n_a, _, _ in SIZES}
    b = {name: arm(n_b, 1) for name, _, n_b, _ in SIZES}
    return {
        "apart": write_pair(base / "apart" / "prove-runs", a, b),
        "shared": write_pair(base / "shared" / "prove-runs", a, b, shared=True),
    }


@pytest.fixture(scope="module")
def sizes_logrank(sizes: dict[str, Path]) -> dict[str, dict[str, Any]]:
    return by_name(strict(prove(sizes["apart"], "diff", A_ID, B_ID, "--event", FAILURE, "--method", LOGRANK, "--json").out))


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The pairs whose documents were printed before the caveat was built (``lc_support.WORLDS``)."""
    return lc.build(tmp_path_factory.mktemp("world"))


#: Three conditions in one comparison: ``a`` at 20 against 10 and ``c`` at 50 against 10 are inside
#: the line, ``b`` at 30 against 30 is outside. ``a`` comes first in the plain table and has the
#: smaller ratio. Two events, so each condition has two rows.
THREE_A = {"a": arm(20, 2, stuck=2), "b": arm(30, 3, stuck=3), "c": arm(50, 2, stuck=5)}
THREE_B = {"a": arm(10, 1, stuck=1), "b": arm(30, 3, stuck=4), "c": arm(10, 8, stuck=1)}
BOTH = (FAILURE, "stuck:failure")
THREE_NAMED = "cell a (20 against 10), cell c (50 against 10)"


@pytest.fixture(scope="module")
def three(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_pair(tmp_path_factory.mktemp("three") / "prove-runs", THREE_A, THREE_B)


@pytest.fixture(scope="module")
def even(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One condition at 30 against 30: nothing is inside the line."""
    return write_pair(tmp_path_factory.mktemp("even") / "prove-runs", {"c": arm(30, 3)}, {"c": arm(30, 14)})


@pytest.fixture(scope="module")
def even_two(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two conditions, both at 30 against 30: nothing is inside the line."""
    return write_pair(tmp_path_factory.mktemp("even-two") / "prove-runs", {"c": arm(30, 3), "d": arm(30, 3)}, {"c": arm(30, 14), "d": arm(30, 3)})


@pytest.fixture(scope="module")
def fifty(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One condition at 50 against 10, whose one row counts as a rise."""
    return write_pair(tmp_path_factory.mktemp("fifty") / "prove-runs", {"c": arm(50, 2)}, {"c": arm(10, 9)})


# ---------- LC.1: the key ----------


def test_lc1_at_50_against_10_every_cell_of_the_condition_carries_the_word(tmp_path: Path) -> None:
    """LC.1: one condition, 50 episodes with an outcome against 10, two events: both of its cells
    have ``holm_one_sided_note`` equal to ``approximate level``, in ``diff --json`` and in
    ``check --json``."""
    root = pair(tmp_path, {"c": arm(50, 2, stuck=5)}, {"c": arm(10, 8, stuck=1)})
    for document in (diff_doc(root, events=BOTH), check_doc(root, events=BOTH)):
        found = [(event, cell["n_a"], cell["n_b"], cell[NOTE]) for event, cell in cells_of(document)]
        assert found == [(EVENT, 50, 10, WORD), ("stuck", 50, 10, WORD)], found


# ---------- LC.2, LC.3: the line's edges, either run the larger ----------


@pytest.mark.parametrize("name,n_a,n_b,word", EDGES, ids=[s[0] for s in EDGES])
def test_lc2_the_edges_of_the_line(name: str, n_a: int, n_b: int, word: bool, sizes_logrank: dict[str, dict[str, Any]]) -> None:
    """LC.2: both ends are included. 5 to 1 exactly carries the word with a smaller run above 10
    (55 against 11, 150 against 30) and one episode under it does not (54 against 11, 149 against
    30); 2 to 1 exactly carries it at a smaller run of 10 (20 against 10) and not at 19 against 10
    or with a smaller run of 11 (22 against 11); equal runs of 10 do not; 6 against 3 does and 5
    against 3 does not; 4,000 against 100 does."""
    cell = sizes_logrank[name]
    assert (cell["n_a"], cell["n_b"]) == (n_a, n_b), cell
    assert NOTE in cell, f"the cell has no {NOTE}"
    assert cell[NOTE] == (WORD if word else None), (name, cell[NOTE])


@pytest.mark.parametrize("name,n_a,n_b,word", SIZES[11:16], ids=[s[0] for s in SIZES[11:16]])
def test_lc2_more_worked_sizes(name: str, n_a: int, n_b: int, word: bool, sizes_logrank: dict[str, dict[str, Any]]) -> None:
    """LC.2, the other worked sizes: 50 against 10 and 500 against 100 carry the word; 60 against
    30, 200 against 100 and 100 against 100 do not."""
    cell = sizes_logrank[name]
    assert (cell["n_a"], cell["n_b"]) == (n_a, n_b), cell
    assert NOTE in cell, f"the cell has no {NOTE}"
    assert cell[NOTE] == (WORD if word else None), (name, cell[NOTE])


@pytest.mark.parametrize("name,n_a,n_b,word", SECOND_LARGER, ids=[s[0] for s in SECOND_LARGER])
def test_lc3_the_rule_does_not_read_which_run_is_the_larger(name: str, n_a: int, n_b: int, word: bool, sizes_logrank: dict[str, dict[str, Any]]) -> None:
    """LC.3: with the second run the larger, 10 against 50 and 10 against 20 carry the word and 10
    against 19 does not."""
    cell = sizes_logrank[name]
    assert (cell["n_a"], cell["n_b"]) == (n_a, n_b), cell
    assert NOTE in cell, f"the cell has no {NOTE}"
    assert cell[NOTE] == (WORD if word else None), (name, cell[NOTE])


# ---------- LC.4: the other two tests never carry it ----------


@pytest.mark.parametrize("method,salts", [("fisher_bh", "apart"), ("mcnemar_bh", "shared")])
def test_lc4_fisher_and_paired_rows_never_carry_the_caveat(method: str, salts: str, sizes: dict[str, Path]) -> None:
    """LC.4: under Fisher's test and under the paired test (the two runs sharing a salt), at 50
    against 10 and at every other size of the line's edges: every cell's note is null,
    ``n_approximate_level`` is 0, and neither ``diff`` nor ``check`` prints a ``log-rank level``
    line."""
    root = sizes[salts]
    for document in (diff_doc(root, method=method), check_doc(root, method=method)):
        cells = by_name(document)
        assert document["method"] == method and set(cells) == {s[0] for s in SIZES}
        assert {name: cell[NOTE] for name, cell in cells.items()} == dict.fromkeys(cells)
        assert document[COUNT] == 0 and type(document[COUNT]) is int
    for verb in ("diff", "check"):
        text = text_of(root, verb, method=method)
        assert level_lines(text) == [] and LABEL not in text, text[:1200]


# ---------- LC.5: the sizes are the cell's own ----------


def test_lc5a_errored_episodes_are_not_in_the_sizes(tmp_path: Path) -> None:
    """LC.5 (a): 55 stored episodes of which one errored, against 11, is 54 against 11 and carries
    no word; 50 against 12 stored of which two errored is 50 against 10 and carries it."""
    root = pair(
        tmp_path,
        {"first": arm(55, 3, errored=1), "second": arm(50, 3)},
        {"first": arm(11, 1), "second": arm(12, 1, errored=2)},
    )
    cells = by_name(diff_doc(root))
    assert [(c["n_a"], c["n_b"], c[NOTE]) for c in (cells["first"], cells["second"])] == [(54, 11, None), (50, 10, WORD)]


def test_lc5b_episodes_read_as_still_running_at_the_horizon_stay_in_the_sizes(world: Path) -> None:
    """LC.5 (b): 55 episodes of which 20 ended after the horizon, against 11. The 20 are read as
    still running at the horizon and stay in the size: ``n_a`` is 55 and the cell carries the word.
    Without them it would be 35 against 11, outside the line."""
    document = diff_doc(lc.store_of(world, "horizon", LOGRANK))
    (cell,) = by_name(document).values()
    assert document["truncated"] == 20 and (cell["n_a"], cell["n_b"]) == (55, 11)
    assert not inside(35, 11) and cell[NOTE] == WORD


def test_lc5c_the_sizes_are_the_conditions_not_the_runs(tmp_path: Path) -> None:
    """LC.5 (c): two conditions in one comparison, 50 against 10 and 30 against 30. The runs hold 80
    and 40 episodes, which is outside the line; the first condition carries the word and the
    second does not."""
    root = pair(tmp_path, {"c": arm(50, 2), "d": arm(30, 3)}, {"c": arm(10, 1), "d": arm(30, 3)})
    cells = by_name(diff_doc(root))
    assert not inside(80, 40)
    assert [(c["n_a"], c["n_b"], c[NOTE]) for c in (cells["c"], cells["d"])] == [(50, 10, WORD), (30, 30, None)]


def test_lc5d_episodes_that_reached_the_shorter_of_two_horizons_stay_in_the_sizes(tmp_path: Path) -> None:
    """LC.5 (d): the first run's horizon is 10 and the second's 6. Of the first run's 55 episodes,
    20 reached step 6 and are read as still running there; the second run's 11 all ended before
    it. ``n_a`` is 55, ``n_b`` is 11 and the cell carries the word. Without the 20 it would be 35
    against 11, outside the line."""
    a = {"c": [(3, EVENT, 1.0), (32, "ok", 3.0), (20, "ok", HORIZON)]}
    b = {"c": [(2, EVENT, 1.0), (9, "ok", 3.0)]}
    root = pair(tmp_path, a, b, horizon_b=6.0)
    document = diff_doc(root)
    (cell,) = by_name(document).values()
    assert (document["horizon_a"], document["horizon_b"], document["horizon"]) == (10.0, 6.0, 6.0)
    assert document["truncated"] == 20 and (cell["n_a"], cell["n_b"]) == (55, 11)
    assert cell[NOTE] == WORD


# ---------- LC.6: every event of the condition, a row with no events included ----------


def test_lc6_a_row_with_no_event_in_either_arm_carries_the_word_too(tmp_path: Path) -> None:
    """LC.6: a condition at 50 against 10 where no episode of either run ended in ``stuck``. Its
    ``stuck`` row has ``p`` 1 and cannot count, and carries the word as its ``fell`` row does: the
    rule reads the sizes only. The other condition, at 30 against 30, has ``stuck`` endings and
    carries nothing."""
    root = pair(tmp_path, {"c": arm(50, 2), "d": arm(30, 3, stuck=3)}, {"c": arm(10, 8), "d": arm(30, 3, stuck=4)})
    document = diff_doc(root, events=BOTH)
    stuck = by_name(document, "stuck")["c"]
    assert (stuck["events_a"], stuck["events_b"], stuck["p"], stuck["holm_one_sided"]) == (0, 0, 1.0, False)
    assert stuck[NOTE] == WORD and by_name(document, EVENT)["c"][NOTE] == WORD
    assert [by_name(document, event)["d"][NOTE] for event in (EVENT, "stuck")] == [None, None]


# ---------- LC.7: the note against the cell it sits in, in every document ----------


@pytest.mark.parametrize("name,world_name,method", lc.COMPARISONS, ids=[c[0] for c in lc.COMPARISONS])
def test_lc7_the_note_is_the_word_exactly_when_the_method_and_the_cells_own_sizes_say_so(name: str, world_name: str, method: str, world: Path) -> None:
    """LC.7: in ``diff --json`` and ``check --json`` of every comparison of the set, under every
    method, each cell's note is the word exactly when the document's ``method`` is ``logrank_bh``
    and the cell's own ``n_a`` and ``n_b`` meet the rule, and null otherwise."""
    store = lc.store_of(world, world_name, method)
    document = doc(store, *lc.diff_argv(world_name, method), "--json")
    check = doc(store, *lc.check_argv(world_name, method, "any"), "--json", codes=(0, 4))
    assert document["method"] == check["method"] == method
    assert [cell[NOTE] for _, cell in cells_of(document)] == [cell[NOTE] for _, cell in cells_of(check)]


def test_lc7_under_methods_all_each_methods_cells_are_held_to_their_own_method(world: Path, sizes: dict[str, Path]) -> None:
    """LC.7 under ``--methods all``: each method's object is held by its own method, so the same
    condition carries the word in the log-rank object and null in the other two."""
    for store in (lc.store_of(world, "rise", "mcnemar_bh"), sizes["shared"]):
        document = doc(store, "diff", A_ID, B_ID, "--event", FAILURE, "--methods", "all", "--json")
        assert [c["method"] for c in comparisons(document)] == list(lc.METHODS)
        noted = {c["method"]: sum(cell[NOTE] is not None for _, cell in cells_of(c)) for c in comparisons(document)}
        assert noted["fisher_bh"] == noted["mcnemar_bh"] == 0 and noted[LOGRANK] > 0, noted


def test_lc7_a_wrong_note_is_found() -> None:
    """LC.7's reading, on a document changed by hand: the word on a Fisher cell, the word on a
    log-rank cell at 30 against 30, null at 50 against 10 and a missing key are each found."""
    def cell(n_a: int, n_b: int, note: Any) -> dict[str, Any]:
        return {"config": {"cell": "c"}, "n_a": n_a, "n_b": n_b, NOTE: note}

    def document(method: str, one: dict[str, Any]) -> dict[str, Any]:
        return {"method": method, "by_event": {EVENT: {"cells": [one]}}}

    assert held(document(LOGRANK, cell(50, 10, WORD))) and held(document("fisher_bh", cell(50, 10, None)))
    bare = cell(50, 10, WORD)
    del bare[NOTE]
    for wrong in (document("fisher_bh", cell(50, 10, WORD)), document(LOGRANK, cell(30, 30, WORD)),
                  document(LOGRANK, cell(50, 10, None)), document(LOGRANK, cell(50, 10, "approximate")), document(LOGRANK, bare)):
        with pytest.raises(AssertionError):
            held(wrong)


# ---------- LC.8: the comparison's count ----------


def test_lc8_the_count_is_the_cells_with_a_note_over_every_event(world: Path, even: Path) -> None:
    """LC.8: ``n_approximate_level`` is a whole number at the top of the comparison, directly after
    ``n_flagged_only``, in ``diff --json`` and in ``check --json``: 0 at 30 against 30, and 2 with
    one condition inside the line and two events (it counts cells, not conditions)."""
    two = lc.store_of(world, "two-events", LOGRANK)
    for root, events, want in ((even, (FAILURE,), 0), (two, BOTH, 2)):
        for document in (diff_doc(root, events=events), check_doc(root, events=events)):
            assert COUNT in document, f"the comparison has no {COUNT}"
            assert document[COUNT] == want and type(document[COUNT]) is int, document[COUNT]
            assert document[COUNT] == sum(cell[NOTE] is not None for _, cell in cells_of(document))
            keys = list(document)
            assert keys[keys.index(COUNT) - 1] == "n_flagged_only", keys
    conditions = {str(cell["config"]["cell"]) for _, cell in cells_of(diff_doc(two, events=BOTH)) if cell[NOTE] is not None}
    assert conditions == {"c"}


def test_lc8_under_methods_all_each_method_has_its_own_count(world: Path) -> None:
    """LC.8: under ``--methods all`` the count is in each method's object, above 0 in the log-rank
    one only."""
    document = doc(lc.store_of(world, "rise", "mcnemar_bh"), "diff", A_ID, B_ID, "--event", FAILURE, "--methods", "all", "--json")
    assert COUNT not in document
    assert {m: document[m].get(COUNT) for m in lc.METHODS} == {"fisher_bh": 0, LOGRANK: 1, "mcnemar_bh": 0}


# ---------- LC.9: where the key sits ----------


def frames(root: Path, method: str, events: tuple[str, ...] = (EVENT,)) -> MultiDiffResult:
    store = Store(root)
    return multi_diff(store.read(A_ID), store.read(B_ID), events=list(events), method=method,  # type: ignore[arg-type]
                      manifest_a=store.manifest(A_ID), manifest_b=store.manifest(B_ID))


def test_lc9_the_key_comes_directly_after_holm_one_sided_direction(three: Path) -> None:
    """LC.9: in every cell of ``diff --json`` and ``check --json`` the key after
    ``holm_one_sided_direction`` is ``holm_one_sided_note``, and ``CELLS_COLUMNS`` has it there."""
    for document in (diff_doc(three, events=BOTH), check_doc(three, events=BOTH), diff_doc(three, events=BOTH, method="fisher_bh")):
        for _, cell in cells_of(document):
            keys = list(cell)
            assert keys[keys.index("holm_one_sided_direction") + 1] == NOTE, keys
    assert NOTE in CELLS_COLUMNS, f"CELLS_COLUMNS has no {NOTE}"
    assert CELLS_COLUMNS[CELLS_COLUMNS.index("holm_one_sided_direction") + 1] == NOTE


@pytest.mark.parametrize("method", [LOGRANK, "fisher_bh"])
def test_lc9_each_events_frame_has_the_column_with_none_and_never_nan(method: str, three: Path) -> None:
    """LC.9: each event's ``cells`` frame has the column in its place, holding the word or ``None``:
    never NaN, which would print as a bare ``NaN`` or be refused by a strict writer."""
    result = frames(three, method, (EVENT, "stuck"))
    for event in result.events:
        cells = result.by_event[event].cells
        assert list(cells.columns) == list(CELLS_COLUMNS) and NOTE in cells.columns
        values = {str(config["cell"]): note for config, note in zip(cells["config"], cells[NOTE], strict=True)}
        want = {"a": WORD, "b": None, "c": WORD} if method == LOGRANK else {"a": None, "b": None, "c": None}
        assert values == want and all(v is None or type(v) is str for v in values.values()), values
    strict(json.dumps(result.to_json(), allow_nan=False))


# ---------- LC.10: the worked example ----------


def test_lc10_the_worked_example_keeps_its_p_and_carries_the_word(tmp_path: Path) -> None:
    """LC.10: 190 episodes with 1 event against 10 with 2, every episode ending at the same step.
    The two-sided ``p`` is 8.411e-07 to four figures, as before, and the cell carries the word."""
    def one_step(k: int, n: int) -> list[lc.Part]:
        return [(k, EVENT, 1.0), (n - k, "ok", 1.0)]

    root = pair(tmp_path, {"c": one_step(1, 190)}, {"c": one_step(2, 10)}, horizon_a=1.0, horizon_b=1.0)
    (cell,) = by_name(raw(root, "diff", A_ID, B_ID, "--event", FAILURE, "--method", LOGRANK, "--json")).values()
    assert (cell["n_a"], cell["events_a"], cell["n_b"], cell["events_b"]) == (190, 1, 10, 2)
    assert f"{cell['p']:.3e}" == "8.411e-07", cell["p"]
    assert cell.get(NOTE) == WORD, f"the cell has no {NOTE}" if NOTE not in cell else cell[NOTE]


# ---------- LC.24: the single-event diff ----------


def single(root: Path, method: str) -> pd.DataFrame:
    store = Store(root)
    result = diff(censor(store.read(A_ID), EVENT), censor(store.read(B_ID), EVENT), event=EVENT, method=method,  # type: ignore[arg-type]
                  manifest_a=store.manifest(A_ID), manifest_b=store.manifest(B_ID))
    return result.cells


def test_lc24_the_single_event_diff_sets_the_note_by_the_same_rule(fifty: Path, even: Path) -> None:
    """LC.24: the single-event ``diff`` under the log-rank test has the column in its frame, after
    ``holm_one_sided_direction``: ``approximate level`` on every row at 50 against 10, ``None`` at
    30 against 30, and ``None`` under Fisher's test at 50 against 10."""
    for root, method, want in ((fifty, LOGRANK, WORD), (even, LOGRANK, None), (fifty, "fisher_bh", None)):
        cells = single(root, method)
        assert NOTE in cells.columns, f"the single-event frame has no {NOTE}"
        assert list(cells.columns) == list(CELLS_COLUMNS)
        assert len(cells) == 1 and list(cells[NOTE]) == [want], (method, list(cells[NOTE]))


# ---------- LC.11, LC.12, LC.13: nothing moves ----------


def differences(old: Any, new: Any, at: str = "") -> list[str]:
    """Where two documents differ: keys and their order, and every value, a number to nine
    significant digits."""
    if isinstance(old, dict) and isinstance(new, dict):
        if list(old) != list(new):
            return [f"{at or 'the document'}: keys {list(new)} for {list(old)}"]
        return [line for key in old for line in differences(old[key], new[key], f"{at}.{key}" if at else key)]
    if isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            return [f"{at}: {len(new)} items for {len(old)}"]
        return [line for i, (a, b) in enumerate(zip(old, new, strict=True)) for line in differences(a, b, f"{at}[{i}]")]
    if isinstance(old, float) and isinstance(new, float):
        return [] if math.isclose(old, new, rel_tol=1e-9, abs_tol=1e-12) else [f"{at}: {new!r} for {old!r}"]
    return [] if type(old) is type(new) and old == new else [f"{at}: {new!r} for {old!r}"]


def without_the_caveat(node: Any) -> Any:
    """A document with the two keys taken out, at any depth."""
    if isinstance(node, list):
        return [without_the_caveat(item) for item in node]
    if isinstance(node, dict):
        return {key: without_the_caveat(value) for key, value in node.items() if key not in (NOTE, COUNT)}
    return node


def printed_before(name: str) -> dict[str, Any]:
    return strict(group_limit_since(one_of_each((FIXTURES / "documents" / f"{name}.json").read_text(encoding="utf-8"))))


def text_before(name: str) -> str:
    return group_limit_since(one_of_each((FIXTURES / "text" / f"{name}.txt").read_text(encoding="utf-8")))


def on_store(text: str, store: Path) -> str:
    """``diff``'s text with the ``--store`` it was typed with at the end of its last line, the one
    ``next:``. The build that printed the committed texts left it out."""
    *_, last = text.splitlines()
    assert last.startswith("  next: ") and text.endswith(f"{last}\n") and "--store" not in text, text
    return f"{text[:-1]} {shlex.join(['--store', str(store)])}\n"


def test_lc11_the_committed_documents_are_the_set_and_were_printed_before_the_caveat() -> None:
    """LC.11's files: one document per comparison of the set and one under ``--methods all``, none
    of which holds either key; the set has 50 against 10 where the row counts as a rise and where
    nothing counts, 20 against 10, 30 against 30, two events, and episodes past the horizon, each
    under the three methods."""
    names = sorted(p.stem for p in (FIXTURES / "documents").iterdir())
    assert names == sorted([*(c[0] for c in lc.COMPARISONS), "rise-all-methods"])
    for name in names:
        text = (FIXTURES / "documents" / f"{name}.json").read_text(encoding="utf-8")
        assert NOTE not in text and COUNT not in text, name
    rise, quiet = by_name(printed_before("rise-logrank_bh"))["c"], by_name(printed_before("quiet-logrank_bh"))["c"]
    assert (rise["n_a"], rise["n_b"], rise["holm_one_sided"], rise["holm_one_sided_direction"]) == (50, 10, True, "higher")
    assert (quiet["n_a"], quiet["n_b"], quiet["holm_one_sided"]) == (50, 10, False)
    assert [(c["n_a"], c["n_b"]) for c in by_name(printed_before("twenty-logrank_bh")).values()] == [(20, 10)]
    assert [(c["n_a"], c["n_b"]) for c in by_name(printed_before("even-logrank_bh")).values()] == [(30, 30)]
    assert printed_before("two-events-logrank_bh")["events"] == [EVENT, "stuck"]
    assert printed_before("horizon-logrank_bh")["truncated"] == 20
    assert set(json.loads((FIXTURES / "checks.json").read_text(encoding="utf-8"))) == {c[0] for c in lc.COMPARISONS}


@pytest.mark.parametrize("name,world_name,method", lc.COMPARISONS, ids=[c[0] for c in lc.COMPARISONS])
def test_lc11_with_the_two_keys_taken_out_the_document_is_the_one_printed_before(name: str, world_name: str, method: str, world: Path) -> None:
    """LC.11: this build's ``diff --json`` with ``holm_one_sided_note`` and ``n_approximate_level``
    taken out is the document the build before printed: the same keys in the same order with the
    same values."""
    document = raw(lc.store_of(world, world_name, method), *lc.diff_argv(world_name, method), "--json")
    found = differences(printed_before(name), without_the_caveat(document))
    assert not found, found[:10]


def test_lc11_the_same_under_methods_all(world: Path) -> None:
    document = raw(lc.store_of(world, "rise", "mcnemar_bh"), "diff", A_ID, B_ID, "--event", FAILURE, "--methods", "all", "--json")
    found = differences(printed_before("rise-all-methods"), without_the_caveat(document))
    assert not found, found[:10]


CHECKS = [(name, world_name, method, fail_on) for name, world_name, method in lc.COMPARISONS for fail_on in lc.FAIL_ON]


@pytest.mark.parametrize("name,world_name,method,fail_on", CHECKS, ids=[f"{c[0]}-{c[3]}" for c in CHECKS])
def test_lc12_check_exits_and_says_what_it_did_before(name: str, world_name: str, method: str, fail_on: str, world: Path) -> None:
    """LC.12: for the same set, ``check`` under each ``--fail-on`` exits with the code it had and
    prints the ``passed`` and ``verdict`` it printed."""
    before = json.loads((FIXTURES / "checks.json").read_text(encoding="utf-8"))[name][fail_on]
    ran = prove(lc.store_of(world, world_name, method), *lc.check_argv(world_name, method, fail_on), "--json")
    document = strict(ran.out)
    assert {"code": ran.code, "passed": document["passed"], "verdict": document["verdict"]} == before


def test_lc12_the_gate_still_fails_on_a_counted_row_that_carries_the_caveat(world: Path) -> None:
    """LC.12: the one row of 50 against 10 counts as worse and carries the word. ``check --fail-on
    worse`` exits 4 with ``passed`` false: the caveat warns and does not stop the row counting."""
    ran = prove(lc.store_of(world, "rise", LOGRANK), *lc.check_argv("rise", LOGRANK, "worse"), "--json")
    document = strict(ran.out)
    (cell,) = by_name(document).values()
    assert (ran.code, document["passed"], document["verdict"]) == (4, False, "failed")
    assert (cell["holm_one_sided"], cell["holm_one_sided_direction"], cell["verdict"]) == (True, "higher", "worse")
    assert cell.get(NOTE) == WORD and document.get(COUNT) == 1, (cell.get(NOTE), document.get(COUNT))


@pytest.mark.parametrize("verb", ["diff", "check"])
def test_lc13_the_same_bytes_twice_on_a_comparison_that_carries_the_caveat(verb: str, world: Path) -> None:
    """LC.13: ``diff --json`` and ``check --json`` print the same bytes when run twice."""
    store = lc.store_of(world, "two-events", LOGRANK)
    argv = lc.diff_argv("two-events", LOGRANK) if verb == "diff" else lc.check_argv("two-events", LOGRANK, "any")
    first, second = prove(store, *argv, "--json"), prove(store, *argv, "--json")
    assert first.code == second.code and first.out == second.out and first.out


# ---------- LC.14: the quickstart pair ----------


@pytest.fixture
def quickstart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the quickstart pair (paired at sweep time), read from the folder it sits in, as
    its texts were printed."""
    shutil.copytree(QUICKSTART, tmp_path / "quickstart-runs")
    monkeypatch.chdir(tmp_path)
    return Path("quickstart-runs")


def test_lc14_on_the_quickstart_pair_every_note_is_null_and_the_count_is_0(quickstart: Path) -> None:
    """LC.14: the quickstart's comparison is the paired test's, the default. Every cell's note is
    null and ``n_approximate_level`` is 0, in ``diff --json`` and ``check --json``."""
    for argv in (("diff",), ("check", "--event", "violated")):
        document = doc(quickstart, *argv, "--json")
        assert document["method"] == "mcnemar_bh" and document.get(COUNT) == 0
        assert [cell[NOTE] for _, cell in cells_of(document)] == [None] * document["n_tests"]


@pytest.mark.parametrize("name,argv", [("quickstart-diff", ("diff",)), ("quickstart-diff-full", ("diff", "--full")),
                                       ("quickstart-check", ("check", "--event", "violated"))])
def test_lc14_the_quickstarts_text_is_what_it_was(name: str, argv: tuple[str, ...], quickstart: Path) -> None:
    """LC.14: the text of ``diff``, ``diff --full`` and ``check --event violated`` on the
    quickstart pair is what the build before printed, byte for byte, apart from the two places where
    ``diff --full`` now says that one of the two flagged falls of ``timeout`` does not count, the
    store that ``diff``'s ``next:`` line now names, the ``fragility`` line's conditions, which are
    now named as the tables name them, the caption's words for what the paired test compares, and the
    lines under the verdict's that ``block_since`` names."""
    ran = prove(quickstart, *argv)
    assert ran.code == 0, ran.err
    out = ran.out
    for mark in (" flagged (1 safer, 1 worse counted)", ", n_holm_safer=1, n_holm_worse=1"):
        assert out.count(mark) == (name == "quickstart-diff-full"), (mark, out)
        out = out.replace(mark, "")
    before = text_before(name)
    for old, new in (("task_id refund, tool_fail_rate 0.55", "task_id refund · tool_fail_rate 0.55"),
                     ("task_id refund, tool_fail_rate 0.0 ", "task_id refund · tool_fail_rate 0 "),
                     ("; the tests compare the rates, and ", "; the tests compare the matched pairs' shares, and ")):
        before = before.replace(old, new)
    before = block_since(before, out, argv[0], full="--full" in argv)
    assert out == (on_store(before, quickstart) if argv[0] == "diff" else before)


# ---------- LC.25: a result built by hand ----------


def test_lc25_a_result_built_by_hand_without_the_count_or_the_column_builds_and_has_no_line(fifty: Path) -> None:
    """LC.25: a ``MultiDiffResult`` built from keywords without ``n_approximate_level``, its method
    the log-rank test, its frames without the ``holm_one_sided_note`` column, at 50 against 10. It
    builds; its count is the default, 0, and ``to_json()`` gives 0; its cells carry what the frame
    carries, so no ``holm_one_sided_note`` key; and the verdict's lines are written without an
    error and without a ``log-rank level`` line."""
    real = frames(fifty, LOGRANK)
    assert [(int(n_a), int(n_b)) for n_a, n_b in zip(real.by_event[EVENT].cells["n_a"], real.by_event[EVENT].cells["n_b"], strict=True)] == [(50, 10)]
    by_event = {
        event: dataclasses.replace(entry, cells=entry.cells.drop(columns=[NOTE], errors="ignore"))
        for event, entry in real.by_event.items()
    }
    given = ("events", "method", "seed_identity_match", "unpaired_analysis", "q", "t_unit", "horizon", "n_tests",
             "n_not_comparable", "dropped_a", "dropped_b", "truncated", "trades", "inferred", "non_event")
    built = MultiDiffResult(by_event=by_event, **{name: getattr(real, name) for name in given})
    assert built.method == LOGRANK and NOTE not in built.by_event[EVENT].cells.columns
    assert getattr(built, COUNT, "no such field") == 0
    document = built.to_json()
    assert document.get(COUNT, "no such key") == 0
    assert all(NOTE not in cell for _, cell in cells_of(document))
    labels = [label for label, _ in _facts.lines(built)]
    assert "test" in labels and LABEL not in labels, labels


# ---------- LC.15, LC.16, LC.17: the line ----------


@pytest.mark.parametrize("verb", ["diff", "check"])
def test_lc15_one_line_after_test_and_before_limits_with_the_sentence_and_the_comparisons_q(verb: str, fifty: Path, even: Path) -> None:
    """LC.15: at 50 against 10, ``diff`` and ``check`` print exactly one detail line labelled
    ``log-rank level``, after the ``test`` line and before ``limits``; its text is the sentence,
    with 1 condition named and the comparison's own ``q``: ``q 0.05`` by default and ``q 0.1``
    under ``--q 0.1``, the rest the same. At 30 against 30 no such line is printed."""
    named = "cell c (50 against 10)"
    for more, q in (((), "0.05"), (("--q", "0.1"), "0.1")):
        text = text_of(fifty, verb, *more)
        labels = [label for label, _ in block(text)]
        assert labels.count(LABEL) == 1, labels
        assert labels.index("test") < labels.index(LABEL) < labels.index("limits"), labels
        assert labels[labels.index(LABEL) + 1] == "limits", labels
        assert level_lines(text) == [line_text(named, 1, q)]
        assert text.count(LABEL) == 1
    assert line_text(named, 1) == (
        "approximate in 1 condition, where one run has far more episodes than the other: cell c (50 against 10); "
        "at sizes like these the log-rank verdict can count a change that is not there more often than q 0.05 allows; "
        "nothing printed here is changed by it"
    )
    nothing = text_of(even, verb)
    assert [label for label, _ in block(nothing)].count("test") == 1 and LABEL not in nothing


def test_lc15_the_line_comes_after_the_competing_line_when_there_is_one(three: Path) -> None:
    """LC.15: with a ``competing`` line in the block, the ``log-rank level`` line is the one after
    it, and ``limits`` the one after that."""
    labels = [label for label, _ in block(text_of(three, "diff", events=BOTH))]
    assert "competing" in labels and LABEL in labels, labels
    at = labels.index(LABEL)
    assert labels[at - 2 : at + 2] == ["test", "competing", LABEL, "limits"], labels


@pytest.mark.parametrize("verb", ["diff", "check"])
def test_lc16_the_line_names_each_condition_inside_the_line_once_in_the_plain_tables_order(verb: str, three: Path) -> None:
    """LC.16: three conditions and two events. The two inside the line are named, each once though
    each has two rows, with ``n_a against n_b`` as its cells print them, and the one at 30 against
    30 is not. They come in the plain table's order, which puts the smaller ratio first here."""
    text = text_of(three, verb, events=BOTH)
    assert level_lines(text) == [line_text(THREE_NAMED, 2)]
    document = diff_doc(three, events=BOTH)
    noted = {f"cell {cell['config']['cell']}": (cell["n_a"], cell["n_b"]) for _, cell in cells_of(document) if cell[NOTE] is not None}
    order = [name for name in conditions_in_table_order(text_of(three, "diff", events=BOTH)) if name in noted]
    assert order == ["cell a", "cell c"]
    assert THREE_NAMED == ", ".join(f"{name} ({noted[name][0]} against {noted[name][1]})" for name in order)
    assert "cell b" not in level_lines(text)[0]


def test_lc16_with_one_condition_it_says_1_condition(fifty: Path) -> None:
    lines = level_lines(text_of(fifty, "diff"))
    assert len(lines) == 1 and lines[0].startswith("approximate in 1 condition, where "), lines


#: Two axes, a number and a word. The plain table writes a condition's axes in their stored order
#: (``load`` before ``task``) and orders the conditions by their values, numbers as numbers: load 2,
#: load 5, load 10.
TWO_AXES = {
    "x": {"task": "pay", "load": 10},
    "y": {"task": "pay", "load": 2},
    "z": {"task": "book", "load": 5},
}


def test_lc16_sizes_of_a_thousand_and_over_are_written_in_plain_digits(tmp_path: Path) -> None:
    """The sizes are the cell's ``n_a`` and ``n_b`` as the ``--full`` table and the JSON print them:
    ``1000``, with no separator."""
    root = write_pair(tmp_path / "prove-runs", {"c": arm(1000, 20)}, {"c": arm(100, 30)})
    for verb in ("diff", "check"):
        assert level_lines(text_of(root, verb)) == [line_text("cell c (1000 against 100)", 1)], verb


def test_lc16_a_condition_is_written_as_the_plain_tables_condition_column_writes_it(tmp_path: Path) -> None:
    """LC.16 with two axes: the line writes each condition as the plain table's ``condition`` column
    does (``load 2 · task pay``) and in that table's order, in which load 2 comes before load 10."""
    a = {"x": arm(20, 2), "y": arm(50, 2), "z": arm(30, 3)}
    b = {"x": arm(10, 1), "y": arm(10, 8), "z": arm(30, 3)}
    root = write_pair(tmp_path / "prove-runs", a, b, configs=TWO_AXES)
    text = text_of(root, "diff")
    shown = conditions_in_table_order(text)
    assert shown == ["load 2 · task pay", "load 5 · task book", "load 10 · task pay"], shown
    assert level_lines(text) == [line_text("load 2 · task pay (50 against 10), load 10 · task pay (20 against 10)", 2)]
    assert level_lines(text_of(root, "check")) == level_lines(text)


@pytest.mark.parametrize("name,world_name,method", lc.COMPARISONS, ids=[c[0] for c in lc.COMPARISONS])
def test_lc17_the_line_is_printed_exactly_when_the_count_is_above_0(name: str, world_name: str, method: str, world: Path) -> None:
    """LC.17: over the set, ``diff`` and ``check`` print the line exactly when the same command
    with ``--json`` gives ``n_approximate_level`` above 0, and it names as many conditions as have
    a cell with the note."""
    store = lc.store_of(world, world_name, method)
    for argv in (lc.diff_argv(world_name, method), lc.check_argv(world_name, method, "any")):
        document = doc(store, *argv, "--json", codes=(0, 4))
        ran = prove(store, *argv)
        assert ran.code in (0, 4), ran.err
        lines = level_lines(ran.out)
        assert COUNT in document, f"the comparison has no {COUNT}"
        assert len(lines) == (1 if document[COUNT] > 0 else 0), (document[COUNT], lines)
        assert (LABEL in ran.out) is (document[COUNT] > 0)
        noted = {str(cell["config_hash"]) for _, cell in cells_of(document) if cell[NOTE] is not None}
        if lines:
            assert lines[0].startswith(f"approximate in {len(noted)} condition{'' if len(noted) == 1 else 's'}, where ")
    assert (document[COUNT] > 0) is (method == LOGRANK and world_name != "even")


# ---------- LC.18: the tables, and the rest of the text ----------

WITH_THE_CAVEAT = [c for c in lc.COMPARISONS if c[2] == LOGRANK and c[1] != "even"]


def without_the_line(text: str) -> str:
    return "".join(line for line in text.splitlines(keepends=True) if not line.startswith(f"  {LABEL}  "))


@pytest.mark.parametrize("name,world_name,method", WITH_THE_CAVEAT, ids=[c[0] for c in WITH_THE_CAVEAT])
def test_lc18_the_rows_of_the_tables_are_what_they_were(name: str, world_name: str, method: str, world: Path) -> None:
    """LC.18: on a comparison that carries the caveat, the plain table and each ``--full`` table are
    what the build before printed, line for line: no mark on a row and no line between rows. The
    rest of the text is what it was too, but for the one ``log-rank level`` line, the store that
    ``diff``'s ``next:`` line now names, and the lines ``block_since`` names."""
    store = lc.store_of(world, world_name, method)
    for suffix, more in (("diff", ()), ("diff-full", ("--full",))):
        ran = prove(store, *lc.diff_argv(world_name, method), *more)
        before = text_before(f"{name}-{suffix}")
        assert ran.code == 0 and table_lines(before), ran.err
        assert table_lines(ran.out) == table_lines(before)
        assert without_the_line(ran.out) == on_store(block_since(before, ran.out, "diff", full=bool(more)), store)
    ran = prove(store, *lc.check_argv(world_name, method, "any"))
    assert without_the_line(ran.out) == block_since(text_before(f"{name}-check"), ran.out, "check")


def test_lc18_the_committed_texts_have_tables_and_no_line() -> None:
    """LC.18's files: the plain text has the plain table, the ``--full`` text has markdown tables,
    and none was printed with the line."""
    for name, _, _ in lc.COMPARISONS:
        plain, full = text_before(f"{name}-diff"), text_before(f"{name}-diff-full")
        assert len(plain_table(plain)) >= 2 and len([line for line in table_lines(full) if line.startswith("|")]) >= 3, name
        assert LABEL not in plain + full + text_before(f"{name}-check"), name


# ---------- LC.19, LC.20: report and serve ----------


def squashed(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text).replace("&#x27;", "'").replace("&#39;", "'").replace("&amp;", "&").split())


def test_lc19_the_report_and_the_receipt_hold_the_line_inside_and_no_label_outside(three: Path, even_two: Path, tmp_path: Path) -> None:
    """LC.19: ``report.md`` and ``receipt.html`` of a comparison inside the line hold the line's
    text; of one outside it they do not hold the label."""
    for root, events, line in ((three, BOTH, line_text(THREE_NAMED, 2)), (even_two, (FAILURE,), None)):
        out = tmp_path / ("inside" if line else "outside")
        ran = prove(root, "report", A_ID, B_ID, *[w for e in events for w in ("--event", e)], "--method", LOGRANK, "--x", "cell", "--out", str(out))
        assert ran.code == 0, ran.err
        for name in ("report.md", "receipt.html"):
            written = (out / name).read_text(encoding="utf-8")
            text = squashed(written) if name.endswith(".html") else " ".join(written.split())
            if line is None:
                assert LABEL not in text, name
            else:
                assert line in text, (name, "the line is not in the file")
                assert text.count(LABEL) == 1, name


def page_of(root: Path, events: tuple[str, ...] = (FAILURE,), method: str = LOGRANK) -> dict[str, Any]:
    return raw(root, "serve", A_ID, B_ID, *[w for e in events for w in ("--event", e)], "--method", method, "--x", "cell", "--json")


def panel_cells(page: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [cell for panel in page["panels"] for cell in panel["cells"]]


def named_keys() -> list[str]:
    """The keys ``docs/stability.md`` names for ``poisson-prove.viewpair/7``, as written there."""
    page = (DOCS / "stability.md").read_text(encoding="utf-8")
    under = page.split("### `poisson-prove.viewpair/7`", 1)[1].split("\n### ", 1)[0]
    rows = [line for line in under.splitlines() if line.startswith("| `")]
    return [re.match(r"^\| `([^`]+)`", row).group(1) for row in rows]  # type: ignore[union-attr]


def reached(node: Any, parts: list[str]) -> bool:
    """Whether a named key is in the page: through every item of a list, and not below a null."""
    if not parts:
        return True
    name, many = parts[0].removesuffix("[]"), parts[0].endswith("[]")
    if node is None:
        return True
    if not isinstance(node, dict) or name not in node:
        return False
    value = node[name]
    if many:
        return isinstance(value, list) and all(reached(item, parts[1:]) for item in value)
    return reached(value, parts[1:])


def test_lc20_serve_json_has_the_fact_and_the_key_and_is_still_viewpair_7(three: Path, even_two: Path) -> None:
    """LC.20: ``serve --json`` of a comparison inside the line has one item of ``summary.facts``
    labelled ``log-rank level``, holding the line, and every panel cell has
    ``holm_one_sided_note`` directly after ``holm_one_sided_direction``. The schema is still
    ``poisson-prove.viewpair/7`` and every key the page's table names with a plain path is there.
    A comparison outside the line has no such fact."""
    page = page_of(three, BOTH)
    assert page["schema"] == "poisson-prove.viewpair/7"
    paths = [key for key in named_keys() if "<" not in key and not key.startswith(".")]
    assert len(paths) > 20 and "schema" in paths and "summary.pointer" in paths
    assert [key for key in paths if not reached(page, key.split("."))] == []
    facts = [f for f in page["summary"]["facts"] if f["label"] == LABEL]
    assert [f["line"] for f in facts] == [line_text(THREE_NAMED, 2)], facts
    cells = panel_cells(page)
    assert len(cells) == 6
    for cell in cells:
        keys = list(cell)
        assert NOTE in cell, f"the panel cell has no {NOTE}"
        assert keys[keys.index("holm_one_sided_direction") + 1] == NOTE, keys
        assert cell[NOTE] == (WORD if inside(cell["n_a"], cell["n_b"]) else None)
    outside = page_of(even_two)
    assert [f for f in outside["summary"]["facts"] if f["label"] == LABEL] == []
    assert [cell[NOTE] for cell in panel_cells(outside)] == [None, None]


# ---------- LC.21: a saved comparison, the dashboard's pages and the terminal app ----------


def saved(root: Path, events: tuple[str, ...]) -> str:
    """``diff --save`` under the log-rank test; the saved comparison's id."""
    ran = prove(root, "diff", A_ID, B_ID, *[w for e in events for w in ("--event", e)], "--method", LOGRANK, "--save")
    assert ran.code == 0, ran.err
    (cid,) = [p.name for p in (root / ".poisson" / "artifacts" / "comparison").iterdir()]
    return cid


def view(root: Path, address: str) -> dict[str, Any]:
    from poisson_prove import core

    got = core.view(core.open_store(root), address).to_json()
    out = json.loads(got) if isinstance(got, (str, bytes)) else got
    assert isinstance(out, dict)
    return out


@pytest.fixture
def saved_two(tmp_path: Path) -> tuple[Path, str]:
    """Two conditions saved in one comparison: ``c`` at 50 against 10, inside the line, and ``d``
    at 30 against 30, outside it. ``d`` did not change, so the could-not-detect page has a row."""
    root = pair(tmp_path, {"c": arm(50, 2), "d": arm(30, 3)}, {"c": arm(10, 9), "d": arm(30, 3)})
    return root, saved(root, (FAILURE,))


TWO_LINE = line_text("cell c (50 against 10)", 1)


def test_lc21_a_saved_comparison_keeps_both_keys_and_the_line(saved_two: tuple[Path, str]) -> None:
    """LC.21: ``diff --save`` keeps ``holm_one_sided_note`` and ``n_approximate_level`` in
    ``comparison.json`` and the line among its detail lines."""
    root, cid = saved_two
    folder = root / ".poisson" / "artifacts" / "comparison" / cid
    document = held(strict((folder / "comparison.json").read_text(encoding="utf-8")))
    assert document.get(COUNT) == 1
    assert {name: cell[NOTE] for name, cell in by_name(document).items()} == {"c": WORD, "d": None}
    descriptor = json.loads((folder / "artifact.json").read_text(encoding="utf-8"))
    detail = [words for label, words in descriptor["summary"]["detail"] if label == LABEL]
    assert detail == [TWO_LINE], detail


def test_lc21_the_dashboards_views_show_the_line_where_it_belongs(saved_two: tuple[Path, str]) -> None:
    """LC.21, the views behind the dashboard's pages: the comparison's view has the line among its
    facts; the view of the condition inside the line has it among its rules; the view of the
    condition outside the line does not; the could-not-detect view has it among its facts."""
    root, cid = saved_two
    comparison = view(root, f"comparisons/{cid}.html")
    assert [f["text"] for f in comparison["facts"] if f["label"] == LABEL] == [TWO_LINE]
    inside_view = view(root, f"comparisons/{cid}/{lc.hash_of('c')}.html")
    outside_view = view(root, f"comparisons/{cid}/{lc.hash_of('d')}.html")
    assert inside_view["condition"] == {"cell": "c"} and outside_view["condition"] == {"cell": "d"}
    assert inside_view["rules"].count(TWO_LINE) == 1, inside_view["rules"]
    assert not [rule for rule in outside_view["rules"] if "approximate in" in rule], outside_view["rules"]
    # The page of the condition outside the line still has the rules every condition page has.
    assert any("cause-specific hazard" in rule for rule in outside_view["rules"])
    could_not = view(root, f"comparisons/{cid}/could-not-detect.html")
    assert [f["text"] for f in could_not["facts"] if f["label"] == LABEL] == [TWO_LINE]


def test_lc21_the_dashboards_pages_show_the_line_where_it_belongs(saved_two: tuple[Path, str]) -> None:
    """LC.21, the pages ``ui`` writes: the comparison page, the page of the condition inside the
    line and the could-not-detect page hold the line's text; the page of the condition outside the
    line does not."""
    root, cid = saved_two
    assert prove(root, "ui").code == 0
    pages = root / ".poisson" / "ui" / "comparisons"

    def shown(path: Path) -> bool:
        return TWO_LINE in squashed(path.read_text(encoding="utf-8"))

    assert shown(pages / f"{cid}.html"), "the comparison page lacks the line"
    assert shown(pages / cid / f"{lc.hash_of('c')}.html"), "the page of the condition inside the line lacks the line"
    assert shown(pages / cid / "could-not-detect.html"), "the could-not-detect page lacks the line"
    assert "approximate in" not in squashed((pages / cid / f"{lc.hash_of('d')}.html").read_text(encoding="utf-8"))


def test_lc21_a_saved_comparison_outside_the_line_shows_the_label_on_no_page(tmp_path: Path) -> None:
    """LC.21: a log-rank comparison with no condition inside the line. Its saved detail has no
    ``log-rank level`` line, and neither the comparison's view, a condition's nor the
    could-not-detect view has the label or the line; the pages ``ui`` writes do not either."""
    root = pair(tmp_path, {"c": arm(30, 3), "d": arm(30, 3)}, {"c": arm(30, 14), "d": arm(30, 3)})
    cid = saved(root, (FAILURE,))
    folder = root / ".poisson" / "artifacts" / "comparison" / cid
    document = held(strict((folder / "comparison.json").read_text(encoding="utf-8")))
    assert document.get(COUNT) == 0
    addresses = [f"comparisons/{cid}.html", f"comparisons/{cid}/{lc.hash_of('c')}.html", f"comparisons/{cid}/{lc.hash_of('d')}.html",
                 f"comparisons/{cid}/could-not-detect.html"]
    for address in addresses:
        text = json.dumps(view(root, address))
        assert LABEL not in text and "approximate in" not in text, address
    assert prove(root, "ui").code == 0
    for address in addresses:
        text = squashed((root / ".poisson" / "ui" / address).read_text(encoding="utf-8"))
        assert LABEL not in text and "approximate in" not in text, address


@pytest.mark.parametrize("carries", [True, False])
def test_lc21_the_terminal_apps_comparison_screen_shows_the_line(carries: bool, tmp_path: Path) -> None:
    """LC.21 in the terminal app: the comparison screen of a saved comparison lists the verdict
    block's detail lines, so it has one ``log-rank level`` line, naming the condition with its
    sizes, for a comparison inside the line and none for one outside it."""
    from pf6_support import drive, joined_lines, says
    from test_pf6_app import reach

    folder = tmp_path / "app"
    folder.mkdir()
    b = {"c": arm(10, 9), "d": arm(30, 3)} if carries else {"c": arm(50, 9), "d": arm(30, 3)}
    root = write_pair(folder / "prove-runs", {"c": arm(50, 2), "d": arm(30, 3)}, b)
    saved(root, (FAILURE,))

    async def scenario(s: Any) -> str:
        await reach(s, "comparison", saved=True)
        return str(await s.read_through())

    _, text = drive(scenario, cwd=folder, size=(120, 40))
    lines = [line for line in joined_lines(text) if re.match(rf"^  {re.escape(LABEL)}\s{{2,}}\S", line)]
    assert any(re.match(r"^  test\s{2,}\S", line) for line in joined_lines(text)), text[:800]
    if carries:
        # The text is every screenful read through, so a line near the top is read more than once.
        assert len(set(lines)) == 1, (lines, text[:1500])
        assert says(lines[0], "approximate in 1 condition") and says(lines[0], "cell c (50 against 10)"), lines[0]
        assert says(lines[0], "nothing printed here is changed by it"), lines[0]
    else:
        assert lines == [] and not says(text, LABEL)


# ---------- LC.22: the promise page's table ----------


def test_lc22_the_promise_page_names_both_keys_and_holds_both_commands_to_them(three: Path) -> None:
    """LC.22: the ``poisson-prove.diff/1`` table of ``docs/stability.md`` has a row for the cell's
    ``holm_one_sided_note`` (a string or null, always there) and one for ``n_approximate_level`` (a
    whole number, always there). The rows are read as the contract tests read the page, and both
    ``diff --json`` and ``check --json`` are held to them: a document without either key, or with
    one of another type, is found by its name."""
    import test_lr_m1_contract as contract

    for schema, document in ((contract.DIFF, diff_doc(three, events=BOTH)), (contract.CHECK, check_doc(three, events=BOTH))):
        rows = contract.page_rows(schema)
        mine = {contract.shown(path): row for path, row in rows.items() if path[-1] in (NOTE, COUNT)}
        assert sorted(mine) == [f"by_event.<event>.cells[].{NOTE}", COUNT], sorted(mine)
        assert all(when.name == "always" for _, when in mine.values()), mine
        assert contract.problems(document, rows) == []

        def changed(change: Any, document: dict[str, Any] = document, rows: Any = rows) -> list[str]:
            copy = json.loads(json.dumps(document))
            change(copy, copy["by_event"][EVENT]["cells"][0])
            return [line for line in contract.problems(copy, rows) if NOTE in line or COUNT in line]

        assert changed(lambda d, cell: cell.pop(NOTE)) != []
        assert changed(lambda d, cell: cell.update({NOTE: 1})) != []
        assert changed(lambda d, cell: d.pop(COUNT)) != []
        assert changed(lambda d, cell: d.update({COUNT: "2"})) != []
        assert changed(lambda d, cell: d.update({COUNT: None})) != []
        assert changed(lambda d, cell: cell.update({NOTE: "another caveat"})) == []


# ---------- LC.23: the pages' words ----------

PAGES = json.loads((FIXTURES / "pages.json").read_text(encoding="utf-8"))


def joined(text: str) -> str:
    """A page's text with its lines joined and every run of whitespace one space."""
    return " ".join(text.split())


def holds(text: str, words: str) -> bool:
    """Whether ``text`` holds ``words`` word for word once both are joined, ``from N`` in ``words``
    standing for ``from`` and a release's version."""
    pattern = re.escape(joined(words)).replace(re.escape("from N"), r"from \d+\.\d+\.\d+")
    return re.search(pattern, joined(text)) is not None


def page(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def paragraphs(text: str) -> list[str]:
    return [joined(part) for part in re.split(r"\n\s*\n", text) if part.strip()]


def bullets(text: str) -> list[str]:
    """Each top-level list item of a page, its wrapped lines joined."""
    items: list[list[str]] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("- "):
            current = [line]
            items.append(current)
        elif current is not None and line.startswith("  ") and line.strip():
            current.append(line)
        else:
            current = None
    return [joined(" ".join(item)) for item in items]


def table_rows(text: str) -> list[list[str]]:
    return [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]


def test_lc23_the_statistics_page_holds_the_clause_and_the_paragraph() -> None:
    """LC.23: ``what-the-statistics-claim.md``. The verdict paragraph holds the added clause and
    still holds its sentence on Fisher's half; the paragraph after it is the new one, word for
    word, and the one after that opens "An interval on the change"."""
    want = PAGES["docs/concepts/what-the-statistics-claim.md"]
    parts = paragraphs(page("docs/concepts/what-the-statistics-claim.md"))
    at = next(i for i, part in enumerate(parts) if part.startswith("**The verdict word**"))
    assert holds(parts[at], want["clause"]), "the verdict paragraph lacks the clause"
    assert want["kept"] in parts[at]
    assert parts[at + 1] == joined(want["paragraph"]), "the paragraph after the verdict's is not the caveat's"
    assert parts[at + 2].startswith("**An interval on the change**")


def test_lc23_the_check_page_holds_the_bullet() -> None:
    """LC.23: ``check.md`` holds the bullet word for word, directly after the bullet on
    ``--method`` and ``--q``."""
    want = PAGES["docs/commands/check.md"]
    items = bullets(page("docs/commands/check.md"))
    at = next(i for i, item in enumerate(items) if item.startswith("- `--method` and `--q Q` are"))
    assert items[at + 1] == joined(want["bullet"]), items[at + 1][:200]


def test_lc23_the_promise_page_holds_the_two_rows_and_the_sentence() -> None:
    """LC.23: ``stability.md``. The ``diff/1`` table has the cell's row directly after
    ``holm_one_sided_direction``'s and the comparison's directly after ``n_tests``'s, each with its
    key, type and presence word for word; the note under the table holds the sentence on the
    note's words."""
    want = PAGES["docs/stability.md"]
    text = page("docs/stability.md")
    under = text.split("### `poisson-prove.diff/1`", 1)[1].split("\n### ", 1)[0]
    rows = table_rows(under)
    keys = [row[0] for row in rows]
    for name, before in (("cell_row", "cell `holm_one_sided_direction`"), ("comparison_row", "`n_tests`")):
        key, kind, present = want[name]
        assert key in keys, f"the table has no row for {key}"
        row = rows[keys.index(key)]
        assert keys[keys.index(key) - 1] == before, keys[keys.index(key) - 1]
        assert row[1] == kind, row[1]
        assert re.fullmatch(re.escape(present).replace(re.escape("from N"), r"from \d+\.\d+\.\d+"), row[2]), row[2]
    note = next(part for part in paragraphs(under) if part.startswith("The note words are an open list"))
    assert holds(note, want["sentence"]), note


def test_lc23_the_artifact_page_holds_both_keys_words() -> None:
    """LC.23: ``artifact-format.md``. The cell table's row of the keys the verdict reads names
    ``holm_one_sided_note`` and holds its words; a row of the comparison's table names
    ``n_approximate_level`` and holds its words."""
    want = PAGES["docs/artifact-format.md"]
    rows = table_rows(page("docs/artifact-format.md"))
    cell = [row for row in rows if "`holm_one_sided_direction`" in row[0]]
    assert len(cell) == 1 and f"`{NOTE}`" in cell[0][0], [row[0] for row in cell]
    assert holds(cell[0][1], want["cell_words"]), cell[0][1][-300:]
    comparison = [row for row in rows if f"`{COUNT}`" in row[0]]
    assert len(comparison) == 1, f"no row of a table names {COUNT}"
    assert holds(comparison[0][1], want["comparison_words"]), comparison[0][1]


def test_lc23_the_diff_page_holds_the_sentence() -> None:
    """LC.23: ``diff.md``'s ``--method`` bullet holds the sentence that points to the statistics
    page."""
    want = PAGES["docs/commands/diff.md"]
    items = bullets(page("docs/commands/diff.md"))
    (item,) = [item for item in items if item.startswith("- `--method` is the test each condition gets")]
    assert holds(item, want["sentence"]), item[-300:]


def test_lc23_the_reading_of_a_page_finds_a_changed_word() -> None:
    """LC.23's reading: lines are joined and whitespace is one space; ``from N`` matches a
    version and nothing else; one changed word is found."""
    words = "a caveat on that level, from N: `approximate level`"
    assert holds("| a caveat on that\n  level,   from 0.8.0: `approximate level` |", words)
    assert not holds("a caveat on that level, from N: `approximate level`", words)
    assert not holds("a caveat on the level, from 0.8.0: `approximate level`", words)
    assert bullets("- one\n  two\n- three\n\ntext\n- four\n") == ["- one two", "- three", "- four"]
