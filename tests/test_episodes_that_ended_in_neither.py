"""A comparison says how many episodes ended in an outcome declared neither a failure nor a success,
and which conditions have no outcome in a run, on its first line.

When a provider refuses most calls, an agent that catches the error ends those episodes in an outcome
such as ``api_error``, declared neither. It then gives few wrong answers, so a gate on the wrong ones
passes and reads ``safer``. The gate, its word and its exit code stay; the first line says it.

- ``check``, ``diff``, ``report`` and ``serve`` give each run's count, the outcomes and the totals.
- Said when the two runs differ in it, or when it is more than half of one. The same small numbers in
  both runs are no news.
- Read only where both runs declare a failure and a success, and not for an outcome that
  ``--event NAME:kind`` gives a kind.
- Not said again where every such episode is in a condition already named for having no answers.
- A sweep says its own run's when it is more than half of it.
- ``diff``'s first line names a condition whose every episode errored in a run, as ``check``'s does.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from io import StringIO
from pathlib import Path
from typing import Any


import pytest

from lc_support import prove, strict
from poisson_prove import cli
from poisson_prove.trace import Declaration
from test_check_gate import A, B, _check, _pair

Ends = Mapping[str | None, int]
DECLARED = Declaration(outcomes=("api_error", "escalated", "fail", "ok"), failures=("fail",), successes=("ok",))
BOTH = (DECLARED, DECLARED)
GOOD: Ends = {"fail": 60, "ok": 140}
REFUSED: Ends = {"api_error": 192, "ok": 7, "fail": 1}
SAID = "ended in neither a failure nor a success: "


def _pair_of(root: Path, a: Ends, b: Ends, declared: Any = BOTH) -> Path:
    return _pair(root, {name: a for name in "xyz"}, {name: b for name in "xyz"}, declared)


def _diff(root: Path, *more: str) -> str:
    """``diff``'s first line, which is its document's ``verdict`` and ``sentence``."""
    text = prove(root, "diff", A, B, *more)
    document = strict(prove(root, "diff", A, B, *more, "--json").out)
    assert text.code == 0, text
    first = text.out.splitlines()[0]
    assert first == f"{document['verdict']}  {document['sentence']}"
    return first


def test_a_gate_that_passes_on_few_answers_says_how_many_were_none(tmp_path: Path) -> None:
    _pair_of(tmp_path, GOOD, REFUSED)
    words = f"{SAID}0 of 600, then 576 of 600 (api_error)"
    text, document = _check(tmp_path)
    assert text.code == 0 and document["passed"] is True and document["failed_for"] == []
    assert document["sentence"].startswith(f"{words}; fail: 0 worse, 3 safer in 3 conditions; "), document["sentence"]
    assert _diff(tmp_path, "--event", "fail").startswith(f"safer  {words}; fail: 3 safer, 0 worse")


def test_the_gate_still_fails_as_it_did_and_says_it(tmp_path: Path) -> None:
    _pair_of(tmp_path, GOOD, REFUSED)
    text, document = _check(tmp_path, event="ok")
    assert text.code == 4 and document["failed_for"] == ["change"]
    assert f"{SAID}0 of 600, then 576 of 600 (api_error)" in document["sentence"]


@pytest.mark.parametrize(
    ("a", "b", "words"),
    [
        ({"api_error": 4, "ok": 196}, {"api_error": 4, "ok": 196}, None),
        ({"api_error": 4, "ok": 196}, {"api_error": 5, "ok": 195}, "12 of 600, then 15 of 600 (api_error)"),
        ({"api_error": 2, "ok": 98}, {"api_error": 4, "ok": 196}, None),
        ({"api_error": 100, "ok": 100}, {"api_error": 100, "ok": 100}, None),
        ({"api_error": 101, "ok": 99}, {"api_error": 101, "ok": 99}, "303 of 600, then 303 of 600 (api_error)"),
        (
            {"api_error": 4, "ok": 196},
            {"escalated": 4, "ok": 196},
            "12 of 600 (api_error 12), then 12 of 600 (escalated 12)",
        ),
        (
            {"ok": 200},
            {"escalated": 4, "api_error": 90, "ok": 100, None: 6},
            "0 of 600, then 282 of 600 (api_error 270, escalated 12)",
        ),
    ],
    ids=["equal-small", "differs", "equal-shares", "half", "more-than-half", "another-outcome", "two-outcomes"],
)
def test_it_is_said_when_the_runs_differ_or_most_of_one_ended_so(
    tmp_path: Path, a: Ends, b: Ends, words: str | None
) -> None:
    _pair_of(tmp_path, a, b)
    for line in (_diff(tmp_path, "--event", "ok"), _check(tmp_path, event="ok")[1]["sentence"]):
        assert (SAID in line) == (words is not None), line
        assert words is None or f"{SAID}{words}; " in line, line


FAILURES_ONLY = Declaration(failures=("fail",))


@pytest.mark.parametrize("declared", [(None, None), (FAILURES_ONLY, FAILURES_ONLY), (DECLARED, FAILURES_ONLY)], ids=["nothing", "failures", "one-run"])
def test_runs_that_do_not_both_declare_a_failure_and_a_success_say_nothing(tmp_path: Path, declared: Any) -> None:
    _pair_of(tmp_path, GOOD, REFUSED, declared)
    assert SAID not in _diff(tmp_path, "--event", "fail:failure")


def test_an_outcome_given_a_kind_is_not_neither(tmp_path: Path) -> None:
    _pair_of(tmp_path, GOOD, REFUSED)
    assert SAID not in _diff(tmp_path, "--event", "api_error:failure")
    assert SAID in _diff(tmp_path, "--event", "api_error")


def test_a_condition_named_for_its_missing_answers_is_not_counted_again(tmp_path: Path) -> None:
    dead: Ends = {"api_error": 200}
    _pair(tmp_path, {"x": GOOD, "y": GOOD}, {"x": GOOD, "y": dead}, BOTH)
    line = _check(tmp_path)[1]["sentence"]
    assert "all 200 ended in api_error" in line and SAID not in line
    other = tmp_path / "other"
    _pair(other, {"x": GOOD, "y": GOOD}, {"x": REFUSED, "y": dead}, BOTH)
    line = _check(other)[1]["sentence"]
    assert "all 200 ended in api_error" in line and f"{SAID}0 of 400, then 392 of 400 (api_error)" in line


def test_the_report_and_the_served_page_say_it_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = tmp_path / "store"
    _pair_of(store, GOOD, REFUSED)
    words = f"{SAID}0 of 600, then 576 of 600 (api_error)"
    done = prove(store, "report", A, B, "--x", "case", "--event", "fail", "--out", str(tmp_path / "out"))
    assert done.code == 0, done
    held: list[str] = []
    monkeypatch.setattr(cli, "serve_page", lambda page, **_: held.append(page))
    assert prove(store, "serve", A, B, "--x", "case", "--event", "fail").code == 0
    files = [(tmp_path / "out" / name).read_text(encoding="utf-8") for name in ("report.md", "receipt.html")]
    for text in (*files, held[0]):
        assert words in text


def test_an_outcomes_name_stays_on_the_line(tmp_path: Path) -> None:
    _pair_of(tmp_path, GOOD, {"two\nlines": 150, "ok": 50})
    assert f"{SAID}0 of 600, then 450 of 600 (two\\nlines)" in _diff(tmp_path, "--event", "fail")


# ---------- a condition with no outcome in a run ----------


@pytest.mark.parametrize("side", ["first", "second", "both"])
def test_diffs_first_line_names_a_condition_whose_every_episode_errored(tmp_path: Path, side: str) -> None:
    crashed: Ends = {None: 200}
    a = {"x": GOOD, "y": GOOD, "z": GOOD if side == "second" else crashed}
    b = {"x": GOOD, "y": GOOD, "z": GOOD if side == "first" else crashed}
    _pair(tmp_path, a, b, BOTH)
    where = "either run" if side == "both" else f"the {side} run"
    named = f"1 condition with no outcome in {where}: case z"
    line = _diff(tmp_path, "--event", "fail")
    assert line.split("  ", 1)[1].startswith(f"{named}; "), line
    assert f"failed for {named}" in _check(tmp_path)[1]["sentence"]


def test_a_condition_only_one_run_has_stays_off_the_first_line(tmp_path: Path) -> None:
    _pair(tmp_path, {"x": GOOD, "y": GOOD}, {"x": GOOD}, BOTH)
    line = _diff(tmp_path, "--event", "fail")
    assert "only the first run has" not in line


# ---------- the end of a sweep ----------

SPEC = """target_id = "agent"
target = "ends_in_neither:rollout"
t_unit = "steps"
replicates = 100

[axes.case]
type = "categorical"
values = ["x", "y"]

[declare]
failures = ["wrong"]
successes = ["correct"]
"""
ROLLOUT = """from poisson_prove import Episode

SEEN = {{"x": 0, "y": 0}}


def rollout(cfg, seed):
    SEEN[cfg["case"]] += 1
    return Episode(outcome="api_error" if SEEN[cfg["case"]] <= {refused} else "correct", t=1, horizon=1)
"""


@pytest.mark.parametrize(("refused", "said"), [(97, True), (51, True), (50, False), (3, False)])
def test_a_sweep_says_it_of_its_own_run_when_it_is_most_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refused: int, said: bool
) -> None:
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    (tmp_path / "ends_in_neither.py").write_text(ROLLOUT.format(refused=refused), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "ends_in_neither", raising=False)
    out, err = StringIO(), StringIO()
    code = cli.main(["sweep", "--max-mde", "1", "--yes"], stdout=out, stderr=err, stdin=StringIO())
    assert code == 0, (out.getvalue(), err.getvalue())
    note = f"note: {SAID}{2 * refused} of 200 (api_error)"
    assert (note in err.getvalue().splitlines()) == said, err.getvalue()
