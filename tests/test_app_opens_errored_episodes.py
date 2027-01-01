"""A run whose every episode errored has no outcome: from its screen in the terminal app, ``enter``
on a condition opened the episodes of an outcome called ``None``, a list with nothing in it. It opens
the episodes that errored, each with its error; so does a condition whose every episode errored in a
run where the others did not. The code that runs the first of them again stands under the list, whatever
the errors were."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pf6_support import Grid, Session, cli, drive
from poisson_prove import core
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash

AGENT = "app_errored_agent"
SPEC = f"""target_id = "agent"
target = "{AGENT}:rollout"
t_unit = "steps"
replicates = 3

[axes.cell]
type = "categorical"
values = ["a", "b"]

[declare]
failures = ["wrong"]
successes = ["right"]
"""
SOURCE = """from poisson_prove import Episode


def rollout(cfg, seed):
    if cfg["cell"] in {broken}:
        raise [ValueError, KeyError][seed % 2](f"no reply from {{cfg['cell']}}")
    return Episode(outcome="right", t=1, horizon=1)
"""


@pytest.fixture(params=["ab", "b"])
def broken(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[tuple[Path, str]]:
    """A folder whose one run errored in the conditions named."""
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    (tmp_path / f"{AGENT}.py").write_text(SOURCE.format(broken=tuple(request.param)), encoding="utf-8")
    sys.modules.pop(AGENT, None)
    cli("sweep", "--yes", "--max-mde", "1", cwd=tmp_path)
    yield tmp_path, request.param
    sys.modules.pop(AGENT, None)


def test_a_condition_whose_every_episode_errored_opens_them(broken: tuple[Path, str]) -> None:
    folder, cells = broken
    seen: dict[str, Grid] = {}

    async def scenario(s: Session) -> None:
        await s.wait_title("home")
        await s.press("r")
        await s.wait_title("runs")
        await s.press("enter")
        await s.wait_title("run")
        await s.focus_row(lambda row: re.match(r"^›\s*b\b", row) is not None)
        await s.press("enter")
        seen["episodes"] = await s.wait_title("episodes")
        await s.press("e")
        seen["next"] = await s.settle()
        await s.press("q")

    rc, _ = drive(scenario, cwd=folder, size=(120, 40))
    assert rc == 0
    text = seen["episodes"].text()
    assert "3 of 3 episodes that errored in run" in text, text
    assert re.search(r"event\s+none: they errored", text), text
    assert len(re.findall(r"^\W*\d\s+\d+\s+none\s+none\s+error: Traceback", text, re.M)) == 3, text
    assert re.search(rf"from {AGENT} import rollout", text), text
    # ``e`` goes on to the outcomes the condition has, and says so where it has none.
    if cells == "ab":
        assert "no other event in this condition" in seen["next"].text()
    else:
        assert re.search(r"event\s+right", seen["next"].text()), seen["next"].text()


def test_the_core_lists_the_errored_episodes_of_a_run(broken: tuple[Path, str]) -> None:
    folder, cells = broken
    (run,) = Store(folder / "prove-runs").runs()
    page = core.episodes(folder / "prove-runs", run, event=None).to_json()
    assert page["event"] is None and page["total"] == 3 * len(cells)
    assert {e["config"]["cell"] for e in page["episodes"]} == set(cells)
    assert all(e["outcome"] is None and e["error"] for e in page["episodes"])


SLOW = """import time

from poisson_prove import Episode


def rollout(cfg, seed):
    if cfg["cell"] == "b":
        time.sleep(5)
    return Episode(outcome="timeout", t=1, horizon=1)
"""


def _stopped_at_the_limit(folder: Path) -> None:
    """Condition ``b`` is stopped at --episode-timeout, and ``a`` ends in an outcome called timeout."""
    (folder / "prove.toml").write_text(SPEC.replace('["wrong"]', '["wrong", "timeout"]'), encoding="utf-8")
    (folder / f"{AGENT}.py").write_text(SLOW, encoding="utf-8")
    sys.modules.pop(AGENT, None)
    cli("sweep", "--yes", "--max-mde", "1", "--episode-timeout", "0.3", cwd=folder)


def _stored_with_no_error(folder: Path) -> None:
    """Condition ``b`` holds episodes with no outcome and no error, as another program can write."""
    (folder / f"{AGENT}.py").write_text(SOURCE.format(broken=()), encoding="utf-8")
    store = Store(folder / "prove-runs")
    store.create_run(RunManifest(
        run_id="kept", target_id="agent", run_salt="s", t_unit="steps", axis_types={"cell": "categorical"}, backend="local",
        environment={"import_path": f"{AGENT}:rollout"},
    ))
    store.append("kept", [
        EpisodeRecord(
            run_id="kept", config_hash=config_hash({"cell": cell}), config={"cell": cell}, seed=i, replicate_index=i,
            outcome=outcome, t=t, horizon=t, meta={}, confidence=None, error=None if outcome else "x", wall_time=0.1,
            backend_meta={},
        )
        for cell, outcome, t in (("a", "right", 1.0), ("b", None, None)) for i in range(3)
    ])
    (part,) = (folder / "prove-runs" / "kept" / "episodes").glob("*.parquet")
    table = pq.read_table(part)
    at = table.schema.get_field_index("error")
    pq.write_table(table.set_column(at, table.schema.field(at), pa.nulls(table.num_rows, table.schema.field(at).type)), part)
    store.mark_complete("kept")


@pytest.mark.parametrize("made", [_stopped_at_the_limit, _stored_with_no_error])
def test_the_code_that_runs_one_again_is_there_whatever_the_error(made: Callable[[Path], None], tmp_path: Path) -> None:
    made(tmp_path)
    seen: dict[str, Grid] = {}

    async def scenario(s: Session) -> None:
        await s.wait_title("home")
        await s.press("r")
        await s.wait_title("runs")
        await s.press("enter")
        await s.wait_title("run")
        await s.focus_row(lambda row: re.match(r"^›\s*b\b", row) is not None)
        await s.press("enter")
        seen["episodes"] = await s.wait_title("episodes")
        await s.press("q")

    try:
        rc, _ = drive(scenario, cwd=tmp_path, size=(120, 40))
    finally:
        sys.modules.pop(AGENT, None)
    text = seen["episodes"].text()
    assert rc == 0 and "3 of 3 episodes that errored in run" in text, text
    assert re.search(rf"from {AGENT} import rollout", text) and re.search(r"cell\W+b\b", text), text
