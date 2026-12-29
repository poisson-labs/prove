"""The price ladder of ``sweep --ladder``: what it takes to catch the change a person accepts, one
and a half times that change, and half of it.

A plan answers for one size of change. A person who cannot afford it, or who may be paying for more
than they need, would have to guess another size and ask again; the ladder answers for three at
once, each with its replicates, its price and the command that runs it.

It has no rule of its own for a count or for a price, so a row never disagrees with the plan above
it or the refusal under it. A row's replicates are the fewest the power gate passes (``executor``),
and its price is a plan's at those replicates (``_cost``, and the backend's own estimate of its
compute). What is decided here is which sizes have a row, how many sweeps a row's comparison takes,
what a cap holds of them, and the words. Nothing here runs, opens or writes anything.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from poisson_prove import _cost, _look, stats
from poisson_prove._limits import Design
from poisson_prove.executor import (
    Plan,
    _accepted_mde,
    _paired_reading,
    _plan_design,
    _plan_paired,
    _sized_for_a_pair,
    _smallest_passing,
)

__all__: list[str] = []

#: The most replicates the half-size row is worked out for. The search for a small size is slow, and
#: nobody asked for this one, so past here its row says so and how to ask. The accepted change and
#: the larger one always have their count: a refusal under the ladder may name the first.
MOST_FOR_THE_HALF = 1000


@dataclass(frozen=True)
class Earlier:
    """The run ``--pair-with`` names, as the ladder speaks of it."""

    name: str
    #: The run recorded no target and one was typed, which a new baseline's command then keeps.
    keeps_typed_target: bool


@dataclass(frozen=True)
class Cap:
    """The most a sweep may cost. ``spent`` is what a cloud account's ledger already holds, which
    counts against the cap beside the sweep's own price."""

    usd: float
    spent: float = 0.0

    def over(self, agent: _cost.Agent, compute_usd: float | None, sweeps: int) -> bool:
        """Whether what is priced of ``sweeps`` sweeps is over the cap. For one sweep it is the
        comparison the refusal makes, in decimals where the spec declares a price above 0 and in
        floats where only the compute has one, so a row is marked exactly where its sweep would be
        refused. A price that is the cap is under it."""
        beside = self.spent + (compute_usd or 0.0)
        if agent.declared and not agent.free:
            one = _cost.over(agent, self.usd, compute_usd=beside)
        else:
            one = beside > self.usd
        if one or sweeps == 1:
            return one
        return _exact(self.spent) + _priced(agent, compute_usd) * sweeps > _exact(self.usd)


@dataclass(frozen=True)
class Ladder:
    """The block printed under a plan's first line, and the plan's ``ladder`` object."""

    sentence: str
    #: The rows, the heads first.
    table: list[list[str]]
    #: The size and the command of each row that has one.
    picks: list[tuple[str, str]]
    #: The ``label  value`` lines after them.
    details: list[tuple[str, str]]
    document: dict[str, Any]


@dataclass(frozen=True)
class _Row:
    """A size with its count. ``plan`` is the first of its sweeps, at the fewest replicates that
    pass: the only sweep where the earlier run serves as the baseline, else a new baseline."""

    size: float
    plan: Plan
    agent: _cost.Agent
    compute_usd: float | None
    #: Whether one sweep is over the cap, and whether all of them are; None with no cap.
    over: tuple[bool, bool] | None
    command: str | None

    @property
    def replicates(self) -> int:
        return self.plan.spec.replicates

    @property
    def sweeps(self) -> int:
        return _sweeps(self.plan)

    def record(self) -> dict[str, Any]:
        """The row in the plan's document. A reading the gate did not make is null: a sweep paired
        with an earlier run is read with the paired test alone."""
        cost = _cost.document(self.agent, compute_usd=self.compute_usd, cap=None)
        del cost["cap_usd"]
        whole = cost["total_usd"] is not None
        read = {d.test: d.record()["mde"] for d in _readings(self.plan)}
        one_over, all_over = (None, None) if self.over is None else self.over
        return {
            "accepted": self.size,
            "replicates": self.replicates,
            "rollouts": self.agent.rollouts,
            "sweeps": self.sweeps,
            "rollouts_all_sweeps": self.agent.rollouts * self.sweeps,
            "cost": cost,
            "all_sweeps_usd": self._usd(self.sweeps) if whole else None,
            "over_cap": one_over,
            "all_sweeps_over_cap": all_over,
            "mde": {"fisher": read.get("fisher"), "mcnemar": read.get("mcnemar")},
            "note": None,
            "command": self.command,
        }

    def cells(self) -> list[str]:
        """The row in the table, its mark last."""
        together = self._price(self.sweeps)
        if together == "not priced":
            # The words are in the cell beside it; what the comparison takes is the news here.
            together = _look.counted(self.agent.rollouts * self.sweeps, "rollout")
        return [
            _look.fmt_rate(self.size),
            _look.fmt_count(self.replicates),
            f"{_look.counted(self.agent.rollouts, 'rollout')}, {self._price(1)}",
            f"{_look.counted(self.sweeps, 'sweep')}, {together}",
            self.mark,
        ]

    @property
    def mark(self) -> str:
        """Which of the row's prices is over the cap."""
        one_over, all_over = self.over or (False, False)
        return "one sweep" if one_over else "both sweeps" if all_over else ""

    def _usd(self, sweeps: int) -> float:
        return float(_priced(self.agent, self.compute_usd) * sweeps)

    def _price(self, sweeps: int) -> str:
        """The price of ``sweeps`` sweeps: the sum where both parts are figures, else the part that
        is one and a word for the other. ``$0`` is said only where both parts are 0."""
        usd = self._usd(sweeps)
        figure = f"~{_look.fmt_dollars(usd)}" if usd else "$0"
        if self.agent.declared and self.compute_usd is not None:
            return figure
        if self.agent.declared:
            return f"{figure} + compute" if usd else "compute not priced"
        return f"{figure} compute only" if usd else "not priced"


def build(
    p: Plan,
    *,
    needed: int | None,
    compute: Callable[[int], float | None],
    command: Callable[[float, int, int], str],
    cap: Cap | None = None,
    earlier: Earlier | None = None,
    rehearsal: _cost.Rehearsal = _cost.NOT_REHEARSED,
) -> Ladder:
    """The ladder of the plan ``p``. ``needed`` is the count a refusal of ``p`` already found, which
    is the accepted change's; ``compute`` the backend's estimate for a number of rollouts, None
    where it has none; ``command`` the sweep of a row, by its size, its replicates and its sweeps;
    ``earlier`` the run ``p`` is paired with; ``rehearsal`` the calls each row's sweep would make
    before a node starts, which its price counts as its own plan's does."""
    accepted = _accepted_mde(p)
    sizes, left_out = _sizes(accepted)
    counted: dict[float, Plan] = {}
    beyond: float | None = None
    for size in sizes:
        first = _first_sweep(p, size)
        if size < accepted and not _passes(_at(first, MOST_FOR_THE_HALF)):
            beyond = size
        elif size == accepted and needed is not None:
            counted[size] = _at(first, needed)
        else:
            counted[size] = _at(first, _fewest(first))
    own = counted.get(accepted)
    rows = []
    for size, plan in counted.items():
        if own is not None and plan is not own and plan.spec.replicates == own.spec.replicates:
            # Two sizes that take one count are one row, and the size asked for is its name.
            why = f"as many replicates as {_look.fmt_rate(accepted)} takes"
            left_out.append((_look.fmt_rate(size), why))
            continue
        rows.append(
            _row(size, plan, compute=compute, command=command, cap=cap, rehearsal=rehearsal)
        )
    typed = p.max_mde_accepted is not None
    yours = f"yours is {_look.fmt_rate(accepted)} ({'--max-mde' if typed else 'the default'})"
    return Ladder(
        sentence=f"what it takes to catch each size of change in an outcome's rate; {yours}",
        table=_table(rows, beyond),
        picks=[(_look.fmt_rate(r.size), r.command) for r in rows if r.command is not None],
        details=[
            *_cap_line(rows, cap),
            *_beyond_line(beyond),
            *_left_out_line(left_out),
            ("sweeps", _sweeps_line(p, rows, earlier)),
            (
                "catch",
                f"flagged at least {_look.times_in(stats.POWER)} when one condition's rate alone "
                "changes by that much; a smaller change can go unseen",
            ),
        ],
        document={
            "accepted": accepted,
            "accepted_source": "typed" if typed else "default",
            "power": stats.POWER,
            "paired_with_replicates": None if p.paired_with is None else p.paired_replicates,
            "rows": [*(r.record() for r in rows), *_beyond_record(beyond)],
        },
    )


# ---------- the sizes ----------


def _sizes(accepted: float) -> tuple[list[float], list[tuple[str, str]]]:
    """The sizes that have a row, the largest first since it is the cheapest, and the others, each
    with why it has none. The accepted change is used to its last digit, so that its row is the
    plan's own design. The other two are this module's choice and are rounded to what is printed,
    before anything is asked of them: a size is the number the person reads and types."""
    sizes: list[float] = []
    left_out: list[tuple[str, str]] = []
    for size, words in (
        (round(accepted * 1.5, 3), "one and a half times yours"),
        (accepted, None),
        (round(accepted * 0.5, 3), "half of yours"),
    ):
        shown = _look.fmt_rate(size)
        if size >= 1.0:
            left_out.append((shown, "a size of 1 or more asks nothing of a design"))
        elif words is not None and shown == _look.fmt_rate(0.0):
            left_out.append((words, f"{shown} at three decimals"))
        elif words is not None and shown == _look.fmt_rate(accepted):
            left_out.append((words, "the same as yours at three decimals"))
        else:
            sizes.append(size)
    return sizes, left_out


# ---------- the counts ----------


def _first_sweep(p: Plan, size: float) -> Plan:
    """The plan of the first sweep a comparison at ``size`` takes. Where the earlier run is long
    enough for that size it is ``p``'s own, paired with that run. Where it is too short no sweep
    paired with it would pass, so it is a new baseline, paired with nothing."""
    asked = replace(p, max_mde_accepted=size)
    if p.paired_with is None or p.paired_replicates is None:
        return asked
    at_its_size = replace(p.spec, replicates=p.paired_replicates)
    if _paired_reading(at_its_size, threshold=size).passes:
        return asked
    return replace(asked, paired_replicates=None, paired_with=None)


def _at(p: Plan, replicates: int) -> Plan:
    """``p`` at another number of replicates. An earlier run that recorded none is read as being as
    long as the sweep, as the gate reads it."""
    unrecorded = p.paired_replicates is not None and p.paired_with is None
    return replace(
        p,
        spec=replace(p.spec, replicates=replicates),
        paired_replicates=replicates if unrecorded else p.paired_replicates,
    )


def _sweeps(p: Plan) -> int:
    """How many sweeps a comparison takes that starts with ``p``: a sweep the gate also reads as the
    first half of a pair needs the other half."""
    return 2 if _sized_for_a_pair(p) else 1


def _readings(p: Plan) -> list[Design]:
    """The gate's readings of ``p``: two of a sweep paired with nothing, which the next sweep pairs
    with, and one of a sweep that is itself paired."""
    paired = _plan_paired(p)
    return [_plan_design(p), *([] if paired is None else [paired])]


def _passes(p: Plan) -> bool:
    return all(reading.passes for reading in _readings(p))


def _fewest(p: Plan) -> int:
    """The fewest replicates at which the gate passes ``p``, by the search a refusal makes. One
    replicate can flag nothing, so the search starts above it."""
    return _smallest_passing(
        replace(p.spec, replicates=1),
        _accepted_mde(p),
        p.paired_replicates,
        both=_sized_for_a_pair(p),
        earlier_recorded=p.paired_with is not None,
    )


# ---------- the prices ----------


def _exact(usd: float) -> Decimal:
    return Decimal(repr(float(usd)))


def _priced(agent: _cost.Agent, compute_usd: float | None) -> Decimal:
    """What Prove can price of one sweep, to the last digit: a part with no figure adds nothing."""
    return (agent.exact or Decimal(0)) + _exact(compute_usd or 0.0)


def _row(
    size: float,
    plan: Plan,
    *,
    compute: Callable[[int], float | None],
    command: Callable[[float, int, int], str],
    cap: Cap | None,
    rehearsal: _cost.Rehearsal,
) -> _Row:
    rollouts, sweeps = plan.spec.total_rollouts(), _sweeps(plan)
    agent = _cost.agent_of(plan.spec, rollouts, rehearsal=rehearsal)
    compute_usd = compute(rollouts)
    over = None
    if cap is not None:
        over = (cap.over(agent, compute_usd, 1), cap.over(agent, compute_usd, sweeps))
    # Prove would refuse a sweep that is over the cap, so there is no command to give.
    refused = over is not None and over[0]
    typed = None if refused else command(size, plan.spec.replicates, sweeps)
    return _Row(size, plan, agent, compute_usd, over, typed)


# ---------- the words ----------


def _table(rows: Sequence[_Row], beyond: float | None) -> list[list[str]]:
    """The rows under their heads. The last column is there only when a row is marked."""
    table = [["change", "replicates", "one sweep", "in all", "over your cap"]]
    table += [row.cells() for row in rows]
    if beyond is not None:
        most = f"over {_look.fmt_count(MOST_FOR_THE_HALF)}"
        table.append([_look.fmt_rate(beyond), most, "", "", ""])
    return table if any(row.mark for row in rows) else [cells[:-1] for cells in table]


def _cap_line(rows: Sequence[_Row], cap: Cap | None) -> list[tuple[str, str]]:
    """What each mark means for the command beside it. A row's price does not show what a cloud
    account's ledger already holds, so the line ends with it."""

    def marked(mark: str) -> str:
        return ", ".join(_look.fmt_rate(row.size) for row in rows if row.mark == mark)

    said = []
    if one := marked("one sweep"):
        said.append(f"{one}: one sweep is over, so Prove would refuse it and there is no command")
    if both := marked("both sweeps"):
        said.append(
            f"{both}: both sweeps together are over, and Prove checks each sweep as it starts"
        )
    if said and cap is not None and cap.spent:
        said.append(f"counting the {_look.fmt_dollars(cap.spent)} already in the ledger")
    return [("cap", "; ".join(said))] if said else []


def _beyond_line(beyond: float | None) -> list[tuple[str, str]]:
    if beyond is None:
        return []
    return [
        ("beyond", f"to work out {_look.fmt_rate(beyond)}, ask for it: --max-mde {beyond!r}"),
    ]


def _beyond_record(beyond: float | None) -> list[dict[str, Any]]:
    """The half-size row past the bound: the keys of every row, null but for its size and why."""
    if beyond is None:
        return []
    unknown = dict.fromkeys(
        (
            "replicates",
            "rollouts",
            "sweeps",
            "rollouts_all_sweeps",
            "cost",
            "all_sweeps_usd",
            "over_cap",
            "all_sweeps_over_cap",
            "mde",
        )
    )
    note = f"takes more than {_look.fmt_count(MOST_FOR_THE_HALF)} replicates of each condition"
    return [{"accepted": beyond, **unknown, "note": note, "command": None}]


def _left_out_line(left_out: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    """The sizes with no row, those with one reason together."""
    named: dict[str, list[str]] = {}
    for size, why in left_out:
        named.setdefault(why, []).append(size)
    said = "; ".join(f"{' and '.join(sizes)}: {why}" for why, sizes in named.items())
    return [("left out", said)] if said else []


def _sweeps_line(p: Plan, rows: Sequence[_Row], earlier: Earlier | None) -> str:
    """How many sweeps a comparison takes and what each ``pick`` line is the first of. Code that is
    changed in place keeps its name, so Prove cannot tell a new baseline from the change it is to be
    compared with: the line says which of the two the person must sweep."""
    then = "then your change; the first prints the second's command when it ends"
    if earlier is None:
        return f"a comparison is two: the pick line now, {then}"
    run, sweeps = f'run "{earlier.name}"', {row.sweeps for row in rows}
    if p.paired_with is None:
        return f"1: {run} recorded no replicates, so it is taken to be as long as the row"
    said = []
    if 1 in sweeps:
        said.append(f"1 where {run} is long enough to compare with")
    if 2 in sweeps:
        said.append(
            f"2 where {'it' if said else run} is too short: the pick line sweeps a new baseline "
            "now, which must be your agent as it was before the change (code changed in place has "
            f"the same name), {then}"
        )
        if earlier.keeps_typed_target:
            said.append(
                f"{run} recorded no target, so the pick line keeps your --target: point it at your "
                "agent as it was before the change"
            )
    return "; ".join(said)
