"""A sweep asked to pair with an earlier run reads what that run holds, before anything is spent.

- A run a resume grew has the replicates the resume added. The gate, the price ladder, the sweep a
  comparison offers and the run's page each read them. They read the number the run was started with,
  so a baseline of 40 was refused as one of 3, and the ladder priced a new baseline.
- A run grown by a resume that stopped early counts as grown only where every condition holds more.
- A run that stored seeds of its own, as another tool may that writes its runs through ``Store``, is
  refused at the plan. Its salt gives a sweep other seeds, so ``diff`` refused the pair after every
  rollout was paid for. Two such runs still pair with each other.
"""

from __future__ import annotations

import json
import shlex
import sys
from io import StringIO
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from poisson_prove import cli, core, executor
from poisson_prove.executor import PairMismatch, derive_seed, plan
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration

AGENT = "pairs_with_what_is_held"
SPEC = f"""target_id = "agent"
target = "{AGENT}:rollout"
t_unit = "jobs"
replicates = 3

[axes.setting]
type = "categorical"
values = ["a", "b"]

[declare]
failures = ["failed"]
successes = ["passed"]
"""
ROLLOUT = """from pathlib import Path

from poisson_prove import Episode


def rollout(cfg, seed):
    with open("calls", "a") as calls:
        calls.write("call\\n")
    return Episode(outcome="failed" if seed % 5 == 0 else "passed", t=1, horizon=1)
"""
SETTINGS = ("a", "b")


class Said(NamedTuple):
    code: int
    out: str
    err: str

    @property
    def nexts(self) -> list[list[str]]:
        """Each ``next:`` command, as the words a shell passes to ``poisson-prove``."""
        lines = [line for line in self.err.splitlines() if line.startswith("  next: ")]
        return [shlex.split(line.split("next: ", 1)[1])[1:] for line in lines]


def prove(*argv: str) -> Said:
    out, err = StringIO(), StringIO()
    code = cli.main(list(argv), stdout=out, stderr=err, stdin=StringIO())
    return Said(code, out.getvalue(), err.getvalue())


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    here = tmp_path / "agent"
    here.mkdir()
    (here / "prove.toml").write_text(SPEC, encoding="utf-8")
    (here / f"{AGENT}.py").write_text(ROLLOUT, encoding="utf-8")
    monkeypatch.chdir(here)
    monkeypatch.setenv("COLUMNS", "300")
    monkeypatch.delitem(sys.modules, AGENT, raising=False)
    return here


def calls(folder: Path) -> int:
    path = folder / "calls"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def runs(folder: Path) -> dict[str, dict[str, Any]]:
    found = {}
    for path in (folder / "prove-runs").glob("*/manifest.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        found[manifest["name"] or manifest["run_id"]] = manifest
    return found


def grown(folder: Path, to: int, *stop: str) -> dict[str, Any]:
    """The run ``original``, started with 3 replicates, stopped, and resumed with ``to``."""
    started = prove("sweep", "--name", "original", "--max-mde", "1", "--max-rollouts", "1", "--yes")
    assert started.code == 3, started
    resumed = prove("sweep", "--resume", "--replicates", str(to), "--max-mde", "1", "--yes", *stop)
    assert resumed.code == (3 if stop else 0), resumed
    manifest = runs(folder)["original"]
    assert manifest["environment"]["sweep"]["replicates"] == 3, manifest
    return manifest


# ---------- the replicates a resume added ----------


@pytest.mark.parametrize("ask", ["--dry-run", "--yes"])
def test_a_sweep_pairs_with_a_run_a_resume_grew_at_its_whole_size(folder: Path, ask: str) -> None:
    grown(folder, 40)
    paired = prove("sweep", "--pair-with", "original", "--replicates", "40", "--max-mde", "0.5", ask)
    assert paired.code == 0, paired


def test_the_ladder_prices_one_sweep_where_the_grown_run_is_long_enough(folder: Path) -> None:
    grown(folder, 40)
    typed = ("--pair-with", "original", "--replicates", "40", "--max-mde", "0.5")
    ladder = json.loads(prove("sweep", *typed, "--dry-run", "--ladder", "--json").out)["ladder"]
    assert ladder["paired_with_replicates"] == 40
    (row,) = [row for row in ladder["rows"] if row["accepted"] == 0.5]
    assert row["sweeps"] == 1 and "--pair-with original" in row["command"], row


def test_the_refusal_of_a_grown_run_that_is_still_too_small_says_what_it_holds(folder: Path) -> None:
    grown(folder, 10)
    refused = prove("sweep", "--pair-with", "original", "--replicates", "200", "--dry-run")
    assert refused.code == 1 and 'run "original" has 10 replicates' in refused.err, refused


def test_the_runs_page_counts_the_replicates_a_resume_added(folder: Path) -> None:
    run_id = grown(folder, 5)["run_id"]
    page = core.view(core.open_store("prove-runs"), f"runs/{run_id}.html").document
    assert (page["replicates"], page["done"], page["total"]) == (5, 10, 10)


def test_a_run_grown_by_a_resume_that_stopped_counts_what_every_condition_holds(
    folder: Path,
) -> None:
    """One condition reached 6, the other holds 0 or 1: a pair would have no more twins than that,
    so the run counts as the 3 it was started with. Were it read as the 40 it was asked for, the
    gate would pass a pair of 3."""
    manifest = grown(folder, 40, "--max-rollouts", "5")
    assert manifest["status"] == "partial" and manifest["environment"]["replicates_asked"] == 40
    store = Store(folder / "prove-runs")
    assert executor.held_replicates(store, store.manifest(manifest["run_id"])) == 3
    refused = prove("sweep", "--pair-with", "original", "--replicates", "40", "--max-mde", "0.5", "--dry-run")
    assert refused.code == 1 and 'run "original" has 3 replicates' in refused.err, refused


# ---------- a run with seeds of its own ----------


def written(
    folder: Path, run_id: str, *, day: int = 1, seed: Any = lambda h, k: k, backend: str = "poisson-tasks",
    settings: tuple[str, ...] = SETTINGS, replicates: int = 3,
) -> None:
    """A run as a tool writes it through ``Store``: jobs by setting, each with the tool's own seed."""
    store = Store(folder / "prove-runs")
    store.create_run(
        RunManifest(
            run_id=run_id, name=run_id, target_id="agent", t_unit="jobs", run_salt="the-jobs",
            created_at=f"2026-12-0{day}T10:00:00Z", axis_types={"setting": "categorical"}, backend=backend, environment={},
            declared=Declaration(failures=("failed",), successes=("passed",)),
        )
    )
    store.append(
        run_id,
        [
            EpisodeRecord(
                run_id=run_id, config={"setting": s}, config_hash=config_hash({"setting": s}),
                seed=seed(config_hash({"setting": s}), k), replicate_index=k, outcome="passed", confidence=None,
                t=1.0, horizon=1.0, meta={}, error=None, wall_time=0.0, backend_meta={},
            )
            for s in settings
            for k in range(replicates)
        ],
    )
    store.mark_complete(run_id)


def native(h: str, k: int) -> int:
    return derive_seed("the-jobs", h, k)


@pytest.mark.parametrize("ask", [["--dry-run"], ["--yes"], ["--dry-run", "--json"]], ids=" ".join)
@pytest.mark.parametrize("word", ["jobs-run", "latest"])
def test_a_run_with_seeds_of_its_own_is_refused_at_the_plan(folder: Path, word: str, ask: list[str]) -> None:
    written(folder, "jobs-run")
    refused = prove("sweep", "--pair-with", word, "--max-mde", "1", *ask)
    assert refused.code == 1, refused
    assert 'run "jobs-run" holds seeds of its own: 6 of the 6 rollouts it shares with this sweep' in refused.err
    assert calls(folder) == 0 and set(runs(folder)) == {"jobs-run"}
    assert refused.nexts == [["sweep", "--max-mde", "1", *ask]]
    if "--json" in ask:
        document = json.loads(refused.out)
        assert (document["verdict"], document["reason"]) == ("refused", "run")


def test_what_the_refusal_offers_runs_and_is_compared(folder: Path) -> None:
    written(folder, "jobs-run")
    ((*offered,),) = prove("sweep", "--pair-with", "latest", "--max-mde", "1", "--yes").nexts
    swept = prove(*offered)
    assert swept.code == 0 and calls(folder) == 6, swept
    compared = prove("diff")
    assert compared.code == 0 and "two separate samples" in compared.out, compared


def test_latest_finding_such_a_run_offers_the_last_sweep_that_can_be_paired(folder: Path) -> None:
    swept = prove("sweep", "--name", "mine", "--max-mde", "1", "--yes")
    assert swept.code == 0, swept
    path = next((folder / "prove-runs").glob("*/manifest.json"))
    manifest = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**manifest, "created_at": "2026-12-01T09:00:00Z"}), encoding="utf-8")
    written(folder, "jobs-older", day=2)
    written(folder, "jobs-run", day=3)
    refused = prove("sweep", "--pair-with", "latest", "--max-mde", "1", "--yes")
    assert refused.nexts == [["sweep", "--pair-with", "mine", "--max-mde", "1", "--yes"], ["sweep", "--max-mde", "1", "--yes"]]
    again = prove(*refused.nexts[0])
    assert again.code == 0 and "paired" in again.out + again.err, again


def test_one_seed_of_another_kind_among_the_shared_rows_is_enough(folder: Path) -> None:
    written(folder, "jobs-run", seed=lambda h, k: 7 if k == 2 else native(h, k))
    refused = prove("sweep", "--pair-with", "jobs-run", "--max-mde", "1", "--dry-run")
    assert refused.code == 1 and "2 of the 6 rollouts" in refused.err, refused
    fewer = prove("sweep", "--pair-with", "jobs-run", "--replicates", "2", "--max-mde", "1", "--yes")
    assert fewer.code == 0, fewer
    compared = prove("diff")
    assert compared.code == 0 and "paired test on shared seeds" in compared.out, compared


def test_a_run_another_tool_wrote_with_the_salts_own_seeds_is_paired(folder: Path) -> None:
    written(folder, "jobs-run", seed=native)
    swept = prove("sweep", "--pair-with", "jobs-run", "--max-mde", "1", "--yes")
    assert swept.code == 0, swept
    assert "paired test on shared seeds" in prove("diff").out


def test_two_runs_with_seeds_of_their_own_still_pair_with_each_other(folder: Path) -> None:
    written(folder, "jobs-one")
    written(folder, "jobs-two", day=2)
    compared = prove("diff")
    assert compared.code == 0 and "paired test on shared seeds" in compared.out, compared


def test_the_executors_plan_refuses_it_too(folder: Path) -> None:
    written(folder, "jobs-run")
    with pytest.raises(PairMismatch, match="holds seeds of its own"):
        plan(SweepSpec.load(folder / "prove.toml"), Store(folder / "prove-runs"), pair_with="jobs-run")
