"""The power gate's read of the larger counts ends at every power it accepts.

Under Fisher's reading a design passes when its count reaches the power and every larger count
does. The larger counts are read one by one until one falls short, or one clears the target by a
margin past which no larger count has been seen to fall back: 0.75 / sqrt(N) above the target.

A power is never above 1, and that margin asks for more than 1 at every N under
(0.75 / (1 - power)) ** 2: 14 at a power of 0.8, 5,625 at 0.99, 562,500 at 0.999. So near a power of
1 the read went on for thousands of counts, each an exact table larger than the last, and at a power
of exactly 1 nothing could end it. The sweep's gate asks for 0.8, where the read was short.

The read now also ends at a count whose worst power closes 19 parts in 20 of what the target leaves
to 1, which a power under 1 always reaches, and ``design`` refuses a power that is not between 0
and 1. At 0.8 that is 0.99, which the margin asks for only under 16 runs a side: the gate's answers
at 0.8 are the ones it gave before.
"""

from __future__ import annotations

import math
import time

import pytest

from poisson_prove import _limits

Q = 0.05
#: The longest a read at a power near 1 may take here, in seconds, and the most larger counts it
#: may read. Measured: 52 counts at 0.99 and 49 at 0.999, each under 3 seconds.
SECONDS, COUNTS = 30.0, 150


class ReadTooFar(AssertionError):
    pass


def _design(n: int, power: float, *, conditions: int = 4, events: int = 2, threshold: float = 0.3) -> _limits.Design:
    return _limits.design(
        conditions=conditions, events=events, n_a=n, n_b=n, threshold=threshold, q=Q, power=power, test="fisher"
    )


#: The power, and a count that reaches it alone on 4 conditions, 2 events and a change of 0.3.
NEAR_ONE = [pytest.param(0.99, 150, id="0.99"), pytest.param(0.999, 190, id="0.999")]


@pytest.mark.parametrize(("power", "n"), NEAR_ONE)
def test_the_read_of_the_larger_counts_ends_near_a_power_of_1(
    power: float, n: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Within ``SECONDS`` and ``COUNTS``: before, 0.99 was still reading at 464 larger counts after
    25 seconds, with 5,011 to go."""
    real, read, started = _limits._worst, [], time.perf_counter()

    def counted(n_a: int, n_b: int, level: float, change: float, test: str, flaggable: bool) -> tuple[float, float, bool]:
        read.append(n_b)
        if len(read) > COUNTS + 1 or time.perf_counter() - started > SECONDS:
            raise ReadTooFar(f"still reading at {n_b} runs a side, {len(read) - 1} larger counts in")
        return real(n_a, n_b, level, change, test, flaggable)

    monkeypatch.setattr(_limits, "_worst", counted)
    found = _design(n, power)
    assert found.passes_alone and found.worst_power >= power
    assert found.passes and found.refused_above is None
    assert 1 <= len(read) - 1 <= COUNTS, read
    assert time.perf_counter() - started < SECONDS


@pytest.mark.parametrize("power", [0.5, 0.8, 0.9, 0.95, 0.99, 0.999, 0.999999])
def test_the_hold_rule_never_asks_for_a_power_of_1_or_more(power: float) -> None:
    for n in (2, 3, 13, 14, 15, 16, 56, 57, 225, 5625, 562_500, 10**9):
        target = _limits._hold_target(power, n)
        assert power < target < 1.0, (power, n, target)
        margin = power + 0.75 / math.sqrt(n)
        assert target == (margin if margin <= power + 0.95 * (1.0 - power) else power + 0.95 * (1.0 - power))


def test_at_the_gates_power_the_rule_is_the_margin_from_16_runs_a_side() -> None:
    for n in range(16, 2000):
        assert _limits._hold_target(0.8, n) == 0.8 + 0.75 / math.sqrt(n)
    assert all(_limits._hold_target(0.8, n) == pytest.approx(0.99) for n in range(2, 16))


def _by_the_margin_alone(n: int, level: float, change: float, power: float) -> int | None:
    """The read as it was: stop only at a count that falls short or clears the margin."""
    step = 0
    while True:
        step += 1
        worst = _limits._worst(n + step, n + step, level, change, "fisher", True)[0]
        if worst < power - 1e-12:
            return n + step
        if worst >= power + 0.75 / math.sqrt(n + step):
            return None


def test_at_the_gates_power_small_designs_read_as_they_did() -> None:
    """Every design of up to 24 runs a side that reaches 0.8 alone, over 1 to 100 tests and accepted
    changes of 0.5 to 0.99 (a smaller change is not reached under 16 runs a side, where alone the
    two rules differ): the same count refused above, or none."""
    checked = 0
    for family in (1, 2, 3, 8, 27, 100):
        level = Q / family
        for change in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99):
            for n in range(2, 25):
                if not _limits.fisher_p_min(n, n) < level:
                    continue
                if _limits._worst(n, n, level, change, "fisher", True)[0] < 0.8 - 1e-12:
                    continue
                checked += 1
                assert _limits._falls_short_above(n, n, level, change, 0.8) == _by_the_margin_alone(
                    n, level, change, 0.8
                ), (family, change, n)
    assert checked > 300, checked


@pytest.mark.parametrize("power", [0.9, 0.95, 0.99, 0.999])
def test_past_the_count_the_read_ends_at_the_larger_counts_hold(power: float) -> None:
    """3 tests at an accepted change of 0.5: from the first count the gate passes, the read's last
    count and the 60 after it all reach the power."""
    level, change = Q / 3, 0.5
    assert _limits._hold_target(power, 4) < 1.0
    first = next(n for n in range(4, 400) if _design(n, power, conditions=3, events=1, threshold=change).passes)
    last = first + 1
    while _limits._worst(last, last, level, change, "fisher", True)[0] < _limits._hold_target(power, last):
        last += 1
    lowest = min(_limits._worst(n, n, level, change, "fisher", True)[0] for n in range(first, last + 61))
    assert lowest >= power, (first, last, lowest)


@pytest.mark.parametrize("power", [0.0, 1.0, 1.5, -0.2, math.nan, math.inf])
@pytest.mark.parametrize("test", ["fisher", "mcnemar"])
def test_design_refuses_a_power_that_is_not_between_0_and_1(power: float, test: str) -> None:
    with pytest.raises(ValueError, match="power must be above 0 and below 1"):
        _limits.design(conditions=1, events=1, n_a=200, n_b=200, threshold=0.2, q=Q, power=power, test=test)


def test_design_takes_the_gates_power_as_before() -> None:
    found = _limits.design(conditions=1, events=1, n_a=108, n_b=108, threshold=0.2, q=Q, power=0.8, test="fisher")
    assert found.passes and found.power == 0.8
