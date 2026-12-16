"""``sweep --resume`` runs no fewer replicates than its run was asked for.

A run started with ``--replicates N`` records ``N`` in its manifest
(``environment["sweep"]["replicates"]``). A resume used to plan with the sweep file's number
instead, so a run started with ``--replicates 10`` over a file that says 4, stopped and resumed
with a plain ``sweep --resume``, was marked complete with 10 rows for one condition and 4 for the
other.

- RR1 A resume given no ``--replicates`` runs the number the run recorded when the file gives
  fewer.
- RR2 A resume given that number, or more, runs it; a file that gives more grows the run, as
  before.
- RR3 A resume given fewer is refused before the target is imported or called: exit 1, one
  ``error:`` line naming both numbers, a ``next:`` line that is the same command without
  ``--replicates``, nothing on stdout and nothing written. A dry run is refused the same way.
- RR4 A run that recorded no replicates resumes with the file's number, as before.
- RR5 ``poisson_prove.executor.plan`` refuses a resume whose spec gives fewer replicates than the
  run's, as it refuses a spec that differs from the run in its target, and grows it with more.
- RR6 A run an earlier resume grew resumes at the size it was grown to: the run's number is the
  largest of the one it was started with and those its resumes recorded, and no fewer than the
  highest replicate stored plus one, for a resume that grew the run and was stopped by Ctrl-C
  before it recorded so.
- RR7 The sweep page says a resume keeps the run's replicates.
- RR8 A resume that grows the run records the number before it runs anything, so whatever ends it
  (Ctrl-C, the target ending the process, a refusal at its start), a plain resume that follows
  runs that many. ``environment["resumes"]`` still lists only the resumes that added rows.
- RR9 The line a stopped or failed resume ends with counts what is kept against the whole run's
  rollouts, not against the ones this resume had left to run.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from poisson_prove.executor import NotResumable, plan
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store

ROOT = Path(__file__).resolve().parents[1]

#: A target of its own, so a test can tell whether the sweep imported or called it. The name is
#: this file's alone: no installed package answers to it.
AGENT = "resume_replicates_agent"
AGENT_SOURCE = """\
import os

from poisson_prove.examples.mock_agent import rollout as _rollout

with open(os.environ["RESUME_REPLICATES_CALLS"], "a", encoding="utf-8") as _f:
    _f.write("import\\n")


def rollout(cfg, seed):
    path = os.environ["RESUME_REPLICATES_CALLS"]
    with open(path, "a", encoding="utf-8") as f:
        f.write("rollout\\n")
    with open(path, encoding="utf-8") as f:
        calls = f.read().count("rollout")
    if str(calls) == os.environ.get("RESUME_REPLICATES_CTRL_C_AT"):
        raise KeyboardInterrupt
    if str(calls) == os.environ.get("RESUME_REPLICATES_EXIT_AT"):
        raise SystemExit(0)
    return _rollout(cfg, seed)
"""

SPEC = """\
target_id = "mock-agent"
t_unit = "tool_calls"
replicates = 4

[axes.task_id]
type = "categorical"
values = ["search", "refund"]
"""
GATE = ("--max-mde", "1")


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str


@pytest.fixture(autouse=True)
def _empty_home_and_no_store_variables(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.delenv("PROOFLOAD_STORE", raising=False)
    monkeypatch.delenv("POISSON_PROVE_STORE", raising=False)
    monkeypatch.setenv("COLUMNS", "200")


@pytest.fixture
def calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "calls.txt"
    monkeypatch.setenv("RESUME_REPLICATES_CALLS", str(path))
    return path


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / f"{AGENT}.py").write_text(AGENT_SOURCE, encoding="utf-8")
    path = folder / "prove.toml"
    path.write_text(SPEC, encoding="utf-8")
    return path


def cli(*argv: str | Path) -> Result:
    from poisson_prove import cli as module

    out, err = StringIO(), StringIO()
    code = module.main([str(a) for a in argv], stdout=out, stderr=err, stdin=StringIO())
    return Result(code, out.getvalue(), err.getvalue())


def sweep(store: Path, spec: Path, *argv: str) -> Result:
    return cli("--store", store, "sweep", spec, "--target", f"{AGENT}:rollout", *argv)


def run_ids(store: Path) -> set[str]:
    return {p.name for p in store.iterdir() if (p / "manifest.json").is_file()}


def manifest_of(store: Path, run_id: str) -> dict[str, Any]:
    return json.loads((store / run_id / "manifest.json").read_text(encoding="utf-8"))


def listing(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def per_condition(store: Path, run_id: str) -> dict[str, list[int]]:
    rows = Store(store).read(run_id, meta=False)
    found: dict[str, list[int]] = {}
    for config, k in zip(rows["config"], rows["replicate_index"], strict=True):
        found.setdefault(config["task_id"], []).append(int(k))
    return {task: sorted(ks) for task, ks in found.items()}


def stopped_at_twelve(store: Path, spec: Path) -> str:
    """The task's reproduction: ``--replicates 10`` over a file that says 4, stopped after 12."""
    r = sweep(store, spec, "--replicates", "10", *GATE, "--max-rollouts", "12", "--yes")
    assert r.code == 3, r  # stopped short at --max-rollouts: the run is partial
    (run_id,) = run_ids(store)
    manifest = manifest_of(store, run_id)
    assert manifest["status"] == "partial"
    assert manifest["environment"]["sweep"]["replicates"] == 10
    assert len(Store(store).read(run_id, meta=False)) == 12
    return run_id


def assert_refusal(r: Result) -> tuple[str, list[str]]:
    """Exit 1, one ``error:`` line then only ``next:`` lines, nothing on stdout."""
    assert r.code == 1, r
    assert r.out == "", r.out
    lines = [line for line in r.err.splitlines() if not line.startswith("note: ")]
    assert lines and lines[0].startswith("error: "), r.err
    assert all(line.startswith("  next: ") for line in lines[1:]), r.err
    return lines[0], [line[len("  next: ") :] for line in lines[1:]]


# ---------- RR1 a plain resume ----------


def test_rr1_a_plain_resume_runs_the_replicates_the_run_was_started_with(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    r = cli("--store", store, "sweep", spec, "--resume", "--yes")
    assert r.code == 0, r
    assert manifest_of(store, run_id)["status"] == "complete"
    assert per_condition(store, run_id) == {"search": list(range(10)), "refund": list(range(10))}


def test_rr1_a_plain_resume_dry_run_plans_the_recorded_replicates(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    r = cli("--store", store, "sweep", spec, "--resume", run_id, "--dry-run", "--json")
    assert r.code == 0, r
    doc = json.loads(r.out)
    assert doc["plan"]["replicates"] == 10
    assert doc["plan"]["rollouts"] == 8


# ---------- RR2 the same number, or more ----------


def test_rr2_a_resume_given_the_recorded_replicates_runs_them(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    r = sweep(store, spec, "--resume", run_id, "--replicates", "10", "--yes")
    assert r.code == 0, r
    assert manifest_of(store, run_id)["status"] == "complete"
    assert per_condition(store, run_id) == {"search": list(range(10)), "refund": list(range(10))}


def test_rr2_a_resume_given_more_replicates_grows_the_run(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    r = sweep(store, spec, "--resume", run_id, "--replicates", "12", "--yes")
    assert r.code == 0, r
    assert per_condition(store, run_id) == {"search": list(range(12)), "refund": list(range(12))}


def test_rr2_a_file_that_gives_more_grows_the_run(spec: Path, tmp_path: Path, calls: Path) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    spec.write_text(SPEC.replace("replicates = 4", "replicates = 12"), encoding="utf-8")
    r = cli("--store", store, "sweep", spec, "--resume", "--yes")
    assert r.code == 0, r
    assert per_condition(store, run_id) == {"search": list(range(12)), "refund": list(range(12))}


# ---------- RR3 fewer given ----------


@pytest.mark.parametrize("given", ["9", "4"], ids=["fewer", "the-files"])
@pytest.mark.parametrize("dry_run", [False, True], ids=["sweep", "dry-run"])
def test_rr3_a_resume_given_fewer_replicates_is_refused_before_anything_runs(
    spec: Path, tmp_path: Path, calls: Path, given: str, dry_run: bool
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    calls.unlink()
    before = listing(store)
    tail = ("--dry-run",) if dry_run else ("--yes",)
    r = sweep(store, spec, "--resume", run_id, "--replicates", given, *tail)
    error, nexts = assert_refusal(r)
    assert "--replicates" in error, error
    assert f" {given}" in error and " 10 " in error, error
    assert nexts, r.err
    assert "--replicates" not in nexts[0] and "--resume" in nexts[0], nexts
    assert not calls.exists(), calls.read_text(encoding="utf-8")
    assert listing(store) == before


def test_rr3_the_next_line_resumes_the_run(spec: Path, tmp_path: Path, calls: Path) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    r = sweep(store, spec, "--resume", run_id, "--replicates=8", "--yes")
    _, nexts = assert_refusal(r)
    words = nexts[0].split()
    assert words[0] == "poisson-prove" and not any(w.startswith("--replicates") for w in words)
    r = cli(*words[1:])
    assert r.code == 0, r
    assert per_condition(store, run_id) == {"search": list(range(10)), "refund": list(range(10))}


# ---------- RR4 a run that recorded none ----------


def test_rr4_a_run_that_recorded_no_replicates_resumes_with_the_files(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    path = store / run_id / "manifest.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    del doc["environment"]["sweep"]["replicates"]
    path.write_text(json.dumps(doc), encoding="utf-8")
    r = cli("--store", store, "sweep", spec, "--resume", "--yes")
    assert r.code == 0, r
    assert manifest_of(store, run_id)["status"] == "complete"
    assert per_condition(store, run_id) == {"search": list(range(10)), "refund": list(range(4))}


# ---------- RR5 executor.plan ----------


def test_rr5_executor_plan_resumes_with_the_recorded_replicates(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    from_file = SweepSpec.load(spec)
    assert from_file.replicates == 4
    with pytest.raises(NotResumable) as caught:
        plan(from_file, Store(store), resume=run_id)
    assert "10" in str(caught.value) and "4" in str(caught.value), caught.value
    p = plan(dataclasses.replace(from_file, replicates=10), Store(store), resume=run_id)
    assert p.resumed and p.already_stored == 12 and len(p.pairs) == 8
    assert sorted(pair.replicate_index for pair in p.pairs) == [2, 3, 4, 5, 6, 7, 8, 9]
    grown = plan(dataclasses.replace(from_file, replicates=12), Store(store), resume=run_id)
    assert grown.resumed and len(grown.pairs) == 12


def test_rr5_executor_plan_resumes_a_run_that_recorded_none_with_the_specs(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    path = store / run_id / "manifest.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    del doc["environment"]["sweep"]["replicates"]
    path.write_text(json.dumps(doc), encoding="utf-8")
    p = plan(SweepSpec.load(spec), Store(store), resume=run_id)
    assert p.resumed and len(p.pairs) == 2


# ---------- RR6 a run an earlier resume grew ----------


def test_rr6_a_grown_run_resumes_at_the_size_it_was_grown_to(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    r = sweep(store, spec, "--resume", run_id, "--replicates", "12", "--max-rollouts", "2", "--yes")
    assert r.code == 3, r  # grown and stopped again: still partial
    manifest = manifest_of(store, run_id)
    assert manifest["status"] == "partial"
    assert manifest["environment"]["sweep"]["replicates"] == 10
    assert [e["replicates_after"] for e in manifest["environment"]["resumes"]] == [12]
    error, _ = assert_refusal(
        sweep(store, spec, "--resume", run_id, "--replicates", "10", "--dry-run")
    )
    assert " 10" in error and " 12 " in error, error
    r = cli("--store", store, "sweep", spec, "--resume", "--yes")
    assert r.code == 0, r
    assert per_condition(store, run_id) == {"search": list(range(12)), "refund": list(range(12))}


def test_rr6_a_run_grown_by_a_resume_stopped_by_ctrl_c_resumes_at_the_grown_size(
    spec: Path, tmp_path: Path, calls: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    calls.unlink()
    monkeypatch.setenv("RESUME_REPLICATES_CTRL_C_AT", "6")
    r = sweep(store, spec, "--resume", run_id, "--replicates", "12", "--yes")
    assert r.code == 130, r
    monkeypatch.delenv("RESUME_REPLICATES_CTRL_C_AT")
    manifest = manifest_of(store, run_id)
    assert manifest["status"] == "partial" and not manifest["environment"].get("resumes")
    rows = per_condition(store, run_id)
    assert rows["search"] == list(range(12)) and len(rows["refund"]) < 10, rows
    r = cli("--store", store, "sweep", spec, "--resume", "--yes")
    assert r.code == 0, r
    assert per_condition(store, run_id) == {"search": list(range(12)), "refund": list(range(12))}


# ---------- RR8 the grown number is recorded before anything runs ----------


@pytest.mark.parametrize(
    ("variable", "code"), [("RESUME_REPLICATES_CTRL_C_AT", 130), ("RESUME_REPLICATES_EXIT_AT", 3)]
)
def test_rr8_a_grown_resume_ended_in_its_second_rollout_leaves_the_run_at_the_grown_size(
    spec: Path, tmp_path: Path, calls: Path, monkeypatch: pytest.MonkeyPatch, variable: str, code: int
) -> None:
    """One row of replicate 10 is stored and none of replicate 11, so the stored rows alone say
    11: the number has to come from the manifest."""
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    calls.unlink()
    monkeypatch.setenv(variable, "2")
    r = sweep(store, spec, "--resume", run_id, "--replicates", "12", "--yes")
    assert r.code == code, r
    monkeypatch.delenv(variable)
    assert len(Store(store).read(run_id, meta=False)) == 13
    assert not manifest_of(store, run_id)["environment"].get("resumes")
    r = cli("--store", store, "sweep", spec, "--resume", "--yes")
    assert r.code == 0, r
    assert per_condition(store, run_id) == {"search": list(range(12)), "refund": list(range(12))}


def test_rr8_a_grown_resume_refused_at_its_start_leaves_the_run_at_the_grown_size(
    spec: Path, tmp_path: Path, calls: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from poisson_prove.core import _ops
    from poisson_prove.executor import ExecutorError

    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)

    def refuses(*args: Any, **kwargs: Any) -> Any:
        raise ExecutorError("refused before the first rollout")

    with monkeypatch.context() as patched:
        patched.setattr(_ops, "run_local", refuses)
        r = sweep(store, spec, "--resume", run_id, "--replicates", "12", "--yes")
        assert r.code == 3, r
    r = cli("--store", store, "sweep", spec, "--resume", "--yes")
    assert r.code == 0, r
    assert per_condition(store, run_id) == {"search": list(range(12)), "refund": list(range(12))}


def test_rr8_a_resume_that_does_not_grow_the_run_records_no_number(
    spec: Path, tmp_path: Path, calls: Path
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    before = manifest_of(store, run_id)["environment"]
    r = sweep(store, spec, "--resume", run_id, "--max-rollouts", "2", "--yes")
    assert r.code == 3, r
    after = manifest_of(store, run_id)["environment"]
    assert set(after) - set(before) == {"resumes"}


# ---------- RR9 the kept line of a stopped resume ----------


@pytest.mark.parametrize(
    ("variable", "code"), [("RESUME_REPLICATES_CTRL_C_AT", 130), ("RESUME_REPLICATES_EXIT_AT", 3)]
)
def test_rr9_a_stopped_resume_counts_what_is_kept_against_the_whole_run(
    spec: Path,
    tmp_path: Path,
    calls: Path,
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    code: int,
) -> None:
    store = tmp_path / "store"
    run_id = stopped_at_twelve(store, spec)
    calls.unlink()
    monkeypatch.setenv(variable, "2")
    r = sweep(store, spec, "--resume", run_id, "--replicates", "12", "--yes", "--json")
    assert r.code == code, r
    assert "13 of 24 rollouts kept" in json.loads(r.out)["sentence"], r.out


# ---------- RR7 the page ----------


def test_rr7_the_sweep_page_says_a_resume_keeps_its_replicates() -> None:
    page = (ROOT / "docs" / "commands" / "sweep.md").read_text(encoding="utf-8")
    flat = " ".join(page.split())
    assert (
        "`--resume [RUN]` continues a partial run where it stopped, with its salt and its replicates"
        in flat
    )
