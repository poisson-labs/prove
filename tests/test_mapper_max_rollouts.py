"""``max_rollouts`` on the backends that run through a mapper (Modal, a cloud account) stops at
the number given, as a sweep on this machine does.

The runner used to submit whole batches up to the one holding the Nth rollout. With the default
batch sizes that ran up to 63 (Modal) or 255 (cloud) rollouts past ``max_rollouts``, while the
plan and the cap priced the agent's own calls for ``max_rollouts`` rollouts only; and a number
inside the last batch ran everything and left the run complete. These tests hold the count, the
ending and the estimates to the number.

No account is touched: an in-process mapper runs each batch through ``worker_batch``, and the
rollout counts its own calls.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.executor_cloud as executor_cloud
from poisson_prove import _cost
from poisson_prove.episode import Episode
from poisson_prove.executor import Plan, plan, run_local
from poisson_prove.executor_modal import (
    ImageSpec,
    Job,
    ModalOptions,
    Result,
    estimate_cost,
    run_with_mapper,
    worker_batch,
)
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store

PATH = f"{__name__}:rollout"
CALLS: list[tuple[str, int]] = []
BATCH = 5
CELLS = ("a", "b", "c")
REPLICATES = 4
TOTAL = len(CELLS) * REPLICATES
MODAL_BATCH = ModalOptions().batch_size
CLOUD_BATCH = next(
    f.default for f in dataclasses.fields(executor_cloud.CloudOptions) if f.name == "batch_size"
)

assert TOTAL == 12 and math.ceil(TOTAL / BATCH) == 3, "the tests assume batches of 5, 5, 2"


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    CALLS.append((cfg["cell"], seed))
    return Episode(outcome="survived", t=1.0, horizon=1.0)


@pytest.fixture(autouse=True)
def _no_calls_yet() -> Iterator[None]:
    CALLS.clear()
    yield
    CALLS.clear()


def mapper(batches: Sequence[Sequence[Job]]) -> Iterator[tuple[int, list[Result]]]:
    for index, jobs in enumerate(batches):
        yield index, worker_batch(jobs, PATH, None)


def spec(root: Path, *, replicates: int = REPLICATES, cost: str | None = None) -> SweepSpec:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "sweep.toml"
    text = (
        f'target_id = "cap"\nt_unit = "steps"\nreplicates = {replicates}\n\n[axes.cell]\n'
        f'type = "categorical"\nvalues = ["a", "b", "c"]\n'
    )
    if cost is not None:
        text += f"\n[cost]\nusd_per_rollout = {cost}\n"
    path.write_text(text, encoding="utf-8")
    return SweepSpec.load(path)


def cloud_options(root: Path, **over: Any) -> Any:
    values: dict[str, Any] = {
        "provider": "aws", "region": "us-east-2", "nodes": 1, "machine_type": "m7i.2xlarge",
        "slots_per_node": 2, "usd_per_node_hour": 0.403, "price_asof": "fixture price",
        "ledger": root / "ledger.jsonl", "stop_cost": 500.0, "max_cost": 500.0,
        "est_seconds_per_episode": 60.0, "boot_minutes": 0.0, "idle_minutes": 2.0,
    }  # fmt: skip
    values.update(over)
    return executor_cloud.CloudOptions(**values)


def run(p: Plan, store: Store, backend: str, options: ModalOptions) -> Any:
    """The runner as each backend calls it: Modal with its own cost check, a cloud account with
    a placement and a cost check of its own."""
    if backend == "modal":
        return run_with_mapper(p, mapper, store, options=options)
    return run_with_mapper(
        p, mapper, store, options=options, backend="cloud",
        placement={"provider": "aws"}, cost_check=lambda _plan: None,
    )  # fmt: skip


BACKENDS = ["modal", "cloud"]


# ---------- the count and the ending ----------


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("n", [1, 4, 5, 6, 7, 10, 11])
def test_a_capped_run_calls_the_rollout_exactly_n_times_and_is_left_partial(
    tmp_path: Path, backend: str, n: int
) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec(tmp_path), store, backend=backend, import_path=PATH)
    summary = run(p, store, backend, ModalOptions(batch_size=BATCH, max_rollouts=n))
    assert len(CALLS) == n, f"{len(CALLS)} rollouts were called for max_rollouts={n}"
    frame = store.read(p.run_id)
    assert len(frame) == n and summary.n_ok + summary.n_errored == n
    assert summary.stopped_by == "max_rollouts" and summary.complete is False
    assert store.manifest(p.run_id).status == "partial"
    first_n = sorted((q.config_hash, q.replicate_index) for q in p.pairs[:n])
    assert sorted(zip(frame["config_hash"], frame["replicate_index"], strict=True)) == first_n


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("n", [TOTAL, TOTAL + 1, 500])
def test_a_cap_at_or_above_what_is_left_runs_everything_and_completes(
    tmp_path: Path, backend: str, n: int
) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec(tmp_path), store, backend=backend, import_path=PATH)
    summary = run(p, store, backend, ModalOptions(batch_size=BATCH, max_rollouts=n))
    assert len(CALLS) == TOTAL
    assert summary.stopped_by is None and summary.complete is True
    assert store.manifest(p.run_id).status == "complete"


@pytest.mark.parametrize(
    ("backend", "batch"), [("modal", MODAL_BATCH), ("cloud", CLOUD_BATCH)], ids=BACKENDS
)
def test_at_the_default_batch_size_a_cap_of_one_calls_one_rollout(
    tmp_path: Path, backend: str, batch: int
) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec(tmp_path, replicates=batch), store, backend=backend, import_path=PATH)
    assert len(p.pairs) == 3 * batch
    summary = run(p, store, backend, ModalOptions(batch_size=batch, max_rollouts=1))
    assert len(CALLS) == 1, f"{len(CALLS)} rollouts were called for max_rollouts=1"
    assert summary.stopped_by == "max_rollouts" and len(store.read(p.run_id)) == 1


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_capped_remote_run_stops_where_one_on_this_machine_does(
    tmp_path: Path, backend: str
) -> None:
    local_store = Store(tmp_path / "local")
    local = plan(spec(tmp_path / "a"), local_store, backend="local", run_salt="same")
    run_local(local, rollout, local_store, max_rollouts=7, batch_size=BATCH)
    on_this_machine = sorted(CALLS)
    CALLS.clear()
    store = Store(tmp_path / "remote")
    p = plan(spec(tmp_path / "b"), store, backend=backend, import_path=PATH, run_salt="same")
    run(p, store, backend, ModalOptions(batch_size=BATCH, max_rollouts=7))
    assert sorted(CALLS) == on_this_machine and len(CALLS) == 7


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("n", [3, 7, 11])
def test_a_capped_run_resumes_to_the_whole_sweep_with_no_rollout_called_twice(
    tmp_path: Path, backend: str, n: int
) -> None:
    store = Store(tmp_path / "store")
    made = spec(tmp_path)
    first = plan(made, store, backend=backend, import_path=PATH)
    run(first, store, backend, ModalOptions(batch_size=BATCH, max_rollouts=n))
    resumed = plan(made, store, backend=backend, import_path=PATH, resume=first.run_id)
    assert resumed.already_stored == n and len(resumed.pairs) == TOTAL - n
    summary = run(resumed, store, backend, ModalOptions(batch_size=BATCH))
    assert summary.complete is True and summary.stopped_by is None
    assert len(CALLS) == TOTAL and len(set(CALLS)) == TOTAL
    assert len(store.read(first.run_id)) == TOTAL


def test_progress_reports_against_the_whole_plan_and_ends_at_the_cap(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec(tmp_path), store, backend="modal")
    seen: list[tuple[int, int]] = []
    run_with_mapper(
        p, mapper, store, options=ModalOptions(batch_size=BATCH, max_rollouts=7),
        on_progress=lambda done, total: seen.append((done, total)),
    )  # fmt: skip
    assert seen == [(5, TOTAL), (7, TOTAL)]


# ---------- what the cap and the plan price ----------


def test_a_cap_that_holds_one_declared_rollout_is_not_spent_past(tmp_path: Path) -> None:
    """``[cost]`` declares $1 a rollout and the cap is $2: one rollout fits, two are the cap, and
    a whole batch is far over it."""
    store = Store(tmp_path / "store")
    p = plan(spec(tmp_path, replicates=MODAL_BATCH, cost="1.0"), store, backend="modal")
    options = ModalOptions(max_rollouts=1, max_cost=2.0, est_seconds_per_episode=0.001)
    priced = _cost.agent_of(p.spec, len(p.pairs), options.max_rollouts)
    run_with_mapper(p, mapper, store, options=options)
    assert priced.rollouts == 1 and len(CALLS) == priced.rollouts
    assert len(CALLS) * 1.0 <= options.max_cost


@pytest.mark.parametrize("n", [1, 7, TOTAL, TOTAL + 30])
def test_modals_compute_estimate_prices_the_rollouts_the_run_will_make(
    tmp_path: Path, n: int
) -> None:
    p = plan(spec(tmp_path), Store(tmp_path / "store"), backend="modal")
    whole = estimate_cost(p, ModalOptions(est_seconds_per_episode=60.0), ImageSpec())
    capped = estimate_cost(
        p, ModalOptions(est_seconds_per_episode=60.0, max_rollouts=n), ImageSpec()
    )
    assert whole is not None and capped is not None
    assert capped == pytest.approx(whole * min(n, TOTAL) / TOTAL)


def test_the_cloud_estimate_prices_the_batches_the_run_will_make(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec(tmp_path, replicates=400), store, backend="cloud", import_path=PATH)
    assert len(p.pairs) == 1200
    whole = executor_cloud.estimate_cloud_cost(p, cloud_options(tmp_path))
    one_batch = executor_cloud.estimate_cloud_cost(p, cloud_options(tmp_path, max_rollouts=1))
    same = executor_cloud.estimate_cloud_cost(p, cloud_options(tmp_path, max_rollouts=CLOUD_BATCH))
    all_of_it = executor_cloud.estimate_cloud_cost(p, cloud_options(tmp_path, max_rollouts=5000))
    small = plan(
        spec(tmp_path / "small", replicates=1), Store(tmp_path / "s"), backend="cloud",
        import_path=PATH,
    )  # fmt: skip
    assert one_batch < whole and all_of_it == whole
    # One rollout and one full batch are one wave of the nodes: the same estimate as a plan of
    # three rollouts.
    assert one_batch == same == executor_cloud.estimate_cloud_cost(small, cloud_options(tmp_path))
