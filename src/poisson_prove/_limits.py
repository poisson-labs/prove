"""The detection limits: one function family for every limit Prove prints.

A condition's limit answers one question: if this condition alone had changed, from where it was,
how large a change would the flag Prove raises catch at the stated power? The flag is the row's own
test p below ``q / M`` (Benjamini-Hochberg flags any p below that whatever the other rows do, and
Holm counts it) and the change in its direction, so each limit here is computed for the test the
comparison used, at the level it is handed, by that test's exact power where one exists (Fisher,
the paired test) and by expected moments for the log-rank test.

Every limit is searched on a grid inside its room and is the smallest grid value whose power
reaches the target **and stays there** at every larger grid value (exact power is not monotone for
small samples); the grid never passes the room. A direction with no limit is null with one of four
notes: ``no room``, ``none detectable``, ``cannot be flagged``, ``no matched pairs``.

The comparison's rows (``diff``), the power gate at sweep time (``executor``), the single-run
report's design limit and the fault-line groups (``tree``) all read their numbers here.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
from numpy.typing import NDArray

from poisson_prove._level import below, edge

#: The step of every grid of changes in a share or an incidence.
GRID_STEP = 1e-4
#: The step of the log-rank search over the log of the hazard ratio.
LOG_THETA_STEP = 1e-3
#: The hazard ratio the log-rank rise's grid runs to: the room is the incidence there.
THETA_MAX = 1e6

NO_ROOM = "no room"
NONE_DETECTABLE = "none detectable"
CANNOT_BE_FLAGGED = "cannot be flagged"
NO_MATCHED_PAIRS = "no matched pairs"
#: The closed list a null limit's note is taken from.
NOTES = (NO_ROOM, NONE_DETECTABLE, CANNOT_BE_FLAGGED, NO_MATCHED_PAIRS)

#: scipy's ``fisher_exact`` counts a table as extreme as the observed one when its probability is
#: within a factor ``1 + 1e-14`` of it, which reads exact ties between tables as ties. The chances
#: below are good to about 1e-14 of themselves, so a tie is read within ``1 + 1e-12``: far above
#: that error and far below any gap between unequal tables.
_FISHER_GAMMA = 1.0 + 1e-12
#: Grid points per block when a power is evaluated over a grid, to bound the memory a large arm
#: takes (5,000 runs a side over 10,000 grid points would be a 400 MB matrix at once).
_BLOCK = 1 << 20


@dataclass(frozen=True)
class Limit:
    """One direction's limit: a number, or None with the note saying why. ``hazard_ratio`` is the
    log-rank hazard ratio at the limit, when there is one."""

    value: float | None
    note: str | None
    hazard_ratio: float | None = None


@dataclass(frozen=True)
class Limits:
    """Both directions of one row, with what they were computed from."""

    rise: Limit
    fall: Limit
    p_min: float
    test: str
    basis: str
    room_rise: float
    room_fall: float

    def one_number(self) -> tuple[float | None, str | None]:
        """The row's one ``mde`` and ``mde_note``: the larger limit when both are numbers; the
        number when the other direction has no room; else None, with the note of the direction
        that made it null (the rise's when both did; a direction with no room never does)."""
        rise, fall = self.rise, self.fall
        if rise.value is not None and fall.value is not None:
            return max(rise.value, fall.value), None
        if rise.value is not None and fall.note == NO_ROOM:
            return rise.value, None
        if fall.value is not None and rise.note == NO_ROOM:
            return fall.value, None
        if rise.value is None and rise.note != NO_ROOM:
            return None, rise.note
        if fall.value is None and fall.note != NO_ROOM:
            return None, fall.note
        return None, rise.note

    def largest_hidden(self) -> float | None:
        """The largest change the row could have hidden: over the directions with room, a
        direction's limit when it has one and its whole room when it has none, since a change the
        row cannot catch that way is at most the room. None when no direction has a limit: the row
        has no limit at all, and nothing bounds what it could have hidden but the scale itself."""
        if self.rise.value is None and self.fall.value is None:
            return None
        hidden = [
            room if limit.value is None else limit.value
            for limit, room in ((self.rise, self.room_rise), (self.fall, self.room_fall))
            if limit.note != NO_ROOM
        ]
        return max(hidden)

    def could_tell(self, threshold: float) -> tuple[bool, float | None]:
        """Whether the row could tell a change of ``threshold``: with ``T' = min(threshold, the
        larger room)``, every direction whose room is at least ``T'`` must have a limit at or below
        ``T'``. Returns whether the row could tell, and the largest limit the question read (the
        verdict limit's candidate)."""
        asked = min(threshold, max(self.room_rise, self.room_fall))
        largest: float | None = None
        for limit, room in ((self.rise, self.room_rise), (self.fall, self.room_fall)):
            if room < asked - 1e-12:
                continue
            if limit.value is None or limit.value > asked + 1e-12:
                return False, None
            largest = limit.value if largest is None else max(largest, limit.value)
        return True, largest


# ---------- the search ----------


def _grid(room: float) -> NDArray[np.float64]:
    """The multiples of the grid step from one step up to the room, never past it."""
    steps = int(math.floor(room / GRID_STEP + 1e-9))
    grid = np.arange(1, steps + 1, dtype=np.float64) * GRID_STEP
    return grid[grid <= room + 1e-15]


def _first_staying(power: NDArray[np.float64], target: float) -> int | None:
    """The first index from which the power is at or above the target at every later index."""
    if power.size == 0:
        return None
    floor_after = np.minimum.accumulate(power[::-1])[::-1]
    hits = np.nonzero(floor_after >= target)[0]
    return int(hits[0]) if hits.size else None


def _search(power: NDArray[np.float64], grid: NDArray[np.float64], target: float) -> Limit:
    index = _first_staying(power, target)
    if index is None:
        return Limit(None, NONE_DETECTABLE)
    return Limit(float(grid[index]), None)


def _search_reached(reached: NDArray[np.bool_], grid: NDArray[np.float64]) -> Limit:
    """``_search`` read from whether the power reaches the target at each grid value: the first
    index after the last value that does not."""
    short = np.nonzero(~reached)[0]
    index = 0 if short.size == 0 else int(short[-1]) + 1
    if index >= reached.size:
        return Limit(None, NONE_DETECTABLE)
    return Limit(float(grid[index]), None)


# ---------- the chances of a count of events ----------
#
# A power is a sum over the chances of each count of events in an arm, and there are two ways to
# work those out. scipy's own binomial is the reference: every limit is the one its chances give.
# Importing it (``scipy.stats``) is slow, though, and a sweep works a plan out at every start. The
# quick chances need no such import and take every base rate at once, but differ from scipy's in
# the last digits. So they decide a comparison only where that difference cannot turn it, and
# scipy's own decide the rest.

#: How far a power from the quick chances must be from the value it is compared with to decide the
#: comparison: about a hundred times the largest difference from scipy's own power measured at up
#: to ``_MEASURED_TO`` runs a side, which was 1e-11 under Fisher's test and less under the paired
#: one.
_GUARD = 1e-9
#: The most runs a side the quick chances are used for. The difference grows with the count, as the
#: rounding of the log-factorials does, and was measured up to this one. Nothing bounds a design's
#: replicates, so above it scipy's own chances work everything out.
_MEASURED_TO = 5000


@lru_cache(maxsize=64)
def _log_choose(n: int) -> NDArray[np.float64]:
    """The log of ``C(n, k)`` for each ``k`` from 0 to ``n``. Read-only: every call shares it."""
    from scipy import special

    log_factorial = special.gammaln(np.arange(n + 1) + 1.0)
    out: NDArray[np.float64] = log_factorial[n] - log_factorial - log_factorial[::-1]
    out.flags.writeable = False
    return out


def _chances(n: int, rates: float | NDArray[np.float64], exact: bool) -> NDArray[np.float64]:
    """The chance of each count of events from 0 to ``n``, a row for each rate: scipy's own when
    ``exact``, the quick ones from log-factorials otherwise."""
    p = np.clip(np.asarray(rates, dtype=np.float64), 0.0, 1.0)[..., None]
    if exact:
        from scipy import stats

        return np.asarray(stats.binom.pmf(np.arange(n + 1), n, p), dtype=np.float64)
    from scipy import special

    # xlogy and xlog1py read 0 log 0 as 0, so a rate of exactly 0 or 1 needs no case of its own.
    k = np.arange(n + 1.0)
    return np.asarray(np.exp(_log_choose(n) + special.xlogy(k, p) + special.xlog1py(n - k, -p)))


def _reaches(
    power: Callable[[bool], NDArray[np.float64]], n: int, target: float
) -> NDArray[np.bool_]:
    """Whether each value of a power reaches the target, as scipy's own chances answer it.
    ``power`` works the values out, from scipy's own chances when called with True and from the
    quick ones when called with False, and ``n`` is the largest count it takes chances of. The
    quick values answer when every one of them is more than ``_GUARD`` from the target and ``n``
    is at most ``_MEASURED_TO``."""
    if n <= _MEASURED_TO:
        quick = power(False)
        if np.all(np.abs(quick - target) > _GUARD):
            return np.asarray(quick >= target)
    return np.asarray(power(True) >= target)


# ---------- Fisher's exact test ----------


def _fisher_row(n_a: int, n_b: int, events: int) -> tuple[int, NDArray[np.float64]]:
    """Fisher's two-sided p for every table of these arm sizes with ``events`` events in all, from
    the fewest B can have, which is given first: under the hypergeometric of the margins, the sum
    over every table no more probable than the observed one, scipy's own rule (``fisher_exact``).

    Each table's chance is worked out from its neighbour's, as a share of the likeliest one's: the
    ratio of the two is one of whole numbers, so nothing here is but sums, products and quotients.
    They round alike on every machine, which a logarithm does not, and the p is within 1e-14 of
    itself at 20,000 episodes an arm."""
    fewest = max(0, events - n_a)
    b = np.arange(fewest, min(events, n_b), dtype=np.float64)
    # The chance of ``b + 1`` events in B is ``more / fewer`` times the chance of ``b``.
    more = (n_b - b) * (events - b)
    fewer = (b + 1.0) * (n_a - events + b + 1.0)
    likeliest = int(np.count_nonzero(more > fewer))
    chances = np.ones(b.size + 1, dtype=np.float64)
    chances[likeliest + 1 :] = np.cumprod(more[likeliest:] / fewer[likeliest:])
    chances[:likeliest] = np.cumprod((fewer[:likeliest] / more[:likeliest])[::-1])[::-1]
    ordered = np.sort(chances)
    cumulative = np.cumsum(ordered)
    at_most = np.searchsorted(ordered, chances * _FISHER_GAMMA, side="right")
    return fewest, cumulative[at_most - 1] / cumulative[-1]


@lru_cache(maxsize=16)
def _fisher_table(n_a: int, n_b: int) -> NDArray[np.float64]:
    """Fisher's two-sided p for every table ``(x_a, x_b)`` of these arm sizes: ``fisher_p``'s but
    for rounding, which ``_level`` allows for, so the two are never on two sides of a level."""
    table = np.empty((n_a + 1, n_b + 1), dtype=np.float64)
    for events in range(n_a + n_b + 1):
        fewest, p = _fisher_row(n_a, n_b, events)
        x_b = np.arange(fewest, fewest + p.size)
        table[events - x_b, x_b] = p
    return table


def fisher_exact(events_a: int, n_a: int, events_b: int, n_b: int) -> tuple[float, float]:
    """scipy's exact test of one table, the odds ratio and the two-sided p: the one test the flags,
    the verdict and the fragility's own reading of its flips are made with."""
    from scipy import stats

    table = [[events_a, n_a - events_a], [events_b, n_b - events_b]]
    ratio, p = stats.fisher_exact(table, alternative="two-sided")
    return float(ratio), float(p)


def fisher_p(events_a: int, n_a: int, events_b: int, n_b: int) -> float:
    """Fisher's two-sided p of one table."""
    return fisher_exact(events_a, n_a, events_b, n_b)[1]


def fisher_p_min(n_a: int, n_b: int) -> float:
    """The smallest p Fisher's test can give these arm sizes: every run of one arm with the
    event and none of the other."""
    # ``n_a`` events with none in B, the fewest B can have, and ``n_b`` with none in A, the most.
    return float(min(_fisher_row(n_a, n_b, n_a)[1][0], _fisher_row(n_a, n_b, n_b)[1][-1]))


@lru_cache(maxsize=32)
def _fisher_region(n_a: int, n_b: int, level: float, rise: bool) -> NDArray[np.bool_]:
    """Every table whose p is below the level and whose B share moved the given way."""
    xa = np.arange(n_a + 1)[:, None]
    xb = np.arange(n_b + 1)[None, :]
    moved = (xb * n_a > xa * n_b) if rise else (xb * n_a < xa * n_b)
    return (_fisher_table(n_a, n_b) < edge(level)) & moved


def _fisher_weights(
    p_a: float | NDArray[np.float64], n_a: int, n_b: int, level: float, rise: bool, exact: bool
) -> NDArray[np.float64]:
    """For each count of events in B, the chance over A ~ Binomial(n_a, p_a) that the table is in
    the rejection region, a row for each share when ``p_a`` holds several; summed in blocks of A's
    counts so a large arm stays small in memory. ``exact`` is ``_chances``'s."""
    region = _fisher_region(n_a, n_b, level, rise)
    pmf_a = _chances(n_a, p_a, exact)
    weights = np.zeros((*pmf_a.shape[:-1], n_b + 1), dtype=np.float64)
    block = max(1, _BLOCK // (n_b + 1))
    for start in range(0, n_a + 1, block):
        weights += pmf_a[..., start : start + block] @ region[start : start + block]
    return weights


def _binomial_mean(
    weights: NDArray[np.float64], n: int, rates: NDArray[np.float64], exact: bool
) -> NDArray[np.float64]:
    """``E[weights[X]]`` for ``X ~ Binomial(n, rate)`` at each rate, in blocks of the rates.
    ``exact`` is ``_chances``'s."""
    out = np.empty(rates.size, dtype=np.float64)
    block = max(1, _BLOCK // (n + 1))
    for start in range(0, rates.size, block):
        out[start : start + block] = _chances(n, rates[start : start + block], exact) @ weights
    return out


def fisher_power(
    p_a: float, n_a: int, n_b: int, level: float, changes: NDArray[np.float64], rise: bool
) -> NDArray[np.float64]:
    """With A ~ Binomial(n_a, p_a) and B ~ Binomial(n_b, p_a +- change), the chance that
    Fisher's p is below the level and B's share moved the way of the change, from scipy's own
    chances."""
    weights = _fisher_weights(p_a, n_a, n_b, level, rise, exact=True)
    rates = p_a + changes if rise else p_a - changes
    return _binomial_mean(weights, n_b, np.asarray(rates, dtype=np.float64), exact=True)


def _never_falls(weights: NDArray[np.float64], rise: bool, slack: float) -> bool:
    """Whether the chance of rejecting only grows as B's count moves the way of the change, a step
    back of up to ``slack`` read as rounding."""
    return bool(np.all((np.diff(weights) if rise else -np.diff(weights)) >= -slack))


class _FisherFrom:
    """Fisher's test from one share of A's, asked about many changes in B's. What the change does
    not enter, the weights of B's counts, is worked out once for each kind of chances, and only
    when it is needed: scipy's own import ``scipy.stats``."""

    def __init__(self, p_a: float, n_a: int, n_b: int, level: float, rise: bool) -> None:
        self._p_a, self._n_a, self._n_b, self._level, self._rise = p_a, n_a, n_b, level, rise
        #: Chances of both arms' counts enter the power, so the larger arm is the one the quick
        #: chances must have been measured at.
        self._largest = max(n_a, n_b)
        self._weights: dict[bool, NDArray[np.float64]] = {}

    def _weights_of(self, exact: bool) -> NDArray[np.float64]:
        if exact not in self._weights:
            self._weights[exact] = _fisher_weights(
                self._p_a, self._n_a, self._n_b, self._level, self._rise, exact
            )
        return self._weights[exact]

    def never_falls(self, slack: float) -> bool:
        """``_never_falls`` of the weights, the quick ones where the count allows them."""
        exact = self._largest > _MEASURED_TO
        return _never_falls(self._weights_of(exact), self._rise, slack)

    def reaches(self, changes: NDArray[np.float64], target: float) -> NDArray[np.bool_]:
        """Whether the power reaches the target at each change."""
        rates = self._p_a + changes if self._rise else self._p_a - changes
        return _reaches(
            lambda exact: _binomial_mean(self._weights_of(exact), self._n_b, rates, exact),
            self._largest,
            target,
        )


def _fisher_search(
    p_a: float,
    n_a: int,
    n_b: int,
    level: float,
    grid: NDArray[np.float64],
    rise: bool,
    target: float,
) -> Limit:
    """The Fisher limit on a grid. When the rejection region only grows as B's count moves the
    way of the change, the power is monotone in the change (a binomial mean of a monotone
    function is monotone in its rate), so the first grid point that reaches the target stays and
    a bisection finds it; otherwise every grid point is evaluated."""
    fisher = _FisherFrom(p_a, n_a, n_b, level, rise)
    if not fisher.never_falls(1e-15):
        return _search_reached(fisher.reaches(grid, target), grid)
    if grid.size == 0 or not fisher.reaches(grid[-1:], target)[0]:
        return Limit(None, NONE_DETECTABLE)
    lo, hi = 0, grid.size - 1
    while lo < hi:
        middle = (lo + hi) // 2
        if fisher.reaches(grid[middle : middle + 1], target)[0]:
            hi = middle
        else:
            lo = middle + 1
    return Limit(float(grid[lo]), None)


@lru_cache(maxsize=1 << 16)
def fisher_limits(events_a: int, n_a: int, n_b: int, level: float, power: float) -> Limits:
    """A condition's limits under Fisher's test, from A's ``events_a`` of ``n_a`` against an arm B
    of ``n_b``, at the level the flag applies to the row. An arm of size 0 is refused."""
    if n_a < 1 or n_b < 1:
        raise ValueError(f"both arms must have a size above 0, got {n_a} and {n_b}")
    p_a = events_a / n_a
    p_min = fisher_p_min(n_a, n_b)
    found = []
    for rise, room in ((True, 1.0 - p_a), (False, p_a)):
        grid = _grid(room)
        if grid.size == 0:
            found.append(Limit(None, NO_ROOM))
        elif not below(p_min, level):
            found.append(Limit(None, CANNOT_BE_FLAGGED))
        else:
            found.append(_fisher_search(p_a, n_a, n_b, level, grid, rise, power))
    return Limits(found[0], found[1], p_min, "fisher", "test", 1.0 - p_a, p_a)


# ---------- the paired test ----------


def paired_p(only_a: int, only_b: int) -> float:
    """The exact paired p ``diff`` computes: a two-sided binomial test of the smaller discordant
    count at one half (twice its lower tail, at most 1)."""
    from scipy import stats

    discordant = only_a + only_b
    if discordant == 0:
        return 1.0
    return float(min(1.0, 2.0 * stats.binom.cdf(min(only_a, only_b), discordant, 0.5)))


def paired_p_min(pairs: int) -> float:
    """The smallest paired p over ``pairs`` matched pairs: every pair discordant one way."""
    return float(min(1.0, 2.0 * 0.5**pairs)) if pairs > 0 else 1.0


@lru_cache(maxsize=256)
def _paired_critical(pairs: int, level: float) -> NDArray[np.int64]:
    """For each count of discordant pairs ``d``, the smallest larger count whose paired p is
    below the level (``d + 1`` when none is). Read-only: the gate, the rows and a run's baseline
    figure share it.

    The p of a smaller count ``j`` is ``2 (C(d, 0) + ... + C(d, j)) / 2**d``. The sums are whole
    numbers and the level's edge is the exact fraction its float stands for, so the comparison has
    no rounding, at any count or level. The smaller counts whose p is below the level are the first
    ``counts`` of them, from 0 up. One more discordant pair lowers the p of each and lets in one
    more at most, so a single walk over ``d`` finds them all."""
    numerator, denominator = float(edge(level)).as_integer_ratio()
    critical = np.empty(pairs + 1, dtype=np.int64)
    # At each d: tail is C(d, 0) + ... + C(d, counts - 1), and following is C(d, counts).
    counts, tail, following = 0, 0, 1
    for d in range(pairs + 1):
        if 2 * counts < d and 2 * (tail + following) * denominator < numerator << d:
            tail += following
            following = following * (d - counts) // (counts + 1)
            counts += 1
        critical[d] = d + 1 - counts
        # To d + 1 by Pascal's rule, C(d + 1, j) = C(d, j - 1) + C(d, j).
        last = following * counts // (d + 1 - counts)  # C(d, counts - 1)
        tail, following = 2 * tail - last, following + last
    critical.flags.writeable = False
    return critical


def paired_power(
    p_a: float | NDArray[np.float64],
    pairs: int,
    level: float,
    changes: NDArray[np.float64],
    rise: bool,
    exact: bool = True,
) -> NDArray[np.float64]:
    """The two arms independent within a pair at A's share (one share, or one for each change),
    B's moved by the change; the chance that the paired p is below the level and the larger
    discordant count is the direction's. The pairs' multinomial is enumerated through the
    discordant total. ``exact`` is ``_chances``'s, and the tails of the direction's count go with
    it."""
    if exact:
        from scipy import stats

        upper_tail = stats.binom.sf
    else:
        from scipy import special

        upper_tail = special.bdtrc

    changes = np.asarray(changes, dtype=np.float64)
    if rise:
        only_b = (1.0 - p_a) * (p_a + changes)
        only_a = p_a * (1.0 - p_a - changes)
    else:
        only_b = (1.0 - p_a) * (p_a - changes)
        only_a = p_a * (1.0 - p_a + changes)
    only_a, only_b = np.clip(only_a, 0.0, 1.0), np.clip(only_b, 0.0, 1.0)
    discordant = np.clip(only_a + only_b, 0.0, 1.0)
    toward = only_b if rise else only_a
    share = np.divide(toward, discordant, out=np.zeros_like(discordant), where=discordant > 0)
    critical = _paired_critical(pairs, level)
    totals = np.arange(pairs + 1)
    out = np.empty(changes.size, dtype=np.float64)
    block = max(1, _BLOCK // (pairs + 1))
    for start in range(0, changes.size, block):
        stop = start + block
        p_total = _chances(pairs, discordant[start:stop], exact)
        p_tail = upper_tail(critical[None, :] - 1, totals[None, :], share[start:stop, None])
        p_tail[:, critical > totals] = 0.0
        out[start:stop] = np.sum(p_total * p_tail, axis=1)
    return out


#: How far from the target the quick paired power must fall before its side of the target is
#: taken without ``paired_power``: a million times the largest difference between the two
#: measured on 200 to 2,000 pairs (about 1e-12).
_PAIRED_GUARD = 1e-6


def _paired_power_quick(
    p_a: float, pairs: int, level: float, changes: NDArray[np.float64], rise: bool
) -> tuple[NDArray[np.float64], NDArray[np.bool_]]:
    """``paired_power`` by a walk over the discordant total instead of a binomial tail per total:
    the chance of the direction's count reaching its critical value at ``d + 1`` pairs is the
    chance at ``d`` plus the share times the chance of being one short, and moving the critical
    value adds or takes one probability. Returns the power and where it may be read (both
    shares strictly between 0 and 1, and finite); elsewhere only ``paired_power`` decides."""
    from scipy import special

    changes = np.asarray(changes, dtype=np.float64)
    if rise:
        only_b = (1.0 - p_a) * (p_a + changes)
        only_a = p_a * (1.0 - p_a - changes)
    else:
        only_b = (1.0 - p_a) * (p_a - changes)
        only_a = p_a * (1.0 - p_a + changes)
    only_a, only_b = np.clip(only_a, 0.0, 1.0), np.clip(only_b, 0.0, 1.0)
    discordant = np.clip(only_a + only_b, 0.0, 1.0)
    toward = only_b if rise else only_a
    share = np.divide(toward, discordant, out=np.zeros_like(discordant), where=discordant > 0)
    usable = (discordant > 0) & (discordant < 1) & (share > 0) & (share < 1)
    d_, s_ = np.where(usable, discordant, 0.5), np.where(usable, share, 0.5)
    log_d, log_not_d = np.log(d_), np.log1p(-d_)
    log_s, log_not_s = np.log(s_), np.log1p(-s_)
    log_fact = special.gammaln(np.arange(pairs + 1, dtype=np.float64) + 1.0)
    critical = _paired_critical(pairs, level)

    def chance(total: int, count: int) -> NDArray[np.float64]:
        """The chance of exactly ``count`` toward the direction among ``total`` discordant."""
        out: NDArray[np.float64] = np.exp(
            log_fact[total]
            - log_fact[count]
            - log_fact[total - count]
            + count * log_s
            + (total - count) * log_not_s
        )
        return out

    power = np.zeros_like(changes)
    reach: NDArray[np.float64] | None = None
    at = 0
    for total in range(pairs + 1):
        needed = int(critical[total])
        if needed > total:
            reach = None
            continue
        if reach is None:
            reach = np.zeros_like(changes)
            for count in range(needed, total + 1):
                reach = reach + chance(total, count)
        else:
            if at >= 1:
                reach = reach + s_ * chance(total - 1, at - 1)
            while at < needed:
                reach = reach - chance(total, at)
                at += 1
            while at > needed:
                at -= 1
                reach = reach + chance(total, at)
        at = needed
        weight = np.exp(
            log_fact[pairs]
            - log_fact[total]
            - log_fact[pairs - total]
            + total * log_d
            + (pairs - total) * log_not_d
        )
        power += weight * reach
    return power, usable & np.isfinite(power)


def _paired_reaches(
    p_a: float, pairs: int, level: float, grid: NDArray[np.float64], rise: bool, target: float
) -> NDArray[np.bool_]:
    """Whether ``paired_power`` reaches ``target`` at each grid value, the same answer at every
    value: the walk's power answers where it is more than ``_PAIRED_GUARD`` from the target, and
    ``paired_power`` itself, over those values alone and by ``_reaches``'s rule, everywhere else."""
    quick, usable = _paired_power_quick(p_a, pairs, level, grid, rise)
    reached = quick >= target
    unsure = ~usable | (np.abs(quick - target) <= _PAIRED_GUARD)
    if unsure.any():
        near = grid[unsure]
        reached[unsure] = _reaches(
            lambda exact: paired_power(p_a, pairs, level, near, rise, exact), pairs, target
        )
    return reached


@lru_cache(maxsize=1 << 16)
def paired_limits(events_a: int, pairs: int, level: float, power: float) -> Limits:
    """A condition's limits under the paired test, from A's ``events_a`` events over its
    ``pairs`` matched pairs. With no matched pair there is no limit either way."""
    if pairs == 0:
        none = Limit(None, NO_MATCHED_PAIRS)
        return Limits(none, none, 1.0, "mcnemar", "test", 0.0, 0.0)
    p_a = events_a / pairs
    p_min = paired_p_min(pairs)
    found = []
    for rise, room in ((True, 1.0 - p_a), (False, p_a)):
        grid = _grid(room)
        if grid.size == 0:
            found.append(Limit(None, NO_ROOM))
        elif not below(p_min, level):
            found.append(Limit(None, CANNOT_BE_FLAGGED))
        else:
            reached = _paired_reaches(p_a, pairs, level, grid, rise, power)
            found.append(_search_reached(reached, grid))
    return Limits(found[0], found[1], p_min, "mcnemar", "test", 1.0 - p_a, p_a)


# ---------- named: the row's test and the gate's on one first run ----------


@lru_cache(maxsize=512)
def _rise_from(pairs: int, level: float) -> NDArray[np.int64]:
    """For each count ``n10`` of pairs where the first run alone had the event: the smallest
    count ``n01`` the other way at which the one-sided paired p for a rise is below half the
    level, which is the two-sided p below the level with the larger count the rise's.
    ``pairs + 1`` where no count within the pairs does it."""
    from scipy import stats

    first = np.full(pairs + 1, pairs + 1, dtype=np.int64)
    for n10 in range(pairs + 1):
        n01 = np.arange(n10 + 1, pairs - n10 + 1)
        if n01.size == 0:
            break
        below = np.nonzero(stats.binom.cdf(n10, n01 + n10, 0.5) < edge(level / 2.0))[0]
        if below.size:
            first[n10] = int(n01[below[0]])
    return first


#: The chance of a count of first-run pairs without the event below which that count is left out
#: of a naming power: all of them together are under 1e-14 of it at 10,000 pairs.
_NAMING_NEGLIGIBLE = 1e-18


def _named_rise(
    p_a: float, pairs: int, level_row: float, level_gate: float | None, change: float
) -> float:
    """The chance that a rise of ``change`` from the share ``p_a`` is caught by the row's test
    at ``level_row`` and, when there is a gate level, by the gate's test at ``level_gate`` too.

    The first run is one run, compared twice: with the run the row reads and with the run the
    gate reads, each carrying the change and each independent of the first within a pair. Given
    the ``n0`` pairs where the first run had no event, the two comparisons are independent, so
    their chances multiply there; the sum is over ``n0``, binomial at ``1 - p_a``. Within a
    comparison the pairs gaining the event are binomial among the ``n0`` at the moved share, and
    the pairs losing it binomial among the rest."""
    from scipy import stats

    without = np.arange(pairs + 1)
    weight = stats.binom.pmf(without, pairs, 1.0 - p_a)
    keep = weight > _NAMING_NEGLIGIBLE
    without, weight = without[keep], weight[keep]
    moved = min(1.0, max(0.0, p_a + change))
    counts = np.arange(pairs + 1)
    gaining = stats.binom.pmf(counts[None, :], without[:, None], moved)
    losing = stats.binom.pmf(counts[None, :], (pairs - without)[:, None], 1.0 - moved)
    # at_least[i, a] is the chance of a or more gaining pairs; the last column, for a count past
    # the pairs, is 0. Summed from the far end, so a small tail keeps its precision.
    at_least = np.zeros((without.size, pairs + 2), dtype=np.float64)
    at_least[:, : pairs + 1] = np.cumsum(gaining[:, ::-1], axis=1)[:, ::-1]

    def caught(level: float) -> NDArray[np.float64]:
        out: NDArray[np.float64] = np.sum(losing * at_least[:, _rise_from(pairs, level)], axis=1)
        return out

    chance = caught(level_row)
    if level_gate is not None:
        chance = chance * caught(level_gate)
    return float(min(1.0, weight @ chance))


def naming_power(
    p_a: float,
    pairs: int,
    level_row: float,
    level_gate: float | None,
    changes: NDArray[np.float64],
    rise: bool,
) -> NDArray[np.float64]:
    """The chance that a change is named, at each of ``changes``: that the row's paired p is
    below ``level_row`` in the direction and that the gate's comparison, of the same first run
    with another run carrying the same change, is below ``level_gate`` in that direction too.
    The arms are independent within a pair at A's share ``p_a``. With ``level_gate`` None it is
    the row's power alone, the number ``paired_power`` gives. A fall from ``p_a`` is the rise of
    the event's absence from ``1 - p_a``, and is computed as that."""
    values = np.asarray(changes, dtype=np.float64)
    start = p_a if rise else 1.0 - p_a
    flat = [_named_rise(start, pairs, level_row, level_gate, float(c)) for c in values.reshape(-1)]
    return np.array(flat, dtype=np.float64).reshape(values.shape)


def _naming_search(
    start: float, pairs: int, level_row: float, level_gate: float, power: float
) -> Limit:
    """The smallest grid value of a rise from ``start`` whose naming power reaches the target.
    The power never falls as the change grows (given the first run, a larger change moves pairs
    toward the direction in both comparisons and the tests reject on more of them), so the
    smallest value that reaches the target also stays there, and it is found by halving."""
    grid = _grid(1.0 - start)

    def reaches(index: int) -> bool:
        return _named_rise(start, pairs, level_row, level_gate, float(grid[index])) >= power

    if not reaches(grid.size - 1):
        return Limit(None, NONE_DETECTABLE)
    short, enough = -1, grid.size - 1
    while enough - short > 1:
        middle = (short + enough) // 2
        if reaches(middle):
            enough = middle
        else:
            short = middle
    return Limit(float(grid[enough]), None)


@lru_cache(maxsize=1 << 16)
def naming_limits(
    events_a: int, pairs: int, level_row: float, level_gate: float | None, power: float
) -> Limits:
    """A condition's limits for a change to be named: the smallest change the row's test and the
    gate's both catch at the stated power, from A's ``events_a`` events over its ``pairs``
    matched pairs. With ``level_gate`` None there is no gate to pass and these are
    ``paired_limits``. A level that so few pairs can never get below, the row's or the gate's, is
    ``cannot be flagged``."""
    if level_gate is None:
        return paired_limits(events_a, pairs, level_row, power)
    if pairs == 0:
        none = Limit(None, NO_MATCHED_PAIRS)
        return Limits(none, none, 1.0, "mcnemar", "test", 0.0, 0.0)
    p_a = events_a / pairs
    p_min = paired_p_min(pairs)
    found = []
    for start in (p_a, 1.0 - p_a):
        if _grid(1.0 - start).size == 0:
            found.append(Limit(None, NO_ROOM))
        elif not (below(p_min, level_row) and below(p_min, level_gate)):
            found.append(Limit(None, CANNOT_BE_FLAGGED))
        else:
            found.append(_naming_search(start, pairs, level_row, level_gate, power))
    return Limits(found[0], found[1], p_min, "mcnemar", "test", 1.0 - p_a, p_a)


@dataclass(frozen=True)
class SizeCheck:
    """What ``size_check`` found for one number of pairs: whether it passes, the lowest power
    over the shares it read, and the count of events of the share that power was found at."""

    passes: bool
    lowest_power: float
    at_events: int


def size_check(
    pairs: int,
    *,
    rows_per_candidate: int,
    candidates: int,
    accepted_change: float,
    level: float,
    power: float,
    by: str,
    ceiling: float | None = None,
) -> SizeCheck:
    """Whether ``pairs`` matched pairs a condition are enough: whether a rise of exactly
    ``accepted_change`` is caught at ``power`` from every share ``k / pairs`` that has room for
    it (and is at most ``ceiling``, when one is given). The row's level is ``level`` over
    ``candidates * rows_per_candidate``. ``by`` says which chance is read: ``"naming"``, the
    row's test and the gate's together (the gate's level is ``level`` over
    ``rows_per_candidate``), or ``"row"``, the row's test alone; with one candidate the two are
    one check. The lowest power decides, and where two shares tie it is reported at the lower.
    A fall has the power of the rise from the mirrored share, so the answer holds for falls."""
    if by not in ("naming", "row"):
        raise ValueError(f'by must be "naming" or "row", got {by!r}')
    if pairs < 1:
        raise ValueError(f"pairs must be at least 1, got {pairs}")
    level_row = level / (candidates * rows_per_candidate)
    level_gate = level / rows_per_candidate if by == "naming" and candidates > 1 else None
    change = np.array([accepted_change], dtype=np.float64)
    lowest, at_events = math.inf, 0
    for events in range(pairs + 1):
        share = events / pairs
        if share > 1.0 - accepted_change + 1e-12:
            break
        if ceiling is not None and share > ceiling + 1e-12:
            break
        found = float(naming_power(share, pairs, level_row, level_gate, change, True)[0])
        if found < lowest - 1e-12:
            lowest, at_events = found, events
    return SizeCheck(passes=bool(lowest >= power), lowest_power=float(lowest), at_events=at_events)


# ---------- the log-rank test ----------


@dataclass(frozen=True)
class _Template:
    """Arm A's risk set at each of its distinct times: at risk, events, other endings."""

    at_risk: NDArray[np.float64]
    events: NDArray[np.float64]
    other: NDArray[np.float64]
    n: int

    @classmethod
    def of(cls, t: NDArray[np.float64], event: NDArray[np.bool_]) -> _Template:
        times, index = np.unique(t, return_inverse=True)
        events = np.bincount(index, weights=event.astype(np.float64), minlength=times.size).astype(
            np.float64
        )
        ended = np.bincount(index, minlength=times.size).astype(np.float64)
        at_risk = np.cumsum(ended[::-1])[::-1]
        return cls(at_risk=at_risk, events=events, other=ended - events, n=int(t.size))


def _logrank_moments(
    template: _Template, n_b: int, theta: NDArray[np.float64], level: float
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """For each hazard ratio: (the power, B's incidence at the horizon).

    At each of A's times B's hazard of the event is ``1 - (1 - h_A)^theta``, B's other endings
    take A's share of other endings among the runs that did not have the event, and the expected
    counts at risk follow. The power is Lakatos's expected moments for A's observed minus
    expected events with Prove's log-rank variance at the expected counts."""
    from scipy import stats

    z = float(stats.norm.isf(level / 2.0))
    at_risk_b = np.full(theta.shape, float(n_b))
    mean = np.zeros_like(at_risk_b)
    variance = np.zeros_like(at_risk_b)
    incidence_b = np.zeros_like(at_risk_b)
    for at_risk_a, events_a, other_a in zip(
        template.at_risk, template.events, template.other, strict=True
    ):
        hazard = events_a / at_risk_a
        events_b = at_risk_b * (1.0 - (1.0 - hazard) ** theta)
        survivors_a = at_risk_a - events_a
        other_b = (at_risk_b - events_b) * (other_a / survivors_a if survivors_a > 0 else 0.0)
        at_risk = at_risk_a + at_risk_b
        events = events_a + events_b
        live = events > 0
        mean += np.where(live, events_a - at_risk_a * events / at_risk, 0.0)
        variance += np.where(
            live & (at_risk > 1),
            at_risk_a
            * at_risk_b
            * events
            * (at_risk - events)
            / (at_risk * at_risk * np.maximum(at_risk - 1.0, 1.0)),
            0.0,
        )
        incidence_b += events_b / n_b
        at_risk_b = at_risk_b - events_b - other_b
    with np.errstate(divide="ignore", invalid="ignore"):
        power = np.where(variance > 0, stats.norm.cdf(np.abs(mean) / np.sqrt(variance) - z), 0.0)
    return power, incidence_b


def _logrank_p(
    t_a: NDArray[np.float64],
    o_a: NDArray[np.bool_],
    t_b: NDArray[np.float64],
    o_b: NDArray[np.bool_],
) -> float:
    from poisson_prove.diff import _logrank

    return _logrank(t_a, o_a, t_b, o_b)[1]


@lru_cache(maxsize=1024)
def logrank_p_min(n_a: int, n_b: int) -> float:
    """The smallest log-rank p for these arm sizes, an asymptotic value: every run of one arm
    has the event at the first time while every run of the other reaches the horizon."""
    first, last = 0.0, 1.0

    def p(n_event: int, n_quiet: int) -> float:
        return _logrank_p(
            np.full(n_quiet, last),
            np.zeros(n_quiet, bool),
            np.full(n_event, first),
            np.ones(n_event, bool),
        )

    return float(min(p(n_b, n_a), p(n_a, n_b)))


@lru_cache(maxsize=1024)
def _zero_baseline_threshold(at_risk_a: int, at_risk_b: int, level: float) -> int | None:
    """The zero-baseline threshold ``k*``: the fewest events in B, all at the horizon among its
    runs at risk there, whose log-rank p against A's runs at risk there (none with the event) is
    below the level."""
    horizon = 1.0
    t_a, o_a = np.full(at_risk_a, horizon), np.zeros(at_risk_a, bool)
    t_b = np.full(at_risk_b, horizon)
    for k in range(1, at_risk_b + 1):
        if below(_logrank_p(t_a, o_a, t_b, np.arange(at_risk_b) < k), level):
            return k
    return None


def logrank_limits(
    t_a: NDArray[np.float64],
    o_a: NDArray[np.bool_],
    n_b: int,
    horizon: float,
    level: float,
    power: float,
) -> Limits:
    """A condition's limits under the log-rank test, read from arm A's risk set.

    The rise searches ``log theta`` upward to ``THETA_MAX`` and the fall downward to its inverse,
    each grid point turned into the change it makes to the incidence at the horizon; every limit
    is at least one grid step of incidence. Where A's hazard reaches 1 at a time no theta lowers
    B's there, so a fall the mapping cannot reach is ``none detectable``. With no event in A
    the limit uses log-rank's own threshold for events at the horizon."""
    n_a = int(t_a.size)
    p_min = logrank_p_min(n_a, n_b)
    flaggable = below(p_min, level)
    if not o_a.any():
        return _zero_baseline_limits(t_a, n_b, horizon, level, power, p_min, flaggable)
    template = _Template.of(t_a, o_a)
    incidence_a = float(template.events.sum()) / n_a
    steps = np.arange(1, int(math.floor(math.log(THETA_MAX) / LOG_THETA_STEP)) + 1)
    found = []
    rooms = []
    for rise in (True, False):
        theta = np.exp(steps * LOG_THETA_STEP) if rise else np.exp(-steps * LOG_THETA_STEP)
        powers, incidence_b = _logrank_moments(template, n_b, theta, level)
        change = incidence_b - incidence_a if rise else incidence_a - incidence_b
        room = float(change[-1]) if rise else incidence_a
        rooms.append(room)
        if room < GRID_STEP - 1e-12:
            found.append(Limit(None, NO_ROOM))
            continue
        if not flaggable:
            # A direction with no room says so even when nothing can be flagged.
            found.append(Limit(None, CANNOT_BE_FLAGGED))
            continue
        reachable = change >= GRID_STEP - 1e-12
        index = _first_staying(powers[reachable], power) if reachable.any() else None
        if index is None:
            found.append(Limit(None, NONE_DETECTABLE))
            continue
        at = int(np.nonzero(reachable)[0][index])
        found.append(Limit(float(change[at]), None, float(theta[at]) if rise else None))
    return Limits(found[0], found[1], p_min, "logrank", "test", rooms[0], rooms[1])


def _zero_baseline_limits(
    t_a: NDArray[np.float64],
    n_b: int,
    horizon: float,
    level: float,
    power: float,
    p_min: float,
    flaggable: bool,
) -> Limits:
    """The log-rank limits with no event in A: B's events placed at the horizon against A's runs
    at risk there, B's at risk ``r_b = n_b r_a / n_a`` rounded; the power at a change is ``P(K >=
    k*)`` with ``K ~ Binomial(r_b, change n_b / r_b)`` up to the rise's room ``r_b / n_b``. No
    ``k*`` means no rise (its power is 0 under the model), though an earlier event could still be
    flagged."""
    from scipy import stats

    n_a = int(t_a.size)
    at_risk_a = int(np.sum(t_a >= horizon))
    at_risk_b = int(math.floor(n_b * at_risk_a / n_a + 0.5))
    room = at_risk_b / n_b
    grid = _grid(room)
    k_star = (
        _zero_baseline_threshold(at_risk_a, at_risk_b, level)
        if flaggable and at_risk_a and grid.size
        else None
    )
    if grid.size == 0:
        rise = Limit(None, NO_ROOM)
    elif not flaggable:
        rise = Limit(None, CANNOT_BE_FLAGGED)
    elif k_star is None:
        rise = Limit(None, NONE_DETECTABLE)
    else:
        powers = stats.binom.sf(k_star - 1, at_risk_b, np.clip(grid * n_b / at_risk_b, 0.0, 1.0))
        rise = _search(powers, grid, power)
    return Limits(rise, Limit(None, NO_ROOM), p_min, "logrank", "zero baseline", room, 0.0)


# ---------- what a design can flag ----------


def together_needed(p_mins: Sequence[float], q: float, family: int) -> int | None:
    """The fewest rows that, all at their extremes together, Benjamini-Hochberg would
    flag: the smallest ``k`` whose ``k``-th smallest ``p_min`` is below ``q k / M``."""
    for k, p in enumerate(sorted(p_mins), start=1):
        if below(p, q * k / family):
            return k
    return None


@lru_cache(maxsize=1024)
def replicates_for_lone_flag(test: str, level: float) -> int | None:
    """The smallest equal number of runs a side at which a lone condition could be
    flagged at all under ``test``."""

    def smallest(n: int) -> float:
        if test == "mcnemar":
            return paired_p_min(n)
        return fisher_p_min(n, n) if test == "fisher" else logrank_p_min(n, n)

    for n in range(1, 100_000):
        if below(smallest(n), level):
            return n
    return None


# ---------- the power gate ----------

#: The gate's grid of base rates.
_BASE_RATES = np.round(np.arange(0.0, 1.0 + 1e-9, 0.005), 3)
#: The base rates ``_largest_limit`` reads first: near enough to any other that few of the rest
#: have a larger limit than the largest of these.
_FIRST_READ = 0.05


@dataclass(frozen=True)
class Design:
    """The gate's reading of a design: its limit at its worst base rate, the one with the largest,
    and whether it passes. The limit is the design's own; the accepted change decides only whether
    it passes."""

    mde: float | None
    base_rate: float
    direction: str
    test: str
    level: float
    family: int
    conditions: int
    events: int
    q: float
    power: float
    flaggable: bool
    p_min: float
    worst_power: float
    passes: bool
    #: Whether this count's own reading reaches the power. Under Fisher's reading ``passes`` asks
    #: more: that every larger count reaches it too.
    passes_alone: bool = True
    #: The first larger count whose own reading falls short, for a count that reaches the power
    #: alone and is refused for it; None otherwise.
    refused_above: int | None = None

    def record(self) -> dict[str, Any]:
        """What the manifest records as ``design_mde``."""
        keys = (
            "mde",
            "base_rate",
            "direction",
            "test",
            "level",
            "family",
            "conditions",
            "events",
            "q",
            "power",
            "flaggable",
        )
        return {key: getattr(self, key) for key in keys}


def _power_at(
    base: float, n_a: int, n_b: int, level: float, change: float, test: str, rise: bool
) -> float:
    changes = np.array([change])
    if test == "mcnemar":
        return float(paired_power(base, min(n_a, n_b), level, changes, rise)[0])
    return float(fisher_power(base, n_a, n_b, level, changes, rise)[0])


#: How far above the target a count's worst power must be before the larger counts are no longer
#: read, as a multiple of 1 / sqrt(N). Fisher's power saws as replicates are added, each tooth a
#: one-step move of the counts the test rejects, so a fall is of the order 1 / sqrt(N); the largest
#: fall from any count to any larger one, over the designs measured (1 to 100 tests, accepted
#: changes of 0.1 to 0.5), was 0.36 / sqrt(N). The margin is twice that.
_HOLD_MARGIN = 0.75
#: The margin is above 1 for every N under (_HOLD_MARGIN / (1 - power)) ** 2, and a power is never
#: above 1: at a target of 0.99 that is 5,625 runs a side, each count an exact table larger than
#: the last. So the read also ends at a count whose worst power closes this part of what the target
#: leaves to 1, which every target under 1 reaches. At the gate's 0.8 that is 0.99, which the
#: margin asks for only under 16 runs a side.
_HOLD_REACH = 0.95


def _hold_target(power: float, n: int) -> float:
    """The worst power at ``n`` runs a side past which the larger counts are no longer read: the
    target and the margin, or the target and ``_HOLD_REACH`` of what it leaves to 1 where the
    margin asks for more. Under 1 for every target under 1."""
    return min(power + _HOLD_MARGIN / math.sqrt(n), power + _HOLD_REACH * (1.0 - power))


@lru_cache(maxsize=1 << 12)
def _worst(
    n_a: int, n_b: int, level: float, change: float, test: str, flaggable: bool
) -> tuple[float, float, bool]:
    """The lowest power at exactly ``change`` over the base rates with room for it, with a base
    rate and direction it is at. The power is ``_worst_exact``'s to about 1e-11, from the quick
    chances and every base rate at once; a caller that compares it with a value within ``_GUARD``
    asks ``_worst_exact``.

    Only rises are worked out: a fall from a rate is the rise of the event's absence from one minus
    it, with the same power, and the grid of base rates is the same from both ends. That needs the
    tables that reject a fall to be the mirror of those that reject a rise (``_mirrored``).
    ``_worst_exact`` answers where they are not, where the count is above ``_MEASURED_TO`` and
    where nothing can be flagged."""
    pairs = min(n_a, n_b)
    # The paired test takes chances of its pairs alone, Fisher's of both arms' counts.
    largest = pairs if test == "mcnemar" else max(n_a, n_b)
    if not flaggable or largest > _MEASURED_TO:
        return _worst_exact(n_a, n_b, level, change, test, flaggable)
    if test != "mcnemar" and not _mirrored(n_a, n_b, level):
        return _worst_exact(n_a, n_b, level, change, test, flaggable)
    bases = _BASE_RATES[_BASE_RATES <= 1.0 - change + 1e-9]
    if test == "mcnemar":
        changes = np.full(bases.size, change)
        powers = paired_power(bases, pairs, level, changes, True, exact=False)
    else:
        weights = _fisher_weights(bases, n_a, n_b, level, True, exact=False)
        powers = np.sum(weights * _chances(n_b, bases + change, exact=False), axis=1)
    lowest = int(np.argmin(powers))
    return float(powers[lowest]), float(bases[lowest]), True


def _mirrored(n_a: int, n_b: int, level: float) -> bool:
    """Whether the tables that reject a fall are the mirror images of those that reject a rise,
    events for the lack of them. In exact arithmetic they are. A table and its mirror are added up
    in a different order, though, so their p can differ in the last digit, and a level between the
    two rejects one and not the other."""
    rises = _fisher_region(n_a, n_b, level, True)
    falls = _fisher_region(n_a, n_b, level, False)
    return np.array_equal(rises, falls[::-1, ::-1])


@lru_cache(maxsize=1 << 12)
def _worst_exact(
    n_a: int, n_b: int, level: float, change: float, test: str, flaggable: bool
) -> tuple[float, float, bool]:
    """The lowest power at exactly ``change`` over the base rates with room for it, from scipy's
    own chances and one base rate at a time, with the base rate and direction it is at: ties within
    1e-12 go to the lower base rate and a rise before a fall. The rate a design names is not this
    one but the one with the largest limit (``_largest_limit``)."""
    worst_power, worst_base, worst_rise = 2.0, 0.0, True
    if not flaggable:
        return 0.0, worst_base, worst_rise
    for base in _BASE_RATES:
        for rise in (True, False):
            if (rise and base > 1.0 - change + 1e-9) or (not rise and base < change - 1e-9):
                continue
            at = _power_at(float(base), n_a, n_b, level, change, test, rise)
            if at < worst_power - 1e-12:
                worst_power, worst_base, worst_rise = at, float(base), rise
    return worst_power, worst_base, worst_rise


@lru_cache(maxsize=1 << 12)
def _largest_limit(n_a: int, n_b: int, level: float, test: str, power: float) -> tuple[float, int]:
    """The base rate from which a design that can flag a lone condition has its largest limit, and
    that limit in grid steps; of equal limits, the one at the lowest base rate.

    Only rises are read: a fall from a rate is the rise of the event's absence from one minus it,
    with the same power and the same limit, and the grid of base rates is the same from both ends.

    A base rate from which no change is caught has no limit and is passed over. In the middle of a
    small design there are some, and they take nothing from what the limit says: such a rate leaves
    no room for a change as large as the largest limit, so that limit is the smallest change caught
    from every base rate with room for it. There is always one, since a change of 1 from 0 gives
    the smallest p the test has."""
    named, largest = 0.0, 0
    # The spread-out rates first: a rate that does not beat the largest so far costs one power.
    first = [i for i, base in enumerate(_BASE_RATES) if _is_first_read(float(base))]
    rest = [i for i, base in enumerate(_BASE_RATES) if not _is_first_read(float(base))]
    for i in (*first, *rest):
        base = float(_BASE_RATES[i])
        # A lower rate takes an equal limit; a higher one has to beat it.
        least = largest if base < named else largest + 1
        steps = _limit_in_steps(base, n_a, n_b, level, test, power, least)
        if steps is not None:
            named, largest = base, steps
    return named, largest


def _is_first_read(base: float) -> bool:
    return abs(base / _FIRST_READ - round(base / _FIRST_READ)) < 1e-6


def _limit_in_steps(
    p_a: float, n_a: int, n_b: int, level: float, test: str, target: float, least: int
) -> int | None:
    """The limit of a rise from a base rate as a count of grid steps, when it is ``least`` steps or
    more; None when it is fewer, or when there is no limit.

    Where the power never falls as the change grows, one power, a step under ``least``, answers for
    a rate whose limit is smaller, and a bisection finds a larger one. The paired power never does:
    a larger change moves pairs only toward the direction, and the test rejects every table with
    more of those and fewer of the others. Fisher's is asked (``_never_falls``), and searched whole
    where it can. The slack there is wider than ``_fisher_search``'s: at a thousand runs a side the
    chances' own rounding passes 1e-15, and a whole search costs hundreds of these."""
    grid = _grid(1.0 - p_a)
    short, enough = max(least - 1, 0), int(grid.size)
    if enough <= short:
        return None
    fisher = None if test == "mcnemar" else _FisherFrom(p_a, n_a, n_b, level, True)
    if fisher is not None and not fisher.never_falls(1e-13):
        value = _fisher_search(p_a, n_a, n_b, level, grid, True, target).value
        steps = 0 if value is None else int(round(value / GRID_STEP))
        return steps if steps >= max(least, 1) else None
    pairs = min(n_a, n_b)

    def reaches(steps: int) -> bool:
        change = grid[steps - 1 : steps]
        if fisher is not None:
            return bool(fisher.reaches(change, target)[0])
        reached = _reaches(
            lambda exact: paired_power(p_a, pairs, level, change, True, exact), pairs, target
        )
        return bool(reached[0])

    # The step under ``least`` first: it answers for most rates.
    if (short > 0 and reaches(short)) or not reaches(enough):
        return None
    while enough - short > 1:
        middle = (short + enough) // 2
        if reaches(middle):
            enough = middle
        else:
            short = middle
    return enough


def _falls_short_above(n_a: int, n_b: int, level: float, change: float, power: float) -> int | None:
    """Under Fisher's reading, the first count above ``n_b`` whose worst power at ``change`` is
    under ``power``, both arms growing together; None when the larger counts hold. Counts are read
    one by one until one falls short or one reaches ``_hold_target``: the target and
    ``_HOLD_MARGIN / sqrt(N)``, past which no larger count has been seen to fall back under it, or
    most of the way from the target to 1 where the margin asks for more than a power can be. A
    larger count has a smaller smallest p, so it stays flaggable. ``power`` is under 1 (``design``
    refuses any other), so the read ends. A worst power within ``_GUARD`` of either value is
    worked out again from scipy's own chances."""
    step = 0
    while True:
        step += 1
        more_a, more_b = n_a + step, n_b + step
        worst_power = _worst(more_a, more_b, level, change, "fisher", True)[0]
        hold = _hold_target(power, min(more_a, more_b))
        if min(abs(worst_power - power), abs(worst_power - hold)) <= _GUARD:
            worst_power = _worst_exact(more_a, more_b, level, change, "fisher", True)[0]
        if worst_power < power - 1e-12:
            return more_b
        if worst_power >= hold:
            return None


def design(
    *,
    conditions: int,
    events: int,
    n_a: int,
    n_b: int,
    threshold: float,
    q: float,
    power: float,
    test: str,
) -> Design:
    """The gate's limit: Fisher's test, or the paired test with independent arms
    under ``--pair-with``, at ``q / M`` with ``M`` the conditions times the events. A count
    reaches the power when, at every base rate on a 0.005 grid with room for a change of
    ``threshold``, the power at exactly that change reaches the target. An accepted change of 1
    passes every design.

    ``mde`` is the largest limit over every base rate on that grid, and the worst base rate the one
    it is at (``_largest_limit``). It is the smallest change caught at the target from every base
    rate with room for it, and does not depend on ``threshold``: it is the smallest accepted change
    at which the count reaches the power. None when no lone condition can be flagged.

    Under Fisher's reading a design passes when its count reaches the power and every larger count
    does (``_falls_short_above``): an exact test's power is not monotone in the replicates, and a
    design that passed while one more replicate would be refused is not one to plan on. The
    reading of the count itself is not changed by that: ``worst_power``, the worst base rate and
    ``mde`` are the count's own, so a refused count's ``mde`` can be under the accepted change,
    and ``passes_alone`` and ``refused_above`` say when that is the case. The paired reading
    showed no count that reaches the power below one that does not, and is read at its own count.

    ``power`` is above 0 and below 1, or ``ValueError``: no count reaches a power of 1, and the
    read of the larger counts could not end at one."""
    if not 0.0 < power < 1.0:
        raise ValueError(f"power must be above 0 and below 1, got {power!r}")
    family = max(1, conditions * events)
    level = q / family
    p_min = paired_p_min(min(n_a, n_b)) if test == "mcnemar" else fisher_p_min(n_a, n_b)
    flaggable = below(p_min, level)
    change = min(threshold, 1.0)
    worst_power = _worst(n_a, n_b, level, change, test, flaggable)[0]
    if abs(worst_power - power) <= _GUARD:
        # Too near the target for the quick chances to say which side of it the power is on.
        worst_power = _worst_exact(n_a, n_b, level, change, test, flaggable)[0]
    mde: float | None = None
    worst_base = 0.0
    if flaggable:
        worst_base, steps = _largest_limit(n_a, n_b, level, test, power)
        mde = float(_grid(1.0 - worst_base)[steps - 1])
    passes_alone = threshold >= 1.0 or (flaggable and worst_power >= power - 1e-12)
    refused_above: int | None = None
    if passes_alone and threshold < 1.0 and test == "fisher":
        refused_above = _falls_short_above(n_a, n_b, level, change, power)
    return Design(
        mde=mde,
        base_rate=worst_base,
        # A fall from one minus the rate has the same limit; the rise is the one named.
        direction="rise",
        test=test,
        level=level,
        family=family,
        conditions=conditions,
        events=events,
        q=q,
        power=power,
        flaggable=flaggable,
        p_min=p_min,
        worst_power=worst_power,
        passes=passes_alone and refused_above is None,
        passes_alone=passes_alone,
        refused_above=refused_above,
    )


# ---------- the fault-line groups ----------


def group_limit(
    n_a: NDArray[np.float64],
    n_b: NDArray[np.float64],
    p_a: NDArray[np.float64],
    members: NDArray[np.int64],
    *,
    alpha: float,
    groups: int,
    events: int,
    power: float,
) -> float:
    """One group's limit for one event: the smallest change ``delta`` such that, every condition
    of the group moved by ``delta`` from its own baseline (capped at its room) and nothing else
    moving, the tree flags the group with the root and the group both rejecting, unconditionally.
    The change is a rise. A group with no rise to catch, because it has no room for one (every
    condition starts at 100%) or too little, is judged by its fall, read the same way. 1.0 when
    neither has a limit.

    A normal approximation to the tree's location statistics, cautious by construction: the
    dispersion statistics and the root's Westfall-Young gain are left out, the group's mean change
    is read at ``alpha`` (``q / G``), the root's mean over every condition at ``q / (2K)`` over its
    ``2K`` statistics, and the two are treated as independent, so the power is
    their product."""
    # A fall of the event is a rise of its not happening, whose share is one minus the event's.
    for share in (p_a, 1.0 - p_a):
        limit = _group_rise(
            n_a, n_b, share, members, alpha=alpha, groups=groups, events=events, power=power
        )
        if limit is not None:
            return limit
    return 1.0


def _group_rise(
    n_a: NDArray[np.float64],
    n_b: NDArray[np.float64],
    p_a: NDArray[np.float64],
    members: NDArray[np.int64],
    *,
    alpha: float,
    groups: int,
    events: int,
    power: float,
) -> float | None:
    """``group_limit`` for a rise from ``p_a``: None when the group has no room to rise or nothing
    within it reaches the target."""
    from scipy import stats

    rooms = 1.0 - p_a[members]
    if rooms.size == 0 or float(np.max(rooms)) <= 0.0:
        return None
    q = alpha * groups
    z_group = float(stats.norm.isf(alpha / 2.0))
    z_root = float(stats.norm.isf(q / (2.0 * 2.0 * max(1, events))))
    baseline_var = p_a * (1.0 - p_a) / np.maximum(n_a, 1.0)
    grid = _grid(float(np.max(rooms)))
    moved = np.minimum(grid[:, None], rooms[None, :])
    p_b = p_a[members][None, :] + moved
    cell_var = baseline_var[members][None, :] + p_b * (1.0 - p_b) / np.maximum(
        n_b[members][None, :], 1.0
    )
    others = np.setdiff1d(np.arange(p_a.size), members)
    group_mean = moved.mean(axis=1)
    group_sd = np.sqrt(cell_var.sum(axis=1)) / members.size
    root_mean = moved.sum(axis=1) / p_a.size
    # An unmoved condition's change has both arms' variance at its baseline, each at its size.
    unmoved_var = p_a * (1.0 - p_a) * (1.0 / np.maximum(n_a, 1.0) + 1.0 / np.maximum(n_b, 1.0))
    root_sd = np.sqrt(cell_var.sum(axis=1) + unmoved_var[others].sum()) / p_a.size
    with np.errstate(divide="ignore", invalid="ignore"):
        # No variance left (every condition moved to 0 or 1): the change is certain, seen exactly
        # when there is one.
        group_power = np.where(
            group_sd > 0, stats.norm.cdf(group_mean / group_sd - z_group), group_mean > 0
        )
        root_power = np.where(
            root_sd > 0, stats.norm.cdf(root_mean / root_sd - z_root), root_mean > 0
        )
    return _search(group_power * root_power, grid, power).value
