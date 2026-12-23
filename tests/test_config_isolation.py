"""Every rollout starts from its condition as the spec gives it, whatever the rollouts before it did
to the lists and tables inside their config, and what is stored is the spec's condition and its id.

On this machine, on Modal (the mapper seam, in this process and across a pickled batch, as a
container gets one) and on a cloud account (the fakes of ``rb_cloud_support.py``), each with and
without an episode timeout. A timeout runs each rollout in a process of its own.

The rollouts are ``bu_targets.edits``: one adds to the list and the table in its config, the other
removes from them, and each reports the config it was handed. The spec crosses two axes, so two of
its conditions hold the same ``messages`` list and all of them the same ``limits`` table.
"""

from __future__ import annotations

import copy
import multiprocessing
import pickle
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import executor_modal
from poisson_prove.executor import Plan, plan, run_local
from poisson_prove.executor_modal import ModalOptions, run_with_mapper
from poisson_prove.sampler import SweepSpec, grid
from poisson_prove.store import Store
from rb_cloud_support import TARGETS, CloudWorld, Pool, cloud_table, world

REPLICATES = 4
BATCH = 3  # does not divide the replicates, so batches also hold rollouts of two conditions
MESSAGES = [["hi", "there"], ["hello"]]
LIMITS = {"calls": [1, 2], "per": {"minute": 3}}
FORK_AVAILABLE = "fork" in multiprocessing.get_all_start_methods()

edits = pytest.mark.parametrize("edit", ["appends", "removes"])
timeouts = pytest.mark.parametrize(
    "timeout",
    [
        pytest.param(None, id="no-timeout"),
        pytest.param(20.0, id="timeout", marks=pytest.mark.skipif(
            not FORK_AVAILABLE, reason="an episode timeout needs the fork start method")),
    ],
)


@pytest.fixture
def targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(TARGETS))


def _spec() -> SweepSpec:
    configs = grid({"model": ["a", "b"], "messages": MESSAGES, "limits": [LIMITS]})
    return SweepSpec.build(configs, replicates=REPLICATES, target_id="t@v0", t_unit="steps")


def _path(edit: str) -> str:
    return f"bu_targets.edits:{edit}"


def _assert_the_specs(store: Store, run_id: str, spec: SweepSpec) -> None:
    """The run is complete with every rollout kept; each started from, and is stored under, the
    condition and the id the spec gives it."""
    wanted = {(h, k): cfg for h, cfg in zip(spec.cells(), spec.configs, strict=True)
              for k in range(spec.replicates)}
    rows = store.read(run_id)
    assert store.manifest(run_id).status == "complete"
    assert set(rows["outcome"]) == {"survived"}, list(rows["error"])
    assert sorted(zip(rows["config_hash"], rows["replicate_index"], strict=True)) == sorted(wanted)
    for row in rows.itertuples():
        condition = wanted[(row.config_hash, row.replicate_index)]
        assert row.meta["started"] == condition, f"replicate {row.replicate_index}"
        assert row.config == condition, f"replicate {row.replicate_index}"


def _planned(store: Store, backend: str, edit: str, **how: Any) -> Plan:
    return plan(_spec(), store, backend=backend, import_path=_path(edit), **how)


# ---------- this machine ----------


@edits
@timeouts
def test_on_this_machine(tmp_path: Path, targets: None, edit: str, timeout: float | None) -> None:
    store = Store(tmp_path / "store")
    p = _planned(store, "local", edit)
    rollout = executor_modal._resolve_rollout(_path(edit))  # noqa: SLF001
    summary = run_local(p, rollout, store, episode_timeout=timeout, batch_size=BATCH)
    assert summary.complete and summary.n_ok == len(p.pairs)
    _assert_the_specs(store, p.run_id, _spec())
    assert p.spec.configs == _spec().configs
    assert [pair.config for pair in p.pairs] == [c for c in _spec().configs for _ in range(REPLICATES)]


@edits
@timeouts
def test_on_this_machine_stopped_and_resumed(
    tmp_path: Path, targets: None, edit: str, timeout: float | None
) -> None:
    store = Store(tmp_path / "store")
    rollout = executor_modal._resolve_rollout(_path(edit))  # noqa: SLF001
    first = _planned(store, "local", edit)
    run_local(first, rollout, store, episode_timeout=timeout, batch_size=BATCH, max_rollouts=6)
    rest = _planned(store, "local", edit, resume=first.run_id)
    assert (rest.already_stored, len(rest.pairs)) == (6, len(first.pairs) - 6)
    run_local(rest, rollout, store, episode_timeout=timeout, batch_size=BATCH)
    _assert_the_specs(store, first.run_id, _spec())


# ---------- Modal ----------


class Containers:
    """The mapper seam: every batch through ``worker_batch``, handed the launcher's own jobs, or a
    pickled copy of the batch as a container is."""

    def __init__(self, import_path: str, timeout: float | None, *, pickled: bool) -> None:
        self.import_path = import_path
        self.timeout = timeout
        self.pickled = pickled

    def __call__(self, batches: Sequence[Sequence[Any]]) -> Iterator[tuple[int, Any]]:
        for k, jobs in enumerate(batches):
            sent = pickle.loads(pickle.dumps(list(jobs))) if self.pickled else jobs
            yield k, executor_modal.worker_batch(sent, self.import_path, self.timeout)


@edits
@timeouts
@pytest.mark.parametrize("pickled", [True, False], ids=["pickled", "in-process"])
def test_on_modal(
    tmp_path: Path, targets: None, edit: str, timeout: float | None, pickled: bool
) -> None:
    store = Store(tmp_path / "store")
    p = _planned(store, "modal", edit)
    options = ModalOptions(batch_size=BATCH, episode_timeout=timeout)
    summary = run_with_mapper(p, Containers(_path(edit), timeout, pickled=pickled), store, options=options)
    assert summary.complete and summary.n_ok == len(p.pairs)
    _assert_the_specs(store, p.run_id, _spec())


@edits
@timeouts
def test_a_worker_leaves_the_batch_it_was_handed_as_it_was(
    tmp_path: Path, targets: None, edit: str, timeout: float | None
) -> None:
    """A batch whose container is lost is submitted again with the same jobs."""
    p = _planned(Store(tmp_path / "store"), "modal", edit)
    jobs = executor_modal._jobs(p)  # noqa: SLF001
    before = copy.deepcopy(jobs)
    executor_modal.worker_batch(jobs, _path(edit), timeout)
    assert jobs == before


# ---------- a cloud account ----------


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    shared = Pool(2)
    yield shared
    shared.stop()


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


@edits
@timeouts
def test_on_a_cloud_account(cloud: CloudWorld, edit: str, timeout: float | None) -> None:
    limits = ('\n[axes.limits]\ntype = "categorical"\n'
              "values = [{ calls = [1, 2], per = { minute = 3 } }]\n")
    cloud.write_spec(table=cloud_table(batch_size=BATCH), axes={"messages": MESSAGES},
                     replicates=REPLICATES, extra=limits)
    limit = () if timeout is None else ("--episode-timeout", str(timeout))
    done = cloud.sweep(*limit, target=_path(edit))
    assert done.code == 0, done
    store = Store(cloud.store)
    (run_id,) = store.runs()
    _assert_the_specs(store, run_id, SweepSpec.load(cloud.spec))
