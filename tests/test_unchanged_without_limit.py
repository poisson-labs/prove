"""``max_mde_unchanged`` when a condition that did not move has no detection limit.

``max_mde_unchanged`` is the largest limit over the conditions that did not move: a reader takes it
as "no unchanged condition could have hidden a change larger than this". A condition with no limit
at all (``cannot be flagged``, ``none detectable``, ``no matched pairs``) could have hidden a change
of any size, so it is above every number: when one is among the unchanged conditions the key is
null, ``max_mde_unchanged_cell`` names the first such condition, and ``n_unchanged_without_limit``
counts them, which also tells that null apart from the null of a comparison where every condition
moved.

"No limit" is no limit in either direction. A condition can have a limit one way and none the
other: at 1 failure in 100 a rise has a limit, and no fall could be caught, since the rate can
only fall by 0.01. Its one ``mde`` is null, but it could not have hidden a change of any size: the
most it could have hidden is the larger of its limit and the room of the direction it cannot
catch. It enters ``max_mde_unchanged`` with that number and is not counted as without a limit.

The worked case: two conditions, neither moved. ``large`` has 200 runs a side with 40 failures in
each; ``small`` has 3 runs a side with 1 failure in each, too few for any change in it to be
flagged.
"""

from __future__ import annotations

import warnings

import pandas as pd

from poisson_prove.diff import MultiDiffResult, multi_diff
from poisson_prove.sampler import config_hash
from poisson_prove.store import RunManifest

HORIZON = 10.0


def _run(run_id: str, cells: dict[str, tuple[int, int]]) -> pd.DataFrame:
    """A run's frame: for each condition, ``(runs, ended in failed)``."""
    records = []
    for label, (n, failed) in cells.items():
        config = {"cell": label}
        for i in range(n):
            records.append(
                {
                    "run_id": run_id, "config_hash": config_hash(config), "config": config,
                    "seed": 1000 + i, "replicate_index": i,
                    "outcome": "failed" if i < failed else "completed", "t": HORIZON,
                    "horizon": HORIZON, "confidence": None, "meta": {}, "error": None,
                    "wall_time": 0.0, "backend_meta": {},
                }
            )
    return pd.DataFrame.from_records(records)


def _manifest(run_id: str) -> RunManifest:
    return RunManifest(
        run_id=run_id, target_id="agent", t_unit="steps", run_salt=f"salt-{run_id}",
        axis_types={"cell": "categorical"}, backend="local", environment={},
    )


def _compare(before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]) -> MultiDiffResult:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return multi_diff(
            _run("a", before), _run("b", after), events=["failed"], method="fisher_bh",
            manifest_a=_manifest("a"), manifest_b=_manifest("b"), kinds={"failed": "failure"},
        )


QUIET = {"large": (200, 40), "small": (3, 1)}


def test_the_worked_case_has_one_unchanged_condition_with_a_limit_and_one_without() -> None:
    records = {r["config"]["cell"]: r for r in _compare(QUIET, QUIET).by_event["failed"].records()}
    assert records["large"]["verdict"] == records["small"]["verdict"] == "unchanged"
    assert records["large"]["mde"] is not None and 0.0 < records["large"]["mde"] < 1.0
    assert records["small"]["mde"] is None and records["small"]["mde_note"] == "cannot be flagged"


def test_an_unchanged_condition_with_no_limit_makes_the_key_null() -> None:
    panel = _compare(QUIET, QUIET).to_json()["by_event"]["failed"]
    assert panel["n_unchanged"] == 2
    assert panel["max_mde_unchanged"] is None, panel["max_mde_unchanged"]


def test_the_cell_key_names_the_first_unchanged_condition_with_no_limit() -> None:
    panel = _compare(QUIET, QUIET).to_json()["by_event"]["failed"]
    assert panel["max_mde_unchanged_cell"] == config_hash({"cell": "small"})


def test_the_count_of_unchanged_conditions_with_no_limit_is_in_the_document() -> None:
    panel = _compare(QUIET, QUIET).to_json()["by_event"]["failed"]
    assert panel["n_unchanged_without_limit"] == 1


def test_when_every_unchanged_condition_has_a_limit_the_key_is_the_largest_as_before() -> None:
    cells = {"large": (200, 40), "larger": (300, 60)}
    multi = _compare(cells, cells)
    panel = multi.to_json()["by_event"]["failed"]
    limits = [r["mde"] for r in multi.by_event["failed"].records()]
    assert all(limit is not None for limit in limits)
    assert panel["max_mde_unchanged"] == max(limits)
    assert panel["n_unchanged_without_limit"] == 0


def test_a_condition_that_moved_and_has_no_limit_does_not_make_the_key_null() -> None:
    """Only the conditions that did not move are read: a moved one is not among them."""
    before = {"large": (200, 40), "moved": (200, 0)}
    after = {"large": (200, 40), "moved": (200, 120)}
    multi = _compare(before, after)
    records = {r["config"]["cell"]: r for r in multi.by_event["failed"].records()}
    assert records["moved"]["verdict"] != "unchanged"
    panel = multi.to_json()["by_event"]["failed"]
    assert panel["max_mde_unchanged"] == records["large"]["mde"]
    assert panel["n_unchanged_without_limit"] == 0


def test_when_every_condition_moved_the_key_is_null_and_the_count_is_0() -> None:
    multi = _compare({"moved": (200, 0)}, {"moved": (200, 120)})
    panel = multi.to_json()["by_event"]["failed"]
    assert panel["n_unchanged"] == 0
    assert panel["max_mde_unchanged"] is None and panel["max_mde_unchanged_cell"] is None
    assert panel["n_unchanged_without_limit"] == 0


def test_a_result_read_by_its_counts_alone_says_too_small_to_tell() -> None:
    """A result with no word of its own decides it from its counts and this key: with an
    unchanged condition that has no limit it cannot say every condition could have told."""
    from dataclasses import replace

    multi = replace(_compare(QUIET, QUIET), word=None)
    assert multi.comparison_verdict() == "too small to tell"


# ---------- a limit one way and none the other ----------

RARE = (100, 1)


def test_a_condition_with_a_limit_one_way_has_a_null_mde_and_a_rise_limit() -> None:
    cells = {"large": (200, 40), "rare": RARE}
    records = {r["config"]["cell"]: r for r in _compare(cells, cells).by_event["failed"].records()}
    rare = records["rare"]
    assert rare["verdict"] == "unchanged" and rare["mde"] is None and rare["mde_note"] == "none detectable"
    assert rare["mde_rise"] is not None and rare["mde_fall"] is None and rare["mde_fall_note"] == "none detectable"


def test_a_condition_with_a_limit_one_way_enters_with_it_and_is_not_counted() -> None:
    cells = {"huge": (1000, 200), "rare": RARE}
    multi = _compare(cells, cells)
    records = {r["config"]["cell"]: r for r in multi.by_event["failed"].records()}
    panel = multi.to_json()["by_event"]["failed"]
    # The fall it cannot catch has a room of 0.01, under its rise limit.
    hidden = max(records["rare"]["mde_rise"], 0.01)
    assert hidden == records["rare"]["mde_rise"] > records["huge"]["mde"]
    assert panel["max_mde_unchanged"] == hidden
    assert panel["max_mde_unchanged_cell"] == config_hash({"cell": "rare"})
    assert panel["n_unchanged_without_limit"] == 0


def test_a_larger_two_way_limit_still_wins_over_a_one_way_condition() -> None:
    cells = {"large": (200, 40), "rare": RARE}
    multi = _compare(cells, cells)
    records = {r["config"]["cell"]: r for r in multi.by_event["failed"].records()}
    panel = multi.to_json()["by_event"]["failed"]
    assert records["large"]["mde"] > records["rare"]["mde_rise"]
    assert panel["max_mde_unchanged"] == records["large"]["mde"]
    assert panel["max_mde_unchanged_cell"] == config_hash({"cell": "large"})
    assert panel["n_unchanged_without_limit"] == 0


def test_only_a_condition_with_no_limit_either_way_is_counted_and_named() -> None:
    cells = {"rare": RARE, "large": (200, 40), "small": (3, 1)}
    panel = _compare(cells, cells).to_json()["by_event"]["failed"]
    assert panel["n_unchanged"] == 3
    assert panel["max_mde_unchanged"] is None
    assert panel["max_mde_unchanged_cell"] == config_hash({"cell": "small"})
    assert panel["n_unchanged_without_limit"] == 1


def test_the_count_read_from_the_cells_alone_is_the_same() -> None:
    """A result built without the count reads it from its cells: the unchanged conditions with no
    limit in either direction."""
    from dataclasses import replace

    cells = {"rare": RARE, "large": (200, 40), "small": (3, 1)}
    ev = _compare(cells, cells).by_event["failed"]
    assert replace(ev, n_unchanged_without_limit=None).n_unchanged_without_limit == 1


def test_the_reports_line_gives_the_number_and_its_direction_for_a_one_way_condition() -> None:
    from poisson_prove.report import ReportSpec, build_multi_report

    cells = {"huge": (1000, 200), "rare": RARE}
    multi = _compare(cells, cells)
    report = build_multi_report(multi, ReportSpec(title="t", x_axis="cell"), manifests=(_manifest("a"), _manifest("b")))
    first = report.panels["failed"].honesty.splitlines()[0]
    points = round(100 * multi.by_event["failed"].max_mde_unchanged)
    assert first.startswith("Worst-powered unchanged cell (cell=rare, n=100/100) would detect a "), first
    assert f"would detect a {points}pp rise 4 times in 5, and a smaller one less often." in first, first


def test_the_reports_line_makes_no_claim_about_rises_for_a_condition_that_could_catch_none() -> None:
    """At 99 failures in 100 a fall has a limit and no rise could be caught. The line is about what
    a count of rises rests on, so it says what the condition could see and that it could see no
    rise, and names no count."""
    from poisson_prove.report import ReportSpec, build_multi_report

    cells = {"huge": (1000, 200), "nearly_all": (100, 99)}
    multi = _compare(cells, cells)
    ev = multi.by_event["failed"]
    assert ev.max_mde_unchanged_cell == config_hash({"cell": "nearly_all"}) and ev.n_unchanged_without_limit == 0
    report = build_multi_report(multi, ReportSpec(title="t", x_axis="cell"), manifests=(_manifest("a"), _manifest("b")))
    first = report.panels["failed"].honesty.splitlines()[0]
    points = round(100 * ev.max_mde_unchanged)
    assert first == (
        f"Least sensitive unchanged condition (cell=nearly_all, n=100/100) would detect a {points}pp fall "
        "4 times in 5, a smaller one less often, and could see no rise: none detectable."
    ), first
