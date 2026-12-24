"""The power gate under Fisher's reading passes a replicate count only when every larger one passes.

An exact test's power is not monotone in the number of runs: the smallest count the test rejects
moves in whole steps, so its power saws up and down as runs are added. With one test, the default
accepted change of 0.2, power 0.8 and q 0.05, Fisher's reading reaches the power at 102 replicates
(0.8008), falls short at 103 to 107 (0.7749 at 103) and reaches it from 108 on. The gate passed 102
and refused 103, so adding a replicate could get a passing design refused, and the replicates a
refusal offered were not always the fewest.

The gate now passes a count only when that count and every larger one reach the power. Each count's
own reading is unchanged: its worst base rate, its power there and its limit (``mde``) are the exact
numbers for that count, so the limit a refused count records can sit just under the accepted change.
The paired reading, which showed no such gap, is read as before.

The counts below were measured from the exact power, each with the last count refused above it.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

import poisson_prove.executor as executor
from poisson_prove import _limits
from poisson_prove.executor import plan
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store

POWER, Q = 0.8, 0.05


def fisher(n: int, *, conditions: int = 1, threshold: float = 0.2) -> _limits.Design:
    return _limits.design(
        conditions=conditions, events=1, n_a=n, n_b=n, threshold=threshold, q=Q, power=POWER, test="fisher"
    )


#: conditions, accepted change, the counts that reach the power alone while a larger count does
#: not, the last count refused, and the scan's range.
SAW = [
    pytest.param(1, 0.2, [102], 107, (96, 116), id="1-test-at-0.2"),
    pytest.param(18, 0.2, [188], 192, (184, 200), id="18-tests-at-0.2"),
    pytest.param(27, 0.2, [199], 204, (195, 212), id="27-tests-at-0.2"),
    pytest.param(100, 0.2, [238, 239], 242, (234, 250), id="100-tests-at-0.2"),
    pytest.param(3, 0.5, [22], 23, (18, 32), id="3-tests-at-0.5"),
    pytest.param(1, 0.1, [404, 405, 406, 407, 408], 415, (400, 422), id="1-test-at-0.1"),
]


@pytest.mark.parametrize(("conditions", "threshold", "lone", "last_refused", "scan"), SAW)
def test_once_a_count_passes_every_larger_count_passes(
    conditions: int, threshold: float, lone: list[int], last_refused: int, scan: tuple[int, int]
) -> None:
    passes = {n: fisher(n, conditions=conditions, threshold=threshold).passes for n in range(scan[0], scan[1] + 1)}
    first = min(n for n, ok in passes.items() if ok)
    assert first == last_refused + 1, passes
    assert all(ok for n, ok in passes.items() if n >= first), passes
    assert not any(passes[n] for n in lone), passes


@pytest.mark.parametrize(("conditions", "threshold", "lone", "last_refused", "scan"), SAW)
def test_a_count_that_reaches_the_power_alone_is_refused_and_says_which_larger_count_does_not(
    conditions: int, threshold: float, lone: list[int], last_refused: int, scan: tuple[int, int]
) -> None:
    for n in lone:
        found = fisher(n, conditions=conditions, threshold=threshold)
        assert found.worst_power >= POWER, (n, found.worst_power)
        assert found.passes_alone and not found.passes, (n, found)
        assert found.refused_above == lone[-1] + 1, (n, found.refused_above)
    below = fisher(lone[0] - 1, conditions=conditions, threshold=threshold)
    assert not below.passes_alone and not below.passes and below.refused_above is None, below
    above = fisher(last_refused + 1, conditions=conditions, threshold=threshold)
    assert above.passes_alone and above.passes and above.refused_above is None, above


def test_each_counts_own_reading_is_the_exact_one_it_was() -> None:
    """102 replicates do have the power, and their limit is under the accepted change; the count is
    refused for what 103 would do, not for a number of its own."""
    at_102, at_103 = fisher(102), fisher(103)
    assert at_102.worst_power == pytest.approx(0.80080, abs=5e-6)
    assert at_103.worst_power == pytest.approx(0.77491, abs=5e-6)
    assert at_102.mde == pytest.approx(0.1999, abs=5e-5) and at_102.mde < 0.2
    assert at_103.mde == pytest.approx(0.2059, abs=5e-5)
    assert (at_102.base_rate, at_102.direction) == (0.395, "rise")


def test_the_recorded_design_keeps_its_keys() -> None:
    assert sorted(fisher(102).record()) == sorted(
        ["mde", "base_rate", "direction", "test", "level", "family", "conditions", "events", "q", "power", "flaggable"]
    )


def test_the_paired_reading_is_read_as_before() -> None:
    def paired(n: int) -> _limits.Design:
        return _limits.design(conditions=1, events=1, n_a=n, n_b=n, threshold=0.2, q=Q, power=POWER, test="mcnemar")

    assert not paired(106).passes and paired(107).passes
    assert all(paired(n).passes for n in range(107, 125))
    assert paired(107).passes_alone and paired(107).refused_above is None


def test_an_accepted_change_of_1_still_passes_every_design() -> None:
    found = _limits.design(conditions=50, events=3, n_a=2, n_b=2, threshold=1.0, q=Q, power=POWER, test="fisher")
    assert found.passes and found.refused_above is None


# ---------- the gate as a sweep meets it ----------


def _spec(folder: Path, replicates: int) -> SweepSpec:
    path = folder / f"spec-{replicates}.toml"
    path.write_text(
        'target_id = "saw"\n'
        't_unit = "steps"\n'
        f"replicates = {replicates}\n\n"
        "[axes.condition]\n"
        'type = "categorical"\n'
        f"values = {json.dumps(['only'])}\n\n"
        "[declare]\n"
        f"failures = {json.dumps(['failed'])}\n",
        encoding="utf-8",
    )
    return SweepSpec.load(path)


def _fisher_alone(folder: Path, replicates: int) -> executor.Plan:
    """A plan the gate reads with Fisher's reading alone, as it reads a resume."""
    return replace(plan(_spec(folder, replicates), Store(folder / "runs")), resumed=True)


def test_the_refusal_at_a_lone_count_offers_the_fewest_replicates_that_hold(tmp_path: Path) -> None:
    with pytest.raises(executor.UnderpoweredDesign) as refused:
        executor.check_power(_fisher_alone(tmp_path, 102))
    error = refused.value
    assert (error.replicates, error.replicates_needed, error.reading) == (102, 108, "fisher")
    assert executor.check_power(_fisher_alone(tmp_path, 108)) is None


def test_the_refusal_at_a_lone_count_says_a_larger_count_falls_short(tmp_path: Path) -> None:
    with pytest.raises(executor.UnderpoweredDesign) as refused:
        executor.check_power(_fisher_alone(tmp_path, 102))
    said = str(refused.value)
    assert "103" in said and "every larger" in said, said
    # The sentence of a count too small on its own is not the one for this case.
    assert "one condition alone would be flagged for a change of" not in said, said


@pytest.mark.parametrize("asked", [96, 100, 101, 103, 105, 107])
def test_a_refusal_from_any_count_below_offers_the_same_fewest_count(asked: int, tmp_path: Path) -> None:
    with pytest.raises(executor.UnderpoweredDesign) as refused:
        executor.check_power(_fisher_alone(tmp_path, asked))
    assert refused.value.replicates_needed == 108, refused.value.replicates_needed


def test_the_change_offered_at_a_lone_count_admits_the_design(tmp_path: Path) -> None:
    with pytest.raises(executor.UnderpoweredDesign) as refused:
        executor.check_power(_fisher_alone(tmp_path, 102))
    offered = refused.value.offered
    assert offered is not None and 0.2 < offered < 0.22, offered
    assert executor.check_power(_fisher_alone(tmp_path, 102), max_mde=offered) is None
