"""What a page of a comparison leaves for its reader to guess.

- The picture of one axis is painted green for better and red for worse, and had no key saying so,
  where the picture of two axes has one.
- A failure at 3% has a rise the test could catch and no fall it could. The report's table says
  ``rise 0.131, fall: none detectable``; the page of ``serve`` and the line of a condition in ``diff
  --full`` said ``none detectable``, as if no change could have been seen.
- The page of ``serve`` named the test ``aalen_johansen + mcnemar_bh``, the functions' own names,
  where every other page names it in words.
"""

from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from lc_support import prove, strict
from poisson_prove import cli
from poisson_prove.trace import Declaration
from test_check_gate import A, B, DECLARED, _pair

BETTER, WORSE = "#3ECF8E", "#FF4D4D"
NO_KIND = Declaration(outcomes=("fail", "ok"))


def _report(root: Path, before: Any, after: Any, *argv: str, declared: Any = (DECLARED, DECLARED)) -> dict[str, str]:
    """The picture's key: the word under each swatch, and the swatch's colour."""
    _pair(root, before, after, declared)
    done = prove(root, "report", A, B, "--x", "case", "--out", str(root / "out"), *argv)
    assert done.code == 0, done.err
    return _key((root / "out" / "heatmap.svg").read_text(encoding="utf-8"))


def _key(svg: str) -> dict[str, str]:
    root = ET.fromstring(svg)
    swatches = [e for e in root.iter() if e.tag.endswith("rect") and e.get("width") == "40" and e.get("height") == "10"]
    words = {}
    for swatch in swatches:
        below = [
            t for t in root.iter()
            if t.tag.endswith("text") and t.get("x") == swatch.get("x") and t.get("y") == str(int(swatch.get("y") or 0) + 22)
        ]
        words["".join(t.text or "" for t in below)] = str(swatch.get("fill"))
    return words


EVEN = {"fail": 50, "ok": 50}
MORE, FEWER = {"fail": 90, "ok": 10}, {"fail": 10, "ok": 90}


@pytest.mark.parametrize("event", ["fail", "ok"])
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_picture_of_one_axis_says_which_colour_is_better(event: str, theme: str, tmp_path: Path) -> None:
    key = _report(tmp_path, {"x": EVEN, "y": EVEN}, {"x": MORE, "y": FEWER}, "--event", event, "--theme", theme)
    assert key == {"better": BETTER, "worse": WORSE}


@pytest.mark.parametrize("event", ["fail", "ok"])
@pytest.mark.parametrize(("after", "said"), [(MORE, {"worse"}), (FEWER, {"better"}), (EVEN, {"same"})])
def test_the_key_has_each_side_a_condition_is_painted_in(after: Any, said: set[str], event: str, tmp_path: Path) -> None:
    assert set(_report(tmp_path, {"x": EVEN, "y": EVEN}, {"x": after, "y": after}, "--event", event)) == said


def test_an_event_declared_neither_has_no_better_colour(tmp_path: Path) -> None:
    key = _report(tmp_path, {"x": EVEN, "y": EVEN}, {"x": MORE, "y": FEWER}, "--event", "fail", declared=(NO_KIND, NO_KIND))
    assert set(key) == {"lower", "higher"} and not {BETTER, WORSE} & set(key.values())


def test_the_key_stands_clear_of_the_words_under_the_picture(tmp_path: Path) -> None:
    _report(tmp_path, {"x": EVEN, "y": {"ok": 100}}, {"x": MORE, "y": {"ok": 100}}, "--event", "fail")
    root = ET.fromstring((tmp_path / "out" / "heatmap.svg").read_text(encoding="utf-8"))
    texts = [(float(t.get("y") or 0), t.text or "") for t in root.iter() if t.tag.endswith("text")]
    (key,) = [y for y, text in texts if text == "worse"]
    assert "both 0% / both 100%" in [text for y, text in texts if y == key]
    (axis,) = [y for y, text in texts if text == "case (rows)"]
    (caption,) = [y for y, text in texts if text.startswith("point = delta")]
    assert axis + 9 <= key - 22 and key + 9 <= caption


# ---------- the limits, each way ----------

#: ``rare``: a rise could be caught and no fall. ``never``: none to begin with, and flagged worse.
BEFORE = {"rare": {"fail": 3, "ok": 97}, "never": {"ok": 100}}
AFTER = {"rare": {"fail": 4, "ok": 96}, "never": {"fail": 40, "ok": 60}}


def _served(root: Path, monkeypatch: pytest.MonkeyPatch, *argv: str) -> str:
    held: list[str] = []
    monkeypatch.setattr(cli, "serve_page", lambda page, **_: held.append(page))
    done = prove(root, "serve", A, B, "--x", "case", "--event", "fail", *argv)
    assert done.code == 0, done.err
    return held[0]


def _rows(page: str) -> list[list[str]]:
    return [
        [unescape(re.sub("<[^>]+>", "", cell)) for cell in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
        for row in re.findall(r"<tr>(.*?)</tr>", page, re.S)
    ]


def test_the_served_cell_gives_the_rise_and_the_fall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _pair(tmp_path, BEFORE, AFTER)
    page = _served(tmp_path, monkeypatch)
    (block,) = re.findall(r'<script type="application/json" id="prove-cells">(.*?)</script>', page, re.S)
    limits = {cell["config"]["case"]: cell["limits"] for cell in json.loads(block).values()}
    assert re.fullmatch(r"rise \d+, fall: none detectable", limits["rare"]), limits
    assert re.fullmatch(r"rise \d+, fall: no room", limits["never"]), limits
    (opened,) = [row[1] for row in _rows(page) if row[0] == "MDE (pp)"]
    assert opened == limits["never"], "the worst condition is the one opened first"
    # The page's own script draws the same words when another condition is chosen.
    assert 'if (name === "mde") { shown = cell.limits; }' in page


def test_a_rejected_condition_gives_both_on_the_page_and_in_the_full_comparison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = {f"c{i}": {"ok": 100} for i in range(4)}
    after = {f"c{i}": {"fail": 40, "ok": 60} for i in range(4)}
    _pair(tmp_path, before, after)
    full = prove(tmp_path, "diff", A, B, "--event", "fail", "--full")
    named = [line for line in full.out.splitlines() if re.match(r"    case=c\d  fail: delta", line)]
    assert len(named) == 4, full.out[-3000:]
    assert all(re.search(r"MDE rise 0\.\d{3}, fall: no room$", line) for line in named), named
    rows = [row for row in _rows(_served(tmp_path, monkeypatch)) if re.fullmatch(r"case=c\d", row[0]) and row[1] == "fail"]
    assert len(rows) == 4 and all(re.fullmatch(r"rise \d+pp, fall: no room", row[-1]) for row in rows), rows


# ---------- the test, in words ----------


@pytest.mark.parametrize(("method", "named"), [
    ("mcnemar_bh", "paired test on shared seeds (McNemar)"),
    ("fisher_bh", "two separate samples (Fisher)"),
    ("logrank_bh", "time to the event (log-rank); it tests the cause-specific hazard"),
])
def test_the_served_page_names_the_test_as_every_other_page_does(
    method: str, named: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pair(tmp_path, BEFORE, AFTER)
    page = _served(tmp_path, monkeypatch, "--method", method)
    line = f"({named}; flags by Benjamini-Hochberg, q 0.05 over 2 tests)"
    seen = re.sub(r"<script.*?</script>", "", page, flags=re.S)
    result = seen[seen.index("<h2>Result</h2>"):seen.index("<h2>Honesty</h2>")]
    assert line in result
    figure = seen[seen.index('id="pl-figure"'):]
    assert "Benjamini-Hochberg" in figure and "aalen_johansen" not in page
    # The document keeps its line.
    document = strict(prove(tmp_path, "serve", A, B, "--x", "case", "--event", "fail", "--method", method, "--json").out)
    assert document["headline"].splitlines()[1].startswith(f"(aalen_johansen + {method}")
    assert "aalen_johansen" in document["heatmap_svg"]
