"""``poisson_prove.stats`` refuses a number that cannot be.

Its functions are called directly, by other tools and by people. A p-value that is not a number, a
time that is not finite, a power of 1.5 or a sample of nobody has no right answer, and a call that
answers anyway is read as a result. Each such call is refused with ``ValueError``, and so is every
other call these functions refuse, so one ``except ValueError`` catches them all.

The other half is that nothing a comparison passes is refused: the ends of each range, an arm with
nothing in it, and a run with no step limit, whose stored times can be infinite.

**Markers.** The math suite (``math``).
"""

from __future__ import annotations

import inspect
import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import attribution_support as support
from poisson_prove import compare, diff, stats, survival
from poisson_prove.store import Store

pytestmark = pytest.mark.math

NAN, INF = math.nan, math.inf

# ---------- p-values ----------

CORRECTIONS: dict[str, Callable[[Any], Any]] = {
    "bh": lambda p: stats.bh(p),
    "holm": lambda p: stats.holm(p),
    "holm_directional, the rises": lambda p: stats.holm_directional(p, np.full(len(p), 0.5), 0.05),
    "holm_directional, the falls": lambda p: stats.holm_directional(np.full(len(p), 0.5), p, 0.05),
}


@pytest.mark.parametrize("bad", [NAN, -0.1, -5e-324, float(np.nextafter(1.0, 2.0)), 1.5, INF, -INF])
@pytest.mark.parametrize("name", CORRECTIONS)
def test_a_p_value_that_is_not_a_number_from_0_to_1_is_refused(name: str, bad: float) -> None:
    """Wherever it stands among p-values that are fine. A correction ranks its p-values against each
    other, so one that cannot be changes the others' answers too."""
    for place in range(3):
        p = np.array([0.001, 0.02, 0.5])
        p[place] = bad
        with pytest.raises(ValueError, match="p-value"):
            CORRECTIONS[name](p)


def test_a_table_of_p_values_is_read_whole() -> None:
    """``bh`` and ``holm`` keep the shape they are given, and refuse a bad value in any row of it."""
    for correction in (stats.bh, stats.holm):
        with pytest.raises(ValueError, match="p-value"):
            correction(np.array([[0.01, 0.2], [0.3, NAN]]))


@pytest.mark.parametrize("name", CORRECTIONS)
def test_p_values_of_exactly_0_and_1_are_corrected(name: str) -> None:
    """Both ends of the range are p-values a test gives; and no p-values at all is an empty family."""
    ends = np.asarray(CORRECTIONS[name](np.array([0.0, 1.0])))
    assert np.all((ends >= 0.0) & (ends <= 1.0)) and ends.min() == 0.0
    assert np.asarray(CORRECTIONS[name](np.empty(0))).size == 0


def test_the_three_corrections_take_one_default_level_and_say_it_is_not_used() -> None:
    """``q`` is where a reader looks for the rule's level. The adjusted values do not depend on it,
    so it has the same default in all three and each one's help says it is not used."""
    rise, fall = np.array([0.001, 0.4]), np.array([0.999, 0.6])
    for plain, given in zip(stats.holm_directional(rise, fall), stats.holm_directional(rise, fall, 0.9), strict=True):
        assert plain.tolist() == given.tolist()
    for correction in (stats.bh, stats.holm, stats.holm_directional):
        assert inspect.signature(correction).parameters["q"].default == stats.DEFAULT_Q, correction.__name__
        assert "not used" in " ".join(str(correction.__doc__).split()), correction.__name__


# ---------- times ----------

#: Each function of times, called with one run's times and whether each ended in the event.
CURVES: dict[str, Callable[[Any, Any], Any]] = {
    "logrank_test, the first run": lambda t, seen: stats.logrank_test(t, seen, [4.0, 5.0, 6.0], [True, True, False]),
    "logrank_test, the second run": lambda t, seen: stats.logrank_test([4.0, 5.0, 6.0], [True, True, False], t, seen),
    "kaplan_meier": lambda t, seen: stats.kaplan_meier(t, seen),
    "aalen_johansen": lambda t, seen: stats.aalen_johansen(t, np.where(np.asarray(seen), "failed", "running"), ["failed"]),
}


@pytest.mark.parametrize("bad", [NAN, INF, -INF])
@pytest.mark.parametrize("name", CURVES)
def test_a_time_that_is_not_finite_is_refused(name: str, bad: float) -> None:
    """Whether that conversation ended in the event or was still running: a time that is not a number
    drops it from every count at risk, with nothing said."""
    for place in range(3):
        for ended in (True, False):
            times, seen = [1.0, 2.0, 3.0], [True, True, True]
            times[place], seen[place] = bad, ended
            with pytest.raises(ValueError, match="finite"):
                CURVES[name](times, seen)


@pytest.mark.parametrize(
    ("times", "seen"),
    [
        ([1.0, 2.0, 3.0], [True, True]),
        ([1.0, 2.0], [True, True, False]),
        ([[1.0], [2.0], [3.0]], [[True], [True], [False]]),
        ([[1.0, 2.0, 3.0]], [True, True, False]),
        (1.0, True),
    ],
    ids=["an ending short", "a time short", "both a column", "times a row", "a number and not a list"],
)
@pytest.mark.parametrize("name", CURVES)
def test_times_and_endings_that_do_not_match_are_refused(name: str, times: Any, seen: Any) -> None:
    """The three functions refuse them with one stated error."""
    with pytest.raises(ValueError, match="1-d arrays of the same length") as refused:
        CURVES[name](times, seen)
    assert type(refused.value) is survival.SurvivalError


def test_a_run_with_nothing_in_it_is_answered() -> None:
    """No conversations is a run a comparison can meet, not a number that cannot be."""
    assert stats.logrank_test([], [], [1.0, 2.0], [True, True]) == (0.0, 1.0)
    assert stats.kaplan_meier([], []).survival.size == 0
    assert stats.aalen_johansen([], [], ["failed"]).cif["failed"].size == 0


@pytest.mark.parametrize("method", ["mcnemar_bh", "fisher_bh", "logrank_bh"])
def test_runs_with_no_step_limit_are_compared_as_they_were(method: str, tmp_path: Path) -> None:
    """A rollout with no step limit can store an infinite time and horizon. Such runs are compared,
    checked and reported on: the refusals above are for a direct call and not for them."""
    store = Store(tmp_path / "runs")
    unlimited = {"horizon": INF, "t": {support.EVENT: INF, support.OTHER: 3.0}}
    one, two = (support.condition(name) for name in support.scenarios(2))
    before = support.write_arm(store, 1, "before", [(one, support.ended(4)), (two, support.ended(3))], **unlimited)
    after = support.write_arm(store, 2, "after", [(one, support.ended(20)), (two, support.ended(4))], **unlimited)
    found = compare.diff(str(tmp_path / "runs"), before, after, method=method, events=[support.EVENT])
    assert found.verdict == ("too small to tell" if method == "logrank_bh" else "worse")
    assert sorted(round(row["delta"] * 24) for row in found.rows) == [1, 16]
    frame = store.read(after)
    for estimator in ("km", "aj"):
        table = survival.cell_table(frame, support.EVENT, method=estimator, events=survival.competing_set(frame))
        assert sorted(table["n_events"]) == [4, 20]


# ---------- the smallest rise a test would catch ----------


@pytest.mark.parametrize("setting", ["alpha", "power"])
@pytest.mark.parametrize("bad", [NAN, INF, -0.1, 0.0, 1.0, 1.5, 2.0])
def test_an_alpha_or_a_power_outside_0_to_1_is_refused(setting: str, bad: float) -> None:
    """At every share, the two ends among them. With either one impossible the search ran to its end
    and gave the largest possible rise, which is the answer for "nothing would be caught"."""
    for share in (0.0, 0.3, 1.0):
        with pytest.raises(ValueError, match=setting):
            stats.mde_two_proportion(share, 194, 194, **{setting: bad})


# ---------- counts ----------

#: A call of each function of counts that answers: its counts by name, what else it takes, and the
#: function called with the counts alone.
COUNTS: dict[str, tuple[dict[str, int], Callable[..., Any]]] = {
    "wilson": ({"k": 2, "n": 120}, stats.wilson),
    "one_sided_p": ({"n01": 2, "n10": 3}, stats.one_sided_p),
    "mcnemar_test": ({"only_a": 2, "only_b": 3}, stats.mcnemar_test),
    "fisher_test": ({"events_a": 2, "n_a": 120, "events_b": 1, "n_b": 130}, stats.fisher_test),
    "mde_two_proportion": ({"n_a": 120, "n_b": 130}, lambda **n: stats.mde_two_proportion(0.3, **n)),
    "interval_rd": ({"events_a": 2, "n_a": 120, "events_b": 1, "n_b": 130}, lambda **n: stats.interval_rd(**n, alpha=0.05)),
    "interval_rd_paired": ({"b": 2, "c": 1, "n": 120}, lambda **n: stats.interval_rd_paired(**n, alpha=0.05)),
}
ONE_COUNT = [(name, count) for name, (counts, _) in COUNTS.items() for count in counts]


def test_every_public_function_of_counts_is_in_the_table() -> None:
    """A function that takes a whole number says so in its signature, so a new one is found here."""
    takes = {
        name: {p.name for p in inspect.signature(getattr(stats, name)).parameters.values() if p.annotation == "int"}
        for name in stats.__all__
        if inspect.isfunction(getattr(stats, name))
    }
    assert {name: counts for name, counts in takes.items() if counts} == {name: set(counts) for name, (counts, _) in COUNTS.items()}


@pytest.mark.parametrize("bad", ["not a number", "a half over", "infinite"])
@pytest.mark.parametrize(("name", "count"), ONE_COUNT, ids=[f"{name}, {count}" for name, count in ONE_COUNT])
def test_a_count_that_is_not_a_whole_number_is_refused(name: str, count: str, bad: str) -> None:
    """One count at a time, the others as they were. Half a conversation has no answer, and a call
    that gave one read 2.7 as 2 or found nothing where there was nothing to read. The same number in
    NumPy's type is the same number."""
    counts, call = COUNTS[name]
    wrong = {"not a number": NAN, "a half over": counts[count] + 0.5, "infinite": INF}[bad]
    for value in (wrong, np.float64(wrong)):
        with pytest.raises(ValueError, match=rf"^every count must be a whole number, got {re.escape(str(wrong))}$"):
            call(**{**counts, count: value})


@pytest.mark.parametrize("held", [float, np.float64, np.int64, np.int32, np.array], ids=lambda kind: kind.__name__)
@pytest.mark.parametrize("name", COUNTS)
def test_a_whole_number_answers_whatever_type_holds_it(name: str, held: Callable[[int], Any]) -> None:
    """2.0 is a count. Tables of counts are often floats, and each count of one is a NumPy number."""
    counts, call = COUNTS[name]
    plain, given = call(**counts), call(**{count: held(value) for count, value in counts.items()})
    if name == "wilson":
        plain, given = (plain.lo, plain.hi), (given.lo, given.hi)
    assert given == pytest.approx(plain, rel=1e-12)


#: The types a table of counts can hold that are narrower than what the statistics work in, or have no
#: numbers below 0.
NARROW = [np.int8, np.int16, np.uint8, np.uint16, np.uint32, np.uint64, np.float16, np.float32]
#: Counts at which arithmetic in one of those types went wrong, beside the ones of ``COUNTS``.
WENT_WRONG: list[tuple[str, dict[str, int]]] = [
    *((name, counts) for name, (counts, _) in COUNTS.items()),
    ("one_sided_p", {"n01": 100, "n10": 90}),
    ("mcnemar_test", {"only_a": 100, "only_b": 90}),
    ("interval_rd", {"events_a": 2, "n_a": 120, "events_b": 1, "n_b": 125}),
    ("mde_two_proportion", {"n_a": 120, "n_b": 125}),
]


def holds(held: Callable[[int], Any], value: int) -> bool:
    """Whether the type can hold the count: 130 is not an ``int8``, which some NumPys refuse to make
    and others wrap."""
    try:
        return int(held(value)) == value
    except OverflowError:
        return False


def every_number(answer: Any) -> list[Any]:
    if isinstance(answer, stats.WilsonInterval):
        return [answer.lo, answer.hi]
    return list(answer) if isinstance(answer, tuple) else [answer]


@pytest.mark.parametrize("held", NARROW, ids=lambda kind: kind.__name__)
@pytest.mark.parametrize(("name", "counts"), WENT_WRONG, ids=[f"{n}-{'-'.join(map(str, c.values()))}" for n, c in WENT_WRONG])
def test_a_count_in_a_narrow_type_gives_the_answer_of_the_plain_number(
    name: str, counts: dict[str, int], held: Callable[[int], Any]
) -> None:
    """A count is read as a plain number before anything is worked out: 2 less 3 is -1 in every type, and
    the answer is an ordinary ``float``. The answers are the same to the last digit."""
    call = COUNTS[name][1]
    counts = {count: value for count, value in counts.items() if holds(held, value)} | {
        count: 125 for count, value in counts.items() if not holds(held, value)
    }
    plain = every_number(call(**counts))
    given = every_number(call(**{count: held(value) for count, value in counts.items()}))
    assert given == plain
    assert [type(number) for number in given] == [type(number) for number in plain]


# ---------- a curve asked for a time ----------

ASKED: dict[str, Callable[[Any], float]] = {
    "KMCurve": lambda t: stats.kaplan_meier([1.0, 2.0, 3.0], [True, True, True]).at(t),
    "CIFCurve": lambda t: stats.aalen_johansen([1.0, 2.0, 3.0], ["failed", "failed", "running"], ["failed"]).at("failed", t),
}


@pytest.mark.parametrize("bad", [NAN, np.float64(NAN), np.float32(NAN), None, "soon"], ids=["nan", "float64", "float32", "none", "text"])
@pytest.mark.parametrize("curve", ASKED)
def test_a_curve_refuses_a_time_that_is_not_a_number(curve: str, bad: Any) -> None:
    """It gave the last value of the curve, which reads as an answer."""
    with pytest.raises(ValueError, match="time"):
        ASKED[curve](bad)


@pytest.mark.parametrize("curve", ASKED)
def test_a_curve_answers_at_every_time_that_is_a_number(curve: str) -> None:
    """An infinite time among them: a run with no step limit has one."""
    at = ASKED[curve]
    start, end = (1.0, 0.0) if curve == "KMCurve" else (0.0, 2 / 3)
    assert (at(-INF), at(0.5), at(INF), at(9)) == pytest.approx((start, start, end, end))
    assert at(np.int64(2)) == at(2) == at(2.0) == at(np.float32(2.5))


# ---------- what a refusal is ----------

REFUSED: dict[str, Callable[[], Any]] = {
    "wilson, more events than trials": lambda: stats.wilson(5, 3),
    "wilson, no trials": lambda: stats.wilson(0, 0),
    "wilson, a level of 2": lambda: stats.wilson(3, 20, level=2),
    "fisher_test, more events than trials": lambda: stats.fisher_test(6, 5, 0, 3),
    "mcnemar_test, a count below 0": lambda: stats.mcnemar_test(-1, 3),
    "one_sided_p, a count below 0": lambda: stats.one_sided_p(-1, 3),
    "interval_rd, more events than trials": lambda: stats.interval_rd(5, 3, 1, 3, alpha=0.05),
    "interval_rd, a level of 0": lambda: stats.interval_rd(1, 3, 1, 3, alpha=0.0),
    "interval_rd_paired, more pairs that differ than pairs": lambda: stats.interval_rd_paired(5, 5, 3, alpha=0.05),
    "mde_two_proportion, a share of 1.5": lambda: stats.mde_two_proportion(1.5, 10, 10),
    "mde_two_proportion, a sample of nobody": lambda: stats.mde_two_proportion(0.3, 0, 10),
    "aalen_johansen, no event": lambda: stats.aalen_johansen([1.0], ["failed"], []),
    "a curve asked for an event it has not": lambda: stats.aalen_johansen([1.0], ["failed"], ["failed"]).at("other", 1.0),
}


@pytest.mark.parametrize("name", REFUSED)
def test_every_refusal_is_a_value_error(name: str) -> None:
    with pytest.raises(ValueError):
        REFUSED[name]()


def test_the_two_errors_are_value_errors_and_keep_their_names() -> None:
    """Code that catches either by its own name still does."""
    for error in (diff.DiffError, survival.SurvivalError):
        assert issubclass(error, ValueError), error
    with pytest.raises(diff.DiffError):
        stats.mde_two_proportion(0.3, 0, 10)
    with pytest.raises(survival.SurvivalError):
        stats.wilson(5, 3)


@pytest.mark.parametrize("sizes", [(0, 0, 2, 5), (2, 5, 0, 0), (0, 0, 0, 0)], ids=["the first", "the second", "both"])
def test_fishers_test_refuses_a_sample_of_nobody(sizes: tuple[int, int, int, int]) -> None:
    """Two samples are compared. With nobody in one of them there is no share to compare, and a p of
    1 reads as "no difference was found"."""
    with pytest.raises(ValueError, match="size"):
        stats.fisher_test(*sizes)
    assert stats.fisher_test(0, 1, 1, 1)[1] == 1.0
