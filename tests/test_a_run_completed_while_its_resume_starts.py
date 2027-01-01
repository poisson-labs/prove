"""A resume of a run that another process completes meanwhile leaves the finished run as it is.

Two terminals can resume one partial run. The one that ends second found the run complete only when
it came to add rollouts: by then a cloud resume had called the agent once to rehearse it, started the
coordinator and a machine, charged the ledger, and written its larger size and two lines into the
finished run.

The run's status is read before anything that costs something: before the rehearsal, before the
coordinator, before a machine is asked for, and on Modal before the app opens. A run complete by then
is refused in the words of a resume planned after it, exit 1. One completed later still ends the
sweep exit 3, with its machines stopped and its charge in the ledger. In every case the finished
run's manifest and log stay byte for byte as they were.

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

from poisson_prove import cli, core, executor_modal
from poisson_prove.core import _ops
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_module, cloud_table, world
from test_each_folder_runs_its_own_agent import AGENT, ANSWERS, ON_MODAL, Folder, make, modal

__all__ = ["make", "modal"]


def held(run: Path) -> dict[str, bytes]:
    """The finished run's own record: its manifest and its log."""
    return {name: (run / name).read_bytes() for name in ("manifest.json", "events.jsonl")}


class Other:
    """Another process's resume of the same run, which completes it once, at the moment asked for."""

    def __init__(self, run: Path) -> None:
        self.run = run
        self.left: dict[str, bytes] | None = None

    def completes(self) -> None:
        if self.left is None:
            Store(self.run.parent).mark_complete(self.run.name)
            self.left = held(self.run)

    def first(self, mp: pytest.MonkeyPatch, owner: Any, name: str, *, when: Callable[..., bool] = lambda *_: True) -> None:
        """Completes the run just before ``owner.name`` does its work."""
        asked = getattr(owner, name)

        def call(*args: Any, **options: Any) -> Any:
            if when(*args):
                self.completes()
            return asked(*args, **options)

        mp.setattr(owner, name, call)

    def then(self, mp: pytest.MonkeyPatch, owner: Any, name: str) -> None:
        """Completes the run just after ``owner.name`` has done its work."""
        asked = getattr(owner, name)

        def call(*args: Any, **options: Any) -> Any:
            done = asked(*args, **options)
            self.completes()
            return done

        mp.setattr(owner, name, call)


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


def partial(w: CloudWorld) -> Path:
    """A run with one of its rollouts, made on this machine, so that a cloud resume rehearses it."""
    w.write_spec(table=cloud_table())
    w.sweep("--max-rollouts", "1", backend="local")
    (run,) = w.runs()
    assert (run["status"], int(run["rows"])) == ("partial", 1), run
    return w.store / str(run["run_id"])


def rehearsed(w: CloudWorld) -> list[str]:
    """One entry for each rehearsal a sweep makes from now on."""
    made: list[str] = []
    asked = _ops.rehearse_cloud

    def call(*args: Any, **options: Any) -> Any:
        made.append("rehearsed")
        return asked(*args, **options)

    w.mp.setattr(_ops, "rehearse_cloud", call)
    return made


def once_planned(w: CloudWorld, other: Other) -> None:
    other.then(w.mp, core, "plan")


def once_rehearsed(w: CloudWorld, other: Other) -> None:
    other.then(w.mp, _ops, "rehearse_cloud")


def once_the_coordinator_is_up(w: CloudWorld, other: Other) -> None:
    other.first(w.mp, cloud_module()._Software, "cli", when=lambda _self, _url, *words: words[0] == "settings")


@pytest.mark.parametrize("moment", [once_planned, once_rehearsed, once_the_coordinator_is_up])
def test_a_cloud_resume_of_a_run_completed_before_a_machine_is_asked_for_is_refused(w: CloudWorld, moment: Any) -> None:
    run = partial(w)
    other, calls = Other(run), rehearsed(w)
    moment(w, other)
    late = w.sweep("--resume", run.name, "--replicates", "3", "--json")
    assert other.left is not None and held(run) == other.left
    assert (late.code, late.out) == (1, "") and len(late.errors) == 1, late
    assert "cluster start" not in w.timeline() and w.jobs() == [] and w.alive_heads() == []
    assert sum(float(line.get("charge", 0)) for line in w.ledger()) == 0, w.ledger()
    assert len(calls) == (0 if moment is once_planned else 1)
    if moment is not once_the_coordinator_is_up:
        assert w.heads() == [] and w.ledger() == []
    # The words are those of a resume planned after the run was complete.
    planned_after = w.sweep("--resume", run.name, "--replicates", "3", "--json")
    assert "is already complete" in late.errors[0]
    assert (late.code, late.errors, late.nexts) == (planned_after.code, planned_after.errors, planned_after.nexts)


def while_the_nodes_start(w: CloudWorld, other: Other) -> None:
    other.first(w.mp, cloud_module()._Software, "start_cluster")


def once_the_job_is_sent(w: CloudWorld, other: Other) -> None:
    other.first(w.mp, cloud_module()._CloudMapper, "__call__")


def once_a_batch_is_stored(w: CloudWorld, other: Other) -> None:
    """The first batch landed in time; the run is another sweep's before the second does."""
    asked = Store.append
    batches: list[int] = []

    def append(self: Store, run_id: str, records: Any) -> int:
        batches.append(1)
        if len(batches) == 2:
            other.completes()
        return asked(self, run_id, records)

    w.mp.setattr(Store, "append", append)


@pytest.mark.parametrize("moment", [while_the_nodes_start, once_the_job_is_sent, once_a_batch_is_stored])
def test_a_cloud_resume_of_a_run_completed_later_stops_its_machines_and_leaves_the_run(w: CloudWorld, moment: Any) -> None:
    run = partial(w)
    other = Other(run)
    moment(w, other)
    late = w.sweep("--resume", run.name, "--replicates", "3", "--json")
    assert other.left is not None and held(run) == other.left
    document = json.loads(late.out)
    assert (late.code, document["verdict"], document["status"]) == (3, "failed", "complete"), late
    assert "another sweep completed run" in document["sentence"] and "partial" not in document["sentence"], document
    assert document["next"] == [] and document["cluster"]["nodes"] == 1, document
    assert "complete" in late.errors[0], late
    assert w.timeline().count("cluster stop") == 1 and w.alive_heads() == [] and w.not_terminated() == []
    assert sum(float(line.get("charge", 0)) for line in w.ledger()) > 0, w.ledger()


@pytest.mark.parametrize("error, code", [(KeyboardInterrupt(), 130), (RuntimeError("not foreseen"), 3)], ids=["ctrl-c", "unexpected"])
def test_a_cloud_resume_ended_otherwise_while_its_nodes_start_leaves_the_finished_run(
    w: CloudWorld, error: BaseException, code: int
) -> None:
    run = partial(w)
    other = Other(run)

    def ends(*_: Any, **__: Any) -> Any:
        other.completes()
        raise error

    w.mp.setattr(cloud_module()._Software, "start_cluster", ends)
    late = w.sweep("--resume", run.name, "--replicates", "3", "--json")
    assert late.code == code and other.left is not None and held(run) == other.left, late
    assert "--resume" not in late.out and w.alive_heads() == [], late


def test_a_cloud_resume_that_stops_short_leaves_a_run_completed_while_its_machines_stop(w: CloudWorld) -> None:
    run = partial(w)
    other = Other(run)
    other.first(w.mp, cloud_module(), "_stop_all")
    late = w.sweep("--resume", run.name, "--replicates", "3", "--max-rollouts", "2")
    assert other.left is not None and held(run) == other.left, late


def test_a_cloud_resume_nobody_else_touches_still_writes_its_own_end(w: CloudWorld) -> None:
    run = partial(w)
    done = w.sweep("--resume", run.name, "--replicates", "3", "--json")
    assert done.code == 0, done
    log = [json.loads(line)["kind"] for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert log[-1] == "finished" and log.count("resumed") == 1, log
    assert manifest["status"] == "complete" and manifest["environment"]["replicates_asked"] == 3
    assert len(manifest["environment"]["resumes"]) == 1


# ---------- Modal ----------


class OnModal:
    """A partial run on the stand-in for Modal, and its sweeps through the command."""

    def __init__(self, folder: Folder) -> None:
        self.folder = folder
        assert self.sweep("--max-rollouts", "1")[0] == 3
        (self.run,) = (path.parent for path in (folder.path / "prove-runs").glob("*/manifest.json"))

    def sweep(self, *words: str) -> tuple[int, str, list[str]]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.folder.path):
            code = cli.main(["sweep", "--yes", "--max-mde", "1", *words, "--json"], stdout=out, stderr=err, stdin=io.StringIO())
        return code, out.getvalue(), [line for line in err.getvalue().splitlines() if line.startswith("error:")]


@pytest.fixture
def m(make: Callable[..., Folder], modal: None) -> OnModal:
    tables = ON_MODAL.replace("concurrency = 1", "concurrency = 1\nbatch_size = 1")
    return OnModal(make("one", {f"{AGENT}.py": ANSWERS.format(word="ok")}, tables=tables))


def modal_planned(mp: pytest.MonkeyPatch, other: Other) -> None:
    other.then(mp, core, "plan")


def modal_image_built(mp: pytest.MonkeyPatch, other: Other) -> None:
    other.then(mp, executor_modal, "_build_image")


@pytest.mark.parametrize("moment", [modal_planned, modal_image_built])
def test_a_modal_resume_of_a_run_completed_before_the_app_opens_is_refused(
    m: OnModal, monkeypatch: pytest.MonkeyPatch, moment: Any
) -> None:
    other, opened = Other(m.run), []
    moment(monkeypatch, other)
    app = sys.modules["modal"].App
    run = app.run
    monkeypatch.setattr(app, "run", lambda *args: (opened.append("opened"), run(*args))[1])
    late = m.sweep("--resume", m.run.name, "--replicates", "3")
    assert other.left is not None and held(m.run) == other.left
    assert opened == [] and late[:2] == (1, ""), late
    assert "is already complete" in late[2][0] and m.sweep("--resume", m.run.name, "--replicates", "3") == late


def test_a_modal_resume_of_a_run_completed_once_its_rollouts_are_sent_leaves_the_run(
    m: OnModal, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Other(m.run)
    other.first(monkeypatch, executor_modal._ModalMapper, "__call__")
    code, out, errors = m.sweep("--resume", m.run.name, "--replicates", "3")
    assert other.left is not None and held(m.run) == other.left
    document = json.loads(out)
    assert (code, document["verdict"], document["status"], document["next"]) == (3, "failed", "complete", []), out
    assert "another sweep completed run" in document["sentence"] and "complete" in errors[0], (out, errors)
