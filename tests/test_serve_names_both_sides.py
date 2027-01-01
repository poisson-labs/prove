"""The first screen of ``serve`` answers a trade: which condition got worse, and which got better.

**The defect.** It said ``1 got safer`` and never which; ``a fall of -32.0 percentage points``, whose
minus sign turns it round; that the events were ``given by --event, not inferred`` when none was; and
the method twice, one line under the other.

**What is pinned.** Each flagged condition is named, better and worse, on ``trade`` and on ``safer``; a
change is a rise or a fall of a number with no sign, whichever way its verdict goes; the events' line
says where they came from; and the method is said once.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from html import unescape
from pathlib import Path
from typing import Any

import pytest

from lc_support import prove, strict
from poisson_prove import _look, cli
from poisson_prove.diff import multi_diff
from poisson_prove.plain import build_summary
from poisson_prove.report import ReportSpec, build_multi_report
from poisson_prove.store import Store
from poisson_prove.trace import Declaration
from poisson_prove.tree import tree
from poisson_prove.viewer import build_structure, render_html
from test_check_gate import A, B, DECLARED, _pair

Cases = Mapping[str, Mapping[str | None, int]]
EVEN: Mapping[str | None, int] = {"fail": 40, "ok": 60}
GOOD: Mapping[str | None, int] = {"fail": 8, "ok": 92}
BAD: Mapping[str | None, int] = {"fail": 80, "ok": 20}
BEFORE: Cases = {"cancel": EVEN, "refund": EVEN, "other": EVEN}
AFTER: dict[str, Cases] = {
    "trade": {"cancel": GOOD, "refund": BAD, "other": EVEN},
    "safer": {"cancel": GOOD, "refund": EVEN, "other": EVEN},
    "worse": {"cancel": EVEN, "refund": BAD, "other": EVEN},
}
CANCEL_FAIL = "case=cancel: fail was 40.0% of trials and is now 8.0%, a fall of 32.0 percentage points. How sure: very sure"
CANCEL_OK = "case=cancel: ok was 60.0% of trials and is now 92.0%, a rise of 32.0 percentage points. How sure: very sure"
REFUND_FAIL = "case=refund: fail was 40.0% of trials and is now 80.0%, a rise of 40.0 percentage points. How sure: very sure"
REFUND_OK = "case=refund: ok was 60.0% of trials and is now 20.0%, a fall of 40.0 percentage points. How sure: very sure"


def _page(root: Path, monkeypatch: pytest.MonkeyPatch, *argv: str) -> str:
    """The page as the server would hold it, and nothing bound."""
    held: list[str] = []
    monkeypatch.setattr(cli, "serve_page", lambda page, **_: held.append(page))
    assert prove(root, "serve", A, B, "--x", "case", *argv).code == 0
    return held[0]


def _said(page: str) -> list[str]:
    """The paragraphs of the page down to its first table of statistics."""
    top = page[: page.index("<h2>Omnibus")]
    return [unescape(re.sub("<[^>]+>", "", p)) for p in re.findall(r"<p>(.*?)</p>", top, re.S)]


@pytest.mark.parametrize(
    ("word", "named"),
    [
        ("trade", [REFUND_FAIL, CANCEL_FAIL, REFUND_OK, CANCEL_OK]),
        ("safer", [CANCEL_FAIL, CANCEL_OK]),
        ("worse", [REFUND_FAIL, REFUND_OK]),
    ],
)
def test_every_flagged_condition_is_named_better_and_worse(
    word: str, named: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pair(tmp_path, BEFORE, AFTER[word])
    lines = _said(_page(tmp_path, monkeypatch))
    assert any(line.startswith(f"{word}  ") for line in lines), lines
    rows = [line for line in lines if line.startswith("case=")]
    assert len(rows) == len(named) and all(r.startswith(n) for r, n in zip(rows, named, strict=True)), rows
    # Each is a field of the document, in the list of its side.
    document = strict(prove(tmp_path, "serve", A, B, "--x", "case", "--json").out)
    events = document["summary"]["events"]
    assert [row["line"] for e in events for way in ("worse", "better") for row in e[way]] == rows
    assert {way: {r["where"] for e in events for r in e[way]} for way in ("worse", "better")} == {
        "worse": {"case=refund"} if word != "safer" else set(),
        "better": {"case=cancel"} if word != "worse" else set(),
    }


def test_an_outcome_declared_neither_has_its_falls_named_too(tmp_path: Path) -> None:
    kindless = Declaration(outcomes=("fail", "ok"))
    _pair(tmp_path, BEFORE, AFTER["trade"], (kindless, kindless))
    document = strict(prove(tmp_path, "serve", A, B, "--x", "case", "--event", "fail", "--json").out)
    (entry,) = document["summary"]["events"]
    assert [row["where"] for row in entry["worse"]] == ["case=refund"]
    (fell,) = entry["better"]
    assert fell["line"].startswith(CANCEL_FAIL)


def _panel(cells: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    return {
        "event": "fail", "kind": kind, "n_present": len(cells), "n_worse": len(cells), "n_safer": 0, "n_unchanged": 0,
        "cells": cells, "mde_unchanged": {"value": None, "text": None, "where": None},
    }


def _cell(name: str, delta: float) -> dict[str, Any]:
    text = {"rate_a": "50.0", "rate_b": f"{50 + 100 * delta:.1f}", "delta": f"{100 * delta:.1f}", "q": "1.00e-04"}
    return {"coords": name, "config_hash": name, "verdict": "worse", "delta": delta, "q": 1e-4, "mde": 0.1, "mde_note": None, "text": text}


def test_the_word_of_a_change_is_the_way_the_share_went_and_the_largest_comes_first() -> None:
    """A test that reads when each episode ended can call a condition worse whose share of failures
    fell, or stayed."""
    cells = [_cell("still", 0.0), _cell("fell", -0.01), _cell("rose", 0.2)]
    summary = build_summary(
        panels=[_panel(cells, "failure")], view={"top_n": 10}, diff={"q": 0.05, "unpaired_analysis": False},
        pair={"a": {"status": "complete"}, "b": {"status": "complete"}}, complement=None, trade_line=None,
    )
    lines = [row["line"] for row in summary["events"][0]["worse"]]
    assert [line.split(":")[0] for line in lines] == ["rose", "fell", "still"]
    assert [line.split("%, ")[1].split(". How")[0] for line in lines] == [
        "a rise of 20.0 percentage points", "a fall of 1.0 percentage points", "the same share",
    ]


def test_a_page_built_from_runs_that_declare_nothing_does_not_say_they_declared_its_events(tmp_path: Path) -> None:
    """No command gets here: each asks for the events of such runs. A page built in Python can."""
    _pair(tmp_path, BEFORE, AFTER["trade"], (None, None))
    store = Store(tmp_path)
    a, b = (store.read(run) for run in (A, B))
    of = {"manifest_a": store.manifest(A), "manifest_b": store.manifest(B)}
    multi = multi_diff(a, b, **of)
    assert multi.inferred and multi.non_event is not None
    with _look.rule10():
        structure = build_structure(
            build_multi_report(multi, ReportSpec(title="t", x_axis="case")), multi, tree=tree(a, b, multi, **of),
            rows_a=len(a), rows_b=len(b), tally_a=store.tally(A), tally_b=store.tally(B), store_root=str(tmp_path), **of,
        )
        page = render_html(structure)
    (line,) = re.findall(r"<p>(Events: .*?)</p>", page)
    assert "declared" not in line and "--event, not inferred" not in line, line
    assert line == f"Events: {', '.join(multi.events)} (every outcome but {multi.non_event}, the most frequent one; no --event was given)."


def test_the_events_line_says_where_the_events_came_from(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert DECLARED.failures == ("fail",) and DECLARED.successes == ("ok",)
    _pair(tmp_path, BEFORE, AFTER["trade"])
    given = "Events: fail (given by --event, not inferred)."
    assert given in _said(_page(tmp_path, monkeypatch, "--event", "fail"))
    lines = _said(_page(tmp_path, monkeypatch))
    assert "Events: fail, ok (the failures and successes the runs declared; no --event was given)." in lines
    assert not any("not inferred" in line for line in lines)


def test_the_method_is_said_once_at_the_top(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _pair(tmp_path, BEFORE, AFTER["trade"])
    lines = _said(_page(tmp_path, monkeypatch))
    said = [i for i, line in enumerate(lines) if line.lower().startswith("method: ")]
    assert said == [0] and lines[0] == "method: paired test on shared seeds (McNemar), the default for runs paired at sweep time"
