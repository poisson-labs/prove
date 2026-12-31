"""A resume that is refused before it starts leaves the run as it was, on every backend.

Some refusals are made when a sweep starts and not when it is planned: on a cloud account another
sweep is running, or a coordinator Prove did not start is; on Modal the client cannot be imported, or
the estimate is over the cap by then; on this machine another process has completed the run. A new sweep refused there ends exit 1 with nothing written. A
resumed one ended exit 3 with a ``failed`` document, added lines to the run's log and wrote the larger
size it had been asked for.

It is the same refusal now: exit 1, one ``error:`` line, nothing on stdout, and the run's folder byte
for byte as it was, so the resume that follows continues the run. What started work still ends exit
3 with the run's log saying so: nodes that came up before the start failed or were ready before
the sweep did, and a spend stop. A resume that Ctrl-C ends before its first rollout is sent, or before a
machine is asked for, ends exit 130 with the folder as it was, and one that ends there in an error
nobody expected ends as a new sweep would.

Nothing here reaches Modal or a cloud. The cloud is the fakes of ``rb_cloud_support.py``, and Modal's
client is the stand-in of ``test_each_folder_runs_its_own_agent.py``.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import cli, core, executor_modal
from poisson_prove.store import Store, StoreError
from rb_cloud_support import ACCOUNT, CloudWorld, Pool, cloud_module, cloud_table, world
from test_each_folder_runs_its_own_agent import AGENT, ANSWERS, ON_MODAL, Folder, make, modal

__all__ = ["make", "modal"]


def held(run: Path) -> dict[str, bytes]:
    """Every file of a run's folder."""
    return {str(p.relative_to(run)): p.read_bytes() for p in sorted(run.rglob("*")) if p.is_file()}


def kinds(run: Path) -> list[str]:
    return [json.loads(line)["kind"] for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines()]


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


def partial(w: CloudWorld, **table: Any) -> Path:
    """A run stopped after its first batch; its folder."""
    w.write_spec(table=cloud_table(**table))
    stopped = w.sweep("--max-rollouts", "1")
    (run,) = w.runs()
    assert run["status"] == "partial" and 1 <= int(run["rows"]) < 4, (stopped, run)
    return w.store / str(run["run_id"])


@contextlib.contextmanager
def a_foreign_coordinator(w: CloudWorld) -> Iterator[str]:
    yield f"(process {w.start_foreign_head()})"


@contextlib.contextmanager
def another_sweep(w: CloudWorld) -> Iterator[str]:
    """The account's record says a sweep is running, and the process it names is alive and is no
    younger than the record."""
    path = w.xdg / "poisson-prove" / "cloud" / f"aws-{ACCOUNT}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        held_by = {"state": "running", "pid": other.pid, "last_alive": time.time()}
        path.write_text(json.dumps({**record, **held_by}), encoding="utf-8")
        yield f"(process {other.pid})"
    finally:
        other.communicate(b"\n")


@contextlib.contextmanager
def jobs_already_there(w: CloudWorld) -> Iterator[str]:
    """Found once the coordinator is up, and before a node is asked for."""
    w.script_cluster(jobs=1)
    yield "nodes or jobs Prove did not start"


@contextlib.contextmanager
def no_node_came_up(w: CloudWorld) -> Iterator[str]:
    w.script_cluster(start_fails_after={"nodes": 0, "message": "503: {'title': 'UnauthorizedOperation'}"})
    yield ""


@pytest.mark.parametrize("found", [a_foreign_coordinator, another_sweep, jobs_already_there, no_node_came_up])
def test_a_cloud_resume_refused_at_its_start_leaves_the_run_as_it_was(w: CloudWorld, found: Any) -> None:
    run = partial(w)
    before = held(run)
    with found(w) as named:
        done = w.sweep("--resume", "--replicates", "3", "--json")
        anew = w.sweep("--json")
    assert (done.code, done.out) == (1, ""), done
    assert len(done.errors) == 1 and named in done.errors[0], (named, done.errors)
    # The words are a new sweep's own.
    assert (anew.code, anew.errors, anew.nexts) == (1, done.errors, done.nexts), (anew, done)
    assert held(run) == before


def test_a_cloud_resume_after_a_refused_one_continues_the_run(w: CloudWorld) -> None:
    """Asked for a larger size again, it runs at that size: the refused one had recorded nothing."""
    run = partial(w)
    w.script_cluster(jobs=1)
    assert w.sweep("--resume", "--replicates", "3").code == 1
    w.script_cluster()
    done = w.sweep("--resume", "--replicates", "3", "--json")
    assert done.code == 0, done
    assert Store(w.store).count(run.name) == 6
    assert kinds(run)[-1] == "finished" and kinds(run).count("resumed") == 1, kinds(run)


@pytest.mark.parametrize("unlisted", [0, 1], ids=["listed", "in the cloud and not listed"])
def test_a_cloud_resume_whose_nodes_came_up_before_it_failed_still_ends_exit_3(w: CloudWorld, unlisted: int) -> None:
    """What the cloud shows was launched is what counts, whatever its software lists."""
    run = partial(w, nodes=2)
    w.script_cluster(start_fails_after={
        "nodes": 1, "unlisted": unlisted, "message": "503: {'title': 'INSUFFICIENT_INSTANCE_CAPACITY'}"})
    done = w.sweep("--resume", "--replicates", "3", "--json")
    assert done.code == 3 and json.loads(done.out)["run_id"] == run.name, done
    assert kinds(run)[-3:] == ["resumed", "progress", "interrupted"], kinds(run)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["environment"]["replicates_asked"] == 3, manifest["environment"]


def test_a_cloud_resume_at_its_spend_stop_still_ends_exit_3(w: CloudWorld) -> None:
    run = partial(w)
    w.write_spec(table=cloud_table(stop_cost=0.001))
    done = w.sweep("--resume", "--json")
    document = json.loads(done.out)
    assert (done.code, document["verdict"], document["stopped_by"]) == (3, "stopped", "stop_cost"), done
    assert "resumed" in kinds(run) and kinds(run)[-1] == "interrupted", kinds(run)


def test_a_cloud_resume_that_fails_once_its_nodes_are_ready_still_ends_exit_3(w: CloudWorld) -> None:
    """Its nodes were up, so it is no refusal, whatever kind of error ended it; and the size it was asked
    for is written down before the first of its rollouts is sent."""
    run = partial(w)
    asked: list[int] = []

    def full(*_: Any, **__: Any) -> Any:
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        asked.append(manifest["environment"].get("replicates_asked", 0))
        raise StoreError("the disk is full")

    w.mp.setattr(cloud_module(), "run_with_mapper", full)
    done = w.sweep("--resume", "--replicates", "3", "--json")
    assert done.code == 3 and "the disk is full" in done.errors[0], done
    assert asked == [3] and kinds(run)[-3:] == ["resumed", "progress", "interrupted"], (asked, kinds(run))


def _raising(w: CloudWorld, step: str, error: BaseException) -> None:
    """The step of the start that ends in ``error``: a call of the cluster software once the coordinator
    is up, before a node is asked for."""
    cloud = cloud_module()
    asked = cloud._Software.cli

    def cli_(self: Any, url: str, *words: str, **options: Any) -> Any:
        if " ".join(words).startswith(step):
            w.mp.setattr(cloud._Software, "cli", asked)
            raise error
        return asked(self, url, *words, **options)

    w.mp.setattr(cloud._Software, "cli", cli_)


@pytest.mark.parametrize("step", ["cluster status", "settings update"])
def test_ctrl_c_on_a_cloud_resume_before_a_machine_is_asked_for_leaves_the_run_as_it_was(w: CloudWorld, step: str) -> None:
    run = partial(w)
    before = held(run)
    _raising(w, step, KeyboardInterrupt())
    done = w.sweep("--resume", "--replicates", "3", "--json")
    assert w.alive_heads() == []
    assert done.code == 130 and held(run) == before, (done, kinds(run))
    _raising(w, step, KeyboardInterrupt())
    anew = w.sweep("--json")
    assert (anew.code, anew.out, anew.errors) == (130, done.out, done.errors), (anew, done)


def test_an_error_nobody_expected_before_a_machine_is_asked_for_leaves_the_run_as_it_was(w: CloudWorld) -> None:
    run = partial(w)
    before = held(run)
    _raising(w, "settings update", RuntimeError("not foreseen"))
    done = w.sweep("--resume", "--replicates", "3", "--json")
    assert held(run) == before, (done, kinds(run))
    _raising(w, "settings update", RuntimeError("not foreseen"))
    anew = w.sweep("--json")
    assert (done.code, done.errors) == (anew.code, anew.errors), (anew, done)
    assert "resume" not in done.out, "nothing of the run is offered: nothing of it was touched"


def test_ctrl_c_once_a_machine_is_asked_for_is_in_the_runs_log(w: CloudWorld) -> None:
    run = partial(w)

    def interrupted(*_: Any, **__: Any) -> Any:
        raise KeyboardInterrupt

    w.mp.setattr(cloud_module()._Software, "start_cluster", interrupted)
    done = w.sweep("--resume", "--replicates", "3", "--json")
    assert done.code == 130 and kinds(run)[-3:] == ["resumed", "progress", "interrupted"], (done, kinds(run))


# ---------- Modal ----------


def no_client(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setitem(sys.modules, "modal", None)
    return "modal"


def over_the_cap(monkeypatch: pytest.MonkeyPatch) -> str:
    def refuse(*_: Any, **__: Any) -> None:
        raise executor_modal.CostGuard("the estimate is over the cap by now")

    monkeypatch.setattr(executor_modal, "_check_cost", refuse)
    return "over the cap"


@pytest.mark.parametrize("refused", [no_client, over_the_cap])
def test_a_modal_resume_refused_at_its_start_leaves_the_run_as_it_was(
    make: Callable[..., Folder], modal: None, monkeypatch: pytest.MonkeyPatch, refused: Any
) -> None:
    tables = ON_MODAL.replace("concurrency = 1", "concurrency = 1\nbatch_size = 1")
    folder = make("one", {f"{AGENT}.py": ANSWERS.format(word="ok")}, tables=tables)
    store = core.open_store(folder.path / "prove-runs")
    spec = core.read_spec(folder.path / "prove.toml")
    first = core.start(core.plan(spec, store=store, overrides={"max_mde": 1, "max_rollouts": 1}))
    run = folder.path / "prove-runs" / str(first.run_id)
    assert Store(store.root).count(run.name) == 1
    resume = core.plan(spec, store=store, overrides={"max_mde": 1, "resume": run.name, "replicates": 3})
    before = held(run)
    with monkeypatch.context() as changed:
        said = refused(changed)
        with pytest.raises(core.Refusal) as refusal:
            core.start(resume)
    assert said in str(refusal.value) and run.name not in str(refusal.value), refusal.value
    assert held(run) == before
    # The refused resume can be started once what refused it is gone.
    core.start(resume)
    assert Store(store.root).count(run.name) == 3 and kinds(run)[-1] == "finished"


def the_image(changed: pytest.MonkeyPatch, error: BaseException) -> None:
    def build(*_: Any, **__: Any) -> Any:
        raise error

    changed.setattr(executor_modal, "_build_image", build)


def the_options(changed: pytest.MonkeyPatch, error: BaseException) -> None:
    def check(*_: Any, **__: Any) -> None:
        raise error

    changed.setattr(executor_modal, "_validate_options", check)


def the_app(changed: pytest.MonkeyPatch, error: BaseException) -> None:
    """The app's own start, which builds the image and can take minutes."""

    @contextlib.contextmanager
    def run(*_: Any) -> Iterator[None]:
        raise error
        yield

    changed.setattr(sys.modules["modal"].App, "run", run)


@pytest.mark.parametrize("where", [the_options, the_image, the_app])
@pytest.mark.parametrize("error", [
    executor_modal.ModalBackendError("refused late"), KeyboardInterrupt(), RuntimeError("not foreseen"),
], ids=["refused", "ctrl-c", "unexpected"])
def test_a_modal_resume_that_ends_before_its_first_rollout_leaves_the_run_as_it_was(
    make: Callable[..., Folder], modal: None, monkeypatch: pytest.MonkeyPatch, where: Any, error: BaseException
) -> None:
    folder = make("one", {f"{AGENT}.py": ANSWERS.format(word="ok")}, tables=ON_MODAL.replace("concurrency = 1", "concurrency = 1\nbatch_size = 1"))
    monkeypatch.chdir(folder.path)

    def sweep(*words: str) -> tuple[int, str, list[str]]:
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["sweep", "--yes", "--max-mde", "1", *words, "--json"], stdout=out, stderr=err, stdin=io.StringIO())
        return code, out.getvalue(), [line for line in err.getvalue().splitlines() if line.startswith(("error:", "interrupted"))]

    assert sweep("--max-rollouts", "1")[0] == 3
    (run,) = (path.parent for path in (folder.path / "prove-runs").glob("*/manifest.json"))
    before = held(run)
    with monkeypatch.context() as changed:
        where(changed, error)
        late, anew = sweep("--resume", run.name, "--replicates", "3"), sweep()
    assert held(run) == before, (late, kinds(run))
    assert (late[0], late[2]) == (anew[0], anew[2]), (late, anew)
    # An error nobody expected ends every command exit 3.
    assert late[0] == {KeyboardInterrupt: 130, RuntimeError: 3}.get(type(error), 1), late
    assert sweep("--resume", run.name, "--replicates", "3")[0] == 0
    assert Store(folder.path / "prove-runs").count(run.name) == 3 and kinds(run).count("resumed") == 1


def test_a_modal_resume_writes_its_size_before_its_first_rollout_is_sent(
    make: Callable[..., Folder], modal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = make("one", {f"{AGENT}.py": ANSWERS.format(word="ok")}, tables=ON_MODAL.replace("concurrency = 1", "concurrency = 1\nbatch_size = 1"))
    store = core.open_store(folder.path / "prove-runs")
    spec = core.read_spec(folder.path / "prove.toml")
    first = core.start(core.plan(spec, store=store, overrides={"max_mde": 1, "max_rollouts": 1}))
    run = folder.path / "prove-runs" / str(first.run_id)
    asked: list[Any] = []

    def sent(*_: Any) -> Any:
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        asked.append((manifest["environment"].get("replicates_asked"), kinds(run)[-1]))
        raise RuntimeError("the service went away")

    monkeypatch.setattr(executor_modal._ModalMapper, "__call__", sent)
    with pytest.raises(RuntimeError, match="went away"):
        core.start(core.plan(spec, store=store, overrides={"max_mde": 1, "resume": run.name, "replicates": 3}))
    assert asked == [(3, "resumed")] and kinds(run)[-1] == "interrupted"


# ---------- this machine ----------


@pytest.mark.parametrize("replicates", [2, 3], ids=["as many", "more"])
def test_a_resume_on_this_machine_of_a_run_completed_meanwhile_leaves_the_run_as_it_was(
    make: Callable[..., Folder], monkeypatch: pytest.MonkeyPatch, replicates: int
) -> None:
    """Another process completes the run between the resume's plan and its start. The words are those
    of a resume planned after that."""
    folder = make("one", {f"{AGENT}.py": ANSWERS.format(word="ok")})
    monkeypatch.chdir(folder.path)

    def sweep(*words: str) -> tuple[int, str, list[str]]:
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["sweep", "--yes", "--max-mde", "1", *words], stdout=out, stderr=err, stdin=io.StringIO())
        return code, out.getvalue(), [line for line in err.getvalue().splitlines() if line.startswith(("error:", "next:"))]

    assert sweep("--max-rollouts", "1")[0] == 3
    (run,) = (path.parent for path in (folder.path / "prove-runs").glob("*/manifest.json"))
    planned, after = core.plan, []

    def completed_once_planned(*args: Any, **options: Any) -> Any:
        made = planned(*args, **options)
        monkeypatch.setattr(core, "plan", planned)
        assert sweep("--resume", run.name)[0] == 0
        after.append(held(run))
        return made

    monkeypatch.setattr(core, "plan", completed_once_planned)
    late = sweep("--resume", run.name, "--replicates", str(replicates), "--json")
    assert after and held(run) == after[0]
    assert late[:2] == (1, "") and "is already complete" in late[2][0], late
    assert sweep("--resume", run.name, "--replicates", str(replicates), "--json") == late
