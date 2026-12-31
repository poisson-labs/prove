"""A comparison whose declared success happened in neither run says so beside its verdict.

A declared outcome that no episode ended in is compared at a rate of 0 in both runs. For a failure
that is good news. For a success it means that nothing worked, before or after, and the verdict,
``no significant change`` or a gate that passed, reads as if all were well.

**What is pinned.**

- ``diff`` and ``check`` name each such success at the head of their first line, whichever outcomes
  were compared; the verdict's word and the exit code are what they were.
- A failure that never happened is not named, nor a success that one run had once.
- A comparison in which no run had any answer says that already, and says it once.
- No key is added to ``--json``: its ``sentence`` has the words.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from lc_support import prove, strict
from poisson_prove.trace import Declaration
from test_check_gate import A, B, _check, _pair

Ends = Mapping[str | None, int]
DECLARED = Declaration(outcomes=("api_error", "done", "fail", "ok"), failures=("fail",), successes=("done", "ok"))
BOTH = (DECLARED, DECLARED)
FAILED: Ends = {"fail": 100}
NEITHER = "no episode of either run ended in done or ok, which are successes"


def _pair_of(root: Path, a: Ends, b: Ends) -> Path:
    return _pair(root, {"x": a, "y": a}, {"x": b, "y": b}, BOTH)


def test_diff_says_it_beside_the_verdict_and_changes_neither_word_nor_exit(tmp_path: Path) -> None:
    _pair_of(tmp_path, FAILED, FAILED)
    text = prove(tmp_path, "diff", A, B)
    document = strict(prove(tmp_path, "diff", A, B, "--json").out)
    assert text.code == 0
    assert text.out.startswith(f"no significant change  {NEITHER}; "), text.out.splitlines()[0]
    assert document["verdict"] == "no significant change"
    assert document["sentence"].startswith(f"{NEITHER}; ")
    assert not any("succe" in key for key in document), sorted(document)


@pytest.mark.parametrize("event", ["ok", "fail"])
def test_the_gate_says_it_whichever_outcome_it_is_on_and_passes_as_it_did(event: str, tmp_path: Path) -> None:
    _pair_of(tmp_path, FAILED, FAILED)
    text, document = _check(tmp_path, event=event)
    assert (text.code, document["verdict"], document["failed_for"]) == (0, "passed", [])
    assert document["sentence"].startswith(f"{NEITHER}; {event}: "), document["sentence"]


@pytest.mark.parametrize("had", ["first", "second"])
def test_a_success_one_run_had_once_is_not_named_and_nor_is_a_failure_none_had(had: str, tmp_path: Path) -> None:
    once: Ends = {"fail": 99, "ok": 1}
    _pair_of(tmp_path / "once", *((once, FAILED) if had == "first" else (FAILED, once)))
    first = prove(tmp_path / "once", "diff", A, B).out.splitlines()[0]
    assert "no episode of either run ended in done, which is a success; " in first, first
    _pair_of(tmp_path / "flawless", {"ok": 50, "done": 50}, {"ok": 50, "done": 50})
    for argv in (("diff", A, B), ("check", A, B, "--event", "fail")):
        assert "no episode" not in prove(tmp_path / "flawless", *argv).out.splitlines()[0]


def test_a_success_given_on_the_command_line_counts_as_one(tmp_path: Path) -> None:
    """``--event done:success`` for runs that declare the outcome and not its kind."""
    kindless = Declaration(outcomes=("done", "fail"))
    _pair(tmp_path, {"x": FAILED}, {"x": FAILED}, (kindless, kindless))
    said = prove(tmp_path, "check", A, B, "--event", "done:success")
    assert said.code == 0 and "ended in done, which is a success; " in said.out.splitlines()[0], said
    said = prove(tmp_path, "check", A, B, "--event", "done", "--fail-on", "any")
    assert said.code == 0 and "no episode" not in said.out.splitlines()[0], said


def test_runs_with_no_answers_at_all_say_that_and_not_this_too(tmp_path: Path) -> None:
    _pair_of(tmp_path, {"api_error": 100}, {"api_error": 100})
    first = prove(tmp_path, "diff", A, B).out.splitlines()[0]
    assert "2 conditions with no answers in either run" in first
    assert "no episode of either run" not in first
