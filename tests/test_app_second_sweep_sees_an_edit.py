"""The terminal app runs its sweeps inside its own process: sweep, edit the agent's code, sweep
again in one app session, and the second sweep runs the edited code."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from pf6_support import MOCK, Grid, Session, cli, drive, squash

from poisson_prove.store import Store

AGENT = "app65_agent"
WORDS = "app65_words"

AGENT_SOURCE = f"""\
import dataclasses

from poisson_prove.examples import mock_agent

import {WORDS}


def rollout(cfg, seed):
    episode = mock_agent.rollout(cfg, seed)
    return dataclasses.replace(episode, meta={{**episode.meta, "mark": {WORDS}.MARK}})
"""


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Path]:
    assert cli("init", "--example", cwd=tmp_path).code == 0
    spec = tmp_path / "prove.toml"
    text = spec.read_text(encoding="utf-8")
    assert text.count(f'target = "{MOCK}:rollout"') == 1, text
    spec.write_text(text.replace(f'target = "{MOCK}:rollout"', f'target = "{AGENT}:rollout"'), encoding="utf-8")
    (tmp_path / f"{AGENT}.py").write_text(AGENT_SOURCE, encoding="utf-8")
    (tmp_path / f"{WORDS}.py").write_text('MARK = "before"\n', encoding="utf-8")
    for name in (AGENT, WORDS):
        sys.modules.pop(name, None)
    yield tmp_path
    for name in (AGENT, WORDS):
        sys.modules.pop(name, None)


def _first_block(g: Grid) -> str:
    out = []
    for row in g.body:
        if not row.strip():
            break
        out.append(row)
    return squash(" ".join(out))


def test_the_apps_second_sweep_runs_the_code_edited_after_its_first(folder: Path) -> None:
    async def sweep(s: Session) -> None:
        await s.press("s")
        await s.wait_title("sweep")
        await s.wait_text("[y/N]")
        await s.press("y")
        await s.wait(lambda g: _first_block(g).startswith("done "), timeout=180, what="the result")

    async def scenario(s: Session) -> None:
        await s.wait_title("home")
        await sweep(s)
        await s.press("escape")
        await s.wait_title("home")
        path = folder / f"{WORDS}.py"
        path.write_text('MARK = "after"\n', encoding="utf-8")
        later = time.time_ns() + 2_000_000_000
        os.utime(path, ns=(later, later))
        await sweep(s)
        await s.press("q")
        if s.app.is_running:
            await s.press("q")

    rc, _ = drive(scenario, cwd=folder, size=(120, 40))
    assert rc == 0
    store = Store(folder / "prove-runs")
    runs = sorted(store.runs(), key=lambda run: store.manifest(run).created_at)
    assert len(runs) == 2
    marks = [sorted({meta["mark"] for meta in store.read(run, trace="none")["meta"]}) for run in runs]
    assert marks == [["before"], ["after"]]
