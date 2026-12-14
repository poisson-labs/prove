"""Two runs with different horizons: an outcome a run gives at its own horizon is not a change.

A comparison reads both runs up to the shorter of their horizons. An episode that reaches its run's
budget is stamped with the user's label (``timeout``, say) at that run's horizon. In the run with
the shorter horizon that label would be read as the outcome; in the run with the longer horizon the
same episode is still running at that time. So when the horizons differ, an episode that reached
the shorter horizon counts as still running there in both runs: the two runs are read over the same
window, the time before the shorter horizon.

The worked case: one agent, 40 paired seeds, a budget of 20 steps and then of 30. Twenty episodes
finish by step 20, eight between steps 21 and 30, twelve never. Nothing about the agent changed.

When the horizons are equal nothing changes: an ending on the horizon itself counts, as before.
"""

from __future__ import annotations

import warnings

import pandas as pd
import pytest

from poisson_prove import _facts
from poisson_prove._verdict import NOTHING_MOVED
from poisson_prove.diff import MultiDiffResult, multi_diff
from poisson_prove.sampler import config_hash
from poisson_prove.store import RunManifest

#: The step each of the 40 seeds would finish at, whatever the budget.
FINISH = [5 + (i % 15) for i in range(20)] + [22 + (i % 8) for i in range(8)] + [40] * 12
METHODS = ("mcnemar_bh", "fisher_bh", "logrank_bh")
KINDS = {"timeout": "failure", "completed": "success"}


def _run(run_id: str, budget: int, finish: list[int] = FINISH) -> pd.DataFrame:
    """One sweep of the agent at ``budget`` steps: ``completed`` at its finishing step when that
    is within the budget, ``timeout`` at the budget otherwise."""
    config = {"cell": "only"}
    records = []
    for i, step in enumerate(finish):
        done = step <= budget
        records.append(
            {
                "run_id": run_id, "config_hash": config_hash(config), "config": config,
                "seed": 1000 + i, "replicate_index": i,
                "outcome": "completed" if done else "timeout",
                "t": float(step if done else budget), "horizon": float(budget),
                "confidence": None, "meta": {}, "error": None, "wall_time": 0.0,
                "backend_meta": {},
            }
        )
    return pd.DataFrame.from_records(records)


def _manifest(run_id: str) -> RunManifest:
    return RunManifest(
        run_id=run_id, target_id="agent", t_unit="steps", run_salt="salt",
        axis_types={"cell": "categorical"}, backend="local", environment={},
    )


def _compare(a: pd.DataFrame, b: pd.DataFrame, method: str = "mcnemar_bh") -> MultiDiffResult:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return multi_diff(
            a, b, events=["timeout", "completed"], method=method,
            manifest_a=_manifest("a"), manifest_b=_manifest("b"), kinds=KINDS,
        )


def _row(multi: MultiDiffResult, event: str) -> dict:
    (record,) = multi.by_event[event].records()
    return record


@pytest.mark.parametrize("method", METHODS)
def test_the_same_agent_at_a_larger_budget_is_not_called_a_change(method: str) -> None:
    multi = _compare(_run("a", 20), _run("b", 30), method)
    assert multi.comparison_verdict() in NOTHING_MOVED, multi.comparison_verdict()
    timeout = _row(multi, "timeout")
    assert (timeout["events_a"], timeout["events_b"]) == (0, 0), timeout
    assert timeout["verdict"] == "unchanged", timeout


@pytest.mark.parametrize("method", METHODS)
def test_the_order_of_the_two_runs_does_not_matter(method: str) -> None:
    multi = _compare(_run("a", 30), _run("b", 20), method)
    assert multi.comparison_verdict() in NOTHING_MOVED, multi.comparison_verdict()
    assert _row(multi, "timeout")["verdict"] == "unchanged"


def test_what_ended_before_the_shorter_horizon_is_counted_alike_in_both_runs() -> None:
    multi = _compare(_run("a", 20), _run("b", 30))
    completed = _row(multi, "completed")
    # Steps 5 to 19: the one seed that finishes on step 20 itself has reached the horizon.
    by_19 = sum(1 for step in FINISH if step < 20)
    assert (completed["events_a"], completed["events_b"]) == (by_19, by_19), completed
    assert (completed["n_a"], completed["n_b"]) == (40, 40), completed


def test_every_episode_that_reached_the_shorter_horizon_is_counted_as_cut() -> None:
    multi = _compare(_run("a", 20), _run("b", 30))
    reached = sum(1 for step in FINISH if step >= 20)
    assert multi.horizon == 20.0
    assert multi.truncated == 2 * reached


def test_a_change_before_the_shorter_horizon_is_still_found() -> None:
    faster = [3] * 20 + FINISH[20:]
    slower = [18] * 2 + [40] * 18 + FINISH[20:]
    multi = _compare(_run("a", 20, slower), _run("b", 30, faster))
    completed = _row(multi, "completed")
    assert (completed["events_a"], completed["events_b"]) == (2, 20), completed
    assert multi.comparison_verdict() == "safer", multi.comparison_verdict()


@pytest.mark.parametrize("method", METHODS)
def test_with_equal_horizons_an_ending_on_the_horizon_still_counts(method: str) -> None:
    """Unchanged behaviour: the same two budgets, a real change in who times out."""
    patched = [min(step, 19) for step in FINISH]
    multi = _compare(_run("a", 20), _run("b", 20, patched), method)
    timeout = _row(multi, "timeout")
    assert (timeout["events_a"], timeout["events_b"]) == (20, 0), timeout
    assert multi.comparison_verdict() == "safer", multi.comparison_verdict()
    assert multi.truncated == 0


def test_the_document_names_both_horizons_only_when_they_differ() -> None:
    differ = _compare(_run("a", 20), _run("b", 30)).to_json()
    assert (differ["horizon"], differ["horizon_a"], differ["horizon_b"]) == (20.0, 20.0, 30.0)
    same = _compare(_run("a", 20), _run("b", 20)).to_json()
    assert same["horizon"] == 20.0
    assert "horizon_a" not in same and "horizon_b" not in same, sorted(same)


def test_the_facts_under_the_verdict_say_the_horizons_differ_and_how_they_were_read() -> None:
    lines = dict(_facts.lines(_compare(_run("a", 20), _run("b", 30))))
    assert "horizons" in lines, sorted(lines)
    text = lines["horizons"]
    assert "20" in text and "30" in text and "steps" in text, text
    assert "still running" in text, text
    assert "horizons" not in dict(_facts.lines(_compare(_run("a", 20), _run("b", 20))))
