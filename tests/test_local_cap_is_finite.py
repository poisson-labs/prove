"""``--max-cost`` on this machine takes a finite amount: ``inf``, a number too large to hold and
``nan`` are the same wrong command line, exit 2, before any rollout.

``inf`` compares true with ``>= 0``, so it used to be taken as a cap that holds nothing: the plan
said ``cap $inf`` and every rollout ran. On Modal and a cloud account the same amounts are refused
as every option out of range is there, exit 1 (``test_modal_nonfinite_options.py`` holds Modal).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from poisson_prove import core
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_modal_nonfinite_options import SPEC, Scene

COST = "\n[cost]\nusd_per_rollout = 0.01\n"
NOT_FINITE = ["inf", "1e400", "nan"]
COUNTED = """
import os
from poisson_prove.episode import Episode


def rollout(cfg, seed):
    with open({calls!r}, "a") as fh:
        fh.write("called\\n")
    return Episode(outcome="survived", t=1.0, horizon=1.0)
"""


@pytest.fixture
def scene(tmp_path: Path) -> Scene:
    made = Scene(tmp_path)
    made.spec.write_text(SPEC + COST, encoding="utf-8")
    (made.work / "nf_target" / "__init__.py").write_text(
        COUNTED.format(calls=str(tmp_path / "calls")), encoding="utf-8"
    )
    return made


@pytest.mark.parametrize("mode", ["--dry-run", "--yes"])
@pytest.mark.parametrize("amount", NOT_FINITE)
def test_a_cap_that_is_not_finite_is_a_wrong_command_line(
    scene: Scene, mode: str, amount: str
) -> None:
    done = scene.prove("sweep", "--max-mde", "0.9", mode, "--max-cost", amount)
    assert done.code == 2, (done.code, done.out, done.err)
    assert done.out == "" and "--max-cost takes an amount in dollars" in done.err, done.err
    assert not (scene.root / "calls").exists() and not scene.store.exists()


@pytest.mark.parametrize("amount", NOT_FINITE)
def test_the_python_plan_refuses_it_too(
    scene: Scene, monkeypatch: pytest.MonkeyPatch, amount: str
) -> None:
    monkeypatch.chdir(scene.work)
    monkeypatch.syspath_prepend(str(scene.work))
    with pytest.raises(core.Refusal) as refused:
        core.plan(
            core.read_spec("prove.toml"),
            store=core.open_store(str(scene.store), verb="sweep"),
            overrides={"max_cost": float(amount), "max_mde": 0.9},
        )
    assert refused.value.usage and "--max-cost" in str(refused.value)


@pytest.mark.parametrize("amount", ["0.08", "5"])
def test_a_finite_cap_still_holds(scene: Scene, amount: str) -> None:
    done = scene.prove("sweep", "--max-mde", "0.9", "--dry-run", "--max-cost", amount)
    assert done.code == (1 if amount == "0.08" else 0), (done.code, done.err)


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


@pytest.mark.parametrize("amount", NOT_FINITE)
def test_a_cloud_sweep_refuses_it_before_anything_starts(w: CloudWorld, amount: str) -> None:
    w.write_spec(table=cloud_table())
    done = w.sweep("--max-cost", amount)
    assert done.code == 1 and "max_cost" in done.err, done
    assert w.heads() == [] and w.ledger() == [] and w.runs() == []
