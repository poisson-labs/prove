"""What a comparison says beside its word, held to what the word rests on.

**The gate's counts.** ``check``'s first line counts the conditions the gate read, the ones that hold
at the family-wise level. Conditions flagged only at the false discovery rate are counted after them
and said not to fail the gate. When the two agree the line says nothing of flags.

**What was left out.** ``diff`` and ``report`` count and name every condition they did not compare
under its reason, in the words ``check`` uses. ``n_not_comparable``, the word and the exit code are
as they were.

**A condition with no pair.** Under the paired test, a condition whose replicates never have an
outcome in both runs cannot be read. The gate fails on it, names it and gives ``no_pairs`` in
``failed_for``; ``report``, ``serve`` and ``--save`` print it as not compared.

**The rates beside the word.** Under the paired test every page shows the matched pairs' shares,
whose difference is the change. ``rate_a`` and ``rate_b`` stay each run's rate over every episode.

**The limit.** It is the change caught 4 times in 5. No surface says a smaller one cannot be seen.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from lc_support import A_ID, B_ID, EVENT, FAIL_ON, HORIZON, Cells, Part, Result, arm, prove, strict, write_pair, write_run
from poisson_prove.store import Store

REPO = Path(__file__).resolve().parents[1]
FELL = f"{EVENT}:failure"
HELD = arm(100, 10)
DEAD = arm(100, errored=100)


def _ends(*parts: tuple[int, str | None]) -> list[Part]:
    """Episodes in replicate order: how many, and how each ended (None: it errored)."""
    return [(n, end, HORIZON if end == "ok" else 1.0) for n, end in parts]


def _run(root: Path, verb: str, *more: str) -> Result:
    return prove(root, verb, A_ID, B_ID, "--event", FELL, *more)


def _check(root: Path, *more: str) -> tuple[Result, dict[str, Any]]:
    text, doc = _run(root, "check", *more), strict(_run(root, "check", *more, "--json").out)
    assert text.out.splitlines()[0] == f"{doc['verdict']}  {doc['sentence']}"
    return text, doc


def _line(text: str, label: str) -> str | None:
    found = [line.strip() for line in text.splitlines() if line.strip().startswith(f"{label}  ")]
    assert len(found) <= 1, found
    return found[0].removeprefix(label).strip() if found else None


# ---------- the gate's counts ----------

NOT_COUNTED = "flagged at the false discovery rate but not counted at the family-wise level, which does not fail the gate"


def _nine(root: Path, more: Cells | None = None, after: Cells | None = None) -> Path:
    a = {f"c{i}": arm(400, 40) for i in range(9)}
    b = {f"c{i}": arm(400, 60) for i in range(9)}
    return write_pair(root, {**a, **(more or {})}, {**b, **(after or {})})


def test_check_counts_what_the_gate_counted_and_says_what_was_only_flagged(tmp_path: Path) -> None:
    text, doc = _check(_nine(tmp_path / "store"))
    event = doc["by_event"][EVENT]
    assert (event["n_worse"], event["n_holm_worse"]) == (9, 0), "nine flagged and none counted"
    assert (text.code, doc["passed"]) == (0, True)
    first = text.out.splitlines()[0]
    assert first.startswith(f"passed  {EVENT}: 0 worse, 0 safer in 9 conditions; fail on worse"), first
    assert f"; {NOT_COUNTED}: {EVENT} 9 worse (two separate samples)" in first, first


def test_check_counts_the_condition_it_failed_in_apart_from_those_only_flagged(tmp_path: Path) -> None:
    root = _nine(tmp_path / "store", {"moved": arm(400, 40)}, {"moved": arm(400, 200)})
    text, doc = _check(root)
    event = doc["by_event"][EVENT]
    assert (event["n_worse"], event["n_holm_worse"]) == (10, 1)
    first = text.out.splitlines()[0]
    assert text.code == 4 and first.startswith(f"failed  {EVENT}: 1 worse, 0 safer in 10 conditions; fail on worse"), first
    assert "failed in cell moved;" in first and f"{NOT_COUNTED}: {EVENT} 9 worse" in first, first


@pytest.mark.parametrize("fail_on", FAIL_ON)
def test_check_says_nothing_of_flags_when_every_flag_counted(fail_on: str, tmp_path: Path) -> None:
    root = write_pair(tmp_path / "store", {"x": arm(100, 10), "y": HELD}, {"x": arm(100, 60), "y": HELD})
    text, doc = _check(root, "--fail-on", fail_on)
    assert "flagged" not in text.out.splitlines()[0]
    assert doc["sentence"].startswith(f"{EVENT}: 1 worse, 0 safer in 2 conditions; fail on {fail_on}")


def test_check_counts_in_direction_words_for_an_event_of_no_known_kind(tmp_path: Path) -> None:
    ran = prove(_nine(tmp_path / "store"), "check", A_ID, B_ID, "--event", EVENT, "--fail-on", "higher")
    first = ran.out.splitlines()[0]
    assert ran.code == 0 and first.startswith(f"passed  {EVENT}: 0 higher, 0 lower in 9 conditions"), first
    assert f"{NOT_COUNTED}: {EVENT} 9 higher" in first, first


# ---------- what was left out ----------

#: Each cause to the first run's and the second's episodes of ``x``, and how it is named.
LEFT_OUT: dict[str, tuple[Cells, Cells, str]] = {
    "only_a": ({"x": HELD}, {}, "1 condition only the first run has: cell x"),
    "only_b": ({}, {"x": HELD}, "1 condition only the second run has: cell x"),
    "no_outcome_a": ({"x": DEAD}, {"x": HELD}, "1 condition with no outcome in the first run: cell x"),
    "no_outcome_b": ({"x": HELD}, {"x": DEAD}, "1 condition with no outcome in the second run: cell x"),
    "no_outcome_both": ({"x": DEAD}, {"x": DEAD}, "1 condition with no outcome in either run: cell x"),
}


@pytest.mark.parametrize("cause", list(LEFT_OUT))
def test_diff_and_report_name_the_condition_they_left_out_and_why(cause: str, tmp_path: Path) -> None:
    a, b, words = LEFT_OUT[cause]
    kept = {"held": HELD, "also": HELD}
    root = write_pair(tmp_path / "store", {**kept, **a}, {**kept, **b}, shared=True)
    ran = _run(root, "diff")
    assert ran.code == 0 and _line(ran.out, "not compared") == words, ran.out
    doc = strict(_run(root, "diff", "--json").out)
    assert [row["cause"] for row in doc["coverage"] if not row["comparable"]] == [cause]
    assert doc["n_not_comparable"] == (0 if cause == "no_outcome_both" else 1)
    assert words in _check(root)[1]["sentence"], "check names it in the same words"
    out = tmp_path / "report"
    assert _run(root, "report", "--x", "cell", "--out", str(out)).code == 0
    assert f"\nnot compared: {words}\n" in (out / "report.md").read_text(encoding="utf-8")
    assert f"not compared: {words}" in (out / "receipt.html").read_text(encoding="utf-8")


def test_diff_names_every_condition_under_its_reason(tmp_path: Path) -> None:
    a = {"held": HELD, "gone 1": HELD, "gone 2": HELD, "dead": DEAD}
    b = {"held": HELD, "new": HELD, "dead": DEAD}
    line = _line(_run(write_pair(tmp_path / "store", a, b, shared=True), "diff").out, "not compared")
    assert line == (
        "2 conditions only the first run has: cell gone 1, cell gone 2; 1 condition with no outcome in "
        "either run: cell dead; 1 condition only the second run has: cell new"
    )


def test_diff_and_report_say_nothing_of_it_when_every_condition_was_compared(tmp_path: Path) -> None:
    root = write_pair(tmp_path / "store", {"x": HELD, "y": HELD}, {"x": HELD, "y": HELD}, shared=True)
    assert _line(_run(root, "diff").out, "not compared") is None
    assert _run(root, "report", "--x", "cell", "--out", str(tmp_path / "report")).code == 0
    assert "not compared:" not in (tmp_path / "report" / "report.md").read_text(encoding="utf-8")


def test_the_report_counts_a_condition_errored_in_both_runs_among_those_not_compared(tmp_path: Path) -> None:
    moved_a, moved_b = arm(100), arm(100, 80)
    a, b = {"x": moved_a, "y": moved_a, "dead": DEAD}, {"x": moved_b, "y": moved_b, "dead": DEAD}
    root = write_pair(tmp_path / "store", a, b, shared=True)
    page = strict(_run(root, "serve", "--x", "cell", "--json").out)
    said = "All 2 compared conditions moved significantly; 1 were not compared."
    assert page["panels"][0]["honesty"].splitlines()[0] == said
    assert page["summary"]["events"][0]["limit"]["line"] == said


# ---------- a condition with no pair ----------

FIRST_HALF = _ends((50, "ok"), (50, None))
SECOND_HALF = _ends((50, None), (50, EVENT))
NO_PAIR = "1 condition with no replicate that has an outcome in both runs: cell x"


@pytest.fixture
def unpaired(tmp_path: Path) -> Path:
    return write_pair(
        tmp_path / "store", {"held": HELD, "x": FIRST_HALF}, {"held": HELD, "x": SECOND_HALF}, shared=True
    )


@pytest.mark.parametrize("fail_on", FAIL_ON)
def test_the_gate_fails_on_a_condition_whose_runs_share_no_pair(fail_on: str, unpaired: Path) -> None:
    text, doc = _check(unpaired, "--fail-on", fail_on)
    (cell,) = [c for c in doc["by_event"][EVENT]["cells"] if c["config"] == {"cell": "x"}]
    assert (cell["pairs"], cell["events_a"], cell["events_b"]) == (0, 0, 50)
    assert (text.code, doc["passed"], doc["failed_for"]) == (4, False, ["no_pairs"])
    assert f"; failed for {NO_PAIR}" in doc["sentence"], doc["sentence"]


def test_the_gate_passes_the_same_runs_read_as_two_samples_when_nothing_changed(tmp_path: Path) -> None:
    b = _ends((50, None), (50, "ok"))
    root = write_pair(tmp_path / "store", {"held": HELD, "x": FIRST_HALF}, {"held": HELD, "x": b}, shared=True)
    assert _check(root)[1]["failed_for"] == ["no_pairs"]
    assert _check(root, "--method", "fisher_bh")[1]["failed_for"] == []


def test_one_shared_pair_is_enough_to_read_a_condition(tmp_path: Path) -> None:
    b = _ends((49, None), (51, "ok"))
    root = write_pair(tmp_path / "store", {"held": HELD, "x": FIRST_HALF}, {"held": HELD, "x": b}, shared=True)
    assert _check(root)[1]["failed_for"] == []


def test_every_reason_the_gate_failed_for_is_given_in_order(tmp_path: Path) -> None:
    a = {"moved": arm(100, 10), "off": HELD, "x": FIRST_HALF}
    b = {"moved": arm(100, 70), "off": DEAD, "x": SECOND_HALF}
    doc = _check(write_pair(tmp_path / "store", a, b, shared=True))[1]
    assert doc["failed_for"] == ["change", "no_outcome", "no_pairs"]


def test_every_surface_prints_a_condition_with_no_pair_as_not_compared(unpaired: Path, tmp_path: Path) -> None:
    ran = _run(unpaired, "diff")
    assert ran.code == 0 and _line(ran.out, "not compared") == NO_PAIR
    out = tmp_path / "report"
    ran = _run(unpaired, "report", "--x", "cell", "--out", str(out))
    assert ran.code == 0, ran.err
    assert f"not compared: {NO_PAIR}" in (out / "report.md").read_text(encoding="utf-8")
    ran = _run(unpaired, "serve", "--x", "cell", "--json")
    assert ran.code == 0, ran.err
    (panel,) = strict(ran.out)["panels"]
    (row,) = [r for r in panel["worst_rows"] if r[0] == "x"]
    assert row[2:5] == ["none", "none", "0.0"], row


@pytest.mark.parametrize("verb", ["diff", "check"])
def test_a_comparison_with_a_condition_that_has_no_pair_is_saved_and_has_its_pages(verb: str, unpaired: Path) -> None:
    ran = _run(unpaired, verb, "--save")
    assert ran.code == (0 if verb == "diff" else 4), ran.err
    if verb == "check":
        return
    ran = prove(unpaired, "ui")
    assert ran.code == 0, ran.err
    pages = [p.read_text(encoding="utf-8") for p in (unpaired / ".poisson" / "ui").rglob("*.html")]
    assert any("not compared, since no replicate has an outcome in both runs" in page for page in pages)


# ---------- the rates beside the word ----------


@pytest.fixture
def errored(tmp_path: Path) -> Path:
    """220 pairs of ``x``; the second run errored on all 18 of the first run's failures and on two
    more, and failed on 10 others. The pairs went from 0 to 10 of 200 while the rates over every
    episode fell from 18 of 220 to 10 of 200."""
    a = {"x": _ends((18, EVENT), (202, "ok")), "y": arm(220)}
    b = {"x": _ends((20, None), (10, EVENT), (190, "ok")), "y": arm(220)}
    return write_pair(tmp_path / "store", a, b, shared=True)


def test_the_page_shows_the_shares_the_paired_test_compared(errored: Path) -> None:
    page = strict(_run(errored, "serve", "--x", "cell", "--json").out)
    (row,) = page["summary"]["events"][0]["worse"]
    assert (row["before"], row["after"], row["change"]) == ("0.0", "5.0", "5.0")
    assert f"{EVENT} was 0.0% of the matched pairs and is now 5.0%, a rise of 5.0 percentage points" in row["line"]
    (panel,) = page["panels"]
    at = {name: panel["worst_header"].index(f"{name} (pp)") for name in ("share_a", "share_b", "delta")}
    (worst,) = [r for r in panel["worst_rows"] if r[0] == "x"]
    assert [worst[at[name]] for name in at] == ["0.0", "5.0", "5.0"]
    assert page["view"]["sign_convention"] == "delta = share_b - share_a, over the matched pairs"
    (cell,) = [c for c in panel["cells"] if c["config"] == {"cell": "x"}]
    assert (cell["text"]["rate_a"], cell["text"]["rate_b"]) == ("8.2", "5.0"), "each run's own rates are kept"
    assert (cell["text"]["share_a"], cell["text"]["share_b"]) == ("0.0", "5.0")


def test_the_promised_rates_stay_each_runs_over_every_episode(errored: Path) -> None:
    for verb in ("diff", "check"):
        doc = strict(_run(errored, verb, "--json").out)
        (cell,) = [c for c in doc["by_event"][EVENT]["cells"] if c["config"] == {"cell": "x"}]
        assert (cell["rate_a"], cell["rate_b"]) == (pytest.approx(18 / 220), pytest.approx(10 / 200))
        assert (cell["share_a"]["value"], cell["share_b"]["value"], cell["delta"]) == (0.0, 0.05, pytest.approx(0.05))


def test_the_report_shows_the_shares_the_paired_test_compared(errored: Path, tmp_path: Path) -> None:
    out = tmp_path / "report"
    assert _run(errored, "report", "--x", "cell", "--out", str(out)).code == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert re.search(r"\| x \| 220/200 \| 0\.0+ \| (5\.0|0\.050) \| ", text), text
    assert "rate_a" not in text and "share_a" in text
    assert f"{EVENT}: share of matched pairs' runs that ended in {EVENT}" in text


def test_runs_with_no_errored_episode_read_as_they_did(tmp_path: Path) -> None:
    root = write_pair(tmp_path / "store", {"x": arm(100), "y": HELD}, {"x": arm(100, 60), "y": HELD}, shared=True)
    page = strict(_run(root, "serve", "--x", "cell", "--json").out)
    assert page["view"]["sign_convention"] == "delta = rate_b - rate_a"
    assert "rate_a (pp)" in page["panels"][0]["worst_header"]
    assert all("share_a" not in cell["text"] for cell in page["panels"][0]["cells"])
    assert "of trials and is now 60.0%" in page["summary"]["events"][0]["worse"][0]["line"]


def test_the_recipes_comment_shows_the_shares_the_paired_test_compared(errored: Path, tmp_path: Path) -> None:
    guide = (REPO / "docs" / "recipes" / "in-ci.md").read_text(encoding="utf-8")
    script = re.search(r"<!-- docs-check: file make_comment\.py -->\n```python\n(.*?)```", guide, re.S)
    assert script is not None
    (tmp_path / "make_comment.py").write_text(script.group(1), encoding="utf-8")
    (tmp_path / "check.json").write_text(_run(errored, "check", "--json").out, encoding="utf-8")
    ran = subprocess.run(
        [sys.executable, "make_comment.py", "check.json"], cwd=tmp_path, capture_output=True, text=True, timeout=60
    )
    assert ran.returncode == 0, ran.stderr
    assert f"| {EVENT} | cell x | 0% | 5% | worse |" in ran.stdout, ran.stdout


# ---------- the limit ----------

#: Words that make the limit a wall: that a smaller change cannot be seen, or that none is there.
WALL = re.compile(
    r"could only have seen|cannot tell a change from none|can only detect|honest claim only above|"
    r"could not have (seen|shown)", re.I
)


def _pages(root: Path, out: Path) -> list[str]:
    assert _run(root, "report", "--x", "cell", "--out", str(out)).code == 0
    assert _run(root, "diff", "--save").code == 0
    assert prove(root, "ui").code == 0
    ui = [p.read_text(encoding="utf-8") for p in sorted((root / ".poisson" / "ui").rglob("*.html"))]
    page = _run(root, "serve", "--x", "cell", "--json").out
    return [(out / "report.md").read_text(encoding="utf-8"), _run(root, "diff").out, page, *ui]


@pytest.mark.parametrize("n", [12, 200], ids=["too small to tell", "sensitive enough"])
def test_no_surface_words_the_limit_as_a_wall(n: int, tmp_path: Path) -> None:
    held = arm(n, n // 5)
    root = write_pair(tmp_path / "store", {"x": held, "y": held}, {"x": held, "y": held}, shared=True)
    for text in _pages(root, tmp_path / "report"):
        assert not WALL.search(text), WALL.search(text)
    page = strict(_run(root, "serve", "--x", "cell", "--json").out)
    line = page["summary"]["events"][0]["limit"]["line"]
    assert re.search(r"would have caught a (rise|fall) of \d+pp or more at least 4 times in 5", line), line
    assert "a smaller one less often" in line
    assert "a smaller one less often" in page["panels"][0]["honesty"].splitlines()[0]
    assert line.startswith("Too small to tell: ") == (n == 12)
    assert line.endswith("A change this run did not flag may still be there.") == (n == 12)


def test_no_help_or_guide_words_the_limit_as_a_wall() -> None:
    guides: Sequence[Path] = [REPO / "README.md", *(REPO / "docs").rglob("*.md"), *(REPO / "src").rglob("*.md")]
    found = {str(p.relative_to(REPO)): m.group() for p in guides if (m := WALL.search(p.read_text(encoding="utf-8")))}
    assert not found, found


def test_half_the_limit_is_caught_as_often_as_the_statistics_page_says() -> None:
    import numpy as np

    from poisson_prove._limits import fisher_limits, fisher_power, paired_limits, paired_power

    caught = []
    for n in (100, 194):
        for tests in (1, 9, 18):
            level, events = 0.05 / tests, round(n * 0.1)
            two, paired = fisher_limits(events, n, n, level, 0.8), paired_limits(events, n, level, 0.8)
            assert two.rise.value is not None and paired.rise.value is not None
            caught += [
                float(fisher_power(0.1, n, n, level, np.array([two.rise.value / 2]), True)[0]),
                float(paired_power(0.1, n, level, np.array([paired.rise.value / 2]), True)[0]),
            ]
    assert (round(100 * min(caught)), round(100 * max(caught))) == (16, 30), caught
    page = (REPO / "docs" / "concepts" / "what-the-statistics-claim.md").read_text(encoding="utf-8")
    assert "caught 16 to 30 times in 100" in " ".join(page.split())


def test_a_partial_first_run_is_named_in_diff_as_in_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "store"
    with monkeypatch.context() as stopped:
        stopped.setattr(Store, "mark_complete", lambda *_: None)
        write_run(root, A_ID, {"held": HELD}, salt="s")
    write_run(root, B_ID, {"held": HELD, "x": HELD}, salt="s", created_at="2026-10-20T10:01:00Z")
    words = "1 condition only the second run has while the first run is partial: cell x"
    assert _line(_run(root, "diff").out, "not compared") == words
    assert words in _check(root)[1]["sentence"]
