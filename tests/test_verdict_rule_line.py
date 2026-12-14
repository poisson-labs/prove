"""The ``verdict rule`` line under a comparison's verdict names the rule the word was decided by.

The word counts a condition by Holm's step-down over both directions of every row: ``M`` rows give
``2M`` one-sided p-values, and the step-down runs over all of them. The line every surface prints
(``_facts.lines``) says so, with the count the step-down ran over. A condition's flag is
Benjamini-Hochberg's over the ``M`` two-sided tests, and the line's second half keeps saying that.
"""

from __future__ import annotations

import re
import warnings

import pandas as pd
import pytest

from poisson_prove import _facts
from poisson_prove.diff import MultiDiffResult, multi_diff
from poisson_prove.sampler import config_hash
from poisson_prove.store import RunManifest

HORIZON = 10.0


def _run(run_id: str, cells: dict[str, tuple[int, int, int]]) -> pd.DataFrame:
    """A run's frame: for each condition, ``(runs, ended in failed, ended in refused)``."""
    records = []
    for label, (n, failed, refused) in cells.items():
        config = {"cell": label}
        for i in range(n):
            outcome = "failed" if i < failed else "refused" if i < failed + refused else "completed"
            records.append(
                {
                    "run_id": run_id, "config_hash": config_hash(config), "config": config,
                    "seed": 1000 + i, "replicate_index": i, "outcome": outcome, "t": HORIZON,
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


def _comparison(conditions: int, events: tuple[str, ...]) -> MultiDiffResult:
    before = _run("a", {f"c{i}": (40, 10, 5) for i in range(conditions)})
    after = _run("b", {f"c{i}": (40, 12, 5) for i in range(conditions)})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return multi_diff(
            before, after, events=list(events), method="fisher_bh",
            manifest_a=_manifest("a"), manifest_b=_manifest("b"),
            kinds={event: "failure" for event in events},
        )


def _rule(multi: MultiDiffResult) -> str:
    return dict(_facts.lines(multi))["verdict rule"]


@pytest.mark.parametrize(("conditions", "events"), [(3, ("failed", "refused")), (1, ("failed",)), (5, ("failed",))])
def test_the_verdict_half_counts_the_one_sided_tests_the_step_down_ran_over(conditions: int, events: tuple[str, ...]) -> None:
    multi = _comparison(conditions, events)
    rows = conditions * len(events)
    assert multi.n_tests == rows
    verdict_half = _rule(multi).split(";")[0]
    assert "Holm" in verdict_half and "family-wise" in verdict_half, verdict_half
    counted = re.search(r"over (\d+) one-sided tests", verdict_half)
    assert counted is not None, verdict_half
    assert int(counted.group(1)) == 2 * rows, verdict_half


def test_the_verdict_half_no_longer_gives_the_two_sided_count_as_holms_family() -> None:
    multi = _comparison(3, ("failed", "refused"))
    verdict_half = _rule(multi).split(";")[0]
    assert "over 6 tests" not in verdict_half, verdict_half


def test_the_flag_half_still_counts_the_two_sided_tests() -> None:
    multi = _comparison(3, ("failed", "refused"))
    flag_half = _rule(multi).split(";", 1)[1]
    assert "Benjamini-Hochberg" in flag_half and "false discovery rate" in flag_half, flag_half
    assert flag_half.rstrip().endswith("q 0.05 over 6 tests"), flag_half


def test_the_markdown_section_carries_the_same_line() -> None:
    multi = _comparison(3, ("failed", "refused"))
    assert f"verdict rule: {_rule(multi)}" in _facts.markdown(multi)
