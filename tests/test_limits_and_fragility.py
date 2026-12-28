"""Three numbers a comparison prints beside its word, each held to a count or a formula written here:
which events move together, the limit of a group that starts at 100%, and the fewest outcomes that
would change the word (the math suite).

- **Which events move together** (``mde_moves_with``). Two events' rows have one p-value when every
  episode the test reads ended in one of the two. With three compared events and a condition whose
  episodes all ended one way, no row is known to move with another.
- **A group's limit** (``group_limit``) is for a rise. A group with no rise to catch is judged by its
  fall, and every limit a rise gives stays what it was.
- **The fragility** is the fewest flips there are, found here by an exhaustive search over every
  table a condition's flips can reach, and the flips it names change the word.
"""

from __future__ import annotations

import itertools
import math
import warnings
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sps

from poisson_prove import tree
from poisson_prove._limits import group_limit
from poisson_prove.diff import MultiDiffResult, multi_diff
from poisson_prove.store import RunManifest

pytestmark = pytest.mark.math

Q = 0.05
POWER = 0.8
FAILURE = {"fail": "failure"}
OTHER = "flipped"  # an outcome outside the compared events


# ---------- building two runs ----------


def frame(cells: Mapping[str, Sequence[str]], configs: Mapping[str, Mapping[str, Any]] | None = None) -> pd.DataFrame:
    """One run: each condition's outcomes, replicate k the k-th of them, every episode at time 1."""
    return pd.DataFrame(
        [
            {"config_hash": name, "config": dict(configs[name]) if configs else {"c": name}, "replicate_index": k, "seed": k,
             "outcome": outcome, "t": 1.0, "horizon": 10.0}
            for name, outcomes in cells.items()
            for k, outcome in enumerate(outcomes)
        ]
    )


def manifest(run: str, axes: Sequence[str] = ("c",)) -> RunManifest:
    return RunManifest(run_id=run, target_id="agent", t_unit="steps", run_salt="salt", axis_types=dict.fromkeys(axes, "categorical"),
                       backend="local", environment={})


def compare(a: Mapping[str, Sequence[str]] | pd.DataFrame, b: Mapping[str, Sequence[str]] | pd.DataFrame, method: str = "fisher_bh",
            events: Sequence[str] = ("fail",), kinds: Mapping[str, str] | None = FAILURE) -> MultiDiffResult:
    fa, fb = (x if isinstance(x, pd.DataFrame) else frame(x) for x in (a, b))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return multi_diff(fa, fb, events=list(events), method=method, manifest_a=manifest("A"), manifest_b=manifest("B"), kinds=kinds)


def rows_of(result: MultiDiffResult) -> dict[tuple[str, str], dict[str, Any]]:
    return {(str(r["config_hash"]), event): r for event in result.events for r in result.by_event[event].records()}


# ---------- which events move together ----------


THREE = ("completed", "timeout", "violated")
THREE_KINDS = {"completed": "success", "timeout": "failure", "violated": "failure"}
MIXED = ["completed"] * 30 + ["timeout"] * 20 + ["violated"] * 10


@pytest.mark.parametrize("method", ["fisher_bh", "mcnemar_bh"])
def test_with_three_events_a_condition_that_ended_one_way_moves_with_none(method: str) -> None:
    """Sixty of sixty completed in both runs. A change could go to timeout or to violated, so no row
    is known to move with another, and each limit is read at the verdict's level: 5% over 6 rows."""
    cells = {"clean": ["completed"] * 60, "mixed": MIXED}
    rows = rows_of(compare(cells, cells, method, THREE, THREE_KINDS))
    assert len(rows) == 6
    for event in THREE:
        row = rows["clean", event]
        assert row["mde_moves_with"] is None, event
        assert row["mde_level"] == pytest.approx(Q / 6, abs=1e-15)
        assert (row["mde_rise"], row["mde_fall"]) == (row["mde_rise_verdict"], row["mde_fall_verdict"])
        assert (row["mde_rise_note"], row["mde_fall_note"]) == ((None, "no room") if event != "completed" else ("no room", None))


@pytest.mark.parametrize("method", ["fisher_bh", "mcnemar_bh"])
def test_with_three_events_the_two_a_condition_ended_in_still_move_together(method: str) -> None:
    """Every episode completed or timed out: those two rows have one p-value, violated has its own."""
    a, b = ["completed"] * 40 + ["timeout"] * 20, ["completed"] * 25 + ["timeout"] * 35
    rows = rows_of(compare({"c": a, "d": MIXED}, {"c": b, "d": MIXED}, method, THREE, THREE_KINDS))
    assert [rows["c", event]["mde_moves_with"] for event in THREE] == ["timeout", "completed", None]
    assert rows["c", "completed"]["p"] == pytest.approx(rows["c", "timeout"]["p"], rel=1e-12)
    assert [rows["c", event]["mde_level"] for event in THREE] == pytest.approx([2 * Q / 6, 2 * Q / 6, Q / 6], abs=1e-15)
    assert [rows["d", event]["mde_moves_with"] for event in THREE] == [None, None, None]


def test_with_two_events_a_condition_that_ended_one_way_moves_with_the_other() -> None:
    """Two compared events leave one place for a change to go."""
    cells = {"c": ["completed"] * 60}
    rows = rows_of(compare(cells, cells, events=("completed", "timeout"), kinds=THREE_KINDS))
    assert (rows["c", "completed"]["mde_moves_with"], rows["c", "timeout"]["mde_moves_with"]) == ("timeout", "completed")


@pytest.mark.parametrize("method", ["fisher_bh", "mcnemar_bh"])
def test_rows_that_move_together_name_each_other_and_have_one_p_value(method: str) -> None:
    """Over designs of three events: the row named by ``mde_moves_with`` names it back, and the two
    p-values are the same number, to the last digits a sum rounds."""
    rng = np.random.default_rng(4)
    paired = 0
    for _ in range(40):
        a, b = {}, {}
        for i in range(3):
            of = [THREE[:1], THREE[:2], THREE[1:], THREE][int(rng.integers(4))]
            a[f"c{i}"], b[f"c{i}"] = ([str(x) for x in rng.choice(of, size=12)] for _ in "ab")
        if len({o for cells in (a, b) for outcomes in cells.values() for o in outcomes}) < 3:
            continue
        rows = rows_of(compare(a, b, method, THREE, THREE_KINDS))
        for (name, event), row in rows.items():
            other = row["mde_moves_with"]
            if other is not None:
                paired += 1
                assert rows[name, other]["mde_moves_with"] == event, (a[name], b[name])
                assert rows[name, other]["p"] == pytest.approx(row["p"], rel=1e-12), (a[name], b[name])
    assert paired >= 20


def test_under_the_paired_test_the_pairs_say_which_events_move_together() -> None:
    """Sixty pairs that all completed or timed out, and one episode of A, outside them, that ended
    another way. The paired test never reads that episode, so the two rows still move together and
    their limit is the one without it. Fisher's test reads it, and so does the paired test when B
    has that replicate too: then they do not."""
    base = ["completed"] * 30 + ["timeout"] * 30
    events = ("completed", "timeout")

    def moves(a: list[str], b: list[str], method: str) -> tuple[Any, float]:
        row = rows_of(compare({"c": a}, {"c": b}, method, events, THREE_KINDS))["c", "completed"]
        return row["mde_moves_with"], row["mde_rise"]

    whole = moves(base, base, "mcnemar_bh")
    assert whole[0] == "timeout"
    assert moves([*base, "other"], base, "mcnemar_bh") == whole
    assert moves(base, [*base, "other"], "mcnemar_bh") == whole
    assert moves([*base, "other"], base, "fisher_bh")[0] is None
    assert moves([*base, "other"], [*base, "timeout"], "mcnemar_bh")[0] is None


@pytest.mark.parametrize("ending", ["completed", "other"])
def test_a_condition_with_no_matched_pair_moves_with_none(ending: str) -> None:
    """Two compared events, and a condition whose runs share no replicate: the paired test read
    nothing there, so no row moves with another and the level is the verdict's, 5% over 4 rows,
    however its episodes ended. The condition beside it, with its pairs, keeps its partner."""
    base = ["completed"] * 30 + ["timeout"] * 30
    a, b = (frame({"c": base, "d": [ending] * 4}) for _ in "ab")
    a = a[(a["config_hash"] == "c") | (a["replicate_index"] < 2)]
    b = b[(b["config_hash"] == "c") | (b["replicate_index"] >= 2)]
    rows = rows_of(compare(a.reset_index(drop=True), b.reset_index(drop=True), "mcnemar_bh", ("completed", "timeout"), THREE_KINDS))
    assert len(rows) == 4
    for event, other in (("completed", "timeout"), ("timeout", "completed")):
        assert (rows["d", event]["pairs"], rows["d", event]["mde_moves_with"]) == (0, None)
        assert rows["d", event]["mde_level"] == pytest.approx(Q / 4, abs=1e-15)
        assert rows["c", event]["mde_moves_with"] == other
        assert rows["c", event]["mde_level"] == pytest.approx(2 * Q / 4, abs=1e-15)


# ---------- a group that starts at 100% ----------


def caught(share: Sequence[float], n: int, members: Sequence[int], change: float, *, groups: int, events: int) -> float:
    """The chance the tree flags a group whose conditions all rise by ``change`` (by their room, when
    that is less), by the normal approximation the limit is defined on: the group's mean change
    two-sided at q / G, times the mean over every condition two-sided at q / 2K."""
    moved = [min(change, 1.0 - p) if i in members else 0.0 for i, p in enumerate(share)]
    spread = [p * (1 - p) / n + (p + d) * (1 - p - d) / n for p, d in zip(share, moved, strict=True)]
    chance = 1.0
    for mean, variance, level in (
        (sum(moved) / len(members), sum(spread[i] for i in members) / len(members) ** 2, Q / groups),
        (sum(moved) / len(share), sum(spread) / len(share) ** 2, Q / (2 * events)),
    ):
        # Below zero only by rounding: a share of exactly 0 or 1 has no spread.
        chance *= sps.norm.cdf(mean / math.sqrt(variance) - sps.norm.isf(level / 2)) if variance > 1e-15 else float(mean > 0)
    return float(chance)


def smallest_rise(share: Sequence[float], n: int, members: Sequence[int], *, groups: int, events: int) -> float | None:
    """The smallest change on Prove's grid (steps of 0.0001) from which every larger one within the
    room is caught 4 times in 5, every step tried; None when there is none."""
    steps = math.floor(max(1.0 - share[i] for i in members) / 1e-4 + 1e-9)
    reached = [caught(share, n, members, k * 1e-4, groups=groups, events=events) >= POWER for k in range(1, steps + 1)]
    if not reached or not reached[-1]:
        return None
    return (max((k for k, ok in enumerate(reached, start=1) if not ok), default=0) + 1) * 1e-4


def limit_of(share: Sequence[float], n: int, members: Sequence[int], *, groups: int, events: int = 1) -> float:
    sizes = np.full(len(share), float(n))
    return group_limit(sizes, sizes, np.array(share, dtype=float), np.array(members, dtype=np.int64), alpha=Q / groups, groups=groups,
                       events=events, power=POWER)


@pytest.mark.parametrize("start", [1.0, 0.98, 0.95, 0.9])
def test_a_group_at_or_near_100_percent_is_judged_by_its_fall(start: float) -> None:
    """Four groups of five conditions, 50 a side. Within the few points of room there is no rise to
    catch, and a fall is caught: the limit is the smallest rise of the event not happening."""
    share, members = [start] * 20, range(5)
    assert smallest_rise(share, 50, members, groups=4, events=1) is None
    want = smallest_rise([1.0 - p for p in share], 50, members, groups=4, events=1)
    got = limit_of(share, 50, members, groups=4)
    assert want is not None and 0.0 < got < 0.2
    assert got == pytest.approx(want, abs=1e-9)
    assert got == pytest.approx(limit_of([1.0 - p for p in share], 50, members, groups=4), abs=1e-9)


@pytest.mark.parametrize(
    "share", [[0.0] * 6, [0.3] * 6, [0.5] * 6, [0.7] * 6, [0.9] * 6, [0.05, 0.5, 0.9, 0.3, 0.3, 0.3], [1.0, 1.0, 0.4, 0.3, 0.3, 0.3]],
    ids=["0", "30", "50", "70", "90", "mixed", "one-with-room"],
)
def test_a_group_with_a_rise_to_catch_keeps_the_limit_of_its_rise(share: list[float]) -> None:
    """Two groups of three conditions, 200 a side: where a rise has a limit it is the one given,
    whatever the fall's is."""
    want = smallest_rise(share, 200, range(3), groups=2, events=2)
    assert want is not None
    assert limit_of(share, 200, range(3), groups=2, events=2) == pytest.approx(want, abs=1e-9)


def test_a_group_with_nothing_to_catch_either_way_has_a_limit_of_one() -> None:
    """Three episodes a side: from a start in the middle no change of any size is caught, up or down."""
    for start in (0.4, 0.5, 0.6):
        share = [start] * 6
        assert smallest_rise(share, 3, range(3), groups=2, events=1) is None
        assert smallest_rise([1.0 - p for p in share], 3, range(3), groups=2, events=1) is None
        assert limit_of(share, 3, range(3), groups=2) == 1.0, start


@pytest.mark.parametrize("failed_before", [0, 4], ids=["at-100", "near-100"])
def test_a_success_compared_beside_a_failure_does_not_undo_a_grouping(failed_before: int) -> None:
    """Four groups of five conditions, 200 episodes each. Before, every episode ended ok, or 98% did;
    after, 60 more failed in each condition of one group. The groups form for ``fail`` alone. With
    ``ok``, which can only fall, compared beside it they form too, at a limit no smaller, and the
    group that moved is flagged."""
    names = [(g, c) for g in range(4) for c in range(5)]
    configs = {f"g{g}c{c}": {"grp": f"g{g}", "cell": f"c{c}"} for g, c in names}

    def run(moved: int) -> pd.DataFrame:
        failed = {f"g{g}c{c}": failed_before + (moved if g == 0 else 0) for g, c in names}
        return frame({name: ["fail"] * k + ["ok"] * (200 - k) for name, k in failed.items()}, configs)

    before, after = run(0), run(60)
    found = {}
    for events in (("fail",), ("fail", "ok")):
        multi = compare(before, after, events=events, kinds={"fail": "failure", "ok": "success"})
        ma, mb = manifest("A", ("grp", "cell")), manifest("B", ("grp", "cell"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            found[events] = tree.tree(before, after, multi, manifest_a=ma, manifest_b=mb, by="grp", n_permutations=499, seed=3)
    alone, both = found[("fail",)], found[("fail", "ok")]
    for result in (alone, both):
        assert result.grouping.key == "grp" and result.grouping.refused == ()
        assert result.grouping.n_resolvable_groups == 4
        assert [g.label for g in result.fault_lines.groups if g.rejects] == ["g0"]
    for one, two in zip(alone.grouping.group_mde, both.grouping.group_mde, strict=True):
        assert one <= two < 0.2


# ---------- the fewest outcomes that would change the word ----------


State = tuple[float, int]  # a table's two-sided p, and the way it moved: 1 a rise, -1 a fall, 0 neither


def fisher_state(failed_a: int, n_a: int, failed_b: int, n_b: int) -> State:
    p = float(sps.fisher_exact([[failed_a, n_a - failed_a], [failed_b, n_b - failed_b]])[1])
    return min(p, 1.0), int(np.sign(failed_b * n_a - failed_a * n_b))


def paired_state(only_a: int, only_b: int) -> State:
    n = only_a + only_b
    return (min(1.0, 2.0 * float(sps.binom.cdf(min(only_a, only_b), n, 0.5))) if n else 1.0), int(np.sign(only_b - only_a))


def fisher_reach(a: Sequence[str], b: Sequence[str]) -> dict[State, int]:
    """Every table a condition's flips can reach under Fisher's test, with the fewest flips to it."""
    have = Counter(a)["fail"], Counter(b)["fail"]
    out: dict[State, int] = {}
    for x, y in itertools.product(range(len(a) + 1), range(len(b) + 1)):
        state, flips = fisher_state(x, len(a), y, len(b)), abs(x - have[0]) + abs(y - have[1])
        out[state] = min(out.get(state, flips), flips)
    return out


def paired_reach(a: Sequence[str], b: Sequence[str]) -> dict[State, int]:
    """The same under the paired test, one pair at a time: a pair may end any of four ways, at one
    flip for each of its two episodes that ends otherwise."""
    counts = {(0, 0): 0}
    for x, y in zip(a, b, strict=True):
        grown: dict[tuple[int, int], int] = {}
        for (only_a, only_b), flips in counts.items():
            for u, v in itertools.product(("fail", "ok"), repeat=2):
                key = (only_a + ((u, v) == ("fail", "ok")), only_b + ((u, v) == ("ok", "fail")))
                cost = flips + (u != x) + (v != y)
                grown[key] = min(grown.get(key, cost), cost)
        counts = grown
    out: dict[State, int] = {}
    for (only_a, only_b), flips in counts.items():
        state = paired_state(only_a, only_b)
        out[state] = min(out.get(state, flips), flips)
    return out


def ways_that_count(states: Sequence[State]) -> frozenset[int]:
    """The directions of the rows that count: Holm's step-down over a rise and a fall of every row, 2M
    tests, where a row's smaller one-sided p is half its two-sided p."""
    counted = set()
    for place, (p, way) in enumerate(sorted(states)):
        if way == 0 or not p / 2 < Q / (2 * len(states) - place):
            break
        counted.add(way)
    return frozenset(counted)


def fewest_flips(a: Mapping[str, Sequence[str]], b: Mapping[str, Sequence[str]], method: str, *, clear: bool = False) -> int | None:
    """The fewest flips over every combination of reachable tables, one per condition, that change which
    directions count, or with ``clear`` after which no rise does. For designs whose word names a direction."""
    reach = fisher_reach if method == "fisher_bh" else paired_reach
    per_row = [sorted((flips, state) for state, flips in reach(a[name], b[name]).items()) for name in a]
    now = ways_that_count([row[0][1] for row in per_row])
    assert now, "the word names a direction"
    best: int | None = None

    def go(k: int, spent: int, states: list[State]) -> None:
        nonlocal best
        if k == len(per_row):
            if (1 not in ways_that_count(states)) if clear else (ways_that_count(states) != now):
                best = spent
            return
        for flips, state in per_row[k]:
            if best is not None and spent + flips >= best:
                return
            go(k + 1, spent + flips, [*states, state])

    go(0, 0, [])
    return best


def flipped(cells: Mapping[str, Sequence[str]], flips: Sequence[Mapping[str, Any]], run: str) -> dict[str, list[str]]:
    """One run with the flips a result names made: each episode is named once, and one that is made to
    end in the event had ended outside every compared event."""
    out = {name: list(outcomes) for name, outcomes in cells.items()}
    named = [(f["config_hash"], f["replicate_index"]) for f in flips if f["run"] == run]
    assert len(named) == len(set(named)), named
    for f in flips:
        if f["run"] == run:
            out[f["config_hash"]][f["replicate_index"]] = f["event"] if f["to"] == "event" else OTHER
    return out


def assert_the_flips_change_the_word(a: Mapping[str, Sequence[str]], b: Mapping[str, Sequence[str]], result: MultiDiffResult, **how: Any) -> str:
    """The flips the result names, made, give another word, the one the result says; returns it."""
    flips = result.fragility_flips
    assert result.fragility == len(flips) and result.fragility_note is None
    word = compare(flipped(a, flips, "a"), flipped(b, flips, "b"), result.method, **how).comparison_verdict()
    assert word != result.comparison_verdict()
    assert result._fragility.word == word  # noqa: SLF001
    return word


def failing(k: int, n: int) -> list[str]:
    return ["fail"] * k + ["ok"] * (n - k)


def test_turning_a_counted_condition_round_is_tried_and_can_be_the_fewest() -> None:
    """Two paired conditions that both got worse: 30 of 40 pairs failed only after, and 7 of 20. To
    take both out of the count needs 17 flips. Turning the second round needs 13, its 7 failures after
    made to end otherwise and 6 pairs made to fail before, and the word is trade. Found here over
    every table the two can reach."""
    a, b = {"x": failing(0, 40), "y": failing(0, 20)}, {"x": failing(30, 40), "y": failing(7, 20)}
    result = compare(a, b, "mcnemar_bh")
    assert result.comparison_verdict() == "worse"
    assert result.fragility == 13 == fewest_flips(a, b, "mcnemar_bh")
    assert result.fragility_exact is True
    assert {f["config_hash"] for f in result.fragility_flips} == {"y"}
    assert assert_the_flips_change_the_word(a, b, result) == "trade"
    assert len(result._fragility.clearing or ()) == 17 == fewest_flips(a, b, "mcnemar_bh", clear=True)  # noqa: SLF001


def test_a_pair_can_be_turned_round_where_every_pair_differs() -> None:
    """Ten pairs, each failed only after. One pair turned round (two flips) and two made alike leave 7
    against 1, two-sided p 0.07: four flips. With no pair turned round it takes five."""
    a, b = {"c": failing(0, 10)}, {"c": failing(10, 10)}
    result = compare(a, b, "mcnemar_bh")
    assert result.fragility == 4 == fewest_flips(a, b, "mcnemar_bh")
    assert result.fragility_exact is True
    assert assert_the_flips_change_the_word(a, b, result) in ("no significant change", "too small to tell")


def test_a_change_that_takes_more_than_400_flips_is_found() -> None:
    """None of 1,000 failed before and 900 after, under Fisher's test: 856 flips change the word. With
    855, split between the two runs every way there is, the rise still counts."""
    a, b = {"c": failing(0, 1000)}, {"c": failing(900, 1000)}
    result = compare(a, b)
    assert result.fragility == 856 and result.fragility_exact is True
    assert_the_flips_change_the_word(a, b, result)
    assert max(fisher_state(k, 1000, 900 - (855 - k), 1000)[0] for k in range(856)) < Q


@pytest.mark.parametrize("method", ["fisher_bh", "mcnemar_bh"])
def test_forty_conditions_that_all_got_worse_have_a_fragility(method: str) -> None:
    """One of 50 failed before and 40 after in each of forty conditions. Taking the count from every one
    needs over 400 flips; turning one round needs far fewer."""
    a = {f"c{i}": failing(1, 50) for i in range(40)}
    b = {f"c{i}": failing(40, 50) for i in range(40)}
    result = compare(a, b, method)
    assert result.comparison_verdict() == "worse"
    assert isinstance(result.fragility, int) and result.fragility < 60 and result.fragility_exact is True
    assert len({f["config_hash"] for f in result.fragility_flips}) == 1
    assert assert_the_flips_change_the_word(a, b, result) == "trade"


def test_a_flip_far_down_the_step_down_is_found() -> None:
    """Eight conditions of 1,000 a side. The first got much worse and counts. The next five got worse
    by just too little for the second place of the step-down and enough for the third; the seventh is
    just short of the seventh place; the last got safer, by enough for the eighth place alone. One flip
    lets the five count, one more the seventh, and then the last counts: two flips and the word is
    trade. The last on its own needs four."""
    counts = [(100, 400), (51, 82), (174, 223), (281, 338), (366, 426), (435, 496), (54, 84), (243, 195)]
    states = [fisher_state(x, 1000, y, 1000) for x, y in counts]
    levels = [2 * Q / (16 - place) for place in range(8)]
    assert all(levels[1] <= p < levels[2] for p, _ in states[1:6])
    assert levels[6] <= states[6][0] and levels[6] <= states[7][0] < levels[7]
    a, b = ({f"c{i}": failing(pair[run], 1000) for i, pair in enumerate(counts)} for run in (0, 1))
    result = compare(a, b)
    assert result.comparison_verdict() == "worse"
    assert result.fragility == 2 and result.fragility_exact is True
    assert assert_the_flips_change_the_word(a, b, result) == "trade"
    for i, arm, step in itertools.product(range(8), (0, 1), (-1, 1)):
        one = [list(pair) for pair in counts]
        one[i][arm] += step
        assert ways_that_count([fisher_state(x, 1000, y, 1000) for x, y in one]) == {1}, (i, arm, step)


@pytest.mark.parametrize(
    ("rose_to", "steady", "named"),
    [(13, 6, {("b", "not event"): 6}), (16, 13, {("a", "event"): 5, ("b", "not event"): 2})],
    ids=["either-condition", "one-condition-two-ways"],
)
def test_of_two_sets_as_small_the_one_named_moves_one_condition_to_count(rose_to: int, steady: int, named: dict[tuple[str, str], int]) -> None:
    """None of 20 failed before and ``rose_to`` after in one condition; ``steady`` of 20 failed both times
    in the other. With 13, six flips stop the first from counting and six others make the second
    count; with 16, seven flips make the second count in more than one way. The set named is the
    one that brings a single condition to the first place no condition holds."""
    a, b = {"c": failing(0, 20), "d": failing(steady, 20)}, {"c": failing(rose_to, 20), "d": failing(steady, 20)}
    result = compare(a, b)
    assert {flip["config_hash"] for flip in result.fragility_flips} == {"d"}
    assert Counter((flip["run"], flip["to"]) for flip in result.fragility_flips) == named
    assert_the_flips_change_the_word(a, b, result)


@pytest.mark.parametrize("method", ["fisher_bh", "mcnemar_bh"])
def test_on_small_designs_the_fragility_is_the_fewest_flips_there_are(method: str) -> None:
    """One to three conditions of 5 to 14 episodes a side, moved hard either way or not at all: where
    the word names a direction, the fragility is the exhaustive count, it says it is exact, and the
    flips it names change the word. Where those leave a change for the worse, so is the count of the ones
    that leave none."""
    rng = np.random.default_rng(20)
    words: Counter[str] = Counter()
    cleared = 0
    for trial in range(160):
        a, b = {}, {}
        for i in range(int(rng.integers(1, 4))):
            n = int(rng.integers(5, 12))
            size = (n, n if method == "mcnemar_bh" else int(rng.integers(5, 12)))
            share = [(0.0, 1.0), (1.0, 0.0), (0.1, 0.9), (0.9, 0.2), tuple(rng.random(2))][int(rng.integers(5))]
            a[f"c{i}"], b[f"c{i}"] = ([("fail" if x else "ok") for x in rng.random(k) < p] for k, p in zip(size, share, strict=True))
        kinds = FAILURE if trial % 2 else None
        result = compare(a, b, method, kinds=kinds)
        word = result.comparison_verdict()
        if word in ("no significant change", "too small to tell"):
            continue
        words[word] += 1
        assert result.fragility_exact is True
        assert result.fragility == fewest_flips(a, b, method), (a, b)
        if result.fragility is not None:
            assert_the_flips_change_the_word(a, b, result, kinds=kinds)
        flips = result._fragility.clearing  # noqa: SLF001
        if flips is not None:
            assert len(flips) == fewest_flips(a, b, method, clear=True), (a, b)
            left = compare(flipped(a, flips, "a"), flipped(b, flips, "b"), method, kinds=kinds).comparison_verdict()
            assert left not in ("worse", "trade"), (a, b, left)
            cleared += 1
    assert cleared >= 5, cleared
    assert len(words) == 6 and sum(words.values()) >= 60, words


@pytest.mark.parametrize(("method", "expected"), [("fisher_bh", 22), ("mcnemar_bh", 18), ("logrank_bh", 24)])
def test_two_failures_that_rose_together_take_different_episodes_back(method: str, expected: int) -> None:
    """None of 50 episodes failed or got stuck before; 22 did each after. Both rows are brought back by
    taking episodes out of the event in B and putting episodes into it in A, and an episode of A put
    into one event is not there for the other: every episode named is a different one."""
    kinds = {"fail": "failure", "stuck": "failure"}
    a, b = {"c": ["ok"] * 50}, {"c": ["fail"] * 22 + ["stuck"] * 22 + ["ok"] * 6}
    result = compare(a, b, method, events=("fail", "stuck"), kinds=kinds)
    named = Counter((flip["run"], flip["replicate_index"]) for flip in result.fragility_flips)
    assert max(named.values()) == 1 and len(named) == result.fragility == expected
    assert_the_flips_change_the_word(a, b, result, events=("fail", "stuck"), kinds=kinds)


def test_with_two_events_no_episode_is_flipped_twice() -> None:
    """Two failures compared, so two rows of one condition can both want an episode that ended in
    neither: the flips named take each episode once, and change the word."""
    rng = np.random.default_rng(6)
    kinds = {"fail": "failure", "stuck": "failure"}
    found = 0
    for _ in range(60):
        a, b = ({f"c{i}": [str(x) for x in rng.choice(["fail", "stuck", "ok"], size=20, p=rng.dirichlet([1, 1, 1]))] for i in range(2)} for _ in "ab")
        result = compare(a, b, ["fisher_bh", "mcnemar_bh"][int(rng.integers(2))], events=("fail", "stuck"), kinds=kinds)
        assert result.fragility_exact is False
        if result.fragility is not None:
            found += 1
            assert_the_flips_change_the_word(a, b, result, events=("fail", "stuck"), kinds=kinds)
    assert found >= 40


def test_a_search_that_stopped_says_so_and_one_that_covered_everything_says_none_exist() -> None:
    """Under the log-rank test a row's flips are followed for 400 steps. None of 1,000 against 900 needs
    more: there is no number, and the note says the search is not exhaustive, not that no flips
    exist. With three episodes a side nothing can be flagged whatever the outcomes, under any test,
    and there the note says none exist."""
    stopped = compare({"c": failing(0, 1000)}, {"c": failing(900, 1000)}, "logrank_bh")
    assert stopped.fragility is None and stopped.fragility_exact is False
    assert stopped.fragility_note == "the search found no set of flips that changes the word, and it is not exhaustive"
    a, b = {"c": failing(0, 3), "d": failing(0, 3)}, {"c": failing(3, 3), "d": failing(0, 3)}
    for method in ("fisher_bh", "mcnemar_bh", "logrank_bh"):
        none = compare(a, b, method)
        assert none.fragility is None, method
        assert none.fragility_note == "no set of flips changes the word", method
