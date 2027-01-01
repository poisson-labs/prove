"""Attribution's decision from counts: the test of a row, the two corrections, the words, the
limits and the size check.

An attribution compares the arm with every change applied against the arm with none (the gate),
and, when the gate moved, each change's own arm against the arm with none. A row is one condition
and one event of one comparison, with its matched pairs and the two counts of pairs that differ:
``n01`` (the event in the later arm only) and ``n10`` (in the arm with none only). Everything here
is computed from such counts by ``poisson_prove.attribution.decide`` and the functions it reads in
``poisson_prove.stats`` and ``poisson_prove._limits``; no store is opened.

**Tolerances.** A printed value is checked to the places it is printed with. A limit is a value on
the grid of 0.0001: it is the limit when the power reaches the target there and not one grid step
below. Property tests draw from the suite's one fixed profile.

**Markers.** The math suite (``math``). The two largest members of one family (every cell of 500
and of 1,000 pairs) are also ``calibration``.
"""

from __future__ import annotations

import dataclasses
import inspect
import math
from collections.abc import Iterator, Sequence
from typing import Any

import numpy as np
import pytest
from hypothesis import example as worked
from hypothesis import given
from hypothesis import strategies as st
from scipy import stats as scipy_stats

from poisson_prove import _limits, attribution, stats
from poisson_prove.attribution import Candidate, Counts, decide

pytestmark = pytest.mark.math

Q = stats.DEFAULT_Q
POWER = stats.POWER
STEP = _limits.GRID_STEP
NOTHING = ("no significant change", "too small to tell")
MOVED = ("worse", "safer", "trade")
EVENT = "failed"
FAILURE = {EVENT: "failure"}


def row(n01: int, n10: int, *, pairs: int = 24, before: int | None = None, at: int = 0, event: str = EVENT) -> Counts:
    """A row's counts; all-before's count of the event is the fewest the counts allow unless given."""
    return Counts(
        event=event, config_hash=f"{at:016x}", config={"scenario": f"scenario-{at}"}, scenario=f"scenario-{at}", pairs=pairs,
        n01=n01, n10=n10, events_before=n10 if before is None else before,
    )


def rows(*counts: tuple[int, int], pairs: int = 24, before: int | None = None) -> list[Counts]:
    return [row(n01, n10, pairs=pairs, before=before, at=i) for i, (n01, n10) in enumerate(counts)]


def judged(gate_rows: Sequence[Counts], candidates: Sequence[Candidate] = (), **more: Any) -> attribution.Decision:
    settings: dict[str, Any] = {"kinds": FAILURE, "q": Q, "power": POWER, "accepted_change": 0.2}
    settings.update(more)
    return decide(gate_rows, candidates, **settings)


def candidate(key: str, *counts: tuple[int, int], pairs: int = 24, before: int | None = None) -> Candidate:
    return Candidate(key=key, n_rows=len(counts), rows=rows(*counts, pairs=pairs, before=before))


#: The worked example: a gate of eight rows and two candidates of eight rows each, 24 pairs a row,
#: all-before with the event in no replicate.
GATE = ((21, 0), (19, 0), (3, 0), (0, 0), (0, 0), (0, 0), (0, 0), (0, 0))
PRICING = ((22, 0), (18, 0), (3, 0), (0, 0), (0, 0), (0, 0), (0, 0), (0, 0))
DECOY = ((0, 0),) * 8


def example(**more: Any) -> attribution.Decision:
    return judged(rows(*GATE), [candidate("pricing", *PRICING), candidate("decoy", *DECOY)], **more)


@st.composite
def some_rows(draw: st.DrawFn, least: int = 1, most: int = 6) -> list[Counts]:
    """A family's rows at 24 or 40 pairs: any counts the pairs allow, all-before at a share the
    counts allow."""
    out = []
    for at in range(draw(st.integers(least, most))):
        pairs = draw(st.sampled_from((24, 40)))
        n01 = draw(st.integers(0, pairs))
        n10 = draw(st.integers(0, pairs - n01))
        before = draw(st.sampled_from(sorted({n10, min(pairs - n01, max(n10, pairs // 2))})))
        out.append(row(n01, n10, pairs=pairs, before=before, at=at))
    return out


def two_sided(counts: Sequence[Counts]) -> np.ndarray[Any, Any]:
    return np.array([stats.mcnemar_test(r.n10, r.n01)[1] for r in counts], dtype=np.float64)


def plain_rule(counts: Sequence[Counts], q: float = Q) -> list[str | None]:
    """Each row's direction as a plain comparison counts it: Holm over the two-sided p-values, the
    direction from the sign of the difference.

    Amended 2026-12-08 (ruling of 2026-12-04 19:26; HSA-7; wording only): that was a plain comparison's rule
    through 0.6.0. From 0.7.0 a plain comparison counts rows by the directional rule tested here;
    "a plain comparison" and "the plain rule" in this file name the two-sided rule it had."""
    adjusted = stats.holm(two_sided(counts), q)
    return [("rise" if r.n01 > r.n10 else "fall") if value < q else None for r, value in zip(counts, adjusted, strict=True)]


# ---------- the one-sided test and the directional Holm ----------


def test_the_one_sided_p_values_are_the_two_tails_of_the_differing_pairs() -> None:
    """Of the pairs that differ, the later arm alone has the event in ``n01``: the first value is
    the chance of at least that many of them under a fair coin, the second of at most that many.
    Eight against one gives 10 in 512. No differing pair gives 1 and 1; a negative count is refused."""
    rise, fall = stats.one_sided_p(8, 1)
    assert rise == pytest.approx(10 / 512, rel=1e-12) and round(rise, 5) == 0.01953
    assert fall == pytest.approx(1 - 1 / 512, rel=1e-12)
    assert stats.one_sided_p(0, 0) == (1.0, 1.0)
    assert stats.one_sided_p(1, 8) == pytest.approx((fall, rise), rel=1e-12)
    for n01 in range(13):
        for n10 in range(13 - n01):
            up, down = stats.one_sided_p(n01, n10)
            assert isinstance(up, float) and isinstance(down, float)
            assert up == pytest.approx(float(scipy_stats.binom.sf(n01 - 1, n01 + n10, 0.5)), rel=1e-12)
            assert down == pytest.approx(float(scipy_stats.binom.cdf(n01, n01 + n10, 0.5)), rel=1e-12)
            assert min(1.0, 2 * min(up, down)) == pytest.approx(stats.mcnemar_test(n10, n01)[1], rel=1e-12)
            assert max(up, down) >= 0.5
    for bad in ((-1, 0), (0, -1)):
        with pytest.raises(ValueError):
            stats.one_sided_p(*bad)


STEPS = [(2, 1), (2, 2), (4, 1), (4, 2), (4, 3), (4, 4), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 6), (8, 8), (16, 2), (40, 40)]


@pytest.mark.parametrize(("size", "step"), STEPS)
def test_the_directional_holm_tests_its_step_at_q_over_what_is_left_of_twice_the_rows(size: int, step: int) -> None:
    """A family of ``K`` rows holds ``2K`` one-sided p-values. With ``j - 1`` of them rejected, the
    next is tested at ``q / (2K - j + 1)``: just below that level it is rejected, just above it is
    not, and its adjusted value is ``(2K - j + 1)`` times it."""
    level = Q / (2 * size - step + 1)
    for factor, rejected in ((1 - 1e-9, True), (1 + 1e-9, False)):
        rise = np.ones(size)
        rise[: step - 1] = 1e-12
        rise[step - 1] = level * factor
        adjusted_rise, adjusted_fall = stats.holm_directional(rise, np.ones(size), Q)
        assert adjusted_rise.shape == adjusted_fall.shape == (size,)
        assert adjusted_rise[step - 1] == pytest.approx((2 * size - step + 1) * level * factor, rel=1e-12)
        assert bool(adjusted_rise[step - 1] < Q) is rejected
        assert bool(np.all(adjusted_rise[: step - 1] < Q)) and bool(np.all(adjusted_fall == 1.0))
        # the same family with the rises and the falls changed over
        swapped_fall, swapped_rise = stats.holm_directional(np.ones(size), rise, Q)
        assert swapped_rise == pytest.approx(adjusted_rise, rel=1e-12) and bool(np.all(swapped_fall == 1.0))


def test_the_directional_holm_takes_two_vectors_of_one_length_and_has_no_level_of_its_own() -> None:
    """Its two inputs are one-dimensional and of one length, else it refuses; ``q`` has the default
    the other corrections have, and the adjusted values do not depend on it; an adjusted value never falls as the p-value
    grows, and is never above 1."""
    for bad in ((np.ones(3), np.ones(2)), (np.ones((2, 2)), np.ones((2, 2))), (np.ones(2), np.ones((2, 1)))):
        with pytest.raises(ValueError):
            stats.holm_directional(bad[0], bad[1], Q)
    parameters = inspect.signature(stats.holm_directional).parameters
    assert list(parameters) == ["p_rise", "p_fall", "q"] and parameters["q"].default == stats.DEFAULT_Q
    assert list(inspect.signature(stats.one_sided_p).parameters) == ["n01", "n10"]
    rise, fall = np.array([0.001, 0.2, 0.03, 1.0]), np.array([0.999, 0.9, 0.98, 1.0])
    at_q = stats.holm_directional(rise, fall, Q)
    at_other = stats.holm_directional(rise, fall, 0.5)
    assert all(np.array_equal(a, b) for a, b in zip(at_q, at_other, strict=True))
    both = np.concatenate([rise, fall])
    adjusted = np.concatenate(at_q)
    order = np.argsort(both, kind="stable")
    assert bool(np.all(np.diff(adjusted[order]) >= 0)) and float(adjusted.max()) <= 1.0
    assert adjusted[0] == pytest.approx(8 * 0.001) and adjusted[2] == pytest.approx(7 * 0.03)
    empty = stats.holm_directional(np.empty(0), np.empty(0), Q)
    assert empty[0].shape == empty[1].shape == (0,)


@given(some_rows())
def test_a_row_never_counts_both_ways_and_counts_only_where_a_plain_comparison_counts_it(counts: list[Counts]) -> None:
    """On any family: no row is rejected upward and downward; the rows that count are among those a
    plain comparison counts on the same counts, in the same direction; and something counts under
    the one rule exactly when something counts under the other."""
    found = [stats.one_sided_p(r.n01, r.n10) for r in counts]
    rise, fall = stats.holm_directional(np.array([f[0] for f in found]), np.array([f[1] for f in found]), Q)
    assert not bool(np.any((rise < Q) & (fall < Q)))
    decision = judged(counts)
    plain = plain_rule(counts)
    for i, (shown, was) in enumerate(zip(decision.gate["rows"], plain, strict=True)):
        assert shown["holm"] == (shown["direction"] is not None) == (shown["word"] is not None)
        assert shown["direction"] == ("rise" if rise[i] < Q else "fall" if fall[i] < Q else None)
        assert shown["direction"] in (None, was)
        assert shown["q_holm"] == pytest.approx(min(rise[i], fall[i]) if found[i][0] != found[i][1] else rise[i], rel=1e-12)
        assert (shown["p_rise"], shown["p_fall"]) == pytest.approx(found[i], rel=1e-12)
        assert shown["p"] == pytest.approx(stats.mcnemar_test(counts[i].n10, counts[i].n01)[1], rel=1e-12)
    assert decision.gate["moved"] == any(plain) == any(r["holm"] for r in decision.gate["rows"])


def test_two_rows_that_a_plain_comparison_reads_as_a_trade_read_worse() -> None:
    """Rows ``(10, 0)`` and ``(1, 8)`` of one failure event. A plain comparison counts both, a rise
    and a fall. Here the rise counts at ``4 x 0.00098`` and the fall, at ``3 x 0.01953 = 0.0586``,
    does not: ``worse``. With the second row ``(8, 1)`` both rules read ``worse``, with two counting
    rows under the plain rule and one here."""
    counts = rows((10, 0), (1, 8))
    decision = judged(counts)
    first, second = decision.gate["rows"]
    assert first["q_holm"] == pytest.approx(4 * 0.5**10, rel=1e-12) and first["direction"] == "rise"
    assert second["q_holm"] == pytest.approx(3 * 10 / 512, rel=1e-12) and round(second["q_holm"], 4) == 0.0586
    assert second["holm"] is False and second["direction"] is None and second["word"] is None
    assert (decision.gate["moved"], decision.gate["word"]) == (True, "worse")
    assert plain_rule(counts) == ["rise", "fall"]
    assert stats.holm(two_sided(counts), Q) == pytest.approx([2 * 2 * 0.5**10, 2 * 10 / 512], rel=1e-12)
    again = rows((10, 0), (8, 1))
    decision = judged(again)
    assert decision.gate["word"] == "worse" and [r["holm"] for r in decision.gate["rows"]] == [True, False]
    assert plain_rule(again) == ["rise", "rise"]


def _cells(pairs: int) -> Iterator[tuple[int, int]]:
    for n01 in range(pairs + 1):
        for n10 in range(pairs + 1 - n01):
            yield n01, n10


FAMILY_SIZES = (1, 2, 3, 4, 8, 12, 16, 24, 40)
FIRST_STEP_CELLS = {24: (73, 64, 58, 55, 46, 43, 41, 38, 33), 167: (5603, 5407, 5296, 5222, 5057, 4967, 4903, 4818, 4714)}


@pytest.mark.parametrize("pairs", [24, 40, 72, 100, 120, 144, 150, 167, pytest.param(500, marks=pytest.mark.calibration),
                                   pytest.param(1000, marks=pytest.mark.calibration)])
def test_holms_first_step_is_the_same_cells_one_sided_and_two_sided(pairs: int) -> None:
    """For each family size, the cells ``(n01, n10)`` a plain comparison's first Holm step rejects
    as a rise (two-sided ``p < q / M`` and ``n01 > n10``) are exactly those the directional Holm's
    first step rejects (``p_rise < q / (2M)``): every cell of that many pairs, nine family sizes.
    At 24 and at 167 pairs the number of such cells is the printed one."""
    found = [(n01, n10, stats.one_sided_p(n01, n10)[0], stats.mcnemar_test(n10, n01)[1]) for n01, n10 in _cells(pairs)]
    for at, size in enumerate(FAMILY_SIZES):
        one_sided = {(n01, n10) for n01, n10, rise, _ in found if rise < Q / (2 * size)}
        plain = {(n01, n10) for n01, n10, _, p in found if p < Q / size and n01 > n10}
        assert one_sided == plain, (pairs, size, sorted(one_sided ^ plain)[:5])
        if pairs in FIRST_STEP_CELLS:
            assert len(one_sided) == FIRST_STEP_CELLS[pairs][at], (pairs, size)


# ---------- the gate ----------


def test_the_gate_counts_its_rows_by_holm_over_twice_its_rows() -> None:
    """The worked example's gate, eight rows: ``16 x 4.768e-7 = 7.629e-6``, ``15 x 1.907e-6 =
    2.861e-5``, and ``14 x 0.125``, which is 1. Two rows count upward: ``worse``, and it moved."""
    decision = example()
    gate = decision.gate
    assert (decision.M_g, gate["n_tests"], gate["moved"], gate["word"]) == (8, 8, True, "worse")
    shown = gate["rows"]
    assert [(r["n01"], r["n10"]) for r in shown] == list(GATE)
    assert shown[0]["q_holm"] == pytest.approx(16 * 0.5**21, rel=1e-12) and f"{shown[0]['q_holm']:.3e}" == "7.629e-06"
    assert shown[1]["q_holm"] == pytest.approx(15 * 0.5**19, rel=1e-12) and f"{shown[1]['q_holm']:.3e}" == "2.861e-05"
    assert shown[2]["q_holm"] == 1.0 and shown[2]["p_rise"] == pytest.approx(0.125)
    assert [r["direction"] for r in shown] == ["rise", "rise"] + [None] * 6
    assert [r["word"] for r in shown] == ["worse", "worse"] + [None] * 6
    assert [r["holm"] for r in shown] == [True, True] + [False] * 6
    assert gate["verdict_limit"] is None and decision.explained == {"worse": {"explained": True, "by": ["pricing"]}, "safer": None}


def test_a_gate_that_did_not_move_names_no_candidate_and_reads_no_candidate_row() -> None:
    """With two candidates whose own rows would each count, a gate in which nothing counts leaves
    every candidate unnamed and wordless, with no row and no flag, and the candidates' family unread."""
    decision = judged(rows(*((0, 0),) * 8), [candidate("pricing", *PRICING), candidate("other", *PRICING)])
    assert decision.gate["moved"] is False and decision.gate["word"] in NOTHING
    assert decision.candidates_family == {"n_tests": 16, "read": False, "n_flagged": 0, "n_flagged_only": 0, "interval_level": None}
    for entry in decision.candidates:
        assert (entry["named"], entry["word"], entry["rows"], entry["family"]) == (False, None, [], None)
        assert (entry["in_family"], entry["n_rows"]) == (True, 8)
    codes = [s["code"] for s in decision.statements]
    assert "named" not in codes and "not_named" not in codes and "no_offset_assumed" not in codes
    assert {"code": "nothing_blamed", "direction": None} in decision.statements
    assert decision.explained == {"worse": None, "safer": None}


@pytest.mark.parametrize(
    ("conditions", "pairs", "half_width", "limit", "word"),
    [(8, 24, 0.2375, 0.4398, "too small to tell"), (8, 72, 0.0941, 0.1544, "no significant change"),
     (2, 167, 0.0292, 0.0539, "no significant change"), (1, 144, 0.026, 0.0544, "no significant change")],
)
def test_a_gate_with_no_failure_on_either_side_answers_with_a_word_and_each_rows_range(
    conditions: int, pairs: int, half_width: float, limit: float, word: str
) -> None:
    """Every row ``(0, 0)`` and all-before with the event in no replicate: the gate does not
    refuse. Each row carries its interval and its limit as numbers, and the word is ``too small to
    tell`` where the rise limit is above the accepted change of 0.20 and ``no significant change``,
    with that limit, where it is not."""
    decision = judged(rows(*((0, 0),) * conditions, pairs=pairs))
    gate = decision.gate
    assert (gate["moved"], gate["word"], gate["n_flagged"]) == (False, word, 0)
    assert gate["interval_level"] == pytest.approx(1 - Q / conditions)
    for shown in gate["rows"]:
        assert (shown["p"], shown["p_rise"], shown["p_fall"], shown["q_holm"], shown["holm"]) == (1.0, 1.0, 1.0, 1.0, False)
        assert (shown["ci_lo"], shown["ci_hi"]) == pytest.approx((-half_width, half_width), abs=5e-5)
        assert shown["ci_level"] == pytest.approx(1 - Q / conditions) and shown["ci_method"] == "tango"
        assert shown["mde_rise"] == pytest.approx(limit, abs=1e-9)
        assert (shown["mde_fall"], shown["mde_fall_note"]) == (None, _limits.NO_ROOM)
        assert (shown["asked_rise"], shown["asked_fall"], shown["could_tell"]) == (True, False, limit <= 0.2)
        assert (shown["share_before"], shown["share_after"], shown["delta"]) == (0.0, 0.0, 0.0)
    assert gate["verdict_limit"] == (pytest.approx(limit, abs=1e-9) if word == "no significant change" else None)
    codes = [s["code"] for s in decision.statements]
    assert codes[0] == "gate_not_moved" and decision.statements[0] == {"code": "gate_not_moved", "word": word}
    assert ("gate_could_not_tell" in codes) == (word == "too small to tell")


def test_eight_rows_from_zero_can_tell_a_rise_of_a_fifth_from_56_pairs() -> None:
    """A gate of eight rows from a share of 0: the rise limit is at most 0.20 at 56 pairs, where
    the power at 0.20 is 0.8149, and above it at 55, where it is 0.7975. The z of the interval at
    ``1 - q / 8`` is 2.7344, at ``1 - q / 2`` 2.2414 and at ``1 - q`` 1.96."""
    level = Q / 8
    assert _limits.paired_limits(0, 56, level, POWER).rise.value <= 0.2 < _limits.paired_limits(0, 55, level, POWER).rise.value
    at = np.array([0.2])
    assert float(_limits.naming_power(0.0, 56, level, None, at, True)[0]) == pytest.approx(0.8149, abs=5e-5)
    assert float(_limits.naming_power(0.0, 55, level, None, at, True)[0]) == pytest.approx(0.7975, abs=5e-5)
    assert judged(rows(*((0, 0),) * 8, pairs=56)).gate["word"] == "no significant change"
    assert judged(rows(*((0, 0),) * 8, pairs=55)).gate["word"] == "too small to tell"
    for size, z in ((8, 2.7344), (2, 2.2414), (1, 1.96)):
        assert float(scipy_stats.norm.ppf(1 - Q / size / 2)) == pytest.approx(z, abs=5e-5)


@given(some_rows(1, 8))
def test_the_gate_moved_exactly_when_a_plain_comparison_of_the_same_counts_names_a_direction(counts: list[Counts]) -> None:
    """Over generated gates: ``moved`` is true exactly when Holm over the rows' two-sided p-values
    counts a row, which is when a plain paired comparison reads ``worse``, ``trade`` or ``safer``;
    and it is true exactly when one of the gate's own rows counts."""
    gate = judged(counts).gate
    assert gate["moved"] == bool(np.any(stats.holm(two_sided(counts), Q) < Q))
    assert gate["moved"] == any(r["holm"] for r in gate["rows"]) == (gate["word"] in MOVED)
    assert gate["word"] in MOVED + NOTHING


# ---------- the candidates' family ----------


def test_the_candidates_family_is_every_tested_candidates_rows_corrected_together() -> None:
    """The worked example's sixteen rows. Holm over the 32 one-sided p-values: ``32 x 2.384e-7 =
    7.629e-6``, ``31 x 3.815e-6 = 1.183e-4``, ``30 x 0.125``, which is 1. Benjamini-Hochberg over
    the sixteen two-sided: 7.63e-6 and 6.10e-5. Two rows are flagged, so every row's interval is
    at ``1 - 0.05 x 2 / 16``, 99.375%. ``pricing`` is named ``worse``; ``decoy`` has no counting row
    and reads ``too small to tell``, its naming limit from zero at 24 pairs being 0.5055."""
    decision = example()
    assert (decision.M_g, decision.M) == (8, 16)
    assert decision.candidates_family == {
        "n_tests": 16, "read": True, "n_flagged": 2, "n_flagged_only": 0, "interval_level": pytest.approx(0.99375),
    }
    pricing, decoy = decision.candidates
    assert (pricing["key"], pricing["named"], pricing["word"], pricing["family"], pricing["n_rows"]) == ("pricing", True, "worse", "candidates", 8)
    assert (decoy["key"], decoy["named"], decoy["word"], decoy["family"], decoy["n_rows"]) == ("decoy", False, "too small to tell", "candidates", 8)
    assert decoy["verdict_limit"] is None and pricing["verdict_limit"] is None
    shown = pricing["rows"]
    assert [(r["n01"], r["n10"]) for r in shown] == list(PRICING)
    assert shown[0]["q_holm"] == pytest.approx(32 * 0.5**22, rel=1e-12) and f"{shown[0]['q_holm']:.3e}" == "7.629e-06"
    assert shown[1]["q_holm"] == pytest.approx(31 * 0.5**18, rel=1e-12) and f"{shown[1]['q_holm']:.3e}" == "1.183e-04"
    assert shown[2]["q_holm"] == 1.0
    assert shown[0]["q"] == pytest.approx(16 * 2 * 0.5**22, rel=1e-12) and f"{shown[0]['q']:.2e}" == "7.63e-06"
    assert shown[1]["q"] == pytest.approx(16 * 2 * 0.5**18 / 2, rel=1e-12) and f"{shown[1]['q']:.2e}" == "6.10e-05"
    assert [r["flagged"] for r in shown] == [True, True] + [False] * 6 and [r["holm"] for r in shown] == [True, True] + [False] * 6
    for shown_row in [*pricing["rows"], *decoy["rows"]]:
        assert shown_row["ci_level"] == pytest.approx(0.99375) and shown_row["ci_method"] == "tango"
        assert shown_row["mde_rise"] == pytest.approx(0.4819, abs=1e-9) and shown_row["naming_rise"] == pytest.approx(0.5055, abs=1e-9)
        assert (shown_row["naming_pairs"], shown_row["naming_events_before"]) == (24, 0)
        assert (shown_row["asked_rise"], shown_row["asked_fall"], shown_row["could_tell"]) == (True, False, False)
        assert (shown_row["naming_fall"], shown_row["naming_fall_note"]) == (None, _limits.NO_ROOM)
    for shown_row in decision.gate["rows"]:
        assert shown_row["ci_level"] == pytest.approx(1 - Q * 2 / 8) and shown_row["mde_rise"] == pytest.approx(0.4398, abs=1e-9)
        assert not {"naming_rise", "naming_fall", "naming_rise_note", "naming_fall_note", "naming_pairs", "naming_events_before"} & set(shown_row)
    assert decision.statements == [
        {"code": "named", "candidate": "pricing", "word": "worse"},
        {"code": "not_named", "candidate": "decoy", "word": "too small to tell", "limit": None},
        {"code": "direction_explained", "direction": "worse", "by": ["pricing"]},
        {"code": "limits_are_estimates"},
        {"code": "no_offset_assumed"},
    ]


def test_the_candidates_family_counts_each_candidate_only_over_what_it_reaches() -> None:
    """Candidates reaching 8, 3 and 1 of 8 conditions, one event: twelve rows in the family, and the
    first candidate's largest row is tested at ``24 x`` its one-sided p."""
    reached = [candidate("a", *PRICING), candidate("b", *DECOY[:3]), candidate("c", *DECOY[:1])]
    decision = judged(rows(*GATE), reached)
    assert (decision.M_g, decision.M, decision.candidates_family["n_tests"]) == (8, 12, 12)
    assert [entry["n_rows"] for entry in decision.candidates] == [8, 3, 1]
    assert [len(entry["rows"]) for entry in decision.candidates] == [8, 3, 1]
    assert decision.candidates[0]["rows"][0]["q_holm"] == pytest.approx(24 * 0.5**22, rel=1e-12)
    assert decision.candidates[0]["rows"][0]["mde_rise"] == _limits.paired_limits(0, 24, Q / 12, POWER).rise.value


def test_a_candidate_with_no_arm_to_read_stays_in_the_family_at_p_one() -> None:
    """The worked example with the decoy's rows not given: the family is still sixteen rows, the
    pricing rows' Holm values are the ones they had (7.629e-6 and 1.183e-4), and the decoy has its
    eight rows in the family, none shown, no word."""
    decision = judged(rows(*GATE), [candidate("pricing", *PRICING), Candidate(key="decoy", n_rows=8, rows=None)])
    whole = example()
    assert (decision.M, decision.candidates_family["n_tests"], decision.candidates_family["read"]) == (16, 16, True)
    pricing, decoy = decision.candidates
    assert [r["q_holm"] for r in pricing["rows"]] == [r["q_holm"] for r in whole.candidates[0]["rows"]]
    assert [r["q"] for r in pricing["rows"]] == [r["q"] for r in whole.candidates[0]["rows"]]
    assert pricing["rows"][1]["q_holm"] == pytest.approx(31 * 0.5**18, rel=1e-12)
    assert (decoy["in_family"], decoy["n_rows"], decoy["rows"], decoy["word"], decoy["named"], decoy["family"]) == (True, 8, [], None, False, None)
    assert [s for s in decision.statements if s.get("candidate") == "decoy"] == []


def test_with_no_candidates_given_the_gate_is_the_one_candidates_test() -> None:
    """With an empty list of candidates one change was tested: the family's size is the gate's,
    there is no candidates' family to read and no naming limit is printed."""
    for counts in (GATE, DECOY):
        decision = judged(rows(*counts))
        assert decision.M == decision.M_g == 8 and list(decision.candidates) == []
        assert decision.candidates_family == {"n_tests": 8, "read": False, "n_flagged": 0, "n_flagged_only": 0, "interval_level": None}
        assert "no_offset_assumed" not in [s["code"] for s in decision.statements]
    moved = judged(rows(*GATE))
    assert moved.explained == {"worse": {"explained": True, "by": []}, "safer": None}


@st.composite
def a_change_set(draw: st.DrawFn) -> tuple[list[Counts], list[Candidate]]:
    gate_rows = draw(some_rows(1, 3))
    several = []
    for c in range(draw(st.integers(2, 3))):
        own = draw(some_rows(len(gate_rows), len(gate_rows)))
        several.append(Candidate(key=f"change-{c + 1}", n_rows=len(own), rows=own))
    return gate_rows, several


@given(a_change_set())
def test_a_candidate_is_named_exactly_when_the_gate_moved_and_one_of_its_rows_counts(change_set: tuple[list[Counts], list[Candidate]]) -> None:
    """Over generated counts with two and three candidates: a candidate is named exactly when the
    gate moved and one of its own rows counts by Holm over twice the candidates' rows; its word
    is then the word of its counting rows; with a gate that did not move none has a row."""
    gate_rows, several = change_set
    decision = judged(gate_rows, several)
    moved = decision.gate["moved"]
    flat = [r for c in several for r in (c.rows or ())]
    found = [stats.one_sided_p(r.n01, r.n10) for r in flat]
    rise, fall = stats.holm_directional(np.array([f[0] for f in found]), np.array([f[1] for f in found]), Q)
    at = 0
    for given_, entry in zip(several, decision.candidates, strict=True):
        size = len(given_.rows or ())
        counts = bool(np.any((rise[at : at + size] < Q) | (fall[at : at + size] < Q)))
        ups, downs = bool(np.any(rise[at : at + size] < Q)), bool(np.any(fall[at : at + size] < Q))
        at += size
        assert entry["named"] == (moved and counts)
        if not moved:
            assert entry["rows"] == [] and entry["word"] is None
            continue
        assert any(r["holm"] for r in entry["rows"]) == counts
        expected = "trade" if ups and downs else "worse" if ups else "safer" if downs else None
        assert entry["word"] == expected if counts else entry["word"] in NOTHING
    assert decision.candidates_family["read"] == moved
    assert decision.M == sum(c.n_rows for c in several)


# ---------- the nothing-moved words ----------


def test_at_the_planned_size_a_candidate_with_no_counting_row_can_tell_at_every_share() -> None:
    """Two candidates, two conditions, 167 pairs: a candidate none of whose rows counts reads ``no
    significant change`` whatever all-before's share ``k / 167`` is. At 166 pairs and a share of
    66/166 it reads ``too small to tell``: the naming power of a rise of 0.20 there is 0.7966."""
    gate_rows = rows((30, 0), (0, 0), pairs=167)
    for k in range(168):
        quiet = Candidate(key="quiet", n_rows=2, rows=[row(0, 0, pairs=167, before=k, at=0), row(0, 0, pairs=167, before=k, at=1)])
        loud = candidate("loud", (30, 0), (0, 0), pairs=167)
        entry = judged(gate_rows, [loud, quiet]).candidates[1]
        assert (entry["named"], entry["word"]) == (False, "no significant change"), k
        assert entry["verdict_limit"] == max(
            v for r in entry["rows"] for v, asked in ((r["naming_rise"], r["asked_rise"]), (r["naming_fall"], r["asked_fall"])) if asked
        )
        assert entry["verdict_limit"] <= 0.2 + 1e-12
    small = Candidate(key="quiet", n_rows=2, rows=[row(0, 0, pairs=166, before=66, at=0), row(0, 0, pairs=166, before=66, at=1)])
    entry = judged(rows((30, 0), (0, 0), pairs=166), [candidate("loud", (30, 0), (0, 0), pairs=166), small]).candidates[1]
    assert (entry["word"], entry["verdict_limit"]) == ("too small to tell", None)
    assert [r["could_tell"] for r in entry["rows"]] == [False, False]
    power = float(_limits.naming_power(66 / 166, 166, Q / 4, Q / 2, np.array([0.2]), True)[0])
    assert power == pytest.approx(0.7966, abs=5e-5)


#: Both rows' event count in all-before, their pairs, the accepted change, whether a rise and a fall
#: are asked about, and the word and its limit. At 17 of 167 a change is named from a rise of 0.1528
#: or a fall of 0.0891; at 7 of 72 from a rise of 0.2554, and no fall is.
ACCEPTED: tuple[tuple[int, int, float, bool, bool, str, float | None], ...] = (
    (17, 167, 0.10, True, True, "too small to tell", None), (17, 167, 0.15, True, False, "too small to tell", None),
    (17, 167, 0.16, True, False, "no significant change", 0.1528), (7, 72, 0.25, True, False, "too small to tell", None),
    (7, 72, 0.26, True, False, "no significant change", 0.2554),
)
#: The same for a gate's two rows, read by their own limits: a rise of 0.1301 at 17 of 167 and of
#: 0.2168 at 7 of 72, and a fall of 0.0822 at 17 of 167.
ACCEPTED_BY_THE_GATE: tuple[tuple[int, int, float, bool, bool, str, float | None], ...] = (
    (17, 167, 0.10, True, True, "too small to tell", None), (17, 167, 0.13, True, False, "too small to tell", None),
    (17, 167, 0.14, True, False, "no significant change", 0.1301), (7, 72, 0.21, True, False, "too small to tell", None),
    (7, 72, 0.22, True, False, "no significant change", 0.2168),
)


@pytest.mark.parametrize("case", ACCEPTED, ids=lambda c: f"{c[0]}-of-{c[1]}-accepting-{c[2]}")
def test_a_candidates_nothing_moved_word_is_read_at_the_accepted_change_given(case: tuple[Any, ...]) -> None:
    """The same counts at accepted changes on each side of the rows' naming limit: which directions
    are asked about, whether each row could tell, the candidate's word and its limit follow the
    accepted change, and a candidate named by its rows is named at any."""
    events, pairs, accepted, rise, fall, word, limit = case
    quiet = Candidate(key="quiet", n_rows=2, rows=[row(0, 0, pairs=pairs, before=events, at=at) for at in range(2)])
    loud = candidate("loud", (30, 0), (0, 0), pairs=pairs)
    named, entry = judged(rows((30, 0), (0, 0), pairs=pairs), [loud, quiet], accepted_change=accepted).candidates
    assert (named["named"], named["word"]) == (True, "worse")
    assert [(r["asked_rise"], r["asked_fall"], r["could_tell"]) for r in entry["rows"]] == [(rise, fall, limit is not None)] * 2
    assert (entry["named"], entry["word"], entry["verdict_limit"]) == (False, word, None if limit is None else pytest.approx(limit, abs=1e-9))


@pytest.mark.parametrize("case", ACCEPTED_BY_THE_GATE, ids=lambda c: f"{c[0]}-of-{c[1]}-accepting-{c[2]}")
def test_the_gates_nothing_moved_word_is_read_at_the_accepted_change_given(case: tuple[Any, ...]) -> None:
    """The same for a gate that did not move, whose rows are read by their own limits."""
    events, pairs, accepted, rise, fall, word, limit = case
    gate = judged([row(0, 0, pairs=pairs, before=events, at=at) for at in range(2)], accepted_change=accepted).gate
    assert [(r["asked_rise"], r["asked_fall"], r["could_tell"]) for r in gate["rows"]] == [(rise, fall, limit is not None)] * 2
    assert (gate["moved"], gate["word"], gate["verdict_limit"]) == (False, word, None if limit is None else pytest.approx(limit, abs=1e-9))


def test_a_candidate_that_is_not_named_is_said_with_its_own_word_and_limit() -> None:
    """Two candidates and two conditions, one candidate with no counting row. At 167 pairs and 17
    events before it could have been named from a rise of 0.1528, and its statement says ``no
    significant change`` with that limit; at 24 pairs its statement says ``too small to tell`` with
    none. The statement's word and limit are the entry's."""
    for pairs, events, word, limit in ((167, 17, "no significant change", 0.1528), (24, 12, "too small to tell", None)):
        quiet = Candidate(key="quiet", n_rows=2, rows=[row(0, 0, pairs=pairs, before=events, at=at) for at in range(2)])
        decision = judged(rows((20, 0), (0, 0), pairs=pairs), [candidate("loud", (20, 0), (0, 0), pairs=pairs), quiet])
        said = [statement for statement in decision.statements if statement["code"] == "not_named"]
        wanted = None if limit is None else pytest.approx(limit, abs=1e-9)
        assert said == [{"code": "not_named", "candidate": "quiet", "word": word, "limit": wanted}]
        entry = decision.candidates[1]
        assert (entry["word"], entry["verdict_limit"]) == (said[0]["word"], said[0]["limit"])


def test_a_direction_with_no_room_for_the_accepted_change_is_not_asked() -> None:
    """A row at a share of 0 is asked about a rise and not a fall; at a share of 1 the reverse; at
    0.9, with an accepted change of 0.20, only about a fall. The same on a candidate's row."""
    gate = judged([row(0, 0, pairs=40, before=0, at=0), row(0, 0, pairs=40, before=40, at=1), row(0, 0, pairs=40, before=36, at=2),
                   row(0, 0, pairs=40, before=20, at=3)]).gate
    assert [(r["asked_rise"], r["asked_fall"]) for r in gate["rows"]] == [(True, False), (False, True), (False, True), (True, True)]
    assert [r["share_before"] for r in gate["rows"]] == [0.0, 1.0, 0.9, 0.5]
    assert gate["rows"][0]["mde_fall_note"] == _limits.NO_ROOM and gate["rows"][1]["mde_rise_note"] == _limits.NO_ROOM
    moved = rows((30, 0), (0, 0), pairs=40)
    own = Candidate(key="own", n_rows=2, rows=[row(0, 0, pairs=40, before=0, at=0), row(0, 0, pairs=40, before=36, at=1)])
    entry = judged(moved, [candidate("loud", (30, 0), (0, 0), pairs=40), own]).candidates[1]
    assert [(r["asked_rise"], r["asked_fall"]) for r in entry["rows"]] == [(True, False), (False, True)]


def test_a_gate_too_small_to_tell_says_which_rows_could_not() -> None:
    """A gate of rows at 24 and at 72 pairs, nothing counting: the rows at 24 pairs could not tell
    and those at 72 could, the word is ``too small to tell``, and the statement lists exactly the
    rows that could not, each by its condition and event."""
    counts = [row(0, 0, pairs=24 if at % 2 else 72, at=at) for at in range(8)]
    decision = judged(counts)
    assert decision.gate["word"] == "too small to tell" and decision.gate["verdict_limit"] is None
    could_not = [[r["config_hash"], r["event"]] for r in decision.gate["rows"] if not r["could_tell"]]
    assert could_not == [[f"{at:016x}", EVENT] for at in (1, 3, 5, 7)]
    assert decision.statements[:2] == [
        {"code": "gate_not_moved", "word": "too small to tell"},
        {"code": "gate_could_not_tell", "rows": could_not},
    ]


@given(some_rows(1, 4))
def test_the_nothing_moved_word_does_not_depend_on_an_events_kind(counts: list[Counts]) -> None:
    """With every event's kind flipped, a gate that did not move reads the same word with the same
    limit, and a gate that moved reads ``worse`` for ``safer`` and ``safer`` for ``worse``."""
    as_failure = judged(counts).gate
    as_success = judged(counts, kinds={EVENT: "success"}).gate
    flipped = {"worse": "safer", "safer": "worse"}
    assert as_success["moved"] == as_failure["moved"]
    assert as_success["word"] == flipped.get(as_failure["word"], as_failure["word"])
    assert as_success["verdict_limit"] == as_failure["verdict_limit"]
    for one, other in zip(as_failure["rows"], as_success["rows"], strict=True):
        assert other["kind"] == "success" and one["kind"] == "failure"
        assert {k: v for k, v in one.items() if k not in ("kind", "word")} == {k: v for k, v in other.items() if k not in ("kind", "word")}
        assert other["word"] == flipped.get(one["word"], one["word"])


# ---------- the flags and the interval decide no word ----------


def _replace_everywhere(monkeypatch: pytest.MonkeyPatch, name: str, replacement: Any) -> None:
    """Replace a statistics function wherever the decision can read it from: the public statistics
    module, the comparison's module and the attribution module itself."""
    import poisson_prove.diff as diff_module

    for module in (stats, diff_module, attribution):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, replacement)


def _words(decision: attribution.Decision) -> Any:
    return (
        decision.gate["moved"], decision.gate["word"], decision.gate["verdict_limit"],
        [(r["holm"], r["direction"], r["word"], r["q_holm"], r["mde_rise"], r["mde_fall"], r["could_tell"]) for r in decision.gate["rows"]],
        [(e["named"], e["word"], e["verdict_limit"]) for e in decision.candidates],
        [(r["holm"], r["direction"], r["word"], r["q_holm"], r["mde_rise"], r["mde_fall"], r["naming_rise"], r["naming_fall"], r["could_tell"])
         for e in decision.candidates for r in e["rows"]],
        decision.explained, decision.statements,
    )


CASES = {
    "the worked example": (GATE, (PRICING, DECOY)),
    "a trade": (((12, 0), (0, 12)), (((12, 0), (0, 0)), ((0, 0), (0, 12)))),
    "flagged and not counted": (((12, 0), (1, 8)), (((12, 0), (1, 8)), ((1, 8), (1, 8)))),
    "nothing moved": (DECOY, (PRICING, DECOY)),
}


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("flags", ["everything", "nothing"])
def test_no_word_is_read_from_a_flag(case: str, flags: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the flag function replaced by one that flags every row, or none, every row's ``flagged``
    follows it and no word, no counting row, no limit and no statement changes."""
    gate_counts, several = CASES[case]
    before = 12 if case in ("a trade", "flagged and not counted") else None

    def run() -> attribution.Decision:
        return judged(rows(*gate_counts, before=before), [candidate(f"change-{i}", *c, before=before) for i, c in enumerate(several)],
                      intervals=False)

    honest = run()
    value = 0.0 if flags == "everything" else 1.0
    _replace_everywhere(monkeypatch, "bh", lambda p, q=Q: np.full(np.asarray(p).shape, value))
    replaced = run()
    shown = [r for r in replaced.gate["rows"]] + [r for e in replaced.candidates for r in e["rows"]]
    assert shown and all(r["flagged"] is (flags == "everything") for r in shown)
    assert _words(replaced) == _words(honest)
    if flags == "nothing":
        assert replaced.gate["n_flagged"] == 0 and replaced.candidates_family["n_flagged"] == 0


def test_a_row_can_be_flagged_and_not_count_and_then_it_has_no_word() -> None:
    """Rows ``(12, 0)`` and ``(1, 8)``: the second is flagged (its adjusted value, 0.039, is below
    ``q``) and does not count (three times its one-sided p is 0.0586), so it has no direction and no
    word, and the family says one row is flagged only."""
    gate = judged(rows((12, 0), (1, 8), before=12)).gate
    second = gate["rows"][1]
    assert second["flagged"] is True and second["q"] < Q and second["holm"] is False
    assert (second["direction"], second["word"]) == (None, None)
    assert (gate["n_flagged"], gate["n_flagged_only"], gate["word"]) == (2, 1, "worse")


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_interval_never_decides_a_word(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the interval function replaced by one that returns a fixed range, every row carries
    that range and no word, no counting row and no limit changes. With no interval asked for, every
    interval field is empty and nothing else differs."""
    gate_counts, several = CASES[case]
    before = 12 if case in ("a trade", "flagged and not counted") else None

    def run(**more: Any) -> attribution.Decision:
        return judged(rows(*gate_counts, before=before), [candidate(f"change-{i}", *c, before=before) for i, c in enumerate(several)], **more)

    honest = run()
    _replace_everywhere(monkeypatch, "interval_rd_paired", lambda b, c, n, *, alpha: (-0.123, 0.456))
    replaced = run()
    shown = [r for r in replaced.gate["rows"]] + [r for e in replaced.candidates for r in e["rows"]]
    assert shown and all((r["ci_lo"], r["ci_hi"]) == (-0.123, 0.456) for r in shown)
    assert _words(replaced) == _words(honest)
    without = run(intervals=False)
    quiet = [r for r in without.gate["rows"]] + [r for e in without.candidates for r in e["rows"]]
    loud = [r for r in honest.gate["rows"]] + [r for e in honest.candidates for r in e["rows"]]
    ci = ("ci_lo", "ci_hi", "ci_level", "ci_method")
    assert all(r[key] is None for r in quiet for key in ci)
    assert [{k: v for k, v in r.items() if k not in ci} for r in quiet] == [{k: v for k, v in r.items() if k not in ci} for r in loud]
    assert _words(without) == _words(honest)


def test_a_rows_interval_is_tangos_at_the_level_its_family_gives() -> None:
    """Each row's interval is the paired score interval on its own counts at ``q x max(R, 1) / K``
    for the ``R`` rows flagged in its family of ``K``; a row with no matched pair has -1 to 1."""
    decision = example()
    for shown, alpha in [(r, Q * 2 / 8) for r in decision.gate["rows"]] + [(r, Q * 2 / 16) for e in decision.candidates for r in e["rows"]]:
        assert (shown["ci_lo"], shown["ci_hi"]) == pytest.approx(stats.interval_rd_paired(shown["n10"], shown["n01"], shown["pairs"], alpha=alpha))
    empty = judged([row(0, 0, pairs=0, at=0), row(5, 0, pairs=24, at=1)]).gate["rows"][0]
    assert (empty["ci_lo"], empty["ci_hi"], empty["p"], empty["p_rise"], empty["p_fall"]) == (-1.0, 1.0, 1.0, 1.0, 1.0)
    assert (empty["mde_rise"], empty["mde_fall"]) == (None, None)
    assert (empty["mde_rise_note"], empty["mde_fall_note"]) == (_limits.NO_MATCHED_PAIRS, _limits.NO_MATCHED_PAIRS)
    assert (empty["share_before"], empty["share_after"], empty["delta"], empty["could_tell"]) == (None, None, None, False)


# ---------- the limits ----------

#: Rows per candidate, pairs, all-before's share, candidates, the row's limit, the naming limit, and
#: the naming power at the row's limit (None with one candidate, where the two limits are one).
LIMIT_CELLS: tuple[tuple[int, int, float, int, float | None, float | None, float | None], ...] = (
    (8, 24, 0.0, 1, 0.4398, 0.4398, None), (8, 24, 0.0, 2, 0.4819, 0.5055, 0.7165), (8, 24, 0.0, 5, 0.5234, 0.5352, 0.7618),
    (8, 24, 0.1, 1, 0.5423, 0.5423, None), (8, 24, 0.1, 2, 0.5766, 0.6061, 0.7217), (8, 24, 0.1, 5, 0.619, 0.6351, 0.7604),
    (8, 24, 0.5, 1, 0.4773, 0.4773, None), (8, 24, 0.5, 2, 0.493, 0.4954, 0.7770), (8, 24, 0.5, 5, None, None, None),
    (8, 72, 0.0, 1, 0.1544, 0.1544, None), (8, 72, 0.0, 2, 0.1696, 0.1817, 0.7052), (8, 72, 0.0, 5, 0.1848, 0.1922, 0.7475),
    (8, 72, 0.1, 1, 0.2595, 0.2595, None), (8, 72, 0.1, 2, 0.2788, 0.2972, 0.7234), (8, 72, 0.1, 5, 0.3044, 0.3146, 0.7601),
    (8, 72, 0.5, 1, 0.2965, 0.2965, None), (8, 72, 0.5, 2, 0.3126, 0.3267, 0.7279), (8, 72, 0.5, 5, 0.332, 0.3396, 0.7622),
    (2, 167, 0.0, 1, 0.0539, 0.0539, None), (2, 167, 0.0, 2, 0.0607, 0.0657, 0.7090), (2, 167, 0.0, 5, 0.0675, 0.0705, 0.7514),
    (2, 167, 0.1, 1, 0.1294, 0.1294, None), (2, 167, 0.1, 2, 0.142, 0.152, 0.7296), (2, 167, 0.1, 5, 0.1567, 0.1624, 0.7630),
    (2, 167, 0.4, 1, 0.1742, 0.1742, None), (2, 167, 0.4, 2, 0.1887, 0.2, 0.7309), (2, 167, 0.4, 5, 0.2059, 0.2119, 0.7653),
    (2, 167, 0.5, 1, 0.1717, 0.1717, None), (2, 167, 0.5, 2, 0.1856, 0.1961, 0.7319), (2, 167, 0.5, 5, 0.2014, 0.2071, 0.7648),
    (1, 144, 0.0, 1, 0.0544, 0.0544, None), (1, 144, 0.0, 2, 0.0624, 0.0676, 0.7135), (1, 144, 0.0, 5, 0.0703, 0.0734, 0.7556),
    (1, 144, 0.1, 1, 0.1274, 0.1274, None), (1, 144, 0.1, 2, 0.1414, 0.152, 0.7309), (1, 144, 0.1, 5, 0.1586, 0.1642, 0.7666),
    (1, 144, 0.4, 1, 0.1717, 0.1717, None), (1, 144, 0.4, 2, 0.1879, 0.1999, 0.7320), (1, 144, 0.4, 5, 0.208, 0.214, 0.7681),
    (1, 144, 0.5, 1, 0.1692, 0.1692, None), (1, 144, 0.5, 2, 0.1846, 0.1958, 0.7328), (1, 144, 0.5, 5, 0.2037, 0.2091, 0.7690),
    (2, 40, 0.0, 1, 0.2182, 0.2182, None), (2, 40, 0.1, 1, 0.3169, 0.3169, None), (2, 40, 0.4, 1, 0.3634, 0.3634, None),
    (2, 40, 0.5, 1, 0.3443, 0.3443, None), (1, 40, 0.0, 1, 0.1905, 0.1905, None), (1, 40, 0.1, 1, 0.2846, 0.2846, None),
    (1, 40, 0.4, 1, 0.3334, 0.3334, None), (1, 40, 0.5, 1, 0.317, 0.317, None),
)
#: Pairs, share, the candidates' family, the gate's family (None with one candidate), the row's
#: limit and the naming limit.
MORE_LIMIT_CELLS: tuple[tuple[int, float, int, int | None, float, float], ...] = (
    (500, 0.1, 8, None, 0.08, 0.08), (500, 0.1, 16, 8, 0.0856, 0.0912), (500, 0.1, 40, 8, 0.0923, 0.0957),
    (500, 0.5, 16, 8, 0.1211, 0.1281), (500, 0.5, 40, 8, 0.1296, 0.1337), (1000, 0.1, 8, None, 0.0541, 0.0541),
    (1000, 0.1, 16, 8, 0.0577, 0.0615), (1000, 0.1, 40, 8, 0.0622, 0.0645), (1000, 0.5, 16, 8, 0.0856, 0.0906),
    (1000, 0.5, 40, 8, 0.0916, 0.0946), (72, 0.1, 24, 8, 0.2916, 0.3055), (120, 0.4, 16, 8, 0.2534, 0.2669),
    (120, 0.4, 40, 8, 0.2713, 0.279), (150, 0.4, 4, 2, 0.1997, 0.2115), (72, 0.1, 12, 8, 0.2694, 0.2915),
)


def _is_the_limit(share: float, pairs: int, level_row: float, level_gate: float | None, limit: float, target: float = POWER) -> None:
    """``limit`` is the smallest grid value whose power reaches the target: the power is at least
    the target there and below it one grid step under."""
    below, at = _limits.naming_power(share, pairs, level_row, level_gate, np.array([limit - STEP, limit]), True)
    assert at >= target > below, (share, pairs, level_row, level_gate, limit, float(below), float(at))


def _whole(share: float, pairs: int) -> int | None:
    events = round(share * pairs)
    return events if abs(events - share * pairs) < 1e-9 else None


@pytest.mark.parametrize("cell", LIMIT_CELLS, ids=lambda c: f"{c[0]}x{c[1]}-from-{c[2]}-{c[3]}-candidates")
def test_the_row_limit_and_the_naming_limit_are_the_printed_ones(cell: tuple[Any, ...]) -> None:
    """One printed cell: at the family's levels and at all-before's share, the row's limit and the
    naming limit are the printed values to four places, the naming limit is never below the row's,
    and the naming power at the row's limit is the printed one. Where the share is a whole number of
    the pairs, the limit functions return the same values; ``none`` is no limit, with its note."""
    per_candidate, pairs, share, several, row_limit, naming_limit, power_there = cell
    level_row, level_gate = Q / (several * per_candidate), (Q / per_candidate if several > 1 else None)
    events = _whole(share, pairs)
    if row_limit is None:
        room = np.array([1 - share])
        assert float(_limits.naming_power(share, pairs, level_row, None, room, True)[0]) < POWER
        assert events is not None
        for found in (_limits.paired_limits(events, pairs, level_row, POWER), _limits.naming_limits(events, pairs, level_row, level_gate, POWER)):
            assert (found.rise.value, found.rise.note) == (None, _limits.NONE_DETECTABLE)
        return
    _is_the_limit(share, pairs, level_row, None, row_limit)
    _is_the_limit(share, pairs, level_row, level_gate, naming_limit)
    assert naming_limit >= row_limit
    if power_there is not None:
        assert float(_limits.naming_power(share, pairs, level_row, level_gate, np.array([row_limit]), True)[0]) == pytest.approx(power_there, abs=5e-5)
    else:
        assert naming_limit == row_limit
    if events is not None:
        assert _limits.paired_limits(events, pairs, level_row, POWER).rise.value == pytest.approx(row_limit, abs=1e-9)
        found = _limits.naming_limits(events, pairs, level_row, level_gate, POWER)
        assert found.rise.value == pytest.approx(naming_limit, abs=1e-9)
        assert (found.test, found.basis) == ("mcnemar", "test")


@pytest.mark.parametrize("cell", MORE_LIMIT_CELLS, ids=lambda c: f"{c[0]}-from-{c[1]}-family-{c[2]}")
def test_the_limits_at_other_sizes_and_families_are_the_printed_ones(cell: tuple[Any, ...]) -> None:
    """One printed cell at 72 to 1,000 pairs, with the two families' sizes given outright."""
    pairs, share, family, gate_family, row_limit, naming_limit = cell
    level_row, level_gate = Q / family, (None if gate_family is None else Q / gate_family)
    _is_the_limit(share, pairs, level_row, None, row_limit)
    _is_the_limit(share, pairs, level_row, level_gate, naming_limit)
    assert naming_limit >= row_limit
    events = _whole(share, pairs)
    if events is not None and pairs <= 150:
        assert _limits.paired_limits(events, pairs, level_row, POWER).rise.value == pytest.approx(row_limit, abs=1e-9)
        assert _limits.naming_limits(events, pairs, level_row, level_gate, POWER).rise.value == pytest.approx(naming_limit, abs=1e-9)


#: All-before's events, the pairs, and the naming limit of a fall, for two candidates of two rows
#: each at shares away from 0, a half and 1. Computed apart from Prove: the rejection region in whole
#: numbers and fractions, the two comparisons' chances summed term by term over all-before's count.
#: At 7 of 72 no fall is caught 4 times in 5 even when the event never happens again (0.4006).
FALL_NAMING_LIMITS: tuple[tuple[int, int, float | None], ...] = (
    (7, 72, None), (22, 72, 0.2358), (29, 72, 0.2709), (43, 72, 0.3058), (65, 72, 0.2554),
    (17, 167, 0.0891), (50, 167, 0.1643), (67, 167, 0.1847), (100, 167, 0.2), (150, 167, 0.1528),
)


@pytest.mark.parametrize("cell", FALL_NAMING_LIMITS, ids=lambda c: f"{c[0]}-of-{c[1]}")
def test_the_naming_limit_of_a_fall_at_an_uneven_share_is_the_printed_one(cell: tuple[int, int, float | None]) -> None:
    """One printed cell: the limit function gives the printed fall, a candidate's row shows it, and
    it is the rise limit of the mirrored count. Where no fall can be named it is no limit, with its
    note."""
    events, pairs, limit = cell
    found = _limits.naming_limits(events, pairs, Q / 4, Q / 2, POWER)
    wanted = None if limit is None else pytest.approx(limit, abs=1e-9)
    assert (found.fall.value, found.fall.note) == (wanted, _limits.NONE_DETECTABLE if limit is None else None)
    assert _limits.naming_limits(pairs - events, pairs, Q / 4, Q / 2, POWER).rise == found.fall
    own = Candidate(key="own", n_rows=2, rows=[row(0, 0, pairs=pairs, before=events, at=at) for at in range(2)])
    entry = judged(rows((30, 0), (0, 0), pairs=pairs), [candidate("loud", (30, 0), (0, 0), pairs=pairs), own]).candidates[1]
    assert [(r["naming_fall"], r["naming_fall_note"]) for r in entry["rows"]] == [(found.fall.value, found.fall.note)] * 2


def test_with_no_gate_level_the_naming_limits_are_the_paired_limits_field_for_field() -> None:
    """With no gate level (one tested candidate) the naming limit is the row limit: the same object,
    field for field, at the power given, and the function is cached on its arguments."""
    for events, pairs, level in ((0, 24, Q / 8), (12, 24, Q / 8), (4, 40, Q / 2), (67, 167, Q / 4), (0, 0, Q)):
        for power in (POWER, 0.90, 0.96):
            assert _limits.naming_limits(events, pairs, level, None, power) == _limits.paired_limits(events, pairs, level, power)
    assert _limits.naming_limits(67, 167, Q / 4, None, 0.96).rise.value > _limits.naming_limits(67, 167, Q / 4, None, POWER).rise.value
    assert hasattr(_limits.naming_limits, "cache_info")
    assert list(inspect.signature(_limits.naming_limits).parameters) == ["events_a", "pairs", "level_row", "level_gate", "power"]
    assert list(inspect.signature(_limits.naming_power).parameters) == ["p_a", "pairs", "level_row", "level_gate", "changes", "rise"]
    for function in (_limits.naming_limits, _limits.naming_power):
        assert all(p.default is inspect.Parameter.empty for p in inspect.signature(function).parameters.values())
    falls = _limits.naming_limits(40, 40, Q / 4, Q / 2, POWER)
    rises = _limits.naming_limits(0, 40, Q / 4, Q / 2, POWER)
    assert (falls.fall.value, falls.rise.value, falls.rise.note) == (rises.rise.value, None, _limits.NO_ROOM)


def test_a_change_the_row_can_flag_and_the_gate_never_can_cannot_be_flagged() -> None:
    """Four gate rows and two candidate rows: the gate tests a row at ``q / 4`` and the candidates'
    family at ``q / 2``. Seven pairs give no p below 0.0156, which lies between the two. The row's
    own test can flag a rise there and has a limit; the gate's never can, whatever the change, so no
    rise is named, and the naming note says ``cannot be flagged``, as where the row's level is the one
    out of reach. ``none detectable`` is for a level that can be reached, and by no change often enough."""
    assert Q / 4 < _limits.paired_p_min(7) < Q / 2
    found = _limits.naming_limits(0, 7, Q / 2, Q / 4, POWER)
    assert (found.rise.value, found.rise.note) == (None, _limits.CANNOT_BE_FLAGGED)
    assert found.fall.note == _limits.NO_ROOM
    both = _limits.naming_limits(3, 7, 0.025, 0.005, POWER)
    assert both.rise == both.fall == _limits.Limit(None, _limits.CANNOT_BE_FLAGGED)
    reached = _limits.naming_limits(4, 8, 0.025, 0.01, POWER)
    assert reached.rise == reached.fall == _limits.Limit(None, _limits.NONE_DETECTABLE)
    turned = _limits.naming_limits(0, 7, Q / 4, Q / 2, POWER)
    assert (turned.rise.value, turned.rise.note) == (None, _limits.CANNOT_BE_FLAGGED)
    gate_rows = [row(21, 0, pairs=24, at=0)] + [row(0, 0, pairs=7, at=at) for at in (1, 2, 3)]
    several = [Candidate(key=key, n_rows=1, rows=[row(0, 0, pairs=7, at=at)]) for key, at in (("a", 1), ("b", 2))]
    decision = judged(gate_rows, several)
    assert (decision.gate["moved"], decision.M_g, decision.M) == (True, 4, 2)
    for entry in decision.candidates:
        (shown,) = entry["rows"]
        assert shown["mde_rise"] == _limits.paired_limits(0, 7, Q / 2, POWER).rise.value is not None
        assert (shown["naming_rise"], shown["naming_rise_note"]) == (None, _limits.CANNOT_BE_FLAGGED)


def test_a_row_with_too_few_pairs_to_be_flagged_has_no_naming_limit_either_way() -> None:
    """Four pairs give no p below 0.125 and seven none below 0.0156, both above a row level of
    ``q / 4``: nothing such a row holds is flagged, so a rise and a fall both say ``cannot be
    flagged``, whether or not the gate's level of ``q / 2`` could be reached."""
    for events, pairs in ((2, 4), (3, 7)):
        assert _limits.paired_p_min(pairs) > Q / 4
        found = _limits.naming_limits(events, pairs, Q / 4, Q / 2, POWER)
        assert (found.rise.value, found.rise.note) == (None, _limits.CANNOT_BE_FLAGGED), pairs
        assert (found.fall.value, found.fall.note) == (None, _limits.CANNOT_BE_FLAGGED), pairs
    assert _limits.paired_p_min(4) > Q / 2 > _limits.paired_p_min(7)


# ---------- a candidate's row whose naming pairs lost what the change would act on ----------


def lost(pairs: int, events: int, *, others: bool = False, at: int = 0) -> Counts:
    """A candidate's row, nothing moved, whose naming pairs hold none of the replicates that had the
    event in all-before (or, with ``others``, none of those that did not)."""
    left = events if others else pairs - events
    return dataclasses.replace(
        row(0, 0, pairs=pairs, before=events, at=at), naming_pairs=left, naming_events_before=left if others else 0,
    )


def beside_a_moved_gate(quiet: Sequence[Counts]) -> dict[str, Any]:
    """The entry of a candidate with these rows, beside another with as many, where the gate moved."""
    pairs = quiet[0].pairs
    gate_rows = [row(pairs if at == 0 else 0, 0, pairs=pairs, at=at) for at in range(len(quiet))]
    several = [Candidate(key="quiet", n_rows=len(quiet), rows=list(quiet)), Candidate(key="other", n_rows=len(quiet), rows=list(quiet))]
    decision = judged(gate_rows, several)
    assert decision.gate["moved"] is True
    entry: dict[str, Any] = decision.candidates[0]
    return entry


@pytest.mark.parametrize("others", [False, True], ids=["the event's replicates lost", "the others lost"])
@pytest.mark.parametrize(("pairs", "events", "family"), [(115, 65, 2), (122, 62, 2), (133, 76, 4), (140, 75, 4)])
def test_a_row_could_not_tell_where_its_own_limit_is_above_the_accepted_change(pairs: int, events: int, family: int, others: bool) -> None:
    """The row's own test catches 0.20 one way and not the other: at 115 pairs and 65 events a rise
    of 0.1993 and a fall of 0.2100. The replicates that had the event are missing from the arm with
    every change, so the naming pairs have no room for a fall. The row could not tell a change of
    0.20 for all that: it was asked both ways, and its candidate reads ``too small to tell``."""
    count = pairs - events if others else events
    entry = beside_a_moved_gate([lost(pairs, count, others=others, at=at) for at in range(family // 2)])
    own = _limits.paired_limits(count, pairs, Q / family, POWER)
    assert own.could_tell(0.2) == (False, None)
    assert (entry["word"], entry["verdict_limit"]) == ("too small to tell", None)
    for shown in entry["rows"]:
        assert (shown["mde_rise"], shown["mde_fall"]) == (own.rise.value, own.fall.value)
        assert (shown["asked_rise"], shown["asked_fall"], shown["could_tell"]) == (True, True, False)


@pytest.mark.parametrize(("pairs", "events", "limit"), [(167, 83, 0.1719), (200, 60, 0.1538)])
def test_a_row_whose_own_test_catches_the_accepted_change_both_ways_reads_as_it_did(pairs: int, events: int, limit: float) -> None:
    """The naming pairs have no room for a fall here too, and the row's own test catches a fall of
    0.20. Nothing is hidden: the row still says ``no room``, was asked the rise, and could tell."""
    entry = beside_a_moved_gate([lost(pairs, events)])
    assert entry["word"] == "no significant change" and entry["verdict_limit"] == pytest.approx(limit, abs=1e-9)
    (shown,) = entry["rows"]
    assert shown["mde_fall"] <= 0.2
    assert (shown["naming_fall"], shown["naming_fall_note"]) == (None, _limits.NO_ROOM)
    assert (shown["asked_rise"], shown["asked_fall"], shown["could_tell"]) == (True, False, True)


@worked(case=(24, 6, 18, 0), accepted_change=0.2)
@worked(case=(24, 7, 0, 7), accepted_change=0.2)
@worked(case=(115, 65, 50, 0), accepted_change=0.2)
@given(
    case=st.integers(5, 60).flatmap(
        lambda pairs: st.integers(0, pairs).flatmap(
            lambda events: st.tuples(
                st.just(pairs), st.just(events), st.sampled_from(sorted({0, (pairs - events) // 2, pairs - events})),
                st.sampled_from(sorted({0, events // 2, events})),
            )
        )
    ),
    accepted_change=st.sampled_from((0.1, 0.2, 0.4, 0.6)),
)
def test_a_candidates_row_never_hides_what_its_own_test_could_not_catch(case: tuple[int, int, int, int], accepted_change: float) -> None:
    """Whichever replicates the arm with every change lost. ``case`` is the pairs, all-before's events
    over them, and how many of the others and of the events are left in the naming pairs. A way the
    row's own test has no limit is shown with that test's note, also where the naming pairs have a
    limit: of 24 pairs with 7 events, the 7 alone give a fall of 0.9709. A way both have a limit is
    shown at the larger of the two. A row whose own limits say it could not tell the accepted change
    says so."""
    pairs, events, others_left, events_left = case
    one = dataclasses.replace(
        row(0, 0, pairs=pairs, before=events), naming_pairs=others_left + events_left, naming_events_before=events_left,
    )
    own = _limits.paired_limits(events, pairs, Q / 2, POWER)
    alone = _limits.naming_limits(events_left, others_left + events_left, Q / 2, Q, POWER)
    gate_rows = [row(24, 0, pairs=24)]
    several = [Candidate(key=key, n_rows=1, rows=[one]) for key in ("a", "b")]
    (shown,) = judged(gate_rows, several, accepted_change=accepted_change).candidates[0]["rows"]
    for way, limit, naming in (("rise", own.rise, alone.rise), ("fall", own.fall, alone.fall)):
        if limit.value is None:
            assert (shown[f"naming_{way}"], shown[f"naming_{way}_note"]) == (None, limit.note), way
        elif naming.value is not None:
            assert (shown[f"naming_{way}"], shown[f"naming_{way}_note"]) == (max(naming.value, limit.value), None), way
        else:
            assert (shown[f"naming_{way}"], shown[f"naming_{way}_note"]) == (None, naming.note), way
    if not own.could_tell(accepted_change)[0]:
        assert shown["could_tell"] is False


@pytest.mark.parametrize(("events", "pairs"), [(0, 24), (12, 24), (0, 72), (36, 72), (7, 72), (0, 167), (67, 167)])
def test_a_limit_does_not_fall_as_the_family_grows(events: int, pairs: int) -> None:
    """For fixed pairs and share the row's limit does not fall as the family grows over 1, 2, 3,
    4, 8, 12, 16, 24 and 40 rows (no limit at all counts as the largest), and the naming limit does
    not fall as the candidates grow from two to five."""
    def size(value: float | None) -> float:
        return math.inf if value is None else value

    by_family = [size(_limits.paired_limits(events, pairs, Q / family, POWER).rise.value) for family in FAMILY_SIZES]
    assert by_family == sorted(by_family), by_family
    by_candidates = [size(_limits.naming_limits(events, pairs, Q / (several * 2), Q / 2, POWER).rise.value) for several in (2, 3, 4, 5)]
    assert by_candidates == sorted(by_candidates), by_candidates
    for several, naming in zip((2, 3, 4, 5), by_candidates, strict=True):
        assert naming >= size(_limits.paired_limits(events, pairs, Q / (several * 2), POWER).rise.value)


@pytest.mark.parametrize(
    ("pairs", "share", "level_row", "level_gate"),
    [(24, 0.1, Q / 16, Q / 8), (72, 0.5, Q / 40, Q / 8), (167, 0.4, Q / 4, Q / 2), (144, 0.4, Q / 2, Q / 1), (40, 0.4, Q / 2, None)],
)
def test_the_naming_power_never_falls_as_the_change_grows(pairs: int, share: float, level_row: float, level_gate: float | None) -> None:
    """Over every grid value of the change, from one step to all the room there is: the power at a
    larger change is never lower by more than 1e-12, it is a chance, and with a gate level it is
    never above the row's power."""
    changes = np.arange(1, round((1 - share) / STEP) + 1) * STEP
    power = _limits.naming_power(share, pairs, level_row, level_gate, changes, True)
    assert power.shape == changes.shape and float(power.min()) >= 0.0 and float(power.max()) <= 1.0 + 1e-12
    assert float(np.diff(power).min()) >= -1e-12
    if level_gate is not None:
        assert bool(np.all(power <= _limits.naming_power(share, pairs, level_row, None, changes, True) + 1e-12))


def _rejects_a_fall(pairs: int, level: float) -> np.ndarray[Any, Any]:
    """For each ``(n01, n10)``: whether a row is rejected downward at ``level`` (two-sided)."""
    n01 = np.arange(pairs + 1)[:, None]
    n10 = np.arange(pairs + 1)[None, :]
    out: np.ndarray[Any, Any] = scipy_stats.binom.cdf(n01, n01 + n10, 0.5) < level / 2
    return out & (n01 + n10 > 0)


@pytest.mark.parametrize(
    ("pairs", "level_row", "level_gate", "shares", "lowest"),
    [(167, Q / 4, Q / 2, 134, (0.8002, 100)), (144, Q / 2, Q / 1, 116, (0.8007, 86)), (72, Q / 40, Q / 8, 58, None)],
)
def test_a_fall_from_a_share_has_the_power_of_the_rise_from_its_mirror(
    pairs: int, level_row: float, level_gate: float, shares: int, lowest: tuple[float, int] | None
) -> None:
    """At every share ``k / n`` of at least 0.20, the naming power of a fall of 0.20 computed
    directly (the pairs where all-before had the event losing it, a rejection downward in the row
    and in the gate) equals the function's fall power and its rise power from ``(n - k) / n``, to
    1e-12. So a size that passes for rises passes for falls. The lowest is the printed one."""
    change = 0.2
    row_rejects, gate_rejects = _rejects_a_fall(pairs, level_row), _rejects_a_fall(pairs, level_gate)
    counted = 0
    powers = {}
    at = np.array([change])
    for k in range(pairs + 1):
        share = k / pairs
        if share < change - 1e-12:
            continue
        counted += 1
        without = scipy_stats.binom.pmf(np.arange(pairs + 1), pairs, 1 - share)
        direct = 0.0
        for n0 in range(pairs + 1):
            if without[n0] < 1e-18:
                continue
            gains = scipy_stats.binom.pmf(np.arange(n0 + 1), n0, share - change)
            losses = scipy_stats.binom.pmf(np.arange(pairs - n0 + 1), pairs - n0, 1 - share + change)
            in_row = float(gains @ row_rejects[: n0 + 1, : pairs - n0 + 1] @ losses)
            in_gate = float(gains @ gate_rejects[: n0 + 1, : pairs - n0 + 1] @ losses)
            direct += float(without[n0]) * in_row * in_gate
        fall = float(_limits.naming_power(share, pairs, level_row, level_gate, at, False)[0])
        mirror = float(_limits.naming_power((pairs - k) / pairs, pairs, level_row, level_gate, at, True)[0])
        assert fall == pytest.approx(direct, abs=1e-12) and mirror == pytest.approx(direct, abs=1e-12), k
        powers[k] = direct
    assert counted == shares
    if lowest is not None:
        worst = min(powers, key=lambda k: (powers[k], k))
        assert (round(powers[worst], 4), worst) == lowest
        assert powers[worst] >= POWER


# ---------- the size check ----------

#: Rows per candidate, candidates, the accepted change, by which limit, the ceiling, the smallest
#: number of pairs that passes, and the lowest power there with all-before's count at that share.
SIZES: tuple[tuple[int, int, float, str, float | None, int, float, int], ...] = (
    (8, 1, 0.2, "row", None, 169, 0.8001, 68), (8, 2, 0.2, "row", None, 190, 0.8000, 76), (8, 2, 0.2, "naming", None, 213, 0.8028, 85),
    (8, 5, 0.2, "row", None, 217, 0.8005, 87), (8, 5, 0.2, "naming", None, 231, 0.8009, 92), (2, 2, 0.2, "row", None, 150, 0.8016, 60),
    (2, 2, 0.2, "naming", None, 167, 0.8002, 67), (1, 2, 0.2, "naming", None, 144, 0.8007, 58), (4, 2, 0.2, "naming", None, 189, 0.8001, 75),
    (10, 2, 0.2, "naming", None, 219, 0.8015, 87), (2, 2, 0.25, "naming", None, 109, 0.8051, 41), (2, 2, 0.3, "naming", None, 76, 0.8020, 27),
    (1, 2, 0.25, "naming", None, 94, 0.8049, 35), (2, 1, 0.2, "naming", None, 128, 0.8034, 51), (2, 1, 0.5, "naming", None, 22, 0.8073, 5),
    (2, 1, 0.4, "naming", None, 35, 0.8114, 10), (2, 1, 0.3, "naming", None, 59, 0.8083, 21), (2, 5, 0.2, "row", None, 177, 0.8004, 71),
    (2, 5, 0.2, "naming", None, 188, 0.8028, 75), (1, 1, 0.2, "row", None, 107, 0.8006, 43), (1, 2, 0.2, "row", None, 128, 0.8034, 51),
    (1, 5, 0.2, "row", None, 156, 0.8029, 62), (1, 5, 0.2, "naming", None, 165, 0.8028, 66), (2, 2, 0.2, "naming", 0.0, 54, 0.8151, 0),
    (2, 2, 0.2, "naming", 0.05, 78, 0.8030, 3), (2, 2, 0.2, "naming", 0.1, 105, 0.8014, 10), (2, 2, 0.2, "naming", 0.2, 141, 0.8030, 28),
)


def _sized(pairs: int, per_candidate: int, several: int, change: float, by: str, ceiling: float | None = None) -> Any:
    return _limits.size_check(pairs, rows_per_candidate=per_candidate, candidates=several, accepted_change=change, level=Q,
                              power=POWER, by=by, ceiling=ceiling)


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}-rows-{s[1]}-candidates-{s[2]}-{s[3]}-ceiling-{s[4]}")
def test_the_smallest_passing_number_of_pairs_passes_and_one_fewer_fails(size: tuple[Any, ...]) -> None:
    """One printed design: the printed number of pairs passes, with the printed lowest power at the
    printed share; one pair fewer fails. With one candidate the two limits are one check."""
    per_candidate, several, change, by, ceiling, pairs, lowest, events = size
    found = _sized(pairs, per_candidate, several, change, by, ceiling)
    assert found.passes is True and found.lowest_power >= POWER
    assert (round(found.lowest_power, 4), found.at_events) == (lowest, events)
    fewer = _sized(pairs - 1, per_candidate, several, change, by, ceiling)
    assert fewer.passes is False and fewer.lowest_power < POWER
    if several == 1:
        other = _sized(pairs, per_candidate, several, change, "row" if by == "naming" else "naming", ceiling)
        assert other == found


@pytest.mark.parametrize(("per_candidate", "fails", "passes"), [(2, (157, 166), (167, 185)), (1, (134, 143), (144, 160))])
def test_every_number_of_pairs_below_the_planned_size_fails_and_every_one_above_passes(
    per_candidate: int, fails: tuple[int, int], passes: tuple[int, int]
) -> None:
    """Two candidates, by the naming limit, an accepted change of 0.20: with two rows a candidate
    every number of pairs from 157 to 166 fails and every one from 167 to 185 passes; with one row
    134 to 143 fail and 144 to 160 pass. At 166 the lowest power is 0.7966, at 66/166."""
    for pairs in range(fails[0], fails[1] + 1):
        assert _sized(pairs, per_candidate, 2, 0.2, "naming").passes is False, pairs
    for pairs in range(passes[0], passes[1] + 1):
        assert _sized(pairs, per_candidate, 2, 0.2, "naming").passes is True, pairs
    if per_candidate == 2:
        just_under = _sized(166, 2, 2, 0.2, "naming")
        assert (round(just_under.lowest_power, 4), just_under.at_events) == (0.7966, 66)


def test_the_size_check_reads_every_share_with_room_and_a_tie_goes_to_the_lower_share() -> None:
    """The lowest power is the lowest over every achievable share ``k / n`` with room for the rise
    (or at most the ceiling), each computed at exactly the accepted change. At 22 pairs, one
    candidate of two rows and a change of 0.50, the shares 5/22 and 6/22 have the same power and the
    check reports 5. ``by`` is ``naming`` or ``row``; the check answers about one number of pairs
    and returns no number of pairs."""
    found = _sized(22, 2, 1, 0.5, "naming")
    at = np.array([0.5])
    powers = [float(_limits.naming_power(k / 22, 22, Q / 2, None, at, True)[0]) for k in range(12)]
    assert powers[5] == pytest.approx(powers[6], abs=1e-12) and found.at_events == 5
    assert found.lowest_power == pytest.approx(min(powers), abs=1e-12) and round(found.lowest_power, 4) == 0.8073
    naming = _sized(40, 2, 2, 0.2, "naming")
    by_hand = [float(_limits.naming_power(k / 40, 40, Q / 4, Q / 2, np.array([0.2]), True)[0]) for k in range(33)]
    assert naming.at_events == int(np.argmin(by_hand)) and naming.lowest_power == pytest.approx(min(by_hand), abs=1e-12)
    capped = _sized(40, 2, 2, 0.2, "naming", 0.1)
    assert capped.at_events == int(np.argmin(by_hand[:5])) and capped.lowest_power == pytest.approx(min(by_hand[:5]), abs=1e-12)
    by_row = _sized(40, 2, 2, 0.2, "row")
    assert by_row.lowest_power >= naming.lowest_power
    with pytest.raises(ValueError):
        _sized(40, 2, 2, 0.2, "gate")
    assert set(vars(found)) == {"passes", "lowest_power", "at_events"} or [f for f in found.__dataclass_fields__] == ["passes", "lowest_power", "at_events"]
    parameters = inspect.signature(_limits.size_check).parameters
    assert list(parameters) == ["pairs", "rows_per_candidate", "candidates", "accepted_change", "level", "power", "by", "ceiling"]
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for name, p in parameters.items() if name != "pairs")
    assert [name for name, p in parameters.items() if p.default is not inspect.Parameter.empty] == ["ceiling"]


def test_a_size_of_nothing_is_refused_by_the_limits_and_the_size_check() -> None:
    """No pairs to plan, or an arm of nobody, has no share to work a limit from."""
    for pairs in (0, -1):
        with pytest.raises(ValueError, match="pairs"):
            _sized(pairs, 2, 2, 0.2, "naming")
    for n_a, n_b in ((0, 5), (5, 0), (0, 0)):
        with pytest.raises(ValueError, match="size"):
            _limits.fisher_limits(0, n_a, n_b, Q, POWER)


# ---------- numbers that cannot be ----------


@pytest.mark.parametrize("intervals", [True, False], ids=["with intervals", "without"])
@pytest.mark.parametrize(
    ("setting", "bad"),
    [(name, bad) for name in ("q", "power") for bad in (math.nan, 0.0, 1.0, -0.05, 1.5)]
    + [("accepted_change", bad) for bad in (math.nan, 0.0, -0.2, 1.5)],
)
def test_a_setting_outside_its_range_is_refused(setting: str, bad: float, intervals: bool) -> None:
    """The level and the power lie between 0 and 1, and the accepted change is above 0 and at most 1.
    An accepted change that is not a number was read as one every row could tell, so the word was
    ``no significant change`` where no size had been asked."""
    with pytest.raises(ValueError, match=setting):
        judged([row(5, 4, pairs=120, before=60)], intervals=intervals, **{setting: bad})
    assert judged([row(5, 4, pairs=120, before=60)], intervals=intervals, accepted_change=1.0).gate["word"] in NOTHING


#: Counts no two arms can give, over 24 pairs, 3 in the later arm only and 1 in all-before only, with
#: 4 events in all-before, unless said otherwise.
IMPOSSIBLE: dict[str, dict[str, Any]] = {
    "more pairs with the event in all-before only than all-before had events": {"n10": 9, "events_before": 2},
    "more pairs that differ than pairs": {"n01": 20, "n10": 20, "events_before": 20},
    "more pairs with the event in the later arm only than were left without it": {"n01": 10, "n10": 0, "events_before": 20},
    "more events in all-before than pairs": {"n01": 0, "n10": 0, "events_before": 30},
    "a count below 0": {"n01": -1},
    "pairs below 0": {"pairs": -3, "n01": 0, "n10": 0, "events_before": 0},
    "half a pair": {"n01": 2.5},
    "a count that is not a number": {"n01": math.nan},
    "pairs that are not a number": {"pairs": math.nan},
    "events without end": {"events_before": math.inf},
    "more naming pairs than pairs": {"naming_pairs": 30, "naming_events_before": 0},
    "more naming events than naming pairs": {"naming_pairs": 2, "naming_events_before": 3},
    "more naming events than events": {"naming_pairs": 20, "naming_events_before": 5},
    "a naming count that is not a number": {"naming_pairs": 20, "naming_events_before": math.nan},
}


@pytest.mark.parametrize("name", IMPOSSIBLE)
def test_counts_that_cannot_be_are_refused_and_the_row_is_named(name: str) -> None:
    """In the gate, and in a candidate's rows whether or not the gate moved and they are read."""
    fine = row(3, 1, before=4, at=5)
    bad = dataclasses.replace(fine, **IMPOSSIBLE[name])
    with pytest.raises(ValueError, match=bad.config_hash):
        judged([row(0, 0), bad])
    for moved in ((21, 0), (0, 0)):
        several = [Candidate(key="a", n_rows=1, rows=[bad]), candidate("b", (0, 0))]
        with pytest.raises(ValueError, match=bad.config_hash):
            judged(rows(moved), several)


@pytest.mark.parametrize("naming", [(20, 0), (4, 4), (23, 3), (24, 4), (0, 0), (21, 0), (24, 0)])
def test_every_naming_count_the_pairs_hold_is_answered(naming: tuple[int, int]) -> None:
    """Of 24 pairs, 4 had the event before: the pairs that ended in all three arms can have lost any of
    either kind. Where the arm with every change ran fewer steps, an event after its last step is none
    in the naming limit's count, so all 24 pairs can be there with no event."""
    pairs, events = naming
    held = dataclasses.replace(row(3, 1, before=4, at=5), naming_pairs=pairs, naming_events_before=events)
    judged(rows((21, 0)), [Candidate(key="a", n_rows=1, rows=[held]), candidate("b", (0, 0))])


@pytest.mark.parametrize("n_rows", [0, -1, 1.5, math.nan])
def test_a_candidate_of_no_rows_is_refused(n_rows: Any) -> None:
    """A tested change reaches at least one condition. With no row to read, every row it had could
    tell, and it read ``no significant change``."""
    for given_ in (Candidate(key="empty", n_rows=n_rows, rows=None), Candidate(key="empty", n_rows=n_rows, rows=[])):
        with pytest.raises(ValueError, match="empty"):
            judged(rows(*GATE), [given_, candidate("decoy", *DECOY)])


def test_counts_read_from_an_array_are_counts() -> None:
    """Whole numbers of numpy's own types, as a count over a column gives, decide what Python's do."""
    ours = [row(21, 0, before=0), row(3, 1, before=4, at=1)]
    fields = ("pairs", "n01", "n10", "events_before")
    theirs = [dataclasses.replace(r, **{name: np.int64(getattr(r, name)) for name in fields}) for r in ours]
    assert _words(judged(theirs)) == _words(judged(ours))


# ---------- no level, power or family held as a constant ----------


def test_the_limit_functions_take_a_stages_level_and_power() -> None:
    """A later stage's numbers go through the same functions: 167 pairs, all-before at 0.1, a
    family of two rows at a stage level of 0.01 (a row level of 0.005, no gate level). The rise
    limit is 0.1567 at a power of 0.80, 0.2009 at 0.96 and 0.2050 at ``1 - 0.2 / 6``."""
    for target, limit in ((0.80, 0.1567), (0.96, 0.2009), (1 - 0.2 / 6, 0.2050)):
        _is_the_limit(0.1, 167, 0.005, None, limit, target)
    _is_the_limit(0.1, 167, Q / 10, None, 0.1567)


@pytest.mark.parametrize(("q", "power"), [(0.01, POWER), (0.10, POWER), (Q, 0.90), (0.01, 0.90)])
def test_the_decision_at_another_level_and_power_agrees_with_the_functions_given_them(q: float, power: float) -> None:
    """``decide`` holds no level, power or family of its own: at a level of 0.01 or 0.10 and a
    power of 0.90 every row's p-values, Holm value, flag value, limits and interval are what the
    statistics functions give when called with those numbers and the family's size. The naming limit
    a row shows is never below the row's own, and is missing, with the row's note, where that is."""
    gate_rows = rows((12, 0), (2, 9), (1, 1), (0, 0), pairs=40, before=12)
    several = [candidate("a", (12, 0), (0, 0), (3, 1), (0, 0), pairs=40, before=12), candidate("b", (0, 0), (2, 9), (0, 0), (0, 0), pairs=40, before=12)]
    decision = decide(gate_rows, several, kinds=FAILURE, q=q, power=power, accepted_change=0.3)
    families = [(decision.gate["rows"], gate_rows, None)]
    if decision.gate["moved"]:
        families.append(([r for e in decision.candidates for r in e["rows"]], [r for c in several for r in (c.rows or ())], q / 4))
    assert decision.gate["moved"] is True
    for shown, counts, gate_level in families:
        size = len(counts)
        found = [stats.one_sided_p(r.n01, r.n10) for r in counts]
        rise, fall = stats.holm_directional(np.array([f[0] for f in found]), np.array([f[1] for f in found]), q)
        flags = stats.bh(np.array([min(1.0, 2 * min(f)) for f in found]), q)
        flagged = int(np.sum(flags < q))
        for i, (one, given_) in enumerate(zip(shown, counts, strict=True)):
            assert one["holm"] == bool(rise[i] < q or fall[i] < q)
            assert one["q"] == pytest.approx(flags[i], rel=1e-12) and one["flagged"] == bool(flags[i] < q)
            limits = _limits.paired_limits(given_.events_before, given_.pairs, q / size, power)
            assert (one["mde_rise"], one["mde_fall"]) == (limits.rise.value, limits.fall.value)
            assert one["ci_level"] == pytest.approx(1 - q * max(flagged, 1) / size)
            assert (one["ci_lo"], one["ci_hi"]) == pytest.approx(
                stats.interval_rd_paired(given_.n10, given_.n01, given_.pairs, alpha=q * max(flagged, 1) / size))
            if gate_level is not None:
                naming = _limits.naming_limits(given_.events_before, given_.pairs, q / size, gate_level, power)
                for way, named_, own in (("rise", naming.rise, limits.rise), ("fall", naming.fall, limits.fall)):
                    if own.value is None:
                        wanted = (None, own.note)
                    elif named_.value is None:
                        wanted = (None, named_.note)
                    else:
                        wanted = (max(named_.value, own.value), None)
                    assert (one[f"naming_{way}"], one[f"naming_{way}_note"]) == wanted
    parameters = inspect.signature(decide).parameters
    assert list(parameters) == ["gate_rows", "candidates", "kinds", "q", "power", "accepted_change", "intervals"]
    assert [name for name, p in parameters.items() if p.default is not inspect.Parameter.empty] == ["intervals"]
    assert parameters["intervals"].default is True
    assert all(parameters[name].kind is inspect.Parameter.KEYWORD_ONLY for name in ("kinds", "q", "power", "accepted_change", "intervals"))
