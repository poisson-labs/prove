"""The amounts in a refusal or a stop over money read as they do in the plan.

A sweep on Modal or a cloud account that is refused at its cap, or stopped at its stop, says the
estimate, the cap and the ledger's total. Those amounts used to be rounded to cents before the
sentence was written, so a cap under a cent read ``$0``, and an estimate just over a two-cent cap
read the same as the cap. Each case here compares the sentence with the plan's own words for the
same amounts: under a cent, near the cap, and over a thousand dollars.

No account is touched: Modal's functions are called without Modal, the command line runs beside a
stand-in ``modal`` package, and the cloud is the fakes of ``rb_cloud_support.py``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.executor_cloud as ec
import poisson_prove.executor_modal as em
from poisson_prove import _look
from poisson_prove.executor import plan
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_modal_nonfinite_options import Scene

#: ``(estimate, cap)``: under a cent, near the cap, over $1,000.
AMOUNTS = [(0.0005, 0.0001), (0.0063, 0.004), (0.021, 0.02), (1234.5, 1200.25)]


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


@pytest.fixture
def scene(tmp_path: Path) -> Scene:
    return Scene(tmp_path)


def amounts(text: str) -> list[str]:
    return re.findall(r"\$[0-9][0-9,.]*[0-9]|\$[0-9]", text)


def modal_plan(tmp_path: Path) -> Any:
    spec = SweepSpec.build([{"x": 0.1}, {"x": 0.2}], replicates=2, target_id="t", t_unit="steps")
    return plan(spec, Store(tmp_path / "store"), backend="modal")


# ---------- Modal ----------


@pytest.mark.parametrize(("estimate", "cap"), AMOUNTS)
def test_modals_refusal_from_python_says_the_plans_amounts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, estimate: float, cap: float
) -> None:
    monkeypatch.setattr(em, "estimate_cost", lambda *_a, **_k: estimate)
    options = em.ModalOptions(max_cost=cap, est_seconds_per_episode=1.0)
    p = modal_plan(tmp_path)
    with pytest.raises(em.CostGuard) as refused:
        em._check_cost(p, options, em.ImageSpec())
    assert amounts(str(refused.value)) == [_look.fmt_dollars(estimate), _look.fmt_dollars(cap)]
    block = em.preflight_modal(p, em.ModalTarget("t:rollout", em.ImageSpec()), options)
    cost = next(line for line in block.splitlines() if line.startswith("Cost: "))
    assert amounts(cost)[0] == _look.fmt_dollars(estimate), cost


@pytest.mark.parametrize(
    ("cap", "seconds", "said"),
    [("0.0001", "10", "$0.00010"), ("0.004", "120", "$0.0040"), ("0.02", "400", "$0.020")],
)
def test_modals_refusal_on_the_command_line_says_the_plans_amounts(
    scene: Scene, cap: str, seconds: str, said: str
) -> None:
    planned = scene.sweep("--dry-run", "--max-cost", "1000", "--est-seconds", seconds)
    assert planned.code == 0, planned.err
    estimate = amounts(next(x for x in planned.out.splitlines() if "Modal's" in x))[0]
    done = scene.sweep("--dry-run", "--max-cost", cap, "--est-seconds", seconds)
    assert done.code == 1, (done.code, done.err)
    error = next(line for line in done.err.splitlines() if line.startswith("error:"))
    assert amounts(error) == [estimate, said], (estimate, error)
    assert scene.reached == ""


# ---------- a cloud account ----------


@pytest.mark.parametrize("spent", [0.0, 0.0031, 1000.4])
@pytest.mark.parametrize(("estimate", "cap"), AMOUNTS)
def test_the_clouds_cap_refusal_from_python_says_each_amount(
    tmp_path: Path, estimate: float, cap: float, spent: float
) -> None:
    ledger = ec._Ledger(tmp_path / "ledger.jsonl")
    if spent:
        ledger.open(run_id="earlier", stop_cost=spent)
        ledger.close(run_id="earlier", charge=spent)
    total = ledger.total()
    options = ec.CloudOptions(**cloud_table(max_cost=cap, stop_cost=cap))
    with pytest.raises(ec.CloudCostGuard) as refused:
        ec._check_cap(ledger, estimate, options)
    expected = [_look.fmt_dollars(x) for x in (estimate, total, cap)]
    assert amounts(str(refused.value).split(" (ledger ")[0]) == expected, refused.value


def test_the_clouds_cap_refusal_on_the_command_line_says_the_plans_amounts(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.004, max_cost=0.004))
    done = w.sweep("--dry-run")
    assert done.code == 1, done
    estimate = amounts(next(line for line in done.out.splitlines() if "cap $" in line))[0]
    assert estimate != "$0"
    [error] = done.errors
    assert amounts(error.split(" (ledger ")[0]) == [estimate, "$0", "$0.0040"], done


def test_a_cloud_sweep_stopped_at_a_stop_under_a_cent_says_the_stop(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.004, max_cost=0.02), replicates=4)
    done = w.sweep(target="bu_targets.cloud:slow")
    assert done.code == 3, done
    [error] = done.errors
    said = amounts(error.split(" (ledger ")[0])
    assert said[1] == "$0.0040" and said[0] != "$0", error
    assert "the stop fired at $0.0040" in error, error
