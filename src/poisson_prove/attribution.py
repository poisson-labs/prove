"""Change attribution: which single changes of a change set moved the agent in replayed runs.

A change set is several changes that shipped together. An attribution replays the agent with
none of them applied (the arm ``all-before``), with all of them applied (``all-after``) and,
when two or more changes are tested, with each one applied alone (``only-<key>``), every arm on
the same seeds, so a conversation in one arm has its counterpart in every other.

**The gate.** All-after is compared with all-before over every condition of the plan and every
event: one row per condition and event, ``M_g`` rows. A row is the paired test on its matched
pairs, read one way at a time (``stats.one_sided_p``), and the rows that moved are those Holm's
step-down counts over both directions of every row (``stats.holm_directional``) at the level
``q``. The gate moved when some row counts.

**The candidates.** When the gate moved, each tested change's own arm is compared with
all-before over the conditions that change reaches: ``M`` rows over all the tested changes, one
family, corrected the same way at ``q``, apart from the gate's. A change is named when one of
its rows counts. A change whose arm did not end whole keeps its rows in the family at a p of 1,
so the family never shrinks on what was learned after the plan was written. With one tested
change there is no second family: the gate is that change's test.

**What the level bounds.** A change set in which nothing changed names a change at most ``q``
of the time, per change set checked, before any result is seen. It is not a share of the changes
named.

**The limits.** Every row carries the smallest change its test would catch at the stated power
if that condition alone changed, from where all-before was. A candidate's row carries the naming
limit beside it: the smallest change that the row's test and the gate's would both catch, which
assumes no other change in the change set offsets this one in all-after.

**The flags and the interval** (Benjamini-Hochberg over a family's two-sided p-values; Tango's
interval on the matched pairs) are shown on every row and decide no word.

``decide`` computes the whole decision from counts. ``gate`` and ``attribute`` read the counts
from a store as a paired comparison of the same runs reads them, call ``decide``, and
``attribute`` saves the result. A plan or runs that cannot be judged are answered with a
``Refused``, never an exception.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from poisson_prove import _limits, stats
from poisson_prove import diff as _diff
from poisson_prove._level import below
from poisson_prove.store import RunManifest, Store

if TYPE_CHECKING:
    import pandas as pd

__all__ = [
    "Attributed",
    "Candidate",
    "Counts",
    "Decision",
    "GateAnswer",
    "PLAN_FORMAT",
    "REFUSALS",
    "RESULT_FORMAT",
    "Reading",
    "Refused",
    "SENTENCES",
    "STATEMENTS",
    "attribute",
    "combine_readings",
    "decide",
    "gate",
    "read_plan",
    "stage_inputs",
]

#: The format of the plan an attribution is computed from, as ``read_plan`` returns it.
PLAN_FORMAT = "poisson-prove.attribution-plan/1"
#: The format of a saved attribution's result.
RESULT_FORMAT = "poisson-prove.attribution/1"

#: The closed list of reasons a plan or its runs are refused with, in the order they are checked.
REFUSALS: tuple[str, ...] = (
    "plan_invalid",
    "mode_not_built",
    "no_tested_candidate",
    "event_kind_missing",
    "pins_not_isolated",
    "arm_not_whole",
    "salt_mismatch",
    "event_kind_conflict",
    "unit_mismatch",
    "arm_empty",
    "mixed_cases",
    "not_paired",
    "conditions_missing",
)

#: The closed list of codes a result's statements are taken from, in the order a result lists
#: them.
STATEMENTS: tuple[str, ...] = (
    "gate_not_moved",
    "gate_could_not_tell",
    "one_candidate",
    "named",
    "not_named",
    "direction_explained",
    "no_single_change_explained",
    "named_other_way",
    "nothing_blamed",
    "not_tested",
    "held",
    "measured_with_held",
    "gate_blind",
    "limits_are_estimates",
    "no_offset_assumed",
    "attempt",
    "sequence",
)

#: The one-line sentence of a result, by case: ``{word}`` is the gate's word, ``{n}`` the number
#: of changes named, ``{m}`` the number tested, ``{direction}`` ``worse`` or ``safer``.
SENTENCES: dict[str, str] = {
    "still": (
        "Replay showed no significant change with every tested change applied. Nothing is blamed."
    ),
    "small": (
        "Replay was too small to tell whether the tested changes moved the agent. "
        "Nothing is blamed."
    ),
    "one": "Replay moved with the one tested change applied: {word}.",
    "explained": (
        "Replay moved with every tested change applied: {word}. {n} of {m} tested changes named."
    ),
    "unexplained": (
        "Replay moved with every tested change applied: {word}. No single change explained it."
    ),
    "part": (
        "Replay moved with every tested change applied: {word}. "
        "No single change explained the {direction} direction; {n} of {m} tested changes named."
    ),
}

_BEFORE = "all-before"
_AFTER = "all-after"
_STILL = "no significant change"
_SMALL = "too small to tell"
_DIRECTIONS = ("worse", "safer")
_WHOLE = "whole"
_FLAG_RULE = "benjamini-hochberg"
_VERDICT_RULE = "holm-one-sided"


# ---------- the types ----------


@dataclass(frozen=True, kw_only=True)
class Counts:
    """One row's counts: an event in a condition, over the matched pairs of all-before and a
    later arm. ``n01`` pairs had the event in the later arm only, ``n10`` in all-before only, and
    ``events_before`` is all-before's count over the pairs. On a candidate's row
    ``naming_pairs`` and ``naming_events_before`` are the pairs and all-before's count the naming
    limit is computed on; None means the row's own."""

    event: str
    config_hash: str
    config: Mapping[str, Any]
    scenario: str
    pairs: int
    n01: int
    n10: int
    events_before: int
    naming_pairs: int | None = None
    naming_events_before: int | None = None


@dataclass(frozen=True, kw_only=True)
class Candidate:
    """One tested change: its key, the number of rows it has in the candidates' family, and its
    rows. ``rows`` is None when it has no whole arm of its own to read; its ``n_rows`` rows are
    then in the family with a p of 1 either way."""

    key: str
    n_rows: int
    rows: Sequence[Counts] | None


@dataclass(frozen=True, kw_only=True)
class Decision:
    """What ``decide`` returns: the two families' sizes and the parts of a result that are
    computed from counts alone."""

    M_g: int
    M: int
    gate: Mapping[str, Any]
    candidates_family: Mapping[str, Any]
    candidates: Sequence[Mapping[str, Any]]
    explained: Mapping[str, Any]
    statements: Sequence[Mapping[str, Any]]


@dataclass(frozen=True, kw_only=True)
class GateAnswer:
    """The gate's answer: whether it moved, and its word."""

    moved: bool
    word: str


@dataclass(frozen=True, kw_only=True)
class Attributed:
    """A saved attribution: its id, the gate's answer, and for each candidate of the plan its
    key, its word (or None) and the reason it has none (or None)."""

    id: str
    gate: GateAnswer
    candidates: tuple[tuple[str, str | None, str | None], ...]


@dataclass(frozen=True, kw_only=True)
class Refused:
    """A plan or runs that cannot be judged: one word of ``REFUSALS`` and what it is about."""

    reason: str
    detail: str | None = None


@dataclass(frozen=True, kw_only=True)
class Reading:
    """One candidate's word under two readings of the same runs, combined: the word both
    readings share (None when they share none), whether it is named, both readings' words, and
    the reading the difference rests on (1 or 2) when only one named it."""

    word: str | None
    named: bool
    words: tuple[str | None, str | None]
    rests_on: int | None


# ---------- the plan ----------

_PLAN_KEYS = (
    "change_set",
    "try",
    "attempt",
    "interim",
    "mode",
    "stage_index",
    "parent_attribution_id",
    "plan_budget",
    "q",
    "power",
    "accepted_change",
    "events",
    "scenario_axis",
    "scenarios",
    "tested",
    "reaches",
    "not_tested",
    "gate_blind",
    "arms",
    "all_before",
    "paired_with",
)
_BUDGET_KEYS = frozenset({"q", "power", "stages", "range", "attempts_planned"})
_NOT_TESTED_KEYS = frozenset(
    {"candidate", "reason", "service", "kind", "side", "held_at", "other_way"}
)
#: Where a candidate the plan did not test was held in every arm; null is outside the replay.
_HELD_AT = ("before", "after", None)
_PIN_KEYS = frozenset({"service", "kind", "how", "ref", "route", "side", "version", "declared"})


def _whole_number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _decimal(value: Any) -> bool:
    """A number written as text, as the plan carries its settings."""
    if not isinstance(value, str):
        return False
    try:
        return math.isfinite(float(value))
    except ValueError:
        return False


def _list_of_text(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _budget(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and set(value) == _BUDGET_KEYS
        and _decimal(value["q"])
        and _decimal(value["power"])
        and _whole_number(value["stages"])
        and (value["range"] is None or _whole_number(value["range"]))
        and _whole_number(value["attempts_planned"])
        and value["attempts_planned"] >= 1
    )


def _arm_lists(value: Any) -> bool:
    if not isinstance(value, list):
        return False
    for arm in value:
        if not (
            isinstance(arm, Mapping)
            and isinstance(arm.get("arm"), str)
            and isinstance(arm.get("pins"), str)
            and isinstance(arm.get("list"), Mapping)
            and isinstance(arm["list"].get("entries"), list)
        ):
            return False
        for entry in arm["list"]["entries"]:
            if not (isinstance(entry, Mapping) and _PIN_KEYS <= set(entry)):
                return False
    return True


_TYPES: dict[str, Any] = {
    "change_set": lambda v: isinstance(v, str),
    "try": _whole_number,
    "attempt": lambda v: _whole_number(v) and v >= 1,
    "interim": lambda v: v is False,
    "mode": lambda v: isinstance(v, str),
    "stage_index": _whole_number,
    "parent_attribution_id": lambda v: v is None or isinstance(v, str),
    "plan_budget": _budget,
    "q": _decimal,
    "power": _decimal,
    "accepted_change": _decimal,
    "events": lambda v: (
        isinstance(v, list)
        and all(isinstance(e, Mapping) and isinstance(e.get("name"), str) for e in v)
    ),
    "scenario_axis": lambda v: isinstance(v, str),
    "scenarios": _list_of_text,
    "tested": _list_of_text,
    "reaches": lambda v: isinstance(v, Mapping),
    "not_tested": lambda v: (
        isinstance(v, list)
        and all(isinstance(e, Mapping) and _NOT_TESTED_KEYS <= set(e) for e in v)
    ),
    "gate_blind": _list_of_text,
    "arms": _arm_lists,
    "all_before": lambda v: v == _BEFORE,
    "paired_with": lambda v: v == _BEFORE,
}


def _arm_names(tested: Sequence[str]) -> list[str]:
    """The arms of a plan, in order: the two of the gate and, with two or more tested changes,
    one per tested change."""
    own = [f"only-{key}" for key in tested] if len(tested) >= 2 else []
    return [_BEFORE, _AFTER, *own]


def _not_well_formed(plan: Mapping[str, Any]) -> str | None:
    """The key that makes a plan not well formed, or None."""
    for key in _PLAN_KEYS:
        if key not in plan or not _TYPES[key](plan[key]):
            return key
    for key in ("q", "power"):
        if plan[key] != plan["plan_budget"][key]:
            return key
    if not 0.0 < float(plan["q"]) < 1.0:
        return "q"
    if not 0.0 < float(plan["power"]) < 1.0:
        return "power"
    if not 0.0 < float(plan["accepted_change"]) <= 1.0:
        return "accepted_change"
    if plan["plan_budget"]["stages"] < 1:
        return "plan_budget"
    names = [event["name"] for event in plan["events"]]
    if not names or len(set(names)) != len(names):
        # no event to compare, or one named twice
        return "events"
    tested, scenarios, reaches = plan["tested"], plan["scenarios"], plan["reaches"]
    if len(set(tested)) != len(tested):
        return "tested"
    held = [entry["candidate"] for entry in plan["not_tested"]]
    if (
        not all(isinstance(key, str) for key in held)
        or len(set(held)) != len(held)
        or not set(held).isdisjoint(tested)
        or any(entry["held_at"] not in _HELD_AT for entry in plan["not_tested"])
    ):
        # a candidate the plan did not test is a key, named once, never also tested, and held
        # before, after, or outside the replay (null)
        return "not_tested"
    if set(reaches) != set(tested):
        return "reaches"
    for key in tested:
        reached = reaches[key]
        if not _list_of_text(reached) or not reached:
            return "reaches"
        if reached != [name for name in scenarios if name in reached]:
            # a scenario the plan does not hold, one named twice, or out of the plan's order
            return "reaches"
    if [arm["arm"] for arm in plan["arms"]] != _arm_names(tested):
        return "arms"
    return None


def _pin_state(entry: Mapping[str, Any]) -> tuple[Any, Any, Any]:
    """What a pin is held at: how it is pinned, its side and its version, and nothing else."""
    return entry["how"], entry["side"], entry["version"]


def _pins_not_isolated(plan: Mapping[str, Any]) -> str | None:
    """The first arm whose pins break the rule that every arm lists the same pins and differs
    from all-before only in the tested changes it applies, or None. A pin list that gives its
    ``arm`` names its own arm, a null among them, which names no arm and so not its own. One that
    gives its ``candidate`` names its own: an ``only-<key>`` arm's list names ``<key>``, and the
    lists of all-before and all-after name none; a null ``candidate`` names none and is checked
    by the list's ``arm`` and pins. A list that names neither cannot be told from another's, so
    the pins themselves are all that is checked of it."""
    for arm in plan["arms"]:
        listed = arm["list"]
        name = str(arm["arm"])
        own_key = name[len("only-") :] if name.startswith("only-") else None
        if "arm" in listed and listed["arm"] != name:
            return name
        if listed.get("candidate") is not None and listed["candidate"] != own_key:
            return name
    pins: dict[str, list[Mapping[str, Any]]] = {
        arm["arm"]: arm["list"]["entries"] for arm in plan["arms"]
    }
    before, after = pins[_BEFORE], pins[_AFTER]
    keys = [(entry["service"], entry["kind"]) for entry in before]
    own = {at for at, entry in enumerate(before) if entry["side"] == "before"}
    others_held = all(entry["side"] is None for at, entry in enumerate(before) if at not in own)
    if len(own) != len(plan["tested"]) or not others_held:
        return _BEFORE
    for name, entries in pins.items():
        if [(entry["service"], entry["kind"]) for entry in entries] != keys:
            return name
    for at, (earlier, later) in enumerate(zip(before, after, strict=True)):
        if at in own:
            applied = (
                later["side"] == "after"
                and later["how"] == earlier["how"]
                and later["version"] != earlier["version"]
            )
            if not applied:
                return _AFTER
        elif _pin_state(later) != _pin_state(earlier):
            return _AFTER
    seen: set[int] = set()
    for name, entries in pins.items():
        if name in (_BEFORE, _AFTER):
            continue
        applied_at = [at for at, entry in enumerate(entries) if entry["side"] == "after"]
        if len(applied_at) != 1 or applied_at[0] not in own or applied_at[0] in seen:
            return name
        seen.add(applied_at[0])
        for at, entry in enumerate(entries):
            wanted = after[at] if at == applied_at[0] else before[at]
            if _pin_state(entry) != _pin_state(wanted):
                return name
    return None


def read_plan(plan: Mapping[str, Any]) -> dict[str, Any] | Refused:
    """The plan as an attribution reads it: ``schema``, then the keys it reads, in their order,
    each as given. Every other key is dropped, so two plans that differ only in those read the
    same. A plan is refused when it is not well formed (``plan_invalid``, with the key: among
    others a ``q`` or a ``power`` outside 0 to 1, an ``accepted_change`` of 0 or less or over 1,
    no event, an event or a tested change named twice, a candidate not tested that is also
    tested, named twice, or held other than before, after or outside the replay), names a mode
    or a stage that is not
    built, a plan of more than one stage among them (``mode_not_built``), tests no change
    (``no_tested_candidate``), has an event whose kind is not ``failure`` or ``success``
    (``event_kind_missing``, with the event), or has an arm that differs from all-before in more
    or less than the changes it applies, or whose pin list names another arm (an ``arm`` given as
    null among them) or another candidate (``pins_not_isolated``, with the arm). Opens no store."""
    key = _not_well_formed(plan)
    if key is not None:
        return Refused(reason="plan_invalid", detail=key)
    flat_stage = plan["stage_index"] == 0 and plan["plan_budget"]["stages"] == 1
    if plan["mode"] == "bisection" or (plan["mode"] == "flat" and not flat_stage):
        return Refused(reason="mode_not_built")
    if plan["mode"] != "flat":
        return Refused(reason="plan_invalid", detail="mode")
    if not plan["tested"]:
        return Refused(reason="no_tested_candidate")
    for event in plan["events"]:
        if event.get("kind") not in _diff.KINDS:
            return Refused(reason="event_kind_missing", detail=event["name"])
    arm = _pins_not_isolated(plan)
    if arm is not None:
        return Refused(reason="pins_not_isolated", detail=arm)
    return {"schema": PLAN_FORMAT, **{key: plan[key] for key in _PLAN_KEYS}}


def stage_inputs(plan_budget: Mapping[str, Any], stage_index: int) -> tuple[float, float]:
    """The level and the power one stage of a plan is tested at, from its budget. A flat plan
    has one stage, index 0: the budget's level over the attempts planned (the level itself
    unless a sequence of attempts was declared before the first), at the budget's power. Any
    other stage raises ``ValueError``: no other is built. So do a level or a power that is not
    between 0 and 1, and attempts that are not a whole number of one or more."""
    if stage_index != 0 or plan_budget["stages"] != 1:
        raise ValueError(
            f"only stage 0 of a plan of one stage is built, got stage {stage_index!r} of "
            f"{plan_budget['stages']!r}"
        )
    q, power = float(plan_budget["q"]), float(plan_budget["power"])
    _require_settings(q=q, power=power)
    planned = plan_budget["attempts_planned"]
    attempts = _diff._as_whole(planned)
    if attempts is None or attempts < 1:
        raise ValueError(f"attempts_planned must be a whole number of one or more, got {planned!r}")
    return q / attempts, power


# ---------- numbers that cannot be ----------


def _require_settings(*, q: float, power: float, accepted_change: float = 1.0) -> None:
    """Refuse a level or a power that is not between 0 and 1, and an accepted change that is not
    above 0 and at most 1: the ranges a plan is read with."""
    for name, value in (("q", q), ("power", power)):
        if not 0.0 < value < 1.0:
            raise ValueError(f"{name} must be above 0 and below 1, got {value!r}")
    if not 0.0 < accepted_change <= 1.0:
        raise ValueError(f"accepted_change must be above 0 and at most 1, got {accepted_change!r}")


def _plain(row: Counts) -> Counts | None:
    """The row with its counts as plain ``int``, or None when one is not a whole number of 0 or
    more. A NumPy type that holds nothing below 0 cannot say a fall: 0 less 8 is 4294967288."""
    counts: dict[str, Any] = {}
    for name in ("pairs", "n01", "n10", "events_before", "naming_pairs", "naming_events_before"):
        count = getattr(row, name)
        if count is None and name.startswith("naming"):
            counts[name] = None
            continue
        counts[name] = whole = _diff._as_whole(count)
        if whole is None or whole < 0:
            return None
    return dataclasses.replace(row, **counts)


def _impossible(row: Counts) -> str | None:
    """What two arms could not have given in a row's counts, or None."""
    naming_pairs = row.pairs if row.naming_pairs is None else row.naming_pairs
    naming_events = (
        row.events_before if row.naming_events_before is None else row.naming_events_before
    )
    if row.events_before > row.pairs:
        return f"{row.events_before} events before in {row.pairs} pairs"
    if row.n10 > row.events_before:
        return f"n10 is {row.n10}, over the {row.events_before} events before"
    if row.n01 > row.pairs - row.events_before:
        return (
            f"n01 is {row.n01}, over the {row.pairs - row.events_before} of {row.pairs} pairs "
            "without the event before"
        )
    # Naming pairs without the event can outnumber the row's: the naming limit is cut at the
    # smallest of the three arms' horizons, and an event later than that is none there.
    if naming_pairs > row.pairs or naming_events > min(naming_pairs, row.events_before):
        return (
            f"{naming_events} events in {naming_pairs} naming pairs are not among "
            f"{row.events_before} in {row.pairs}"
        )
    return None


def _require_counts(rows: Sequence[Counts]) -> list[Counts]:
    """The rows with their counts as plain ``int``. A row whose counts no two arms could have given
    is refused, naming its condition and event."""
    plain = []
    for row in rows:
        counted = _plain(row)
        if counted is None:
            wrong: str | None = "a count is not a whole number of 0 or more"
        else:
            wrong = _impossible(counted)
            plain.append(counted)
        if wrong is not None:
            raise ValueError(
                f"the counts of {row.event!r} in the condition {row.config_hash} cannot be: {wrong}"
            )
    return plain


# ---------- the decision ----------


@lru_cache(maxsize=1 << 18)
def _tails(n01: int, n10: int) -> tuple[float, float, float]:
    """A row's p for a rise, for a fall, and the two-sided p: twice the smaller, at most 1."""
    rise, fall = stats.one_sided_p(n01, n10)
    return rise, fall, min(1.0, 2.0 * min(rise, fall))


@dataclass(frozen=True)
class _Reads:
    """What a row holds about its limits, and the answer to whether it could tell a change of
    the accepted size: the fields as the row carries them, the answer, and the largest limit
    the question read."""

    fields: tuple[tuple[str, Any], ...]
    could_tell: bool
    largest: float | None


def _shown(naming: _limits.Limit, row: _limits.Limit) -> _limits.Limit:
    """The naming limit as a row shows it, never below the row's own limit: a change the row's
    test cannot catch cannot be named. Where the row's own test has no limit the row says why,
    whatever the replicates in all three arms have room for."""
    if row.value is None:
        return _limits.Limit(None, row.note)
    if naming.value is None:
        return naming
    return _limits.Limit(max(naming.value, row.value), None)


def _asked(limits: _limits.Limits, accepted_change: float) -> tuple[bool, bool]:
    """Whether a row with these limits is asked if it could catch the accepted change as a rise,
    and as a fall: it is not where there is no room for it."""
    size = min(accepted_change, max(limits.room_rise, limits.room_fall))
    return bool(limits.room_rise >= size - 1e-12), bool(limits.room_fall >= size - 1e-12)


def _missed(limits: _limits.Limits, accepted_change: float) -> tuple[bool, bool]:
    """Each way a row with these limits is asked and cannot catch the accepted change."""
    size = min(accepted_change, max(limits.room_rise, limits.room_fall))
    rise, fall = (
        asked and (limit.value is None or limit.value > size + 1e-12)
        for asked, limit in zip(
            _asked(limits, accepted_change), (limits.rise, limits.fall), strict=True
        )
    )
    return rise, fall


@lru_cache(maxsize=1 << 16)
def _reads(
    events_before: int,
    pairs: int,
    level_row: float,
    power: float,
    accepted_change: float,
    naming: tuple[int, int, float] | None,
) -> _Reads:
    """The limit fields of one row and its answer. A gate's row (``naming`` None) reads its own
    limit; a candidate's row reads its naming limit, computed on ``naming``'s pairs, all-before's
    count over them and the gate's level. Those pairs can lack the room the row's own have, so a
    candidate's row is also asked each way its own limits say it could not tell, and then it could
    not."""
    own = _limits.paired_limits(events_before, pairs, level_row, power)
    fields: list[tuple[str, Any]] = [
        ("mde_rise", own.rise.value),
        ("mde_fall", own.fall.value),
        ("mde_rise_note", own.rise.note),
        ("mde_fall_note", own.fall.note),
    ]
    read = own
    shown: list[tuple[str, Any]] = []
    if naming is not None:
        naming_pairs, naming_events, level_gate = naming
        named = _limits.naming_limits(naming_events, naming_pairs, level_row, level_gate, power)
        read = dataclasses.replace(
            named, rise=_shown(named.rise, own.rise), fall=_shown(named.fall, own.fall)
        )
        shown = [
            ("naming_rise", read.rise.value),
            ("naming_fall", read.fall.value),
            ("naming_rise_note", read.rise.note),
            ("naming_fall_note", read.fall.note),
            ("naming_pairs", naming_pairs),
            ("naming_events_before", naming_events),
        ]
    asked_rise, asked_fall = _asked(read, accepted_change)
    could_tell, largest = read.could_tell(accepted_change)
    if naming is not None:
        missed_rise, missed_fall = _missed(own, accepted_change)
        asked_rise, asked_fall = asked_rise or missed_rise, asked_fall or missed_fall
        if missed_rise or missed_fall:
            could_tell, largest = False, None
    fields += [
        ("asked_rise", asked_rise),
        ("asked_fall", asked_fall),
        ("could_tell", bool(could_tell)),
    ]
    return _Reads(tuple(fields + shown), bool(could_tell), largest)


def _set_word(words: Sequence[str | None]) -> str | None:
    """The word of a set of rows from the rows that count: ``trade`` when some count each way."""
    worse, safer = "worse" in words, "safer" in words
    if worse and safer:
        return "trade"
    return "worse" if worse else "safer" if safer else None


def _nothing_moved(reads: Sequence[_Reads]) -> tuple[str, float | None]:
    """The word of a set of rows none of which counts: ``no significant change`` with the
    largest limit the question read when every row could tell, else ``too small to tell``."""
    if all(read.could_tell for read in reads):
        limits = [read.largest for read in reads if read.largest is not None]
        return _STILL, (max(limits) if limits else None)
    return _SMALL, None


@dataclass(frozen=True)
class _Family:
    """One family, read: its rows as a result holds them (one per slot that has counts), each
    row's limit reading, and the family's flag counts and interval level."""

    rows: list[dict[str, Any]]
    reads: list[_Reads]
    n_flagged: int
    n_flagged_only: int
    interval_level: float


def _read_family(
    slots: Sequence[Counts | None],
    *,
    kinds: Mapping[str, str],
    q: float,
    power: float,
    accepted_change: float,
    level_gate: float | None,
    intervals: bool,
) -> _Family:
    """Test and correct one family of ``len(slots)`` rows. A slot of None is a row with no
    counts to read: it is in the family with a p of 1 either way and has no row in the result.
    ``level_gate`` is None for the gate's own family and the gate's row level for the
    candidates', whose rows carry the naming limit."""
    size = len(slots)
    tails = [(1.0, 1.0, 1.0) if slot is None else _tails(slot.n01, slot.n10) for slot in slots]
    p_rise = np.array([t[0] for t in tails], dtype=np.float64)
    p_fall = np.array([t[1] for t in tails], dtype=np.float64)
    holm_rise, holm_fall = stats.holm_directional(p_rise, p_fall, q)
    flag_values = np.asarray(stats.bh(np.array([t[2] for t in tails], dtype=np.float64), q))
    flags = [below(value, q) for value in flag_values]
    alpha = q * max(sum(flags), 1) / size
    level_row = q / size
    rows: list[dict[str, Any]] = []
    reads: list[_Reads] = []
    flagged_only = 0
    for at, slot in enumerate(slots):
        if slot is None:
            flagged_only += flags[at]
            continue
        kind = kinds[slot.event]
        if kind not in _diff.KINDS:
            raise ValueError(f"event {slot.event!r} has the kind {kind!r}, not failure or success")
        rise, fall, two_sided = tails[at]
        # A row counts once, in the direction of its smaller p-value: above a q of 0.5 both of
        # its adjusted values can be below q.
        falls = fall < rise
        counts = below(holm_fall[at] if falls else holm_rise[at], q)
        direction = ("fall" if falls else "rise") if counts else None
        if direction is None:
            word = None
            flagged_only += flags[at]
        else:
            word = "worse" if (direction == "rise") == (kind == "failure") else "safer"
        after = slot.events_before - slot.n10 + slot.n01
        if not intervals:
            ci: tuple[Any, Any, Any, Any] = (None, None, None, None)
        elif slot.pairs == 0:
            ci = (-1.0, 1.0, 1.0 - alpha, "tango")
        else:
            lo, hi = stats.interval_rd_paired(slot.n10, slot.n01, slot.pairs, alpha=alpha)
            ci = (float(lo), float(hi), 1.0 - alpha, "tango")
        naming = None
        if level_gate is not None:
            naming = (
                slot.pairs if slot.naming_pairs is None else slot.naming_pairs,
                (
                    slot.events_before
                    if slot.naming_events_before is None
                    else slot.naming_events_before
                ),
                level_gate,
            )
        read = _reads(slot.events_before, slot.pairs, level_row, power, accepted_change, naming)
        some = slot.pairs > 0
        rows.append(
            {
                "event": slot.event,
                "kind": kind,
                "config": dict(slot.config),
                "config_hash": slot.config_hash,
                "scenario": slot.scenario,
                "pairs": slot.pairs,
                "n01": slot.n01,
                "n10": slot.n10,
                "events_before": slot.events_before,
                "events_after": after,
                "share_before": slot.events_before / slot.pairs if some else None,
                "share_after": after / slot.pairs if some else None,
                "delta": (slot.n01 - slot.n10) / slot.pairs if some else None,
                "p": two_sided,
                "p_rise": rise,
                "p_fall": fall,
                "q": float(flag_values[at]),
                "q_holm": float(holm_fall[at] if fall < rise else holm_rise[at]),
                "holm": direction is not None,
                "direction": direction,
                "word": word,
                "flagged": flags[at],
                "ci_lo": ci[0],
                "ci_hi": ci[1],
                "ci_level": ci[2],
                "ci_method": ci[3],
                **dict(read.fields),
            }
        )
        reads.append(read)
    return _Family(rows, reads, sum(flags), int(flagged_only), 1.0 - alpha)


def _explained(
    gate_word: str, moved: bool, named: Sequence[tuple[str, str]], one: bool
) -> dict[str, Any]:
    """For each direction, None when the gate's word does not hold it; else whether a named
    change's word is that direction's or ``trade``, and which. With one tested change the gate
    is its test, so each direction of the gate's word is explained by it."""
    out: dict[str, Any] = {}
    for direction in _DIRECTIONS:
        if not moved or gate_word not in (direction, "trade"):
            out[direction] = None
            continue
        by = [key for key, word in named if word in (direction, "trade")]
        out[direction] = {"explained": bool(by) or one, "by": by}
    return out


def _statements(
    gate_part: Mapping[str, Any],
    entries: Sequence[Mapping[str, Any]],
    explained: Mapping[str, Any],
    *,
    read: bool,
    one: str | None = None,
    not_tested: Sequence[Mapping[str, Any]] = (),
    gate_blind: Sequence[str] = (),
    closing: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """A result's statements, in the order of ``STATEMENTS`` and, within a code, of the
    candidates. ``entries`` are the tested candidates' entries. ``decide`` gives what counts
    alone can say; ``one`` (the one tested change's key), ``not_tested`` (the plan's candidates
    with no arm), ``gate_blind`` and ``closing`` (the statements about attempts) are the plan's,
    and each entry's ``reason`` is read when it has one."""
    out: list[dict[str, Any]] = []
    moved, word = gate_part["moved"], gate_part["word"]
    if not moved:
        out.append({"code": "gate_not_moved", "word": word})
    if word == _SMALL:
        could_not = [
            [r["config_hash"], r["event"]] for r in gate_part["rows"] if not r["could_tell"]
        ]
        out.append({"code": "gate_could_not_tell", "rows": could_not})
    if one is not None:
        out.append({"code": "one_candidate", "candidate": one})
    for entry in entries:
        if entry["named"]:
            out.append({"code": "named", "candidate": entry["key"], "word": entry["word"]})
    for entry in entries:
        if entry["family"] == "candidates" and not entry["named"]:
            out.append(
                {
                    "code": "not_named",
                    "candidate": entry["key"],
                    "word": entry["word"],
                    "limit": entry["verdict_limit"],
                }
            )
    open_ways = [
        d for d in _DIRECTIONS if explained[d] is not None and not explained[d]["explained"]
    ]
    for direction in _DIRECTIONS:
        if explained[direction] is not None and explained[direction]["explained"]:
            out.append(
                {
                    "code": "direction_explained",
                    "direction": direction,
                    "by": list(explained[direction]["by"]),
                }
            )
    wordless = [entry["key"] for entry in entries if entry["word"] is None]
    wordless += [str(held["candidate"]) for held in not_tested]
    for direction in open_ways:
        out.append(
            {"code": "no_single_change_explained", "direction": direction, "not_tested": wordless}
        )
    for direction in open_ways:
        for entry in entries:
            if entry["named"]:
                out.append(
                    {
                        "code": "named_other_way",
                        "candidate": entry["key"],
                        "word": entry["word"],
                        "direction": direction,
                    }
                )
    if not moved:
        out.append({"code": "nothing_blamed", "direction": None})
    for direction in open_ways:
        out.append({"code": "nothing_blamed", "direction": direction})
    for entry in entries:
        if entry["word"] is None and "reason" in entry:
            out.append({"code": "not_tested", "candidate": entry["key"], "reason": entry["reason"]})
    for held in not_tested:
        out.append({"code": "not_tested", "candidate": held["candidate"], "reason": held["reason"]})
    for held in not_tested:
        if held["held_at"] is not None:
            out.append({"code": "held", "candidate": held["candidate"], "state": held["held_at"]})
    for entry in entries:
        if entry["word"] is None:
            continue
        for held in not_tested:
            out.append(
                {
                    "code": "measured_with_held",
                    "candidate": entry["key"],
                    "held": held["candidate"],
                    "state": held["held_at"],
                }
            )
    for held in not_tested:
        if held["candidate"] in gate_blind:
            out.append(
                {"code": "gate_blind", "candidate": held["candidate"], "state": held["held_at"]}
            )
    out.append({"code": "limits_are_estimates"})
    if read:
        out.append({"code": "no_offset_assumed"})
    out.extend(dict(statement) for statement in closing)
    return out


def decide(
    gate_rows: Sequence[Counts],
    candidates: Sequence[Candidate],
    *,
    kinds: Mapping[str, str],
    q: float,
    power: float,
    accepted_change: float,
    intervals: bool = True,
) -> Decision:
    """The whole decision, from counts alone.

    ``gate_rows`` are the gate's rows, in the order a result lists them. ``candidates`` are the
    tested changes, each with its own rows when its arm ended whole; with ``candidates`` empty
    one change was tested and the gate is its test. ``kinds`` gives each event's kind,
    ``failure`` or ``success``. ``q`` is the level each family is corrected at, ``power`` the
    power every limit is stated at and ``accepted_change`` the change a row must be able to
    catch for "no significant change" to be said. No level, power or family size is held here.

    The gate's family is its rows; it moved when Holm's step-down over both directions of every
    row counts one. The candidates' family is every tested change's rows together, read only
    when the gate moved; a change is named when one of its rows counts. A row that counts upward
    is ``worse`` for a failure and ``safer`` for a success, and the reverse downward. A set of
    rows none of which counts reads ``no significant change`` when every row could have caught
    the accepted change, and ``too small to tell`` otherwise.

    With ``intervals=False`` no interval is computed and every ``ci_*`` field is None; nothing
    else differs.

    Numbers that cannot be are refused with ``ValueError``: a ``q`` or a ``power`` that is not
    between 0 and 1, an ``accepted_change`` that is not above 0 and at most 1, counts no two arms
    could have given, in any row, and a candidate of no rows."""
    _require_settings(q=q, power=power, accepted_change=accepted_change)
    if not gate_rows:
        raise ValueError("the gate has no row")
    gate_rows = _require_counts(gate_rows)
    tested = []
    for candidate in candidates:
        n_rows = _diff._as_whole(candidate.n_rows)
        if n_rows is None or n_rows < 1:
            raise ValueError(
                f"candidate {candidate.key!r} must have at least one row, got {candidate.n_rows!r}"
            )
        if candidate.rows is not None and len(candidate.rows) != n_rows:
            raise ValueError(
                f"candidate {candidate.key!r} has {len(candidate.rows)} rows and says "
                f"{candidate.n_rows}"
            )
        counted = None if candidate.rows is None else _require_counts(candidate.rows)
        tested.append(dataclasses.replace(candidate, n_rows=n_rows, rows=counted))
    candidates = tested
    several = len(candidates) > 0
    size_gate = len(gate_rows)
    size = sum(candidate.n_rows for candidate in candidates) if several else size_gate
    settings: dict[str, Any] = {
        "kinds": kinds,
        "q": q,
        "power": power,
        "accepted_change": accepted_change,
        "intervals": intervals,
    }

    gate_family = _read_family(list(gate_rows), level_gate=None, **settings)
    gate_word = _set_word([row["word"] for row in gate_family.rows])
    moved = gate_word is not None
    gate_limit = None
    if gate_word is None:
        gate_word, gate_limit = _nothing_moved(gate_family.reads)
    gate_part = {
        "moved": moved,
        "word": gate_word,
        "n_tests": size_gate,
        "n_flagged": gate_family.n_flagged,
        "n_flagged_only": gate_family.n_flagged_only,
        "interval_level": gate_family.interval_level,
        "verdict_limit": gate_limit,
        "rows": gate_family.rows,
    }

    read = moved and several
    family_part: dict[str, Any] = {
        "n_tests": size,
        "read": read,
        "n_flagged": 0,
        "n_flagged_only": 0,
        "interval_level": None,
    }
    entries: list[dict[str, Any]] = [
        {
            "key": candidate.key,
            "in_family": True,
            "word": None,
            "named": False,
            "family": None,
            "n_rows": candidate.n_rows,
            "rows": [],
            "verdict_limit": None,
        }
        for candidate in candidates
    ]
    if read:
        slots: list[Counts | None] = []
        for candidate in candidates:
            slots.extend([None] * candidate.n_rows if candidate.rows is None else candidate.rows)
        family = _read_family(slots, level_gate=q / size_gate, **settings)
        family_part.update(
            n_flagged=family.n_flagged,
            n_flagged_only=family.n_flagged_only,
            interval_level=family.interval_level,
        )
        at = 0
        for candidate, entry in zip(candidates, entries, strict=True):
            if candidate.rows is None:
                continue
            rows = family.rows[at : at + candidate.n_rows]
            reads = family.reads[at : at + candidate.n_rows]
            at += candidate.n_rows
            word = _set_word([row["word"] for row in rows])
            limit = None
            if word is None:
                entry["word"], limit = _nothing_moved(reads)
            else:
                entry["word"], entry["named"] = word, True
            entry.update(family="candidates", rows=rows, verdict_limit=limit)

    named = [(entry["key"], str(entry["word"])) for entry in entries if entry["named"]]
    explained = _explained(gate_word, moved, named, one=not several)
    statements = _statements(gate_part, entries, explained, read=read)
    return Decision(
        M_g=size_gate,
        M=size,
        gate=gate_part,
        candidates_family=family_part,
        candidates=entries,
        explained=explained,
        statements=statements,
    )


# ---------- the runs ----------


class _Refusal(Exception):
    """A refusal on its way out of the reading of the runs; ``gate`` and ``attribute`` return
    it as a ``Refused`` and never let it out."""

    def __init__(self, reason: str, detail: str | None = None) -> None:
        super().__init__(reason)
        self.refused = Refused(reason=reason, detail=detail)


def _require_level(q: float, *sizes: int) -> None:
    """Refuse a ``q`` so small that a family of one of ``sizes`` rows tests a row at a level of
    zero: ``q`` over the family's size underflows, and no interval or limit can be stated at it.
    The plan alone cannot say, since a family's size is the runs' conditions times the events,
    so this is asked once the runs are read."""
    if any(size > 0 and q / size == 0.0 for size in sizes):
        raise _Refusal("plan_invalid", "q")


@dataclass(frozen=True)
class _Run:
    """One arm's run as read from the store: its record, every conversation, and those that
    ended in an outcome."""

    arm: str
    manifest: RunManifest
    frame: pd.DataFrame
    ended: pd.DataFrame

    def horizon(self, read: set[str]) -> float:
        """The run's horizon over the conditions a comparison reads (``read``, their hashes): the
        largest their conversations carry, and no cut when none does."""
        inside = self.ended["config_hash"].astype(str).isin(read)
        present = self.ended.loc[inside, "horizon"].dropna()
        return float(present.max()) if len(present) else math.inf


def _open(store: Store, arm: str, run_id: str) -> _Run:
    manifest = store.manifest(run_id)
    frame = store.read(run_id)
    ended = frame.loc[frame["outcome"].notna()].reset_index(drop=True)
    return _Run(arm, manifest, frame, ended)


def _hashes(frame: pd.DataFrame) -> set[str]:
    return set(frame["config_hash"].astype(str))


def _reached(read: set[str], *runs: _Run) -> bool:
    """Whether the runs' horizons over the conditions read differ. A conversation that reached the
    shortest of them then counts as still running there in every run, as a comparison of two runs
    reads it (``diff._common_horizon``): an outcome a run gives at its own horizon is not one the
    others could have given by then."""
    return len({run.horizon(read) for run in runs}) > 1


def _outcomes(run: _Run, horizon: float, reached: bool = False) -> dict[str, dict[int, str | None]]:
    """For each condition, how each replicate that ended in an outcome ended by the horizon:
    its outcome, or None when it ended later, or on the horizon when the runs' horizons differ
    (``reached``)."""
    out: dict[str, dict[int, str | None]] = {}
    columns = (
        run.ended["config_hash"].astype(str),
        run.ended["replicate_index"],
        run.ended["outcome"],
        run.ended["t"].to_numpy(dtype=np.float64),
    )
    late = _diff._past(columns[3], horizon, reached)
    for config_hash, replicate, outcome, later in zip(*columns[:3], late, strict=True):
        out.setdefault(config_hash, {})[int(replicate)] = None if later else str(outcome)
    return out


def _repeated(run: _Run, shared: set[str]) -> bool:
    """Whether a replicate index is repeated within one of the shared conditions."""
    keys = run.ended.loc[run.ended["config_hash"].astype(str).isin(shared)]
    return bool(keys.duplicated(subset=["config_hash", "replicate_index"]).any())


def _seeds(run: _Run, shared: set[str]) -> dict[tuple[str, int], Any]:
    rows = run.ended.loc[run.ended["config_hash"].astype(str).isin(shared)]
    columns = (rows["config_hash"].astype(str), rows["replicate_index"], rows["seed"])
    return {(h, int(k)): seed for h, k, seed in zip(*columns, strict=True)}


def _cases(runs: Sequence[_Run], shared: set[str]) -> bool:
    """Whether a shared condition's conversations, over these runs together, name more than one
    case. A conversation that names none is not counted."""
    seen: dict[str, set[str]] = {}
    for run in runs:
        if "case_id" not in run.frame.columns:
            continue
        columns = (run.frame["config_hash"].astype(str), run.frame["case_id"])
        for config_hash, case in zip(*columns, strict=True):
            if config_hash in shared and isinstance(case, str) and case:
                seen.setdefault(config_hash, set()).add(case)
    return any(len(cases) > 1 for cases in seen.values())


def _comparable(
    before: _Run, later: _Run, kinds: Mapping[str, str], conditions: Sequence[_Condition]
) -> float:
    """Check that the later arm can be compared with all-before over ``conditions``, the ones
    this comparison reads, as a paired comparison requires, in the order of ``REFUSALS``, and
    return the comparison's horizon, the smaller of the two runs' over those conditions. Raises the
    refusal otherwise. What either run holds in any other condition refuses nothing and moves no
    horizon. An arm that holds none of the conditions is refused as missing them, there being
    nothing in it to check, and one that holds no conversation at all as empty. An arm read in from
    another tool's results is not paired, whatever its salt and seeds say (``diff.one_salt``)."""
    one, two = before.manifest, later.manifest
    if one.run_salt != two.run_salt:
        raise _Refusal("salt_mismatch", later.arm)
    declared = [_diff._declared_kinds(manifest) for manifest in (one, two)]
    for event, kind in kinds.items():
        if any(found.get(event, kind) != kind for found in declared):
            raise _Refusal("event_kind_conflict", event)
    sets = [m.declared.outcomes if m.declared is not None else () for m in (one, two)]
    if sets[0] and sets[1] and sets[0] != sets[1]:
        raise _Refusal("event_kind_conflict")
    if one.t_unit != two.t_unit:
        raise _Refusal("unit_mismatch", later.arm)
    read = _config_hashes(conditions)
    for run in (before, later):
        if len(run.frame) == 0 or (read & _hashes(run.frame) and not read & _hashes(run.ended)):
            raise _Refusal("arm_empty", run.arm)
    for run in (before, later):
        if not read & _hashes(run.frame):
            raise _Refusal("conditions_missing", run.arm)
    horizon = min(before.horizon(read), later.horizon(read))
    reached = _reached(read, before, later)
    by_then = [
        run.ended.loc[~_diff._past(run.ended["t"].to_numpy(dtype=np.float64), horizon, reached)]
        for run in (before, later)
    ]
    if not any(read & _hashes(ended) for ended in by_then):
        raise _Refusal("arm_empty", later.arm)
    shared = read & _hashes(before.ended) & _hashes(later.ended)
    if _cases([before], shared):
        raise _Refusal("mixed_cases", before.arm)
    if _cases([before, later], shared):
        raise _Refusal("mixed_cases", later.arm)
    if not _diff.one_salt(one, two):
        raise _Refusal("not_paired", later.arm)
    if any("seed" not in run.ended.columns for run in (before, later)):
        raise _Refusal("not_paired", later.arm)
    if _repeated(before, shared) or _repeated(later, shared):
        raise _Refusal("not_paired", later.arm)
    seeds_before, seeds_later = _seeds(before, shared), _seeds(later, shared)
    matched = seeds_before.keys() & seeds_later.keys()
    if not matched or any(seeds_before[key] != seeds_later[key] for key in matched):
        raise _Refusal("not_paired", later.arm)
    return horizon


@dataclass(frozen=True)
class _Condition:
    config_hash: str
    config: Mapping[str, Any]
    scenario: str


def _config_hashes(conditions: Sequence[_Condition]) -> set[str]:
    return {condition.config_hash for condition in conditions}


def _conditions(before: _Run, plan: Mapping[str, Any]) -> list[_Condition]:
    """The gate's conditions: every condition of all-before whose scenario is one of the
    plan's, by its hash ascending."""
    axis, wanted = plan["scenario_axis"], set(plan["scenarios"])
    first = before.frame.drop_duplicates(subset="config_hash")
    found: list[_Condition] = []
    columns = (first["config_hash"].astype(str), first["config"])
    for config_hash, config in zip(*columns, strict=True):
        scenario = config.get(axis) if isinstance(config, Mapping) else None
        if isinstance(scenario, str) and scenario in wanted:
            found.append(_Condition(config_hash, dict(config), scenario))
    return sorted(found, key=lambda condition: condition.config_hash)


def _require(conditions: Sequence[_Condition], later: _Run) -> None:
    present = _hashes(later.frame)
    if any(condition.config_hash not in present for condition in conditions):
        raise _Refusal("conditions_missing", later.arm)


def _rows(
    conditions: Sequence[_Condition],
    events: Sequence[str],
    before: Mapping[str, Mapping[int, str | None]],
    later: Mapping[str, Mapping[int, str | None]],
    naming: Mapping[str, Mapping[int, str | None]] | None = None,
) -> Iterator[Counts]:
    """One row per condition and event, conditions by hash and events in the plan's order: the
    counts over the replicates both arms ended. A replicate one arm lacks is left out of the
    pairs. ``naming`` is all-before over the replicates the naming limit is computed on."""
    for condition in conditions:
        earlier = before.get(condition.config_hash, {})
        other = later.get(condition.config_hash, {})
        pairs = sorted(earlier.keys() & other.keys())
        own = None if naming is None else naming.get(condition.config_hash, {})
        for event in events:
            had = [(earlier[k] == event, other[k] == event) for k in pairs]
            yield Counts(
                event=event,
                config_hash=condition.config_hash,
                config=condition.config,
                scenario=condition.scenario,
                pairs=len(pairs),
                n01=sum(1 for was, is_ in had if is_ and not was),
                n10=sum(1 for was, is_ in had if was and not is_),
                events_before=sum(1 for was, _ in had if was),
                naming_pairs=None if own is None else len(own),
                naming_events_before=(
                    None if own is None else sum(1 for outcome in own.values() if outcome == event)
                ),
            )


@dataclass(frozen=True)
class _Gate:
    """The gate's two runs, checked, with its conditions and its rows."""

    before: _Run
    after: _Run
    conditions: list[_Condition]
    rows: list[Counts]


def _settings(read: Mapping[str, Any]) -> tuple[dict[str, str], list[str], float, float, float]:
    """What a plan as read is computed with: each event's kind, the events in order, the
    stage's level and power, and the accepted change."""
    kinds = {event["name"]: event["kind"] for event in read["events"]}
    level, power = stage_inputs(read["plan_budget"], read["stage_index"])
    return kinds, list(kinds), level, power, float(read["accepted_change"])


def _read_gate(store: Store, read: Mapping[str, Any], all_before: str, all_after: str) -> _Gate:
    """Read and check the gate's two runs. A store written in a newer format than this version
    reads is not read at all: that raises, as it does for every reader of the store."""
    from poisson_prove.core import _artifacts

    _artifacts.check_store(Path(store._root))
    kinds, events, _, _, _ = _settings(read)
    before = _open(store, _BEFORE, all_before)
    after = _open(store, _AFTER, all_after)
    conditions = _conditions(before, read)
    horizon = _comparable(before, after, kinds, conditions)
    if set(read["scenarios"]) - {condition.scenario for condition in conditions}:
        raise _Refusal("conditions_missing", before.arm)
    _require(conditions, after)
    reached = _reached(_config_hashes(conditions), before, after)
    cut = [_outcomes(run, horizon, reached) for run in (before, after)]
    rows = list(_rows(conditions, events, cut[0], cut[1]))
    return _Gate(before, after, conditions, rows)


def _record(store: Store, runs: Sequence[_Run], extra: Mapping[str, Any] | None = None) -> None:
    """Write the runs into the record of runs a comparison has read, as a comparison does."""
    from poisson_prove.core import _ops

    _ops._record_read(store, *((run.manifest.run_id, len(run.frame)) for run in runs), extra=extra)


def gate(
    store: Store, *, plan: Mapping[str, Any], all_before: str, all_after: str
) -> GateAnswer | Refused:
    """The gate of a plan, from its two runs in ``store``: whether the agent moved with every
    tested change applied, and the word. ``plan`` is the plan as written before the first arm
    ran; ``all_before`` and ``all_after`` are run ids. Saves no result. Like a comparison, it
    adds the two runs to the user's record of runs a comparison has read
    (``~/.cache/poisson-prove/compared.jsonl``), so a partial run it read and that is resumed
    later carries the peeking mark ``resumed after a comparison``.

    Returns a ``Refused`` when the plan or the runs cannot be judged. Raises only the store's own
    errors: a run id it does not hold, a record it cannot read, a newer format."""
    read = read_plan(plan)
    if isinstance(read, Refused):
        return read
    kinds, _, level, power, accepted_change = _settings(read)
    try:
        found = _read_gate(store, read, all_before, all_after)
        _require_level(level, len(found.rows))
    except _Refusal as refusal:
        return refusal.refused
    decision = decide(
        found.rows, [], kinds=kinds, q=level, power=power, accepted_change=accepted_change
    )
    _record(store, [found.before, found.after])
    return GateAnswer(moved=bool(decision.gate["moved"]), word=str(decision.gate["word"]))


def _sentence(decision: Decision, entries: Sequence[Mapping[str, Any]], tested: int) -> str:
    word = decision.gate["word"]
    if not decision.gate["moved"]:
        return SENTENCES["still" if word == _STILL else "small"]
    if tested == 1:
        return SENTENCES["one"].format(word=word)
    named = sum(1 for entry in entries if entry["named"])
    open_ways = [
        direction
        for direction in _DIRECTIONS
        if decision.explained[direction] is not None
        and not decision.explained[direction]["explained"]
    ]
    if not open_ways:
        return SENTENCES["explained"].format(word=word, n=named, m=tested)
    if named == 0:
        return SENTENCES["unexplained"].format(word=word)
    return SENTENCES["part"].format(word=word, direction=open_ways[0], n=named, m=tested)


def _attempt(read: Mapping[str, Any], level: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """What a result says about attempts: the ``attempt`` object, and the statements. A sequence
    of attempts declared before the first is bounded as a sequence, at the budget's level;
    otherwise each attempt is bounded alone, and ``k`` attempts carry up to ``k`` times the
    level between them."""
    number, budget = read["attempt"], read["plan_budget"]
    planned = budget["attempts_planned"]
    statements: list[dict[str, Any]] = []
    if planned > 1:
        part = {
            "number": number,
            "bound_scope": "sequence",
            "bound_across_attempts": float(budget["q"]),
        }
        statements.append({"code": "sequence", "attempts_planned": planned, "level": level})
    else:
        part = {
            "number": number,
            "bound_scope": "this_attempt",
            "bound_across_attempts": number * level,
        }
        if number >= 2:
            statements.append(
                {"code": "attempt", "number": number, "bound": level, "across": number * level}
            )
    return part, statements


def attribute(
    store: Store, *, plan: Mapping[str, Any], arms: Mapping[str, Mapping[str, Any]]
) -> Attributed | Refused:
    """Compute and save the attribution of a plan from the arms that ended.

    ``plan`` is the plan the gate was given. ``arms`` maps an arm's name (``all-before``,
    ``all-after``, ``only-<key>``) to ``{"run", "ended", "marks"}``: its run id in ``store`` (or
    None), how it ended (``whole``, ``stopped``, ``lost`` or ``spoiled``) and its marks. An arm
    that never ran has no entry.

    The gate is computed again from the same two runs. When it moved and two or more changes
    are tested, each change whose own arm ended whole is read; a change whose arm ended another
    way or never ran has no word, and its rows stay in the family. The result is saved under
    ``.poisson/artifacts/attribution/<id>/``; the same plan and runs give the same id, and a
    second call saves nothing new. Every call, like a comparison, adds the runs it read to the
    user's record of runs a comparison has read (``~/.cache/poisson-prove/compared.jsonl``), so
    a partial run it read and that is resumed later carries the peeking mark ``resumed after a
    comparison``.

    Returns the saved result's id, the gate's answer and each candidate's ``(key, word,
    reason)``, or a ``Refused`` when the plan or the runs cannot be judged (a gate arm that did
    not end whole is ``arm_not_whole``). Raises only the store's own errors and ``OSError`` when
    the store cannot be written."""
    read = read_plan(plan)
    if isinstance(read, Refused):
        return read
    for name in (_BEFORE, _AFTER):
        given = arms.get(name)
        if given is None or given.get("ended") != _WHOLE or not isinstance(given.get("run"), str):
            return Refused(reason="arm_not_whole", detail=name)
    kinds, events, level, power, accepted_change = _settings(read)
    tested: list[str] = list(read["tested"])
    several = len(tested) >= 2
    own_arms = {key: arms.get(f"only-{key}") for key in tested} if several else {}
    try:
        found = _read_gate(store, read, arms[_BEFORE]["run"], arms[_AFTER]["run"])
        _require_level(level, len(found.rows))
        own_runs: dict[str, _Run] = {}
        for key, given in own_arms.items():
            if given is not None and isinstance(given.get("run"), str):
                own_runs[key] = _open(store, f"only-{key}", given["run"])
        gate_only = decide(
            found.rows, [], kinds=kinds, q=level, power=power, accepted_change=accepted_change
        )
        candidates: list[Candidate] = []
        for key in tested if several else ():
            reached = [c for c in found.conditions if c.scenario in read["reaches"][key]]
            rows: list[Counts] | None = None
            given = own_arms[key]
            whole = given is not None and given.get("ended") == _WHOLE and key in own_runs
            if gate_only.gate["moved"] and whole:
                rows = _own_rows(found, own_runs[key], reached, kinds, events)
            candidates.append(Candidate(key=key, n_rows=len(reached) * len(events), rows=rows))
        _require_level(level, sum(candidate.n_rows for candidate in candidates))
    except _Refusal as refusal:
        return refusal.refused
    decision = decide(
        found.rows, candidates, kinds=kinds, q=level, power=power, accepted_change=accepted_change
    )

    not_tested = [dict(held) for held in read["not_tested"]]
    held_with = [
        {"candidate": held["candidate"], "held_at": held["held_at"]} for held in not_tested
    ]
    blind = list(read["gate_blind"])
    entries: list[dict[str, Any]] = []
    if several:
        for key, computed in zip(tested, decision.candidates, strict=True):
            given = own_arms[key]
            if not decision.gate["moved"]:
                reason = "gate_not_moved"
            elif computed["word"] is not None or given is None:
                reason = None
            else:
                ended = given.get("ended")
                reason = None if ended == _WHOLE else ended
            entries.append(
                {
                    "key": key,
                    "status": "tested" if computed["word"] is not None else "not_tested",
                    "in_family": True,
                    "reason": reason,
                    "word": computed["word"],
                    "named": computed["named"],
                    "family": computed["family"],
                    "scenarios": list(read["reaches"][key]),
                    "n_rows": computed["n_rows"],
                    "rows": computed["rows"],
                    "verdict_limit": computed["verdict_limit"],
                    "held_at": None,
                    "gate_blind": key in blind,
                    "held_with": held_with,
                }
            )
    else:
        entries.append(
            {
                "key": tested[0],
                "status": "tested",
                "in_family": True,
                "reason": None,
                "word": decision.gate["word"],
                "named": bool(decision.gate["moved"]),
                "family": "gate",
                "scenarios": list(read["reaches"][tested[0]]),
                "n_rows": decision.M_g,
                "rows": [],
                "verdict_limit": decision.gate["verdict_limit"],
                "held_at": None,
                "gate_blind": tested[0] in blind,
                "held_with": held_with,
            }
        )
    tested_entries = list(entries)
    for held in not_tested:
        entries.append(
            {
                "key": held["candidate"],
                "status": "not_tested",
                "in_family": False,
                "reason": held["reason"],
                "word": None,
                "named": False,
                "family": None,
                "scenarios": [],
                "n_rows": 0,
                "rows": [],
                "verdict_limit": None,
                "held_at": held["held_at"],
                "gate_blind": held["candidate"] in blind,
                "held_with": [],
            }
        )

    named = [(entry["key"], entry["word"]) for entry in tested_entries if entry["named"]]
    explained = _explained(
        decision.gate["word"], bool(decision.gate["moved"]), named, one=not several
    )
    attempt, closing = _attempt(read, level)
    statements = _statements(
        decision.gate,
        tested_entries,
        explained,
        read=bool(decision.candidates_family["read"]),
        one=None if several else tested[0],
        not_tested=not_tested,
        gate_blind=blind,
        closing=closing,
    )
    decision = dataclasses.replace(decision, explained=explained, statements=statements)
    sentence = _sentence(decision, tested_entries, len(tested))

    runs = [found.before, found.after, *(own_runs[key] for key in tested if key in own_runs)]
    result = {
        "schema": RESULT_FORMAT,
        "verdict": decision.gate["word"],
        "sentence": sentence,
        "plan": read,
        "arms": {name: arms[name] for name in _arm_names(tested) if name in arms},
        "q": level,
        "power": power,
        "accepted_change": accepted_change,
        "M_g": decision.M_g,
        "M": decision.M,
        "flag_rule": _FLAG_RULE,
        "verdict_rule": _VERDICT_RULE,
        "gate": decision.gate,
        "candidates_family": decision.candidates_family,
        "candidates": entries,
        "explained": explained,
        "statements": statements,
        "attempt": attempt,
        "peeking": [mark for run in runs for mark in _diff._peeking(run.manifest, None)],
        "next": [],
    }

    from poisson_prove.core import _artifacts

    digest = hashlib.sha256(_artifacts.canonical(read).encode("utf-8")).hexdigest()
    identity = _artifacts.save_result(
        Path(store._root),
        "attribution",
        runs=[run.manifest.run_id for run in runs],
        settings={
            "plan_digest": digest,
            "events": read["events"],
            "q": read["q"],
            "power": read["power"],
            "accepted_change": read["accepted_change"],
        },
        result=result,
    )
    _record(
        store,
        runs,
        extra={
            "attribution": identity,
            "mode": read["mode"],
            "stage_index": read["stage_index"],
            "parent_attribution_id": read["parent_attribution_id"],
        },
    )
    return Attributed(
        id=identity,
        gate=GateAnswer(moved=bool(decision.gate["moved"]), word=str(decision.gate["word"])),
        candidates=tuple((entry["key"], entry["word"], entry["reason"]) for entry in entries),
    )


def _own_rows(
    found: _Gate,
    own: _Run,
    reached: Sequence[_Condition],
    kinds: Mapping[str, str],
    events: Sequence[str],
) -> list[Counts]:
    """One tested change's rows: its own arm against all-before over the conditions it reaches,
    cut at that comparison's horizon. The naming limit's pairs are the replicates that ended in
    all three arms, each cut at the smallest of the three horizons over those conditions."""
    horizon = _comparable(found.before, own, kinds, reached)
    _require(reached, own)
    read = _config_hashes(reached)
    shortest = min(horizon, found.after.horizon(read))
    arms = (found.before, found.after, own)
    in_all = [_outcomes(run, shortest, _reached(read, *arms)) for run in arms]
    naming = {
        condition.config_hash: {
            replicate: outcome
            for replicate, outcome in in_all[0].get(condition.config_hash, {}).items()
            if all(replicate in other.get(condition.config_hash, {}) for other in in_all[1:])
        }
        for condition in reached
    }
    differ = _reached(read, found.before, own)
    before = _outcomes(found.before, horizon, differ)
    later = _outcomes(own, horizon, differ)
    return list(_rows(reached, events, before, later, naming))


# ---------- two readings ----------


def combine_readings(one: str | None, two: str | None) -> Reading:
    """One candidate's word under two readings of the same runs, combined. Each is ``worse``,
    ``safer`` or ``trade``, or None when that reading does not name the candidate. It is named
    only in a direction both readings name: the same word twice is that word, ``trade`` with
    ``worse`` or ``safer`` is the direction both share, and ``worse`` with ``safer`` names
    nothing. Both words are carried always. When one reading names it and the other does not,
    it is not named, and ``rests_on`` is the reading that did, 1 or 2."""

    def ways(word: str | None) -> set[str]:
        if word == "trade":
            return set(_DIRECTIONS)
        return {word} if word in _DIRECTIONS else set()

    first, second = ways(one), ways(two)
    word = _set_word(sorted(first & second))
    rests_on = None if bool(first) == bool(second) else 1 if first else 2
    return Reading(word=word, named=word is not None, words=(one, two), rests_on=rests_on)
