"""Texts kept from earlier versions, read in this one's words.

Up to 0.7.5 a count of one was printed before a plural: ``1 cells``, ``over 1 tests``. The files under
``tests/fixtures`` keep what was printed; a test that holds a build to one of them reads it through
``one_of_each``, so that every other character is still held.

Up to 0.7.5 the block under a verdict's line had an ``intervals`` line over tables that print no
interval, a ``fragility`` line that did not say which word its outcomes would change to and called
the runs A and B, and ``check`` named the estimators under its counts. ``block_since`` reads such a
text with those lines as they are now.
"""

from __future__ import annotations

import re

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
_RUNS = re.compile(r"(\d+) runs? of ([AB]) in ")
_ESTIMATORS = re.compile(r"^\(aalen_johansen \+ (\w+).*, BH q<([\d.]+) over ([\d,]+ tests?), \w+\)$", re.M)


def one_of_each(text: str) -> str:
    """``text`` with the singular after each count of one, and no other change."""
    return _ONE.sub(lambda found: f"1 {ONE[found[1]]}", text)


def block_since(before: str, now: str, verb: str, *, full: bool = False) -> str:
    """``before``, the text ``verb`` printed, with the lines under the verdict's as they read now.
    The word the fragility names is read from ``now``, the same comparison's text, and held to be a
    verdict's word; that it is the right one is held where the flips are made in the data."""
    if not full:
        before = "".join(line for line in before.splitlines(keepends=True) if not line.startswith("  intervals  "))
    said = re.findall(r'outcomes? would change the word to "([^"]+)"', now)
    assert len(said) == before.count("would change the word") and VERDICT_WORDS.issuperset(said), said
    for word in said:
        before = before.replace("would change the word", f'would change the word to "{word}"')
    before = _RUNS.sub(lambda m: f"{m[1]} episode{'' if m[1] == '1' else 's'} of the {'before' if m[2] == 'A' else 'after'} run in ", before)
    if verb == "check":
        (method,) = re.findall(r"^  method  (.*)$", before, re.M)
        hazard = "; it tests the cause-specific hazard" if "logrank_bh" in before else ""
        before, n = _ESTIMATORS.subn(lambda m: f"method: {method}{hazard}; flags by Benjamini-Hochberg, q {m[2]} over {m[3]}", before)
        assert n == 1, before
    return before
