"""The report's table of a rare failure gives the rise it could have caught.

An event at 1% has a rise the test could catch and no fall it could: there is not room enough below.
``diff`` and the report's own Shares table say so, ``rise 0.105, fall: none detectable``. The ``MDE``
column of the per-event table, in ``report.md`` and in ``receipt.html``, said ``none detectable``, as
if no change at all could have been seen.

**What is pinned.** That column gives the rise and the fall of every condition in the words and the
numbers of the Shares table, and one number where the two read the same.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from lc_support import prove
from test_check_gate import A, B, _pair


@pytest.fixture(scope="module")
def rare(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """The files of a report over conditions whose failure is rare, absent, or as likely as not."""
    root = tmp_path_factory.mktemp("rare")
    before = {"rare": {"fail": 1, "ok": 99}, "never": {"ok": 100}, "half": {"fail": 50, "ok": 50}}
    after = {"rare": {"fail": 2, "ok": 98}, "never": {"fail": 1, "ok": 99}, "half": {"fail": 51, "ok": 49}}
    _pair(root / "runs", before, after)
    said = prove(root / "runs", "report", A, B, "--x", "case", "--event", "fail", "--out", str(root / "out"))
    assert said.code == 0, said.err
    return {name: (root / "out" / name).read_text(encoding="utf-8") for name in ("report.md", "receipt.html")}


def _tables(text: str) -> list[list[list[str]]]:
    """Every table of a file, as rows of cells."""
    if "<table" in text:
        return [
            [[unescape(re.sub("<[^>]+>", "", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
             for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S)]
            for table in re.findall(r"<table.*?</table>", text, re.S)
        ]
    blocks = re.findall(r"(?:^\|.*\n)+", text, re.M)
    return [[[c.strip() for c in line.strip("|").split("|")] for line in block.splitlines()] for block in blocks]


def _column(text: str, head: str, after: str) -> dict[str, str]:
    """condition -> its cell under ``head`` in the one table whose header also has ``after``."""
    (table,) = [t for t in _tables(text) if head in t[0] and after in t[0]]
    at = table[0].index(head)
    return {row[0]: row[at] for row in table[1:] if not set(row[0]) <= set("-: ")}


@pytest.mark.parametrize("name", ["report.md", "receipt.html"])
def test_the_mde_column_gives_the_rise_and_the_fall_of_the_shares_table(name: str, rare: dict[str, str]) -> None:
    column = _column(rare[name], "MDE", "verdict")
    assert set(column) == {"rare", "never", "half"}
    assert re.fullmatch(r"rise 0\.\d{3}, fall: none detectable", column["rare"]), column
    assert re.fullmatch(r"rise 0\.\d{3}, fall: no room", column["never"]), column
    assert re.fullmatch(r"0\.\d{3}", column["half"]), column
    (shares,) = [t for t in _tables(rare[name]) if any(c.startswith("share A") for c in t[0])]
    said = {re.sub(r'.*"case": "(\w+)".*', r"\1", row[0]): row[-1] for row in shares[1:]}
    assert column == {case: said[case] for case in column}
