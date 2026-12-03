"""The lab release, module M2: the baseline's figure is the comparison's number. The frozen tests
for invariant B4 (Lab Release Spec section 4.2 and 4.3; LR-26 as ruled 2026-11-28), in the math
suite. The block's presence, events and counts (B1 to B3, B5 to B7) are in
``test_lr_m2_facts.py``.

What B4 says, in one line: for a baseline and a sweep paired with it in which every conversation
of every condition matched and the comparison's family is the baseline's, each condition's
``mde_rise_verdict`` and ``mde_fall_verdict`` in ``diff --json`` equal the ``mde_rise`` and
``mde_fall`` of the baseline's block in ``runs --json``, and a null carries the same note.

**How the paired test matches rows, measured before anything was pinned** (``diff.py`` at main
3776e8f: ``multi_diff``, ``_Arms.pairs``, ``_limits_of``, ``_set_limits``).

- A row with no outcome is in neither arm. A pair is one replicate index both runs hold, with an
  outcome on both sides, inside a condition both runs hold.
- The paired limit of a row is ``paired_limits(events, pairs, level, power)``: the pairs, and
  the baseline's events among them. With every conversation matched the pairs are the baseline's
  ``n`` and the events its ``n_events``.
- The level of ``mde_rise_verdict`` and ``mde_fall_verdict`` is ``q`` over the comparison's
  rows: its conditions times its events.
- Under the paired test, where every conversation of a condition ended in one of two compared
  events, ``diff`` prints that row's ``mde_rise``, ``mde_fall`` and their two notes at twice the
  level, and names the other event in ``mde_moves_with``. The two ``_verdict`` figures stay at
  the verdict's level, and the comparison prints no note for them.

**Readings, named here.**

- (a) *The same note.* Where ``mde_moves_with`` is null the comparison's ``mde_rise_note`` and
  ``mde_fall_note`` are at the verdict's level, and the block's notes equal them. Where it names
  an event they are at another level, so only the figures are held equal there, and a null
  figure of the block has a note from the limits' own list.
- (b) *The grid* is a store written through the store's own writer: five sizes of condition
  (3, 8, 20, 60 and 194 conversations), one, four and nine conditions, and three kinds of
  declaration (one failure; a failure and a success that between them end every conversation;
  two failures and an outcome that is neither). Across a design's conditions the baseline's
  count of events runs from none to all.

**Suite.** The math suite: each test is marked ``math``.

**Invariant-to-test map**

| invariant | tests |
|---|---|
| B4 it is the comparison's number, on the quickstart's pair | ``test_b4_on_the_quickstarts_pair_*`` |
| B4 on a grid of counts | ``test_b4_on_a_grid_*`` |
| B4's two conditions, each where it fails | ``test_b4_a_pair_that_*`` |
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pytest

import lr_m2_support as m2
import test_lr_m1_contract as m1
from conftest import shared
from poisson_prove import _limits, compare
from poisson_prove.store import Store, config_hash
from poisson_prove.trace import Declaration

pytestmark = pytest.mark.math

SIZES = (3, 8, 20, 60, 194)
CONDITIONS = (1, 4, 9)
#: A kind of declaration: what is declared, the event each of A's counted conversations ends in,
#: and how the others end, in turn.
KINDS: dict[str, tuple[Declaration, str, tuple[str, ...]]] = {
    "one failure": (Declaration(failures=("bad",)), "bad", ("fine",)),
    "a failure and a success": (Declaration(failures=("bad",), successes=("good",)), "bad", ("good",)),
    "two failures": (Declaration(failures=("bad", "late")), "bad", ("fine", "late", "fine")),
}
GRID = list(itertools.product(SIZES, CONDITIONS, KINDS))


def design_name(size: int, conditions: int, kind: str) -> str:
    return f"{size} conversations, {conditions} conditions, {kind}"


def endings(size: int, count: int, event: str, others: tuple[str, ...], shift: int = 0) -> list[str]:
    """``count`` of ``size`` conversations ended in ``event``, the rest in ``others`` in turn; the
    ones that ended in the event start at replicate ``shift``."""
    rest = itertools.cycle(others)
    return [event if (k - shift) % size < count else next(rest) for k in range(size)]


def _grid_store(folder: Path) -> dict[str, Any]:
    """Every design of the grid as a baseline and the run paired with it, in one store; then what
    ``runs --json`` prints for it."""
    store = Store(folder / "runs")
    index = itertools.count()
    for size, conditions, kind in GRID:
        declared, event, others = KINDS[kind]
        name = design_name(size, conditions, kind)
        configs = [{"condition": f"c{j:02d}"} for j in range(conditions)]
        counts = [size // 3] if conditions == 1 else [round(j * size / (conditions - 1)) for j in range(conditions)]
        for side, shift in (("a", 0), ("b", 1)):
            ended = {config_hash(cfg): endings(size, count if side == "a" else (count + size // 2) % (size + 1), event, others, shift)
                     for cfg, count in zip(configs, counts, strict=True)}
            run_id, created_at = m2.stamp(next(index))
            m2.written_run(store, run_id, salt=name, created_at=created_at, configs=configs, endings=ended, declared=declared,
                           target_id=f"grid-{size}-{conditions}", name=f"{name}, {side}")
    # Moved by M2A-1 (2026-11-30 19:20) and M2B-1 (2026-12-02): the figure comes only with --baseline.
    ran = m1.prove(folder, "runs", "--json", "--baseline", "--store", "runs")
    assert ran.code == 0, ran.err
    return {"store": str(folder / "runs"), "runs": ran.doc["runs"]}


@pytest.fixture(scope="session")
def grid(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return dict(shared(tmp_path_factory, "lr-m2-grid", _grid_store))


def held_equal(block: dict[str, Any], compared: dict[str, Any]) -> list[str]:
    """Where a baseline's block is not the comparison's number, cell by cell. Reading (a)."""
    out: list[str] = []
    if block["family"] != compared["n_tests"]:
        out.append(f"family {block['family']}, n_tests {compared['n_tests']}")
    for event in compared["events"]:
        theirs = compared["by_event"][event]["cells"]
        mine = {cell["config_hash"]: cell for cell in block["by_event"][event]["cells"]}
        for cell in theirs:
            figure = mine[cell["config_hash"]]
            where = f"{event} {cell['config_hash']}"
            if (figure["n"], figure["n_events"]) != (cell["pairs"], cell["events_a"]):
                out.append(f"{where}: n {figure['n']}, {figure['n_events']} events; the comparison paired {cell['pairs']}, {cell['events_a']} events")
            for way in ("rise", "fall"):
                value, note = figure[f"mde_{way}"], figure[f"mde_{way}_note"]
                if value != cell[f"mde_{way}_verdict"]:
                    out.append(f"{where}: mde_{way} {value!r}, the comparison's {cell[f'mde_{way}_verdict']!r}")
                if cell["mde_moves_with"] is None and note != cell[f"mde_{way}_note"]:
                    out.append(f"{where}: mde_{way}_note {note!r}, the comparison's {cell[f'mde_{way}_note']!r}")
                if (value is None) != (note in _limits.NOTES) or (value is not None and note is not None):
                    out.append(f"{where}: mde_{way} {value!r} with the note {note!r}")
    return out


def test_b4_on_the_quickstarts_pair_the_baselines_figure_is_the_comparisons_limit_for_each_condition(tmp_path: Path) -> None:
    """B4 on the pair the quickstart's page sweeps, as 0.5.0 stored it: 1,746 conversations a run,
    every one matched, 18 rows. The baseline's 36 figures are the comparison's, and so are the
    notes."""
    work = m1.work_copy(tmp_path)
    # Moved by M2A-1 (2026-11-30 19:20) and M2B-1 (2026-12-02): the figure comes only with --baseline.
    listed, compared = (m1.prove(work, *argv, "--json", "--store", "quickstart-runs") for argv in (("runs", "--baseline"), ("diff", "previous", "latest")))
    assert listed.code == 0 and compared.code == 0, (listed.err, compared.err)
    (baseline,) = [entry for entry in listed.doc["runs"] if entry["number"] == 2]
    block = baseline["baseline"]
    assert compared.doc["method"] == "mcnemar_bh" and block["family"] == 18
    assert held_equal(block, compared.doc) == []
    figures = [cell[key] for panel in block["by_event"].values() for cell in panel["cells"] for key in ("mde_rise", "mde_fall")]
    assert len(figures) == 36 and sum(value is not None for value in figures) >= 18, figures


@pytest.mark.parametrize(("size", "conditions", "kind"), GRID, ids=[design_name(*design) for design in GRID])
def test_b4_on_a_grid_of_counts_each_figure_is_the_comparisons_limit_at_the_verdicts_level(size: int, conditions: int, kind: str, grid: dict[str, Any]) -> None:
    """B4, reading (b): for one design, the block ``runs --json`` printed for the baseline against
    the comparison of the pair: the same family, the same pairs and events, the same two figures
    for every condition and event, and the same note wherever the comparison prints one at the
    verdict's level."""
    name = design_name(size, conditions, kind)
    by_name = {entry["run_name"]: entry for entry in grid["runs"]}
    block = by_name[f"{name}, a"]["baseline"]
    result = compare.diff(grid["store"], f"{name}, a", f"{name}, b").to_json()
    assert result["method"] == "mcnemar_bh" and result["seed_identity_match"] is True, (result["method"], result["seed_identity_match"])
    assert block["family"] == conditions * len(block["events"]), block["family"]
    assert held_equal(block, result) == []


def test_b4_on_a_grid_the_designs_reach_every_kind_of_figure_and_note(grid: dict[str, Any]) -> None:
    """The grid is worth its name: over its baselines there are figures and each of the three
    notes a matched pair can carry, counts at none and at all, and rows the comparison reads at
    twice the level."""
    blocks = [entry["baseline"] for entry in grid["runs"] if entry["run_name"].endswith(", a")]
    assert len(blocks) == len(GRID)
    cells = [cell for block in blocks for panel in block["by_event"].values() for cell in panel["cells"]]
    notes = {cell[key] for cell in cells for key in ("mde_rise_note", "mde_fall_note")}
    assert notes == {None, _limits.NO_ROOM, _limits.NONE_DETECTABLE, _limits.CANNOT_BE_FLAGGED}, notes
    assert {0.0, 1.0} <= {cell["rate"] for cell in cells} and any(cell["mde_rise"] and cell["mde_fall"] for cell in cells)
    binary = compare.diff(grid["store"], *(f"{design_name(60, 4, 'a failure and a success')}, {side}" for side in "ab")).to_json()
    moved = [cell for panel in binary["by_event"].values() for cell in panel["cells"] if cell["mde_moves_with"] is not None]
    assert moved and any(cell["mde_rise"] != cell["mde_rise_verdict"] or cell["mde_fall"] != cell["mde_fall_verdict"] for cell in moved), len(moved)


@pytest.mark.parametrize(("second", "why"), [("fewer-replicates", "a replicate has no twin"), ("fewer-conditions", "the family is smaller")])
def test_b4_a_pair_that_does_not_match_every_conversation_or_has_another_family_is_not_held_to_the_figure(second: str, why: str, tmp_path: Path) -> None:
    """B4's two conditions, on 0.5.0's stored runs: against a second run that ran half the
    replicates, or two of the three scenarios, the comparison's limits are other numbers, and the
    test's own reading says so. The figure is exact for a paired sweep of the same size and no
    other."""
    work = m1.work_copy(tmp_path)
    # Moved by M2A-1 (2026-11-30 19:20) and M2B-1 (2026-12-02): the figure comes only with --baseline.
    listed, compared = (m1.prove(work, *argv, "--json", "--store", "words-runs") for argv in (("runs", "--baseline"), ("diff", "base", second)))
    assert listed.code == 0 and compared.code == 0, (listed.err, compared.err)
    (baseline,) = [entry for entry in listed.doc["runs"] if entry["run_name"] == "base"]
    assert held_equal(baseline["baseline"], compared.doc) != [], why
    (whole,) = [m1.prove(work, "diff", "base", "safer", "--json", "--store", "words-runs")]
    assert held_equal(baseline["baseline"], whole.doc) == []
