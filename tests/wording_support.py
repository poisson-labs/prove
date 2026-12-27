"""Texts kept from earlier versions, read in this one's words.

Up to 0.7.5 a count of one was printed before a plural: ``1 cells``, ``over 1 tests``. The files under
``tests/fixtures`` keep what was printed; a test that holds a build to one of them reads it through
``one_of_each``, so that every other character is still held.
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


def one_of_each(text: str) -> str:
    """``text`` with the singular after each count of one, and no other change."""
    return _ONE.sub(lambda found: f"1 {ONE[found[1]]}", text)
