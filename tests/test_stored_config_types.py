"""A condition read back from the store is the condition the sweep passed.

The store's ``config`` column holds a condition in the form its cell key is hashed from, every
number a float. A run's manifest holds each of the sweep's conditions as it was passed, so a
row's condition is read back from there: a whole number is an ``int`` again, in ``Store.read``,
in ``inspect``'s ``reproduce`` and in the Python line. What is written, and ``config_hash``, do
not change, so this holds for every run a sweep has stored.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from poisson_prove import Episode
from poisson_prove.cli import main
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash

RUN = "r1"
PASSED = {"turns": 3, "rate": 0.5, "whole_float": 2.0, "on": True, "nested": {"k": [1, 2.5]}}
OTHER = {"turns": 4, "rate": 0.5, "whole_float": 2.0, "on": True, "nested": {"k": [1, 2.5]}}


def kinds(value: Any) -> Any:
    """The value with each leaf replaced by its type's name."""
    if isinstance(value, dict):
        return {k: kinds(v) for k, v in value.items()}
    if isinstance(value, list):
        return [kinds(v) for v in value]
    return type(value).__name__


def _manifest(configs: list[dict[str, Any]] | None) -> RunManifest:
    environment: dict[str, Any] = {}
    if configs is not None:
        environment["sweep"] = {"configs": configs, "replicates": 2}
    return RunManifest(
        run_id=RUN,
        target_id="agent",
        t_unit="steps",
        run_salt="salt",
        axis_types={"turns": "categorical"},
        backend="local",
        environment=environment,
    )


def _rec(cfg: dict[str, Any], rep: int) -> EpisodeRecord:
    episode = Episode(outcome="resolved", t=1.0, horizon=10.0)
    return EpisodeRecord.from_episode(
        episode, run_id=RUN, config=cfg, seed=rep, replicate_index=rep, wall_time=0.1
    )


def _stored_text(root: Path) -> list[str]:
    part = root / RUN / "episodes" / "part-00000.parquet"
    return pq.read_table(part, columns=["config"]).column("config").to_pylist()


def test_a_condition_reads_back_with_the_types_the_sweep_passed(tmp_path: Path) -> None:
    st = Store(tmp_path)
    st.create_run(_manifest([PASSED]))
    st.append(RUN, [_rec(PASSED, 0), _rec(PASSED, 1)])
    for frame in (
        st.read(RUN),
        st.read(RUN, meta=False),
        st.read(RUN, keys=[(config_hash(PASSED), 1)]),
        st.read(RUN, trace="envelope"),
    ):
        assert len(frame) >= 1
        for config in frame["config"]:
            assert config == PASSED
            assert kinds(config) == kinds(PASSED)
    first, second = st.read(RUN)["config"]
    assert first is not second and first["nested"] is not second["nested"]


def test_what_is_written_and_the_cell_key_do_not_change(tmp_path: Path) -> None:
    st = Store(tmp_path)
    st.create_run(_manifest([PASSED]))
    st.append(RUN, [_rec(PASSED, 0)])
    assert _stored_text(tmp_path) == [
        '{"nested":{"k":[1.0,2.5]},"on":true,"rate":0.5,"turns":3.0,"whole_float":2.0}'
    ]
    frame = st.read(RUN)
    assert list(frame["config_hash"]) == [config_hash(PASSED)]
    assert config_hash(frame["config"].iloc[0]) == config_hash(PASSED)
    assert list(frame["config"].iloc[0]) == sorted(PASSED)


def test_a_row_whose_condition_the_manifest_does_not_list_reads_as_stored(tmp_path: Path) -> None:
    """A row another writer appended, in a run with no list or with a list that lacks its
    condition, reads back as the column holds it."""
    cases = (None, [OTHER], "not a list", [{"turns": float("nan")}, 7])
    for n, configs in enumerate(cases):
        root = tmp_path / f"store-{n}"
        st = Store(root)
        st.create_run(_manifest(configs))  # type: ignore[arg-type]
        st.append(RUN, [_rec(PASSED, 0)])
        config = st.read(RUN)["config"].iloc[0]
        assert config == PASSED
        assert kinds(config)["turns"] == "float"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A folder with a spec whose one condition has a whole number and a rollout that records
    the type it was passed."""
    (tmp_path / "typed_agent_83.py").write_text(
        "from poisson_prove import Episode\n\n\n"
        "def rollout(cfg, seed):\n"
        "    return Episode(outcome=type(cfg['turns']).__name__, t=1, horizon=10)\n",
        encoding="utf-8",
    )
    (tmp_path / "prove.toml").write_text(
        'target = "typed_agent_83:rollout"\ntarget_id = "agent"\nt_unit = "steps"\n'
        'replicates = 2\n\n[axes.turns]\ntype = "categorical"\nvalues = [3]\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)
    sys.modules.pop("typed_agent_83", None)
    yield tmp_path
    sys.modules.pop("typed_agent_83", None)


def _run(*words: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(words))
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue()


def test_inspect_gives_a_swept_whole_number_back_as_the_sweep_passed_it(project: Path) -> None:
    code, _ = _run("sweep", "--yes", "--max-mde", "1", "--salt", "0123456789abcdef", "--json")
    assert code == 0
    run = next(p.name for p in (project / "prove-runs").iterdir() if (p / "manifest.json").is_file())
    row = Store(project / "prove-runs").read(run).iloc[0]
    assert row["outcome"] == "int"
    assert row["config"] == {"turns": 3} and type(row["config"]["turns"]) is int

    code, text = _run("inspect", "latest", "--event", "int", "--limit", "1", "--json")
    assert code == 0
    reproduce = json.loads(text)["reproduce"]
    assert type(reproduce["config"]["turns"]) is int
    assert '"turns": 3\n' in text

    code, text = _run("inspect", "latest", "--event", "int", "--limit", "1")
    assert code == 0
    assert 'rollout({"turns": 3}, seed=' in text
    assert '--config "{\\"turns\\":3}"' in text
    assert "3.0" not in text
