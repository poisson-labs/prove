"""A run whose every episode errored has no outcome: from its screen in the terminal app, ``enter``
on a condition opened the episodes of an outcome called ``None``, a list with nothing in it. It opens
the episodes that errored, each with its error; so does a condition whose every episode errored in a
run where the others did not."""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from pf6_support import Grid, Session, cli, drive
from poisson_prove import core
from poisson_prove.store import Store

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
