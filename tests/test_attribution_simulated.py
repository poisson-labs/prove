"""Attribution's error rates and power, simulated through Prove's own decision.

An attribution says which of several changes moved an agent's rates in replay: a gate compares the
arm with every change applied against the arm with none, and when the gate moved each change's own
arm is compared with the arm with none. What it promises is a rate: a change set in which nothing
changed names a change at most ``q`` of the time, a row that did not move (or moved the other way)
is counted at most ``q`` of the time, and a change planted at its naming limit is named 4 times
in 5. Each of the 244 designs of ``fixtures/attribution/designs.json`` draws 20,000 change sets and
calls ``poisson_prove.attribution.decide`` once per draw, so what is checked is the decision Prove
makes and not a copy of its formulas.

**The model.** For each draw, condition and replicate there is one shared uniform. Each arm's run
reads the shared uniform with probability ``w`` (0: independent arms; 0.7: arms that agree as
paired runs do) and a uniform of its own otherwise. A condition's events compete: with shares
``s_1 .. s_E`` in that arm, the run ends in event ``e`` when its uniform falls in
``[s_1 + .. + s_(e-1), s_1 + .. + s_e)`` and in no event at or above the total.

**The generator and the order of its draws** are fixed, so that a seed lands the same on every
machine: ``numpy.random.default_rng(seed)``, one per design; the draws in blocks (the design's
``chunk``); in each block first the shared uniforms, shape (draws, conditions, largest pairs), then
for each arm in the order all-before, all-after, one arm per candidate: its own uniforms, then the
uniforms that decide which of the two a run reads. Both arrays are drawn for every arm and every
condition, whatever ``w`` is and whatever a candidate reaches. A condition with ``n`` pairs reads the
first ``n`` replicates of the block.

**The second rule.** Every tally is also taken under the rule a plain comparison counts rows by
(Holm over the two-sided p-values, the direction from the sign of the difference), from the same
draws: the gate moves and a candidate is named in exactly the same draws under both, and no row
count is higher under attribution's own rule (Holm over the one-sided p-values).
Amended 2026-12-08 (ruling of 2026-12-04 19:26; HSA-7; wording only): that was a plain
comparison's rule through 0.6.0. From 0.7.0 a plain comparison counts rows by attribution's own
rule; "a plain comparison's" and ``old`` in this file name the two-sided rule it had.

**The printed rates.** ``fixtures/attribution/printed-rates.jsonl`` holds, for each design, the
rates the same model gave when the procedure was first simulated, with the same generator. Each
rate here is within 4 standard errors of the printed one, the standard error being that of the
difference of two rates at the printed rate over 20,000 draws.

**Bounds.** A rate meets ``q`` when it is at most ``q + 3 se``, 0.0546; a power meets its target
when it is at least ``power - 3 se``, 0.7915; ``se`` is the binomial standard error at the claimed
rate over the draws. The seeds are fixed, so a run is the same run every time.

**Markers.** The math suite (``math``), and each test is ``calibration``: it runs on the release
pull request, on the push to main after a change that ran the math suite, and nightly, never on an
ordinary pull request.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from poisson_prove import _limits, stats
from poisson_prove.attribution import Candidate, Counts, decide

pytestmark = [pytest.mark.math, pytest.mark.calibration]

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "attribution"
DESIGNS: dict[int, dict[str, Any]] = {
    d["seed"]: d for d in json.loads((FIXTURES / "designs.json").read_text(encoding="utf-8"))
}
PRINTED: dict[int, dict[str, Any]] = {
    line["seed"]: line
    for line in map(json.loads, (FIXTURES / "printed-rates.jsonl").read_text(encoding="utf-8").splitlines())
}

Q = stats.DEFAULT_Q
POWER = stats.POWER
ACCEPTED_CHANGE = 0.20
DRAWS = 20_000
#: A rate meets ``q`` at or below this, and a power its target at or above this.
RATE_BOUND = round(Q + 3 * math.sqrt(Q * (1 - Q) / DRAWS), 4)
POWER_BOUND = round(POWER - 3 * math.sqrt(POWER * (1 - POWER) / DRAWS), 4)
#: How many standard errors a rate may stand from its printed value.
PRINTED_WITHIN = 4.0
NO_SIGNIFICANT_CHANGE = "no significant change"


def _span(first: int, last: int) -> list[int]:
    return list(range(first, last + 1))


#: Designs in which nothing changed in any arm.
NOTHING_CHANGED = frozenset(
    _span(20261113, 20261136) + _span(20261201, 20261206) + _span(20261223, 20261228)
    + _span(20261245, 20261248) + _span(20261255, 20261258) + _span(20261301, 20261304)
    + _span(20261313, 20261316) + _span(20261319, 20261322) + _span(20261331, 20261334)
    + _span(20261401, 20261410) + _span(20261415, 20261438) + _span(20261481, 20261484)
    + _span(20261489, 20261490) + _span(20261493, 20261494)
)
#: Independent arms, a rise planted at its naming limit (the limit, with one candidate): the watched
#: row counts upward 4 times in 5.
RISE_AT_THE_LIMIT = frozenset({
    20261137, 20261139, 20261143, 20261147, 20261149, 20261153, 20261207, 20261211, 20261229,
    20261233, 20261253, 20261263, 20261305, 20261317, 20261323, 20261335, 20261439, 20261441,
    20261443, 20261445, 20261447, 20261449, 20261459, 20261485, 20261487, 20261491, 20261495,
})
#: The same for a fall: the first candidate's word includes ``safer`` 4 times in 5.
FALL_AT_THE_LIMIT = frozenset({
    20261157, 20261159, 20261309, 20261311, 20261327, 20261329, 20261451, 20261453, 20261455, 20261457,
})
#: The second candidate is a decoy at a size that can tell: whenever the gate moved and none of its
#: rows counts, it reads ``no significant change``.
DECOY_READS_STILL = frozenset(_span(20261201, 20261244) + _span(20261473, 20261480))
#: A rise in the first candidate that the second offsets in the arm with every change applied ...
OFFSET = frozenset({20261463, 20261464})
#: ... and the same rise with nothing offsetting it.
NOT_OFFSET = frozenset({20261465, 20261466})
#: The offset rise is named well below the target power; the rise with nothing offsetting it nearly always.
OFFSET_NAMED_BELOW = 0.25
NOT_OFFSET_NAMED_AT_LEAST = 0.97
#: Tallies that count rows or candidates: none is higher under the one-sided rule than under the two-sided.
NEVER_HIGHER = (
    "gate_trade", "gate_false_directional_claim", "named_any", "rise_counted_any", "null_row_counted",
    "wrong_direction", "false_directional_claim", "innocent_candidate_named", "watched_row_up",
)


def test_the_design_lists_are_whole() -> None:
    """Each list of designs holds the designs it says: 244 in all, 102 with nothing changed, 27 rises
    and 10 falls at a limit under independent arms, 52 with a decoy, 188 with two or more candidates;
    every odd seed has independent arms and every even one arms that agree; each design has its
    printed line."""
    assert len(DESIGNS) == 244 and set(PRINTED) == set(DESIGNS)
    assert (len(NOTHING_CHANGED), len(RISE_AT_THE_LIMIT), len(FALL_AT_THE_LIMIT), len(DECOY_READS_STILL)) == (102, 27, 10, 52)
    assert (NOTHING_CHANGED | RISE_AT_THE_LIMIT | FALL_AT_THE_LIMIT | DECOY_READS_STILL | OFFSET | NOT_OFFSET) <= set(DESIGNS)
    assert sum(1 for d in DESIGNS.values() if d["m"] >= 2) == 188
    for seed, design in DESIGNS.items():
        assert design["w"] == (0.0 if seed % 2 else 0.7), seed
        rates = np.array(design["rates"], dtype=float)
        assert rates.shape == (2 + (design["m"] if design["m"] >= 2 else 0), design["C"], design["E"]), seed
        assert bool(np.all(rates == rates[0])) == (seed in NOTHING_CHANGED), seed
        assert PRINTED[seed]["draws"] == DRAWS
        assert (design["decoy"] == 1) == (seed in DECOY_READS_STILL), seed
    for seed in RISE_AT_THE_LIMIT | FALL_AT_THE_LIMIT:
        assert DESIGNS[seed]["w"] == 0.0, seed
    assert (RATE_BOUND, POWER_BOUND) == (0.0546, 0.7915)


def test_the_change_planted_at_a_limit_is_the_limit_prove_gives() -> None:
    """Each design at a limit plants, in the watched row of the first candidate's arm and of the arm
    with every change, the naming limit Prove gives at the design's families, pairs and share (the
    row's own limit with one candidate), to the four places a limit has. The planted changes are
    fixed numbers, so a limit stated too small or too large would leave every simulated power as it
    is and differ here. Where the share is not a whole number of the pairs the limit is searched from
    the share itself."""
    for seed in sorted(RISE_AT_THE_LIMIT | FALL_AT_THE_LIMIT):
        design = DESIGNS[seed]
        rates = np.array(design["rates"], dtype=float)
        at, condition, event = design["watch"]
        several = design["m"] >= 2
        share, pairs = float(rates[0, condition, event]), int(design["pairs"][condition])
        planted = float(rates[2 + at if several else 1, condition, event]) - share
        assert float(rates[1, condition, event]) - share == pytest.approx(planted, abs=1e-12), seed
        assert (planted > 0) == (seed in RISE_AT_THE_LIMIT), seed
        reach = design["reach"] or [list(range(design["C"]))] * design["m"]
        level_row = Q / (sum(len(reached) for reached in reach) * design["E"])
        level_gate = Q / (design["C"] * design["E"]) if several else None
        events = round(share * pairs)
        if abs(events - share * pairs) < 1e-9:
            limits = _limits.naming_limits(events, pairs, level_row, level_gate, POWER)
            limit = limits.rise if planted > 0 else limits.fall
        else:
            limit = _limits._naming_search(share if planted > 0 else 1.0 - share, pairs, level_row, level_gate, POWER)
        assert limit.value == pytest.approx(abs(planted), abs=1e-9), seed


@pytest.fixture(autouse=True)
def _seconds(record_property: Callable[[str, Any], None]) -> Iterator[None]:
    start = time.perf_counter()
    yield
    record_property("seconds", round(time.perf_counter() - start, 1))


@cache
def _two_sided(n01: int, n10: int) -> float:
    rise, fall = stats.one_sided_p(n01, n10)
    return min(1.0, 2.0 * min(rise, fall))


def _two_sided_rule(rows: list[tuple[int, int]]) -> tuple[list[bool], list[bool]]:
    """Which rows count upward and downward under the rule of a plain comparison: Holm over the
    rows' two-sided p-values, the direction from the sign of the difference."""
    adjusted = stats.holm(np.array([_two_sided(n01, n10) for n01, n10 in rows], dtype=np.float64), Q)
    counts = [bool(value < Q) for value in adjusted]
    up = [c and n01 > n10 for c, (n01, n10) in zip(counts, rows, strict=True)]
    down = [c and n10 > n01 for c, (n01, n10) in zip(counts, rows, strict=True)]
    return up, down


class _Tally:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.sums: dict[str, float] = {}

    def add(self, key: str, value: bool | int) -> None:
        self.counts[key] = self.counts.get(key, 0) + int(value)

    def add_share(self, key: str, value: float) -> None:
        self.sums[key] = self.sums.get(key, 0.0) + float(value)


def simulate(design: dict[str, Any]) -> dict[str, Any]:
    """One design: every tally as a rate over the draws, under both rules (``new``: attribution's
    own; ``old``: a plain comparison's), those that do not depend on the rule under ``both``, and how
    many draws broke each draw-for-draw check."""
    conditions, events, tested, agree = design["C"], design["E"], design["m"], design["w"]
    pairs = [int(n) for n in design["pairs"]]
    largest = max(pairs)
    rates = np.array(design["rates"], dtype=float)
    arms = rates.shape[0]
    cumulative = np.cumsum(rates, axis=2)
    valid = np.arange(largest)[None, :] < np.array(pairs)[:, None]
    sign = [int(k) for k in design["kinds"]]
    names = [f"event-{e + 1}" for e in range(events)]
    kinds = {names[e]: "failure" if sign[e] > 0 else "success" for e in range(events)}
    hashes = [f"{s:016x}" for s in range(conditions)]
    configs = [{"scenario": f"scenario-{s + 1}"} for s in range(conditions)]

    def truth_of(arm: int, s: int, e: int) -> int:
        return int(np.sign(np.round(rates[arm, s, e] - rates[0, s, e], 12)))

    gate_cells = [(s, e) for s in range(conditions) for e in range(events)]
    gate_truth = [truth_of(1, s, e) for s, e in gate_cells]
    several = tested >= 2
    if several:
        reach = design["reach"] or [list(range(conditions))] * tested
        cells = [(c, s, e) for c in range(tested) for s in reach[c] for e in range(events)]
        truth = [truth_of(2 + c, s, e) for c, s, e in cells]
        candidates = tested
    else:
        reach = [list(range(conditions))]
        cells = [(0, s, e) for s, e in gate_cells]
        truth = gate_truth
        candidates = 1
    owner = [c for c, _, _ in cells]
    failure = [sign[e] > 0 for _, _, e in cells]
    innocent = [all(t == 0 for t, o in zip(truth, owner, strict=True) if o == c) for c in range(candidates)]
    watch = cells.index(tuple(design["watch"]))
    decoy = design["decoy"] if several else None
    null = np.array([t == 0 for t in truth])
    harmonic = sum(1.0 / j for j in range(1, len(cells) + 1))
    tally = _Tally()
    broke = {"gate moved differs between the rules": 0, "any named differs between the rules": 0,
             "a p-value differs from the decision's": 0, "a flag differs from the decision's": 0,
             "a decoy with no counting row does not read no significant change": 0}

    rng = np.random.default_rng(design["seed"])
    done = 0
    while done < DRAWS:
        block = min(design["chunk"], DRAWS - done)
        shared = rng.random((block, conditions, largest))
        ended = []
        for arm in range(arms):
            own = rng.random((block, conditions, largest))
            use = rng.random((block, conditions, largest)) < agree
            uniform = np.where(use, shared, own)
            ended.append((uniform[..., None] >= cumulative[arm][None, :, None, :]).sum(axis=3).astype(np.int8))
        n01 = np.empty((block, arms - 1, conditions, events), dtype=np.int64)
        n10 = np.empty_like(n01)
        before = np.empty((block, conditions, events), dtype=np.int64)
        for e in range(events):
            had_before = (ended[0] == e) & valid
            before[:, :, e] = had_before.sum(axis=2)
            for arm in range(1, arms):
                had = (ended[arm] == e) & valid
                n01[:, arm - 1, :, e] = (~had_before & had).sum(axis=2)
                n10[:, arm - 1, :, e] = (had_before & ~had).sum(axis=2)
        up_all, down_all, before_all = n01.tolist(), n10.tolist(), before.tolist()
        for i in range(block):
            up_i, down_i, before_i = up_all[i], down_all[i], before_all[i]

            def row(arm: int, s: int, e: int, up_i: Any = up_i, down_i: Any = down_i, before_i: Any = before_i) -> Counts:
                return Counts(event=names[e], config_hash=hashes[s], config=configs[s], scenario=configs[s]["scenario"],
                              pairs=pairs[s], n01=up_i[arm][s][e], n10=down_i[arm][s][e], events_before=before_i[s][e])

            gate_rows = [row(0, s, e) for s, e in gate_cells]
            asked = [
                Candidate(key=f"candidate-{c + 1}", n_rows=len(reach[c]) * events,
                          rows=[row(1 + c, s, e) for s in reach[c] for e in range(events)])
                for c in range(tested)
            ] if several else []
            decision = decide(gate_rows, asked, kinds=kinds, q=Q, power=POWER, accepted_change=ACCEPTED_CHANGE, intervals=False)
            moved = bool(decision.gate["moved"])
            tally.add("gate_moved", moved)
            gate_counts = [(r["n01"], r["n10"]) for r in decision.gate["rows"]]
            gate_rule = {
                "new": ([r["direction"] == "rise" for r in decision.gate["rows"]],
                        [r["direction"] == "fall" for r in decision.gate["rows"]]),
                "old": _two_sided_rule(gate_counts),
            }
            broke["gate moved differs between the rules"] += moved != any(gate_rule["old"][0] + gate_rule["old"][1])
            assert moved == any(gate_rule["new"][0] + gate_rule["new"][1])
            gate_word: dict[str, tuple[bool, bool]] = {}
            for rule, (gate_up, gate_down) in gate_rule.items():
                worse = any((u and sign[e] > 0) or (d and sign[e] < 0) for u, d, (_, e) in zip(gate_up, gate_down, gate_cells, strict=True))
                safer = any((u and sign[e] < 0) or (d and sign[e] > 0) for u, d, (_, e) in zip(gate_up, gate_down, gate_cells, strict=True))
                gate_word[rule] = (worse, safer)
                tally.add(rule + ":gate_worse", worse and not safer)
                tally.add(rule + ":gate_safer", safer and not worse)
                tally.add(rule + ":gate_trade", worse and safer)
                tally.add(rule + ":gate_false_directional_claim", any(
                    ((u or d) and t == 0) or (u and t < 0) or (d and t > 0)
                    for u, d, t in zip(gate_up, gate_down, gate_truth, strict=True)))
            if several:
                counts = [(up_i[1 + c][s][e], down_i[1 + c][s][e]) for c, s, e in cells]
                p = np.array([_two_sided(a, b) for a, b in counts], dtype=np.float64)
                adjusted = stats.bh(p, Q)
                flags = adjusted < Q
                for key, flagged in (("bh", flags), ("by", adjusted * harmonic < Q)):
                    share = float((flagged & null).sum()) / max(int(flagged.sum()), 1)
                    tally.add_share(key + "_fdp_ungated", share)
                    tally.add_share(key + "_fdr_gated", share * moved)
                tally.add("bh_any_false_ungated", bool((flags & null).any()))
            else:
                counts = gate_counts
            if not moved:
                for rule in ("new", "old"):
                    named_any = False
                    for key in ("named_any", "rise_counted_any", "null_row_counted", "wrong_direction",
                                "false_directional_claim", "watched_row_up"):
                        tally.add(f"{rule}:{key}", False)
                    if any(innocent):
                        tally.add(f"{rule}:innocent_candidate_named", False)
                    for c in range(candidates):
                        for key in ("named", "worse", "safer"):
                            tally.add(f"{rule}:{key}_{c + 1}", False)
                    if several:
                        for key in ("worse_gate_unexplained", "worse_gate_unexplained_safer_named",
                                    "safer_gate_unexplained", "trade_gate_part_unexplained"):
                            tally.add(f"{rule}:{key}", False)
                        if decoy is not None:
                            for key in ("decoy_clear", "watched_row_up_and_decoy_clear", "decoy_nsc_rise_only",
                                        "decoy_nsc_both_directions"):
                                tally.add(f"{rule}:{key}", False)
                    del named_any
                continue
            if several:
                read = [r for entry in decision.candidates for r in entry["rows"]]
                broke["a p-value differs from the decision's"] += any(
                    abs(r["p"] - value) > 1e-12 for r, value in zip(read, p.tolist(), strict=True))
                broke["a flag differs from the decision's"] += [r["flagged"] for r in read] != flags.tolist()
                rule_rows = {"new": ([r["direction"] == "rise" for r in read], [r["direction"] == "fall" for r in read]),
                             "old": _two_sided_rule(counts)}
            else:
                read = list(decision.gate["rows"])
                rule_rows = gate_rule
            named_by_rule = {}
            for rule, (ups, downs) in rule_rows.items():
                prefix = rule + ":"
                counted = [u or d for u, d in zip(ups, downs, strict=True)]
                worse_row = [(u and f) or (d and not f) for u, d, f in zip(ups, downs, failure, strict=True)]
                safer_row = [(u and not f) or (d and f) for u, d, f in zip(ups, downs, failure, strict=True)]
                named = [any(x for x, o in zip(counted, owner, strict=True) if o == c) for c in range(candidates)]
                worse_c = [any(x for x, o in zip(worse_row, owner, strict=True) if o == c) for c in range(candidates)]
                safer_c = [any(x for x, o in zip(safer_row, owner, strict=True) if o == c) for c in range(candidates)]
                null_counted = any(x and t == 0 for x, t in zip(counted, truth, strict=True))
                wrong = any((u and t < 0) or (d and t > 0) for u, d, t in zip(ups, downs, truth, strict=True))
                named_by_rule[rule] = any(named)
                tally.add(prefix + "named_any", any(named))
                tally.add(prefix + "rise_counted_any", any(ups))
                tally.add(prefix + "null_row_counted", null_counted)
                tally.add(prefix + "wrong_direction", wrong)
                tally.add(prefix + "false_directional_claim", null_counted or wrong)
                if any(innocent):
                    tally.add(prefix + "innocent_candidate_named", any(n for n, clean in zip(named, innocent, strict=True) if clean))
                tally.add(prefix + "watched_row_up", ups[watch])
                for c in range(candidates):
                    tally.add(f"{prefix}named_{c + 1}", named[c])
                    tally.add(f"{prefix}worse_{c + 1}", worse_c[c])
                    tally.add(f"{prefix}safer_{c + 1}", safer_c[c])
                if several:
                    gate_worse, gate_safer = gate_word[rule]
                    some_worse, some_safer = any(worse_c), any(safer_c)
                    tally.add(prefix + "worse_gate_unexplained", gate_worse and not gate_safer and not some_worse)
                    tally.add(prefix + "worse_gate_unexplained_safer_named",
                              gate_worse and not gate_safer and not some_worse and some_safer)
                    tally.add(prefix + "safer_gate_unexplained", gate_safer and not gate_worse and not some_safer)
                    tally.add(prefix + "trade_gate_part_unexplained", gate_worse and gate_safer and not (some_worse and some_safer))
                    if decoy is not None:
                        clear = not named[decoy]
                        own = [r for r, o in zip(read, owner, strict=True) if o == decoy]
                        rise_told = all((not r["asked_rise"]) or _within(r["naming_rise"]) for r in own)
                        fall_told = all((not r["asked_fall"]) or _within(r["naming_fall"]) for r in own)
                        tally.add(prefix + "decoy_clear", clear)
                        tally.add(prefix + "watched_row_up_and_decoy_clear", ups[watch] and clear)
                        tally.add(prefix + "decoy_nsc_rise_only", clear and rise_told)
                        tally.add(prefix + "decoy_nsc_both_directions", clear and rise_told and fall_told)
                        if rule == "new":
                            entry = decision.candidates[decoy]
                            assert entry["named"] == (not clear)
                            reads_still = entry["word"] == NO_SIGNIFICANT_CHANGE
                            assert not clear or reads_still == (rise_told and fall_told)
                            broke["a decoy with no counting row does not read no significant change"] += clear and not reads_still
            if several:
                words = [entry["word"] for entry in decision.candidates]
                assert [entry["named"] for entry in decision.candidates] == [
                    any(u or d for u, d, o in zip(*rule_rows["new"], owner, strict=True) if o == c) for c in range(candidates)]
                assert all((w in ("worse", "safer", "trade")) == n for w, n in zip(words, [e["named"] for e in decision.candidates], strict=True))
            broke["any named differs between the rules"] += named_by_rule["new"] != named_by_rule["old"]
        done += block

    out: dict[str, Any] = {"both": {}, "new": {}, "old": {}, "broke": broke}
    for key, value in list(tally.counts.items()) + list(tally.sums.items()):
        rate = float(np.round(np.float64(value) / DRAWS, 5))
        if ":" in key:
            rule, name = key.split(":")
            out[rule][name] = rate
        else:
            out["both"][key] = rate
    if "bh_fdr_gated" in tally.sums and tally.counts["gate_moved"] > 0:
        out["both"]["bh_fdr_given_gate_moved"] = float(
            np.round(np.float64(tally.sums["bh_fdr_gated"]) / tally.counts["gate_moved"], 5))
    return out


def _within(limit: float | None) -> bool:
    return limit is not None and limit <= ACCEPTED_CHANGE + 1e-12


def printed_rates(line: dict[str, Any]) -> dict[str, dict[str, float]]:
    """A printed line as rates under each rule: the line gives one rule's rates in full and the
    other's only where they differ, so the other's is the same rate wherever it is not listed."""
    full = "old" if "old" in line else "new"
    other = "new" if full == "old" else "old"
    return {"both": dict(line["both"]), full: dict(line[full]), other: {**line[full], **line[other + "_where_different"]}}


def test_a_printed_line_gives_both_rules_every_rate() -> None:
    """The printed lines hold 8,883 rates as printed, and 12,386 once the rule a line does not print
    in full is filled in from the one it does: 1,370 that do not depend on the rule and 5,508 under
    each rule. Each design's line has every rate under both rules."""
    as_printed = filled = 0
    for line in PRINTED.values():
        full = "old" if "old" in line else "new"
        other = "new" if full == "old" else "old"
        as_printed += len(line["both"]) + len(line[full]) + len(line[other + "_where_different"])
        rates = printed_rates(line)
        assert set(rates["old"]) == set(rates["new"]) and set(line[other + "_where_different"]) <= set(line[full])
        filled += len(rates["both"]) + len(rates["old"]) + len(rates["new"])
    assert (as_printed, filled) == (8883, 12386)
    assert sum(len(line["both"]) for line in PRINTED.values()) == 1370


@pytest.mark.parametrize("seed", sorted(DESIGNS))
def test_a_design_keeps_its_rates_and_its_power(seed: int) -> None:
    """One design, 20,000 draws through ``decide``: every bound the design is under holds, the two
    rules agree draw for draw on whether the gate moved and whether anything was named, and every
    rate stands within 4 standard errors of its printed value."""
    design = DESIGNS[seed]
    found = simulate(design)
    new, old, both = found["new"], found["old"], found["both"]
    failed: list[str] = [f"{what}: {count} draws" for what, count in found["broke"].items() if count]

    def at_most(name: str, rate: float, bound: float) -> None:
        if not rate <= bound:
            failed.append(f"{name} is {rate}, above {bound}")

    def at_least(name: str, rate: float, bound: float) -> None:
        if not rate >= bound:
            failed.append(f"{name} is {rate}, below {bound}")

    if seed in NOTHING_CHANGED:
        at_most("any candidate named, with nothing changed", new["named_any"], RATE_BOUND)
    at_most("a row with no true change counted", new["null_row_counted"], RATE_BOUND)
    at_most("a false directional claim", new["false_directional_claim"], RATE_BOUND)
    at_most("a false directional claim by the gate", new["gate_false_directional_claim"], RATE_BOUND)
    if "innocent_candidate_named" in new:
        at_most("an innocent candidate named", new["innocent_candidate_named"], RATE_BOUND)
    if seed in RISE_AT_THE_LIMIT:
        at_least("the planted rise counted", new["watched_row_up"], POWER_BOUND)
    if seed in FALL_AT_THE_LIMIT:
        at_least("the planted fall named", new["safer_1"], POWER_BOUND)
    if seed in OFFSET and not new["named_1"] < OFFSET_NAMED_BELOW:
        failed.append(f"the offset rise is named {new['named_1']}, not below {OFFSET_NAMED_BELOW}")
    if seed in NOT_OFFSET:
        at_least("the rise with nothing offsetting it named", new["named_1"], NOT_OFFSET_NAMED_AT_LEAST)
    if design["m"] >= 2 and not both["bh_fdr_gated"] < Q:
        failed.append(f"the flags' false-discovery rate is {both['bh_fdr_gated']}, not below {Q}")
    if seed in DECOY_READS_STILL and new["decoy_clear"] != new["decoy_nsc_both_directions"]:
        failed.append(f"the decoy is clear {new['decoy_clear']} of the time and reads no significant change "
                      f"{new['decoy_nsc_both_directions']}")
    never_higher = NEVER_HIGHER + tuple(f"{key}_{c + 1}" for c in range(max(design["m"], 1)) for key in ("named", "worse", "safer"))
    for key in never_higher:
        if key in new and new[key] > old[key]:
            failed.append(f"{key} is {new[key]} under the one-sided rule, above {old[key]} under the two-sided")
    if new["named_any"] != old["named_any"]:
        failed.append(f"any named is {new['named_any']} and {old['named_any']} under the two rules")

    printed = printed_rates(PRINTED[seed])
    for rule in ("both", "new", "old"):
        if set(found[rule]) != set(printed[rule]):
            failed.append(f"{rule}: the rates differ from the printed line's: {sorted(set(found[rule]) ^ set(printed[rule]))}")
        for key, was in printed[rule].items():
            if key not in found[rule]:
                continue
            allowed = PRINTED_WITHIN * math.sqrt(2 * was * (1 - was) / DRAWS)
            if abs(found[rule][key] - was) > allowed + 1e-12:
                failed.append(f"{rule}:{key} is {found[rule][key]}, printed {was}, more than {PRINTED_WITHIN} standard errors apart")
    assert not failed, f"design {seed} ({design['group']}): " + "; ".join(failed)
