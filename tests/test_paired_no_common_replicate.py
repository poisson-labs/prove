"""The paired test's tree on a condition both runs hold with no replicate in common.

Two stored runs share their salt, so ``diff`` defaults to the paired test. Both hold ``t0`` at
replicates 0 to 15; both hold ``t1``, but run a's replicates are 0 to 7 and run b's are 100 to
107, so ``t1`` has no matched pair. The cell under the paired test reads that as a change of 0.0,
``unchanged``, with ``no matched pairs`` for its limits. The tree built beside it divided by the
zero pair count and exited 3 (``ZeroDivisionError`` in ``tree._units``) on ``diff --json`` and
``diff --full``, while the text ``diff`` (which builds no tree) and ``--method fisher_bh --json``
exited 0. Here every surface prints, and the tree holds ``t1`` as one of its units with no pairs
and a delta of 0.0, the cell's own change.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import cli
from poisson_prove.episode import Episode
from poisson_prove.store import EpisodeRecord, RunManifest, Store

SALT = "no-common-replicate-salt"
HORIZON = 5.0
EVENT_T = 2.0
A_CELLS = {"t0": ["fail"] * 4 + ["ok"] * 12, "t1": ["fail"] * 2 + ["ok"] * 6}
B_CELLS = {"t0": ["fail"] * 12 + ["ok"] * 4, "t1": ["fail"] * 6 + ["ok"] * 2}
#: Run b's first replicate per task: ``t1`` starts past every replicate run a holds.
B_STARTS = {"t1": 100}


def write_run(
    store: Store, run_id: str, cells: Mapping[str, Sequence[str]], starts: Mapping[str, int]
) -> None:
    store.create_run(
        RunManifest(
            run_id=run_id,
            target_id="synthetic@v0",
            t_unit="steps",
            run_salt=SALT,
            axis_types={"task": "categorical"},
            backend="synthetic",
            environment={"note": "built by test_paired_no_common_replicate"},
        )
    )
    records = []
    for index, (task, outcomes) in enumerate(cells.items()):
        for k, outcome in enumerate(outcomes):
            replicate = starts.get(task, 0) + k
            records.append(
                EpisodeRecord.from_episode(
                    Episode(
                        outcome=outcome, t=HORIZON if outcome == "ok" else EVENT_T, horizon=HORIZON
                    ),
                    run_id=run_id,
                    config={"task": task},
                    seed=1000 * index + replicate,
                    replicate_index=replicate,
                    wall_time=0.0,
                )
            )
    store.append(run_id, records)
    store.mark_complete(run_id)


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("no-common-replicate")
    store = Store(path)
    write_run(store, "run-a", A_CELLS, {})
    write_run(store, "run-b", B_CELLS, B_STARTS)
    return path


def run_cli(root: Path, *extra: str) -> tuple[int, str, str]:
    out, err = StringIO(), StringIO()
    argv = ["--store", str(root), "diff", "run-a", "run-b", "--event", "fail", *extra]
    code = cli.main(argv, stdout=out, stderr=err, stdin=StringIO())
    return code, out.getvalue(), err.getvalue()


def cell_of(payload: Mapping[str, Any], task: str) -> dict[str, Any]:
    (cell,) = [c for c in payload["by_event"]["fail"]["cells"] if c["config"] == {"task": task}]
    return cell


def unit_of(payload: Mapping[str, Any], task: str) -> dict[str, Any]:
    (unit,) = [u for u in payload["omnibus"]["units"] if u["config"] == {"task": task}]
    return unit


def finite_numbers(node: Any) -> bool:
    if isinstance(node, float):
        return math.isfinite(node)
    if isinstance(node, Mapping):
        return all(finite_numbers(v) for v in node.values())
    if isinstance(node, list):
        return all(finite_numbers(v) for v in node)
    return True


def test_the_pair_shares_its_seeds_and_t1_has_no_matched_pair(root: Path) -> None:
    code, out, err = run_cli(root, "--json")
    assert code == 0, err
    payload = json.loads(out)
    assert payload["method"] == "mcnemar_bh"
    assert payload["seed_identity_match"] is True
    assert cell_of(payload, "t1")["pairs"] == 0
    assert cell_of(payload, "t0")["pairs"] == 16


@pytest.mark.parametrize(
    "extra",
    [("--json",), ("--method", "mcnemar_bh", "--json"), ("--full",), ("--json", "--by", "task")],
    ids=["json", "mcnemar-json", "full", "json-by-task"],
)
def test_every_paired_surface_prints_with_exit_0(root: Path, extra: tuple[str, ...]) -> None:
    code, out, err = run_cli(root, *extra)
    assert code == 0, err
    assert "ZeroDivisionError" not in err
    assert "invalid value" not in err
    if "--json" in extra:
        assert finite_numbers(json.loads(out))


def test_the_tree_holds_t1_with_no_pairs_and_the_cells_change(root: Path) -> None:
    _, out, _ = run_cli(root, "--json")
    payload = json.loads(out)
    cell, unit = cell_of(payload, "t1"), unit_of(payload, "t1")
    assert cell["delta"] == 0.0
    assert cell["verdict"] == "unchanged"
    assert cell["mde_rise_note"] == cell["mde_fall_note"] == "no matched pairs"
    assert (unit["n_a"], unit["n_b"], unit["events_a"], unit["events_b"]) == (0, 0, 0, 0)
    assert unit["delta"] == cell["delta"] == 0.0
    # t1 stays one of the tree's units, counted as a cell with nothing to exchange.
    omnibus = payload["omnibus"]
    assert omnibus["n_cells"] == 2
    assert omnibus["n_informative_cells"] == 1
    # The location is the mean over both cells: t0's matched change, 0.5, and t1's 0.0.
    assert unit_of(payload, "t0")["delta"] == cell_of(payload, "t0")["delta"] == 0.5
    assert omnibus["location"]["fail"] == pytest.approx(0.25)


def test_the_text_diff_fisher_and_paired_json_agree_on_t1(root: Path) -> None:
    code_text, text, _ = run_cli(root)
    code_fisher, fisher, _ = run_cli(root, "--method", "fisher_bh", "--json")
    code_paired, paired, _ = run_cli(root, "--json")
    assert (code_text, code_fisher, code_paired) == (0, 0, 0)
    (row,) = [line for line in text.splitlines() if line.startswith("task t1")]
    assert (
        row.split()[2:]
        == ["fail", "none", "none", "0.000", "unchanged"] + ["no", "matched", "pairs"] * 2
    )
    assert cell_of(json.loads(fisher), "t1")["verdict"] == "unchanged"
    assert cell_of(json.loads(paired), "t1")["verdict"] == "unchanged"
    assert cell_of(json.loads(paired), "t1")["delta"] == 0.0
