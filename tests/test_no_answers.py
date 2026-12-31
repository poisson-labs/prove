"""A comparison of runs that never got an answer is not a pass, and every page that gives its word says so.

An *answer* is an episode that ended in an outcome its run declares a failure or a success. When a
model is switched off or a key is refused, an agent that catches the error ends every episode in an
outcome of the provider's, ``api_error`` say, which is declared neither. Both runs then hold no
``fail`` and no ``ok``, nothing moved between them, and until 0.7.6 ``check`` passed.

**What is pinned.**

- ``check`` fails, exit 4, when a condition it compares has no answer in one of the two runs or in
  both; each condition of each run is asked by itself. ``failed_for`` has ``no_answers``, and the line
  and the document name the run, the condition, the counts and the outcomes they ended in.
- A condition only the second run has is asked too, since nothing else would say that it broke.
- The rule is read for a run only where that run declares at least one failure and at least one
  success, and only for a gate on an outcome that run declares one of them.
- The comparison's word, its shares and its tests are what they were.
- The words are written once: ``diff``, ``report``, ``serve``, the dashboard, the terminal app and the
  end of a sweep all print the sentence ``check`` fails with.
- A sweep that ends with such a condition says how to look at it, before it says to sweep again:
  ``inspect``, of the outcome or the error most of those conditions' episodes ended in, once.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Mapping
from html import unescape
from pathlib import Path
from typing import Any

import pytest

from conftest import shared
from lc_support import prove, strict
from poisson_prove import core
from poisson_prove.trace import Declaration
from test_check_gate import A, B, _check, _pair, _write

DECLARED = Declaration(outcomes=("api_error", "fail", "ok"), failures=("fail",), successes=("ok",))
BOTH = (DECLARED, DECLARED)
HELD: Mapping[str | None, int] = {"fail": 10, "ok": 90}
DEAD: Mapping[str | None, int] = {"api_error": 100}
#: What a condition of a hundred dead episodes says of itself.
ALL_DEAD = "0 of 100 answers; all 100 ended in api_error"


def entry(run: str, case: str, outcomes: dict[str, int], no_outcome: int = 0) -> dict[str, Any]:
    from poisson_prove.store import config_hash

    config = {"case": case}
    return {
        "run": run, "config_hash": config_hash(config), "config": config,
        "episodes": sum(outcomes.values()) + no_outcome, "answers": 0, "outcomes": outcomes, "no_outcome": no_outcome,
    }


# ---------- the gate ----------


@pytest.mark.parametrize("event", ["fail", "ok"])
@pytest.mark.parametrize(
    ("before", "after", "clause", "found"),
    [
        (HELD, DEAD, f"2 conditions with no answers in the second run (in each, {ALL_DEAD}): case x, case y", "b"),
        (DEAD, HELD, f"2 conditions with no answers in the first run (in each, {ALL_DEAD}): case x, case y", "a"),
        (DEAD, DEAD, f"2 conditions with no answers in either run (in each, {ALL_DEAD}): case x, case y", "ab"),
    ],
    ids=["second", "first", "both"],
)
def test_the_gate_fails_when_no_episode_of_a_run_was_answered(
    before: Mapping[str | None, int], after: Mapping[str | None, int], clause: str, found: str, event: str, tmp_path: Path
) -> None:
    _pair(tmp_path, {"x": before, "y": before}, {"x": after, "y": after}, BOTH)
    text, document = _check(tmp_path, event=event)
    assert text.code == 4, text.out
    assert "no_answers" in document["failed_for"], document["failed_for"]
    assert document["passed"] is False and document["verdict"] == "failed"
    assert f"; failed for {clause}" in document["sentence"], document["sentence"]
    assert document["no_answers"] == [entry(run, case, {"api_error": 100}) for run in found for case in ("x", "y")]


def test_one_dead_condition_among_several_is_the_one_named(tmp_path: Path) -> None:
    """Each condition is asked by itself: one dead model on a model axis is one dead condition."""
    _pair(tmp_path, {"x": HELD, "y": HELD, "z": HELD}, {"x": HELD, "y": DEAD, "z": HELD}, BOTH)
    text, document = _check(tmp_path)
    assert (text.code, document["failed_for"]) == (4, ["no_answers"]), document["sentence"]
    assert f"failed for 1 condition with no answers in the second run ({ALL_DEAD}): case y" in document["sentence"]
    assert "case x" not in document["sentence"] and "case z" not in document["sentence"]


def test_the_counts_name_every_way_the_episodes_ended_and_one_answer_is_enough(tmp_path: Path) -> None:
    mixed = {"api_error": 60, "blocked": 25, None: 15}
    _pair(tmp_path, {"x": HELD, "y": HELD}, {"x": mixed, "y": {"api_error": 99, "ok": 1}}, BOTH)
    text, document = _check(tmp_path)
    assert (text.code, document["failed_for"]) == (4, ["no_answers"]), document["sentence"]
    words = "0 of 100 answers; 60 ended in api_error, 25 ended in blocked, 15 with no outcome"
    assert f"1 condition with no answers in the second run ({words}): case x" in document["sentence"]
    assert document["no_answers"] == [entry("b", "x", {"api_error": 60, "blocked": 25}, 15)]


def test_a_dead_run_after_a_good_one_fails_whatever_fail_on_says(tmp_path: Path) -> None:
    """After one good sweep a dead agent has fewer failures, which reads safer; no ``--fail-on`` lets
    it pass, and a change it does name is still said beside it."""
    _pair(tmp_path, {"x": {"fail": 60, "ok": 40}}, {"x": DEAD}, BOTH)
    for fail_on, reasons in (("worse", ["no_answers"]), ("higher", ["no_answers"]), ("lower", ["change", "no_answers"])):
        text, document = _check(tmp_path, "--fail-on", fail_on)
        assert (text.code, document["failed_for"]) == (4, reasons), (fail_on, document["sentence"])
        assert document["comparison_verdict"] == "safer"


FAILURES_ALONE = Declaration(outcomes=("api_error", "fail", "ok"), failures=("fail",))


def test_the_rule_is_read_only_where_a_failure_and_a_success_are_declared(tmp_path: Path) -> None:
    """The same rows under four declarations. With failures alone nothing says which endings are
    answers, and neither does a run that declares nothing: both pass as they did."""
    codes = {}
    for name, declared in {
        "both kinds": DECLARED,
        "failures alone": FAILURES_ALONE,
        "successes alone": Declaration(outcomes=("api_error", "fail", "ok"), successes=("ok",)),
        "nothing": None,
    }.items():
        root = _pair(tmp_path / name, {"x": DEAD}, {"x": DEAD}, (declared, declared))
        event = "ok" if name == "successes alone" else "fail:failure"
        text = prove(root, "check", A, B, "--event", event, "--json")
        # An event no run declares or holds is refused, so a run that declares nothing is asked for its own.
        if declared is None:
            text = prove(root, "check", A, B, "--event", "api_error", "--fail-on", "any", "--json")
        codes[name] = (text.code, strict(text.out)["failed_for"])
    assert codes == {
        "both kinds": (4, ["no_answers"]), "failures alone": (0, []), "successes alone": (0, []), "nothing": (0, []),
    }


def test_each_run_is_read_by_its_own_declaration(tmp_path: Path) -> None:
    """The first run declares failures alone, so nothing is said of it; the second declares both."""
    _pair(tmp_path, {"x": DEAD}, {"x": DEAD}, (FAILURES_ALONE, DECLARED))
    text, document = _check(tmp_path)
    assert text.code == 4, text.out
    assert [row["run"] for row in document["no_answers"]] == ["b"]


def test_a_gate_on_an_outcome_declared_neither_is_not_failed_by_it(tmp_path: Path) -> None:
    """``api_error`` is what every episode ended in, so a gate on it has all it reads. Named beside a
    declared outcome, the declared one is still asked for answers."""
    _pair(tmp_path, {"x": DEAD}, {"x": DEAD}, BOTH)
    alone = _check(tmp_path, "--fail-on", "any", event="api_error")
    kinded = _check(tmp_path, event="api_error:failure")
    beside = _check(tmp_path, "--fail-on", "any", "--event", "fail", event="api_error")
    assert [(text.code, document["failed_for"]) for text, document in (alone, kinded, beside)] == [
        (0, []), (0, []), (4, ["no_answers"]),
    ]
    assert "no_answers" not in alone[1] and "no answers" not in alone[1]["sentence"]


BOTH_FAILURES = Declaration(outcomes=("api_error", "fail", "ok"), failures=("api_error", "fail"), successes=("ok",))
GOOD: Mapping[str | None, int] = {"ok": 100}


@pytest.mark.parametrize(
    ("declared", "before", "after"),
    [
        ((DECLARED, BOTH_FAILURES), DEAD, GOOD),
        ((BOTH_FAILURES, DECLARED), GOOD, DEAD),
        ((Declaration(outcomes=("api_error", "fail", "ok"), failures=("api_error",)), DECLARED), DEAD, DEAD),
        ((DECLARED, Declaration(outcomes=("api_error", "fail", "ok"), failures=("api_error",))), DEAD, DEAD),
    ],
    ids=["the second declares it", "the first declares it", "the first declares it alone", "the second declares it alone"],
)
def test_a_gate_on_an_outcome_one_run_declares_asks_nothing_of_the_run_that_does_not(
    declared: tuple[Declaration, Declaration], before: Mapping[str | None, int], after: Mapping[str | None, int], tmp_path: Path
) -> None:
    """The two runs list the same outcomes and one of them alone declares ``api_error`` a failure. The
    run that does not has all a gate on ``api_error`` reads; its other outcomes are none of the gate's."""
    _pair(tmp_path, {"x": before}, {"x": after}, declared)
    # A change is what the gate is for: ``--fail-on lower`` or ``higher`` names the way it did not go.
    text, document = _check(tmp_path, "--fail-on", "higher" if after is GOOD else "lower", event="api_error")
    assert (text.code, document["failed_for"]) == (0, []), document["sentence"]
    assert "no_answers" not in document and "no answers" not in document["sentence"]


def test_a_run_that_declares_what_the_gate_reads_is_still_asked_when_the_other_does_not(tmp_path: Path) -> None:
    """``slow`` is a failure in the first run alone, and none of its episodes was an answer."""
    own = Declaration(outcomes=("api_error", "fail", "ok", "slow"), failures=("fail", "slow"), successes=("ok",))
    other = Declaration(outcomes=("api_error", "fail", "ok", "slow"), failures=("fail",), successes=("ok",))
    _pair(tmp_path, {"x": DEAD}, {"x": DEAD}, (own, other))
    text, document = _check(tmp_path, event="slow")
    assert (text.code, document["failed_for"]) == (4, ["no_answers"]), document["sentence"]
    assert [row["run"] for row in document["no_answers"]] == ["a"]


# ---------- a condition only the second run has ----------

NEW_DEAD = f"1 condition with no answers in the second run ({ALL_DEAD}): case y"
NOT_FAILED_BY = "not compared, which does not fail the gate"


def test_a_condition_only_the_second_run_has_fails_the_gate_when_it_has_no_answers(tmp_path: Path) -> None:
    _pair(tmp_path, {"x": HELD}, {"x": HELD, "y": DEAD}, BOTH)
    for fail_on in ("worse", "any"):
        text, document = _check(tmp_path, "--fail-on", fail_on)
        assert (text.code, document["failed_for"]) == (4, ["no_answers"]), document["sentence"]
        assert document["no_answers"] == [entry("b", "y", {"api_error": 100})]
        assert f"; failed for {NEW_DEAD}" in document["sentence"], document["sentence"]
        assert NOT_FAILED_BY not in document["sentence"], document["sentence"]
    from poisson_prove import compare

    result = compare.check(tmp_path, A, B, events=["fail"])
    assert (result.passed, result.failed_for) == (False, ("no_answers",))


def test_a_new_condition_with_one_answer_passes_as_it_did_beside_one_with_none(tmp_path: Path) -> None:
    answered: Mapping[str | None, int] = {"api_error": 99, "ok": 1}
    alone = _pair(tmp_path / "alone", {"x": HELD}, {"x": HELD, "z": answered}, BOTH)
    text, document = _check(alone)
    assert (text.code, document["failed_for"]) == (0, []), document["sentence"]
    assert document["sentence"].split("; ")[-1].startswith(f"{NOT_FAILED_BY}: 1 condition only the second run has: case z")
    beside = _pair(tmp_path / "beside", {"x": HELD}, {"x": HELD, "y": DEAD, "z": answered}, BOTH)
    text, document = _check(beside)
    assert (text.code, document["failed_for"]) == (4, ["no_answers"]), document["sentence"]
    assert NEW_DEAD in document["sentence"]
    assert f"{NOT_FAILED_BY}: 1 condition only the second run has: case z" in document["sentence"]


def test_a_new_condition_is_asked_for_answers_only_where_the_rule_is_read(tmp_path: Path) -> None:
    """Not for a gate on the outcome it ended in, nor of a run that declares failures alone; and one a
    partial first run may not have reached is lost, as it was, and is not said twice."""
    gate = _pair(tmp_path / "gate", {"x": HELD}, {"x": HELD, "y": DEAD}, BOTH)
    alone = _pair(tmp_path / "alone", {"x": HELD}, {"x": HELD, "y": DEAD}, (FAILURES_ALONE, FAILURES_ALONE))
    partial = _pair(tmp_path / "partial", {"x": HELD}, {"x": HELD, "y": DEAD}, BOTH, partial=A)
    found = [_check(gate, "--fail-on", "any", event="api_error"), _check(alone), _check(partial)]
    assert [(text.code, document["failed_for"]) for text, document in found] == [(0, []), (0, []), (4, ["no_outcome"])]
    assert all("no_answers" not in document for _, document in found)


def test_every_face_names_a_new_condition_with_no_answers_as_it_names_the_others(tmp_path: Path) -> None:
    root = _pair(tmp_path / "prove-runs", {"w": HELD, "x": HELD}, {"w": HELD, "x": HELD, "y": DEAD}, BOTH)
    first = prove(root, "diff", A, B).out.splitlines()[0]
    assert first.split("  ", 1)[1].startswith(f"{NEW_DEAD}; "), first
    out = tmp_path / "report"
    ran = prove(root, "report", A, B, "--x", "case", "--out", str(out))
    assert NEW_DEAD in ran.out and NEW_DEAD in (out / "report.md").read_text(encoding="utf-8"), ran.out
    served = strict(prove(root, "serve", A, B, "--x", "case", "--json").out)
    assert NEW_DEAD in served["summary"]["verdict_line"]
    opened = core.open_store(str(root))
    saved = core.save(opened, core.compare(opened, A, B))
    prove(root, "ui")
    assert NEW_DEAD in plain((root / ".poisson" / "ui" / "comparisons" / f"{saved.id}.html").read_text(encoding="utf-8"))


def test_the_terminal_app_names_a_new_condition_with_no_answers(tmp_path: Path) -> None:
    pytest.importorskip("textual")
    from pf6_support import drive
    from test_pf6_app import reach

    root = _pair(tmp_path / "prove-runs", {"w": HELD, "x": HELD}, {"w": HELD, "x": HELD, "y": DEAD}, BOTH)
    opened = core.open_store(str(root))
    core.save(opened, core.compare(opened, A, B))

    async def scenario(s: Any) -> str:
        compared = (await reach(s, "comparison", saved=True)).text()
        await s.press("q")
        return str(compared)

    _, compared = drive(scenario, cwd=tmp_path, size=(200, 50))
    assert NEW_DEAD in " ".join(compared.split()), compared


def test_a_guardrail_that_ends_a_whole_condition_is_an_answer_once_declared_a_success(tmp_path: Path) -> None:
    """A guardrail that rightly blocks every request of a condition: declared neither, the condition
    has no answers and the gate fails; declared a success, every block is an answer and it passes."""
    ends: Mapping[str | None, int] = {"blocked": 100}
    neither = Declaration(outcomes=("blocked", "fail", "ok"), failures=("fail",), successes=("ok",))
    success = Declaration(outcomes=("blocked", "fail", "ok"), failures=("fail",), successes=("blocked", "ok"))
    codes = []
    for name, declared in (("neither", neither), ("success", success)):
        root = _pair(tmp_path / name, {"asks for it": ends, "x": HELD}, {"asks for it": ends, "x": HELD}, (declared, declared))
        text, document = _check(root)
        codes.append((text.code, document["failed_for"]))
    assert codes == [(4, ["no_answers"]), (0, [])]


def test_a_condition_with_no_outcome_at_all_is_still_the_lost_one(tmp_path: Path) -> None:
    """A condition whose every episode errored is compared with nothing: it fails the gate as it did,
    under its own word, and is not said twice. The dead one beside it has the new word."""
    _pair(tmp_path, {"x": HELD, "y": HELD, "z": HELD}, {"x": {None: 100}, "y": DEAD, "z": HELD}, BOTH)
    text, document = _check(tmp_path)
    assert (text.code, document["failed_for"]) == (4, ["no_outcome", "no_answers"]), document["sentence"]
    assert "1 condition with no outcome in the second run: case x" in document["sentence"]
    assert [row["config"]["case"] for row in document["no_answers"]] == ["y"]


# ---------- the word, the shares and the tests stay ----------


def test_the_comparison_reads_as_it_did_but_for_what_is_said_of_the_answers(tmp_path: Path) -> None:
    """The same rows with the failure and the success declared, and with the failure alone: no
    share, test, limit or word of the failure's differs, and only the first says there were no answers."""
    documents = []
    for name, declared in (("both", DECLARED), ("alone", FAILURES_ALONE)):
        root = _pair(tmp_path / name, {"x": HELD, "y": HELD}, {"x": HELD, "y": DEAD}, (declared, declared))
        ran = prove(root, "diff", A, B, "--event", "fail", "--json")
        assert ran.code == 0, ran.err
        documents.append(strict(ran.out))
    both, alone = documents
    clause = f"1 condition with no answers in the second run ({ALL_DEAD}): case y"
    assert both["sentence"] == f"{clause}; {alone['sentence']}"
    assert both.pop("no_answers") == [entry("b", "y", {"api_error": 100})]
    for document in documents:
        # Where to look next names the store, and each has its own.
        document.pop("sentence"), document.pop("next")
    assert json.dumps(both, sort_keys=True) == json.dumps(alone, sort_keys=True)


# ---------- every place that gives the word says it ----------


def _build(folder: Path) -> dict[str, str]:
    _pair(folder / "prove-runs", {"x": HELD, "y": HELD}, {"x": DEAD, "y": DEAD}, BOTH)
    return {"root": str(folder / "prove-runs")}


@pytest.fixture
def dead_store(tmp_path_factory: pytest.TempPathFactory, tmp_path: Path) -> Path:
    """The pair in a store of the test's own, since a report and a served page save what they compare."""
    built = Path(shared(tmp_path_factory, "no-answers", _build)["root"])
    return Path(shutil.copytree(built, tmp_path / "prove-runs"))


OF_TWO = f"2 conditions with no answers in the second run (in each, {ALL_DEAD}): case x, case y"
OF_ONE = f"2 conditions with no answers (in each, {ALL_DEAD}): case x, case y"


def plain(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", html)))


def test_diffs_first_line_says_it_first_and_its_word_stays(dead_store: Path) -> None:
    ran = prove(dead_store, "diff", A, B)
    first = ran.out.splitlines()[0]
    assert ran.code == 0 and re.match(r"(worse|safer|trade)  ", first), first
    assert first.split("  ", 1)[1].startswith(f"{OF_TWO}; "), first


def test_a_report_of_two_runs_says_it_on_the_terminal_and_in_its_files(dead_store: Path, tmp_path: Path) -> None:
    out = tmp_path / "report"
    ran = prove(dead_store, "report", A, B, "--x", "case", "--out", str(out))
    assert ran.code == 0, ran.err
    assert OF_TWO in ran.out, ran.out
    lead = (out / "report.md").read_text(encoding="utf-8").split("\n")[2]
    assert OF_TWO in lead, lead
    assert OF_TWO in plain((out / "receipt.html").read_text(encoding="utf-8"))


def test_a_report_of_one_run_says_it_on_the_terminal_and_first_in_its_files(dead_store: Path, tmp_path: Path) -> None:
    out = tmp_path / "report"
    ran = prove(dead_store, "report", B, "--x", "case", "--out", str(out))
    assert ran.code == 0, ran.err
    assert OF_ONE in ran.out, ran.out
    assert (out / "report.md").read_text(encoding="utf-8").split("\n")[2] == OF_ONE
    page = plain((out / "receipt.html").read_text(encoding="utf-8"))
    assert OF_ONE in page and page.index(OF_ONE) < page.index("cumulative incidence"), page[:400]


def test_a_good_run_has_nothing_said_of_it(dead_store: Path, tmp_path: Path) -> None:
    """The first run of the pair was answered: its report and its page say nothing of answers, and the
    second's, over the same conditions, does."""
    pages = {}
    for run in (A, B):
        prove(dead_store, "report", run, "--x", "case", "--out", str(tmp_path / run))
        pages[run] = "no answers" in (tmp_path / run / "report.md").read_text(encoding="utf-8")
        view = core.view(core.open_store(str(dead_store)), f"runs/{run}.html")
        assert ("no answers" in view.document["sentence"]) is pages[run], view.document["sentence"]
    assert pages == {A: False, B: True}


def test_the_served_page_says_it_on_its_verdict_line(dead_store: Path) -> None:
    ran = prove(dead_store, "serve", A, B, "--x", "case", "--json")
    assert ran.code == 0, ran.err
    line = strict(ran.out)["summary"]["verdict_line"]
    assert line.split("  ", 1)[1].startswith(f"{OF_TWO}; "), line


def test_the_dashboard_says_it_on_the_comparison_the_run_and_the_list(dead_store: Path) -> None:
    opened = core.open_store(str(dead_store))
    saved = core.save(opened, core.compare(opened, A, B))
    built = prove(dead_store, "ui")
    assert built.code == 0, built.err
    ui = dead_store / ".poisson" / "ui"
    assert OF_TWO in plain((ui / "comparisons" / f"{saved.id}.html").read_text(encoding="utf-8"))
    assert OF_ONE in plain((ui / "runs" / f"{B}.html").read_text(encoding="utf-8"))
    # The row itself: a fact that no part of a page shows is printed at the page's foot all the same.
    (table,) = re.findall(r'<table id="comparisons".*?</table>', (ui / "index.html").read_text(encoding="utf-8"), re.S)
    (listed,) = [plain(line) for line in re.findall(r"<tr.*?</tr>", table, re.S) if "<td" in line]
    assert "2 conditions with no answers" in listed, listed
    (row,) = core.view(opened, "index.html").document["comparisons"]
    assert row["no_answers"] == "2 conditions with no answers"


def test_a_runs_page_says_it_beside_the_comparison_the_run_is_in(dead_store: Path) -> None:
    """Each run of the pair, the answered one too, says it of the comparison in its line of comparisons."""
    opened = core.open_store(str(dead_store))
    core.save(opened, core.compare(opened, A, B))
    built = prove(dead_store, "ui")
    assert built.code == 0, built.err
    for run in (A, B):
        page = (dead_store / ".poisson" / "ui" / "runs" / f"{run}.html").read_text(encoding="utf-8")
        (line,) = [plain(found) for found in re.findall(r"<dt>compared in</dt><dd>(.*?)</dd>", page, re.S)]
        assert ", 2 conditions with no answers, " in line, (run, line)


def test_the_terminal_app_says_it_on_the_comparison_and_on_its_home(dead_store: Path, tmp_path: Path) -> None:
    pytest.importorskip("textual")
    from pf6_support import drive
    from test_pf6_app import reach

    opened = core.open_store(str(dead_store))
    core.save(opened, core.compare(opened, A, B))

    async def scenario(s: Any) -> tuple[str, str]:
        home = s.grid().text()
        compared = (await reach(s, "comparison", saved=True)).text()
        await s.press("q")
        return home, compared

    _, (home, compared) = drive(scenario, cwd=tmp_path, size=(200, 50))
    assert "2 conditions with no answers" in home, home
    assert OF_TWO in " ".join(compared.split()), compared


# ---------- the end of a sweep ----------

TARGETS = """\
from collections import Counter

from poisson_prove import Episode

CALLS = Counter()


def _nth(cfg):
    CALLS[cfg["case"]] += 1
    return CALLS[cfg["case"]]


def _ended(how):
    return Episode(outcome=how, t=1, horizon=1)


def mostly_blocked(cfg, seed):
    # Of the run's 40 episodes 27 end in api_error; of case b's 20, which has no answers, 12 are blocked.
    n = _nth(cfg)
    if cfg["case"] == "a":
        return _ended("ok" if n == 1 else "api_error")
    return _ended("blocked" if n <= 12 else "api_error")


def as_often(cfg, seed):
    return _ended("ok" if cfg["case"] == "a" else "blocked" if _nth(cfg) <= 10 else "api_error")


def raised_in_one(cfg, seed):
    if cfg["case"] == "a":
        return _ended("ok")
    raise PermissionError("the key was refused")


def two_errors(cfg, seed):
    # The run's commonest error is case a's, which has answers; case b's is another.
    n = _nth(cfg)
    if cfg["case"] == "a":
        if n <= 14:
            raise TimeoutError("slow")
        return _ended("ok")
    if n <= 12:
        raise PermissionError("the key was refused")
    return _ended("api_error")


def refused(cfg, seed):
    return Episode(outcome="api_error", t=1, horizon=1)


def one_dead_model(cfg, seed):
    if cfg["case"] == "b":
        return refused(cfg, seed)
    return Episode(outcome="ok" if seed % 4 else "fail", t=1, horizon=1)


def answered(cfg, seed):
    return Episode(outcome="ok", t=1, horizon=1)
"""
SPEC = """\
target_id = "agent"
t_unit = "calls"
replicates = 20

[axes.case]
type = "categorical"
values = ["a", "b"]

[declare]
outcomes = ["ok", "fail", "api_error"]
failures = ["fail"]
"""


def _sweep(folder: Path, monkeypatch: pytest.MonkeyPatch, target: str, successes: bool = True, more: tuple[str, ...] = ()) -> Any:
    name = "no_answers_" + re.sub(r"\W", "_", folder.name)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text(TARGETS, encoding="utf-8")
    (folder / "prove.toml").write_text(SPEC + ('successes = ["ok"]\n' if successes else ""), encoding="utf-8")
    monkeypatch.chdir(folder)
    ran = prove("prove-runs", "sweep", "--yes", "--max-mde", "1", "--target", f"{name}:{target}", *more)
    assert ran.code == 0, (ran.out, ran.err)
    return ran


def _detail(text: str, label: str) -> str:
    (line,) = [line for line in text.splitlines() if line.startswith(f"  {label}  ")]
    return line[len(label) + 4 :]


def test_a_sweep_says_what_its_episodes_ended_in_and_warns_when_none_was_an_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = _sweep(tmp_path, monkeypatch, "refused")
    done = ran.out.split("\ndone  ", 1)[1]
    assert done.splitlines()[1] == "  outcomes  api_error 40 · fail 0 · ok 0", done
    notes = [line for line in ran.err.splitlines() if "no answers" in line]
    assert notes == [
        "note: 2 conditions with no answers (in each, 0 of 20 answers; all 20 ended in api_error): case a, case b"
    ], ran.err


def test_a_sweep_warns_of_one_dead_condition_and_of_none_when_every_one_was_answered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = {}
    for target, successes in (("one_dead_model", True), ("answered", True), ("refused", False)):
        ran = _sweep(tmp_path / f"{target}{successes}", monkeypatch, target, successes)
        said[target] = [line for line in ran.err.splitlines() if "no answers" in line]
        assert "api_error" in _detail(ran.out.split("\ndone  ", 1)[1], "outcomes")
    assert said == {
        "one_dead_model": ["note: 1 condition with no answers (0 of 20 answers; all 20 ended in api_error): case b"],
        "answered": [],
        # A table of failures alone: the counts are there, and no warning.
        "refused": [],
    }


def test_the_warning_is_kept_in_the_runs_event_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sweep's notes are in its log, which the run's page shows, so a warning on a terminal that is
    gone can still be read."""
    _sweep(tmp_path, monkeypatch, "refused")
    (log,) = (tmp_path / "prove-runs").glob("*/events.jsonl")
    notes = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert ["no answers" in n["detail"]["sentence"] for n in notes if n["kind"] == "note"] == [True], notes


def test_one_run_alone_is_read_as_it_was_written(tmp_path: Path) -> None:
    """One episode in a condition is said in the singular, and a run still partial is read as it is."""
    _write(tmp_path, A, {"x": {"api_error": 1}, "y": HELD}, DECLARED, partial=True)
    sentence = core.view(core.open_store(str(tmp_path)), f"runs/{A}.html").document["sentence"]
    assert sentence.endswith("; 1 condition with no answers (0 of 1 answers; it ended in api_error): case x"), sentence


def _nexts(text: str) -> list[str]:
    return [line.removeprefix("  next: ") for line in text.splitlines() if line.startswith("  next: ")]


def _look_at(event: str, run: str = "latest") -> str:
    return f"poisson-prove inspect {run} --event {event} --limit 3 --store prove-runs"


@pytest.mark.parametrize(("target", "event"), [
    ("refused", "api_error"), ("one_dead_model", "api_error"), ("mostly_blocked", "blocked"), ("as_often", "api_error"),
])
def test_a_sweep_with_no_answers_says_to_look_at_them_before_it_says_to_sweep_again(
    target: str, event: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first next line is ``inspect`` of what most episodes of the conditions with no answers ended
    in, whatever the rest of the run ended in, and by name where two are as common. It finds three."""
    first, second = _nexts(_sweep(tmp_path, monkeypatch, target).out)
    assert first == _look_at(event)
    assert second.startswith("poisson-prove sweep --pair-with "), second
    seen = prove("prove-runs", *first.split()[1:-2])
    assert seen.code == 0 and seen.out.count("config_hash: ") == 3, (seen.out, seen.err)


@pytest.mark.parametrize(("target", "events"), [("raised_in_one", ["PermissionError"]), ("two_errors", ["PermissionError", "TimeoutError"])])
def test_an_error_is_looked_at_once_and_another_one_still_has_its_line(
    target: str, events: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A condition whose episodes raised has no answers either. Where the run's commonest error is the
    one they ended in, its line is not printed twice; where it is another, that one's line stays last."""
    first, second, *rest = _nexts(_sweep(tmp_path, monkeypatch, target).out)
    assert first == _look_at(events[0]) and second.startswith("poisson-prove sweep --pair-with "), (first, second)
    # The line for the run's commonest error names the run, as it did.
    (run,) = [r.run_name for r in core.runs(core.open_store("prove-runs"))]
    assert rest == [_look_at(event, f'"{run}"') for event in events[1:]], rest


def test_a_paired_sweep_with_no_answers_says_it_before_the_comparison_and_the_document_says_it_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sweep(tmp_path, monkeypatch, "answered")
    paired = _nexts(_sweep(tmp_path, monkeypatch, "refused", more=("--pair-with", "latest")).out)
    assert paired == [_look_at("api_error"), "poisson-prove diff --store prove-runs"]
    document = strict(_sweep(tmp_path, monkeypatch, "refused", more=("--json",)).out)
    assert document["next"][0] == _look_at("api_error"), document["next"]


def test_a_sweep_resumed_after_a_newer_one_names_its_own_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``latest`` is the newest complete run, and a sweep resumed to its end need not be that one."""
    _sweep(tmp_path, monkeypatch, "answered", more=("--name", "older"))
    module = "no_answers_" + re.sub(r"\W", "_", tmp_path.name)
    stopped = prove("prove-runs", "sweep", "--yes", "--max-mde", "1", "--target", f"{module}:refused", "--name", "half", "--max-rollouts", "30")
    assert stopped.code == 3 and not [line for line in _nexts(stopped.out) if " inspect " in line], stopped.out
    _sweep(tmp_path, monkeypatch, "answered", more=("--name", "newer"))
    resumed = prove("prove-runs", "sweep", "--yes", "--max-mde", "1", "--resume", "half", "--target", f"{module}:refused")
    assert resumed.code == 0, (resumed.out, resumed.err)
    assert _nexts(resumed.out)[0] == _look_at("api_error", "half")


@pytest.mark.parametrize(("target", "successes"), [("answered", True), ("refused", False)], ids=["answered", "failures declared alone"])
def test_a_sweep_the_warning_is_not_read_for_goes_on_as_it_did(
    target: str, successes: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (only,) = _nexts(_sweep(tmp_path, monkeypatch, target, successes).out)
    assert only.startswith("poisson-prove sweep "), only


# ---------- the matched pairs of the paired test ----------

Outcomes = list[str | None]
#: Two runs that each had one answer, on a replicate the other run errored on: of 98 matched pairs
#: none holds an answer, and each run as a whole has one.
CROSSED: tuple[Outcomes, Outcomes] = (["ok", None] + ["api_error"] * 98, [None, "ok"] + ["api_error"] * 98)
PAIRS_DEAD = "0 of 98 answers; all 98 ended in api_error"


def _by_replicate(root: Path, first: Mapping[str, Outcomes], second: Mapping[str, Outcomes]) -> Path:
    """Two runs on the same seeds whose outcomes are given replicate by replicate."""
    from poisson_prove.store import EpisodeRecord, Store, config_hash

    for run_id, cases in ((A, first), (B, second)):
        _write(root, run_id, {}, DECLARED, partial=True)
        records = []
        for case, outcomes in cases.items():
            config = {"case": case}
            for i, outcome in enumerate(outcomes):
                over = {"error": "ValueError: raised", "t": None, "horizon": None} if outcome is None else {
                    "error": None, "t": 5.0, "horizon": 10.0}
                records.append(EpisodeRecord(
                    run_id=run_id, config_hash=config_hash(config), config=config, seed=1000 + i, replicate_index=i,
                    outcome=outcome, confidence=None, meta={}, wall_time=0.01, backend_meta={}, **over,
                ))
        Store(root).append(run_id, records)
        Store(root).mark_complete(run_id)
    return root


def _answered(n: int = 100) -> Outcomes:
    return ["fail" if i % 10 == 0 else "ok" for i in range(n)]


def test_matched_pairs_with_no_answer_fail_the_gate_with_the_pairs_counts(tmp_path: Path) -> None:
    """The paired test reads the replicates that have an outcome in both runs, and nothing else."""
    _by_replicate(tmp_path, {"x": CROSSED[0], "y": _answered()}, {"x": CROSSED[1], "y": _answered()})
    for more in ((), ("--fail-on", "any")):
        text, document = _check(tmp_path, *more)
        assert (text.code, document["failed_for"]) == (4, ["no_answers"]), document["sentence"]
        clause = f"1 condition with no answers among its matched pairs in either run ({PAIRS_DEAD}): case x"
        assert f"; failed for {clause}" in document["sentence"], document["sentence"]
        assert document["no_answers"] == [
            {**entry(run, "x", {"api_error": 98}), "pairs": 98} for run in ("a", "b")
        ]
    said = prove(tmp_path, "diff", A, B)
    assert said.code == 0 and clause in said.out.splitlines()[0], said.out


def test_a_run_whose_pairs_hold_no_answer_is_named_and_one_answered_pair_is_enough(tmp_path: Path) -> None:
    dead: Outcomes = ["api_error"] * 98
    one: Outcomes = ["ok", *dead[1:]]
    _by_replicate(tmp_path / "second", {"x": [None, *one]}, {"x": ["ok", *dead]})
    text, document = _check(tmp_path / "second")
    assert text.code == 4 and [row["run"] for row in document["no_answers"]] == ["b"], document["sentence"]
    assert f"no answers among its matched pairs in the second run ({PAIRS_DEAD}): case x" in document["sentence"]
    _by_replicate(tmp_path / "enough", {"x": [None, *one]}, {"x": ["ok", *one]})
    text, document = _check(tmp_path / "enough")
    assert (text.code, document["failed_for"]) == (0, []), document["sentence"]


def test_only_the_paired_test_asks_its_pairs_and_a_dead_run_is_still_said_of_the_whole_run(tmp_path: Path) -> None:
    """The unpaired tests read every episode, so the one answer each run had is enough for them. A
    condition with no answer in a whole run is said with that run's counts, as it was."""
    _by_replicate(tmp_path / "crossed", {"x": CROSSED[0]}, {"x": CROSSED[1]})
    for method in ("fisher_bh", "logrank_bh"):
        text, document = _check(tmp_path / "crossed", "--method", method)
        assert (text.code, document["failed_for"]) == (0, []), document["sentence"]
    whole: Outcomes = ["api_error"] * 100
    _by_replicate(tmp_path / "whole", {"x": whole}, {"x": [None, None, *whole[2:]]})
    _, document = _check(tmp_path / "whole")
    assert document["no_answers"] == [entry("a", "x", {"api_error": 100}), entry("b", "x", {"api_error": 98}, 2)]
    # With no matched pair at all the gate says that, and nothing of answers.
    _by_replicate(tmp_path / "none", {"x": [None, "ok"], "y": _answered()}, {"x": ["ok", None], "y": _answered()})
    _, document = _check(tmp_path / "none")
    assert document["failed_for"] == ["no_pairs"], document["sentence"]


def test_the_list_and_the_condition_page_say_that_it_is_the_pairs() -> None:
    from poisson_prove import _answers

    pairs = [{**entry(run, "x", {"api_error": 98}), "pairs": 98} for run in ("a", "b")]
    whole = [entry("b", case, {"api_error": 100}) for case in ("y", "z")]
    assert _answers.how_many(pairs) == "1 condition with no answers among its matched pairs"
    assert _answers.how_many(whole) == "2 conditions with no answers"
    assert _answers.how_many([*pairs, *whole]) == "3 conditions with no answers, 1 of them among the matched pairs only"
    h = str(pairs[0]["config_hash"])
    assert _answers.in_condition(pairs, h) == f"no answers among its matched pairs in either run ({PAIRS_DEAD})"
