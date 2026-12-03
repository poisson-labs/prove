"""What the lab release's M2 tests share (``test_lr_m2_facts.py``, ``test_lr_m2_baseline_math.py``):
the world of runs this build sweeps, and a writer of runs for the grid of counts and the 200-run
store. No model, no network, no key: every rollout here is a few lines of arithmetic.

**The world.** One folder with four sweep specs and one module of rollouts, swept by this build
into the store ``runs``, each sweep with ``--json`` and a salt of its own so every session draws
the same conversations:

| run | spec | what it is |
|---|---|---|
| ``base`` | ``facts.toml`` | complete; declares outcomes, failures and a success, and a cost |
| ``paired`` | ``facts.toml`` | another rollout, ``--pair-with base`` |
| ``fresh`` | ``facts.toml`` | paired with nothing, a salt of its own |
| ``partial`` | ``facts.toml`` | stopped by ``--max-rollouts 5`` |
| ``raised`` | ``facts.toml`` | every rollout raises |
| ``patchy`` | ``facts.toml`` | one condition raises every time, one some of the time |
| ``plain`` | ``plain.toml`` | declares failures only, and no cost |
| ``kindless`` | ``kindless.toml`` | declares nothing |
| ``tiny`` | ``tiny.toml`` | three replicates: no lone condition can be flagged |
| ``gained`` | ``plain.toml``, then ``priced.toml`` | opened with no cost, resumed from the spec with one |
| ``lost`` | ``priced.toml``, then ``plain.toml`` | opened with a cost, resumed from the spec without |

and beside them two plans (``plan-salted``, ``plan-paired``), ``runs --json``, and each of
``base``, ``plain`` and ``patchy`` compared with itself.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import test_lr_m1_contract as m1
from poisson_prove.executor import derive_seed
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration

RATE, BASIS = "0.07", "measured once, on a Tuesday"

TARGETS = '''\
"""Rollouts for the M2 tests: one draw from the seed decides how a conversation ends."""

import random

from poisson_prove import Episode


def _ended(seed, timeout, violated, escalated):
    draw = random.Random(seed).random()
    if draw < timeout:
        return Episode(outcome="timeout", t=10.0, horizon=10.0)
    if draw < timeout + violated:
        return Episode(outcome="violated", t=4.0, horizon=10.0)
    if draw < timeout + violated + escalated:
        return Episode(outcome="escalated", t=6.0, horizon=10.0)
    return Episode(outcome="resolved", t=5.0, horizon=10.0)


def rollout(cfg, seed):
    if cfg["scenario"] == "easy":
        return Episode(outcome="resolved", t=3.0, horizon=10.0)
    return _ended(seed, 0.25, 0.20, 0.15)


def rollout_other(cfg, seed):
    return _ended(seed, 0.10, 0.35, 0.15)


def rollout_raises(cfg, seed):
    raise ValueError("the rollout raised")


def rollout_patchy(cfg, seed):
    if cfg["scenario"] == "refund" or (cfg["scenario"] == "search" and seed % 3 == 0):
        raise ValueError("the rollout raised")
    return rollout(cfg, seed)
'''

DESIGN = """\
target = "m2_targets:rollout"
target_id = "{target_id}"
t_unit = "turns"
replicates = {replicates}

[axes.scenario]
type = "categorical"
values = ["easy", "refund", "search"]
"""
FAILURES = '\n[declare]\nfailures = ["timeout", "violated"]\n'
COST = f'\n[cost]\nusd_per_rollout = {RATE}\nbasis = "{BASIS}"\n'
SPECS = {
    "facts.toml": DESIGN.format(target_id="m2-facts", replicates=12)
    + '\n[declare]\noutcomes = ["escalated", "resolved", "timeout", "unused", "violated"]\n'
    + 'failures = ["timeout", "violated"]\nsuccesses = ["resolved"]\n'
    + COST,
    "plain.toml": DESIGN.format(target_id="m2-plain", replicates=12) + FAILURES,
    "priced.toml": DESIGN.format(target_id="m2-plain", replicates=12) + FAILURES + COST,
    "kindless.toml": DESIGN.format(target_id="m2-kindless", replicates=12),
    "tiny.toml": DESIGN.format(target_id="m2-tiny", replicates=3) + FAILURES,
}
#: Each run's rows once it is whole: three conditions at twelve replicates.
ROWS = 36

Kept = tuple[int, dict[str, Any] | None, str]


def write_folder(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    (work / "m2_targets.py").write_text(TARGETS, encoding="utf-8")
    for name, text in SPECS.items():
        (work / name).write_text(text, encoding="utf-8")
    return work


def swept(work: Path, spec: str, *more: str) -> m1.Ran:
    return m1.prove(work, "sweep", spec, "--yes", "--json", "--batch-size", "4096", "--store", "runs", "--max-mde", "1", *more)


def build_world(folder: Path) -> dict[str, Any]:
    """Sweep the world (the table above) and keep each command's exit code and document."""
    work = write_folder(folder / "work")
    kept: dict[str, Kept] = {}

    def keep(name: str, ran: m1.Ran) -> None:
        kept[name] = (ran.code, m1.strict(ran.out) if ran.out.strip() else None, ran.err[-2000:])

    def new(name: str, spec: str, *more: str) -> None:
        keep(name, swept(work, spec, "--name", name, "--salt", f"m2-{name}", *more))

    new("base", "facts.toml")
    keep("paired", swept(work, "facts.toml", "--name", "paired", "--pair-with", "base", "--target", "m2_targets:rollout_other"))
    new("fresh", "facts.toml")
    new("partial", "facts.toml", "--max-rollouts", "5")
    new("raised", "facts.toml", "--target", "m2_targets:rollout_raises")
    new("patchy", "facts.toml", "--target", "m2_targets:rollout_patchy")
    new("plain", "plain.toml")
    new("kindless", "kindless.toml")
    new("tiny", "tiny.toml")
    new("gained", "plain.toml", "--max-rollouts", "5")
    keep("gained-resumed", swept(work, "priced.toml", "--resume", "gained"))
    new("lost", "priced.toml", "--max-rollouts", "5")
    keep("lost-resumed", swept(work, "plain.toml", "--resume", "lost"))
    plan = ("sweep", "facts.toml", "--dry-run", "--json", "--store", "runs", "--max-mde", "1")
    keep("plan-salted", m1.prove(work, *plan, "--salt", "a-salt-given"))
    keep("plan-paired", m1.prove(work, *plan, "--pair-with", "base"))
    # Moved by M2A-1 (2026-11-30 19:20) and M2B-1 (2026-12-02): the figure comes only with
    # --baseline, so the world's list asks for it; B1 holds the list without it.
    keep("runs", m1.prove(work, "runs", "--json", "--baseline", "--store", "runs"))
    for name in ("base", "plain", "patchy"):
        keep(f"diff-{name}", m1.prove(work, "diff", name, name, "--json", "--store", "runs"))
    return {"work": str(work), "kept": kept}


# ---------- runs written through the store's own writer ----------


def written_run(
    store: Store,
    run_id: str,
    *,
    salt: str,
    created_at: str,
    configs: Sequence[Mapping[str, Any]],
    endings: Mapping[str, Sequence[str]],
    declared: Declaration | None,
    target_id: str = "written",
    name: str | None = None,
    horizon: float = 20.0,
) -> None:
    """One complete run, written as a sweep writes one: ``endings`` gives, for each condition's
    hash, how each of its replicates ended, in replicate order. The seeds are the salt's, so two
    runs written with one salt are a pair."""
    axis_types = {key: "categorical" if isinstance(value, str) else "continuous" for key, value in configs[0].items()}
    store.create_run(
        RunManifest(
            run_id=run_id, target_id=target_id, t_unit="steps", run_salt=salt, axis_types=axis_types, backend="local",
            environment={"import_path": "written:rollout", "sweep": {"replicates": len(next(iter(endings.values())))}},
            created_at=created_at, declared=declared, name=name,
        )
    )
    records = [
        EpisodeRecord(
            run_id=run_id, config_hash=config_hash(cfg), config=dict(cfg), seed=derive_seed(salt, config_hash(cfg), k),
            replicate_index=k, outcome=outcome, t=horizon if outcome == "timeout" else 2.0, horizon=horizon, confidence=None,
            meta={}, error=None, wall_time=0.001, backend_meta={},
        )
        for cfg in configs
        for k, outcome in enumerate(endings[config_hash(cfg)])
    ]
    store.append(run_id, records)
    store.mark_complete(run_id)


def stamp(index: int) -> tuple[str, str]:
    """A run id and its creation time, one second after the one before."""
    hours, minutes, seconds = index // 3600, (index // 60) % 60, index % 60
    clock = f"{hours:02d}{minutes:02d}{seconds:02d}"
    return f"20261101T{clock}Z-{index:04x}", f"2026-11-01T{hours:02d}:{minutes:02d}:{seconds:02d}Z"
