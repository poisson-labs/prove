"""What the lab release's M3 tests share (``test_lr_m3_comparison.py``, ``test_lr_m3_pairs_math.py``):
the world of runs this build sweeps and compares, a writer of runs row by row, and the test's own
reading of a store's rows. No model, no network, no key: the rollouts are M2's few lines of
arithmetic.

**The world.** M2's folder (``lr_m2_support``: its rollouts, and ``facts.toml``, which declares a
cost) with three specs more, swept by this build into the store ``runs``. Every run but ``fresh``
is swept with the salt of ``base``, so its conversations are ``base``'s by seed:

| run | spec | what it is |
|---|---|---|
| ``base`` | ``facts.toml`` | complete: three conditions, twelve replicates, priced |
| ``other`` | ``facts.toml`` | another rollout on the same seeds |
| ``fresh`` | ``facts.toml`` | a salt of its own: no seed is shared |
| ``partial`` | ``facts.toml`` | the other rollout, stopped by ``--max-rollouts 5`` |
| ``patchy`` | ``facts.toml`` | one condition raises every time, one some of the time |
| ``narrow`` | ``narrow.toml`` | two of the three conditions |
| ``short`` | ``short.toml`` | six replicates of the twelve |
| ``dear`` | ``dear.toml`` | the other rollout at another declared price |
| ``unpriced`` | ``plain.toml`` | declares no cost |

and beside them the list (``runs --json``) and each comparison of ``PAIRS`` printed with
``diff --json --conversations``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import lr_m2_support as m2
import test_lr_m1_contract as m1
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration

SALT = "m3-base"
DEAR_RATE, DEAR_BASIS = "1.5", "a dearer model, priced by hand"
FACTS = m2.SPECS["facts.toml"]
SPECS = {
    "narrow.toml": FACTS.replace('values = ["easy", "refund", "search"]', 'values = ["easy", "refund"]'),
    "short.toml": FACTS.replace("replicates = 12", "replicates = 6"),
    "dear.toml": FACTS.replace(m2.COST, f'\n[cost]\nusd_per_rollout = {DEAR_RATE}\nbasis = "{DEAR_BASIS}"\n'),
}
OTHER = ("--target", "m2_targets:rollout_other")
#: Each run of the world: its spec and the words its sweep takes beside the name and the salt.
RUNS: dict[str, tuple[str, tuple[str, ...]]] = {
    "base": ("facts.toml", ()),
    "other": ("facts.toml", OTHER),
    "fresh": ("facts.toml", ()),
    "partial": ("facts.toml", (*OTHER, "--max-rollouts", "5")),
    "patchy": ("facts.toml", ("--target", "m2_targets:rollout_patchy")),
    "narrow": ("narrow.toml", OTHER),
    "short": ("short.toml", OTHER),
    "dear": ("dear.toml", OTHER),
    "unpriced": ("plain.toml", OTHER),
}
#: The pairs of the world that share their seeds, baseline first.
PAIRS = [
    ("base", "other"), ("other", "base"), ("base", "base"), ("base", "partial"), ("partial", "base"), ("base", "patchy"),
    ("patchy", "other"), ("base", "narrow"), ("narrow", "base"), ("base", "short"), ("short", "partial"), ("base", "dear"),
    ("base", "unpriced"),
]

Kept = tuple[int, dict[str, Any] | None, str]


def pair_name(a: str, b: str) -> str:
    return f"{a} with {b}"


def build_world(folder: Path) -> dict[str, Any]:
    """Sweep the world (the table above) and keep each command's exit code and document."""
    work = m2.write_folder(folder / "work")
    for name, text in SPECS.items():
        assert text != FACTS, name
        (work / name).write_text(text, encoding="utf-8")
    kept: dict[str, Kept] = {}

    def keep(name: str, ran: m1.Ran) -> None:
        kept[name] = (ran.code, m1.strict(ran.out) if ran.out.strip() else None, ran.err[-2000:])

    for name, (spec, more) in RUNS.items():
        keep(name, m2.swept(work, spec, "--name", name, "--salt", "m3-fresh" if name == "fresh" else SALT, *more))
    keep("runs", m1.prove(work, "runs", "--json", "--store", "runs"))
    for a, b in PAIRS:
        keep(pair_name(a, b), m1.prove(work, "diff", a, b, "--json", "--conversations", "--store", "runs"))
    return {"work": str(work), "kept": kept}


# ---------- a store's rows, as the tests read them ----------

Key = tuple[str, int]


def stored(store: Store | Path, run: str) -> dict[Key, dict[str, Any]]:
    """Each conversation ``Store.read`` returns for ``run``, by its condition's hash and its
    replicate: the stored seed, the stored outcome (None for a conversation without one) and the
    stored ``t`` (None when there is none)."""
    frame = (store if isinstance(store, Store) else Store(store)).read(run, meta=False)
    out: dict[Key, dict[str, Any]] = {}
    for row in frame[["config_hash", "replicate_index", "seed", "outcome", "t"]].to_dict("records"):
        key = (str(row["config_hash"]), int(row["replicate_index"]))
        assert key not in out, key
        outcome, t = row["outcome"], row["t"]
        out[key] = {
            "seed": int(row["seed"]),
            "outcome": outcome if isinstance(outcome, str) else None,
            "t": float(t) if t is not None and t == t else None,
        }
    return out


def expected_pairs(a: Mapping[Key, Mapping[str, Any]], b: Mapping[Key, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Section 5.1 step 3's list, from the two runs' stored rows."""
    def side(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return None if row is None else {"outcome": row["outcome"], "t": row["t"]}

    return [
        {"config_hash": key[0], "replicate_index": key[1], "seed": (a.get(key) or b[key])["seed"], "a": side(a.get(key)), "b": side(b.get(key))}
        for key in sorted(set(a) | set(b))
    ]


def counted(pairs: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Section 5.1 step 3's four counts, from a list of pairs."""
    both = [item for item in pairs if item["a"] is not None and item["b"] is not None]
    return {
        "n_pairs": len(both),
        "n_changed": sum(1 for item in both if item["a"]["outcome"] != item["b"]["outcome"]),
        "n_only_a": sum(1 for item in pairs if item["a"] is not None and item["b"] is None),
        "n_only_b": sum(1 for item in pairs if item["a"] is None and item["b"] is not None),
    }


# ---------- runs written row by row ----------

#: One conversation to write: the condition, the replicate, how it ended (None for one whose
#: rollout raised) and when.
Row = tuple[Mapping[str, Any], int, str | None, float | None]


def seed_of(cfg: Mapping[str, Any], replicate: int, shift: int = 0) -> int:
    """A seed that depends on the condition and the replicate alone, so two runs written here
    share their seeds; ``shift`` gives a run seeds of its own."""
    return (int(config_hash(cfg), 16) + 7919 * replicate + shift) % (2**31)


def write_run(
    store: Store,
    index: int,
    name: str,
    rows: Sequence[Row],
    *,
    salt: str = "written",
    horizon: float = 10.0,
    failures: Sequence[str] = ("bad",),
    cost: Mapping[str, Any] | None = None,
    seed_shift: int = 0,
) -> str:
    """One complete run written through the store's own writer, conversation by conversation;
    ``cost`` is what its manifest records as ``environment.cost`` (None: no such key, as a run
    made before 0.6.0). Returns its id."""
    run_id, created_at = m2.stamp(index)
    configs = [cfg for cfg, _, _, _ in rows]
    environment: dict[str, Any] = {"import_path": "written:rollout", "sweep": {"replicates": 1 + max(k for _, k, _, _ in rows)}}
    if cost is not None:
        environment["cost"] = dict(cost)
    store.create_run(
        RunManifest(
            run_id=run_id, target_id="written", t_unit="steps", run_salt=salt,
            axis_types={key: "categorical" if isinstance(value, str) else "continuous" for key, value in configs[0].items()},
            backend="local", environment=environment, created_at=created_at, declared=Declaration(failures=tuple(failures)), name=name,
        )
    )
    store.append(run_id, [
        EpisodeRecord(
            run_id=run_id, config_hash=config_hash(cfg), config=dict(cfg), seed=seed_of(cfg, k, seed_shift), replicate_index=k,
            outcome=outcome, t=None if outcome is None else t, horizon=None if outcome is None else horizon, confidence=None, meta={},
            error=None if outcome is not None else "ValueError: the rollout raised", wall_time=0.001, backend_meta={},
        )
        for cfg, k, outcome, t in rows
    ])
    store.mark_complete(run_id)
    return run_id
