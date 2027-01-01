"""The facts every surface prints about a comparison's verdict, written once.

``diff`` and ``check`` print them as the verdict block's detail lines, ``report.md`` and the receipt
as a section, the page in its Summary; each is a ``(label, text)`` pair so every surface says the
same thing in the same words. The words that name each method (``Benjamini``, ``Hochberg``, ``false
discovery rate``, ``Holm``, ``family-wise``, ``cause-specific hazard``, ``Miettinen-Nurminen``,
``Tango``, ``simultaneous``, ``Bonferroni``, ``false coverage``, ``Benjamini-Yekutieli``) are in
these lines. Levels and powers are read from ``poisson_prove.stats`` when a line is written, never
typed in. When the two runs' horizons differ, a ``horizons`` line says so and how they were read.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from poisson_prove import _answers, _look
from poisson_prove.stats import POWER as _POWER

if TYPE_CHECKING:
    from poisson_prove.diff import MultiDiffResult

_NOTHING_MOVED = ("no significant change", "too small to tell")

#: Each test as a reader names it.
_TEST_NAMES = {
    "fisher_bh": "Fisher",
    "mcnemar_bh": "the paired test (McNemar)",
    "logrank_bh": "log-rank",
    "fisher": "Fisher",
    "mcnemar": "the paired test",
    "logrank": "log-rank",
}


def is_nothing_moved(word: str) -> bool:
    """Whether the word is one of the two that say no condition counted as a change."""
    return word in _NOTHING_MOVED


#: Each test of a comparison in plain words, and its own name.
METHOD_WORDS = {
    "mcnemar_bh": ("paired test on shared seeds", "McNemar"),
    "fisher_bh": ("two separate samples", "Fisher"),
    "logrank_bh": ("time to the event", "log-rank"),
}


def method_words(method: str) -> str:
    plain, own = METHOD_WORDS[method]
    return f"{plain} ({own})"


def flags_words(method: str, q: float, n_tests: int) -> str:
    """What a line that names the test says after it: what the log-rank test is of, and what decides
    a flag."""
    hazard = "; it tests the cause-specific hazard" if method == "logrank_bh" else ""
    return f"{hazard}; flags by Benjamini-Hochberg, q {q:g} over {_look.counted(n_tests, 'test')}"


def test_name(method: str) -> str:
    return _TEST_NAMES[method]


def interval_method(method: str) -> str:
    """The interval on the change a test's rows carry."""
    return "Tango" if method == "mcnemar_bh" else "Miettinen-Nurminen"


def power_of(multi: MultiDiffResult) -> float:
    """The power a comparison's limits were computed at, as its rows record it."""
    for ev in multi.by_event.values():
        if "mde_power" in ev.cells:
            for value in ev.cells["mde_power"]:
                if value is not None and value == value:
                    return float(value)
    return _POWER


def power_words(power: float | None = None) -> str:
    """The stated power in words: "4 times in 5"."""
    return _look.times_in(_POWER if power is None else power)


def condition_text(config: Any) -> str:
    """A condition as the tables name it, ``mu 0.7 · push 130``, so a list of conditions, which has
    commas, reads as that many. A condition known by its hash alone is named by it."""
    return _look.condition_words(config) if isinstance(config, Mapping) else str(config)


#: How a condition with nothing to compare is named, by the cause ``coverage`` gives it.
_LOST = {
    "only_a": "only the first run has",
    "only_b": "only the second run has while the first run is partial",
    "no_outcome_a": "with no outcome in the first run",
    "no_outcome_b": "with no outcome in the second run",
    "no_outcome_both": "with no outcome in either run",
}


def _named_conditions(rows: Sequence[Mapping[str, Any]], words: str) -> str:
    named = ", ".join(condition_text(row["config"]) for row in rows)
    return f"{_look.fmt_count(len(rows))} condition{'' if len(rows) == 1 else 's'} {words}: {named}"


def lost_clauses(multi: MultiDiffResult, *, errored: bool = False) -> list[str]:
    """Every condition a gate fails on for having nothing to compare, named under its cause.
    One the second run adds and never finishes is named for that, not for being new. With
    ``errored``, only those with no outcome in a run."""
    by_cause: dict[str, list[Mapping[str, Any]]] = {}
    for row in multi.lost_conditions():
        crashed = row["cause"] == "only_b" and row["no_outcome_b"] == row["rows_b"]
        by_cause.setdefault("no_outcome_b" if crashed else str(row["cause"]), []).append(row)
    return [
        _named_conditions(by_cause[cause], words)
        for cause, words in _LOST.items()
        if cause in by_cause and (not errored or cause.startswith("no_outcome"))
    ]


def no_pairs_clauses(multi: MultiDiffResult) -> list[str]:
    """The conditions the paired test had no pair to read in, named."""
    rows = multi.conditions_without_pairs()
    words = "with no replicate that has an outcome in both runs"
    return [_named_conditions(rows, words)] if rows else []


def no_answers_clauses(multi: MultiDiffResult) -> list[str]:
    """The conditions with no answer in a run, named under the run and what their episodes ended
    in."""
    return _answers.compared_clauses(multi.no_answers)


def never_succeeded_clauses(multi: MultiDiffResult) -> list[str]:
    """That no episode of either run ended in a success, where none did: a verdict that nothing got
    worse is then true of runs in which nothing worked. A comparison in which no run had any answer
    says that already."""
    names = multi.never_succeeded
    dead = {(r["run"], str(r["config_hash"])) for r in multi.no_answers if "pairs" not in r}
    compared = {str(r["config_hash"]) for ev in multi.by_event.values() for r in ev.records()}
    if not names or {(run, h) for run in "ab" for h in compared} <= dead:
        return []
    said = " or ".join(map(_look.visible, names))
    which = "which is a success" if len(names) == 1 else "which are successes"
    return [f"no episode of either run ended in {said}, {which}"]


def ended_neither_clauses(multi: MultiDiffResult) -> list[str]:
    """How many episodes of each run ended in an outcome declared neither a failure nor a success,
    where that is news: a run that answers little has few failures too."""
    clause = _answers.neither_clause(multi.ended_neither) if multi.ended_neither else None
    return [] if clause is None else [clause]


def new_clauses(multi: MultiDiffResult, *, answered: bool = False) -> list[str]:
    """The conditions the second run adds, named; with ``answered``, only those a gate passes: the
    others have no answers, which it fails on."""
    dead = {str(row["config_hash"]) for row in multi.no_answers} if answered else set()
    rows = [row for row in multi.new_conditions() if str(row["config_hash"]) not in dead]
    return [_named_conditions(rows, "only the second run has")] if rows else []


def not_compared(multi: MultiDiffResult) -> str | None:
    """Every condition the comparison left out, counted and named under its reason, in the words
    ``check`` fails on them with; None when it left out none."""
    clauses = [*lost_clauses(multi), *no_pairs_clauses(multi), *new_clauses(multi)]
    return "; ".join(clauses) or None


def _number(value: Any) -> float | None:
    """A limit as a float, or None when it has none."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return float(value)


def limit_text(record: Mapping[str, Any]) -> str:
    """A condition's limits as a cell table prints them: each direction's number or, when it has
    none, the reason in words (``rise 0.568, fall: none detectable``); the one number when both
    print as it, to three decimals, which the table's caption says."""
    return limits_shown(record, "{:.3f}".format)


def limits_shown(record: Mapping[str, Any], shown: Callable[[float], str]) -> str:
    """The same words of a row's limits, its numbers printed by ``shown``. A row that says nothing
    of one way, as a frame made by hand can be, has its one limit, or why there is none."""
    rise = (_number(record.get("mde_rise")), record.get("mde_rise_note"))
    fall = (_number(record.get("mde_fall")), record.get("mde_fall_note"))
    if (None, None) in (rise, fall):
        one, note = _number(record.get("mde")), record.get("mde_note")
        return str(note or "none") if one is None or note is not None else shown(one)
    return both_limits(rise, fall, shown)


def both_limits(
    rise: tuple[float | None, Any], fall: tuple[float | None, Any], shown: Callable[[float], str]
) -> str:
    """The limits on a rise and on a fall, each a number, printed by ``shown``, or why there is
    none."""
    numbers = [None if value is None else shown(value) for value, _ in (rise, fall)]
    if numbers[0] is not None and numbers[0] == numbers[1]:
        return numbers[0]
    return ", ".join(
        f"{way}: {note}" if number is None else f"{way} {number}"
        for way, number, (_, note) in zip(("rise", "fall"), numbers, (rise, fall), strict=True)
    )


def limits_caption(power: float | None = None) -> str:
    """What a cell table's limit column is: the smallest change each way one condition alone
    would be flagged for, with the one number where both directions agree."""
    return (
        f"mde is the smallest rise and the smallest fall one condition alone would be flagged for, "
        f"{power_words(power)}, if it alone changed, from where the condition was; one number is "
        "both the rise's and the fall's, where the two agree to three decimals."
    )


def compared_words(paired: bool) -> str:
    """What the test under a table of shares compares."""
    return "matched pairs' shares" if paired else "rates"


def shares_caption(event: str, level: float, *, paired: bool = False) -> str:
    """What the share columns are, and that their intervals are per condition."""
    over = "matched pairs' runs" if paired else "runs"
    return (
        f"share_a and share_b are each condition's share of {over} that ended in {event} by the "
        f"comparison's horizon, with a {_look.level_label(level)} Wilson interval per condition, "
        f"not adjusted for the number of conditions; the tests compare the "
        f"{compared_words(paired)}, and * marks a share that is not its rate (a run censored "
        "before the horizon)."
    )


def all_moved(compared: int, not_compared: int) -> str:
    """The sentence of a panel in which no condition is unchanged, so none has a limit to give."""
    first = "The one compared condition" if compared == 1 else f"All {compared} compared conditions"
    were = "was" if not_compared == 1 else "were"
    tail = f"; {not_compared} {were} not compared." if not_compared else "."
    return f"{first} moved significantly{tail}"


def moved_words(
    flagged: tuple[int, int],
    counted: tuple[int, int],
    words: tuple[str, str],
    form: Callable[[int], str] = _look.fmt_count,
) -> str:
    """How many conditions moved each way, ``0 safer, 5 worse``. The numbers are the flagged
    conditions; where fewer count for the verdict the words say which are which."""

    def both(counts: tuple[int, int]) -> str:
        return ", ".join(f"{form(n)} {word}" for n, word in zip(counts, words, strict=True))

    if flagged == counted:
        return both(flagged)
    return f"{both(flagged)} flagged ({both(counted)} counted)"


def count_heads(words: Sequence[str], apart: bool) -> tuple[str, ...]:
    """The names of a table's columns that count flagged conditions. ``apart``: some of the flagged
    do not count for the verdict, so the names say what is counted."""
    return tuple(f"{word}, flagged" if apart else word for word in words)


def limit_clause(multi: MultiDiffResult) -> str | None:
    """The verdict limit on the no-significant-change line: the largest limit the verdict's
    question read, with its test, level, family and power."""
    if multi.verdict_limit is None:
        return None
    return (
        f"every condition that did not count could have shown a change of "
        f"{_look.fmt_rate(multi.threshold)}: the largest limit it read is "
        f"{multi.verdict_limit:.3f} "
        f"({test_name(multi.method)}, Holm q {multi.q:g} over {multi.n_tests} "
        f"{_look.noun(multi.n_tests, 'test')}, "
        f"{power_words(power_of(multi))})"
    )


def verdict_sentence(word: str, base: str, multi: MultiDiffResult) -> str:
    """The verdict line's sentence: the counts, then, when they differ from the flags', the
    counts that decided the word; under ``no significant change`` the limit first. What the word
    says nothing of comes before everything: the conditions with no outcome in a run, those with no
    answers, a success neither run had, and the episodes that ended in neither kind of outcome."""
    sentence = base
    decided = []
    for event in sorted(multi.events):
        ev = multi.by_event[event]
        if (ev.n_holm_higher, ev.n_holm_lower) != (ev.n_higher, ev.n_lower):
            decided.append(f"{event} {ev.n_holm_higher} rose and {ev.n_holm_lower} fell")
    if decided:
        sentence += "; counted at the family-wise level: " + ", ".join(decided)
    if word == "no significant change":
        clause = limit_clause(multi)
        if clause is not None:
            sentence = f"{clause}; {sentence}"
    unsaid = [
        *lost_clauses(multi, errored=True),
        *no_answers_clauses(multi),
        *never_succeeded_clauses(multi),
        *ended_neither_clauses(multi),
    ]
    return "; ".join([*unsaid, sentence])


def lines(multi: MultiDiffResult, names: Mapping[str, str] | None = None) -> list[tuple[str, str]]:
    """The facts under the verdict, ``(label, text)`` in order. ``names`` maps a run's id to the
    name it goes by, for the peeking caveat."""
    m, q = multi.n_tests, f"{multi.q:g}"
    # Holm's step-down runs over a rise and a fall of every row, so its family is twice the rows;
    # Benjamini-Hochberg's is the rows' two-sided tests.
    each = (
        "the one row's rise and its fall"
        if m == 1
        else f"a rise and a fall for each of the {m} rows"
    )
    out = [
        (
            "verdict rule",
            f"the verdict counts changes at the family-wise level (Holm, q {q} over {2 * m} "
            f"one-sided tests, {each}); a condition's flag is Benjamini-Hochberg's, at the false "
            f"discovery rate q {q} over {m} {_look.noun(m, 'test')}",
        )
    ]
    if multi.n_flagged_only:
        verb = "does" if multi.n_flagged_only == 1 else "do"
        out.append(
            (
                "flagged only",
                f"{multi.n_flagged_only} flagged at the false discovery rate {verb} "
                "not count at the family-wise level",
            )
        )
    if multi.method == "logrank_bh":
        out.append(
            (
                "test",
                "log-rank tests the cause-specific hazard: every other ending is censored, so "
                "the hazard test and the incidence need not move together",
            )
        )
        shifted = []
        for event in multi.events:
            for record in multi.by_event[event].records():
                if record.get("competing_shift"):
                    shifted.append(
                        f"{condition_text(record['config'])} ({event}): "
                        f"{', '.join(record['competing_shift'])}"
                    )
        if shifted:
            out.append(
                (
                    "competing",
                    f"in {len(shifted)} {_look.noun(len(shifted), 'row')} another outcome's share "
                    "changed too, so the hazard test and the incidence need not agree: "
                    + "; ".join(shifted),
                )
            )
    if multi.n_approximate_level:
        out.append(("log-rank level", _approximate_level(multi, q)))
    out.append(
        (
            "limits",
            "the smallest change one condition alone would be flagged for, "
            f"{power_words(power_of(multi))}, "
            f"if it alone changed, from where the condition was ({test_name(multi.method)}, "
            f"q {q} over {m} {_look.noun(m, 'test')}){_without_limit(multi)}",
        )
    )
    if multi.interval_level is not None:
        level = _look.level_label(multi.interval_level)
        if multi.n_rejected:
            rule = (
                f"false coverage (Benjamini-Yekutieli) over the {multi.n_rejected} flagged; an "
                "unflagged row's interval is at the same level with no adjusted promise of its own"
            )
        else:
            rule = f"simultaneous (Bonferroni) over the {m} {_look.noun(m, 'test')}"
        out.append(
            (
                "intervals",
                f"on each condition's change: {interval_method(multi.method)} at {level}, {rule}",
            )
        )
    out.append(("fragility", _fragility_text(multi)))
    for entry in multi.peeking:
        shown = (names or {}).get(str(entry["run_id"])) or entry.get("run_name") or entry["run_id"]
        why = (
            "replicates were added after a comparison of it was read"
            if entry["reason"] == "resumed after a comparison"
            else "it is partial"
        )
        out.append(
            (
                "peeking",
                f'run "{shown}": {why}; the tests assume the number of runs was fixed before '
                "any result was seen, so their error rates do not hold for it",
            )
        )
    if getattr(multi, "horizons_differ", False):
        shorter = _look.fmt_num(multi.horizon)
        out.append(
            (
                "horizons",
                f"the runs' horizons differ, {_look.fmt_num(multi.horizon_a)} and "
                f"{_look.fmt_num(multi.horizon_b)} {multi.t_unit}; both are read up to {shorter}, "
                f"and an episode that reached {shorter} counts as still running there in both: an "
                "outcome a run gives at its own horizon, a timeout say, is one the other run "
                "could not have given by then, so it is not compared",
            )
        )
    if multi.errors_differ:
        worst = max(
            multi.errors_differ,
            key=lambda e: abs(e["errored_b"] / e["rows_b"] - e["errored_a"] / e["rows_a"]),
        )
        out.append(
            (
                "errors",
                f"errored episodes differ between the runs in {len(multi.errors_differ)} "
                f"{_look.noun(len(multi.errors_differ), 'condition')} (largest "
                f"{condition_text(worst['config'])}: {worst['errored_a']} of {worst['rows_a']} "
                f"against {worst['errored_b']} of {worst['rows_b']}); runs that errored are in "
                "neither the shares nor the tests, so a change in errors can hide "
                "or make a change in the outcomes",
            )
        )
    return out


def _approximate_level(multi: MultiDiffResult, q: str) -> str:
    """The caveat on the level of the conditions whose two runs differ much in size: each such
    condition once, as the plain table writes it and in that table's order, with its two sizes."""
    events = multi.ordered_events()
    rank = {event: i for i, event in enumerate(events)}
    entries = [(event, record) for event in events for record in multi.by_event[event].records()]
    entries.sort(key=lambda item: (_look.axis_order(item[1]["config"]), rank[item[0]]))
    named: dict[str, str] = {}
    for _, record in entries:
        if record.get("holm_one_sided_note") is not None:
            named.setdefault(
                str(record["config_hash"]),
                f"{_look.condition_words(record['config'])} "
                f"({int(record['n_a'])} against {int(record['n_b'])})",
            )
    k = len(named)
    return (
        f"approximate in {k} {_look.noun(k, 'condition')}, where one run has far more "
        f"episodes than the other: {', '.join(named.values())}; at sizes like these the log-rank "
        f"verdict can count a change that is not there more often than q {q} allows; nothing "
        "printed here is changed by it"
    )


def _without_limit(multi: MultiDiffResult) -> str:
    """The rows that did not count and have no limit, counted by direction and by reason: a
    largest limit elsewhere says nothing about them. A row with no limit on its fall may still
    have one on its rise, so only a row with neither lets no change of any size be excluded; and a
    direction with no room to move (a rate of 0 cannot fall, a rate of 1 cannot rise) is not one
    with no limit."""
    from poisson_prove._limits import NO_ROOM

    counted: dict[str, dict[str, int]] = {"both": {}, "fall": {}, "rise": {}}
    for event in multi.events:
        for record in multi.by_event[event].records():
            if record.get("holm_one_sided", record.get("holm")):
                continue
            no_rise = record.get("mde_rise") is None and record.get("mde_rise_note") != NO_ROOM
            no_fall = record.get("mde_fall") is None and record.get("mde_fall_note") != NO_ROOM
            if not (no_rise or no_fall):
                continue
            way = "both" if no_rise and no_fall else "fall" if no_fall else "rise"
            note = record.get("mde_note") if way == "both" else record.get(f"mde_{way}_note")
            reasons = counted[way]
            reasons[str(note or "none detectable")] = (
                reasons.get(str(note or "none detectable"), 0) + 1
            )
    parts = []
    for way, where, tail in (
        ("both", "either way", "no change of any size can be excluded there"),
        ("fall", "on {whose} fall", "a fall of any size cannot be excluded there"),
        ("rise", "on {whose} rise", "a rise of any size cannot be excluded there"),
    ):
        reasons = counted[way]
        if not reasons:
            continue
        n = sum(reasons.values())
        by_reason = ", ".join(
            f"{note}: {_look.fmt_count(k)}" for note, k in sorted(reasons.items())
        )
        rows = (
            "1 row that did not count has"
            if n == 1
            else f"{_look.fmt_count(n)} rows that did not count have"
        )
        place = where.format(whose="its" if n == 1 else "their")
        parts.append(f"; {rows} no limit {place} ({by_reason}), so {tail}")
    return "".join(parts)


#: What the outcomes that clear the change for the worse would do.
_NO_WORSE = "leave no change for the worse"


def _fragility_text(multi: MultiDiffResult) -> str:
    """How many stored outcomes would change the word, into which word, and which they are. Where
    the word holds a change for the worse and those outcomes leave one, also how many would leave
    none, in the same words when that is as many."""
    if multi.fragility is None:
        return f"none: {multi.fragility_note}"
    cleared, missed = "", ""
    clearing = multi._fragility.clearing  # noqa: SLF001
    if clearing:
        n = len(clearing)
        many = "as many" if n == multi.fragility else _look.fmt_count(n)
        cleared = f", {many} would {_NO_WORSE}"
    elif clearing is not None:
        missed = f", and it found no set that would {_NO_WORSE}"
    exact = (
        "" if multi.fragility_exact else f" (the search is not exhaustive: it may be fewer{missed})"
    )
    configs = {
        str(r["config_hash"]): r["config"]
        for e in multi.events
        for r in multi.by_event[e].cells[["config_hash", "config"]].to_dict(orient="records")
    }
    groups: dict[tuple[str, str, str, str], int] = {}
    for flip in multi.fragility_flips:
        key = (str(flip["config_hash"]), str(flip["event"]), str(flip["run"]), str(flip["to"]))
        groups[key] = groups.get(key, 0) + 1
    parts = []
    for (config_hash, event, run, to), n in groups.items():
        where = condition_text(configs.get(config_hash, config_hash))
        episodes = _look.counted(n, "episode")
        run = "before" if run == "a" else "after"
        made = (
            f"made to end in {event}"
            if to == "event"
            else f"that ended in {event} made to end otherwise"
        )
        parts.append(f"{episodes} of the {run} run in {where} {made}")
    flips = f": {'; '.join(parts)}" if parts else ""
    word = multi._fragility.word  # noqa: SLF001
    turned = "" if word is None else f' to "{word}"'
    outcomes = _look.counted(multi.fragility, "outcome")
    return f"{outcomes} would change the word{turned}{cleared}{exact}{flips}"


def markdown(multi: MultiDiffResult, names: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """The facts as ``report.md``'s section."""
    out = ["## What the verdict rests on", ""]
    for label, text in lines(multi, names):
        out += [f"{label}: {text}", ""]
    left_out = not_compared(multi)
    if left_out is not None:
        out += [f"not compared: {left_out}", ""]
    return tuple(out)


def counts_text(multi: MultiDiffResult, events: Sequence[str]) -> str:
    """The verdict line's counts per event, in direction words: what rose and what fell."""
    parts = []
    for event in events:
        ev = multi.by_event[event]
        parts.append(
            f"{event} rose in {_look.fmt_count(ev.n_higher)} and fell in "
            f"{_look.fmt_count(ev.n_lower)} of {_look.counted(len(ev.cells), 'condition')}"
        )
    return "; ".join(parts)
