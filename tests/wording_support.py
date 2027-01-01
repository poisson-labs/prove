"""Texts kept from earlier versions, read in this one's words.

Up to 0.7.5 a count of one was printed before a plural: ``1 cells``, ``over 1 tests``. The files under
``tests/fixtures`` keep what was printed; a test that holds a build to one of them reads it through
``one_of_each``, so that every other character is still held.

Up to 0.7.5 the block under a verdict's line had an ``intervals`` line over tables that print no
interval, a ``fragility`` line that did not say which word its outcomes would change to and called
the runs A and B, and ``check`` named the estimators under its counts. Since then the ``fragility``
line also says how many outcomes would leave no change for the worse, where the ones it names leave
one. ``block_since`` reads such a text with those lines as they are now.

A grouping that is refused under the default limit said "you accepted" it to a person who had typed
none; ``group_limit_since`` reads a text of a comparison that was given no ``--max-group-mde``.

Up to 0.7.7 a dry run that passed ended with its plan; since then a ``next:`` line gives the sweep to
run. ``without_next`` takes it out of such a text, and holds that there was one, last. A condition's
limit was one number, or why there was none; ``limits_both_ways`` is how a rise and a fall are printed,
and ``block_since`` reads the lines of ``diff --full`` that name a condition with both.

Up to 0.7.6 the plan of a sweep on this machine did not say that its rollouts run one at a time, and
the end of a sweep did not say how its episodes ended. ``plan_since`` and ``ended_since`` read a kept
text with the one line each has gained, at the one place it stands.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

#: What was printed after a count of one, and what is printed now; the longer phrase first.
ONE = {
    "groups resolve": "group resolves",
    "rejecting groups": "rejecting group",
    "groups": "group",
    "cells": "cell",
    "conditions": "condition",
    "replicates": "replicate",
    "rollouts": "rollout",
    "rows": "row",
    "tests": "test",
}
_ONE = re.compile(rf"(?<![\d.,])1 ({'|'.join(ONE)})\b")

#: The words a comparison's verdict can be.
VERDICT_WORDS = frozenset({
    "worse", "safer", "trade", "no significant change", "too small to tell", "mixed", "higher", "lower",
})
_TURNED = re.compile(r'outcomes? would change the word to "([^"]+)"((?:, (?:as many|[\d,]+) would leave no change for the worse)?)')
_ACCEPTED = re.compile(r", and you accepted ([\d.]+(?: points)?) \(--max-group-mde ")
_RUNS = re.compile(r"(\d+) runs? of ([AB]) in ")
_PLAIN = {
    "mcnemar_bh": "paired test on shared seeds (McNemar)",
    "fisher_bh": "two separate samples (Fisher)",
    "logrank_bh": "time to the event (log-rank); it tests the cause-specific hazard",
}
_LEAF_LIMIT = re.compile(r"^    \S.*: delta \S+, q \S+, MDE (.+)$", re.M)
_ESTIMATORS = re.compile(r"^\(aalen_johansen \+ (\w+).*, BH q<([\d.]+) over ([\d,]+ tests?), \w+\)$", re.M)


def one_of_each(text: str) -> str:
    """``text`` with the singular after each count of one, and no other change."""
    return _ONE.sub(lambda found: f"1 {ONE[found[1]]}", text)


#: The line a plan of more than one rollout on this machine has gained, and the line it stands above.
ORDER = "  order  one rollout at a time: each starts when the one before it has ended"
_LIMIT = "  smallest rise one condition alone would be flagged for  "
_SIZED = re.compile(r"^plan  ([\d,]+) rollouts of .* on local, ", re.M)
_ENDED = re.compile(r"^  outcomes  (\S.* [\d,]+(?: · \S.* [\d,]+)*)$", re.M)
_WITH = re.compile(r"^  episodes with an outcome  ([\d,]+)$", re.M)


def plan_since(before: str) -> str:
    """``before``, one plan of more than one rollout on this machine, with the line that says they run one at a time:
    above the design's limit, or last of a plan that accepts any change, which gives no limit and ends with its cost."""
    sized = _SIZED.findall(before)
    assert len(sized) == 1 and sized != ["1"] and before.count(_LIMIT) <= 1 and ORDER not in before, before
    if _LIMIT in before:
        return before.replace(_LIMIT, f"{ORDER}\n{_LIMIT}")
    assert before.splitlines()[-1].startswith("  Cost: "), before
    return f"{before}{'' if before.endswith(chr(10)) else chr(10)}{ORDER}"


def without_next(now: str) -> str:
    """``now``, what a dry run that passed printed, without its last line: the sweep to run."""
    kept, last = now.rstrip("\n").rsplit("\n", 1)
    assert re.match(r"  next: \S*poisson-prove .*\bsweep\b", last) and "--dry-run" not in last, last
    assert "\n  next: " not in kept, now
    return kept + "\n"


def limits_both_ways(record: Any, shown: Callable[[float], str]) -> str:
    """The limits of a condition, a mapping with ``mde_rise``, ``mde_fall`` and why either is missing:
    the rise and the fall, or the one number where the two are printed alike."""
    ways = {}
    for way in ("rise", "fall"):
        value = record[f"mde_{way}"]
        ways[way] = None if value is None or value != value else shown(value)
    if ways["rise"] is not None and ways["rise"] == ways["fall"]:
        return ways["rise"]
    return ", ".join(f"{way}: {record[f'mde_{way}_note']}" if text is None else f"{way} {text}" for way, text in ways.items())


def each_limit(text: str) -> dict[str, str]:
    """What such a text gives for a rise and for a fall: a number, or why there is none after a colon."""
    if not text.startswith("rise"):
        return {"rise": text, "fall": text}
    found = re.fullmatch(r"rise(:?) (.+), fall(:?) (.+)", text)
    assert found and found[2] != found[4], text
    return {"rise": found[1] + found[2], "fall": found[3] + found[4]}


def ended_since(before: str, now: str, names: tuple[str, ...]) -> str:
    """``before``, a sweep that ended ``done``, with the line under it that counts how its episodes ended.
    The counts are read from ``now``: each of the outcomes declared, by name, has one, and they add up to
    the episodes with an outcome that ``before`` printed."""
    (said,) = _ENDED.findall(now)
    counts = dict(part.rsplit(" ", 1) for part in said.split(" · "))
    assert tuple(counts) == names, (said, names)
    (kept,) = _WITH.findall(before)
    assert sum(int(n.replace(",", "")) for n in counts.values()) == int(kept.replace(",", "")), (said, kept)
    lines = before.splitlines(keepends=True)
    (at,) = [i for i, line in enumerate(lines) if line.startswith("done  ")]
    return "".join([*lines[: at + 1], f"  outcomes  {said}\n", *lines[at + 1 :]])


def group_limit_since(before: str) -> str:
    """``before``, of a comparison given no ``--max-group-mde``, with the default's limit said to be the default's."""
    return _ACCEPTED.sub(r", and the most accepted by default is \1 (--max-group-mde ", before)


def _limits_since(before: str, now: str) -> str:
    """The lines of ``diff --full`` that name a condition gave one limit up to 0.7.7, and give the rise's
    and the fall's since. They are read from ``now``, and held to the one there was: the larger of two
    numbers, or why one way has none."""
    said = iter(_LEAF_LIMIT.findall(now))

    def since(found: re.Match[str]) -> str:
        limits = next(said)
        ways = each_limit(limits)
        if re.fullmatch(r"[\d.]+", found[1]):
            numbers = [float(way) for way in ways.values() if not way.startswith(":")]
            assert max(numbers) == float(found[1]), (found[0], limits)
        else:
            assert f":{found[1]}" in ways.values() or set(ways.values()) == {found[1]}, (found[0], limits)
        return found[0].replace(f"MDE {found[1]}", f"MDE {limits}")

    before = _LEAF_LIMIT.sub(since, before)
    assert next(said, None) is None, now
    return before


def block_since(before: str, now: str, verb: str, *, full: bool = False) -> str:
    """``before``, the text ``verb`` printed, with the lines under the verdict's as they read now.
    The word the fragility names, and how many outcomes it says would leave no change for the worse, are
    read from ``now``, the same comparison's text: the word is held to be a verdict's word, and the count
    to stand only beside one that holds a change for the worse. That they are the right ones is held where
    the flips are made in the data."""
    if not full:
        before = "".join(line for line in before.splitlines(keepends=True) if not line.startswith("  intervals  "))
    said = _TURNED.findall(now)
    assert len(said) == before.count("would change the word") and VERDICT_WORDS.issuperset(word for word, _ in said), said
    for word, cleared in said:
        assert not cleared or word in ("worse", "trade"), said
        before = before.replace("would change the word", f'would change the word to "{word}"{cleared}')
    before = _RUNS.sub(lambda m: f"{m[1]} episode{'' if m[1] == '1' else 's'} of the {'before' if m[2] == 'A' else 'after'} run in ", before)
    if full:
        # The line under the counts names the test as every other line does.
        before = _ESTIMATORS.sub(lambda m: f"({_PLAIN[m[1]]}; flags by Benjamini-Hochberg, q {m[2]} over {m[3]})", before)
        before = _limits_since(before, now)
    if verb == "check":
        (method,) = re.findall(r"^  method  (.*)$", before, re.M)
        hazard = "; it tests the cause-specific hazard" if "logrank_bh" in before else ""
        before, n = _ESTIMATORS.subn(lambda m: f"method: {method}{hazard}; flags by Benjamini-Hochberg, q {m[2]} over {m[3]}", before)
        assert n == 1, before
    return before
