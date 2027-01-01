"""One p for the verdict and the fragility, and one rule for a p that equals its level.

Fisher's p was worked out twice, by scipy for the word and from logarithms for the fragility and the
limits, and each was compared with the level to the last digit of a float. Of the 28 tables of up to
40 episodes a run whose p is exactly 1/20, four read ``worse`` or ``safer`` and 24 ``too small to
tell``, and the flips the fragility named did not always change the word.

The reference here is whole-number arithmetic (``math.comb``), not another float.
"""

from __future__ import annotations

import ast
import math
import random
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from poisson_prove import _limits, _verdict, stats
from poisson_prove.diff import multi_diff

SOURCE = Path(__file__).resolve().parent.parent / "src" / "poisson_prove"
LEVEL = Fraction(1, 20)


def exact(e_a: int, n_a: int, e_b: int, n_b: int) -> Fraction:
    """Fisher's two-sided p as a fraction: the tables no likelier than this one."""
    events = e_a + e_b
    fewest = max(0, events - n_a)
    ways = [math.comb(n_a, events - fewest) * math.comb(n_b, fewest)]
    for b in range(fewest, min(events, n_b)):
        ways.append(ways[-1] * (n_b - b) * (events - b) // ((b + 1) * (n_a - events + b + 1)))
    mine = ways[e_b - fewest]
    return Fraction(sum(w for w in ways if w <= mine), sum(ways))


#: Every table of up to 40 episodes a run whose p is exactly 1/20, as events and episodes, A then B.
AT_THE_LEVEL = [
    (0, 1, 19, 19), (1, 1, 0, 19), (0, 1, 38, 39), (1, 1, 1, 39), (0, 2, 12, 14), (2, 2, 2, 14), (0, 2, 19, 23),
    (2, 2, 4, 23), (1, 2, 0, 38), (1, 2, 38, 38), (2, 4, 0, 12), (2, 4, 12, 12), (2, 6, 0, 19), (4, 6, 19, 19),
    (0, 12, 2, 4), (12, 12, 2, 4), (2, 14, 2, 2), (12, 14, 0, 2), (0, 19, 1, 1), (19, 19, 0, 1), (0, 19, 2, 6),
    (19, 19, 4, 6), (4, 23, 2, 2), (19, 23, 0, 2), (0, 38, 1, 2), (38, 38, 1, 2), (1, 39, 1, 1), (38, 39, 0, 1),
]  # fmt: skip


def arm(n: int, events: int) -> pd.DataFrame:
    return pd.DataFrame([
        {"config_hash": "only", "config": {"case": "one"}, "replicate_index": i, "seed": i, "t": 1.0, "horizon": 3.0,
         "outcome": "fail" if i < events else "pass"}
        for i in range(n)
    ])


def compared(a: pd.DataFrame, b: pd.DataFrame) -> Any:
    return multi_diff(a, b, events=["fail"], kinds={"fail": "failure"})


def test_the_tables_above_are_all_of_them() -> None:
    found = []
    for n_a in range(1, 41):
        for n_b in range(1, 41):
            table = _limits._fisher_table(n_a, n_b)
            near = np.argwhere(np.abs(table - 0.05) < 1e-6).tolist()
            found += [(e_a, n_a, e_b, n_b) for e_a, e_b in near if exact(e_a, n_a, e_b, n_b) == LEVEL]
    assert sorted(found) == sorted(AT_THE_LEVEL)


@pytest.mark.parametrize("table", AT_THE_LEVEL, ids=str)
def test_a_p_that_equals_the_level_is_not_below_it(table: tuple[int, int, int, int]) -> None:
    e_a, n_a, e_b, n_b = table
    multi = compared(arm(n_a, e_a), arm(n_b, e_b))
    assert multi.comparison_verdict() == "too small to tell"
    row = multi.by_event["fail"].cells.iloc[0]
    assert (row["direction"], row["holm"], row["holm_one_sided"]) == ("unchanged", False, False)


@pytest.mark.parametrize("table", [*AT_THE_LEVEL, (2, 2, 5, 23), (2, 2, 3, 23)], ids=str)
def test_the_flips_the_fragility_names_change_the_word_and_no_fewer_do(table: tuple[int, int, int, int]) -> None:
    e_a, n_a, e_b, n_b = table
    arms = {"a": arm(n_a, e_a), "b": arm(n_b, e_b)}
    multi = compared(arms["a"], arms["b"])
    word = multi.comparison_verdict()

    def word_at(x_a: int, x_b: int) -> str:
        return str(compared(arm(n_a, x_a), arm(n_b, x_b)).comparison_verdict())

    if multi.fragility is None:
        assert all(word_at(x_a, x_b) == word for x_a in range(n_a + 1) for x_b in range(n_b + 1))
        return
    for flip in multi.fragility_flips:
        frame = arms[flip["run"]]
        frame.loc[frame["replicate_index"] == flip["replicate_index"], "outcome"] = "fail" if flip["to"] == "event" else "pass"
    assert compared(arms["a"], arms["b"]).comparison_verdict() != word, multi.fragility_flips
    if multi.fragility <= 2:
        nearer = [(x_a, x_b) for x_a in range(n_a + 1) for x_b in range(n_b + 1)
                  if abs(x_a - e_a) + abs(x_b - e_b) < multi.fragility]
        assert {word_at(*x) for x in nearer} == {word}


def test_a_p_truly_below_the_level_by_a_hair_is_below_it() -> None:
    """13 of 1,936 against 20 of 1,435: p is under 0.05 by 1.8e-11. A wide margin would lose it."""
    p = exact(13, 1936, 20, 1435)
    assert 0 < LEVEL - p < Fraction(1, 10**10)
    multi = compared(arm(1936, 13), arm(1435, 20))
    assert multi.by_event["fail"].cells.iloc[0]["holm"] and multi.comparison_verdict() == "worse"


def _counted(tables: list[tuple[int, int, int, int]], q: Fraction) -> list[str | None]:
    """The way each table counts by Holm's step-down over both directions, in fractions."""
    sides: list[tuple[Fraction, int, str]] = []
    for at, (e_a, n_a, e_b, n_b) in enumerate(tables):
        half, moved = exact(e_a, n_a, e_b, n_b) / 2, e_b * n_a - e_a * n_b
        sides += [(half if moved > 0 else 1 - half, at, "higher"), (half if moved < 0 else 1 - half, at, "lower")]
    ways: list[str | None] = [None] * len(tables)
    for passed, (p, at, way) in enumerate(sorted(sides, key=lambda side: side[0])):
        if (len(sides) - passed) * p >= q:
            break
        ways[at] = ways[at] or way
    return ways


def test_several_conditions_count_as_they_do_in_fractions() -> None:
    """Small tables meet the levels of the step-down's later places as often as its first. Before
    rounding was allowed for, some tables here counted on a p that equals the level it is read at."""
    rng = random.Random(11)
    ties = 0
    for _ in range(3000):
        size = rng.choice([4, 7, 14])
        tables = []
        for _ in range(rng.randint(2, 4)):
            n_a, n_b = rng.randint(1, size), rng.randint(1, size)
            tables.append((rng.choice([0, n_a, rng.randint(0, n_a)]), n_a, rng.choice([0, n_b, rng.randint(0, n_b)]), n_b))
        q = Fraction(rng.choice([5, 10, 20, 30]), 100)
        sides = [_verdict.halved(_limits.fisher_p(*t), t[2] * t[1] - t[0] * t[3]) for t in tables]
        assert _verdict.both_ways(sides, float(q))[1] == _counted(tables, q), (q, tables)
        ties += any(left * exact(*t) / 2 == q for t in tables for left in range(1, 2 * len(tables) + 1))
    assert ties > 100


def test_fishers_p_is_the_exact_one_at_every_size() -> None:
    rng = random.Random(7)
    for size in (5, 60, 700, 5000):
        for _ in range(10):
            n_a, n_b = rng.randint(1, size), rng.randint(1, size)
            share = rng.random()
            e_a = round(n_a * share)
            e_b = min(n_b, max(0, round(n_b * share + rng.gauss(0, 2) * math.sqrt(n_b * share * (1 - share)))))
            truth = exact(e_a, n_a, e_b, n_b)
            fewest, row = _limits._fisher_row(n_a, n_b, e_a + e_b)
            for got in (_limits.fisher_p(e_a, n_a, e_b, n_b), float(row[e_b - fewest])):
                assert abs(Fraction(got) - truth) <= truth / 10**13, (e_a, n_a, e_b, n_b)


def test_the_table_the_search_reads_holds_the_verdicts_p_far_inside_the_margin() -> None:
    from poisson_prove import _level

    for n_a, n_b in ((1, 1), (2, 23), (17, 9), (30, 30), (90, 90)):
        table = _limits._fisher_table(n_a, n_b)
        mine = np.array([[_limits.fisher_p(e_a, n_a, e_b, n_b) for e_b in range(n_b + 1)] for e_a in range(n_a + 1)])
        assert np.all(np.abs(table - mine) <= mine * _level.ROUNDING / 20)
        assert _limits.fisher_p_min(n_a, n_b) == pytest.approx(mine.min(), rel=1e-13, abs=0)


@pytest.mark.parametrize("n", [19, 1999, 4999])
def test_the_smallest_p_of_one_episode_against_many_is_exact_to_far_inside_the_margin(n: int) -> None:
    """1 in 2,000 worked out from logarithms was off by twice the margin."""
    truth = Fraction(1, n + 1)
    for found in (_limits.fisher_p_min(1, n), _limits.fisher_p_min(n, 1)):
        assert abs(Fraction(found) - truth) <= truth / 10**14


def test_the_verdict_and_the_fragility_read_one_p() -> None:
    from poisson_prove.diff import _fisher

    for e_a, n_a, e_b, n_b in AT_THE_LEVEL:
        assert _fisher(e_a, n_a, e_b, n_b)[1] == _limits.fisher_p(e_a, n_a, e_b, n_b) == stats.fisher_test(e_a, n_a, e_b, n_b)[1]


def test_a_smallest_p_at_the_level_cannot_be_flagged() -> None:
    """1 against 19 can give no p below 1/20: no change could be told, and the limits say so."""
    assert exact(1, 1, 0, 19) == LEVEL
    limits = _limits.fisher_limits(0, 1, 19, 0.05, 0.8)
    assert limits.rise.note == _limits.CANNOT_BE_FLAGGED
    assert not _limits._fisher_region(1, 19, 0.05, True).any()


@pytest.mark.parametrize("off", [0.0, 1e-16, -1e-16, 4e-15, -4e-15, 1e-13, -1e-13])
def test_a_value_at_the_level_but_for_rounding_reads_alike_everywhere(off: float) -> None:
    from poisson_prove import _level

    value, q = 0.05 * (1 + off), 0.05
    assert not _level.below(value, q)
    assert _verdict.both_ways([(value / 2, 1 - value / 2)], q)[1] == [None]
    assert _verdict._meets(value, 1.0, q, None) and not _verdict._meets(value, 1.0, q, "higher")
    reach = _verdict._Reach(*(np.array([value]) for _ in range(3)))
    assert reach.costs(np.array([q]), None).tolist() == [0]
    assert reach.costs(np.array([q]), "higher").tolist() == [_verdict._OUT_OF_REACH]
    assert _limits.together_needed([value], q, 1) is None
    assert _level.below(q * (1 - 1e-11), q)


def test_no_module_compares_a_p_with_a_level_itself() -> None:
    """Read from the source: ``<`` or ``>=`` between something and a level is ``_level``'s alone.
    A level's own range (``0 < q < 1``) and an interval's ends are not such a comparison."""
    levels = {"q", "level", "level_row", "level_gate", "target", "targets"}
    bad = []
    for path in sorted(SOURCE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Compare) and len(node.ops) == 1):
                continue
            if not isinstance(node.ops[0], (ast.Lt, ast.GtE, ast.LtE, ast.Gt)):
                continue
            right = node.comparators[0]
            while isinstance(right, ast.BinOp):
                right = right.left
            name = right.id if isinstance(right, ast.Name) else right.attr if isinstance(right, ast.Attribute) else ""
            # In ``_limits`` a target is the power a limit is read at.
            if name in levels - ({"target"} if path.name == "_limits.py" else set()) and path.name != "_level.py":
                bad.append(f"{path.name}:{node.lineno}: {ast.unparse(node)}")
    assert bad == []
