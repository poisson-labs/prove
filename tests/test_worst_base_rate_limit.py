"""The limit a plan prints "at its worst base rate" is the largest one, and names the rate it is at.

A design's limit is the largest, over the base rates it is planned for, of the smallest change caught
at the power. The base rate used to be picked by its power at the accepted change alone, a tie going
to the lowest rate. In a large design every base rate catches the accepted change with a power of 1,
so all of them tied, 0.000 was named, and the limit printed was the one there, the smallest of all: at
1,400 replicates over 18 tests, 0.009 where a change under 0.073 can be missed. Rates that tie are now
told apart by their limits.

**Where the expected numbers come from.** From the definition, computed here and never by Prove: the
two tests' powers are written below in closed forms the build does not use, the limit is searched for
at each base rate, and the largest is taken. ``assert_limit`` holds the two to the same grid value.

**What does not move.** A design whose lowest power is at one base rate keeps its rate and its limit.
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
#: Powers this near each other are read as equal.
TIED = 1e-12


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
    way: str
    power: float
    limit: float | None


@functools.cache
def _rise(
    test: str, start: float, n: int, tests: int, accepted: float
) -> tuple[float, float | None]:
    """A rise from ``start``: the power at the accepted change, and the limit."""
    power = _rise_power(test, start, n, Q / tests)
    return float(power(np.array([accepted]))[0]), _limit(power, 1.0 - start)


@functools.cache
def readings(test: str, n: int, tests: int, accepted: float) -> tuple[Reading, ...]:
    """Every base rate the design is planned for, both ways where the accepted change has room: the
    power at that change, and the limit. A fall is the rise of not having the event."""
    found = []
    for base in np.round(np.arange(0.0, 1.0 + 1e-9, 0.005), 3):
        for way, start in (("rise", float(base)), ("fall", float(np.round(1.0 - base, 3)))):
            if accepted > 1.0 - start + 1e-9:
                continue
            found.append(Reading(float(base), way, *_rise(test, start, n, tests, accepted)))
    return tuple(found)


def tied(found: tuple[Reading, ...]) -> list[Reading]:
    """The readings at the lowest power."""
    lowest = min(r.power for r in found)
    return [r for r in found if r.power <= lowest + TIED]


def largest(found: list[Reading]) -> Reading:
    """The reading with the largest limit; of equal ones the lowest base rate, a rise first."""
    limits = [r for r in found if r.limit is not None]
    top = max(r.limit for r in limits)
    return next(r for r in limits if r.limit >= top - GRID / 2)


def design(test: str, n: int, tests: int, accepted: float) -> _limits.Design:
    return _limits.design(
        conditions=tests, events=1, n_a=n, n_b=n, threshold=accepted, q=Q, power=POWER, test=test
    )


def assert_names(got: _limits.Design, want: Reading) -> None:
    assert_limit(got.mde, want.limit, (got.base_rate, got.direction, want))
    assert (got.base_rate, got.direction) == (want.base, want.way), (got.mde, want)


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


# ---------- large designs: every base rate catches the accepted change ----------

#: replicates, tests, accepted change, and the limit each test prints.
LARGE = [
    pytest.param(194, 18, 0.5, 0.1991, 0.1998, id="194-over-18-tests-at-0.5"),
    pytest.param(194, 18, 0.9, 0.1504, 0.1507, id="194-over-18-tests-at-0.9"),
    pytest.param(700, 18, 0.3, 0.1031, 0.1039, id="700-over-18-tests-at-0.3"),
]


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n", "tests", "accepted", "fisher", "paired"), LARGE)
def test_a_large_design_names_the_base_rate_with_the_largest_limit(
    test: str, n: int, tests: int, accepted: float, fisher: float, paired: float
) -> None:
    found = readings(test, n, tests, accepted)
    assert len(tied(found)) == len(found) and found[0].power >= 1.0 - TIED, (
        "not a design where every rate ties"
    )
    want = largest(list(found))
    assert want.limit == pytest.approx(fisher if test == "fisher" else paired, abs=1e-9)
    got = design(test, n, tests, accepted)
    assert_names(got, want)
    assert got.passes and got.mde > 2 * found[0].limit, "the limit at 0.000 was the one printed"


def test_1400_replicates_over_18_tests_print_the_limit_of_the_middle_and_not_of_zero() -> None:
    """The default accepted change. Both limits are one definition's: the rate named has it, the rates
    either side of it have no larger one, and 0.000 has the 0.009 that was printed."""
    got = design("mcnemar", 1400, 18, 0.2)
    at = {
        base: _limit(_rise_power("mcnemar", base, 1400, Q / 18), 1.0 - base)
        for base in (0.0, 0.2, 0.4, 0.445, 0.45, 0.465, 0.48, 0.5)
    }
    assert at[0.0] == pytest.approx(0.0090)
    assert (got.base_rate, got.direction) == (0.45, "rise")
    assert_limit(got.mde, at[0.45], got)
    assert at[0.445] < at[0.45] == max(at.values()) == pytest.approx(0.0732)


# ---------- small designs ----------


@pytest.mark.parametrize("test", TESTS)
def test_a_small_design_names_the_largest_limit_of_the_rates_that_tie_at_no_power(
    test: str,
) -> None:
    """10 replicates over 11 tests, a change of 0.001 accepted: from the lowest and the highest base
    rates the power is 0 to twelve places. The rates near 0 tie, and the limit named is the largest of
    theirs. A fall from 0.005 ties too and has no limit: no fall from there is ever caught."""
    found = readings(test, 10, 11, 0.001)
    ties = tied(found)
    assert 4 < len(ties) < len(found) and max(r.power for r in ties) <= 2 * TIED, ties
    assert any(r.limit is None for r in ties)
    want = largest(ties)
    assert want.base > 0.0 and want.limit > found[0].limit
    got = design(test, 10, 11, 0.001)
    assert_names(got, want)
    assert not got.passes


@pytest.mark.parametrize("test", TESTS)
def test_a_design_that_can_flag_nothing_has_no_limit_to_name(test: str) -> None:
    got = design(test, 4, 18, 0.2)
    assert (got.flaggable, got.mde, got.base_rate, got.direction) == (False, None, 0.0, "rise")


# ---------- designs with one lowest power: nothing moves ----------

#: replicates, tests, accepted change, test, and the rate and limit printed before.
MIDDLE = [
    pytest.param(194, 18, 0.2, "fisher", 0.400, 0.1991, id="the-quickstart-fisher"),
    pytest.param(194, 18, 0.2, "mcnemar", 0.400, 0.1998, id="the-quickstart-paired"),
    pytest.param(102, 1, 0.2, "fisher", 0.400, 0.1999, id="102-over-1-test-fisher"),
    pytest.param(330, 1, 0.2, "fisher", 0.400, 0.1120, id="330-over-1-test-fisher"),
    pytest.param(20, 18, 0.2, "mcnemar", 0.000, 0.5681, id="20-over-18-tests-paired"),
]


@pytest.mark.parametrize(("n", "tests", "accepted", "test", "base", "limit"), MIDDLE)
def test_a_design_with_one_lowest_power_keeps_its_rate_and_its_limit(
    n: int, tests: int, accepted: float, test: str, base: float, limit: float
) -> None:
    """The rate where the accepted change is hardest to catch, which ties only with the same change read
    from its other end or the other way round."""
    found = readings(test, n, tests, accepted)
    ties = tied(found)
    assert len(ties) <= 4, ties
    want = largest(ties)
    assert (want.base, want.way) == (base, "rise") and want.limit == pytest.approx(limit, abs=1e-9)
    assert_names(design(test, n, tests, accepted), want)


@pytest.mark.parametrize("test", TESTS)
def test_the_quickstarts_limit_is_the_largest_over_every_base_rate(test: str) -> None:
    found = readings(test, 194, 18, 0.2)
    assert_limit(design(test, 194, 18, 0.2).mde, largest(list(found)).limit, test)


# ---------- a tie names one limit, whichever rate is read first ----------


def _backwards(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_limits, "_BASE_RATES", _limits._BASE_RATES[::-1])
    for cached in vars(_limits).values():
        if hasattr(cached, "cache_clear"):
            cached.cache_clear()


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n", "tests", "accepted"), [(194, 18, 0.5), (194, 18, 0.2), (30, 4, 0.2)])
def test_a_tie_names_the_same_limit_whichever_rate_is_read_first(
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
    assert design(test, n, tests, accepted).mde == forwards.mde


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


def test_the_plan_of_1100_replicates_prints_the_largest_limit_at_the_default_accepted_change(
    tmp_path: Path,
) -> None:
    """It printed 0.007 at 0.000 for both tests."""
    want = [largest(list(readings(test, 1100, 1, 0.2))) for test in TESTS]
    printed = LINE.findall(_sweep(tmp_path))
    assert (
        printed
        == [(f"{r.limit:.3f}", f"{r.base:.3f}") for r in want]
        == [("0.060", "0.425"), ("0.061", "0.460")]
    )


def test_the_plan_of_1100_replicates_says_much_the_same_whatever_change_it_accepts(
    tmp_path: Path,
) -> None:
    """At 0.1 one base rate has the lowest power, so the plan is as it was. The design is the same one, so
    what it says at the default 0.2 is within a grid step of that."""
    assert LINE.findall(_sweep(tmp_path, "--max-mde", "0.1")) == [
        ("0.060", "0.450"),
        ("0.061", "0.450"),
    ]
    document = json.loads(_sweep(tmp_path, "--json"))
    for key, test in (("design_mde", "fisher"), ("design_paired", "mcnemar")):
        at_01 = design(test, 1100, 1, 0.1).mde
        assert abs(document[key]["mde"] - at_01) <= GRID + 1e-12, (key, document[key], at_01)
