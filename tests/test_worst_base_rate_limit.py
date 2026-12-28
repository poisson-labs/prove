"""The limit a plan prints "at its worst base rate" is the largest one over every base rate.

It is the smallest change that would be flagged from every base rate that leaves room for it. It used
to be the limit at one base rate, picked by its power at the accepted change among the rates with room
for that change. So it moved with ``--max-mde``: at 1 only 0.000 leaves room, and the 194 replicates
over 18 tests that print 0.199 at the default printed 0.064. In a small design the rate picked was one
of many with no power at all, and 20 replicates over 18 tests printed 0.568 where a change under 0.661
can be missed.

**Where the expected numbers come from.** From the definition, computed here and never by Prove: the
two tests' powers are written below in closed forms the build does not use, the limit is searched for
at each base rate, and the largest is taken. ``assert_limit`` holds the two to the same grid value.

**What does not move.** Which designs pass, and what a refusal offers.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pytest
from scipy import stats as sps

from poisson_prove import _limits
from test_pf4_stats import GRID, POWER, Q, assert_limit
from test_s23_power import MOCK_ROLLOUT, run_cli

TESTS = ("fisher", "mcnemar")
BASES = [float(base) for base in np.round(np.arange(0.0, 1.0 + 1e-9, 0.005), 3)]


# ---------- the references: the definitions, written here ----------


@functools.cache
def _fisher_region(n: int, level: float) -> np.ndarray:
    """Which tables ``(x_a, x_b)`` with ``x_b`` above ``x_a`` Fisher's test rejects, both arms ``n``. The
    arms are equal, so the hypergeometric is symmetric and the two-sided p is twice the tail."""
    region = np.zeros((n + 1, n + 1))
    for k in range(1, 2 * n + 1):
        x_b = np.arange(max(0, k - n), min(k, n) + 1)
        tail = np.cumsum(sps.hypergeom.pmf(x_b, 2 * n, k, n)[::-1])[::-1]
        up = x_b > k - x_b
        region[k - x_b[up], x_b[up]] = 2.0 * tail[up] < level
    return region


@functools.cache
def _paired_most(n: int, level: float) -> np.ndarray:
    """For each count of pairs that gained the event, the most pairs that may have lost it for the
    paired test to reject; -1 when none may."""
    most = np.full(n + 1, -1.0)
    for gained in range(1, n + 1):
        lost = np.arange(0, min(gained, n - gained + 1))
        hits = np.nonzero(2.0 * sps.binom.cdf(lost, gained + lost, 0.5) < level)[0]
        if hits.size:
            most[gained] = lost[hits[-1]]
    return most


def _rise_power(test: str, base: float, n: int, level: float) -> Callable[[np.ndarray], np.ndarray]:
    """The chance a rise from ``base`` is flagged, as a function of the rise."""
    counts = np.arange(n + 1)
    if test == "fisher":
        weights = sps.binom.pmf(counts, n, base) @ _fisher_region(n, level)
        return lambda rises: (
            sps.binom.pmf(counts[None, :], n, np.clip(base + rises, 0.0, 1.0)[:, None]) @ weights
        )
    most = _paired_most(n, level)

    def power(rises: np.ndarray) -> np.ndarray:
        after = np.clip(base + rises, 0.0, 1.0)[:, None]
        gain, lose = (1.0 - base) * after, base * (1.0 - after)
        among = np.divide(lose, 1.0 - gain, out=np.zeros_like(lose), where=gain < 1.0)
        few_lost = np.where(
            most >= 0,
            sps.binom.cdf(most[None, :], n - counts[None, :], np.clip(among, 0.0, 1.0)),
            0.0,
        )
        return np.sum(sps.binom.pmf(counts[None, :], n, gain) * few_lost, axis=1)

    return power


def _limit(power: Callable[[np.ndarray], np.ndarray], room: float) -> float | None:
    """The smallest grid value from which the power stays at the target. Read at every 500th value,
    then every 20th in the gap found, then every one: 60 powers and not 10,000."""
    last = int(np.floor(room / GRID + 1e-9))
    low, high = 0, last
    for step in (500, 20, 1):
        at = np.unique(np.append(np.arange(low + step, high, step), high))
        at = at[at >= 1]
        if at.size == 0:
            return None
        short = np.nonzero(power(at * GRID) < POWER)[0]
        if short.size and short[-1] == at.size - 1:
            return None
        if short.size:
            low, high = int(at[short[-1]]), int(at[short[-1] + 1])
        else:
            high = int(at[0])
    return high * GRID


class Reading(NamedTuple):
    base: float
    limit: float | None


@functools.cache
def rises(test: str, n: int, tests: int) -> tuple[Reading, ...]:
    """The limit of a rise from every base rate. A fall is the rise of not having the event, from one
    minus the rate, so these are the falls' limits too."""
    return tuple(
        Reading(base, _limit(_rise_power(test, base, n, Q / tests), 1.0 - base)) for base in BASES
    )


def largest(test: str, n: int, tests: int) -> Reading:
    """The rise with the largest limit; of equal ones the lowest base rate."""
    limits = [r for r in rises(test, n, tests) if r.limit is not None]
    top = max(r.limit for r in limits)
    return next(r for r in limits if r.limit >= top - GRID / 2)


def design(test: str, n: int, tests: int, accepted: float) -> _limits.Design:
    return _limits.design(
        conditions=tests, events=1, n_a=n, n_b=n, threshold=accepted, q=Q, power=POWER, test=test
    )


def assert_names(got: _limits.Design, want: Reading) -> None:
    assert_limit(got.mde, want.limit, (got.base_rate, got.direction, want))
    assert (got.base_rate, got.direction) == (want.base, "rise"), (got.mde, want)


def test_the_references_agree_with_scipys_own_tests() -> None:
    for n, level in ((9, 0.05), (14, 0.01), (23, 0.05 / 18)):
        region, most = _fisher_region(n, level), _paired_most(n, level)
        for a in range(n + 1):
            for b in range(a + 1, n + 1):
                assert bool(region[a, b]) == (
                    sps.fisher_exact([[a, n - a], [b, n - b]])[1] < level
                ), (n, a, b)
                if a + b <= n:
                    assert (a <= most[b]) == (sps.binomtest(a, a + b, 0.5).pvalue < level), (
                        n,
                        a,
                        b,
                    )


# ---------- the largest limit, at any size and whatever change is accepted ----------

#: replicates, tests, and for each test the base rate and the limit named.
DESIGNS = [
    pytest.param(8, 1, (0.140, 0.7059), (0.090, 0.8136), id="8-over-1-test"),
    pytest.param(10, 11, (0.085, 0.8327), (0.025, 0.9172), id="10-over-11-tests"),
    pytest.param(20, 18, (0.185, 0.6245), (0.165, 0.6611), id="20-over-18-tests"),
    pytest.param(30, 1, (0.295, 0.3830), (0.300, 0.3883), id="30-over-1-test"),
    pytest.param(130, 18, (0.375, 0.2444), (0.370, 0.2452), id="130-over-18-tests"),
    pytest.param(194, 18, (0.385, 0.1991), (0.395, 0.1998), id="194-over-18-tests"),
    pytest.param(700, 18, (0.410, 0.1031), (0.440, 0.1039), id="700-over-18-tests"),
]


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n", "tests", "fisher", "paired"), DESIGNS)
def test_a_design_names_the_largest_limit_over_every_base_rate(
    test: str, n: int, tests: int, fisher: tuple[float, float], paired: tuple[float, float]
) -> None:
    want = largest(test, n, tests)
    assert want == pytest.approx(fisher if test == "fisher" else paired, abs=1e-9)
    assert_names(design(test, n, tests, 0.2), want)


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n", "tests"), [(10, 11), (20, 18), (194, 18)])
def test_the_limit_does_not_depend_on_the_accepted_change(test: str, n: int, tests: int) -> None:
    """From a change so small that nearly every base rate has no power at it, to 1, which only 0.000
    leaves room for."""
    want = largest(test, n, tests)
    for accepted in (0.001, 0.1, 0.2, 0.5, 0.9, 1.0):
        assert_names(design(test, n, tests, accepted), want)


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n", "tests"), [(8, 1), (10, 11), (20, 18), (30, 1), (194, 18)])
def test_the_limit_is_the_smallest_change_flagged_from_every_base_rate_with_room_for_it(
    test: str, n: int, tests: int
) -> None:
    """Small designs have base rates from which nothing is flagged. None of them leaves room for a
    change as large as the limit named, so the limit holds from every rate that does."""
    got = design(test, n, tests, 0.2)
    assert got.mde is not None
    without = [r for r in rises(test, n, tests) if r.limit is None]
    assert all(1.0 - r.base < got.mde - GRID / 2 for r in without), (got.mde, without[0])
    if n < 25:
        assert any(0.05 < r.base < 0.5 for r in without) or tests == 1, "no such base rate here"
    # So it is where the design itself starts to pass, and the grid value below it is not enough.
    assert design(test, n, tests, got.mde).passes_alone
    assert not design(test, n, tests, got.mde - GRID).passes_alone


def test_1400_replicates_over_18_tests_print_the_limit_of_the_middle_and_not_of_zero() -> None:
    """The rate named has the limit, the rates either side of it have no larger one, and 0.000 has the
    0.009 that was printed."""
    got = design("mcnemar", 1400, 18, 0.2)
    at = {
        base: _limit(_rise_power("mcnemar", base, 1400, Q / 18), 1.0 - base)
        for base in (0.0, 0.2, 0.4, 0.445, 0.45, 0.465, 0.48, 0.5)
    }
    assert at[0.0] == pytest.approx(0.0090)
    assert (got.base_rate, got.direction) == (0.45, "rise")
    assert_limit(got.mde, at[0.45], got)
    assert at[0.445] < at[0.45] == max(at.values()) == pytest.approx(0.0732)


@pytest.mark.parametrize("test", TESTS)
def test_a_design_that_can_flag_nothing_has_no_limit_to_name(test: str) -> None:
    got = design(test, 4, 18, 0.2)
    assert (got.flaggable, got.mde, got.base_rate, got.direction) == (False, None, 0.0, "rise")


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n_a", "n_b"), [(194, 60), (60, 194), (12, 30)])
def test_a_design_that_can_flag_a_condition_always_has_a_limit(
    test: str, n_a: int, n_b: int
) -> None:
    """From 0.000 a change of 1 gives the smallest p there is, so a design that can flag a condition at
    all flags that one, with arms of two sizes too."""
    got = _limits.design(
        conditions=18, events=1, n_a=n_a, n_b=n_b, threshold=0.2, q=Q, power=POWER, test=test
    )
    assert got.flaggable and got.mde is not None and 0.0 < got.mde <= 1.0
    assert _limits._worst(n_a, n_b, got.level, got.mde, test, True)[0] >= POWER
    assert _limits._worst(n_a, n_b, got.level, got.mde - GRID, test, True)[0] < POWER


# ---------- one limit, whichever rate is read first ----------


def _backwards(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_limits, "_BASE_RATES", _limits._BASE_RATES[::-1])
    for cached in vars(_limits).values():
        if hasattr(cached, "cache_clear"):
            cached.cache_clear()


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n", "tests", "accepted"), [(194, 18, 0.5), (194, 18, 0.2), (30, 4, 0.2)])
def test_a_design_names_the_same_rate_and_limit_whichever_rate_is_read_first(
    test: str,
    n: int,
    tests: int,
    accepted: float,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    forwards = design(test, n, tests, accepted)
    request.addfinalizer(
        lambda: [f.cache_clear() for f in vars(_limits).values() if hasattr(f, "cache_clear")]
    )
    _backwards(monkeypatch)
    backwards = design(test, n, tests, accepted)
    assert (backwards.mde, backwards.base_rate) == (forwards.mde, forwards.base_rate)


# ---------- the plan a user reads ----------

LINE = re.compile(r"(\d\.\d{3}) at its worst base rate, (\d\.\d{3})")


def _sweep(folder: Path, *args: str) -> str:
    """What a dry run of one condition by 1,100 replicates prints on stdout."""
    spec = folder / "one-by-1100.toml"
    spec.write_text(
        f'target = "{MOCK_ROLLOUT}"\ntarget_id = "one"\nt_unit = "tool_calls"\nreplicates = 1100\n\n'
        '[axes.task_id]\ntype = "categorical"\nvalues = ["search"]\n\n[declare]\nfailures = ["violated"]\n',
        encoding="utf-8",
    )
    ran = run_cli(["--store", str(folder / "runs"), "sweep", str(spec), "--dry-run", *args])
    assert ran.code == 0, ran.text
    return ran.out


def test_the_plan_of_1100_replicates_prints_the_largest_limit_whatever_change_it_accepts(
    tmp_path: Path,
) -> None:
    """It printed 0.007 at 0.000 for both tests at the default accepted change, and 0.060 and 0.061 at
    0.450 with ``--max-mde 0.1``."""
    want = [largest(test, 1100, 1) for test in TESTS]
    printed = [(f"{r.limit:.3f}", f"{r.base:.3f}") for r in want]
    assert printed == [("0.060", "0.425"), ("0.061", "0.460")]
    for accepted in ((), ("--max-mde", "0.1"), ("--max-mde", "1")):
        assert LINE.findall(_sweep(tmp_path, *accepted)) == printed, accepted
    document = json.loads(_sweep(tmp_path, "--json", "--max-mde", "1"))
    for key, reading in zip(("design_mde", "design_paired"), want):
        assert_limit(document[key]["mde"], reading.limit, document[key])
        assert (document[key]["base_rate"], document[key]["direction"]) == (reading.base, "rise")


def test_a_refusal_names_the_limit_its_own_offer_admits(tmp_path: Path) -> None:
    """20 replicates over 18 tests were refused for "a change of 0.568" with an offer of 0.662."""
    spec = tmp_path / "nine-by-20.toml"
    spec.write_text(
        f'target = "{MOCK_ROLLOUT}"\ntarget_id = "nine"\nt_unit = "tool_calls"\nreplicates = 20\n\n'
        '[axes.task_id]\ntype = "categorical"\nvalues = ["search", "refund", "book"]\n\n'
        '[axes.model]\ntype = "categorical"\nvalues = ["a", "b", "c"]\n\n'
        '[declare]\nfailures = ["violated", "timeout"]\n',
        encoding="utf-8",
    )
    ran = run_cli(["--store", str(tmp_path / "runs"), "sweep", str(spec), "--dry-run"])
    assert ran.code == 1, ran.text
    assert (
        "would flag a change of 0.661 at its worst base rate, 0.165, and the most accepted by default is 0.200"
        in ran.err
    )
    assert "--max-mde 0.662" in ran.err
