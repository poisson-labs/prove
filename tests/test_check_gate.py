"""``check`` as a gate over conditions that ended with nothing to compare, and over a declared
outcome that no episode ended in.

**Conditions with no outcome.** ``check`` compares the conditions that have an outcome in both
runs. The gate fails, exit 4 and ``passed`` false whatever ``--fail-on`` says, when a condition of
the first run has none in one of the runs or in both, or when a condition the second run adds has
none. Its first line, which is the document's ``sentence``, names every such condition under the
reason it was not compared; ``failed_for`` in ``poisson-prove.check/1`` holds the reasons the gate
failed, ``change`` and ``no_outcome``, and is empty when it passed. The document's ``coverage`` has
each condition's ``cause``, as before.

**A condition the second run adds.** One with an outcome does not fail the gate, and the first line
names it as not compared, unless the first run is partial: it may have been going to hold it.

**A declared outcome no episode ended in.** An event is known when an episode of either run ended
in it or either run declares it as an outcome. ``check`` on such an event passes with its limits,
and ``diff``, ``report`` and ``serve`` take it too. A name no run declares or holds is refused.

**What is pinned.** The two cases a reader meets are real sweeps on this machine, each command a
process of its own. The rest are rows written to a scratch store and the command line run in this
process. The command's exit code, its first line and its document are read; the wording is held
only where it names a condition or a reason.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from conftest import shared
from lc_support import FAIL_ON, Result, prove, strict
from poisson_prove import compare
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration

SRC = Path(__file__).resolve().parents[1] / "src"
A, B = "20261020T100000Z-aaaa", "20261020T100100Z-bbbb"

#: How a condition's episodes ended: an outcome, or None for one that errored, to how many.
Ends = Mapping[str | None, int]
DECLARED = Declaration(outcomes=("fail", "ok"), failures=("fail",), successes=("ok",))
#: The conditions of a test that needs two axes, by the name its cells give them; any other name is
#: the one value of ``case``.
TWO_AXES = {f"{task} at {rate}": {"rate": rate, "task": task} for task in ("a", "b") for rate in (0.0, 0.1, 0.5)}


def _write(
    root: Path, run_id: str, cells: Mapping[str, Ends], declared: Declaration | None, partial: bool = False,
    environment: Mapping[str, Any] | None = None,
) -> None:
    store = Store(root)
    store.create_run(
        RunManifest(
            run_id=run_id,
            target_id="gate-target",
            t_unit="steps",
            run_salt="gate-salt",
            axis_types={"rate": "continuous", "task": "categorical"} if set(cells) <= set(TWO_AXES) else {"case": "categorical"},
            backend="local",
            environment={"max_mde_accepted": 0.2, **(environment or {})},
            created_at="2026-10-20T10:00:00Z" if run_id == A else "2026-10-20T10:01:00Z",
            declared=declared,
        )
    )
    records = []
    for name, ends in cells.items():
        config = TWO_AXES.get(name, {"case": name})
        outcomes = [outcome for outcome, n in ends.items() for _ in range(n)]
        for rep, outcome in enumerate(outcomes):
            errored = outcome is None
            records.append(
                EpisodeRecord(
                    run_id=run_id, config_hash=config_hash(config), config=config, seed=1000 + rep, replicate_index=rep,
                    outcome=outcome, t=None if errored else 5.0, horizon=None if errored else 10.0,
                    error="RuntimeError: cannot start" if errored else None,
                    confidence=None, meta={}, wall_time=0.01, backend_meta={},
                )
            )
    store.append(run_id, records)
    if not partial:
        store.mark_complete(run_id)


def _pair(
    root: Path,
    a: Mapping[str, Ends],
    b: Mapping[str, Ends],
    declared: tuple[Declaration | None, Declaration | None] = (DECLARED, DECLARED),
    partial: str = "",
) -> Path:
    _write(root, A, a, declared[0], partial=A in partial)
    _write(root, B, b, declared[1], partial=B in partial)
    return root


def _check(root: Path, *more: str, event: str = "fail") -> tuple[Result, dict[str, Any]]:
    """The gate twice, as text and as JSON, which agree on the code and on the sentence."""
    text = prove(root, "check", A, B, "--event", event, *more)
    doc = prove(root, "check", A, B, "--event", event, *more, "--json")
    assert text.code == doc.code, (text, doc)
    document = strict(doc.out)
    assert text.out.splitlines()[0] == f"{document['verdict']}  {document['sentence']}"
    return text, document


def _causes(document: Mapping[str, Any]) -> dict[str, str]:
    return {row["config"]["case"]: row["cause"] for row in document["coverage"] if not row["comparable"]}


#: How the first line names a condition the second run adds, which is no reason to fail.
NEW_ONE = "not compared, which does not fail the gate: 1 condition only the second run has"
HELD: Ends = {"fail": 10, "ok": 90}
CRASHED: Ends = {None: 100}


# ---------- a real sweep whose target raises in eight of nine conditions ----------

TARGETS = """\
from poisson_prove import Episode


def rollout(cfg, seed):
    failed = seed % 10 == 0
    return Episode(outcome="fail" if failed else "ok", t=1 if failed else 5, horizon=10)


def crashes(cfg, seed):
    if cfg["case"] != "c0":
        raise RuntimeError("cannot start")
    return rollout(cfg, seed)


def flawless(cfg, seed):
    return Episode(outcome="ok", t=5, horizon=10)
"""
SPEC = """\
target_id = "agent"
t_unit = "steps"
replicates = 194

[axes.case]
type = "categorical"
values = ["c0", "c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8"]

[declare]
outcomes = ["fail", "ok"]
failures = ["fail"]
successes = ["ok"]
"""


def _run(base: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    drop = ("POISSON_PROVE_STORE", "PYTHONWARNINGS", "GITHUB_STEP_SUMMARY")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    env.update(PYTHONPATH=os.pathsep.join([str(SRC), str(base)]), HOME=str(base), NO_COLOR="1", PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "poisson_prove", *argv], cwd=base, env=env, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", timeout=300,
    )


def _sweeps(base: Path) -> str:
    (base / "gate_targets.py").write_text(TARGETS, encoding="utf-8")
    (base / "prove.toml").write_text(SPEC, encoding="utf-8")
    (base / "more.toml").write_text(SPEC.replace('"c8"]', '"c8", "c9"]'), encoding="utf-8")
    for name, target, more in (
        ("before", "rollout", ("--salt", "0123456789abcdef")),
        ("same", "rollout", ("--pair-with", "before")),
        ("crashed", "crashes", ("--pair-with", "before")),
        ("clean", "flawless", ("--pair-with", "before")),
        ("clean again", "flawless", ("--pair-with", "before")),
    ):
        done = _run(base, "sweep", "prove.toml", "--target", f"gate_targets:{target}", "--yes", "--name", name, *more)
        assert done.returncode == 0, (name, done.stdout[-600:], done.stderr[-600:])
    done = _run(base, "sweep", "more.toml", "--target", "gate_targets:rollout", "--yes", "--name", "one more", "--pair-with", "before", "--max-mde", "0.21")
    assert done.returncode == 0, (done.stdout[-600:], done.stderr[-600:])
    return str(base)


@pytest.fixture(scope="module")
def swept(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return Path(shared(tmp_path_factory, "check-gate", _sweeps))


def test_a_sweep_that_crashes_eight_of_nine_conditions_fails_the_gate_and_names_the_eight(swept: Path) -> None:
    text = _run(swept, "check", "before", "crashed", "--event", "fail")
    assert text.returncode == 4, (text.stdout, text.stderr)
    first = text.stdout.splitlines()[0]
    assert first.startswith("failed  fail: 0 worse, 0 safer in 1 conditions; fail on worse"), first
    assert "failed for 8 conditions with no outcome in the second run: " in first, first
    assert [name for name in (f"case c{i}" for i in range(9)) if name in first] == [f"case c{i}" for i in range(1, 9)]

    ran = _run(swept, "check", "before", "crashed", "--event", "fail", "--json")
    assert ran.returncode == 4
    document = strict(ran.stdout)
    assert (document["verdict"], document["passed"], document["failed_for"]) == ("failed", False, ["no_outcome"])
    assert _causes(document) == {f"c{i}": "no_outcome_b" for i in range(1, 9)}
    assert first == f"failed  {document['sentence']}"


def test_the_control_with_every_condition_compared_passes_as_before(swept: Path) -> None:
    text = _run(swept, "check", "before", "same", "--event", "fail")
    assert text.returncode == 0, (text.stdout, text.stderr)
    assert text.stdout.splitlines()[0] == (
        "passed  fail: 0 worse, 0 safer in 9 conditions; fail on worse (paired test on shared seeds)"
    )
    document = strict(_run(swept, "check", "before", "same", "--event", "fail", "--json").stdout)
    assert (document["passed"], document["failed_for"]) == (True, [])


def test_a_sweep_that_adds_a_condition_passes_the_gate_and_names_the_new_one(swept: Path) -> None:
    text = _run(swept, "check", "before", "one more", "--event", "fail")
    assert text.returncode == 0, (text.stdout, text.stderr)
    first = text.stdout.splitlines()[0]
    assert first.startswith("passed  fail: 0 worse, 0 safer in 9 conditions; fail on worse"), first
    assert f"{NEW_ONE}: case c9" in first, first
    document = strict(_run(swept, "check", "before", "one more", "--event", "fail", "--json").stdout)
    assert (document["passed"], document["failed_for"], _causes(document)) == (True, [], {"c9": "only_b"})


# ---------- each way a condition ends with nothing to compare ----------

LOST: dict[str, tuple[dict[str, Ends], dict[str, Ends], str, str]] = {
    "only the first run has it": ({"x": HELD}, {}, "only_a", "1 condition only the first run has: case x"),
    "errored in the second run, which adds it": ({}, {"x": CRASHED}, "only_b", "1 condition with no outcome in the second run: case x"),
    "errored in the first run": ({"x": CRASHED}, {"x": HELD}, "no_outcome_a", "1 condition with no outcome in the first run: case x"),
    "errored in the second run": ({"x": HELD}, {"x": CRASHED}, "no_outcome_b", "1 condition with no outcome in the second run: case x"),
    "errored in both runs": ({"x": CRASHED}, {"x": CRASHED}, "no_outcome_both", "1 condition with no outcome in either run: case x"),
}


@pytest.mark.parametrize("fail_on", FAIL_ON)
@pytest.mark.parametrize("case", list(LOST))
def test_one_condition_with_nothing_to_compare_fails_the_gate_under_every_fail_on(case: str, fail_on: str, tmp_path: Path) -> None:
    a, b, cause, words = LOST[case]
    root = _pair(tmp_path / "store", {"held": HELD, **a}, {"held": HELD, **b})
    text, document = _check(root, "--fail-on", fail_on)
    assert text.code == 4, text
    assert (document["verdict"], document["passed"], document["failed_for"]) == ("failed", False, ["no_outcome"])
    assert _causes(document) == {"x": cause}
    assert f"failed for {words}" in document["sentence"], document["sentence"]
    assert "case held" not in document["sentence"]
    assert "failed in" not in document["sentence"], "no condition counted as a change"
    assert "does not fail the gate" not in document["sentence"]


def test_conditions_lost_in_different_ways_are_each_named_once_under_their_own_reason(tmp_path: Path) -> None:
    a = {"held": HELD, "gone 1": HELD, "gone 2": HELD, "off": HELD, "dead": CRASHED}
    b = {"held": HELD, "new": HELD, "new and off": CRASHED, "off": CRASHED, "dead": CRASHED}
    _, document = _check(_pair(tmp_path / "store", a, b))
    sentence = document["sentence"]
    assert "2 conditions only the first run has: case gone 1, case gone 2" in sentence, sentence
    assert "2 conditions with no outcome in the second run: case new and off, case off" in sentence, sentence
    assert "1 condition with no outcome in either run: case dead" in sentence, sentence
    reasons, _, added = sentence.partition(f"; {NEW_ONE}: ")
    assert added.startswith("case new ("), sentence
    for name in ("gone 1", "gone 2", "new and off", "off", "dead"):
        assert reasons.count(f"case {name}") == 1, (name, sentence)
    assert document["failed_for"] == ["no_outcome"]


def test_a_condition_with_two_axes_is_named_as_the_tables_name_it(tmp_path: Path) -> None:
    """A dot between a condition's axes and a comma between conditions, so two lost conditions read
    as two; and in every line under the verdict that names a condition."""
    a: dict[str, Ends] = {"a at 0.0": HELD, "a at 0.1": HELD, "a at 0.5": HELD, "b at 0.1": HELD, "b at 0.5": HELD}
    b: dict[str, Ends] = {"a at 0.0": {"fail": 70, "ok": 30}, "a at 0.1": {"fail": 5, "ok": 35, None: 60}, "a at 0.5": HELD,
                          "b at 0.1": CRASHED, "b at 0.5": CRASHED, "b at 0.0": HELD}
    text, document = _check(_pair(tmp_path / "store", a, b))
    sentence = document["sentence"]
    assert "; failed in rate 0 · task a; " in sentence, sentence
    assert "2 conditions with no outcome in the second run: rate 0.1 · task b, rate 0.5 · task b; " in sentence, sentence
    assert f"{NEW_ONE}: rate 0 · task b (" in sentence, sentence
    lines = {line.split()[0]: line for line in text.out.splitlines()[1:] if line.strip()}
    assert "(largest rate 0.1 · task a: 0 of 100 against 60 of 100)" in lines["errors"], text.out
    assert " in rate 0.1 · task a that ended in fail " in lines["fragility"], text.out


@pytest.mark.parametrize("ends", [HELD, {"ok": 1, None: 99}], ids=["healthy", "one outcome left"])
@pytest.mark.parametrize("fail_on", FAIL_ON)
def test_a_condition_the_second_run_adds_passes_and_is_named(fail_on: str, ends: Ends, tmp_path: Path) -> None:
    text, document = _check(_pair(tmp_path / "store", {"held": HELD}, {"held": HELD, "x": ends}), "--fail-on", fail_on)
    assert text.code == 0, text
    assert (document["verdict"], document["passed"], document["failed_for"]) == ("passed", True, [])
    assert _causes(document) == {"x": "only_b"}
    assert f"; {NEW_ONE}: case x" in document["sentence"], document["sentence"]
    assert "failed" not in document["sentence"]


def test_every_condition_the_second_run_adds_is_named(tmp_path: Path) -> None:
    b: dict[str, Ends] = {"held": HELD, **{f"n{i:02d}": {"ok": 2} for i in range(40)}}
    text, document = _check(_pair(tmp_path / "store", {"held": HELD}, b))
    names = ", ".join(f"case n{i:02d}" for i in range(40))
    assert text.code == 0
    assert f"does not fail the gate: 40 conditions only the second run has: {names}" in document["sentence"]


@pytest.mark.parametrize("environment", [{}, {"resumes": [{"after_comparison": True}]}], ids=["stopped", "resumed and stopped"])
def test_a_condition_the_second_run_adds_to_a_partial_first_run_fails(environment: Mapping[str, Any], tmp_path: Path) -> None:
    root = tmp_path / "store"
    _write(root, A, {"held": HELD}, DECLARED, partial=True, environment=environment)
    _write(root, B, {"held": HELD, "x": HELD}, DECLARED)
    text, document = _check(root)
    assert (text.code, document["failed_for"], _causes(document)) == (4, ["no_outcome"], {"x": "only_b"})
    sentence = document["sentence"]
    assert "failed for 1 condition only the second run has while the first run is partial: case x" in sentence, sentence
    assert "does not fail the gate" not in sentence
    result = compare.check(root, A, B, events=["fail"])
    assert (result.passed, result.failed_for, result.multi.check()) == (False, ("no_outcome",), False)


def test_a_partial_first_run_says_of_a_new_condition_that_crashed_that_it_crashed(tmp_path: Path) -> None:
    b = {"held": HELD, "off": CRASHED, "x": HELD}
    _, document = _check(_pair(tmp_path / "store", {"held": HELD}, b, partial=A))
    assert "1 condition with no outcome in the second run: case off" in document["sentence"]
    assert "1 condition only the second run has while the first run is partial: case x" in document["sentence"]


def test_a_partial_second_run_that_adds_a_condition_passes(tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", {"held": HELD}, {"held": HELD, "x": HELD}, partial=B)
    text, document = _check(root)
    assert (text.code, document["failed_for"]) == (0, [])
    assert f"{NEW_ONE}: case x" in document["sentence"]


def test_a_partial_first_run_with_every_condition_passes(tmp_path: Path) -> None:
    text, document = _check(_pair(tmp_path / "store", {"held": HELD}, {"held": HELD}, partial=A))
    assert (text.code, document["failed_for"]) == (0, [])


def test_a_renamed_condition_fails_for_its_old_name_and_not_for_its_new_one(tmp_path: Path) -> None:
    text, document = _check(_pair(tmp_path / "store", {"held": HELD, "old": HELD}, {"held": HELD, "newer": HELD}))
    assert (text.code, document["failed_for"]) == (4, ["no_outcome"])
    reasons, _, added = document["sentence"].partition(f"; {NEW_ONE}: ")
    assert "failed for 1 condition only the first run has: case old" in reasons and "newer" not in reasons
    assert added.startswith("case newer (")


def test_a_new_condition_beside_one_that_got_worse_fails_for_the_change_only(tmp_path: Path) -> None:
    b: dict[str, Ends] = {"moved": {"fail": 60, "ok": 40}, "x": HELD}
    text, document = _check(_pair(tmp_path / "store", {"moved": HELD}, b))
    assert (text.code, document["failed_for"]) == (4, ["change"])
    reasons, _, added = document["sentence"].partition(f"; {NEW_ONE}: ")
    assert reasons.endswith("failed in case moved") and "failed for" not in reasons, document["sentence"]
    assert added.startswith("case x (")


def test_every_lost_condition_is_named_however_many_there_are(tmp_path: Path) -> None:
    names = [f"n{i:02d}" for i in range(40)]
    a: dict[str, Ends] = {"held": HELD, **{name: {"ok": 2} for name in names}}
    _, document = _check(_pair(tmp_path / "store", a, {"held": HELD}))
    assert f"40 conditions only the first run has: {', '.join(f'case {name}' for name in names)}" in document["sentence"]


def test_a_counted_change_and_a_lost_condition_are_both_said(tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", {"moved": HELD, "off": HELD}, {"moved": {"fail": 60, "ok": 40}, "off": CRASHED})
    text, document = _check(root)
    assert text.code == 4
    assert document["failed_for"] == ["change", "no_outcome"]
    assert "failed in case moved" in document["sentence"]
    assert "1 condition with no outcome in the second run: case off" in document["sentence"]


def test_a_counted_change_alone_says_change(tmp_path: Path) -> None:
    text, document = _check(_pair(tmp_path / "store", {"moved": HELD}, {"moved": {"fail": 60, "ok": 40}}))
    assert (text.code, document["failed_for"]) == (4, ["change"])
    assert "no outcome" not in document["sentence"]


def test_one_outcome_left_in_a_condition_is_enough_to_compare_it(tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", {"held": HELD, "thin": HELD}, {"held": HELD, "thin": {"ok": 1, None: 99}})
    text, document = _check(root)
    assert (text.code, document["failed_for"], _causes(document)) == (0, [], {})
    assert "errored episodes differ" in text.out


def test_a_run_with_no_outcome_at_all_is_still_refused_with_nothing_compared(tmp_path: Path) -> None:
    ran = prove(_pair(tmp_path / "store", {"x": HELD}, {"x": CRASHED}), "check", A, B, "--event", "fail", "--json")
    assert (ran.code, ran.out) == (1, "")


def test_no_condition_in_common_is_still_refused_with_nothing_compared(tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", {"x": HELD}, {"y": HELD})
    ran = prove(root, "check", A, B, "--event", "fail", "--method", "fisher_bh", "--json")
    assert (ran.code, ran.out) == (1, "")
    assert "nothing to compare" in ran.err


def test_the_python_gate_and_the_saved_check_say_the_same(tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", {"held": HELD, "off": HELD}, {"held": HELD, "off": CRASHED})
    result = compare.check(root, A, B, events=["fail"])
    assert (result.passed, result.verdict, result.failed_for) == (False, "failed", ("no_outcome",))
    assert result.multi.check(fail_on="worse") is False
    ran = prove(root, "check", A, B, "--event", "fail", "--save", "--json")
    assert ran.code == 4
    (saved,) = (root / ".poisson" / "artifacts" / "check").glob("*/check.json")
    kept = json.loads(saved.read_text(encoding="utf-8"))
    assert (kept["passed"], kept["failed_for"]) == (False, ["no_outcome"])
    assert "case off" in kept["sentence"]


def test_diff_of_the_same_runs_keeps_its_word_and_its_exit(tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", {"held": HELD, "off": HELD}, {"held": HELD, "off": CRASHED})
    ran = prove(root, "diff", A, B, "--event", "fail", "--json")
    document = strict(ran.out)
    assert (ran.code, document["verdict"]) == (0, "no significant change")
    assert "failed_for" not in document


# ---------- a declared outcome that no episode ended in ----------

CLEAN: dict[str, Ends] = {"x": {"ok": 100}, "y": {"ok": 100}}


def test_two_flawless_sweeps_pass_a_gate_on_the_failure_they_declare(swept: Path) -> None:
    ran = _run(swept, "check", "clean", "clean again", "--event", "fail", "--json")
    assert ran.returncode == 0, ran.stderr
    document = strict(ran.stdout)
    assert (document["passed"], document["failed_for"], document["events"]) == (True, [], ["fail"])
    cells = document["by_event"]["fail"]["cells"]
    assert document["by_event"]["fail"]["kind"] == "failure" and len(cells) == 9
    assert all((cell["events_a"], cell["events_b"], cell["verdict"]) == (0, 0, "unchanged") for cell in cells)
    assert all(0 < cell["mde_rise"] < 0.2 for cell in cells), "the gate says what it could have caught"
    text = _run(swept, "check", "clean", "clean again", "--event", "fail")
    assert text.returncode == 0 and text.stdout.startswith("passed  fail: 0 worse, 0 safer in 9 conditions; fail on worse")


@pytest.mark.parametrize("fail_on", FAIL_ON)
def test_a_declared_failure_neither_run_had_passes_under_every_fail_on(fail_on: str, tmp_path: Path) -> None:
    text, document = _check(_pair(tmp_path / "store", CLEAN, CLEAN), "--fail-on", fail_on)
    assert (text.code, document["passed"]) == (0, True)


@pytest.mark.parametrize("which", [0, 1], ids=["the first run", "the second run"])
def test_an_outcome_one_run_declares_and_neither_had_is_known(which: int, tmp_path: Path) -> None:
    declared = (DECLARED, None) if which == 0 else (None, DECLARED)
    text, document = _check(_pair(tmp_path / "store", CLEAN, CLEAN, declared))
    assert (text.code, document["passed"], document["by_event"]["fail"]["kind"]) == (0, True, "failure")


def test_a_declaration_that_lists_failures_and_no_outcomes_is_enough(tmp_path: Path) -> None:
    only_failures = Declaration(failures=("fail",))
    text, document = _check(_pair(tmp_path / "store", CLEAN, CLEAN, (only_failures, only_failures)))
    assert (text.code, document["passed"]) == (0, True)


def test_a_declared_outcome_that_is_neither_a_failure_nor_a_success_is_known(tmp_path: Path) -> None:
    neutral = Declaration(outcomes=("handed_over", "ok"), successes=("ok",))
    root = _pair(tmp_path / "store", CLEAN, CLEAN, (neutral, neutral))
    text, document = _check(root, "--fail-on", "any", event="handed_over")
    assert (text.code, document["passed"], document["by_event"]["handed_over"]["kind"]) == (0, True, None)
    ran = prove(root, "check", A, B, "--event", "handed_over")
    assert ran.code == 1 and "whether" in ran.err, "fail on worse still needs the event's kind"


@pytest.mark.parametrize("declared", [(DECLARED, DECLARED), (None, None)], ids=["declared", "undeclared"])
@pytest.mark.parametrize("verb", ["check", "diff", "report", "serve"])
def test_a_name_no_run_declares_or_holds_is_still_refused(verb: str, declared: Any, tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", CLEAN, CLEAN, declared)
    out = tmp_path / "report"
    more: dict[str, Sequence[str]] = {"report": ("--x", "case", "--out", str(out)), "serve": ("--x", "case")}
    ran = prove(root, verb, A, B, "--event", "fial", *more.get(verb, ()), "--json")
    assert (ran.code, ran.out, out.exists()) == (1, "", False), ran
    assert f'{verb}: event "fial" does not appear in either run' in ran.err


def test_with_no_declaration_a_failure_neither_run_had_is_still_refused(tmp_path: Path) -> None:
    ran = prove(_pair(tmp_path / "store", CLEAN, CLEAN, (None, None)), "check", A, B, "--event", "fail:failure")
    assert (ran.code, ran.out) == (1, "")
    assert 'event "fail" does not appear in either run. Present: ok.' in ran.err


def test_a_lost_condition_fails_a_gate_on_a_declared_failure_neither_run_had(tmp_path: Path) -> None:
    text, document = _check(_pair(tmp_path / "store", CLEAN, {"x": {"ok": 100}, "y": CRASHED}))
    assert (text.code, document["failed_for"]) == (4, ["no_outcome"])
    assert "case y" in document["sentence"]


def test_diff_report_and_serve_take_the_declared_failure_too(tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", CLEAN, CLEAN)
    ran = prove(root, "diff", A, B, "--event", "fail", "--json")
    document = strict(ran.out)
    assert (ran.code, document["verdict"], document["events"]) == (0, "no significant change", ["fail"])
    ran = prove(root, "report", A, B, "--x", "case", "--event", "fail", "--out", str(tmp_path / "pair"))
    assert ran.code == 0, ran.err
    ran = prove(root, "serve", A, B, "--x", "case", "--event", "fail", "--json")
    assert ran.code == 0, ran.err
    assert [panel["event"] for panel in strict(ran.out)["panels"]] == ["fail"]


@pytest.mark.parametrize("named", [("--event", "fail"), ()], ids=["named", "the declared events"])
def test_a_report_of_one_flawless_run_shows_the_declared_failure_at_zero(named: Sequence[str], tmp_path: Path) -> None:
    root = _pair(tmp_path / "store", CLEAN, CLEAN)
    ran = prove(root, "report", A, "--x", "case", *named, "--out", str(tmp_path / "one"), "--json")
    assert ran.code == 0, ran.err
    shares = strict(ran.out)["by_event"]["fail"]["cells"]
    assert [(cell["n"], cell["n_events"], cell["incidence"]) for cell in shares] == [(100, 0, 0.0)] * 2
