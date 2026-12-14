"""A span attribute under the prefix the earlier private builds used (``proofload.``) is stored the
way the same key under ``poisson_prove.`` is, on every span and not only on an imported one.

``from_otel`` renames such a key before it splits the trace, so an imported span was already right.
A span made in the process (``record()``, or a trace a rollout hands back) keeps its ``attrs`` as
given, and the store's split read the key as written: ``proofload.logprobs`` stayed in the envelope
where ``poisson_prove.logprobs`` goes to the observation column. The split now reads the key by its
current spelling, and keeps it under the name it was given.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from poisson_prove.episode import Episode
from poisson_prove.store import EpisodeRecord, RunManifest, Store
from poisson_prove.trace import OBSERVATION_ROUTING_BYTES, Span, Trace, assemble, split, truncate_observations

LOGPROBS = [[-0.1, -2.3], [-0.5]]


def recorded(attrs: dict[str, Any]) -> Trace:
    span = Span(span_id="0000000000000001", parent_id=None, kind="llm", name="call", start_ns=1, end_ns=2,
                input=None, output=None, attrs=attrs)
    return Trace(spans=(span,), source="record")


def renamed(value: Any, old: str, new: str) -> Any:
    """``value`` with every mapping key ``old`` spelled ``new``."""
    if isinstance(value, dict):
        return {(new if key == old else key): renamed(item, old, new) for key, item in value.items()}
    if isinstance(value, list):
        return [renamed(item, old, new) for item in value]
    return value


def stored_row(tmp_path: Path, trace: Trace) -> dict[str, Any]:
    store = Store(tmp_path / "runs")
    manifest = RunManifest(run_id="r1", target_id="t@1", t_unit="steps", run_salt="s", axis_types={"x": "continuous"},
                           backend="local", environment={})
    store.create_run(manifest)
    episode = Episode(outcome="ok", t=1.0, horizon=2.0, meta={"trace": trace.to_dict()})
    store.append("r1", [EpisodeRecord.from_episode(episode, run_id="r1", config={"x": 0.0}, seed=1, replicate_index=0,
                                                   wall_time=0.1, backend_meta={})])
    (part,) = sorted((tmp_path / "runs" / "r1").rglob("*.parquet"))
    row = pq.read_table(part).to_pylist()[0]
    return {"trace": json.loads(row["trace"]), "trace_obs": None if row["trace_obs"] is None else json.loads(row["trace_obs"])}


def test_split_routes_the_old_logprobs_key_out_as_it_routes_the_new_one() -> None:
    new_env, new_obs = split(recorded({"poisson_prove.logprobs": LOGPROBS, "attempts": 1}))
    old_env, old_obs = split(recorded({"proofload.logprobs": LOGPROBS, "attempts": 1}))
    assert old_env == new_env and old_env["spans"][0]["attrs"] == {"attempts": 1}, old_env["spans"][0]["attrs"]
    assert old_obs == {"0000000000000001": {"attrs": {"proofload.logprobs": LOGPROBS}}}, old_obs
    assert renamed(old_obs, "proofload.logprobs", "poisson_prove.logprobs") == new_obs


def test_a_stored_span_with_the_old_logprobs_key_has_it_in_the_observation_column(tmp_path: Path) -> None:
    new = stored_row(tmp_path / "new", recorded({"poisson_prove.logprobs": LOGPROBS, "attempts": 1}))
    old = stored_row(tmp_path / "old", recorded({"proofload.logprobs": LOGPROBS, "attempts": 1}))
    assert old["trace"] == new["trace"], old["trace"]["spans"][0]["attrs"]
    assert old["trace_obs"] is not None and renamed(old["trace_obs"], "proofload.logprobs", "poisson_prove.logprobs") == new["trace_obs"]


def test_the_old_spelling_of_a_routing_stamp_stays_whatever_its_size() -> None:
    big = "r" * (OBSERVATION_ROUTING_BYTES + 1)
    for key in ("poisson_prove.run_id", "proofload.run_id", "poisson_prove.episode", "proofload.episode"):
        trace = recorded({key: big})
        envelope, bodies = split(trace)
        assert envelope["spans"][0]["attrs"] == {key: big} and bodies == {}, key
        assert truncate_observations(trace, limit=64) is trace, key


def test_split_then_assemble_gives_back_a_trace_with_the_old_keys_unchanged() -> None:
    trace = recorded({"proofload.logprobs": LOGPROBS, "proofload.run_id": "r", "proofload.fault": "x", "attempts": 1})
    assert assemble(*split(trace)).to_dict() == trace.to_dict()
