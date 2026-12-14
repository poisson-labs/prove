"""The lab release, module M3: the listed pairs agree with the paired test. The frozen tests for
invariant V4 (Lab Release Spec section 5.3; LR-31 as ruled 2026-11-28), in the math suite. The
block's presence, items and counts (V1 to V3, V5 to V8) are in ``test_lr_m3_comparison.py``.

What V4 says, in one line: under the paired test, for every condition and event, the cell's
``n01`` is the number of that condition's listed conversations the test matched in which side
``a`` did not end in the event by the horizon and side ``b`` did, and ``n10`` the reverse.

**How the paired test matches rows, measured before anything was pinned** (``diff.py`` at main
fa81354: ``multi_diff``, ``_truncate_raw``, ``_indicator_frame``, ``_discordant``,
``_Arms.pairs``; the same read M2 made at 3776e8f, and unchanged since).

- A conversation with no stored outcome is in neither arm: it is dropped before anything is
  matched. A condition is compared when both runs hold a conversation of it with an outcome.
- The common horizon is the smaller of the two runs' own (each the largest horizon among its
  conversations with an outcome), and is the document's top-level ``horizon``.
- A conversation whose ``t`` is above that horizon stays in its arm and is matched, as one that
  ended in no event. From 0.7.2, when the two runs' horizons differ, so does one whose ``t`` is
  on that horizon: it reached the shorter horizon, and counts as still running there. The
  document then carries ``horizon_a`` and ``horizon_b``.
- A pair is one replicate index both runs hold, with an outcome on both sides, inside a
  compared condition. ``n10`` counts the pairs in which only ``a`` ended in the event, ``n01``
  those in which only ``b`` did, and ``pairs`` all of them.

**Reading, named here.**

- (a) *From the block alone.* The test's counts are worked out from ``conversations.pairs`` and
  the top-level ``horizon`` and nothing else: an item is matched when both sides are objects
  with an ``outcome`` that is not null; a side ended in the event by the horizon when its
  ``outcome`` is the event and its ``t`` is not above ``horizon`` or, in a document that carries
  ``horizon_a`` and ``horizon_b``, is below ``horizon``. So a reader holding only the
  document can recompute ``pairs``, ``n01`` and ``n10`` of every cell, which is what "it agrees
  with the test" promises. The cell's ``pairs`` is held to the matched items too.

**Suite.** The math suite: each test is marked ``math``. The property test draws its pairs of
runs with Hypothesis under the suite's own profile (derandomized), writes them through the
store's writer and runs ``diff --json --conversations --method mcnemar_bh`` on each.

**Invariant-to-test map**

| invariant | tests |
|---|---|
| V4 over generated pairs of runs | ``test_v4_over_generated_pairs_*`` |
| V4 on the quickstart's pair and on the world's | ``test_v4_on_the_quickstarts_pair_*``, ``test_v4_on_a_pair_*`` |
| V4's reading, held to a pair worked by hand | ``test_v4_a_pair_worked_by_hand_*`` |
"""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import lr_m3_support as m3
import test_lr_m1_contract as m1
from conftest import shared
from poisson_prove.store import Store, config_hash

pytestmark = pytest.mark.math

EVENTS = ("bad", "late")
BLOCK = "conversations"


def recounted(document: dict[str, Any]) -> dict[tuple[str, str], tuple[int, int, int]]:
    """Reading (a): ``(pairs, n01, n10)`` for each event and condition, from the block and the
    top-level ``horizon`` alone, with whether the document says the two runs' horizons differ."""
    horizon = document["horizon"]
    differ = "horizon_a" in document
    assert differ == ("horizon_b" in document)
    assert not differ or (document["horizon_a"] != document["horizon_b"] and horizon == min(document["horizon_a"], document["horizon_b"]))
    out: dict[tuple[str, str], list[int]] = {}

    def ended(side: dict[str, Any], event: str) -> bool:
        if side["outcome"] != event or side["t"] is None:
            return False
        return side["t"] < horizon if differ else side["t"] <= horizon

    for item in document[BLOCK]["pairs"]:
        a, b = item["a"], item["b"]
        if a is None or b is None or a["outcome"] is None or b["outcome"] is None:
            continue
        for event in document["events"]:
            cell = out.setdefault((event, item["config_hash"]), [0, 0, 0])
            cell[0] += 1
            cell[1] += (not ended(a, event)) and ended(b, event)
            cell[2] += ended(a, event) and (not ended(b, event))
    return {key: (cell[0], cell[1], cell[2]) for key, cell in out.items()}


def printed(document: dict[str, Any]) -> dict[tuple[str, str], tuple[int, int, int]]:
    """``(pairs, n01, n10)`` of every cell the paired test printed."""
    assert document["method"] == "mcnemar_bh", document["method"]
    return {
        (event, cell["config_hash"]): (cell["pairs"], cell["n01"], cell["n10"])
        for event in document["events"] for cell in document["by_event"][event]["cells"]
    }


def disagreements(document: dict[str, Any]) -> list[str]:
    theirs, mine = printed(document), recounted(document)
    assert theirs, "the comparison has no cell"
    return [f"{key}: the test {theirs.get(key)}, the list {mine.get(key)}" for key in sorted(set(theirs) | set(mine)) if theirs.get(key) != mine.get(key)]


# ---------- over generated pairs of runs ----------

CONDITIONS = [{"scenario": f"s{j}"} for j in range(4)]
#: How one conversation may end: an event, another outcome, or a rollout that raised (None).
ENDINGS = st.sampled_from(["bad", "bad", "late", "fine", "fine", None])
TIMES = st.sampled_from([1.0, 2.0, 5.0, 6.0, 7.0, 9.0, 10.0])
#: One conversation of one run: absent, or how it ended and when.
SIDE = st.one_of(st.none(), st.tuples(ENDINGS, TIMES))
#: A condition: which runs hold it (both, or one alone), and for each of up to eight replicates
#: the conversation in each run.
CONDITION = st.tuples(st.sampled_from(["both", "both", "both", "a", "b"]), st.lists(st.tuples(SIDE, SIDE), min_size=0, max_size=8))
DESIGN = st.tuples(st.lists(CONDITION, min_size=1, max_size=4), st.sampled_from([6.0, 10.0]), st.sampled_from([6.0, 10.0]))
Drawn = list[tuple[str, list[tuple[Any, Any]]]]


def rows_of(design: Drawn, side: int) -> list[m3.Row]:
    """One run's conversations. A condition both runs hold (the first always is one) has
    replicate 99 in both, ended well at once, so it has a matched pair: on main fa81354 the
    command fails outright (exit 3, a division by zero where the tree is grown) for a condition
    both runs hold with an outcome and no replicate in common, which is not M3's to pin."""
    rows: list[m3.Row] = []
    for j, (cfg, (where, condition)) in enumerate(zip(CONDITIONS, design, strict=False)):
        where = "both" if j == 0 else where
        if where not in ("both", "ab"[side]):
            continue
        if where == "both":
            rows.append((cfg, 99, "fine", 1.0))
        for k, sides in enumerate(condition):
            if sides[side] is not None:
                outcome, t = sides[side]
                rows.append((cfg, k, outcome, None if outcome is None else t))
    return rows


def compared_in_process(folder: Path, *argv: str) -> dict[str, Any]:
    """One command through the command line's own entry point, in this process: a property test
    cannot afford a process for each draw."""
    from poisson_prove.cli import main

    out, err = io.StringIO(), io.StringIO()
    before = os.getcwd()
    os.chdir(folder)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
    finally:
        os.chdir(before)
    assert code in (0, None), (code, err.getvalue()[-600:])
    return m1.strict(out.getvalue().encode("utf-8"))


@settings(max_examples=120)
@given(DESIGN)
def test_v4_over_generated_pairs_of_runs_each_cells_n01_and_n10_are_the_listed_pairs_counted(design: tuple[Drawn, float, float]) -> None:
    """V4, reading (a): pairs of runs on shared seeds with replicates and whole conditions
    missing from either, rollouts that raised on either side or both, two events and an outcome
    that is neither, and conversations that ended after the smaller of two horizons. For every
    condition and event the paired test printed, ``pairs``, ``n01`` and ``n10`` are the listed
    items counted, and no cell is printed that the list does not give."""
    conditions, horizon_a, horizon_b = design
    with tempfile.TemporaryDirectory(prefix="lr-m3-v4-") as folder:
        store = Store(Path(folder) / "runs")
        m3.write_run(store, 1, "before", rows_of(conditions, 0), horizon=horizon_a, failures=EVENTS)
        m3.write_run(store, 2, "after", rows_of(conditions, 1), horizon=horizon_b, failures=EVENTS)
        document = compared_in_process(Path(folder), "diff", "before", "after", "--method", "mcnemar_bh", "--json", "--conversations", "--store", "runs")
    assert document["horizon"] == min(horizon_a, horizon_b) and document["events"] == list(EVENTS)
    found = disagreements(document)
    assert not found, found


# ---------- on stored pairs ----------


def test_v4_on_the_quickstarts_pair_the_listed_pairs_give_every_cells_counts(tmp_path: Path) -> None:
    """V4 on the runs 0.5.0 stored: 1,746 pairs, nine conditions, two events."""
    work = m1.work_copy(tmp_path)
    ran = m1.prove(work, "diff", "--json", "--conversations", "--store", "quickstart-runs")
    assert ran.code == 0, ran.err[-600:]
    document = ran.doc
    assert not disagreements(document) and len(printed(document)) == 18
    assert sum(cell[1] + cell[2] for cell in printed(document).values()) > 100


def _world(folder: Path) -> dict[str, Any]:
    return m3.build_world(folder)


@pytest.mark.parametrize(("a", "b"), m3.PAIRS)
def test_v4_on_a_pair_of_the_world_the_listed_pairs_give_every_cells_counts(a: str, b: str, tmp_path_factory: pytest.TempPathFactory) -> None:
    """V4 on each pair of the world: a stopped run, rollouts that raised, a condition and
    replicates one run lacks."""
    world = shared(tmp_path_factory, "lr-m3-world", _world)
    code, document, err = world["kept"][m3.pair_name(a, b)]
    assert code == 0 and document is not None, err
    assert not disagreements(document)


# ---------- the reading, held to a pair worked by hand ----------

C0, C1 = {"scenario": "s0"}, {"scenario": "s1"}
HAND_A: list[m3.Row] = [
    (C0, 0, "bad", 2.0), (C0, 1, "fine", 2.0), (C0, 2, "bad", 9.0), (C0, 3, "late", 6.0), (C0, 4, None, None), (C0, 5, "bad", 1.0), (C0, 6, "fine", 1.0),
    (C1, 0, "fine", 1.0),
]
HAND_B: list[m3.Row] = [
    (C0, 0, "fine", 2.0), (C0, 1, "bad", 2.0), (C0, 2, "bad", 3.0), (C0, 3, "late", 7.0), (C0, 4, "bad", 1.0), (C0, 5, "bad", 9.0), (C0, 7, "bad", 1.0),
]


def test_v4_a_pair_worked_by_hand_gives_the_counts_the_rule_gives(tmp_path: Path) -> None:
    """The rule itself, in fixed numbers, at a common horizon of 6.0. Of ``s0``'s six listed
    pairs five are matched (replicate 4 errored in ``a``). For ``bad``: replicate 0 only ``a``;
    1 only ``b``; 2 only ``b``, since ``a`` ended in it at 9.0, after the horizon; 5 neither,
    since both ended in it and ``b`` at 9.0 does not count: so ``n01`` 2, ``n10`` 2 with
    replicate 5. For ``late``: replicate 3 ended in it at exactly the horizon in ``a`` and after
    it in ``b``; the two runs' horizons differ, so reaching the shorter one is not an ending by
    it, and neither side counts: ``n10`` 0. ``s1`` is in one run only and has no cell."""
    store = Store(tmp_path / "runs")
    m3.write_run(store, 1, "before", HAND_A, horizon=6.0, failures=EVENTS)
    m3.write_run(store, 2, "after", HAND_B, horizon=10.0, failures=EVENTS)
    ran = m1.prove(tmp_path, "diff", "before", "after", "--method", "mcnemar_bh", "--json", "--conversations", "--store", "runs")
    assert ran.code == 0, ran.err[-600:]
    document = ran.doc
    wanted = {("bad", config_hash(C0)): (5, 2, 2), ("late", config_hash(C0)): (5, 0, 0)}
    assert document["horizon"] == 6.0 and (document["horizon_a"], document["horizon_b"]) == (6.0, 10.0)
    assert printed(document) == wanted and recounted(document) == wanted
    assert document[BLOCK]["n_pairs"] == 6 and len(document[BLOCK]["pairs"]) == 9


def test_v4_the_recount_tells_a_wrong_count_from_a_right_one() -> None:
    """The helper is not blind: a document whose one cell says ``n01`` 1 where the list gives 0
    is reported, and the right one is not."""
    def document(n01: int) -> dict[str, Any]:
        cell = {"config_hash": "h", "pairs": 2, "n01": n01, "n10": 1}
        sides = itertools.cycle([{"outcome": "bad", "t": 1.0}, {"outcome": "fine", "t": 1.0}])
        pairs = [{"config_hash": "h", "replicate_index": k, "seed": k, "a": next(sides), "b": {"outcome": "fine", "t": 1.0}} for k in range(2)]
        return {"method": "mcnemar_bh", "horizon": 5.0, "events": ["bad"], "by_event": {"bad": {"cells": [cell]}}, BLOCK: {"pairs": pairs}}

    assert not disagreements(document(0)) and disagreements(document(1))
    assert json.dumps(recounted(document(0))[("bad", "h")]) == "[2, 0, 1]"
