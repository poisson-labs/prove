"""A rollout whose text is not valid Unicode costs its own row and nothing else.

A string in Python can hold half of a character pair, or a byte of a file name that was not UTF-8.
Neither can be written as UTF-8, which is what the store writes, so a rollout that returned one in
its outcome, or raised an error that names such a file, made the write of its batch raise: every
other row of the batch was lost and the sweep ended.

An error's text is now stored with the character written out. An outcome that holds one is not one
a store can hold, so its row is an error that says so; so is a ``case_id``, which has a column of
its own. That holds on this machine, in a process of its own under ``episode_timeout``, in a Modal
container and on a cloud worker, and ``sweep --try`` refuses what a sweep would.

Nothing here reaches Modal, a cloud or a model: a container is the function Prove ships, handed its
batch and handing back its answer as bytes, and the cloud is the fakes of ``rb_cloud_support.py``.
"""

from __future__ import annotations

import io
import itertools
import json
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.executor_modal as em
from isolated_support import FORK_AVAILABLE, isolated
from poisson_prove.cli import main
from poisson_prove.episode import Episode
from poisson_prove.executor import plan, run_local
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_unstorable_meta_is_one_row import Remote

CASES = 8
BAD = 3
_N = itertools.count()

#: What the one bad case holds, and the last line of its row's error.
SAID = {
    "error": "ValueError: no such file: report-\\udcff.txt",
    "outcome": "UnicodeEncodeError: the rollout returned an Episode whose outcome is not valid Unicode: ok\\ud800",
    "case-id": (
        "MetaNotSerializable: the rollout returned an Episode whose meta cannot be stored: "
        "meta.case_id is not valid Unicode: refund\\ud800"
    ),
}

AGENT = """
from poisson_prove.episode import Episode


def rollout(cfg, seed):
    if cfg["cell"] == "error":
        raise ValueError("no such file: report-\\udcff.txt")
    outcome = "ok\\ud800" if cfg["cell"] == "outcome" else "ok"
    case = "refund\\ud800" if cfg["cell"] == "case-id" else "refund"
    return Episode(outcome=outcome, t=1.0, horizon=10.0, meta={"case_id": case})
"""

TIMEOUTS = pytest.mark.parametrize(
    "timeout", [None, pytest.param(30.0, marks=pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork"))],
    ids=["in-process", "episode-timeout"],
)
HOLDS = pytest.mark.parametrize("holds", SAID)


def rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """Good in every case but one, which holds what the condition names."""
    holds = cfg["holds"] if cfg["case"] == BAD else ""
    if holds == "error":
        raise ValueError("no such file: report-\udcff.txt")
    case = "refund\ud800" if holds == "case-id" else "refund"
    return Episode(outcome="ok\ud800" if holds == "outcome" else "ok", t=1, horizon=10, meta={"case_id": case})


def spec_of(holds: str) -> SweepSpec:
    return SweepSpec.build(
        [{"case": case, "holds": holds} for case in range(CASES)], target_id="t@v0", t_unit="steps", replicates=1,
    )


def ends_of(store: Store, run_id: str, axis: str) -> dict[Any, str]:
    """How each case ended, as stored: its outcome, or the last line of its error."""
    rows = store.read(run_id, meta=False).itertuples()
    return {
        row.config[axis]: row.error.strip().splitlines()[-1] if isinstance(row.error, str) else row.outcome
        for row in rows
    }


def one_errored_row(ends: Mapping[int, str], holds: str) -> None:
    assert ends == {case: SAID[holds] if case == BAD else "ok" for case in range(CASES)}


@TIMEOUTS
@HOLDS
def test_on_this_machine_it_is_one_errored_row(tmp_path: Path, holds: str, timeout: float | None) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec_of(holds), store)
    summary = run_local(p, rollout, store, episode_timeout=timeout)
    assert summary.complete and (summary.n_ok, summary.n_errored) == (CASES - 1, 1)
    one_errored_row(ends_of(store, p.run_id, "case"), holds)


def _on_modal(root: str, holds: str, timeout: float | None) -> tuple[Any, ...]:
    target = f"{__name__}:rollout"
    store, remote = Store(Path(root)), Remote()
    p = plan(spec_of(holds), store, backend="modal", import_path=target)
    options = em.ModalOptions(batch_size=4, infra_retries=2, episode_timeout=timeout)
    summary = em.run_with_mapper(p, em._ModalMapper(remote, target, timeout), store, options=options)
    return remote.inputs, summary.n_ok, summary.n_errored, ends_of(store, p.run_id, "case")


@TIMEOUTS
@HOLDS
def test_in_a_modal_container_it_is_one_errored_row(tmp_path: Path, holds: str, timeout: float | None) -> None:
    inputs, n_ok, n_errored, ends = isolated(_on_modal, str(tmp_path / "store"), holds, timeout)
    assert (inputs, n_ok, n_errored) == (2, CASES - 1, 1)
    one_errored_row(ends, holds)


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool(1)
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
            yield made
    finally:
        pool.stop()


def test_on_a_cloud_worker_it_is_one_errored_row(w: CloudWorld) -> None:
    """Four conditions in one batch: the good one is stored beside the three that are not."""
    name = f"not_unicode_cloud_{next(_N)}"
    package = w.root / "pkgs" / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(AGENT, encoding="utf-8")
    w.write_spec(table=cloud_table(packages=[name], batch_size=4), cells=("good", *SAID), replicates=1)
    try:
        done = w.sweep(target=f"{name}:rollout")
        assert done.code == 0, done
        [run] = w.runs()
        assert run["status"] == "complete"
        assert ends_of(Store(w.store), run["run_id"], "cell") == {"good": "ok", **SAID}
        assert w.not_terminated() == [], "the cluster was left running"
    finally:
        sys.modules.pop(name, None)


@pytest.mark.parametrize("holds", ["outcome", "case-id"])
def test_a_trial_call_refuses_it_as_a_sweep_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, holds: str
) -> None:
    """A trial prints what the rollout returned, so it met the character as it printed."""
    name = f"not_unicode_agent_{next(_N)}"
    (tmp_path / f"{name}.py").write_text(AGENT, encoding="utf-8")
    (tmp_path / "prove.toml").write_text(
        f'target = "{name}:rollout"\ntarget_id = "t@v0"\nt_unit = "steps"\nreplicates = 2\n\n'
        f'[axes.cell]\ntype = "categorical"\nvalues = ["{holds}"]\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for variable in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE"):
        monkeypatch.delenv(variable, raising=False)
    out, err = io.StringIO(), io.StringIO()
    argv = ["sweep", "--try", "--yes", "--json", "--config", json.dumps({"cell": holds}), "--seed", "1"]
    code = main(argv, stdout=out, stderr=err, stdin=io.StringIO())
    tried = json.loads(out.getvalue())
    assert (code, tried["verdict"]) == (1, "failed"), (code, err.getvalue())
    assert tried["call"]["ended"] == "unstorable"
    assert tried["sentence"] == SAID[holds].partition(": ")[2]
