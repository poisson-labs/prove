"""A condition's name, and the counts beside it, on every face that prints them.

**One name each.** A condition is named by its values, and a value is printed whole where three
decimals would not read back as it: learning rates of 0.0001 and 0.0002 are two names, not
``lr 0.000`` twice. A value that three decimals do hold keeps that text.

**One function.** The tables, the lines under the verdict, the gate, the report, the pages, the
charts and the terminal app all take the name from ``_look.condition_words``, so one condition is not
``n 10,000`` in a table and ``n 10000`` in the line above it.

**A count of one.** It is followed by the singular: ``1 condition``, ``over 1 test``.
"""

from __future__ import annotations

import html
import json
import re
from itertools import product
from pathlib import Path

import pytest

from lc_support import A_ID, B_ID, EVENT, Cells, arm, prove, write_pair
from pf6_support import Session, drive
from poisson_prove import _facts, _look
from poisson_prove.core import _ops
from poisson_prove.diff import MixedCases, multi_diff
from poisson_prove.store import Store

RATES, SIZES = (0.0001, 0.0002, 0.5), (10000, 200)
CONFIGS = {f"{rate} {size}": {"lr": rate, "n": size} for rate, size in product(RATES, SIZES)}
NAMES = {f"lr {rate} · n {size}" for rate, size in product(("0.0001", "0.0002", "0.5"), ("10,000", "200"))}
NAMED = re.compile(r"\blr [^\s·]+ · n [^\s,;:.)<&\"]+(?:,\d{3})*[^\s,;:.)<&\"]*")


def _visible(markup: str) -> str:
    markup = re.sub(r"<(style|script)\b.*?</\1>", " ", markup, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _app(root: Path) -> str:
    async def look(session: Session) -> str:
        await session.wait_title("home")
        await session.press("enter")
        await session.wait_title("comparison")
        await session.press("t")
        await session.wait_title("conditions")
        return await session.read_through()

    _, shown = drive(look, cwd=root.parent, store=str(root), size=(180, 50))
    return str(shown)


def faces(root: Path, axes: tuple[str, ...], *, app: bool = True) -> dict[str, str]:
    """What each face prints of one comparison, by the face's name."""
    pair, event = (A_ID, B_ID), ("--event", f"{EVENT}:failure")
    shown = {
        "diff": prove(root, "diff", *pair, *event, "--save").out,
        "diff --full": prove(root, "diff", *pair, *event, "--full").out,
        "diff --methods all": prove(root, "diff", *pair, *event, "--methods", "all").out,
        "diff --method logrank_bh": prove(root, "diff", *pair, *event, "--method", "logrank_bh").out,
        "check": prove(root, "check", *pair, *event).out,
    }
    out = root.parent / "report"
    given = [word for option, axis in zip(("--x", "--y"), axes, strict=False) for word in (option, axis)]
    made = prove(root, "report", *pair, *event, *given, "--out", str(out))
    if made.code == 0:
        shown["report.md"] = (out / "report.md").read_text(encoding="utf-8")
        shown["receipt.html"] = _visible((out / "receipt.html").read_text(encoding="utf-8"))
        shown["serve"] = prove(root, "serve", *pair, *event, *given, "--json").out
    else:
        assert "0 free axes" in made.err, "a grid of one condition has no axis to draw"
    assert prove(root, "ui").code == 0
    for page in sorted((root / ".poisson" / "ui").rglob("*.html")):
        shown[str(page.relative_to(root))] = _visible(page.read_text(encoding="utf-8"))
    for chart in sorted(root.glob(".poisson/artifacts/comparison/*/charts/*.svg")):
        shown[chart.name] = _visible(chart.read_text(encoding="utf-8"))
    if app:
        shown["terminal app"] = _app(root)
    assert all(shown.values()), {name: len(text) for name, text in shown.items()}
    return shown


@pytest.fixture
def rates(tmp_path: Path) -> Path:
    """Six conditions. The small rates rise; one condition has no outcome in the second run and one
    lost a few episodes there, so that every line that names a condition is printed."""
    before = {name: arm(60, 6) for name in CONFIGS}
    after = {name: arm(60, 50 if config["lr"] < 0.001 else 6, stuck=6) for name, config in CONFIGS.items()}
    after["0.0002 200"], after["0.5 200"] = arm(60, errored=60), arm(60, 6, errored=9)
    return write_pair(tmp_path / "store", before, after, shared=True, configs=CONFIGS)


# ---------- the names ----------


def test_two_conditions_of_one_run_have_two_names_on_every_face(rates: Path) -> None:
    shown = faces(rates, ("lr", "n"))
    names = {face: set(NAMED.findall(text)) for face, text in shown.items()}
    assert {face: found - NAMES for face, found in names.items() if found - NAMES} == {}
    compared = NAMES - {"lr 0.0002 · n 200"}
    assert compared <= names["diff"], names
    # The app's table has the axes in its header and the values alone in its rows.
    values = set(re.findall(r"^[› ] (\d\S* · \d\S*) ", shown["terminal app"], re.M))
    assert values == {name.replace("lr ", "").replace("n ", "") for name in compared}, values
    (page,) = [found for face, found in names.items() if re.fullmatch(r"\.poisson/ui/comparisons/[0-9a-f]+\.html", face)]
    assert compared <= page and compared <= names["differences-fell.svg"], names
    gate = shown["check"].splitlines()[0]
    assert "failed in lr 0.0001 · n 10,000, lr 0.0002 · n 10,000, lr 0.0001 · n 200;" in gate, gate
    assert "failed for 1 condition with no outcome in the second run: lr 0.0002 · n 200" in gate, gate
    for label, face in (("fragility", "diff"), ("errors", "diff"), ("competing", "diff --method logrank_bh")):
        assert re.search(rf"^  {label}  .*lr \S+ · n \S+", shown[face], re.M), (label, shown[face])
    for face, text in shown.items():
        assert not re.search(r"\blr\b[^a-z0-9]{1,4}0\.000\b(?!\d)", text), face


def test_the_charts_axes_and_the_charts_table_tell_the_rates_apart(rates: Path) -> None:
    faces(rates, ("lr", "n"), app=False)
    (chart,) = rates.glob(".poisson/artifacts/comparison/*/charts/heatmap-fell.svg")
    (page,) = rates.glob(".poisson/ui/comparisons/*/heatmap-fell.html")
    drawn, listed = chart.read_text(encoding="utf-8"), page.read_text(encoding="utf-8")
    for column, anchor, values in ((1, "middle", {"0.0001", "0.0002", "0.5"}), (2, "end", {"10,000", "200"})):
        labels = re.findall(rf'class="dimt" text-anchor="{anchor}">([^<]*)</text>', drawn)
        cells = re.findall(rf'data-fact="/data/rows/\d+/{column}"[^>]*>([^<]*)<', listed)
        assert set(cells) == values and values <= set(labels), (anchor, cells, labels)


def test_every_face_takes_the_name_from_one_function(rates: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    whole = _look.axis_value
    monkeypatch.setattr(_look, "axis_value", lambda value: f"‹{whole(value)}›")
    for face, text in faces(rates, ("lr", "n")).items():
        own = [name for name in NAMED.findall(text) if name.count("‹") != 2]
        assert not own, (face, own)


def test_an_axis_named_as_a_measure_is_still_an_axis_in_the_charts_table(tmp_path: Path) -> None:
    levels = {"low": {"q": 0.0001}, "high": {"q": 0.0002}}
    root = write_pair(tmp_path / "store", dict.fromkeys(levels, arm(40)), dict.fromkeys(levels, arm(40, 30)), shared=True, configs=levels)
    faces(root, ("q",), app=False)
    (page,) = root.glob(".poisson/ui/comparisons/*/heatmap-fell.html")
    assert re.findall(r'data-fact="/data/rows/\d+/1"[^>]*>([^<]*)<', page.read_text(encoding="utf-8")) == ["0.0001", "0.0002"]


def test_the_reports_axes_tell_apart_two_numbers_alike_to_ten_digits(tmp_path: Path) -> None:
    doses = {"sum": {"dose": 0.1 + 0.2}, "whole": {"dose": 0.3}}
    root = write_pair(tmp_path / "store", dict.fromkeys(doses, arm(40)), {"sum": arm(40, 30), "whole": arm(40, 20)}, shared=True, configs=doses)
    shown = faces(root, ("dose",), app=False)
    assert "| 0.30000000000000004 | 40/40 |" in shown["report.md"] and "| 0.3 | 40/40 |" in shown["report.md"], shown["report.md"]
    assert {"dose 0.30000000000000004", "dose 0.3"} == set(re.findall(r"dose 0\.\d+", shown["differences-fell.svg"]))


def test_a_refusal_names_a_condition_in_those_words_too(rates: Path) -> None:
    frames = []
    for run_id in (A_ID, B_ID):
        frame = Store(rates).read(run_id)
        frame["case_id"] = [f"case {run_id[-1]}" if config == CONFIGS["0.0001 10000"] else None for config in frame["config"]]
        frames.append(frame)
    with pytest.raises(MixedCases, match=re.escape("condition lr 0.0001 · n 10,000 ran 2 cases (case a, case b)")):
        multi_diff(*frames, events=[EVENT])


def test_the_lines_and_the_tables_name_a_condition_in_the_same_words() -> None:
    for config in ({"n": 10000, "lr": 0.0001}, {"case": "a", "flag": True, "none": None}, {"rate": 5.0}):
        words = _look.condition_words(config)
        assert _ops.condition_text(config) == _facts.condition_text(config) == words
        assert _ops.condition_text(json.dumps(config)) == words


@pytest.mark.parametrize("value,text", [
    (0, "0"), (0.0, "0"), (5, "5"), (5.0, "5"), (10, "10"), (0.5, "0.5"), (0.55, "0.55"), (0.001, "0.001"), (0.123, "0.123"),
    (-0.25, "-0.25"), (1.5, "1.5"), (10000, "10,000"), (12345.5, "12345.5"), (True, "True"), (None, "None"), ("0.0001", "0.0001"),
    ("claude", "claude"),
])
def test_a_value_that_reads_back_keeps_its_text(value: object, text: str) -> None:
    assert _look.condition_words({"x": value}) == f"x {text}"


@pytest.mark.parametrize("value,text", [
    (0.0001, "0.0001"), (0.0002, "0.0002"), (-0.0004, "-0.0004"), (0.1234, "0.1234"), (0.1236, "0.1236"), (2.0001, "2.0001"),
    (12345.6789, "12345.6789"), (1 / 3, "0.3333333333333333"),
])
def test_a_value_that_does_not_is_printed_whole(value: float, text: str) -> None:
    assert _look.condition_words({"x": value}) == f"x {text}"


def test_no_two_numbers_share_a_text() -> None:
    numbers = {sign * digits * 10.0**power for sign in (1, -1) for digits in (1, 1.5, 1.2345, 9.99951) for power in range(-12, 13)}
    numbers |= {0.1 + 0.2, 0.3, 1 / 3, 0.333, 0.0}
    texts = {number: _look.condition_words({"x": number}).removeprefix("x ") for number in numbers}
    assert len(set(texts.values())) == len(numbers)
    assert [number for number, text in texts.items() if float(text.replace(",", "")) != number] == []


# ---------- a count of one ----------

COUNTED = (
    "axes|calls|cells|comparisons|conditions|episodes|errors|events|exchanges|families|files|groups|holes|links|outcomes|pairs|"
    "permutations|replicates|rollouts|rows|runs|shares|slots|steps|tests|units|values"
)
#: One of something in the plural, a word or two between them or none.
ONE_OF_MANY = re.compile(rf"(?<![\d.,/])1 (?:(?!of |in |over |to |and |or )[a-z-]+ ){{0,2}}(?:{COUNTED})\b|\b1 were\b|\b1 group resolve\b")


@pytest.mark.parametrize("before,after", [
    ({"x": arm(40)}, {"x": arm(40, 30)}),
    ({"x": arm(40)}, {"x": arm(40, 2, errored=1)}),
    ({"x": arm(1)}, {"x": arm(1, 1)}),
    ({"x": arm(40), "y": arm(40), "z": arm(40)}, {"x": arm(40, 30), "y": arm(40), "z": arm(40, errored=40)}),
], ids=["one that rose", "one that did not", "one episode", "one of each"])
def test_a_count_of_one_is_followed_by_the_singular_on_every_face(before: Cells, after: Cells, tmp_path: Path) -> None:
    root = write_pair(tmp_path / "store", before, after, shared=True)
    shown = faces(root, ("cell",), app=False)
    assert ("report.md" in shown) == (len(before) > 1)
    for face, text in shown.items():
        wrong = [text[max(0, m.start() - 40) : m.end() + 20] for m in ONE_OF_MANY.finditer(text)]
        assert not wrong, (face, wrong)


def test_the_count_of_a_word() -> None:
    assert [_look.counted(n, "condition") for n in (0, 1, 2, 1200)] == ["0 conditions", "1 condition", "2 conditions", "1,200 conditions"]
