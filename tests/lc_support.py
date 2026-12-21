"""The stores and commands ``tests/test_lc_logrank_caveat.py`` reads, shared with the script that
printed its expected documents (``tests/fixtures/logrank-caveat/print_documents.py``).

Every store is rows written by hand through the store's own writer, as
``tests/test_pf4_surfaces.py`` writes them: no rollout runs and no model is called. A condition
"A m, B n" has ``m`` rows with an outcome in the first run and ``n`` in the second.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Any

from poisson_prove import cli
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash

A_ID = "20261020T100000Z-aaaa"
B_ID = "20261020T100100Z-bbbb"
HORIZON = 10.0
EVENT = "fell"
METHODS = ("fisher_bh", "logrank_bh", "mcnemar_bh")
FAIL_ON = ("worse", "any", "higher", "lower")

#: One part of an arm: how many episodes, how each ended (None: it errored), and when.
Part = tuple[int, str | None, float]
Arm = Sequence[Part]
Cells = Mapping[str, Arm]


def arm(n: int, fell: int = 0, *, stuck: int = 0, errored: int = 0, at: float = 1.0) -> list[Part]:
    """``n`` stored episodes: ``fell`` of them ended in ``fell`` at ``at``, ``stuck`` in ``stuck``
    one step later, ``errored`` have no outcome, and the rest ended ``ok`` at the horizon."""
    rest = n - fell - stuck - errored
    assert rest >= 0, (n, fell, stuck, errored)
    return [(fell, EVENT, at), (stuck, "stuck", at + 1.0), (rest, "ok", HORIZON), (errored, None, 0.0)]


def config_of(name: str, configs: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    return dict(configs[name]) if configs and name in configs else {"cell": name}


def hash_of(name: str, configs: Mapping[str, Mapping[str, Any]] | None = None) -> str:
    return config_hash(config_of(name, configs))


def write_run(
    root: Path,
    run_id: str,
    cells: Cells,
    *,
    salt: str,
    horizon: float = HORIZON,
    created_at: str = "2026-10-20T10:00:00Z",
    configs: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    store = Store(root)
    axis_types = {"cell": "categorical"}
    if configs:
        axis_types = {
            key: "continuous" if isinstance(value, (int, float)) else "categorical"
            for config in configs.values()
            for key, value in config.items()
        }
    store.create_run(
        RunManifest(
            run_id=run_id,
            target_id="lc-target",
            t_unit="steps",
            run_salt=salt,
            axis_types=axis_types,
            backend="local",
            environment={"max_mde_accepted": 0.2},
            created_at=created_at,
        )
    )
    records = []
    for name, parts in cells.items():
        config = config_of(name, configs)
        rep = 0
        for count, outcome, t in parts:
            for _ in range(count):
                common = dict(run_id=run_id, config_hash=config_hash(config), config=config, seed=1000 + rep,
                              replicate_index=rep, confidence=None, meta={}, wall_time=0.01, backend_meta={})
                if outcome is None:
                    records.append(EpisodeRecord(outcome=None, error="ValueError: the rollout raised", t=None, horizon=None, **common))
                else:
                    records.append(EpisodeRecord(outcome=outcome, error=None, t=t, horizon=horizon, **common))
                rep += 1
    store.append(run_id, records)
    store.mark_complete(run_id)


def write_pair(
    root: Path,
    a: Cells,
    b: Cells,
    *,
    shared: bool = False,
    horizon_a: float = HORIZON,
    horizon_b: float = HORIZON,
    configs: Mapping[str, Mapping[str, Any]] | None = None,
) -> Path:
    """Two runs, the first ``A_ID`` and the second ``B_ID``. Their salts differ unless ``shared``,
    which is what the paired test needs."""
    write_run(root, A_ID, a, salt="lc-salt-a", horizon=horizon_a, created_at="2026-10-20T10:00:00Z", configs=configs)
    write_run(root, B_ID, b, salt="lc-salt-a" if shared else "lc-salt-b", horizon=horizon_b,
              created_at="2026-10-20T10:01:00Z", configs=configs)
    return root


# ---------- the command line, in process ----------


@dataclass
class Result:
    code: int
    out: str
    err: str


def prove(root: Path | str, *argv: str) -> Result:
    out, err = StringIO(), StringIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        code = cli.main(["--store", str(root), *argv], stdout=out, stderr=err, stdin=StringIO())
    return Result(code, out.getvalue(), err.getvalue())


# ---------- the comparisons whose documents were printed before the caveat was built ----------

#: name -> (first run's conditions, second run's, the events compared). ``rise``: 50 against 10 and
#: the one row counts as a rise. ``quiet``: 50 against 10 and nothing counts. ``twenty``: 20 against
#: 10. ``even``: 30 against 30. ``two-events``: two conditions, one at 50 against 10 and one at 30
#: against 30, and two events. ``horizon``: 55 against 11, where 20 of the 55 ended after the
#: horizon and are read as still running there.
WORLDS: dict[str, tuple[Cells, Cells, tuple[str, ...]]] = {
    "rise": ({"c": arm(50, 2)}, {"c": arm(10, 9)}, (EVENT,)),
    "quiet": ({"c": arm(50, 5)}, {"c": arm(10, 1)}, (EVENT,)),
    "twenty": ({"c": arm(20, 2)}, {"c": arm(10, 1)}, (EVENT,)),
    "even": ({"c": arm(30, 3)}, {"c": arm(30, 14)}, (EVENT,)),
    "two-events": (
        {"c": arm(50, 2, stuck=5), "d": arm(30, 3, stuck=3)},
        {"c": arm(10, 8, stuck=1), "d": arm(30, 3, stuck=4)},
        (EVENT, "stuck"),
    ),
    "horizon": (
        {"c": [(3, EVENT, 1.0), (20, EVENT, HORIZON + 2.0), (32, "ok", HORIZON)]},
        {"c": arm(11, 2)},
        (EVENT,),
    ),
}


def store_of(root: Path, world: str, method: str) -> Path:
    """Where ``build`` put the pair ``method`` reads: the paired test reads the two runs that
    share a salt, the other two tests the runs that do not."""
    return root / world / ("shared" if method == "mcnemar_bh" else "apart")


def build(root: Path) -> Path:
    """Every pair of ``WORLDS`` twice under ``root``: once with two salts, once with one."""
    for world, (a, b, _) in WORLDS.items():
        for shared in (False, True):
            write_pair(root / world / ("shared" if shared else "apart"), a, b, shared=shared)
    return root


def events_of(world: str) -> list[str]:
    return [word for event in WORLDS[world][2] for word in ("--event", f"{event}:failure")]


#: Every comparison of the set: its name, its world and its method.
COMPARISONS: list[tuple[str, str, str]] = [(f"{world}-{method}", world, method) for world in WORLDS for method in METHODS]


def diff_argv(world: str, method: str) -> list[str]:
    return ["diff", A_ID, B_ID, *events_of(world), "--method", method]


def check_argv(world: str, method: str, fail_on: str) -> list[str]:
    return ["check", A_ID, B_ID, *events_of(world), "--method", method, "--fail-on", fail_on]


def strict(text: str) -> dict[str, Any]:
    """A printed document, refusing the bare ``NaN`` and ``Infinity`` a strict reader refuses."""

    def refuse(word: str) -> Any:
        raise ValueError(f"the document holds {word}")

    doc = json.loads(text, parse_constant=refuse)
    assert isinstance(doc, dict)
    return doc
