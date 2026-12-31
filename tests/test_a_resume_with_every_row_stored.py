"""A resume of a run that holds every rollout, and was only not marked complete, finishes it here.

The write that marks a run complete can fail after its last rollout is stored: a full disk, a process
killed at that moment. The run then reads as partial with nothing left to run. A resume on this
machine marked it complete. One on a cloud account planned no rollout, so it skipped its rehearsal,
and went on to open the spend ledger and start a coordinator and its nodes; one on Modal opened an
app there.

Nothing is left for them to do. The run is marked complete by this machine, whatever its spec says it
runs on, and nothing of the other backend is asked, started or charged. A run already marked
complete is refused, as it was.

Nothing here reaches Modal or a cloud: they are the stand-ins of ``rb_cloud_support.py`` and
``test_each_folder_runs_its_own_agent.py``.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import cli, core, executor, executor_modal
from poisson_prove.chaos import ChaosSpec
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_module, cloud_table, world
from test_each_folder_runs_its_own_agent import AGENT, ANSWERS, ON_MODAL, Folder, make, modal

__all__ = ["make", "modal"]


@contextlib.contextmanager
def a_full_disk(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The write that marks a run complete fails."""

    def full(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as changed:
        changed.setattr(Store, "mark_complete", full)
        yield


def parts(run: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in run.rglob("*.parquet")}


def kinds(run: Path) -> list[str]:
    return [
        json.loads(line)["kind"]
        for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]


def status(run: Path) -> str:
    return str(json.loads((run / "manifest.json").read_text(encoding="utf-8"))["status"])


# ---------- a cloud account ----------


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    shared = Pool(1)
    yield shared
    shared.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


def unmarked(w: CloudWorld, **table: Any) -> Path:
    """A cloud run with every rollout stored, partial; its folder."""
    w.write_spec(table=cloud_table(**table))
    with a_full_disk(w.mp):
        assert w.sweep().code == 3
    (run,) = w.runs()
    assert (run["status"], int(run["rows"])) == ("partial", 4), run
    return w.store / str(run["run_id"])


def asked_of_the_cloud(w: CloudWorld) -> tuple[Any, ...]:
    return (w.timeline(), w.aws_calls(), w.heads(), w.instances(), w.ledger(), w.records())


@pytest.mark.parametrize("named", [True, False], ids=["named", "the newest partial run"])
@pytest.mark.parametrize("rehearsal", [None, "compare", "off"])
def test_a_cloud_resume_with_nothing_left_finishes_the_run_here(
    w: CloudWorld, rehearsal: str | None, named: bool
) -> None:
    run = unmarked(w, rehearsal=rehearsal)
    before, rows = asked_of_the_cloud(w), parts(run)
    done = w.sweep("--resume", *([run.name] if named else []))
    assert done.code == 0 and done.errors == [], done
    assert (
        "nothing is left to run on your cloud account" in done.err and "rehearsed" not in done.err
    ), done
    assert asked_of_the_cloud(w) == before
    assert parts(run) == rows and status(run) == "complete"
    assert kinds(run)[-3:] == ["resumed", "progress", "finished"], kinds(run)
    # And it is complete now: the next resume is refused, as of any complete run.
    again = w.sweep("--resume", run.name)
    assert again.code == 1 and "is already complete" in again.err, again


def test_a_cap_with_no_room_left_does_not_stop_it(w: CloudWorld) -> None:
    """The ledger's month is spent by the run itself; finishing it spends nothing."""
    run = unmarked(w)
    w.write_spec(table=cloud_table(max_cost=0.001, stop_cost=0.001))
    before = asked_of_the_cloud(w)
    assert w.sweep("--resume").code == 0
    assert status(run) == "complete" and asked_of_the_cloud(w) == before


def test_its_dry_run_says_so_and_writes_nothing(w: CloudWorld) -> None:
    run = unmarked(w)
    before, manifest = asked_of_the_cloud(w), (run / "manifest.json").read_bytes()
    done = w.sweep("--resume", "--dry-run", yes=False)
    assert done.code == 0 and "nothing is left to run on your cloud account" in done.err, done
    assert "4 stored, 0 to run" in done.out, done
    assert (run / "manifest.json").read_bytes() == manifest and asked_of_the_cloud(w) == before


def test_a_larger_size_has_rollouts_left_and_runs_on_the_cloud(w: CloudWorld) -> None:
    run = unmarked(w)
    done = w.sweep("--resume", "--replicates", "3")
    assert done.code == 0 and Store(w.store).count(run.name) == 6, done
    assert w.timeline().count("cluster start") == 2, w.timeline()


# ---------- Modal ----------


def test_a_modal_resume_with_nothing_left_finishes_the_run_here(
    make: Callable[..., Folder], modal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Modal's client is gone by then, and so is what the agent imports: neither is asked for."""
    folder = make("one", {f"{AGENT}.py": ANSWERS.format(word="ok")}, tables=ON_MODAL)
    with a_full_disk(monkeypatch):
        folder.command("--yes")
    (run,) = (path.parent for path in (folder.path / "prove-runs").glob("*/manifest.json"))
    assert status(run) == "partial" and Store(run.parent).count(run.name) == 2
    rows = parts(run)

    def started(*_: Any, **__: Any) -> None:
        raise AssertionError("an app was opened on Modal")

    monkeypatch.setattr(sys.modules["modal"], "App", started)
    folder.write(f"{AGENT}.py", "import only_in_the_container\n")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.chdir(folder.path):
        code = cli.main(
            ["sweep", "--yes", "--max-mde", "1", "--resume"],
            stdout=out,
            stderr=err,
            stdin=io.StringIO(),
        )
    assert code == 0 and "nothing is left to run on Modal" in err.getvalue(), (
        out.getvalue(),
        err.getvalue(),
    )
    assert status(run) == "complete" and parts(run) == rows


# ---------- the runners a program calls itself ----------


def finished_but_for_the_mark(
    store: Store, monkeypatch: pytest.MonkeyPatch, spec: SweepSpec
) -> executor.Plan:
    from poisson_prove import Episode

    plan = executor.plan(spec, store, max_mde_accepted=1.0)
    with a_full_disk(monkeypatch), pytest.raises(OSError, match="No space left"):
        executor.run_local(plan, lambda cfg, seed: Episode(outcome="ok", t=1, horizon=1), store)
    resumed = executor.plan(spec, store, resume=plan.run_id, max_mde_accepted=1.0)
    assert resumed.resumed and resumed.pairs == ()
    return resumed


@pytest.mark.parametrize("runner", ["local", "modal", "cloud"])
def test_every_runner_marks_it_complete_and_starts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: str
) -> None:
    store = Store(tmp_path / "runs")
    spec = SweepSpec.build(
        [{"case": "a"}],
        axis_types={"case": "categorical"},
        replicates=2,
        target_id="t",
        t_unit="steps",
    )
    plan = finished_but_for_the_mark(store, monkeypatch, spec)

    def never(*_: Any, **__: Any) -> Any:
        raise AssertionError("something was started")

    if runner == "local":
        # A planted fault needs the agent's client loaded, which nothing here will call.
        import dataclasses

        faulted = dataclasses.replace(spec, chaos=ChaosSpec(fault="llm_error_single", rate=1.0))
        summary = executor.run_local(dataclasses.replace(plan, spec=faulted), never, store)
    elif runner == "modal":
        monkeypatch.setitem(sys.modules, "modal", None)
        summary = executor_modal.run_modal(plan, never, store)
    else:
        summary = cloud_module().run_cloud(
            plan, "agent:rollout", store, options=None, account="123456789012"
        )
    assert summary.complete and summary.stopped_by is None and summary.n_ok == 0
    assert store.manifest(plan.run_id).status == "complete"
    with pytest.raises(executor.ExecutorError, match="already complete"):
        executor.run_local(plan, never, store)


def test_the_core_finishes_a_run_of_a_planted_fault(
    make: Callable[..., Folder], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``core.start`` asks for the client a fault needs only when a rollout is left to call."""
    folder = make("one", {f"{AGENT}.py": ANSWERS.format(word="ok")})
    with a_full_disk(monkeypatch), pytest.raises(OSError, match="No space left"):
        folder.by_core()
    with (folder.path / "prove.toml").open("a", encoding="utf-8") as spec_file:
        spec_file.write('\n[chaos]\nfault = "llm_error_single"\nrate = 1.0\nsteps = []\n')
    store = core.open_store(folder.path / "prove-runs")
    spec = core.read_spec(folder.path / "prove.toml")
    resumed = core.plan(spec, store=store, overrides={"max_mde": 1, "resume": core.LATEST_PARTIAL})
    result = core.start(resumed)
    assert result.payload["status"] == "complete"
