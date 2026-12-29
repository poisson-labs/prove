"""A fault that cannot be applied inside a Modal container or a cloud worker ends the sweep, as it
does on this machine: the reason is the one this machine gives, nothing is run again, and no
``infra:`` row is stored. The batches stored before it stay.

It used to be a failed batch like any other: run again ``infra_retries`` times, with the agent's
model calls repeated each time, and then stored as ``infra: ... ChaosError`` rows of a run that
could end ``complete``. The case that hides is a fault that applies in the first condition and
cannot in a later one, so nothing before the workers meets it.

Under ``episode_timeout``, where a worker runs each rollout in a process of its own, it ends the
sweep the same way.

At a step the fault is not meant for, ``position()``'s refusal is the rollout's own error there too:
one errored row each, and the sweep goes on.

Nothing here reaches Modal, a cloud or a model: a container is a fresh interpreter that runs the
function Prove ships, the cloud is the fakes of ``rb_cloud_support.py``, and the target's model
calls are answered in process. Each writes one file, so a call made again is counted.
"""

from __future__ import annotations

import functools
import itertools
import multiprocessing
import pickle
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.executor_modal as em
from isolated_support import FORK_AVAILABLE, isolated
from poisson_prove.chaos import ChaosError, ChaosSpec
from poisson_prove.executor import plan, run_local
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, world

BATCH = 4
RETRIES = 2
CHAOS = '\n[chaos]\nfault = "llm_empty_single"\nrate = 1.0\nsteps = ["solve"]\n'
_N = itertools.count()

#: One model call per rollout, answered in process. In cell ``b`` the reply has no message for
#: the fault to edit, so the fault is refused after the call was made.
AGENT = """
import os, uuid

import httpx

from poisson_prove import chaos
from poisson_prove.episode import Episode

CALLS = {calls!r}


def rollout(cfg, seed):
    def answer(request):
        open(os.path.join(CALLS, cfg["cell"] + "-" + uuid.uuid4().hex), "w").close()
        message = {{"role": "assistant", "content": "ok"}}
        choices = [{{"index": 0, "message": message, "finish_reason": "stop"}}]
        return httpx.Response(200, json={{"choices": [] if cfg["cell"] == "b" else choices}})

    with httpx.Client(transport=httpx.MockTransport(answer), base_url="http://model.invalid") as c:
        with chaos.position("solve", 1):
            c.post("/v1/chat/completions", json={{"model": "m", "messages": []}})
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

#: The rollout counts its attempts from 0 in cell ``b``, and catches what ``position()`` says of it.
CATCHES = """
import os, uuid

import httpx

from poisson_prove import chaos
from poisson_prove.episode import Episode

CALLS = {calls!r}


def rollout(cfg, seed):
    open(os.path.join(CALLS, cfg["cell"] + "-" + uuid.uuid4().hex), "w").close()
    try:
        with chaos.position("solve", 0 if cfg["cell"] == "b" else 1):
            pass
    except Exception:
        pass
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

#: The rollout counts the attempts of another step from 0 in cell ``b``, and lets the refusal out.
ELSEWHERE = """
import os, uuid

import httpx

from poisson_prove import chaos
from poisson_prove.episode import Episode

CALLS = {calls!r}


def rollout(cfg, seed):
    open(os.path.join(CALLS, cfg["cell"] + "-" + uuid.uuid4().hex), "w").close()
    with chaos.position("plan", 0 if cfg["cell"] == "b" else 1):
        pass
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

NO_CLIENT = """
from poisson_prove.episode import Episode


def rollout(cfg, seed):
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""


def agent(root: Path, body: str) -> tuple[str, Path]:
    """A package of its own name (this process keeps an imported one), and its calls' folder."""
    name = f"rf_agent_{next(_N)}"
    calls = root / f"calls-{name}"
    calls.mkdir()
    package = root / "pkgs" / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(body.format(calls=str(calls)), encoding="utf-8")
    return name, calls


def called(calls: Path, cell: str = "") -> int:
    return len([p for p in calls.iterdir() if p.name.startswith(cell)])


# ---------- Modal ----------


def _container(conn: Any, wire: bytes, path: str) -> None:
    sys.path.insert(0, path)
    conn.send(pickle.dumps(em._container_batch(pickle.loads(wire))))
    conn.close()


class Remote:
    """What ``app.function(...)`` hands back: ``map`` runs each input in an interpreter of its
    own, as Modal does in a container."""

    def __init__(self, path: Path) -> None:
        self.path = str(path)
        self.inputs = 0

    def map(self, items: Any, **_: Any) -> Iterator[Any]:
        context = multiprocessing.get_context("spawn")
        for item in items:
            self.inputs += 1
            ours, theirs = context.Pipe(duplex=False)
            proc = context.Process(target=_container, args=(theirs, pickle.dumps(item), self.path))
            proc.start()
            theirs.close()
            try:
                out = pickle.loads(ours.recv())
            finally:
                proc.join(60)
            yield out


def spec_of(cells: str) -> SweepSpec:
    return SweepSpec.build(
        [{"cell": c} for c in cells], target_id="t@v0", t_unit="steps", replicates=BATCH,
        chaos=ChaosSpec(fault="llm_empty_single", rate=1.0, steps=("solve",)),
    )


def on_modal(root: Path, name: str, cells: str, timeout: float | None = None) -> Any:
    """``run(...)``, and what it is run with: the store, the plan and the stand-in."""
    target = f"{name}:rollout"
    store = Store(root / "store")
    p = plan(spec_of(cells), store, backend="modal", import_path=target)
    remote = Remote(root / "pkgs")
    mapper = em._ModalMapper(remote, target, timeout, None, em._chaos_payload(p.spec.chaos))
    options = em.ModalOptions(batch_size=BATCH, infra_retries=RETRIES, episode_timeout=timeout)
    return functools.partial(em.run_with_mapper, p, mapper, store, options=options), store, p, remote


def _here(root: str, name: str, cells: str) -> str:
    """The same sweep on this machine, in a process of its own: the reason it gives."""
    import importlib

    sys.path.insert(0, str(Path(root) / "pkgs"))
    rollout = importlib.import_module(name).rollout
    store = Store(Path(root) / "store-here")
    p = plan(spec_of(cells), store, backend="local", import_path=f"{name}:rollout")
    try:
        run_local(p, rollout, store)
    except ChaosError as exc:
        return str(exc)
    return "the fault was not refused"


def infra_rows(store: Store, run_id: str) -> int:
    if not store.count(run_id):
        return 0
    return int(store.read(run_id)["error"].fillna("").str.startswith("infra:").sum())


@pytest.mark.parametrize(("body", "calls_made"), [(NO_CLIENT, 0), (AGENT, 1)], ids=["no-client", "after-the-call"])
def test_modal_stops_at_the_first_refusal_with_this_machines_reason(
    tmp_path: Path, body: str, calls_made: int
) -> None:
    name, calls = agent(tmp_path, body)
    run, store, p, remote = on_modal(tmp_path, name, "b")
    with pytest.raises(ChaosError) as stopped:
        run()
    assert remote.inputs == 1 and called(calls) == calls_made
    assert store.count(p.run_id) == 0
    if body is AGENT:
        assert str(stopped.value) == isolated(_here, str(tmp_path), name, "b", method="spawn")
    assert "Traceback" not in str(stopped.value)


def test_modal_keeps_the_batches_stored_before_a_later_conditions_refusal(tmp_path: Path) -> None:
    name, calls = agent(tmp_path, AGENT)
    run, store, p, remote = on_modal(tmp_path, name, "ab")
    with pytest.raises(ChaosError):
        run()
    assert remote.inputs == 2 and called(calls, "a") == BATCH and called(calls, "b") == 1
    assert store.count(p.run_id) == BATCH and infra_rows(store, p.run_id) == 0
    assert store.manifest(p.run_id).status != "complete"


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
def test_modal_under_a_timeout_stops_at_the_refusal_too(tmp_path: Path) -> None:
    """A rollout in a process of its own, inside the container: the same end, the same reason."""
    name, calls = agent(tmp_path, AGENT)
    run, store, p, remote = on_modal(tmp_path, name, "ab", timeout=30.0)
    with pytest.raises(ChaosError) as stopped:
        run()
    assert remote.inputs == 2 and called(calls, "a") == BATCH and called(calls, "b") == 1
    assert store.count(p.run_id) == BATCH and infra_rows(store, p.run_id) == 0
    assert store.manifest(p.run_id).status != "complete"
    assert str(stopped.value) == isolated(_here, str(tmp_path), name, "b", method="spawn")


IN_THE_CONTAINER = pytest.mark.parametrize(
    "timeout", [None, pytest.param(30.0, marks=pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork"))],
    ids=["in-the-container", "episode-timeout"],
)


def errors_by_cell(store: Store, run_id: str) -> dict[str, list[str]]:
    """The errors of each cell's rows, each row's own; a good row has none."""
    found: dict[str, list[str]] = {}
    for row in store.read(run_id).itertuples():
        errors = found.setdefault(row.config["cell"], [])
        if isinstance(row.error, str):
            errors.append(row.error)
    return found


@IN_THE_CONTAINER
def test_on_modal_a_refusal_at_a_step_the_fault_is_not_meant_for_is_the_rollouts_own_error(
    tmp_path: Path, timeout: float | None
) -> None:
    name, calls = agent(tmp_path, ELSEWHERE)
    run, store, p, remote = on_modal(tmp_path, name, "ab", timeout=timeout)
    run()
    assert remote.inputs == 2 and called(calls, "a") == called(calls, "b") == BATCH
    assert store.manifest(p.run_id).status == "complete" and infra_rows(store, p.run_id) == 0
    errors = errors_by_cell(store, p.run_id)
    assert errors["a"] == [] and len(errors["b"]) == BATCH, errors
    assert all("attempt is 1-based" in error for error in errors["b"]), errors


@IN_THE_CONTAINER
def test_modal_stops_at_a_refusal_the_agent_caught(tmp_path: Path, timeout: float | None) -> None:
    name, calls = agent(tmp_path, CATCHES)
    run, store, p, remote = on_modal(tmp_path, name, "ab", timeout=timeout)
    with pytest.raises(ChaosError, match="attempt is 1-based"):
        run()
    assert remote.inputs == 2 and called(calls, "a") == BATCH and called(calls, "b") == 1
    assert store.count(p.run_id) == BATCH and infra_rows(store, p.run_id) == 0
    assert store.manifest(p.run_id).status != "complete"


# ---------- a cloud account ----------


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool(1)  # one worker, so the batches run in order
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
            yield made
    finally:
        pool.stop()


def cloud_sweep(w: CloudWorld, name: str, **table: Any) -> Any:
    w.write_spec(
        table=cloud_table(packages=[name], batch_size=BATCH, infra_retries=RETRIES, **table),
        cells=("a", "b"), replicates=BATCH, extra=CHAOS,
    )
    return w.sweep(target=f"{name}:rollout")


@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-the-worker", "episode-timeout"])
def test_a_cloud_sweep_ends_at_a_later_conditions_refusal(w: CloudWorld, timeout: float | None) -> None:
    """Job 0 is of the first condition, so the rehearsal passes and the workers meet it."""
    name, calls = agent(w.root, AGENT)
    done = cloud_sweep(w, name, episode_timeout=timeout)
    assert done.code == 3 and "ChaosError" in done.err, done
    assert called(calls, "b") == 1, "the refused batch was run again"
    [run] = w.runs()
    store = Store(w.store)
    assert store.count(run["run_id"]) == BATCH and infra_rows(store, run["run_id"]) == 0
    assert run["status"] != "complete"
    log = (w.home / ".cache" / "poisson-prove" / "errors.log").read_text(encoding="utf-8")
    assert "ChaosError: " in log and "worker failed" not in log, log
    assert w.not_terminated() == [], "the cluster was left running"


@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-the-worker", "episode-timeout"])
def test_on_a_cloud_account_a_refusal_at_a_step_the_fault_is_not_meant_for_is_the_rollouts_own_error(
    w: CloudWorld, timeout: float | None
) -> None:
    name, calls = agent(w.root, ELSEWHERE)
    done = cloud_sweep(w, name, episode_timeout=timeout)
    assert done.code == 0, done
    [run] = w.runs()
    store = Store(w.store)
    assert run["status"] == "complete" and infra_rows(store, run["run_id"]) == 0
    errors = errors_by_cell(store, run["run_id"])
    assert errors["a"] == [] and len(errors["b"]) == BATCH, errors
    assert all("attempt is 1-based" in error for error in errors["b"]), errors
    assert called(calls, "b") == BATCH, "a batch was run again"
    assert w.not_terminated() == [], "the cluster was left running"
