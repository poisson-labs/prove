"""A sweep in the terminal app that fails unexpectedly, or whose target calls ``sys.exit``, ends as
the command line's does, and the app stays open.

The app runs a sweep inside its own process, so a target that ends its process would end the app.
A rollout that calls ``sys.exit`` ends its sweep: the screen gives the verdict, how many rollouts
were kept, the command that resumes the run, and the error. A target that calls it while it is
imported is refused at the plan. The same in a cloud sweep is in
``test_rb_where_built_cluster.py``, with the tests that start the fake coordinator.
"""

from __future__ import annotations

import re
import shlex
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pf6_support import Grid, Session, cli, drive, says
from poisson_prove import core
from poisson_prove.store import Store
from shell_support import as_read

AGENT = "app_ends_badly_agent"
#: The rollout that calls ``sys.exit``: every one before it is kept.
ENDS_AT = 100
#: The rollouts the store holds when the second write to it fails: one batch.
ONE_BATCH = 64
SOURCE = f"""\
import sys
from pathlib import Path

from poisson_prove import Episode

CALLS = []
MENDED = Path(__file__).with_name("mended").exists()
if Path(__file__).with_name("exits-when-imported").exists():
    sys.exit(7)


def rollout(cfg, seed):
    CALLS.append(seed)
    if len(CALLS) == {ENDS_AT} and not MENDED:
        sys.exit(7)
    return Episode(outcome="ok" if seed % 3 else "bad", t=1.0, horizon=1.0)


def steady(cfg, seed):
    return Episode(outcome="ok" if seed % 3 else "bad", t=1.0, horizon=1.0)
"""
SPEC = f"""\
target_id = "agent"
t_unit = "steps"
replicates = 200
target = "{AGENT}:rollout"

[axes.cell]
type = "categorical"
values = ["a", "b"]
"""


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Path]:
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    (tmp_path / f"{AGENT}.py").write_text(SOURCE, encoding="utf-8")
    sys.modules.pop(AGENT, None)
    yield tmp_path
    sys.modules.pop(AGENT, None)


def _over(g: Grid) -> bool:
    return says(g.text(), "error:") or any(row.strip().startswith("done ") for row in g.rows)


async def _swept(s: Session) -> Grid:
    """The sweep's screen once it is over, and proof that the app goes on: it answers ``esc``."""
    await s.wait_title("home")
    await s.press("s")
    await s.wait_text("[y/N]")
    await s.press("y")
    end = await s.wait(_over, 120, "the end of the sweep")
    assert s.app.is_running and not s.app.sweeping, end.text()
    await s.press("escape")
    await s.wait_title("home")
    await s.press("q")
    return end


def _next(end: Grid) -> str:
    rows = [
        re.sub(r"^\s*next\s+", "", row).rstrip()
        for row in end.rows
        if re.match(r"\s*next\s+poisson-prove", row)
    ]
    (command,) = rows
    return command


def _swept_by_command(folder: Path) -> Any:
    """The same sweep by the command line, in a store of its own."""
    sys.modules.pop(AGENT, None)
    done = cli("sweep", "--yes", "--store", "by-command", cwd=folder)
    sys.modules.pop(AGENT, None)
    return done


@pytest.mark.parametrize("ends", ["sys.exit", "an-unexpected-failure"])
def test_the_app_says_what_was_kept_and_how_to_resume_as_the_command_does(
    folder: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    monkeypatch.setenv("HOME", str(folder / "home"))
    if ends == "an-unexpected-failure":
        text = (folder / "prove.toml").read_text(encoding="utf-8")
        (folder / "prove.toml").write_text(text.replace(":rollout", ":steady"), encoding="utf-8")
        real, batches = Store.append, {"n": 0}

        def append(self: Store, *a: Any, **k: Any) -> int:
            batches["n"] += 1
            if batches["n"] % 2 == 0:  # the second batch of each of the two sweeps below
                raise RuntimeError("nobody expected this")
            return real(self, *a, **k)

        monkeypatch.setattr(Store, "append", append)
    rc, end = drive(_swept, cwd=folder, size=(200, 44))
    assert rc == 0, end.text()
    text = " ".join(end.text().split())
    kept = f"{ENDS_AT - 1 if ends == 'sys.exit' else ONE_BATCH} of 400 rollouts kept"
    assert re.search(rf'failed {kept} in run "agent [^"]+" \(partial\)', text), end.text()
    printed = _swept_by_command(folder)
    assert printed.code == 3 and kept in printed.out, printed
    assert f"  next: {_next(end)} --store by-command" in printed.lines(), (end.text(), printed)
    # The error line names the log and ends with the run's id, as the command's does.
    (said,) = printed.errors()
    shape = re.compile(
        re.escape(re.sub(r'\(run "[^"]+"\)$', "", said).rstrip()) + r' \(run "[\w-]+"\)'
    )
    assert shape.search(text), (said, end.text())
    # The line resumes the run it says was kept.
    monkeypatch.undo()
    (folder / "mended").write_text("", encoding="utf-8")
    sys.modules.pop(AGENT, None)
    resumed = cli(*as_read(_next(end))[1:], "--yes", cwd=folder)
    assert resumed.code == 0, resumed
    (run,) = [r.to_json() for r in core.runs(core.open_store(folder / "prove-runs"))]
    assert run["status"] == "complete" and run["rows"] == 400, run


def test_a_target_that_calls_sys_exit_when_imported_is_refused_at_the_plan(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(folder / "home"))
    (folder / "exits-when-imported").write_text("", encoding="utf-8")

    async def scenario(s: Session) -> Grid:
        await s.wait_title("home")
        await s.press("s")
        end = await s.wait(_over, 60, "the refusal")
        await s.press("escape")
        await s.wait_title("home")
        await s.press("q")
        return end

    rc, end = drive(scenario, cwd=folder, size=(200, 44))
    printed = _swept_by_command(folder)
    assert rc == 0 and printed.code == 3, (end.text(), printed)
    (said,) = printed.errors()
    assert says(end.text(), said) and not says(end.text(), "[y/N]"), (said, end.text())
    assert not (folder / "prove-runs").exists()


def test_the_commands_the_app_gives_act_on_the_store_it_was_opened_on(folder: Path) -> None:
    (folder / "mended").write_text("", encoding="utf-8")

    async def scenario(s: Session) -> list[str]:
        await s.wait_title("home")
        home = s.grid().text()
        await s.press("s")
        await s.wait_text("[y/N]")
        await s.press("y")
        end = await s.wait(_over, 120, "the end of the sweep")
        await s.press("q")
        return [home, end.text()]

    first = cli("sweep", "--yes", "--store", "s", cwd=folder)
    assert first.code == 0, first
    sys.modules.pop(AGENT, None)
    rc, screens = drive(scenario, cwd=folder, store="s", size=(200, 44))
    assert rc == 0
    for text in screens:
        commands = [
            row.split("next", 1)[1].strip()
            for row in text.splitlines()
            if re.match(r"\s*next\s+poisson-prove", row)
        ]
        assert commands and all(shlex.split(c)[-2:] == ["--store", "s"] for c in commands), text
