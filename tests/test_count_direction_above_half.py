"""A row that counts for the verdict counts in the direction it moved, at any level.

Holm's step-down over both directions of every row adjusts each row's p for a rise and its p for a
fall. Below a level of 0.5 at most one of the two can be below the level. Above it both can: a row
whose share fell can have its rise adjusted below the level too. The row still moved one way, the
way of its smaller p-value, and counts once, that way, in a comparison's cells and in an
attribution's rows. These tests hold that at a level above 0.5.

The worked example: one condition of ten matched pairs on a failure event. Three pairs had the
event before only and one after only: the share fell from 0.3 to 0.1. The paired test's p for a
rise is 15/16 = 0.9375 and for a fall 5/16 = 0.3125. Holm over the two gives the fall
2 x 0.3125 = 0.625 and the rise 0.9375; at a level of 0.95 both are below it, and the row counts
as a fall: ``safer``.

Amendment 2026-12-10 (PR-13, post-release review finding 1.1): written for 0.7.1.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from poisson_prove.attribution import Counts, decide
from test_pf4_surfaces import A_ID, B_ID, _cli, _json, write_pair

EVENT = "fell"


def _pairs(n01: int, n10: int, n: int = 10) -> tuple[list[tuple[int, str, float]], list[tuple[int, str, float]]]:
    """A paired condition's two arms: ``n10`` pairs had the event before only, ``n01`` after only."""
    before = [(i, EVENT, 1.0) if i < n10 else (i, "ok", 10.0) for i in range(n)]
    after = [(i, EVENT, 1.0) if n10 <= i < n10 + n01 else (i, "ok", 10.0) for i in range(n)]
    return before, after


@pytest.fixture(scope="module")
def fell(tmp_path_factory: pytest.TempPathFactory) -> Path:
    before, after = _pairs(1, 3)
    return write_pair(tmp_path_factory.mktemp("fell") / "prove-runs", {"c00": before}, {"c00": after})


@pytest.mark.parametrize(("method", "level"), [("mcnemar_bh", "0.95"), ("fisher_bh", "0.8")])
def test_a_row_that_fell_counts_as_a_fall_above_a_level_of_one_half(method: str, level: str, fell: Path) -> None:
    doc = _json(_cli(fell, "diff", A_ID, B_ID, "--event", f"{EVENT}:failure", "--method", method, "--q", level, "--json"))
    (cell,) = doc["by_event"][EVENT]["cells"]
    assert cell["rate_b"] < cell["rate_a"] and cell["direction"] == "lower", cell
    assert cell["holm_one_sided"] is True, cell
    assert cell["holm_one_sided_direction"] == "lower", cell
    assert doc["verdict"] == "safer", doc["verdict"]
    counts = doc["by_event"][EVENT]
    assert (counts["n_holm_lower"], counts["n_holm_higher"]) == (1, 0), counts
    assert (counts["n_holm_safer"], counts["n_holm_worse"]) == (1, 0), counts


@pytest.mark.parametrize(("method", "level"), [("mcnemar_bh", "0.95"), ("fisher_bh", "0.8")])
def test_check_and_the_comparison_agree_on_a_row_that_fell_above_a_level_of_one_half(method: str, level: str, fell: Path) -> None:
    passed = _cli(fell, "check", A_ID, B_ID, "--event", f"{EVENT}:failure", "--method", method, "--q", level, "--fail-on", "worse", "--json")
    assert passed.code == 0, (passed.code, passed.err)
    doc = _json(passed)
    assert (doc["passed"], doc["comparison_verdict"]) == (True, "safer"), doc
    failed = _cli(fell, "check", A_ID, B_ID, "--event", f"{EVENT}:failure", "--method", method, "--q", level, "--fail-on", "lower", "--json")
    assert failed.code == 4, (failed.code, failed.err)


def test_an_attributions_row_that_fell_counts_as_a_fall_above_a_level_of_one_half() -> None:
    row = Counts(event="failed", config_hash="c1", config={"scenario": "s1"}, scenario="s1", pairs=10, n01=1, n10=3, events_before=3)
    decision = decide([row], [], kinds={"failed": "failure"}, q=0.95, power=0.8, accepted_change=0.2)
    (read,) = decision.gate["rows"]
    assert read["delta"] == pytest.approx(-0.2)
    assert (read["holm"], read["direction"], read["word"]) == (True, "fall", "safer"), read
    assert (decision.gate["moved"], decision.gate["word"]) == (True, "safer"), decision.gate


def test_an_attributions_row_that_rose_still_counts_as_a_rise_above_a_level_of_one_half() -> None:
    row = Counts(event="failed", config_hash="c1", config={"scenario": "s1"}, scenario="s1", pairs=10, n01=3, n10=1, events_before=1)
    decision = decide([row], [], kinds={"failed": "failure"}, q=0.95, power=0.8, accepted_change=0.2)
    (read,) = decision.gate["rows"]
    assert (read["holm"], read["direction"], read["word"]) == (True, "rise", "worse"), read
