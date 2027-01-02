"""``paired`` when fewer than five items flip and the items have unequal numbers of pairs.

The flip rate is the share of pairs whose decision differed. The exact bound used when a bootstrap
has too little to draw on is on the share of items that flip. With as many pairs in every item the
second bounds the first; with more pairs in some it did not, and the interval could leave out its
own estimate. These tests hold that

- the bound is of the quantity it stands beside: never on the wrong side of the estimate, and under
  the true rate at most 5 times in 100, also where only the items with most pairs flip;
- the agreement metrics of three arms or more, which carry the same bound the other way, do too;
- with equal counts every number is the exact bound itself, to the last digit.
"""

from __future__ import annotations

import io
import json
import random
from pathlib import Path
from typing import Any

import pytest
from scipy.stats import beta, binom

import test_pr2_paired_analysis as two
import test_pr3_replicates as more
from poisson_prove import cli, paired

#: Four items with twenty pairs each and ninety-six with one.
UNEVEN = [20] * 4 + [1] * 96


def pooled(sizes: list[int], flips: list[int], **declared: Any) -> Any:
    """The one cut of an assertion in which item ``i`` has ``sizes[i]`` pairs and the first
    ``flips[i]`` of them differ."""
    rows = [
        two.Pair(f"i{i:03d}", two.HI, two.LO if pair < flipped else two.HI)
        for i, (size, flipped) in enumerate(zip(sizes, flips, strict=True))
        for pair in range(size)
    ]
    return paired.analyse(two.assertion(rows, **declared)).cuts[0]


def agreement(sizes: list[int], apart: list[int]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``agree@3`` and the cost framing of three arms, item ``i`` with ``apart[i]`` of its
    ``sizes[i]`` sets disagreeing at the third arm."""
    rows = [
        more.RSet(f"i{i:03d}", (1, 1, 0 if each < n else 1), sweep="S1")
        for i, (size, n) in enumerate(zip(sizes, apart, strict=True))
        for each in range(size)
    ]
    (result,) = paired.replicates(more.assertion(rows))
    return dict(result.agree["primary"]["j3"]), dict(result.agree["primary"]["steps"])


def test_the_interval_holds_its_estimate_when_the_items_that_flip_have_most_pairs() -> None:
    cut = pooled(UNEVEN, [20] * 4 + [0] * 96, floor="0.10")
    flip = cut.pooled["flip_rate"]
    assert flip["estimate"] == 80 / 176  # the share of pairs, as before
    assert flip["lo"] == 0.0 and flip["basis"] == "exact_upper_one_sided"
    assert flip["estimate"] <= flip["hi"] < 0.5
    assert cut.outcome == "C"  # 45 pairs in 100 flipped: not under a floor of 10


def test_the_bound_takes_the_items_it_allows_to_be_those_with_most_pairs() -> None:
    allowed = 100 * float(beta.ppf(0.95, 5, 96))  # of 100 items, four seen to flip
    assert pooled(UNEVEN, [20] * 4 + [0] * 96).pooled["flip_rate"]["hi"] == pytest.approx((80 + allowed - 4) / 176)
    none = 100 * (1 - 0.05 ** (1 / 100))  # none seen: under three items
    assert pooled(UNEVEN, [0] * 100).pooled["flip_rate"]["hi"] == pytest.approx(20 * none / 176)


def test_the_bound_is_under_the_true_rate_at_most_5_times_in_100() -> None:
    """Only the four items with most pairs can flip, each whole and with one probability: the number
    that flip is binomial, so how often the bound is missed is a sum and no simulation."""
    bounds = [pooled(UNEVEN, [20] * k + [0] * (100 - k)).pooled["flip_rate"]["hi"] for k in range(5)]
    for percent in range(1, 101):
        p = percent / 100
        true = p * 80 / 176
        missed = sum(float(binom.pmf(k, 4, p)) for k in range(5) if bounds[k] < true)
        assert missed <= 0.05, (p, true, missed)


def test_no_interval_leaves_out_its_estimate_whatever_the_counts() -> None:
    draw = random.Random(118)
    seen = 0
    for turn in range(60):
        sizes = sorted((draw.choice((1, 1, 1, 2, 5, 30)) for _ in range(draw.randint(1, 60))), reverse=True)
        k = min(len(sizes), draw.randint(0, 4))
        which = range(k) if turn % 2 else draw.sample(range(len(sizes)), k)  # the largest, or any
        flips = [draw.randint(1, size) if i in which else 0 for i, size in enumerate(sizes)]
        flip = pooled(sizes, flips).pooled["flip_rate"]
        assert flip["basis"] == "exact_upper_one_sided"
        assert flip["lo"] <= flip["estimate"] <= flip["hi"] <= 1.0, (sizes, flips, flip)
        agree, _ = agreement(sizes, flips)
        assert agree["basis"] == "exact_lower_one_sided"
        assert 0.0 <= agree["lo"] <= agree["estimate"] <= agree["hi"], (sizes, flips, agree)
        seen += len(set(sizes)) > 1
    assert seen > 40


def test_agreement_of_three_arms_has_the_same_bound_from_below() -> None:
    agree, steps = agreement(UNEVEN, [20] * 4 + [0] * 96)
    assert agree["estimate"] == 96 / 176 and agree["hi"] == 1.0
    never = 100 * float(beta.ppf(0.05, 96, 5))  # items that never disagree, taken to have fewest
    assert agree["lo"] == pytest.approx(never / 176)
    assert steps["j2_to_j3"]["estimate"] == pytest.approx(-80 / 176)  # of the same pairs as ever


def test_a_cut_with_no_pair_at_all_says_nothing_is_known() -> None:
    """One cut of two lost every pair: its rate is anywhere from 0 to 1, as it was."""
    rows = [two.Pair(f"i{i}", two.HI, two.HI) for i in range(6)]
    declared = two.declaration(cuts=[(two.CUT, two.THRESHOLD), ("empty", "0.50")], floor="0.10")
    empty = paired.analyse(two.assertion(rows, decl=declared)).cuts[1]
    assert empty.pooled["n"]["items"] == 0 and empty.outcome == "C"
    assert [empty.pooled["flip_rate"][key] for key in ("estimate", "lo", "hi")] == [0.0, 0.0, 1.0]


def test_equal_counts_keep_every_number_to_the_last_digit() -> None:
    for size in (1, 3, 7, 20):
        for items in (1, 2, 5, 12, 40, 97, 300):
            for k in range(min(items, 4) + 1):
                flips = [1] * k + [0] * (items - k)
                flip = pooled([size] * items, flips).pooled["flip_rate"]
                upper = float(beta.ppf(0.95, k + 1, items - k)) if items > k else 1.0
                assert (flip["estimate"], flip["hi"]) == (k / (size * items), upper), (size, items, k)
    for size, items, k in ((1, 40, 3), (3, 97, 4), (7, 12, 0), (20, 4, 4)):
        agree, _ = agreement([size] * items, [1] * k + [0] * (items - k))
        lower = float(beta.ppf(0.05, items - k, k + 1)) if items > k else 0.0
        assert (agree["estimate"], agree["lo"]) == ((size * items - k) / (size * items), lower), (size, items, k)


JUDGE = '''\
"""Grades each message of a conversation. In its second run the long ones fall under the pass mark."""
import json
import os

from poisson_prove import Episode
from poisson_prove.trace import collect, record


def rollout(cfg, seed):
    body = {"model": "grader-1", "messages": [{"role": "user", "content": cfg["conversation"] + cfg["message"]}]}
    score = "0.30" if cfg["conversation"].startswith("long") and os.environ["UNEVEN_ARM"] == "b" else "0.90"
    with collect() as collected:
        with record("llm", "grader.request", input=json.dumps(body)) as span:
            span.output = score
    meta = {"trace": collected.trace.to_dict(), "grade": {"score": score}}
    return Episode(outcome="graded", t=1, horizon=1, meta=meta)
'''
AXES = "".join(
    f'\n[axes.{name}]\ntype = "categorical"\nvalues = ["{value}"]\n'
    for name, value in (("conversation", "long-0"), ("message", "0"), ("rubric", "pass-mark"))
)
REPLAY = '''\
value_key = "grade.score"
cluster_key = "conversation"
stratum_key = "rubric"
request_span = "grader.request"
model_key = "model"
model_pin = "grader-1"
exemptions = []
headers = "not_recorded"
retries = "not_recorded"
bootstrap_b = 200
bootstrap_seed = 7
floor = 0.30

[[cuts]]
name = "pass-mark"
threshold = 0.60
comparison = "ge"

[[sweeps]]
name = "replay"
a = "first"
b = "second"
'''


def test_a_replay_of_conversations_of_unequal_length_from_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Four conversations of ten messages and thirty-six of one, each message graded twice."""
    monkeypatch.chdir(tmp_path)
    scenes = [(f"long-{i}", m) for i in range(4) for m in range(10)] + [(f"short-{i}", 0) for i in range(36)]
    (tmp_path / "judge_of_uneven_conversations.py").write_text(JUDGE)
    (tmp_path / "judge.toml").write_text(
        'target = "judge_of_uneven_conversations:rollout"\ntarget_id = "judge"\nt_unit = "calls"\nreplicates = 2\n' + AXES
        + "".join(f'\n[[scenarios]]\nconversation = "{c}"\nmessage = "{m}"\nrubric = "pass-mark"\n' for c, m in scenes)
    )
    (tmp_path / "replay.toml").write_text(REPLAY)

    def prove(*argv: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())
        assert code == 0, err.getvalue()
        return out.getvalue()

    for arm, words in (("a", ("--name", "first")), ("b", ("--name", "second", "--pair-with", "first"))):
        monkeypatch.setenv("UNEVEN_ARM", arm)
        prove("sweep", "judge.toml", "--yes", "--backend", "local", "--max-mde", "1", *words)
    prove("paired", "--declaration", "replay.toml", "--out", "replay")
    cut = json.loads(Path("replay/intervals_by_cut.json").read_text())["cuts"]["pass-mark"]
    flip = cut["flip_rate"]
    assert cut["n"] == {"items": 40, "sweeps": 1}
    assert flip["estimate"] == cut["per_sweep"]["replay"]["flip_rate"]["estimate"] == 40 / 76
    assert flip["lo"] <= flip["estimate"] <= flip["hi"]
    assert cut["outcome"] == "C"
