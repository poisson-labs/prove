"""The limit line of a ``--fix`` slice is computed over the conditions of the slice.

``serve --fix`` and ``report --fix`` show the conditions that hold a config key at one value. Under
each event they state the limit the conditions that did not move rest on: the least sensitive of
them and the largest change it could have hidden, or the first of them that has no limit at all.
That line is about the conditions shown. It was built from the whole comparison's least sensitive
condition and then printed for the slice, so when that condition was outside the slice the line
was wrong in one of three ways:

1. the condition outside the slice has no limit, and every condition of the slice has one: the
   line read "All 2 compared conditions moved significantly." under a slice where none moved;
2. the condition outside the slice has no limit, and a condition of the slice has a limit one way
   only: the line said that condition "has no limit";
3. the largest limit is outside the slice: the line gave that number to a condition of the slice.

The stores below are two runs with nothing different between them, four conditions over ``grp``
and ``cell``, each written as ``(runs, ended in fail)``. At 40 of 200 a condition has a limit both
ways (a rise of 0.153, a fall of 0.1185), and at 60 of 300 a smaller one; at 1 of 100 a rise has a
limit (0.1174) and no fall could be caught; at 1 of 3 no change could be flagged at all; at 10 of
30 the limit is 0.4452.
"""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import cli, plain
from poisson_prove.episode import Episode
from poisson_prove.store import Declaration, EpisodeRecord, RunManifest, Store

Cells = dict[tuple[str, str], tuple[int, int]]

BOTH_WAYS, SHARPER, ONE_WAY, NO_LIMIT, WIDE = (200, 40), (300, 60), (100, 1), (3, 1), (30, 10)
#: A condition with no limit outside the slice ``grp = g1``, whose conditions each have one.
OUTSIDE_NONE: Cells = {("g1", "c1"): BOTH_WAYS, ("g1", "c2"): SHARPER, ("g2", "c1"): NO_LIMIT, ("g2", "c2"): BOTH_WAYS}
#: The same, with a condition in the slice that has a limit for a rise and none for a fall.
OUTSIDE_NONE_ONE_WAY: Cells = {("g1", "c1"): BOTH_WAYS, ("g1", "c2"): ONE_WAY, ("g2", "c1"): NO_LIMIT, ("g2", "c2"): BOTH_WAYS}
#: Every condition has a limit and the largest is outside the slice.
OUTSIDE_LARGEST: Cells = {("g1", "c1"): BOTH_WAYS, ("g1", "c2"): ONE_WAY, ("g2", "c1"): WIDE, ("g2", "c2"): BOTH_WAYS}
#: The slice's least sensitive condition is the one with a limit one way only.
ONE_WAY_LEADS: Cells = {("g1", "c1"): ONE_WAY, ("g1", "c2"): (1000, 200), ("g2", "c1"): WIDE, ("g2", "c2"): BOTH_WAYS}

MOVED = "moved significantly"


def _write(store: Store, run_id: str, cells: Cells) -> None:
    store.create_run(RunManifest(
        run_id=run_id, target_id="agent", t_unit="steps", run_salt=f"salt-{run_id}",
        axis_types={"grp": "categorical", "cell": "categorical"}, backend="local", environment={},
        declared=Declaration(outcomes=(), failures=("fail",), successes=()),
    ))
    records = []
    for index, ((grp, cell), (n, failed)) in enumerate(cells.items()):
        for k in range(n):
            records.append(EpisodeRecord.from_episode(
                Episode(outcome="fail" if k < failed else "ok", t=1, horizon=10), run_id=run_id,
                config={"grp": grp, "cell": cell}, seed=1000 * index + k, replicate_index=k, wall_time=0.0,
            ))
    store.append(run_id, records)
    store.mark_complete(run_id)


def _cli(*argv: str) -> str:
    out, err = StringIO(), StringIO()
    code = cli.main(list(argv), stdout=out, stderr=err, stdin=StringIO())
    assert code == 0, err.getvalue()
    return out.getvalue()


class Pair:
    """Two stored runs, ``before`` and ``after``, and the two commands read over them."""

    def __init__(self, root: Path, before: Cells, after: Cells | None = None) -> None:
        self.root = root
        store = Store(root)
        _write(store, "before", before)
        _write(store, "after", before if after is None else after)

    def _argv(self, verb: str, grp: str | None) -> list[str]:
        argv = ["--store", str(self.root), verb, "before", "after", "--event", "fail", "--x", "cell", "--method", "fisher_bh"]
        return argv + (["--y", "grp"] if grp is None else ["--fix", f"grp={json.dumps(grp)}"])

    def serve(self, grp: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
        """The event's panel and its entry in the summary, as ``serve --json`` prints them."""
        doc = json.loads(_cli(*self._argv("serve", grp), "--json"))
        return doc["panels"][0], doc["summary"]["events"][0]

    def report(self, grp: str) -> str:
        """``report.md`` of the slice."""
        out = self.root / f"report-{grp}"
        _cli(*self._argv("report", grp), "--out", str(out))
        return (out / "report.md").read_text(encoding="utf-8")


def _first_line(text: str) -> str:
    """The first line of the honesty block in ``report.md``: the limit of the unchanged conditions."""
    found = [line for line in text.splitlines() if line.startswith(("Worst-powered unchanged", "Least sensitive unchanged", "All "))]
    assert len(found) == 1, found
    return found[0]


def _could_hide(cell: dict[str, Any]) -> float | None:
    """The largest change a condition that did not move could have hidden, under Fisher's test:
    its limit; with a limit one way only, the larger of it and the room of the other way; None
    with no limit either way."""
    rise, fall = cell["mde_rise"], cell["mde_fall"]
    if rise is None and fall is None:
        return None
    share = cell["events_a"] / cell["n_a"]
    ways = ((rise, cell["mde_rise_note"], 1.0 - share), (fall, cell["mde_fall_note"], share))
    return max(room if limit is None else limit for limit, note, room in ways if note != "no room")


@pytest.fixture
def outside_none(tmp_path: Path) -> Pair:
    return Pair(tmp_path, OUTSIDE_NONE)


def test_a_slice_whose_conditions_did_not_move_never_says_they_all_moved(outside_none: Pair) -> None:
    """Form 1: the only condition with no limit is outside the slice."""
    panel, entry = outside_none.serve("g1")
    assert panel["n_unchanged"] == panel["n_present"] == 2
    assert MOVED not in entry["limit"]["line"], entry["limit"]["line"]
    assert MOVED not in panel["honesty"], panel["honesty"]


def test_the_slice_states_its_own_largest_limit(outside_none: Pair) -> None:
    panel, entry = outside_none.serve("g1")
    limits = {cell["coords"]: _could_hide(cell) for cell in panel["cells"]}
    assert limits["cell=c1"] == pytest.approx(0.153) and limits["cell=c2"] < limits["cell=c1"]
    assert panel["mde_unchanged"] == {"value": pytest.approx(0.153), "text": "15", "where": "cell=c1"}
    assert entry["limit"] == {
        "label": None, "mde": "15", "where": "cell=c1",
        "line": "The least sensitive condition among those this run did not call a change (cell=c1, n = 200/200) would have caught a rise of 15pp or more at least 4 times in 5, and a smaller one less often.",
    }
    assert panel["honesty"].splitlines()[0] == (
        'Worst-powered unchanged cell (cell=c1, n=200/200) would detect a 15pp rise 4 times in 5, and a smaller one less often. "0 worse" does not count a rise it missed.'
    )


def test_report_fix_states_the_slices_own_largest_limit(outside_none: Pair) -> None:
    assert _first_line(outside_none.report("g1")) == (
        'Worst-powered unchanged cell (cell=c1, n=200/200) would detect a 0.153 rise 4 times in 5, and a smaller one less often. "0 worse" does not count a rise it missed.'
    )


def test_a_condition_with_a_limit_one_way_is_not_said_to_have_none(tmp_path: Path) -> None:
    """Form 2: no limit outside the slice, a limit one way only inside it."""
    pair = Pair(tmp_path, OUTSIDE_NONE_ONE_WAY)
    panel, entry = pair.serve("g1")
    one_way = next(cell for cell in panel["cells"] if cell["coords"] == "cell=c2")
    assert one_way["mde"] is None and one_way["mde_rise"] == pytest.approx(0.1174) and one_way["mde_fall"] is None
    for line in (entry["limit"]["line"], panel["honesty"], _first_line(pair.report("g1"))):
        assert "has no limit" not in line, line
    # At 1 of 100 the most the condition could have hidden is its rise's limit: the fall it cannot
    # catch has 0.01 of room. The slice's largest is the other condition's 0.153.
    assert _could_hide(one_way) == pytest.approx(0.1174)
    assert panel["mde_unchanged"] == {"value": pytest.approx(0.153), "text": "15", "where": "cell=c1"}
    assert entry["limit"]["label"] is None and entry["limit"]["mde"] == "15" and entry["limit"]["where"] == "cell=c1"


def test_a_limit_outside_the_slice_is_not_given_to_a_condition_of_the_slice(tmp_path: Path) -> None:
    """Form 3: the largest limit, 0.4452, is the limit of a condition the slice does not show."""
    pair = Pair(tmp_path, OUTSIDE_LARGEST)
    whole, _ = pair.serve(None)
    assert whole["mde_unchanged"] == {"value": pytest.approx(0.4452), "text": "45", "where": "cell=c1, grp=g2"}
    panel, entry = pair.serve("g1")
    assert panel["mde_unchanged"] == {"value": pytest.approx(0.153), "text": "15", "where": "cell=c1"}
    assert entry["limit"]["mde"] == "15" and entry["limit"]["label"] is None
    assert "45pp" not in entry["limit"]["line"], entry["limit"]["line"]
    assert "45pp" not in panel["honesty"].splitlines()[0], panel["honesty"]
    assert "0.445" not in _first_line(pair.report("g1"))


def test_a_one_way_condition_that_is_the_slices_least_sensitive_is_named_with_its_own_limit(tmp_path: Path) -> None:
    pair = Pair(tmp_path, ONE_WAY_LEADS)
    panel, entry = pair.serve("g1")
    hidden = {cell["coords"]: _could_hide(cell) for cell in panel["cells"]}
    assert hidden["cell=c1"] == pytest.approx(0.1174) and hidden["cell=c2"] < hidden["cell=c1"]
    assert panel["mde_unchanged"] == {"value": pytest.approx(0.1174), "text": "12", "where": "cell=c1"}
    assert entry["limit"]["line"] == (
        "The least sensitive condition among those this run did not call a change (cell=c1, n = 100/100) would have caught a rise of 12pp or more at least 4 times in 5, and a smaller one less often."
    )


def test_a_condition_with_no_limit_inside_the_slice_is_still_named(outside_none: Pair) -> None:
    panel, entry = outside_none.serve("g2")
    assert panel["mde_unchanged"] == {"value": None, "text": None, "where": "cell=c1"}
    assert entry["limit"] == {
        "label": "too small to tell", "mde": None, "where": "cell=c1",
        "line": "The least sensitive condition among those this run did not call a change (cell=c1, n = 3/3) has no limit: cannot be flagged.",
    }
    assert panel["honesty"].splitlines()[0] == "Least sensitive unchanged condition (cell=c1, n=3/3) has no limit: cannot be flagged."


def test_a_slice_whose_every_condition_moved_counts_the_slices_conditions(tmp_path: Path) -> None:
    """ "All moved" is said of the slice, with the slice's count, when no condition of it is
    unchanged, whatever the conditions outside it did."""
    before: Cells = {("g1", "c1"): (200, 0), ("g1", "c2"): (200, 0), ("g2", "c1"): BOTH_WAYS, ("g2", "c2"): BOTH_WAYS}
    after: Cells = {("g1", "c1"): (200, 120), ("g1", "c2"): (200, 120), ("g2", "c1"): BOTH_WAYS, ("g2", "c2"): BOTH_WAYS}
    pair = Pair(tmp_path, before, after)
    panel, entry = pair.serve("g1")
    assert panel["n_unchanged"] == 0 and panel["n_present"] == 2
    assert panel["mde_unchanged"] == {"value": None, "text": None, "where": None}
    assert entry["limit"] == {"label": None, "mde": None, "where": None, "line": "All 2 compared conditions moved significantly."}
    assert panel["honesty"].splitlines()[0] == "All 2 compared conditions moved significantly."
    other, other_entry = pair.serve("g2")
    assert other["n_unchanged"] == 2 and MOVED not in other_entry["limit"]["line"] and MOVED not in other["honesty"]


def test_the_whole_comparison_reads_as_before(tmp_path: Path) -> None:
    """Without ``--fix`` every condition is shown and the line is the comparison's own."""
    pair = Pair(tmp_path, OUTSIDE_NONE)
    panel, entry = pair.serve(None)
    assert panel["mde_unchanged"] == {"value": None, "text": None, "where": "cell=c1, grp=g2"}
    assert entry["limit"]["label"] == "too small to tell"
    assert entry["limit"]["line"].endswith("(cell=c1, grp=g2, n = 3/3) has no limit: cannot be flagged.")


def test_the_summary_never_says_all_moved_of_a_view_with_an_unchanged_condition() -> None:
    """The sentence is held to the view's own count: a panel that counts unchanged conditions and
    carries no limit for them gets a line that says so."""
    panel = {
        "event": "fail", "kind": None, "n_present": 2, "n_unchanged": 2, "n_higher": 0, "n_lower": 0,
        "cells": [], "threshold": 0.5, "mde_unchanged": {"value": None, "text": None, "where": None},
    }
    limit = plain._limit(panel, 0)
    assert MOVED not in limit["line"], limit["line"]
    assert limit["line"] == "2 of 2 compared conditions were not flagged, and this view holds no limit for them."
    assert limit["label"] is None and limit["mde"] is None and limit["where"] is None
    assert plain._limit({**panel, "n_unchanged": 0}, 0)["line"] == "All 2 compared conditions moved significantly."


# ---------- the second line of the block: the least sensitive condition of all ----------


def _overall(honesty: str) -> str:
    found = [line for line in honesty.splitlines() if line.startswith("Worst-powered cell overall")]
    assert len(found) == 1, honesty
    return found[0]


def test_the_least_sensitive_condition_overall_is_one_of_the_slice(tmp_path: Path) -> None:
    """The largest limit of all, 0.4452, is outside the slice: the slice's own is 0.153."""
    pair = Pair(tmp_path, OUTSIDE_LARGEST)
    whole, _ = pair.serve(None)
    assert _overall(whole["honesty"]) == "Worst-powered cell overall: 45pp (cell=c1, grp=g2)."
    panel, _ = pair.serve("g1")
    assert _overall(panel["honesty"]) == "Worst-powered cell overall: 15pp (cell=c1)."
    assert _overall(pair.report("g1")) == "Worst-powered cell overall: 0.153 (cell=c1)."
    other, _ = pair.serve("g2")
    assert _overall(other["honesty"]) == "Worst-powered cell overall: 45pp (cell=c1)."


def test_a_slice_with_no_limit_at_all_is_not_given_one_from_outside(tmp_path: Path) -> None:
    cells: Cells = {("g1", "c1"): NO_LIMIT, ("g1", "c2"): NO_LIMIT, ("g2", "c1"): BOTH_WAYS, ("g2", "c2"): BOTH_WAYS}
    pair = Pair(tmp_path, cells)
    panel, _ = pair.serve("g1")
    assert all(cell["mde"] is None for cell in panel["cells"])
    assert _overall(panel["honesty"]) == "Worst-powered cell overall: no condition has a limit (each row says why)."
    assert _overall(pair.report("g1")) == "Worst-powered cell overall: no condition has a limit (each row says why)."


def test_a_moved_condition_counts_towards_the_slices_least_sensitive_overall(tmp_path: Path) -> None:
    """The second line is over every condition shown, moved or not, as ``max_mde`` is."""
    before: Cells = {("g1", "c1"): (40, 0), ("g1", "c2"): SHARPER, ("g2", "c1"): WIDE, ("g2", "c2"): BOTH_WAYS}
    after: Cells = {("g1", "c1"): (40, 36), ("g1", "c2"): SHARPER, ("g2", "c1"): WIDE, ("g2", "c2"): BOTH_WAYS}
    panel, _ = Pair(tmp_path, before, after).serve("g1")
    by_coords = {cell["coords"]: cell for cell in panel["cells"]}
    assert by_coords["cell=c1"]["verdict"] == "worse" and by_coords["cell=c2"]["verdict"] == "unchanged"
    assert by_coords["cell=c1"]["mde"] > by_coords["cell=c2"]["mde"]
    assert panel["mde_unchanged"]["where"] == "cell=c2"
    assert _overall(panel["honesty"]) == f"Worst-powered cell overall: {by_coords['cell=c1']['text']['mde']}pp (cell=c1)."


# ---------- the summary's line names the way its number is about ----------

#: At 160 of 200 the larger limit is the fall's: a rise of 0.1185, a fall of 0.153.
HIGH, HIGH_SHARPER = (200, 160), (300, 240)


def test_the_summary_says_a_fall_when_the_number_is_the_falls_limit(tmp_path: Path) -> None:
    cells: Cells = {("g1", "c1"): HIGH, ("g1", "c2"): HIGH_SHARPER, ("g2", "c1"): SHARPER, ("g2", "c2"): SHARPER}
    pair = Pair(tmp_path, cells)
    for grp, where, n in ((None, "cell=c1, grp=g1", "200/200"), ("g1", "cell=c1", "200/200")):
        panel, entry = pair.serve(grp)
        cell = next(c for c in panel["cells"] if c["coords"] == where)
        assert cell["mde_fall"] == pytest.approx(0.153) and cell["mde_rise"] == pytest.approx(0.1185)
        assert panel["mde_unchanged"] == {"value": pytest.approx(0.153), "text": "15", "where": where}
        assert entry["limit"]["line"] == (
            f"The least sensitive condition among those this run did not call a change ({where}, n = {n}) would have caught a fall of 15pp or more at least 4 times in 5, and a smaller one less often."
        )
        # The honesty block says the same way.
        assert f"({where}, n={n}) would detect a 15pp fall 4 times in 5, and a smaller one less often." in panel["honesty"]


def test_the_summary_says_a_rise_when_the_number_is_the_rises_limit(tmp_path: Path) -> None:
    cells: Cells = {("g1", "c1"): BOTH_WAYS, ("g1", "c2"): SHARPER, ("g2", "c1"): SHARPER, ("g2", "c2"): SHARPER}
    _, entry = Pair(tmp_path, cells).serve(None)
    assert entry["limit"]["line"].endswith("(cell=c1, grp=g1, n = 200/200) would have caught a rise of 15pp or more at least 4 times in 5, and a smaller one less often.")


def test_a_condition_with_no_room_to_rise_is_said_to_see_a_fall() -> None:
    """Every run of A had the event: the one limit is the fall's, and the line says so."""
    cell = {
        "coords": "cell=c1", "n_a": 50, "n_b": 50, "mde": 0.2, "mde_rise": None, "mde_fall": 0.2,
        "mde_note": None, "mde_rise_note": "no room", "mde_fall_note": None,
    }
    panel = {
        "event": "fail", "kind": None, "n_present": 1, "n_unchanged": 1, "cells": [cell], "threshold": 0.5,
        "mde_unchanged": {"value": 0.2, "text": "20", "where": "cell=c1"},
    }
    assert plain._limit(panel, 0)["line"].endswith("(cell=c1, n = 50/50) would have caught a fall of 20pp or more at least 4 times in 5, and a smaller one less often.")
    equal = {**cell, "mde_rise": 0.2, "mde_rise_note": None}
    assert plain._limit({**panel, "cells": [equal]}, 0)["line"].endswith("would have caught a rise of 20pp or more at least 4 times in 5, and a smaller one less often.")
