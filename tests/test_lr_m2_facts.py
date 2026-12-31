"""The lab release, module M2: what a run says about itself. The frozen tests for invariants F1 to
F11 and B1 to B3, B5 to B7 (Lab Release Spec section 4; LR-18 to LR-28 as ruled 2026-11-28). B4,
the figure against the comparison's own limit, is in ``test_lr_m2_baseline_math.py``.

What M2 adds, in one line: each entry of ``runs --json`` gains ``run_salt``, ``target``,
``tally``, ``outcomes``, ``cost`` and ``baseline``; each ``sweep --json`` document with a plan
gains ``run_salt`` and ``target_file``, and a finished or stopped one ``outcomes`` and
``baseline``; a new run's manifest records what it was priced at (``environment.cost``, the
artifact format's 1.3). No text a person reads changes. No test here calls a model, a cloud
account or any paid service.

**Readings, named here** (each a point section 4 leaves open, read one way and lettered).

- (a) *Declared order* (F3). A manifest holds each of its declared lists sorted, so "declared
  ones first in declared order" is read as: the declared ``outcomes``, then the declared
  ``failures``, then the declared ``successes``, each as the manifest holds it and each name
  once; then every other outcome the rows hold, sorted.
- (b) *The family* (B2). "The run's conditions times its events" counts the conditions that have
  a cell, which are the conditions holding at least one conversation with an outcome: it is what
  a comparison of the run with itself counts, and B4 needs the two equal.
- (c) *``n`` and ``n_events``* (B3). ``n`` is the condition's stored rows that have an outcome,
  and ``n_events`` those among them whose outcome is the event; ``rate`` is the one divided by
  the other. One run's rows share its horizon, so "by the horizon" cuts nothing here.
- (d) *No room before cannot be flagged* (B5). A direction with no room says ``no room`` whatever
  the design; in a design where no lone condition can be flagged, each direction that has room
  is null with ``cannot be flagged``. That is the order the comparison's own limits take.
- (e) *The recorded price* (F7). Every run this build opens records ``environment.cost`` with its
  three keys, null where nothing was declared, so its entry always has ``cost``. ``rollouts``
  counts every stored row, the ones with no outcome among them. ``agent_usd`` is the rate as the
  spec writes it times that count, in decimal, then one float.
- (f) *``target_file``* (F5) is held on this machine only: a file beside the spec (through a
  symbolic link, resolved), two copies of one module, and a module with no source file. Modal
  and a cloud account are not called by any test.
- (g) *No text moves* (F10). ``tests/fixtures/text-0.5.0`` holds what Poisson Prove 0.5.0 from
  PyPI printed without ``--json`` for ``runs``, a plan, a done block and a stopped block, over
  the stability corpus's folder; this build's stdout for the same words is those bytes, a
  duration aside.
- (h) *No word of chance* (B6) is read over every document the world's commands print and over
  each paragraph or table row of the docs that names ``baseline`` in backticks.
- (i) *Quick* (B7). The limit is twice the work the command cannot avoid on the same store,
  measured in the test's own process (each run's rows read once, each distinct figure computed
  once), and three seconds for the process and the printing. Measured 2026-11-30 on 200 runs of
  the quickstart's design: 0.5.0 takes 0.8 s, a build that computes each figure once 3.6 to 4.8 s,
  and one that computes every cell's figure afresh over a minute.
- (j) *The docs and the CHANGELOG* are pinned by facts, not sentences: the names in backticks,
  the page's rows in the layout ``test_lr_m1_contract.py`` reads, and the version each key
  arrived in.

**The world** is ``lr_m2_support``'s: eleven runs swept by this build once a session.

**Suite.** The code suite. Every command runs as a child process.

**Invariant-to-test map**

| invariant | tests |
|---|---|
| F1 the run's salt and target | ``test_f1_*`` |
| F2 the tally | ``test_f2_*`` |
| F3 how the conversations ended | ``test_f3_*`` |
| F4 the sweep's documents | ``test_f4_*`` |
| F5 ``target_file`` is the file that was loaded | ``test_f5_*`` |
| F6 ``target_file`` is nowhere on disk | ``test_f6_*`` |
| F7 the recorded price | ``test_f7_*`` |
| F8 a run from before | ``test_f8_*`` |
| F9 the spec's identity is untouched | ``test_f9_*`` |
| F10 no text moves | ``test_f10_*`` |
| F11 the artifact format is 1.3 | ``test_f11_*`` |
| B1 when the block is there | ``test_b1_*`` |
| B2 its events and family | ``test_b2_*`` |
| B3 its counts | ``test_b3_*`` |
| B5 no room, cannot be flagged | ``test_b5_*`` |
| B6 no word of chance | ``test_b6_*`` |
| B7 ``runs --json`` stays quick | ``test_b7_*`` |
| section 4.5, 2.2: the pages, the promise's rows, the CHANGELOG | ``test_the_*`` |
"""

from __future__ import annotations

import hashlib
import json
import os
import py_compile
import re
import resource
import shutil
import subprocess
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
import pyarrow.parquet as pq
import pytest

import lr_m2_support as m2
import test_lr_m1_contract as m1
from conftest import PACKAGED_QUICKSTART, shared
from poisson_prove import stats
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store, config_hash
from poisson_prove.trace import Declaration
from wording_support import ended_since, plan_since, without_next

T = TypeVar("T")

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
TEXT = Path(__file__).resolve().parent / "fixtures" / "text-0.5.0"
TEXT_INDEX: dict[str, Any] = json.loads((TEXT / "text.json").read_text(encoding="utf-8"))

#: The world's runs by name, and which of them have a ``baseline`` (B1).
WITH_BASELINE = ("base", "paired", "fresh", "patchy", "plain", "tiny", "gained", "lost")
WITHOUT_BASELINE = ("partial", "raised", "kindless")
RUNS = (*WITH_BASELINE, *WITHOUT_BASELINE)
#: The sweeps that ran to an end or stopped after work started, by the run each wrote to.
SWEPT = {name: name for name in ("base", "paired", "fresh", "partial", "raised", "patchy", "plain", "kindless", "tiny")}
SWEPT |= {"gained": "gained", "gained-resumed": "gained", "lost": "lost", "lost-resumed": "lost"}
STOPPED_SWEEPS = ("partial", "raised", "gained", "lost")
TALLY_KEYS = ["rows", "with_outcome", "no_outcome", "timed_out", "infra", "other"]
COST_KEYS = {"agent_usd_per_rollout", "agent_basis", "rollouts", "agent_usd", "compute_usd", "total_usd"}
RECORDED_KEYS = {"agent_usd_per_rollout", "agent_basis", "compute_usd"}
BLOCK_KEYS = {"events", "horizon", "test", "q", "power", "family", "level", "by_event"}
CELL_KEYS = {"config_hash", "config", "n", "n_events", "rate", "mde_rise", "mde_fall", "mde_rise_note", "mde_fall_note"}
CHANCE = ("by chance", "noise", "can move")


class World:
    """The world as the tests read it: each command's document, the entries of ``runs --json`` by
    name, and the store through Prove's own reader."""

    def __init__(self, built: dict[str, Any]) -> None:
        self.work = Path(built["work"])
        self.kept: dict[str, m2.Kept] = {name: tuple(value) for name, value in built["kept"].items()}  # type: ignore[misc]
        self.store = Store(self.work / "runs")

    def doc(self, name: str, code: int = 0) -> dict[str, Any]:
        found, document, err = self.kept[name]
        assert found == code and document is not None, (name, found, err)
        return document

    def swept(self, name: str) -> dict[str, Any]:
        """A sweep's document: one that stopped after work started exits 3, any other 0."""
        document = self.doc(name, 3 if name in STOPPED_SWEEPS else 0)
        assert document["verdict"] == ("stopped" if name in STOPPED_SWEEPS else "done"), (name, document["verdict"])
        return document

    @property
    def entries(self) -> dict[str, dict[str, Any]]:
        found = {entry["run_name"]: entry for entry in self.doc("runs")["runs"]}
        assert sorted(found) == sorted(RUNS), sorted(found)
        return found

    def manifest_file(self, name: str) -> dict[str, Any]:
        path = self.work / "runs" / self.entries[name]["run_id"] / "manifest.json"
        return dict(json.loads(path.read_text(encoding="utf-8")))


@pytest.fixture(scope="session")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return World(shared(tmp_path_factory, "lr-m2-world", m2.build_world))


# ---------- F1: the run's salt and target ----------


@pytest.mark.parametrize("name", RUNS)
def test_f1_every_entry_has_the_runs_salt_its_target_its_tally_and_its_outcomes(name: str, world: World) -> None:
    """F1, LR-18, LR-19, LR-22: the four keys are in every entry, of every kind of run; the salt
    is the manifest's, and the target the rollout the manifest recorded, as ``module:function``."""
    entry = world.entries[name]
    assert {"run_salt", "target", "tally", "outcomes"} <= set(entry), sorted(entry)
    manifest = world.store.manifest(entry["run_id"])
    assert isinstance(entry["run_salt"], str) and entry["run_salt"] == manifest.run_salt, entry["run_salt"]
    assert entry["target"] == manifest.environment["import_path"], entry["target"]
    assert re.fullmatch(r"m2_targets:rollout(_\w+)?", entry["target"]), entry["target"]


def test_f1_runs_paired_at_sweep_time_share_a_salt_and_unpaired_runs_do_not(world: World) -> None:
    salts = {name: entry["run_salt"] for name, entry in world.entries.items()}
    assert salts["paired"] == salts["base"] == "m2-base", salts
    others = [salts[name] for name in RUNS if name != "paired"]
    assert len(set(others)) == len(others), salts


def test_f1_a_run_that_recorded_no_target_lists_target_null(world: World, tmp_path: Path) -> None:
    """Section 4.4: a run with no recorded ``import_path`` has ``target`` null, and is listed."""
    work = Path(shutil.copytree(world.work, tmp_path / "work"))
    path = work / "runs" / world.entries["base"]["run_id"] / "manifest.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    del record["environment"]["import_path"]
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    ran = m1.prove(work, "runs", "--json", "--store", "runs")
    assert ran.code == 0, ran.err
    targets = {entry["run_name"]: entry["target"] for entry in ran.doc["runs"]}
    assert targets["base"] is None and targets["fresh"] == "m2_targets:rollout", targets


# ---------- F2: the tally ----------


@pytest.mark.parametrize("name", RUNS)
def test_f2_tally_is_the_stores_tally_and_agrees_with_rows_and_no_outcome(name: str, world: World) -> None:
    """F2: the six counts, in ``RunTally``'s order, equal to the store's own count of the run's
    rows; the entry's older ``rows`` and ``no_outcome`` say the same."""
    entry = world.entries[name]
    tally = entry["tally"]
    assert list(tally) == TALLY_KEYS and all(type(value) is int for value in tally.values()), tally
    assert tally == world.store.tally(entry["run_id"]).to_dict(), tally
    assert (tally["rows"], tally["no_outcome"]) == (entry["rows"], entry["no_outcome"]), (tally, entry["rows"], entry["no_outcome"])


# ---------- F3: how the conversations ended ----------


def declared_names(declared: Declaration | None) -> list[str]:
    """Reading (a)."""
    if declared is None:
        return []
    return list(dict.fromkeys([*declared.outcomes, *declared.failures, *declared.successes]))


@pytest.mark.parametrize("name", RUNS)
def test_f3_outcomes_counts_every_stored_row_once_by_how_it_ended(name: str, world: World) -> None:
    """F3, LR-23, reading (a): one key per outcome the run declares, a count of 0 included, then
    one per other outcome its rows hold, sorted; each count is the rows ``Store.read`` returns with
    that outcome, and they sum to the rows that have one."""
    entry = world.entries[name]
    outcomes = entry["outcomes"]
    assert list(outcomes) == ["by_name", "successes", "failures"], list(outcomes)
    held = world.store.read(entry["run_id"], meta=False)["outcome"].dropna().value_counts().to_dict()
    declared = declared_names(world.store.manifest(entry["run_id"]).declared)
    order = [*declared, *sorted(set(held) - set(declared))]
    assert list(outcomes["by_name"]) == order, (list(outcomes["by_name"]), order)
    assert outcomes["by_name"] == {outcome: int(held.get(outcome, 0)) for outcome in order}, outcomes["by_name"]
    assert all(type(count) is int for count in outcomes["by_name"].values()), outcomes["by_name"]
    assert sum(outcomes["by_name"].values()) == entry["tally"]["with_outcome"], outcomes


def test_f3_a_declared_outcome_no_row_has_is_at_0_and_the_undeclared_ones_follow_the_declared_sorted(world: World) -> None:
    """F3 in the world's own names: ``unused`` is declared and never happens; ``plain`` declares
    two failures and its rows also hold two outcomes it does not declare; ``kindless`` declares
    nothing; and no conversation of ``raised`` ended in anything."""
    by_name = {name: world.entries[name]["outcomes"]["by_name"] for name in ("base", "plain", "kindless", "raised")}
    assert by_name["base"] == {"escalated": 4, "resolved": 22, "timeout": 6, "unused": 0, "violated": 4}, by_name["base"]
    assert list(by_name["plain"]) == ["timeout", "violated", "escalated", "resolved"], by_name["plain"]
    assert list(by_name["kindless"]) == ["escalated", "resolved", "timeout", "violated"], by_name["kindless"]
    assert by_name["raised"] == dict.fromkeys(["escalated", "resolved", "timeout", "unused", "violated"], 0), by_name["raised"]


@pytest.mark.parametrize("name", RUNS)
def test_f3_successes_and_failures_are_the_sums_over_the_declared_kinds_and_null_when_none_is_declared(name: str, world: World) -> None:
    """F3, LR-23: the resolved count of a finished baseline is ``outcomes.by_name.resolved``, or
    ``outcomes.successes`` when ``resolved`` is its one declared success."""
    entry = world.entries[name]
    outcomes, declared = entry["outcomes"], world.store.manifest(entry["run_id"]).declared

    def total(kind: tuple[str, ...]) -> int | None:
        return sum(outcomes["by_name"][outcome] for outcome in kind) if kind else None

    wanted = (None, None) if declared is None else (total(declared.successes), total(declared.failures))
    assert (outcomes["successes"], outcomes["failures"]) == wanted, (outcomes, wanted)
    assert all(value is None or type(value) is int for value in wanted)


# ---------- F4: the sweep's documents ----------


def test_f4_a_plan_carries_the_salt_its_run_would_take_and_target_file(world: World) -> None:
    """F4, LR-18, LR-20: a plan's document has both at its top: the salt given, or the salt of
    the run it pairs with."""
    salted, paired = world.doc("plan-salted"), world.doc("plan-paired")
    assert salted["verdict"] == paired["verdict"] == "plan"
    assert salted["run_salt"] == "a-salt-given" and paired["run_salt"] == world.entries["base"]["run_salt"], (salted["run_salt"], paired["run_salt"])
    assert "target_file" in salted and "target_file" in paired
    assert not {"outcomes", "baseline"} & set(salted), sorted(salted)


@pytest.mark.parametrize("name", list(SWEPT))
def test_f4_a_finished_or_stopped_sweep_carries_its_runs_salt_its_target_file_and_its_outcomes(name: str, world: World) -> None:
    """F4: the salt is the run's own, a resumed segment's included, and ``outcomes`` is what the
    run's entry in ``runs --json`` says once the sweep has ended."""
    document = world.swept(name)
    entry = world.entries[SWEPT[name]]
    assert document["run_id"] == entry["run_id"]
    assert document["run_salt"] == world.store.manifest(entry["run_id"]).run_salt, document["run_salt"]
    assert document["target_file"] == os.path.realpath(world.work / "m2_targets.py"), document["target_file"]
    if name not in ("gained", "lost"):  # the two that were resumed afterwards hold more rows now
        assert document["outcomes"] == entry["outcomes"], (document["outcomes"], entry["outcomes"])


def test_f4_a_sweep_that_stopped_says_how_the_rows_it_kept_ended(world: World) -> None:
    opened, resumed = world.swept("gained"), world.swept("gained-resumed")
    assert sum(opened["outcomes"]["by_name"].values()) == opened["rows"] == 5, opened["outcomes"]
    assert sum(resumed["outcomes"]["by_name"].values()) == resumed["rows"] == m2.ROWS, resumed["outcomes"]


# ---------- F5: target_file is the file that was loaded ----------

SPEC_OF = """\
target = "{module}:rollout"
target_id = "loaded"
t_unit = "turns"
replicates = 2

[axes.task]
type = "categorical"
values = ["a", "b"]
"""
COPY = 'from poisson_prove import Episode\n\n\ndef rollout(cfg, seed):\n    return Episode(outcome="from_{where}", t=1.0, horizon=2.0)\n'


def folder_of(path: Path, module: str, where: str = "spec") -> Path:
    path.mkdir(parents=True)
    (path / "prove.toml").write_text(SPEC_OF.format(module=module), encoding="utf-8")
    (path / f"{module}.py").write_text(COPY.format(where=where), encoding="utf-8")
    return path


@pytest.mark.parametrize("how", ["--dry-run", "--yes"])
def test_f5_target_file_is_the_resolved_full_path_of_the_file_beside_the_spec(how: str, tmp_path: Path) -> None:
    """F5, LR-20: the spec is named through a symbolic link to its folder, and ``target_file`` is
    the file itself, links resolved, in the plan and in the finished sweep alike."""
    real = folder_of(tmp_path / "real", "beside")
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    ran = m1.prove(tmp_path, "sweep", "link/prove.toml", how, "--json", "--store", "runs", "--max-mde", "1")
    assert ran.code == 0, ran.err
    wanted = os.path.realpath(real / "beside.py")
    assert ran.doc["target_file"] == wanted and os.path.isabs(wanted) and "link" not in Path(wanted).parts, ran.doc["target_file"]


@pytest.mark.parametrize("how", ["--dry-run", "--yes"])
def test_f5_with_two_copies_of_the_module_target_file_names_the_one_the_sweep_imports(how: str, tmp_path: Path) -> None:
    """F5: one copy is beside the spec and one is elsewhere, on ``PYTHONPATH``, where a plain
    ``find_spec`` in another folder finds it first. The sweep imports the copy beside the spec
    (its rows say so), and ``target_file`` names that copy, in the plan too, where nothing has
    been imported yet."""
    spec = folder_of(tmp_path / "work", "twice")
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "twice.py").write_text(COPY.format(where="elsewhere"), encoding="utf-8")
    path = os.pathsep.join([str(m1.SRC), str(other)])
    ran = m1.prove(tmp_path, "sweep", "work/prove.toml", how, "--json", "--store", "runs", "--max-mde", "1", PYTHONPATH=path)
    assert ran.code == 0, ran.err
    if how == "--yes":
        assert set(Store(tmp_path / "runs").read(ran.doc["run_id"], meta=False)["outcome"]) == {"from_spec"}
    assert ran.doc["target_file"] == os.path.realpath(spec / "twice.py"), ran.doc["target_file"]


def test_f5_a_module_with_no_source_file_has_target_file_null(tmp_path: Path) -> None:
    """F5, LR-20: the target's module is byte code alone, with no ``.py`` anywhere; the plan is
    still printed, and ``target_file`` is null."""
    spec = folder_of(tmp_path / "work", "sourceless")
    py_compile.compile(str(spec / "sourceless.py"), cfile=str(spec / "sourceless.pyc"), doraise=True)
    (spec / "sourceless.py").unlink()
    ran = m1.prove(spec, "sweep", "prove.toml", "--dry-run", "--json", "--store", "runs", "--max-mde", "1")
    assert ran.code == 0, ran.err
    assert "target_file" in ran.doc and ran.doc["target_file"] is None, ran.doc.get("target_file")


# ---------- F6: target_file is nowhere on disk ----------


def holds(path: Path, words: list[str]) -> list[str]:
    """Which of ``words`` a stored file holds: a Parquet part by its decoded rows, any other file
    by its bytes."""
    if path.suffix == ".parquet":
        text = json.dumps(pq.read_table(path).to_pylist(), default=str)
        return [word for word in words if word in text or json.dumps(word)[1:-1] in text]
    raw = path.read_bytes()
    return [word for word in words if word.encode("utf-8") in raw or json.dumps(word)[1:-1].encode("utf-8") in raw]


def test_f6_no_file_under_the_store_holds_target_file(tmp_path: Path) -> None:
    """F6, LR-21: after two sweeps, a saved comparison, a report and the dashboard, nothing in the
    store holds the path ``sweep --json`` printed, nor the folder it is in: not a manifest, not an
    event log, not a row, not a saved result, not a page. Held on runs whose rollouts all
    returned: a rollout that raises has stored its traceback, paths and all, since before M2."""
    work = m2.write_folder(tmp_path / "work")
    first = m2.swept(work, "facts.toml", "--name", "base")
    second = m2.swept(work, "facts.toml", "--name", "paired", "--pair-with", "base", "--target", "m2_targets:rollout_other")
    assert first.code == 0 and second.code == 0, (first.err, second.err)
    for argv in (("diff", "base", "paired", "--save"), ("report", "base", "paired", "--x", "scenario", "--out", str(tmp_path / "out")), ("ui",)):
        ran = m1.prove(work, *argv, "--store", "runs")
        assert ran.code == 0, (argv, ran.err)
    printed = first.doc["target_file"]
    assert printed == second.doc["target_file"] == os.path.realpath(work / "m2_targets.py")
    words = [printed, str(Path(printed).parent)]
    files = [path for path in (work / "runs").rglob("*") if path.is_file()]
    assert {"manifest.json", "events.jsonl"} <= {path.name for path in files} and any(".poisson" in path.parts for path in files)
    found = {str(path.relative_to(work)): hit for path in files if (hit := holds(path, words))}
    assert not found, found


# ---------- F7: the recorded price ----------


@pytest.mark.parametrize(("name", "recorded"), [
    ("base", {"agent_usd_per_rollout": 0.07, "agent_basis": m2.BASIS, "compute_usd": 0}),
    ("plain", {"agent_usd_per_rollout": None, "agent_basis": None, "compute_usd": 0}),
])
def test_f7_a_new_runs_manifest_records_what_its_spec_declared_and_what_its_plan_gave_for_compute(name: str, recorded: dict[str, Any], world: World) -> None:
    """F7, LR-24, reading (e): ``environment.cost`` has its three keys, the agent's two as the
    spec's ``[cost]`` declares them and null with no table; a run on this machine has compute 0.
    The table itself stays out of the recorded spec."""
    environment = world.manifest_file(name)["environment"]
    assert environment["cost"] == recorded and set(environment["cost"]) == RECORDED_KEYS, environment.get("cost")
    assert "cost" not in environment["sweep"], sorted(environment["sweep"])


@pytest.mark.parametrize(("name", "rows"), [("base", 36), ("patchy", 36), ("partial", 5)])
def test_f7_an_entrys_cost_is_the_declared_rate_times_the_rows_the_run_holds_with_no_float_drift(name: str, rows: int, world: World) -> None:
    """F7, LR-25: ``rollouts`` is the run's stored rows, whatever the plan priced; ``agent_usd``
    is the product as the plan computes it, from the rate as written (0.07 times 36 is 2.52, where
    the two floats multiplied give 2.5200000000000005); ``total_usd`` is the sum."""
    cost = world.entries[name]["cost"]
    assert set(cost) == COST_KEYS, sorted(cost)
    exact = float(Decimal(m2.RATE) * rows)
    assert exact != float(m2.RATE) * rows, "this rate and count no longer show a drift"
    assert (cost["rollouts"], cost["agent_usd"], cost["total_usd"]) == (rows, exact, exact), cost
    assert (cost["agent_usd_per_rollout"], cost["agent_basis"], cost["compute_usd"]) == (0.07, m2.BASIS, 0), cost
    assert type(cost["rollouts"]) is int and world.store.count(world.entries[name]["run_id"]) == rows


def test_f7_with_nothing_declared_the_agents_part_and_the_total_are_null(world: World) -> None:
    cost = world.entries["plain"]["cost"]
    wanted = {"agent_usd_per_rollout": None, "agent_basis": None, "rollouts": 36, "agent_usd": None, "compute_usd": 0, "total_usd": None}
    assert cost == wanted, cost


# ---------- F9, and F7's last sentence: a resume ----------


@pytest.mark.parametrize(("name", "rate"), [("gained", None), ("lost", 0.07)])
def test_f9_a_partial_run_resumes_from_a_spec_that_gained_or_lost_its_cost_table_and_keeps_the_price_it_opened_with(name: str, rate: float | None, world: World) -> None:
    """F9: the table is no part of the spec's identity, so the resume is not refused, either way
    round. F7: the run keeps what it recorded when it was opened; the resumed segment's spec does
    not rewrite it, and the entry's product is over the rows it holds now."""
    assert world.kept[f"{name}-resumed"][0] == 0, world.kept[f"{name}-resumed"][2]
    entry = world.entries[name]
    assert (entry["status"], entry["rows"]) == ("complete", m2.ROWS), entry
    assert world.manifest_file(name)["environment"]["cost"]["agent_usd_per_rollout"] == rate
    wanted = None if rate is None else float(Decimal(m2.RATE) * m2.ROWS)
    assert (entry["cost"]["agent_usd_per_rollout"], entry["cost"]["rollouts"], entry["cost"]["agent_usd"]) == (rate, m2.ROWS, wanted), entry["cost"]


# ---------- F8: a run from before ----------

OLD_STORES = ("quickstart-runs", "words-runs", "kindless-runs", "listing-runs")


def digest(folder: Path) -> dict[str, str]:
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.rglob("*")) if path.is_file()}


@pytest.mark.parametrize("store", OLD_STORES)
def test_f8_a_run_0_5_0_stored_lists_with_its_facts_and_no_cost_and_no_stored_byte_moves(store: str, tmp_path: Path) -> None:
    """F8: over the corpus's stores, written by 0.5.0, every entry has ``run_salt``, ``target``,
    ``tally`` and ``outcomes`` from what the run recorded then, ``baseline`` exactly when it
    qualifies (B1), and no ``cost``; listing them changes no file of the store."""
    work = m1.work_copy(tmp_path)
    before = digest(work / store)
    # Moved by M2A-1 (2026-11-30 19:20) and M2B-1 (2026-12-02): the figure comes only with --baseline.
    ran = m1.prove(work, "runs", "--json", "--baseline", "--store", store)
    assert ran.code == 0, ran.err
    assert digest(work / store) == before
    reader = Store(work / store)
    assert ran.doc["runs"], store
    for entry in ran.doc["runs"]:
        manifest = reader.manifest(entry["run_id"])
        assert "cost" not in manifest.environment and "cost" not in entry, (entry["run_name"], sorted(entry))
        assert (entry["run_salt"], entry["target"]) == (manifest.run_salt, manifest.environment.get("import_path")), entry["run_name"]
        assert entry["tally"] == reader.tally(entry["run_id"]).to_dict(), entry["run_name"]
        assert sum(entry["outcomes"]["by_name"].values()) == entry["tally"]["with_outcome"], entry["run_name"]
        assert ("baseline" in entry) == qualifies(reader, entry["run_id"]), entry["run_name"]


# ---------- F10: no text moves ----------

DURATION = re.compile(r"\d[\d.,]* (?:ms|s|min|h)\b")


def as_0_5_0_timed_it(raw: bytes) -> str:
    """Reading (g): the text with the two durations a sweep prints taken out."""
    lines = raw.decode("utf-8").splitlines(keepends=True)
    return "".join(DURATION.sub("<time>", line) if line.startswith(("done  ", "stopped  ", "  wall time  ")) else line for line in lines)


def _reprint(folder: Path) -> dict[str, tuple[int, bytes]]:
    work = m1.work_copy(folder)
    return {entry["name"]: ((ran := m1.prove(work, *entry["argv"])).code, ran.out) for entry in TEXT_INDEX["commands"]}


@pytest.fixture(scope="session")
def reprinted(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[int, bytes]]:
    return dict(shared(tmp_path_factory, "lr-m2-text", _reprint))


#: The design's limit in a kept text, and the one printed from 0.7.5: the largest over every base
#: rate, named at the rate it is at.
LIMITS_SINCE_0_5_0 = {
    "0.199 at its worst base rate, 0.400 (Fisher": "0.199 at its worst base rate, 0.385 (Fisher",
    "0.200 at its worst base rate, 0.400 (paired": "0.200 at its worst base rate, 0.395 (paired",
    "0.673 at its worst base rate, 0.000 (Fisher": "0.761 at its worst base rate, 0.120 (Fisher",
    "0.842 at its worst base rate, 0.000 (": "0.850 at its worst base rate, 0.075 (",
}


def with_the_limits_of_today(kept: str) -> str:
    """The kept text with each design line's limit replaced, and every design line's. A person who
    typed no ``--max-mde`` accepted nothing: since 0.7.5 the line says whose number the 0.200 is."""
    for before, after in LIMITS_SINCE_0_5_0.items():
        kept = kept.replace(before, after)
    kept = kept.replace("you accept up to 0.200)", "the most accepted by default is 0.200)")
    named = kept.count("at its worst base rate")
    assert named == sum(kept.count(after) for after in LIMITS_SINCE_0_5_0.values()) > 0, kept
    return kept


@pytest.mark.parametrize("name", [entry["name"] for entry in TEXT_INDEX["commands"]])
def test_f10_runs_and_a_sweeps_plan_and_done_block_print_the_text_0_5_0_printed(name: str, reprinted: dict[str, tuple[int, bytes]]) -> None:
    """F10, reading (g): without ``--json``, ``runs`` over each store 0.5.0 wrote is 0.5.0's
    bytes, and a sweep's plan, its done block and its stopped block are 0.5.0's lines, with no
    line added for the salt, the file, the price or the figure. The design's limit is the one number
    that differs (``LIMITS_SINCE_0_5_0``). After 0.7.6 the plan has the line that says its rollouts run
    one at a time (``plan_since``), and a done block the one that counts how they ended (``ended_since``).
    After 0.7.7 a dry run ends with the sweep to run (``without_next``)."""
    (wanted,) = [entry for entry in TEXT_INDEX["commands"] if entry["name"] == name]
    code, out = reprinted[name]
    assert code == wanted["exit"], (code, out[-400:])
    printed = (TEXT / "printed" / f"{name}.txt").read_bytes()
    if name.startswith("runs-"):
        assert out == printed, out.decode()[-800:]
    else:
        kept = plan_since(with_the_limits_of_today(as_0_5_0_timed_it(printed)))
        if name.startswith("done-"):
            kept = ended_since(kept, out.decode("utf-8"), ("timeout", "violated", "completed"))
        if name.startswith("plan-"):
            out = without_next(out.decode("utf-8")).encode("utf-8")
        assert as_0_5_0_timed_it(out) == kept, out.decode()[-800:]


# ---------- B1: when the block is there ----------


def qualifies(store: Store, run_id: str) -> bool:
    """B1's three conditions, read from the store and not from the document."""
    manifest = store.manifest(run_id)
    kinds = manifest.declared is not None and bool(manifest.declared.failures or manifest.declared.successes)
    return manifest.status == "complete" and kinds and store.tally(run_id).with_outcome > 0


def test_b1_baseline_is_there_exactly_for_a_complete_run_that_declares_a_kind_and_holds_an_outcome(world: World) -> None:
    """B1 and section 4.4: a complete run that declares a failure or a success and has an outcome
    has the block, the second run of a pair and a resumed run among them; a partial run, a run
    whose every rollout raised and a run that declares no kind have none."""
    has = {name: "baseline" in entry for name, entry in world.entries.items()}
    assert has == {**dict.fromkeys(WITH_BASELINE, True), **dict.fromkeys(WITHOUT_BASELINE, False)}, has
    assert has == {name: qualifies(world.store, entry["run_id"]) for name, entry in world.entries.items()}
    # Moved by M2A-1 (2026-11-30 19:20): the block is required only under --baseline, which the
    # world's list passes. Without it no entry carries the block, and every entry is otherwise
    # the same, key for key.
    plain = m1.prove(world.work, "runs", "--json", "--store", "runs")
    assert plain.code == 0, plain.err
    listed = {entry["run_name"]: entry for entry in plain.doc["runs"]}
    assert not [name for name, entry in listed.items() if "baseline" in entry], sorted(listed)
    assert listed == {name: {key: value for key, value in entry.items() if key != "baseline"} for name, entry in world.entries.items()}


@pytest.mark.parametrize("name", list(SWEPT))
def test_b1_a_finished_sweeps_block_is_its_runs_entrys_and_a_sweep_with_none_prints_none(name: str, world: World) -> None:
    """B1: the two documents' blocks for one run are equal, key for key and number for number."""
    document, entry = world.swept(name), world.entries[SWEPT[name]]
    if name in ("gained", "lost") or SWEPT[name] in WITHOUT_BASELINE:
        assert "baseline" not in document, name
    else:
        assert document["baseline"] == entry["baseline"], name
        assert json.dumps(document["baseline"]) == json.dumps(entry["baseline"]), name


# ---------- B2: its events and family ----------


@pytest.mark.parametrize("name", ["base", "plain", "patchy"])
def test_b2_the_blocks_events_left_out_and_family_are_those_of_the_run_compared_with_itself(name: str, world: World) -> None:
    """B2, LR-26, reading (b): ``events``, ``left_out`` (there only when an outcome is left out)
    and ``by_event``'s keys, kinds and conditions are what ``diff RUN RUN`` defaults to;
    ``family`` is the conditions with a cell times the events, the comparison's ``n_tests``, and
    ``level`` is ``q`` over it, at the default level and power, by the paired test."""
    block, compared = world.entries[name]["baseline"], world.doc(f"diff-{name}")
    assert BLOCK_KEYS <= set(block), sorted(block)
    assert block["events"] == compared["events"] and list(block["by_event"]) == compared["events"], (block["events"], compared["events"])
    assert block.get("left_out") == compared.get("left_out") and block.get("left_out") != [], (block.get("left_out"), compared.get("left_out"))
    assert (block["test"], block["q"], block["power"]) == ("mcnemar", stats.DEFAULT_Q, stats.POWER), block
    for event in block["events"]:
        mine, theirs = block["by_event"][event], compared["by_event"][event]
        assert mine["kind"] == theirs["kind"], (event, mine["kind"])
        hashes = [cell["config_hash"] for cell in mine["cells"]]
        assert hashes == sorted(hashes) == [cell["config_hash"] for cell in theirs["cells"]], hashes
        assert [cell["config"] for cell in mine["cells"]] == [cell["config"] for cell in theirs["cells"]]
        assert all(CELL_KEYS <= set(cell) for cell in mine["cells"]), mine["cells"][:1]
    conditions = len(block["by_event"][block["events"][0]]["cells"])
    assert block["family"] == conditions * len(block["events"]) == compared["n_tests"] and type(block["family"]) is int, block["family"]
    assert block["level"] == block["q"] / block["family"], (block["level"], block["family"])


def test_b2_a_run_whose_every_outcome_is_an_event_has_no_left_out_key(tmp_path: Path) -> None:
    """Section 4.2: ``left_out`` is present only when there is one. This run declares a failure
    and a success, and every conversation ended in one of the two."""
    cfg = {"scenario": "only"}
    run_id, created_at = m2.stamp(0)
    m2.written_run(Store(tmp_path / "runs"), run_id, salt="whole", created_at=created_at, configs=[cfg],
                   endings={config_hash(cfg): ["bad", "good", "good", "bad", "good", "good"]},
                   declared=Declaration(failures=("bad",), successes=("good",)))
    # Moved by M2A-1 (2026-11-30 19:20) and M2B-1 (2026-12-02): the figure comes only with --baseline.
    ran = m1.prove(tmp_path, "runs", "--json", "--baseline", "--store", "runs")
    assert ran.code == 0, ran.err
    block = ran.doc["runs"][0]["baseline"]
    assert block["events"] == ["bad", "good"] and "left_out" not in block, sorted(block)


# ---------- B3: its counts ----------


@pytest.mark.parametrize("name", ["base", "paired", "patchy", "plain", "tiny"])
def test_b3_each_cells_n_n_events_and_rate_are_the_stored_rows_of_its_condition(name: str, world: World) -> None:
    """B3, reading (c): per condition and event, the counts are ``Store.read``'s: the rows with an
    outcome, and those among them that ended in the event; ``horizon`` is the run's own. In
    ``patchy`` (section 4.4) a condition whose every rollout raised has no cell, and one where
    some raised counts the rows that have an outcome."""
    entry = world.entries[name]
    frame = world.store.read(entry["run_id"], meta=False)
    valid = frame[frame["outcome"].notna()]
    block = entry["baseline"]
    assert block["horizon"] == float(valid["horizon"].max()) == 10.0, block["horizon"]
    for event, panel in block["by_event"].items():
        assert [cell["config_hash"] for cell in panel["cells"]] == sorted(set(valid["config_hash"])), event
        for cell in panel["cells"]:
            rows = valid[valid["config_hash"] == cell["config_hash"]]
            n, ended = len(rows), int((rows["outcome"] == event).sum())
            assert (cell["n"], cell["n_events"], cell["rate"]) == (n, ended, ended / n), (event, cell)
            assert type(cell["n"]) is int and type(cell["n_events"]) is int and cell["config"] == rows["config"].iloc[0], cell
    if name == "patchy":
        assert {cell["config"]["scenario"]: cell["n"] for cell in block["by_event"]["timeout"]["cells"]} == {"easy": 12, "search": 5}
        assert entry["tally"]["no_outcome"] == 19 and block["family"] == 6, (entry["tally"], block["family"])


# ---------- B5: no room, cannot be flagged ----------


def test_b5_a_rate_of_0_has_no_room_to_fall_and_a_rate_of_1_no_room_to_rise(world: World) -> None:
    """B5: ``easy`` always resolves. Its ``timeout`` cell is at 0 and its ``resolved`` cell at 1;
    each has a null with ``no room`` on its closed side and a number, with no note, on the other."""
    panels = world.entries["base"]["baseline"]["by_event"]
    (never,) = [cell for cell in panels["timeout"]["cells"] if cell["config"] == {"scenario": "easy"}]
    (always,) = [cell for cell in panels["resolved"]["cells"] if cell["config"] == {"scenario": "easy"}]
    assert (never["rate"], never["mde_fall"], never["mde_fall_note"], never["mde_rise_note"]) == (0.0, None, "no room", None), never
    assert (always["rate"], always["mde_rise"], always["mde_rise_note"], always["mde_fall_note"]) == (1.0, None, "no room", None), always
    assert 0 < never["mde_rise"] <= 1 and 0 < always["mde_fall"] <= 1, (never, always)


def test_b5_in_a_design_no_lone_condition_can_be_flagged_in_each_direction_with_room_is_null_with_cannot_be_flagged(world: World) -> None:
    """B5, reading (d): three replicates a condition cannot be flagged alone. Every cell is null
    both ways; a side with room says ``cannot be flagged`` and a side without says ``no room``."""
    cells = [cell for panel in world.entries["tiny"]["baseline"]["by_event"].values() for cell in panel["cells"]]
    assert cells and all(cell["mde_rise"] is None and cell["mde_fall"] is None for cell in cells), cells
    for cell in cells:
        wanted = ("no room" if cell["rate"] == 1 else "cannot be flagged", "no room" if cell["rate"] == 0 else "cannot be flagged")
        assert (cell["mde_rise_note"], cell["mde_fall_note"]) == wanted, cell
    assert any(0 < cell["rate"] < 1 for cell in cells) and any(cell["rate"] == 0 for cell in cells)


# ---------- B6: no word of chance ----------


def read_page(page: str) -> str:
    return (DOCS / page).read_text(encoding="utf-8")


def said_of(page: str, name: str) -> list[str]:
    """Reading (h): each paragraph or table row of ``page`` that names ``name`` in backticks."""
    text = read_page(page)
    parts = [part for block in re.split(r"\n\s*\n", text) for part in (block.splitlines() if block.lstrip().startswith("|") else [block])]
    return [part for part in parts if f"`{name}`" in part]


def test_b6_no_document_this_module_prints_says_by_chance_noise_or_can_move(world: World) -> None:
    for name, (_, document, _) in world.kept.items():
        text = json.dumps(document).lower()
        assert not [word for word in CHANCE if word in text], name


@pytest.mark.parametrize("page", ["commands/runs.md", "commands/sweep.md", "stability.md", "concepts/what-the-statistics-claim.md"])
def test_b6_what_a_page_says_of_the_block_is_the_smallest_change_a_paired_comparison_would_catch_and_no_word_of_chance(page: str) -> None:
    """B6 and section 4.2, reading (h): each of these pages names the block, and nothing it says
    of it holds "by chance", "noise" or "can move". The command's page and the promise say what
    the figure is: the smallest change, of a paired comparison."""
    said = said_of(page, "baseline")
    assert said, f"docs/{page} does not name `baseline`"
    assert not [(word, part[:80]) for part in said for word in CHANCE if word in part.lower()]
    if page in ("commands/runs.md", "stability.md"):
        assert any("smallest" in part and "paired" in part for part in said), said


# ---------- B7: runs --json stays quick ----------


def _two_hundred_runs(folder: Path) -> str:
    """200 complete runs of the quickstart's design, written through the store's own writer: the
    packaged spec's nine conditions at its 194 replicates, 100 baselines and the run paired with
    each, every conversation's ending drawn at rates like the mock agent's."""
    spec = SweepSpec.load(PACKAGED_QUICKSTART)
    store, rng = Store(folder / "runs"), np.random.default_rng(20261130)
    steps = {"search": 8, "checkout": 12, "refund": 16}
    for index in range(200):
        endings = {}
        for cfg in spec.configs:
            late = min(0.6, cfg["tool_fail_rate"] * steps[cfg["task_id"]] / 20)
            broke = min(0.35, cfg["tool_fail_rate"] ** 1.5) / (1 + index % 2)
            draws = rng.random(spec.replicates)
            endings[config_hash(cfg)] = ["timeout" if d < late else "violated" if d < late + broke else "completed" for d in draws]
        run_id, created_at = m2.stamp(index)
        m2.written_run(store, run_id, salt=f"b7-{index // 2:03d}", created_at=created_at, configs=spec.configs, endings=endings,
                       declared=spec.declare, target_id=spec.target_id)
    return str(folder)


#: The work ``runs --json --baseline`` cannot avoid over a store, as a script of its own: read each
#: run's rows once, tally it, and compute each distinct ``(n_events, n, level, power)`` once. It
#: imports what the command imports first, so its start-up is the command's. Prints how many
#: distinct counts there were.
_UNAVOIDABLE = """
import sys
import poisson_prove.cli
from pathlib import Path
from poisson_prove import _limits, stats
from poisson_prove.store import Store
store = Store(Path(sys.argv[1]) / "runs")
counts = set()
for run_id in store.runs():
    frame = store.read(run_id, meta=False)
    store.tally(run_id)
    for event in ("timeout", "violated"):
        ended = frame.assign(ended=frame["outcome"] == event).groupby("config_hash")["ended"]
        counts |= set(zip(ended.sum().astype(int).tolist(), ended.count().tolist(), strict=True))
level = stats.DEFAULT_Q / 18
for n_events, n in sorted(counts):
    _limits.paired_limits.__wrapped__(n_events, n, level, stats.POWER)
print(len(counts))
"""

#: The interpreter's start and the imports both of the above begin with, and nothing else.
_START_UP = "import poisson_prove.cli\nfrom poisson_prove import _limits, stats\nfrom poisson_prove.store import Store\n"


def _child_cpu(run: Callable[[], T]) -> tuple[T, float]:
    """What ``run`` returns, and the CPU seconds (user and system) of the child processes it ran
    and waited for."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    value = run()
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return value, (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)


def _script(work: Path, script: str) -> subprocess.CompletedProcess[str]:
    done = subprocess.run([sys.executable, "-c", script, str(work)], cwd=work, env=m1.child_env(work.parent / "home", work),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    return done


def test_b7_runs_json_over_200_runs_takes_no_more_than_twice_the_work_it_cannot_avoid(tmp_path_factory: pytest.TempPathFactory) -> None:
    """B7, LR-27, reading (i): every one of the 200 entries carries its block, and the command's
    own work is within twice the work it cannot avoid, reading each run's rows once and computing
    each distinct ``(n_events, n, level, power)`` once, plus one second. A build that computes a
    figure per cell, 3,600 of them, is many times over. Moved by M2A-1 (2026-11-30 19:20): the
    limit holds ``runs --json --baseline``, and ``runs --json`` without the option carries no block.

    Both sides run in a process of their own and are measured in CPU seconds, each less a third
    process that only starts the interpreter and imports what both import. Wall time on a shared
    runner counts the time a process waits for a core, which a busy neighbour sets and the
    command does not; CPU time does not count it."""
    work = Path(shared(tmp_path_factory, "lr-m2-200", _two_hundred_runs))
    ran, took = _child_cpu(lambda: m1.prove(work, "runs", "--json", "--baseline", "--store", "runs"))
    counted, unavoidable = _child_cpu(lambda: _script(work, _UNAVOIDABLE))
    _, start_up = _child_cpu(lambda: _script(work, _START_UP))
    assert ran.code == 0, ran.err
    entries = ran.doc["runs"]
    assert len(entries) == 200 and all(entry["baseline"]["family"] == 18 for entry in entries)
    assert int(counted.stdout) > 60, counted.stdout
    own, needed = took - start_up, unavoidable - start_up
    assert own <= 2 * needed + 1.0, (
        f"runs --json --baseline used {took:.1f} CPU s, the work it cannot avoid {unavoidable:.1f} CPU s, "
        f"starting the interpreter and importing {start_up:.1f} CPU s: {own:.1f} against {needed:.1f}"
    )
    plain = m1.prove(work, "runs", "--json", "--store", "runs")
    assert plain.code == 0, plain.err
    assert len(plain.doc["runs"]) == 200 and not [entry["run_name"] for entry in plain.doc["runs"] if "baseline" in entry]


# ---------- F11 and section 4.5: the pages ----------


def test_f11_the_artifact_format_is_1_3_and_its_page_lists_environment_cost_with_its_three_keys() -> None:
    """F11, LR-24: the page says ``environment.cost`` arrived in the format's 1.3 and names its
    three keys beside it, and no version after 1.3."""
    said = said_of("artifact-format.md", "environment.cost")
    assert said, "docs/artifact-format.md does not name `environment.cost`"
    assert any("the format's 1.3" in part and all(f"`{key}`" in part for key in sorted(RECORDED_KEYS)) for part in said), said
    assert not re.search(r"the format's 1\.(?:[4-9]|\d\d)", read_page("artifact-format.md"))


M2_NAMES = {
    "commands/runs.md": ("run_salt", "target", "tally", "outcomes", "cost", "baseline"),
    "commands/sweep.md": ("run_salt", "target_file", "outcomes", "baseline"),
}


@pytest.mark.parametrize("page", list(M2_NAMES))
def test_the_commands_page_names_each_key_m2_adds_to_its_json(page: str) -> None:
    """Section 4.5, reading (j): each key is named, in backticks, on its command's page."""
    text = read_page(page)
    assert not [name for name in M2_NAMES[page] if f"`{name}`" not in text]


def test_the_sweeps_page_says_target_file_is_printed_and_never_stored() -> None:
    """Section 4.5, LR-21: one sentence beside the key says it is printed and not stored."""
    said = said_of("commands/sweep.md", "target_file")
    assert any("printed" in part and re.search(r"\b(?:never|not) stored\b", part) for part in said), said


def test_the_cost_recipe_says_a_run_records_its_declared_rate() -> None:
    """Section 4.5: the recipe names where the record is and where it is read."""
    text = read_page("recipes/a-model-change-with-cost.md")
    assert "`environment.cost`" in text and "`runs --json`" in text


# ---------- section 2.2 and 4.1: the promise's rows ----------

ARRIVED = "from 0.6.0"
STOPPED = ", and in a sweep stopped after work started"
#: M2's keys in the layout ``test_lr_m1_contract.py`` reads (its readings (a) to (c)). A row here
#: must be on the page with this type and this presence; the page may name more.
M2_ROWS: dict[str, list[tuple[str, str, str]]] = {
    m1.RUNS: [
        ("entry `run_salt`", "string", "always"),
        ("entry `target`", "string or null", "always"),
        ("entry `tally`", "object", "always"),
        ("entry `tally.rows`, `.with_outcome`, `.no_outcome`, `.timed_out`, `.infra`, `.other`", "whole number", "always"),
        ("entry `outcomes`", "object", "always"),
        ("entry `outcomes.by_name`", "object", "always"),
        ("entry `outcomes.successes`, `.failures`", "whole number or null", "always"),
        ("entry `cost`", "object", "only for a run that recorded what it was priced at"),
        ("entry `cost.agent_usd_per_rollout`, `.agent_usd`, `.compute_usd`, `.total_usd`", "number or null", "always"),
        ("entry `cost.agent_basis`", "string or null", "always"),
        ("entry `cost.rollouts`", "whole number", "always"),
        ("entry `baseline`", "object", "only for a complete run that declares a failure or a success and holds an outcome"),
        ("entry `baseline.events`", "list of strings", "always"),
        ("entry `baseline.left_out`", "list of strings", "only when an outcome is left out"),
        ("entry `baseline.horizon`, `.q`, `.power`, `.level`", "number", "always"),
        ("entry `baseline.test`", "one of `mcnemar`", "always"),
        ("entry `baseline.family`", "whole number", "always"),
        ("entry `baseline.by_event`", "object", "always"),
        ("entry `baseline.by_event.<event>.kind`", "one of `failure`, `success`", "always"),
        ("entry `baseline.by_event.<event>.cells`", "list", "always"),
    ],
    m1.SWEEP: [
        # Amended 2026-12-05 (M4B-1, G10): a refusal of the power gate carries both keys too.
        # Amended 2026-12-14: a dry run refused before its plan was built prints a ``refused``
        # document without them, so the page's cell names ``plan`` and ``done`` and says in words
        # which refused sweeps carry them. Before, ``refused`` was one of the verdicts.
        ("`run_salt`", "string", "when `verdict` is `plan` or `done`" + STOPPED),
        ("`target_file`", "string or null", "when `verdict` is `plan` or `done`" + STOPPED),
        ("`outcomes`", "object", "when `verdict` is `done`" + STOPPED),
        ("`outcomes.by_name`", "object", "always"),
        ("`outcomes.successes`, `.failures`", "whole number or null", "always"),
        ("`baseline`", "object", "only for a complete run that declares a failure or a success and holds an outcome"),
    ],
}
#: The keys whose row says the version they arrived in.
TOP = {m1.RUNS: ("run_salt", "target", "tally", "outcomes", "cost", "baseline"), m1.SWEEP: ("run_salt", "target_file", "outcomes", "baseline")}


def m2_rows(schema: str) -> m1.Rows:
    return m1.read_rows([["Key", "Type", "Present"], *map(list, M2_ROWS[schema])], m2_rows, f"M2_ROWS, {schema}")


@pytest.mark.parametrize("schema", [m1.RUNS, m1.SWEEP])
def test_the_promise_names_each_key_m2_adds_with_its_type_when_it_is_present_and_from_0_6_0(schema: str) -> None:
    """Section 2.2's last sentence, LR-4, reading (j): M2's keys join the page's tables, each a
    row of this type and this presence, and the row of each new top-level key says it is from
    0.6.0, as the keys that arrived in 0.5.0 say theirs.

    Amended 2026-12-05 (M4B-1, G10): ``sweep/1``'s ``run_salt`` and ``target_file`` are there
    when ``verdict`` is ``plan``, ``done`` or ``refused``, since the power gate's refusal document
    carries them as a plan does.

    Amended 2026-12-14: only a sweep refused after its plan was built carries the two keys, so
    their rows hold ``plan`` and ``done``; the page's words for the refused case are held by the
    refusal's own tests."""
    on_page, wanted = m1.page_rows(schema), m2_rows(schema)
    missing = [m1.shown(path) for path in wanted if path not in on_page]
    assert not missing, missing
    moved = {m1.shown(path): (on_page[path], row) for path, row in wanted.items() if on_page[path] != row}
    assert not moved, moved
    prefix = "entry " if schema == m1.RUNS else ""
    present = {line[0]: line[2] for line in m1.key_table(schema)[1:]}
    undated = [name for name in TOP[schema] if ARRIVED not in present.get(f"{prefix}`{name}`", "")]
    assert not undated, undated


def test_every_key_m2_adds_is_in_this_builds_documents_with_its_rows_type(world: World) -> None:
    """S2's reading, on the documents the world's commands print: every row of ``M2_ROWS`` holds
    on every plan, every finished and stopped sweep and the list, so each row is a true row."""
    found = {name: m1.problems(document, m2_rows(document["schema"])) for name, (_, document, _) in world.kept.items()
             if document is not None and document["schema"] in M2_ROWS}
    assert len(found) == 16 and not {name: lines for name, lines in found.items() if lines}, found


# ---------- section 9: the CHANGELOG ----------


def entry_0_6_0() -> dict[str, list[str]]:
    """The 0.6.0 entry's items, by the heading they are under."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(r"^## 0\.6\.0\b.*?$(.*?)(?=^## )", text, flags=re.M | re.S)
    assert found, "CHANGELOG.md has no 0.6.0 entry"
    out: dict[str, list[str]] = {}
    for heading, body in re.findall(r"^### (\w+)\s*$(.*?)(?=^### |\Z)", found.group(1), flags=re.M | re.S):
        out[heading] = [" ".join(item.split()) for item in re.split(r"^- ", body, flags=re.M)[1:]]
    return out


def test_the_0_6_0_entry_says_what_runs_and_sweep_gained_and_that_the_format_is_1_3() -> None:
    """Section 9: one Added item names ``runs --json``'s six keys and ``sweep --json``'s four; one
    Changed item says a new run's manifest records ``environment.cost`` and the format is 1.3."""
    entry = entry_0_6_0()
    added = [item for item in entry.get("Added", []) if "`baseline`" in item]
    assert len(added) == 1, entry.get("Added")
    names = {"runs --json", "sweep --json", *TOP[m1.RUNS], *TOP[m1.SWEEP]}
    assert not [name for name in sorted(names) if f"`{name}`" not in added[0]], added[0]
    changed = [item for item in entry.get("Changed", []) if "`environment.cost`" in item]
    assert len(changed) == 1 and "1.3" in changed[0], entry.get("Changed")
