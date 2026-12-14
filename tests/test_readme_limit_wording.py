"""The README and the docs say what a detection limit is: a statement of power, not a bound.

A condition's limit is the smallest change Prove would have counted 4 times in 5 had that condition
alone changed. A condition that did not count can still have moved by more than its limit, so no
page says a condition "did not move by more than it could have detected".
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
PAGES = [README, *sorted((ROOT / "docs").rglob("*.md"))]
#: Wordings that read the limit as a bound on the change.
AS_A_BOUND = (
    "did not move by more than",
    "moved by no more than",
    "the smallest change that condition could have shown",
)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _opening(text: str) -> str:
    """The README's prose before its first section."""
    at = re.search(r"^## ", text, flags=re.M)
    return _flat(text[: at.start()] if at else text)


def test_no_page_reads_the_limit_as_a_bound_on_the_change() -> None:
    found = [
        f"{page.relative_to(ROOT)}: {phrase}"
        for page in PAGES
        for phrase in AS_A_BOUND
        if phrase in _flat(page.read_text(encoding="utf-8"))
    ]
    assert found == [], found


def test_the_readme_opening_says_the_limit_is_what_prove_would_have_counted_4_times_in_5() -> None:
    opening = _opening(README.read_text(encoding="utf-8"))
    assert "4 times in 5" in opening, opening
    assert "had that condition alone changed" in opening, opening


def test_the_readme_opening_says_a_change_can_still_be_there() -> None:
    opening = _opening(README.read_text(encoding="utf-8"))
    assert "can still be there" in opening, opening
