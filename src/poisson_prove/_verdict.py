"""The comparison's word and how many outcomes would change it.

The word is read over the rows that count at the family-wise level ``q``. A row counts in a
direction by Holm's step-down over both directions of every row: ``M`` rows give ``2M`` one-sided
p-values, a rise's and a fall's for each, and the step-down runs over all of them
(``stats.holm_directional``, the rule an attribution's gate counts by). The paired test gives the
two p-values itself (``stats.one_sided_p``); Fisher's test and the log-rank test give one two-sided
p, and a row takes half of it the way the test read the change and one minus that half the other
way. So the chance that the word names a direction no row moved in is at most ``q`` however the
rows depend on each other. The word is the table of words by event kind when every compared
event's kind is known (``trade``, ``worse``, ``safer``), the direction words when one is not
(``mixed``, ``higher``, ``lower``), and, when no row counts, one of the two nothing-moved words,
decided by one question over every row that does not count: ``no significant change`` when each
could have told a change of the threshold, from where it was, at the verdict's level ``q / M``;
``too small to tell`` otherwise.

The fragility is the fewest stored outcomes, over both runs, whose flipping gives a different word.
A flip moves one run's outcome, keeping its time, so that it moves exactly one row: a
run that ended in the row's event is made to end outside the compared events, and a run that ended
outside them is made to end in the event. The search covers the three ways the word can change, and
decides the word again on the flipped rows before it accepts a set, so the flips it names always
change the word:

- **a direction appears.** A row counts in a direction the word does not hold exactly when it is
  below the level of some place ``k`` of the step-down and other rows are below the levels of the
  places before it. For each ``k``, the fewest flips that fill the ``k`` places are an assignment
  of rows to places, over every row, the ones that count included: a row that counts one way can
  be turned round;
- **a direction disappears.** For a direction the word rests on and each number ``k`` of rows left
  counting, all of them the other way, every other row is moved to or above
  ``tau = 2q / (2M - k)``: the ``k`` left are the costliest to move there;
- **the nothing-moved word switches.** With no row counting, one row that could tell is made unable
  to, or every row that could not is made able to, by flips in run A (the limits read A only).

Each level above is on a row's two-sided p: place ``k + 1`` of the ``2M`` one-sided p-values is
passed below ``q / (2M - k)``, and a moved row's one-sided p is half its two-sided p.

Within a row the cheapest move is exhaustive for Fisher's test and the paired test, whose p-values
are functions of counts; under the log-rank test it is a greedy path of at most ``_CAP`` flips,
each step the one flip that moves the statistic most. The result is exact when the test is not
log-rank and one event is compared: with two or more, a run moving between two compared events
would move two rows at once, which no one-row search can see. Where the word holds a change for the
worse and still does after the fewest flips (``worse`` to ``trade``), the second way is searched
again for the fewest flips that leave no change for the worse. A search that is not exact and finds
nothing says that, and not that no set of flips exists, unless no row could be flagged at any
outcomes.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache, partial
from typing import Any

import numpy as np
from numpy.typing import NDArray

from poisson_prove import _limits
from poisson_prove._level import below, edge

HIGHER, LOWER, UNCHANGED = "higher", "lower", "unchanged"
NO_SIGNIFICANT_CHANGE = "no significant change"
TOO_SMALL_TO_TELL = "too small to tell"
NOTHING_MOVED = (NO_SIGNIFICANT_CHANGE, TOO_SMALL_TO_TELL)
#: The words that say a row counts for the worse.
HOLD_WORSE = ("worse", "trade")
#: Why a comparison has no fragility.
NO_FLIPS = "no set of flips changes the word"
#: What a search that is not exhaustive says when it finds none.
NONE_FOUND = "the search found no set of flips that changes the word, and it is not exhaustive"
#: How many flips into one row a search goes.
#: How many flips a search that is not exhaustive tries in one row before it stops.
_CAP = 400
_NEVER = np.iinfo(np.int64).max
#: The cost of what no flips can do: more than any run has episodes, and small enough to add up.
_OUT_OF_REACH = 10**9


# ---------- the word ----------


def judged(direction: str, kind: str | None) -> str:
    """A significant direction as a judgement: a rise of a failure is ``worse``, of a success
    ``safer``. Only for an event whose kind is known."""
    if kind == "success":
        return "safer" if direction == HIGHER else "worse"
    return "worse" if direction == HIGHER else "safer"


def word_of(directions: Iterable[str], kinds_known: bool, could_tell: bool) -> str:
    """The word from the directions of the rows that count, each already in the vocabulary the
    kinds allow (``worse``/``safer`` when every kind is known, else ``higher``/``lower``)."""
    present = set(directions)
    up, down = ("worse", "safer") if kinds_known else (HIGHER, LOWER)
    if up in present and down in present:
        return "trade" if kinds_known else "mixed"
    if up in present:
        return up
    if down in present:
        return down
    return NO_SIGNIFICANT_CHANGE if could_tell else TOO_SMALL_TO_TELL


def direction_of(signed: float) -> str | None:
    """The way a row moved, from the sign of its change (B's way: positive is a rise)."""
    return HIGHER if signed > 0 else LOWER if signed < 0 else None


@dataclass(frozen=True)
class RowFacts:
    """What the word reads from one row of the pass: its p, the sign of its change, its event's
    kind, and its limits at the verdict's level ``q / M`` (``at_verdict``: the limits, or how to
    compute them, so a flipped row's are computed only when the nothing-moved question reads
    them). ``sides`` are the row's p-values for a rise and for a fall when its test gives them
    (the paired test does); without them they are read from ``p`` and the sign."""

    p: float
    signed: float
    kind: str | None
    at_verdict: _limits.Limits | Callable[[], _limits.Limits]
    sides: tuple[float, float] | None = None

    def each_way(self) -> tuple[float, float]:
        """The row's p for a rise and its p for a fall."""
        return self.sides if self.sides is not None else halved(self.p, self.signed)

    @cached_property
    def limits(self) -> _limits.Limits:
        found = self.at_verdict
        return found if isinstance(found, _limits.Limits) else found()

    def way(self, kinds_known: bool) -> str | None:
        """The row's direction in the vocabulary the word uses."""
        direction = direction_of(self.signed)
        if direction is None or not kinds_known:
            return direction
        return judged(direction, self.kind)


@dataclass(frozen=True)
class Verdict:
    """The word and what it rests on: which rows count, each other row's answer to the
    nothing-moved question, and the verdict limit."""

    word: str
    counts: tuple[bool, ...]
    tells: Mapping[int, bool]
    verdict_limit: float | None


def halved(p: float, signed: float) -> tuple[float, float]:
    """A row's p for a rise and for a fall when its test gives one two-sided p: half of it the
    way the test read the change (the sign of ``signed``) and one minus that half the other way.
    A row with no way has the larger value both ways, so it cannot count. With arms of unequal
    size the half is not Fisher's exact one-sided p."""
    half = min(p, 1.0) / 2.0
    way = direction_of(signed)
    return (half if way == HIGHER else 1.0 - half, half if way == LOWER else 1.0 - half)


@lru_cache(maxsize=4096)
def paired_sides(n01: int, n10: int) -> tuple[float, float]:
    """The paired test's p for a rise and for a fall, from the pairs that had the event only
    after (``n01``) and only before (``n10``)."""
    # Imported here: ``stats`` imports ``diff``, which imports this module.
    from poisson_prove import stats as _stats

    return _stats.one_sided_p(int(n01), int(n10))


def both_ways(
    sides: Sequence[tuple[float, float]], q: float
) -> tuple[list[float], list[str | None]]:
    """Holm's step-down over both directions of every row, from each row's p for a rise and for
    a fall. For each row: the adjusted value of the smaller of its two p-values, and the way it
    counts at the family-wise level ``q`` (``higher``, ``lower``, or None when it does not).

    A row counts in the direction of its smaller p-value. Above a ``q`` of 0.5 both of a row's
    adjusted values can fall below ``q``; the row still counts once, the way it moved."""
    from poisson_prove import stats as _stats

    if not len(sides):
        return [], []
    each = np.asarray(sides, dtype=np.float64).reshape(-1, 2)
    rise, fall = _stats.holm_directional(each[:, 0], each[:, 1], q)
    values: list[float] = []
    ways: list[str | None] = []
    for i in range(each.shape[0]):
        falls = bool(each[i, 1] < each[i, 0])
        value = float(fall[i] if falls else rise[i])
        values.append(value)
        ways.append((LOWER if falls else HIGHER) if below(value, q) else None)
    return values, ways


def decide(
    rows: Sequence[RowFacts], q: float, threshold: float, *, word_only: bool = False
) -> Verdict:
    """The comparison's word over ``rows``, one per row of the pass, in the pass's order. With
    ``word_only`` a word that names a change is returned without asking the nothing-moved
    question, which it does not read (its ``tells`` and verdict limit are then empty)."""
    kinds_known = all(r.kind is not None for r in rows)
    ways = both_ways([r.each_way() for r in rows], q)[1]
    counts = tuple(way is not None for way in ways)
    directions = [
        judged(way, row.kind) if kinds_known else way
        for row, way in zip(rows, ways, strict=True)
        if way is not None
    ]
    tells: dict[int, bool] = {}
    largest: float | None = None
    unread = False
    if word_only and directions:
        return Verdict(word_of(directions, kinds_known, True), counts, {}, None)
    for index, (row, counted) in enumerate(zip(rows, counts, strict=True)):
        if counted:
            continue
        could, read = row.limits.could_tell(threshold)
        tells[index] = could
        if read is None:
            unread = True
        else:
            largest = read if largest is None else max(largest, read)
    word = word_of(directions, kinds_known, all(tells.values()))
    return Verdict(word, counts, tells, None if unread or not tells else largest)


# ---------- moving one row ----------


@dataclass(frozen=True)
class Move:
    """A set of ``cost`` flips inside one row; ``plan`` says which, in the row's own terms, and
    ``after`` the row's p and signed change once they are made, when the search already knows
    them."""

    cost: int
    plan: Any
    after: tuple[float, float] | None = None


def _meets(p: float, signed: float, target: float, want: str | None) -> bool:
    """Whether a row with this p and change is at or above ``target`` or has no direction (``want``
    None), or below ``target`` in direction ``want``."""
    if want is None:
        return not below(p, target) or signed == 0
    return below(p, target) and direction_of(signed) == want


def _cheapest_cell(
    p: NDArray[np.float64],
    signed: NDArray[np.int64],
    cost: NDArray[np.int64],
    reachable: NDArray[np.bool_],
    target: float,
    want: str | None,
) -> tuple[int, ...] | None:
    """The cheapest reachable cell of a table of outcomes that meets the target."""
    if want is None:
        ok = (p >= edge(target)) | (signed == 0)
    else:
        ok = (p < edge(target)) & ((signed > 0) if want == HIGHER else (signed < 0))
    ok &= reachable
    priced = np.where(ok, cost, _NEVER)
    best = np.unravel_index(int(np.argmin(priced)), priced.shape)
    return tuple(int(i) for i in best) if ok[best] else None


@dataclass(frozen=True)
class _Reach:
    """What a number of flips, or fewer, can do to a row whose p is a function of counts, indexed
    by that number: the smallest p they can give a rise and a fall, and the largest they can leave
    the row at (infinite when they can leave it with no direction)."""

    rise: NDArray[np.float64]
    fall: NDArray[np.float64]
    quiet: NDArray[np.float64]

    @classmethod
    def of(
        cls,
        p: NDArray[np.float64],
        signed: NDArray[np.int64],
        cost: NDArray[np.int64],
        reachable: NDArray[np.bool_],
    ) -> _Reach:
        size = int(np.max(cost)) + 1
        rise, fall, quiet = np.full(size, np.inf), np.full(size, np.inf), np.full(size, -np.inf)
        up, down = reachable & (signed > 0), reachable & (signed < 0)
        np.minimum.at(rise, cost[up], p[up])
        np.minimum.at(fall, cost[down], p[down])
        np.maximum.at(quiet, cost[reachable], np.where(signed == 0, np.inf, p)[reachable])
        return cls(
            np.minimum.accumulate(rise), np.minimum.accumulate(fall), np.maximum.accumulate(quiet)
        )

    def costs(self, targets: NDArray[np.float64], want: str | None) -> NDArray[np.int64]:
        """The fewest flips that meet each target, as ``_meets`` reads it."""
        if want is None:
            found = np.searchsorted(self.quiet, edge(targets), side="left")
        else:
            best = self.rise if want == HIGHER else self.fall
            found = np.searchsorted(-best, -edge(targets), side="right")
        return np.where(found < self.quiet.size, found, _OUT_OF_REACH)


def _flip(row: Row, arm: str, replicate: int, to: str) -> dict[str, Any]:
    return {
        "config_hash": row.config_hash,
        "event": row.event,
        "run": arm,
        "replicate_index": int(replicate),
        "to": to,
    }


@dataclass(frozen=True)
class FisherRow:
    """A row under Fisher's test, which reads counts only. ``had`` are the replicates of each arm
    that ended in the event; ``spare`` those that ended outside the compared events."""

    facts: RowFacts
    event: str
    config_hash: str
    n: tuple[int, int]
    had: tuple[tuple[int, ...], tuple[int, ...]]
    spare: tuple[tuple[int, ...], tuple[int, ...]]
    level: float
    power: float

    def _cells(self) -> tuple[NDArray[Any], NDArray[Any], NDArray[Any], NDArray[Any]]:
        """Every table the flips can reach, by its events in A and in B: its p, its signed change,
        the flips it takes, and that it is reachable."""
        (n_a, n_b), (e_a, e_b) = self.n, (len(self.had[0]), len(self.had[1]))
        x_a = np.arange(0, e_a + len(self.spare[0]) + 1)[:, None]
        x_b = np.arange(0, e_b + len(self.spare[1]) + 1)[None, :]
        cost = np.abs(x_a - e_a) + np.abs(x_b - e_b)
        p = _limits._fisher_table(n_a, n_b)[x_a, x_b]
        return p, x_b * n_a - x_a * n_b, cost, np.ones_like(cost, dtype=bool)

    @cached_property
    def _reach(self) -> _Reach:
        return _Reach.of(*self._cells())

    def without(self, taken: Set[tuple[str, int]]) -> FisherRow:
        """The row with these episodes, each a run and a replicate, not to be made to end in its
        event."""
        spare_a, spare_b = (
            tuple(rep for rep in spare if (arm, rep) not in taken)
            for arm, spare in zip("ab", self.spare, strict=True)
        )
        return replace(self, spare=(spare_a, spare_b))

    def costs(
        self, targets: NDArray[np.float64], want: str | None, bound: int
    ) -> NDArray[np.int64]:
        """The fewest flips that meet each target; ``_OUT_OF_REACH`` where none do. All of them
        are known at once, so ``bound`` is not read."""
        return self._reach.costs(targets, want)

    def cheapest(self, target: float, want: str | None) -> Move | None:
        """The fewest flips that meet the target, over every table the flips can reach."""
        p, signed, cost, reachable = self._cells()
        best = _cheapest_cell(p, signed, cost, reachable, target, want)
        if best is None:
            return None
        plan = (best[0] - len(self.had[0]), best[1] - len(self.had[1]))
        return Move(int(cost[best]), plan)

    def cheapest_tell(self, could: bool, threshold: float, cap: int) -> Move | None:
        """The fewest flips in run A that make the row's answer to the nothing-moved question
        ``could``: A's events move by one per flip, and its limits with them."""
        n_a, n_b = self.n
        had, spare = len(self.had[0]), len(self.spare[0])
        for k in range(1, min(cap, max(had, spare)) + 1):
            for change in (k, -k):
                if -had <= change <= spare:
                    limits = _limits.fisher_limits(had + change, n_a, n_b, self.level, self.power)
                    if limits.could_tell(threshold)[0] is could:
                        return Move(k, (change, 0))
        return None

    def after(self, move: Move) -> FisherRow:
        (n_a, n_b), (d_a, d_b) = self.n, move.plan
        had, spare = (
            [list(self.had[0]), list(self.had[1])],
            [list(self.spare[0]), list(self.spare[1])],
        )
        for arm, change in ((0, d_a), (1, d_b)):
            if change > 0:
                had[arm] += spare[arm][:change]
                spare[arm] = spare[arm][change:]
            elif change < 0:
                spare[arm] += had[arm][:-change]
                had[arm] = had[arm][-change:]
        e_a, e_b = len(had[0]), len(had[1])
        facts = replace(
            self.facts,
            p=_limits.fisher_p(e_a, n_a, e_b, n_b),
            signed=e_b * n_a - e_a * n_b,
            at_verdict=partial(_limits.fisher_limits, e_a, n_a, n_b, self.level, self.power),
        )
        return replace(
            self,
            facts=facts,
            had=(tuple(had[0]), tuple(had[1])),
            spare=(tuple(spare[0]), tuple(spare[1])),
        )

    def flips(self, move: Move) -> list[dict[str, Any]]:
        out = []
        for arm, change, had, spare in zip("ab", move.plan, self.had, self.spare, strict=True):
            if change > 0:
                out += [_flip(self, arm, rep, "event") for rep in spare[:change]]
            else:
                out += [_flip(self, arm, rep, "not event") for rep in had[:-change]]
        return out


@lru_cache(maxsize=256)
def _paired_table(max_only_a: int, max_only_b: int) -> NDArray[np.float64]:
    """The paired p of every pair of discordant counts up to these."""
    from scipy import stats

    only_a = np.arange(max_only_a + 1)[:, None]
    only_b = np.arange(max_only_b + 1)[None, :]
    total = only_a + only_b
    p = np.minimum(
        1.0, 2.0 * stats.binom.cdf(np.minimum(only_a, only_b), np.maximum(total, 1), 0.5)
    )
    return np.where(total == 0, 1.0, p)


@dataclass(frozen=True)
class PairedRow:
    """A row under the paired test, over its matched pairs by replicate: ``only_a`` the pairs in
    which only A had the event, ``only_b`` only B, ``both`` and ``neither``. ``spare_a`` and
    ``spare_b`` are the replicates whose run in that arm ended outside the compared events."""

    facts: RowFacts
    event: str
    config_hash: str
    only_a: tuple[int, ...]
    only_b: tuple[int, ...]
    both: tuple[int, ...]
    neither: tuple[int, ...]
    spare_a: frozenset[int]
    spare_b: frozenset[int]
    level: float
    power: float

    def _gains(self) -> tuple[list[int], list[int], list[int]]:
        """The neither pairs that can become only-A (A's run may gain the event), only-B, or
        either."""
        by_a = [r for r in self.neither if r in self.spare_a and r not in self.spare_b]
        by_b = [r for r in self.neither if r in self.spare_b and r not in self.spare_a]
        either = [r for r in self.neither if r in self.spare_a and r in self.spare_b]
        return by_a, by_b, either

    def _turns(self) -> tuple[list[int], list[int]]:
        """The only-B pairs that can be turned round to only-A, B's run losing the event and A's
        gaining it, and the only-A pairs that can be turned round to only-B."""
        to_a = [r for r in self.only_b if r in self.spare_a]
        to_b = [r for r in self.only_a if r in self.spare_b]
        return to_a, to_b

    def _cells(self) -> tuple[NDArray[Any], NDArray[Any], NDArray[Any], NDArray[Any]]:
        """Every pair of discordant counts, only-A by only-B: its p, its signed change, the flips
        it takes, and whether they can reach it. Each flip changes one count by one: an only-A
        pair loses A's event, a both pair loses either run's, a neither pair gains one where that
        run ended outside the compared events (and the mirrors for B). An only-A pair that lost
        A's event is then a neither pair, so a second flip can make it an only-B pair."""
        by_a, by_b, either = (len(x) for x in self._gains())
        to_a, to_b = (len(x) for x in self._turns())
        b0, c0, both = len(self.only_a), len(self.only_b), len(self.both)
        b = np.arange(0, b0 + both + by_a + either + to_a + 1)[:, None]
        c = np.arange(0, c0 + both + by_b + either + to_b + 1)[None, :]
        up_b, up_c = np.maximum(b - b0, 0), np.maximum(c - c0, 0)
        # The pairs one count loses are the ones that can be turned round into the other.
        turned_a = np.minimum(np.maximum(c0 - c, 0), to_a)
        turned_b = np.minimum(np.maximum(b0 - b, 0), to_b)
        cost = np.abs(b - b0) + np.abs(c - c0)
        reachable = (
            (up_b <= both + by_a + either + turned_a)
            & (up_c <= both + by_b + either + turned_b)
            & (up_b + up_c <= both + by_a + by_b + either + turned_a + turned_b)
        )
        return _paired_table(int(b[-1, 0]), int(c[0, -1])), c - b, cost, reachable

    @cached_property
    def _reach(self) -> _Reach:
        return _Reach.of(*self._cells())

    def without(self, taken: Set[tuple[str, int]]) -> PairedRow:
        """The row with these episodes, each a run and a replicate, not to be made to end in its
        event."""
        return replace(
            self,
            spare_a=frozenset(rep for rep in self.spare_a if ("a", rep) not in taken),
            spare_b=frozenset(rep for rep in self.spare_b if ("b", rep) not in taken),
        )

    def costs(
        self, targets: NDArray[np.float64], want: str | None, bound: int
    ) -> NDArray[np.int64]:
        """The fewest flips that meet each target; ``_OUT_OF_REACH`` where none do. All of them
        are known at once, so ``bound`` is not read."""
        return self._reach.costs(targets, want)

    def cheapest(self, target: float, want: str | None) -> Move | None:
        """The fewest flips that meet the target, over every pair of counts they can reach."""
        p, signed, cost, reachable = self._cells()
        best = _cheapest_cell(p, signed, cost, reachable, target, want)
        if best is None:
            return None
        plan = ("pairs", best[0] - len(self.only_a), best[1] - len(self.only_b))
        return Move(int(cost[best]), plan)

    def cheapest_tell(self, could: bool, threshold: float, cap: int) -> Move | None:
        """The fewest flips in run A, over the matched pairs, that make the row's answer to the
        nothing-moved question ``could``: A's events over the pairs move by one per flip."""
        matched = len(self.only_a) + len(self.only_b) + len(self.both) + len(self.neither)
        had = len(self.only_a) + len(self.both)
        spare = sum(1 for r in (*self.neither, *self.only_b) if r in self.spare_a)
        for k in range(1, min(cap, max(had, spare)) + 1):
            for change in (k, -k):
                if -had <= change <= spare:
                    limits = _limits.paired_limits(had + change, matched, self.level, self.power)
                    if limits.could_tell(threshold)[0] is could:
                        return Move(k, ("run a", change))
        return None

    def _plan(self, move: Move) -> list[tuple[str, int, str]]:
        """A move's flips as ``(arm, replicate, to)``."""
        if move.plan[0] == "run a":
            change = move.plan[1]
            if change > 0:
                gain = [r for r in (*self.neither, *self.only_b) if r in self.spare_a]
                return [("a", r, "event") for r in gain[:change]]
            return [("a", r, "not event") for r in (*self.only_a, *self.both)[:-change]]
        _, d_b, d_c = move.plan
        by_a, by_b, either = self._gains()
        to_a, to_b = self._turns()
        shared = list(self.both)
        # A pair is turned round, both of its runs flipped, only for what a count needs beyond the
        # both and neither pairs.
        turned_a = to_a[: max(d_b - len(by_a) - len(shared) - len(either), 0)]
        turned_b = to_b[: max(d_c - len(by_b) - len(shared) - len(either), 0)]
        lost_a = [*turned_b, *(r for r in self.only_a if r not in turned_b)][: max(-d_b, 0)]
        lost_b = [*turned_a, *(r for r in self.only_b if r not in turned_a)][: max(-d_c, 0)]
        out = [("a", r, "not event") for r in lost_a] + [("b", r, "not event") for r in lost_b]
        out += [("a", r, "event") for r in turned_a] + [("b", r, "event") for r in turned_b]
        # Each side takes the pairs only it can use first, then the shared ones: a both pair
        # (losing the other arm's event) before a neither pair either arm may gain in.
        for gained_by, needed, own in (
            ("a", d_b - len(turned_a), by_a),
            ("b", d_c - len(turned_b), by_b),
        ):
            for _ in range(needed):
                if own:
                    out.append((gained_by, own.pop(0), "event"))
                elif shared:
                    out.append(("b" if gained_by == "a" else "a", shared.pop(0), "not event"))
                else:
                    out.append((gained_by, either.pop(0), "event"))
        return out

    def after(self, move: Move) -> PairedRow:
        had = {("a", r) for r in (*self.only_a, *self.both)} | {
            ("b", r) for r in (*self.only_b, *self.both)
        }
        for arm, rep, to in self._plan(move):
            (had.add if to == "event" else had.discard)((arm, rep))
        types: dict[str, list[int]] = {"only_a": [], "only_b": [], "both": [], "neither": []}
        for rep in sorted((*self.only_a, *self.only_b, *self.both, *self.neither)):
            in_a, in_b = ("a", rep) in had, ("b", rep) in had
            types[
                "both" if in_a and in_b else "only_a" if in_a else "only_b" if in_b else "neither"
            ].append(rep)
        b, c, matched = (
            len(types["only_a"]),
            len(types["only_b"]),
            sum(len(v) for v in types.values()),
        )
        limits = partial(
            _limits.paired_limits, b + len(types["both"]), matched, self.level, self.power
        )
        return replace(
            self,
            facts=replace(
                self.facts,
                p=_limits.paired_p(b, c),
                signed=c - b,
                at_verdict=limits,
                sides=paired_sides(c, b),
            ),
            only_a=tuple(types["only_a"]),
            only_b=tuple(types["only_b"]),
            both=tuple(types["both"]),
            neither=tuple(types["neither"]),
        )

    def flips(self, move: Move) -> list[dict[str, Any]]:
        return [_flip(self, arm, rep, to) for arm, rep, to in self._plan(move)]


class LogrankRow:
    """A row under the log-rank test: each run's time and whether it had the event, per arm, which
    runs ended outside the compared events (the ones that may be made to have it), and each run's
    replicate index."""

    def __init__(
        self,
        facts: RowFacts,
        *,
        event: str,
        config_hash: str,
        t: tuple[NDArray[np.float64], NDArray[np.float64]],
        had: tuple[NDArray[np.bool_], NDArray[np.bool_]],
        spare: tuple[NDArray[np.bool_], NDArray[np.bool_]],
        reps: tuple[NDArray[np.int64], NDArray[np.int64]],
        horizon: float,
        level: float,
        power: float,
    ) -> None:
        self.facts, self.event, self.config_hash = facts, event, config_hash
        self.t, self.had, self.spare, self.reps = t, had, spare, reps
        self.horizon, self.level, self.power = horizon, level, power
        self._paths: dict[str | None, _GreedyPath] = {}

    def without(self, taken: Set[tuple[str, int]]) -> LogrankRow:
        """The row with these episodes, each a run and a replicate, not to be made to end in its
        event."""
        spare_a, spare_b = (
            spare & np.array([(arm, int(rep)) not in taken for rep in reps], dtype=bool)
            for arm, spare, reps in zip("ab", self.spare, self.reps, strict=True)
        )
        return self._with(self.facts, self.had, (spare_a, spare_b))

    def _with(
        self,
        facts: RowFacts,
        had: tuple[NDArray[np.bool_], NDArray[np.bool_]],
        spare: tuple[NDArray[np.bool_], NDArray[np.bool_]],
    ) -> LogrankRow:
        return LogrankRow(
            facts,
            event=self.event,
            config_hash=self.config_hash,
            t=self.t,
            had=had,
            spare=spare,
            reps=self.reps,
            horizon=self.horizon,
            level=self.level,
            power=self.power,
        )

    def costs(
        self, targets: NDArray[np.float64], want: str | None, bound: int
    ) -> NDArray[np.int64]:
        """How far along the greedy path toward ``want`` each target is first met;
        ``_OUT_OF_REACH`` where that is past ``bound`` flips or the path ends first."""
        found = np.full(targets.size, _OUT_OF_REACH, dtype=np.int64)
        # From the easiest target to the hardest: a point that meets a target meets the easier.
        order = np.argsort(targets if want is None else -targets, kind="stable")
        k = 0
        for index in order:
            while (at := self._at(k, want)) is not None and not _meets(*at, targets[index], want):
                k += 1
                if k > bound:
                    return found
            if at is None:
                return found
            found[index] = k
        return found

    def _at(self, k: int, want: str | None) -> tuple[float, float] | None:
        """The row's p and signed change ``k`` flips along the greedy path toward ``want``."""
        if k == 0:
            return self.facts.p, self.facts.signed
        path = self._paths.get(want)
        if path is None:
            path = self._paths[want] = _GreedyPath(self, want)
        return path.step(k)

    def cheapest(self, target: float, want: str | None) -> Move | None:
        """The first point of the greedy path toward ``want`` that meets the target."""
        k = int(self.costs(np.array([target]), want, _CAP)[0])
        if k == _OUT_OF_REACH:
            return None
        return Move(k, self._paths[want].runs(k) if k else (), self._at(k, want))

    def cheapest_tell(self, could: bool, threshold: float, cap: int) -> Move | None:
        """Not searched: a log-rank limit reads A's whole risk set, not a count a flip moves by
        one, and the result already says the search is not exact."""
        return None

    def after(self, move: Move) -> LogrankRow:
        from poisson_prove.diff import _logrank, _logrank_signed

        had = [self.had[0].copy(), self.had[1].copy()]
        for arm, run in move.plan:
            side = "ab".index(arm)
            had[side][run] = not had[side][run]
        if move.after is None:
            p = _logrank(self.t[0], had[0], self.t[1], had[1])[1]
            signed = _logrank_signed(self.t[0], had[0], self.t[1], had[1])
        else:
            p, signed = move.after
        limits = partial(
            _limits.logrank_limits,
            self.t[0],
            had[0],
            int(self.t[1].size),
            self.horizon,
            self.level,
            self.power,
        )
        facts = replace(self.facts, p=p, signed=signed, at_verdict=limits)
        return self._with(facts, (had[0], had[1]), self.spare)

    def flips(self, move: Move) -> list[dict[str, Any]]:
        out = []
        for arm, run in move.plan:
            side = "ab".index(arm)
            out.append(
                _flip(
                    self,
                    arm,
                    int(self.reps[side][run]),
                    "not event" if self.had[side][run] else "event",
                )
            )
        return out


class _GreedyPath:
    """The greedy path of one log-rank row toward ``want`` (None: toward no significance), grown
    one flip at a time as far as a search asks: each step takes the one flip that moves the
    statistic most that way.

    A flip keeps the run's time, so it changes one time's event count, and the log-rank sums
    change at that time only: each step scores every candidate time at once from the totals."""

    def __init__(self, row: LogrankRow, want: str | None) -> None:
        self.want = want
        times = np.unique(np.concatenate(row.t))
        index = [np.searchsorted(times, t) for t in row.t]
        self.at_risk = [
            np.bincount(i, minlength=times.size)[::-1].cumsum()[::-1].astype(np.float64)
            for i in index
        ]
        self.events = [
            np.bincount(i[h], minlength=times.size).astype(np.float64)
            for i, h in zip(index, row.had, strict=True)
        ]
        # The runs each flip can take, per arm and way, per time: into the event only from a run
        # that ended outside the compared events, out of it from a run that had it.
        self.pools: dict[tuple[int, int], list[list[int]]] = {}
        for arm in (0, 1):
            for way, members in ((1, row.spare[arm] & ~row.had[arm]), (-1, row.had[arm])):
                stacks: list[list[int]] = [[] for _ in range(times.size)]
                for run in np.nonzero(members)[0]:
                    stacks[int(index[arm][run])].append(int(run))
                self.pools[(arm, way)] = stacks
        self.gap, self.variance = _logrank_terms(self.events[0], self.events[1], *self.at_risk)
        self.total_gap, self.total_variance = float(self.gap.sum()), float(self.variance.sum())
        self.taken: list[tuple[float, float, tuple[str, int]]] = []
        self.ended = False

    def step(self, k: int) -> tuple[float, float] | None:
        """The p and the signed change after the first ``k`` flips; None when the path ends
        first."""
        while len(self.taken) < k and not self.ended:
            self._grow()
        if len(self.taken) < k:
            return None
        p, signed, _ = self.taken[k - 1]
        return p, signed

    def runs(self, k: int) -> tuple[tuple[str, int], ...]:
        return tuple(run for _, _, run in self.taken[:k])

    def _grow(self) -> None:
        from scipy import stats

        best: tuple[float, int, int, int, float, float] | None = None
        for arm in (0, 1):
            for way in (1, -1):
                stacks = self.pools[(arm, way)]
                open_times = np.array(
                    [j for j, stack in enumerate(stacks) if stack], dtype=np.int64
                )
                if open_times.size == 0:
                    continue
                d_a = self.events[0][open_times] + (way if arm == 0 else 0)
                d_b = self.events[1][open_times] + (way if arm == 1 else 0)
                gap, variance = _logrank_terms(
                    d_a, d_b, self.at_risk[0][open_times], self.at_risk[1][open_times]
                )
                total_gap = self.total_gap - self.gap[open_times] + gap
                total_variance = self.total_variance - self.variance[open_times] + variance
                usable = total_variance > 1e-15
                chi2 = np.where(usable, total_gap**2 / np.where(usable, total_variance, 1.0), 0.0)
                p_values = np.where(usable, stats.chi2.sf(chi2, 1), 1.0)
                signs = -total_gap  # B's observed minus expected is minus A's
                if self.want is None:
                    score = np.where(signs != 0, p_values, 2.0)
                else:
                    # The signed z toward the wanted way: a flip that moves the statistic that
                    # way scores higher whichever side of zero it starts on.
                    z = np.where(
                        usable, signs / np.sqrt(np.where(usable, total_variance, 1.0)), 0.0
                    )
                    score = z if self.want == HIGHER else -z
                pick = int(np.argmax(score))
                if best is None or score[pick] > best[0]:
                    best = (
                        float(score[pick]),
                        arm,
                        way,
                        int(open_times[pick]),
                        float(p_values[pick]),
                        float(signs[pick]),
                    )
        if best is None:
            self.ended = True
            return
        _, arm, way, j, p, signed = best
        run = self.pools[(arm, way)][j].pop(0)
        self.events[arm][j] += way
        gap, variance = _logrank_terms(
            self.events[0][j : j + 1],
            self.events[1][j : j + 1],
            self.at_risk[0][j : j + 1],
            self.at_risk[1][j : j + 1],
        )
        self.total_gap += float(gap[0] - self.gap[j])
        self.total_variance += float(variance[0] - self.variance[j])
        self.gap[j], self.variance[j] = gap[0], variance[0]
        self.taken.append((p, signed, ("ab"[arm], run)))
        self.ended = len(self.taken) >= _CAP


def _logrank_terms(
    d_a: NDArray[np.float64],
    d_b: NDArray[np.float64],
    y_a: NDArray[np.float64],
    y_b: NDArray[np.float64],
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Each time's share of the log-rank sums as ``diff._logrank`` adds them: A's observed minus
    expected events, and the variance."""
    d, y = d_a + d_b, y_a + y_b
    safe = np.maximum(y, 1.0)
    gap = np.where(y > 0, d_a - y_a * d / safe, 0.0)
    variance = np.where(
        y > 1, y_a * y_b * d * (y - d) / (safe * safe * np.maximum(y - 1.0, 1.0)), 0.0
    )
    return gap, variance


Row = FisherRow | PairedRow | LogrankRow


# ---------- the search ----------


@dataclass(frozen=True)
class Fragility:
    """The fewest outcomes that would change the word, one such set of flips, why there
    is none when there is none, and whether the search was exhaustive."""

    value: int | None
    flips: tuple[Mapping[str, Any], ...] = ()
    note: str | None = None
    exact: bool = True
    #: The word the flips turn the comparison's into.
    word: str | None = None
    #: The fewest flips after which no row counts for the worse, one such set, where the
    #: comparison's word and ``word`` both say one does: empty when the search found none, None
    #: where the question does not arise.
    clearing: tuple[Mapping[str, Any], ...] | None = None


#: A set of flips: each row it moves, by its index in the pass, as the search moved it, and how.
Plan = list[tuple[int, Row, Move]]


class _Search:
    """The best verified set of flips so far, which bounds every later search."""

    def __init__(self, rows: Sequence[Row], q: float, threshold: float) -> None:
        self.rows, self.q, self.threshold = rows, q, threshold
        self.before = decide([row.facts for row in rows], q, threshold)
        self.best: tuple[int, Plan] | None = None
        #: The word the best set gives.
        self.word: str | None = None
        #: Whether a word is one the search looks for.
        self.wanted: Callable[[str], bool] = lambda word: word != self.before.word
        #: How many flips in one row this pass looks at.
        self.bound = _OUT_OF_REACH - 1
        self._costs: dict[tuple[str | None, int], NDArray[np.int64]] = {}

    @property
    def cap(self) -> int:
        """Flips worth searching for: fewer than the best set found."""
        return _OUT_OF_REACH - 1 if self.best is None else self.best[0] - 1

    @cached_property
    def levels(self) -> NDArray[np.float64]:
        """The two-sided p each place of the step-down must be below, first to last: place ``j``
        of ``2M`` one-sided p-values is passed below ``q / (2M - j + 1)``."""
        m = len(self.rows)
        return 2.0 * self.q / (2 * m - np.arange(m, dtype=np.float64))

    def costs(self, want: str | None) -> NDArray[np.int64]:
        """The fewest flips that bring each row (down) to each place's level (across): below it in
        a direction, or to or above it (None)."""
        key = (want, self.bound)
        if key not in self._costs:
            self._costs[key] = np.array(
                [row.costs(self.levels, want, self.bound) for row in self.rows]
            )
        return self._costs[key]

    def free(self, index: int, plan: Plan) -> Row:
        """A row as a plan can still move it: an episode the plan already flips for another event
        of the condition ends one way, so it cannot be made to end in this event too."""
        row = self.rows[index]
        taken = {
            (flip["run"], flip["replicate_index"])
            for _, other, move in plan
            if other.config_hash == row.config_hash
            for flip in other.flips(move)
        }
        return row.without(taken) if taken else row

    def bring(self, moves: Iterable[tuple[int, int, str | None]]) -> None:
        """Offer the set that brings each of these rows to the level of a place, in a direction or
        (None) out of the count."""
        plan: Plan = []
        for index, place, want in moves:
            row = self.free(index, plan)
            move = row.cheapest(float(self.levels[place]), want)
            if move is None:
                return
            plan.append((index, row, move))
        self.offer(plan)

    def offer(self, plan: Plan) -> None:
        cost = sum(move.cost for _, _, move in plan)
        if cost == 0 or cost > self.cap:
            return
        moved = list(self.rows)
        for index, row, move in plan:
            moved[index] = row.after(move)
        decided = decide([row.facts for row in moved], self.q, self.threshold, word_only=True)
        if self.wanted(decided.word):
            self.best = (cost, plan)
            self.word = decided.word

    def flips(self) -> tuple[Mapping[str, Any], ...]:
        """The best set's flips, none when there is no set."""
        plan = [] if self.best is None else self.best[1]
        return tuple(flip for _, row, move in plan for flip in row.flips(move))


def fragility(rows: Sequence[Row], *, q: float, threshold: float, events: int) -> Fragility:
    """Search ``rows``, one per row of the pass in the pass's order, for the fewest flips that
    change the word (the module's docstring says how)."""
    greedy = any(isinstance(row, LogrankRow) for row in rows)
    exact = events == 1 and not greedy
    if not rows:
        return Fragility(None, (), NO_FLIPS, exact)
    search = _Search(rows, q, threshold)
    kinds_known = all(row.facts.kind is not None for row in rows)
    present = _present(search, kinds_known)
    absent = [
        way
        for way in (("worse", "safer") if kinds_known else (HIGHER, LOWER))
        if way not in present
    ]
    # A set of so many flips never needs more in one row, so a log-rank row's path is walked no
    # further than the fewest flips could take it.
    bounds = (8, 64, _CAP) if greedy else (search.bound,)
    for bound in bounds:
        search.bound = min(bound, search.cap)
        _add_by_one_row(search, absent, kinds_known)
        for way in absent:
            _add_a_direction(search, way, kinds_known)
        for way in sorted(present):
            _remove_a_direction(search, way, kinds_known)
        if search.best is not None and search.best[0] <= bound:
            break
    if search.before.word in NOTHING_MOVED:
        _switch_the_question(search, search.cap if exact else min(search.cap, _CAP))
    if search.best is None:
        # With no p these numbers of runs can give below the first place's level, no outcomes at
        # all make a row count or give it a limit, whatever the search covered.
        proven = exact or not any(below(row.facts.limits.p_min, search.levels[0]) for row in rows)
        return Fragility(None, (), NO_FLIPS if proven else NONE_FOUND, exact)
    flips = search.flips()
    clearing = None
    if search.before.word in HOLD_WORSE and search.word in HOLD_WORSE:
        clearing = _clear_the_worse(search, bounds)
    return Fragility(len(flips), flips, None, exact, search.word, clearing)


def _clear_the_worse(search: _Search, bounds: Sequence[int]) -> tuple[Mapping[str, Any], ...]:
    """The fewest flips after which no row counts for the worse, none when the search found no such
    set. What ``search`` worked out about each row is read again, not worked out again."""
    clearing = copy.copy(search)
    clearing.best = None
    clearing.wanted = lambda word: word not in HOLD_WORSE
    for bound in bounds:
        clearing.bound = min(bound, clearing.cap)
        _remove_a_direction(clearing, "worse", True)
        if clearing.best is not None and clearing.best[0] <= bound:
            break
    return clearing.flips()


def _present(search: _Search, kinds_known: bool) -> set[str]:
    ways = (
        row.facts.way(kinds_known)
        for row, c in zip(search.rows, search.before.counts, strict=True)
        if c
    )
    return {way for way in ways if way is not None}


def _add_by_one_row(search: _Search, absent: Sequence[str], kinds_known: bool) -> None:
    """The sets that bring one row to the first place no row holds. They are tried before the
    wider searches, which take only a smaller set, so of several sets as small the one named moves
    a single row, the first in the pass's order."""
    counts = search.before.counts
    place = sum(counts)
    for index, row in enumerate(search.rows):
        if counts[index]:
            continue
        for want in (HIGHER, LOWER):
            way = judged(want, row.facts.kind) if kinds_known else want
            if way in absent and int(search.costs(want)[index, place]) <= search.cap:
                search.bring([(index, place, want)])


def _add_a_direction(search: _Search, way: str, kinds_known: bool) -> None:
    """The fewest flips after which some row counts as ``way``. It counts at place ``k`` of the
    step-down when it is below that place's level and other rows are below the levels of the
    places before it; each row takes one place, at its own cost there, so for each ``k`` the
    fewest flips are a least-cost assignment of rows to places. A row that already counts is one
    of them, free where it is and turned round at a cost."""
    from scipy.optimize import linear_sum_assignment

    rise, fall = search.costs(HIGHER), search.costs(LOWER)
    either = np.minimum(rise, fall)
    # Each row's direction that the word reads as ``way``.
    rises = [
        (judged(HIGHER, row.facts.kind) if kinds_known else HIGHER) == way for row in search.rows
    ]
    wanted = np.where(np.array(rises)[:, None], rise, fall)
    # The fewest flips any set for place ``k`` can take: a level is easiest to meet at the last.
    before = np.concatenate([[0], np.cumsum(np.sort(either[:, -1]))])
    for k in range(1, len(search.rows) + 1):
        if int(wanted[:, -1].min()) + int(before[k - 1]) > search.cap:
            return
        cost = np.concatenate([either[:, : k - 1], wanted[:, k - 1 : k]], axis=1)
        chosen, places = linear_sum_assignment(cost)
        if int(cost[chosen, places].sum()) > search.cap:
            continue
        moves = []
        for index, place in zip(chosen.tolist(), places.tolist(), strict=True):
            up = rises[index] if place == k - 1 else rise[index, place] <= fall[index, place]
            if cost[index, place] > 0:
                moves.append((index, place, HIGHER if up else LOWER))
        search.bring(moves)


def _remove_a_direction(search: _Search, gone: str, kinds_known: bool) -> None:
    """The fewest flips after which no row counts as ``gone``. With ``keep`` rows left counting,
    all of them the other way, every other row is at or above the level of the next place: the
    ``keep`` left are the ones that would cost the most to move there. A row is never turned round
    for this: on its way to the other direction it stops counting first."""
    quiet = search.costs(None)
    others = np.array(
        [i for i, row in enumerate(search.rows) if row.facts.way(kinds_known) != gone], dtype=int
    )
    for keep in range(len(others) + 1):
        if keep == len(search.rows):
            return
        cost = quiet[:, keep].copy()
        cost[others[np.argsort(-cost[others], kind="stable")[:keep]]] = 0
        if int(cost.sum()) <= search.cap:
            search.bring((index, keep, None) for index in np.flatnonzero(cost).tolist())


def _switch_the_question(search: _Search, cap: int) -> None:
    rows, tells = search.rows, search.before.tells
    if all(tells.values()):
        # "no significant change": one row that could tell, made unable to.
        for index in tells:
            move = rows[index].cheapest_tell(False, search.threshold, cap)
            if move is not None:
                search.offer([(index, rows[index], move)])
                cap = min(cap, search.cap)
        return
    # "too small to tell": every row that could not, made able to.
    plan: Plan = []
    for index, could in tells.items():
        if not could:
            row = search.free(index, plan)
            move = row.cheapest_tell(True, search.threshold, cap)
            if move is None:
                return
            plan.append((index, row, move))
    search.offer(plan)
