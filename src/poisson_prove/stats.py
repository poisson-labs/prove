"""The statistics a user may call, each stating what it was asked for.

These are the functions Prove's comparisons are computed with: the same numbers, given the same
counts or times. ``wilson`` returns its interval with the level it was built at and the normal
quantile it used. What a function refuses, it refuses with ``ValueError``.

``WILSON_LEVEL``, ``POWER`` and ``DEFAULT_Q`` are the three settings every
surface reads when it computes, never copies: the level of the shares' intervals, the power every
detection limit is stated at, and the level a comparison is read at when none is given.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from poisson_prove import _look
from poisson_prove import survival as _survival
from poisson_prove.survival import CIFCurve, KMCurve

__all__ = [
    "CIFCurve",
    "DEFAULT_Q",
    "KMCurve",
    "POWER",
    "WILSON_LEVEL",
    "WilsonInterval",
    "aalen_johansen",
    "bh",
    "fisher_test",
    "holm",
    "holm_directional",
    "interval_rd",
    "interval_rd_paired",
    "kaplan_meier",
    "logrank_test",
    "mcnemar_test",
    "mde_two_proportion",
    "one_sided_p",
    "wilson",
]

#: The level of every Wilson interval a surface shows unless it asks for another.
WILSON_LEVEL: float = 0.95

#: The level a comparison is read at when ``--q`` is not given: the false discovery rate of the
#: flags and the family-wise level of the verdict. ``diff``, ``check`` and ``compare`` default to
#: it.
DEFAULT_Q: float = 0.05

#: The power every detection limit is stated at: "caught 4 times in 5". Read by each surface
#: when it computes, as ``WILSON_LEVEL`` is.
POWER: float = 0.8

# The functions the comparisons are computed with, given here under their public names.
from poisson_prove.diff import (  # noqa: E402
    _fisher,
    _logrank,
    _require_whole,
    bh,
    holm,
    interval_rd,
    interval_rd_paired,
    mde_two_proportion,
)
from poisson_prove.survival import kaplan_meier  # noqa: E402


@dataclass(frozen=True)
class WilsonInterval:
    """A Wilson score interval with the level it was built at and that level's two-sided
    normal quantile ``z``."""

    lo: float
    hi: float
    level: float
    z: float
    method: str = "wilson"


def wilson(k: int, n: int, *, level: float | None = None) -> WilsonInterval:
    """The Wilson score interval on ``k`` events in ``n`` trials at the level asked for
    (``WILSON_LEVEL``, 0.95, by default), with that level and its ``z``: the quantile that
    leaves ``(1 - level) / 2`` in each tail. A level outside (0, 1) and a count that is not a
    whole number are refused with ``ValueError``.

    >>> round(wilson(3, 20).hi, 3)
    0.36
    """
    from scipy import stats as _scipy_stats

    chosen = WILSON_LEVEL if level is None else float(level)
    if not 0.0 < chosen < 1.0:
        raise ValueError(f"level must be between 0 and 1, got {level!r}")
    _require_whole(k, n)
    z = float(_scipy_stats.norm.isf((1.0 - chosen) / 2.0))
    lo, hi = _survival.wilson(k, n, z=z)
    return WilsonInterval(lo=lo, hi=hi, level=chosen, z=z)


def fisher_test(events_a: int, n_a: int, events_b: int, n_b: int) -> tuple[float, float]:
    """Fisher's exact test on two separate samples, ``events_a`` of ``n_a`` against
    ``events_b`` of ``n_b``: the odds ratio and the two-sided p-value. A sample of size 0 has no
    share to compare and is refused with ``ValueError``, as is a count its sample cannot hold and
    one that is not a whole number."""
    _require_whole(events_a, n_a, events_b, n_b)
    if n_a <= 0 or n_b <= 0:
        raise ValueError(f"both samples must have a size above 0, got {n_a} and {n_b}")
    return _fisher(int(events_a), int(n_a), int(events_b), int(n_b))


def mcnemar_test(only_a: int, only_b: int) -> tuple[float, float]:
    """The paired test on matched pairs (McNemar's, exact): ``only_a`` pairs had the event in the
    first run only and ``only_b`` in the second only. The difference ``only_a - only_b`` and the
    two-sided p-value, 1 when no pair differs. A count that is not a whole number of 0 or more is
    refused with ``ValueError``."""
    from scipy import stats as _scipy_stats

    _require_whole(only_a, only_b)
    if only_a < 0 or only_b < 0:
        raise ValueError(f"the counts must not be negative, got {only_a} and {only_b}")
    if only_a + only_b == 0:
        return 0.0, 1.0
    # Some versions of SciPy refuse a whole number held in a float here.
    fewer, differing = int(min(only_a, only_b)), int(only_a + only_b)
    p = float(_scipy_stats.binomtest(fewer, differing, 0.5).pvalue)
    return float(only_a - only_b), p


def one_sided_p(n01: int, n10: int) -> tuple[float, float]:
    """The paired test read one way at a time (exact): of the matched pairs that differ, ``n01``
    had the event in the second run only and ``n10`` in the first only. Returns two p-values. The
    first is against "the share did not rise": the chance that ``n01`` or more of the differing
    pairs fall that way when each falls either way at one half. The second is against "the share
    did not fall": the chance of ``n01`` or fewer. Both are 1 when no pair differs, and twice the
    smaller, at most 1, is the two-sided p of ``mcnemar_test``. A count that is not a whole number
    of 0 or more is refused with ``ValueError``."""
    from scipy import stats as _scipy_stats

    _require_whole(n01, n10)
    if n01 < 0 or n10 < 0:
        raise ValueError(f"the counts must not be negative, got {n01} and {n10}")
    differing = n01 + n10
    if differing == 0:
        return 1.0, 1.0
    # At one half the upper tail from n01 is the lower tail to n10, and a lower tail keeps its
    # precision when it is small.
    rise = float(_scipy_stats.binom.cdf(n10, differing, 0.5))
    fall = float(_scipy_stats.binom.cdf(n01, differing, 0.5))
    return min(1.0, rise), min(1.0, fall)


def holm_directional(
    p_rise: NDArray[Any], p_fall: NDArray[Any], q: float = 0.05
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Holm's step-down over both directions of every row: ``K`` rows give ``2K`` one-sided
    p-values, read in ascending order (ties in the rows' order, a row's rise before its fall),
    and each adjusted value is the largest so far of ``min(1, (2K - j + 1) * p_(j))``. Returns
    the adjusted values of the rises and of the falls, each the length of its input. A row moved
    in a direction at the family-wise level ``q`` when its value there is below ``q``; so the
    chance that any row is counted in a direction it did not move in is at most ``q``. ``q`` is
    taken, as ``holm`` takes it, and not used. A p-value that is not a number from 0 to 1 is
    refused with ``ValueError``, as are inputs that do not match."""
    rise = np.asarray(p_rise, dtype=np.float64)
    fall = np.asarray(p_fall, dtype=np.float64)
    if rise.ndim != 1 or fall.ndim != 1 or rise.size != fall.size:
        raise ValueError(
            "the rises and the falls must each be one-dimensional and of one length, "
            f"got shapes {rise.shape} and {fall.shape}"
        )
    adjusted = holm(np.column_stack([rise, fall]).reshape(-1), q).reshape(-1, 2)
    return adjusted[:, 0].copy(), adjusted[:, 1].copy()


def aalen_johansen(t: NDArray[Any], outcome: NDArray[Any], events: Sequence[str]) -> CIFCurve:
    """The Aalen-Johansen cumulative incidence of each of ``events`` when several compete: times
    ``t`` and how each ended. A row whose outcome is not one of ``events`` is censored at its time.
    A time that is not finite, or arrays that are not one-dimensional and of one length, are
    refused with ``ValueError``."""
    _survival._require_times(t, outcome)
    return _survival.aalen_johansen(t, outcome, events)


def logrank_test(
    t_a: NDArray[Any], observed_a: NDArray[Any], t_b: NDArray[Any], observed_b: NDArray[Any]
) -> tuple[float, float]:
    """The two-sample log-rank test of the cause-specific hazard: times and whether each ended
    in the event, for each run. The chi-square statistic with one degree of freedom and its
    p-value. A time that is not finite, or a run's times and endings that are not one-dimensional
    and of one length, are refused with ``ValueError``."""
    _survival._require_times(t_a, observed_a)
    _survival._require_times(t_b, observed_b)
    return _logrank(
        np.asarray(t_a, dtype=np.float64),
        np.asarray(observed_a, dtype=bool),
        np.asarray(t_b, dtype=np.float64),
        np.asarray(observed_b, dtype=bool),
    )


def share(k: int, n: int) -> dict[str, Any]:
    """One arm's share of a condition as every saved result carries it: ``k / n`` with its
    Wilson interval at ``WILSON_LEVEL`` and that level beside it."""
    interval = wilson(k, n)
    return {
        "value": k / n,
        "lo": interval.lo,
        "hi": interval.hi,
        "level": interval.level,
        "method": interval.method,
    }


def times_in(power: float) -> str:
    """A power in words, ``0.8`` as "4 times in 5"."""
    return _look.times_in(power)


def level_label(level: float) -> str:
    """A level as a percentage to at most three decimals."""
    if math.isnan(level):
        raise ValueError("a level must be a number")
    return _look.level_label(level)
