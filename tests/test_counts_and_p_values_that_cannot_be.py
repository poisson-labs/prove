"""Counts and p-values are read as they were given, before anything turns them into a float.

``attribution.decide`` took NumPy's unsigned counts and worked out a fall of 8 in 20 as a rise of
214748364.4. ``Decimal("1.99999999999999999")`` was taken as a count, 2 as a float, and a complex
number or a value just above 1 as a p-value.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from typing import Any

import numpy as np
import pytest

from poisson_prove import stats
from poisson_prove.attribution import Candidate, Counts, decide, stage_inputs

SETTINGS: dict[str, Any] = {"kinds": {"fail": "failure"}, "q": 0.05, "power": 0.8, "accepted_change": 0.2}


def _row(kind: Callable[[int], Any], **given: int) -> Counts:
    counts = {"pairs": 20, "events_before": 10, "n01": 0, "n10": 8, **given}
    return Counts(event="fail", config_hash="c", config={}, scenario="s", **{k: kind(v) for k, v in counts.items()})


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("kind", [np.uint8, np.uint16, np.uint32, np.uint64, np.int16, np.float64, Decimal, Fraction])
def test_a_decision_is_the_same_whatever_type_its_counts_have(kind: Callable[[int], Any]) -> None:
    def decided(kind: Callable[[int], Any]) -> Any:
        rows = [_row(kind), _row(kind, pairs=200, events_before=150, n01=3, n10=90)]
        named = [_row(kind, naming_pairs=20, naming_events_before=10), _row(kind, n01=9, n10=1)]
        return decide(rows, [Candidate(key="x", n_rows=kind(2), rows=named), Candidate(key="y", n_rows=kind(200), rows=None)],
                      **SETTINGS)

    plain, mine = decided(int), decided(kind)
    assert mine == plain
    assert mine.gate["rows"][0]["delta"] == -0.4 and mine.M == 202
    assert type(mine.gate["rows"][0]["pairs"]) is int


@pytest.mark.parametrize("wrong", [Decimal("7.99999999999999999"), Fraction(17, 2), complex(8, 0), float("nan"), -1])
def test_a_decision_refuses_a_count_that_is_not_one(wrong: Any) -> None:
    row = Counts(event="fail", config_hash="c", config={}, scenario="s", pairs=20, events_before=10, n01=0, n10=wrong)
    with pytest.raises(ValueError, match="not a whole number of 0 or more"):
        decide([row], [], **SETTINGS)
    with pytest.raises(ValueError, match="at least one row"):
        decide([_row(int)], [Candidate(key="x", n_rows=wrong, rows=None)], **SETTINGS)


def test_a_plan_of_nearly_two_attempts_is_refused() -> None:
    budget = {"stages": 1, "q": 0.05, "power": 0.8, "attempts_planned": Decimal("1.99999999999999999")}
    with pytest.raises(ValueError, match="whole number of one or more"):
        stage_inputs(budget, 0)
    assert stage_inputs({**budget, "attempts_planned": 2}, 0) == (0.025, 0.8)


NOT_COUNTS = [Decimal("1.99999999999999999"), Fraction(2 * 10**20 - 1, 10**20), complex(2, 0), np.complex128(2),
              Decimal("NaN"), Decimal("Infinity"), float("inf"), 1.5]  # fmt: skip


@pytest.mark.parametrize("wrong", NOT_COUNTS, ids=repr)
@pytest.mark.parametrize("call", [
    lambda x: stats.mcnemar_test(x, 2), lambda x: stats.one_sided_p(2, x), lambda x: stats.fisher_test(1, 4, x, 5),
    lambda x: stats.wilson(x, 5), lambda x: stats.share(x, 5), lambda x: stats.interval_rd(1, 5, x, 5, alpha=0.05),
    lambda x: stats.interval_rd_paired(1, x, 9, alpha=0.05), lambda x: stats.mde_two_proportion(0.5, x, 9),
], ids=["mcnemar_test", "one_sided_p", "fisher_test", "wilson", "share", "interval_rd", "interval_rd_paired", "mde"])
def test_a_count_that_is_not_whole_as_given_is_refused(call: Callable[[Any], Any], wrong: Any) -> None:
    with pytest.raises(ValueError, match="whole number"):
        call(wrong)


@pytest.mark.parametrize("two", [2, 2.0, np.uint8(2), np.float32(2), Decimal("2.0"), Fraction(4, 2)], ids=repr)
def test_a_whole_number_of_any_type_is_a_count(two: Any) -> None:
    assert stats.mcnemar_test(two, 9) == stats.mcnemar_test(2, 9)
    assert stats.fisher_test(two, 9, 5, 9) == stats.fisher_test(2, 9, 5, 9)


NOT_P_VALUES = [complex(0.5, 0), np.complex128(0.5), Decimal("1.00000000000000000001"), Decimal("-1e-400"),
                Fraction(10**20 + 1, 10**20), Decimal("NaN"), None, float("nan"), 1.0000000000000002, -5e-324]  # fmt: skip


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("wrong", NOT_P_VALUES, ids=repr)
@pytest.mark.parametrize("call", [
    stats.bh, stats.holm, lambda p: stats.holm_directional(p, [0.5, 0.5]), lambda p: stats.holm_directional([0.5, 0.5], p),
], ids=["bh", "holm", "rise", "fall"])
def test_a_p_value_out_of_range_as_given_is_refused(call: Callable[[Any], Any], wrong: Any) -> None:
    for given in ([0.01, wrong], np.array([0.01, wrong], dtype=object)):
        with pytest.raises(ValueError, match="from 0 to 1"):
            call(given)


@pytest.mark.parametrize("call", [
    stats.bh, stats.holm, lambda p: stats.holm_directional(p, []), lambda p: stats.holm_directional([], p),
], ids=["bh", "holm", "rise", "fall"])
def test_an_empty_array_of_complex_numbers_is_refused_as_a_full_one_is(call: Callable[[Any], Any]) -> None:
    with pytest.raises(ValueError, match="from 0 to 1, got an empty array of complex numbers"):
        call(np.array([], dtype=complex))


def test_p_values_of_any_type_are_adjusted_as_floats() -> None:
    plain = [0.0, 0.25, 0.5, 1.0]
    for given in ([Decimal(str(p)) for p in plain], [Fraction(p) for p in plain], np.array(plain, dtype=np.float32), [0, 0.25, 0.5, 1]):
        for call in (stats.bh, stats.holm):
            got = call(given)  # type: ignore[arg-type]
            assert got.dtype == np.float64 and got.tolist() == call(np.array(plain)).tolist()
    assert stats.bh(np.array([])).size == 0
