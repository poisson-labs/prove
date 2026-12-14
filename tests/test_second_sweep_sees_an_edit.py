"""A second sweep in one process runs the agent's code as it is on disk.

A sweep imports the rollout's module with the spec's folder first on the import path, and
Python keeps what it imported. When a module loaded from the spec's folder has changed on disk
since Prove last saw it, the next sweep forgets every module loaded from that folder and
imports again, so the terminal app, ``core.plan`` and a command run twice in one process run
the edited code. With no edit nothing is forgotten: module state lives on between sweeps.
Modules from outside the spec's folder are never forgotten.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import core
from poisson_prove.cli import main
from poisson_prove.store import Store

AGENT = "edit65_agent"
WORDS = "edit65_words"
LAZY = "edit65_lazy"
OUTSIDE = "edit65_outside"
OWN = (AGENT, WORDS, LAZY, OUTSIDE)

AGENT_SOURCE = f"""\
from poisson_prove import Episode

import {OUTSIDE}
import {WORDS}

CALLS = []


def rollout(cfg, seed):
    import {LAZY}

    CALLS.append(seed)
    {LAZY}.CALLS.append(seed)
    return Episode(outcome={WORDS}.OUTCOME + {LAZY}.SUFFIX + SUFFIX, t=1, horizon=10)


SUFFIX = ""
"""

SPEC = f"""\
target = "{AGENT}:rollout"
target_id = "agent"
t_unit = "steps"
replicates = 2

[axes.turns]
type = "categorical"
values = [3]
"""


class Project:
    def __init__(self, folder: Path, elsewhere: Path) -> None:
        self.folder = folder
        self.elsewhere = elsewhere
        self.store = folder / "prove-runs"

    def write(self, name: str, text: str) -> None:
        """Write a module of the spec's folder, with a modification time later than any
        reading of it so far."""
        path = self.folder / f"{name}.py"
        path.write_text(text, encoding="utf-8")
        later = time.time_ns() + 2_000_000_000
        os.utime(path, ns=(later, later))

    def sweep(self, *more: str) -> str:
        """One sweep through the command's entry point, in this process; the run's id."""
        out, err = io.StringIO(), io.StringIO()
        words = ["sweep", "--yes", "--max-mde", "1", "--json", *more]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(words)
            except SystemExit as exc:
                code = int(exc.code or 0)
        assert code == 0, (out.getvalue(), err.getvalue())
        return str(json.loads(out.getvalue())["run_id"])

    def outcomes(self, run: str) -> list[str]:
        return sorted(set(Store(self.store).read(run, meta=False)["outcome"]))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Project]:
    folder = tmp_path / "project"
    elsewhere = tmp_path / "elsewhere"
    folder.mkdir()
    elsewhere.mkdir()
    (folder / f"{AGENT}.py").write_text(AGENT_SOURCE, encoding="utf-8")
    (folder / f"{WORDS}.py").write_text('OUTCOME = "resolved"\n', encoding="utf-8")
    (folder / f"{LAZY}.py").write_text('SUFFIX = ""\nCALLS = []\n', encoding="utf-8")
    (folder / "prove.toml").write_text(SPEC, encoding="utf-8")
    (elsewhere / f"{OUTSIDE}.py").write_text("STATE = []\n", encoding="utf-8")
    monkeypatch.chdir(folder)
    monkeypatch.syspath_prepend(str(elsewhere))
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)
    for name in OWN:
        sys.modules.pop(name, None)
    yield Project(folder, elsewhere)
    for name in OWN:
        sys.modules.pop(name, None)


def test_a_second_sweep_runs_an_edited_module_the_rollout_imports(project: Project) -> None:
    first = project.sweep("--salt", "0123456789abcdef")
    assert project.outcomes(first) == ["resolved"]
    project.write(WORDS, 'OUTCOME = "violated"\n')
    second = project.sweep("--pair-with", "latest")
    assert project.outcomes(second) == ["violated"]


def test_a_second_sweep_runs_the_edited_target_and_records_its_digest(project: Project) -> None:
    first = project.sweep("--salt", "0123456789abcdef")
    edited = AGENT_SOURCE.replace('SUFFIX = ""', 'SUFFIX = "-edited"')
    project.write(AGENT, edited)
    second = project.sweep("--pair-with", "latest")
    assert project.outcomes(first) == ["resolved"]
    assert project.outcomes(second) == ["resolved-edited"]
    made = Store(project.store).manifest_extras(second)["produced_by"]["from"]
    digest = hashlib.sha256(edited.encode("utf-8")).hexdigest()
    assert {"name": AGENT, "sha256": digest} in made


def test_a_second_sweep_runs_an_edited_module_first_imported_during_the_first(
    project: Project,
) -> None:
    first = project.sweep("--salt", "0123456789abcdef")
    project.write(LAZY, 'SUFFIX = "-lazy"\nCALLS = []\n')
    second = project.sweep("--pair-with", "latest")
    assert project.outcomes(first) == ["resolved"]
    assert project.outcomes(second) == ["resolved-lazy"]


def test_with_no_edit_the_modules_and_their_state_live_on(project: Project) -> None:
    """A caller that imports its rollout's module and reads what the sweeps left there sees
    both sweeps: nothing is imported again when nothing changed."""
    import importlib

    sys.path.insert(0, str(project.folder))
    try:
        agent = importlib.import_module(AGENT)
    finally:
        sys.path.remove(str(project.folder))
    project.sweep("--salt", "0123456789abcdef")
    lazy = sys.modules[LAZY]
    project.sweep("--pair-with", "latest")
    assert sys.modules[AGENT] is agent
    assert sys.modules[LAZY] is lazy
    assert len(agent.CALLS) == 4
    assert len(lazy.CALLS) == 4
    project.sweep("--pair-with", "latest")
    assert sys.modules[AGENT] is agent and len(agent.CALLS) == 6


def test_an_edit_forgets_the_folders_modules_and_no_module_from_elsewhere(
    project: Project,
) -> None:
    project.sweep("--salt", "0123456789abcdef")
    agent, words, outside = (sys.modules[name] for name in (AGENT, WORDS, OUTSIDE))
    outside.STATE.append("kept")
    project.write(WORDS, 'OUTCOME = "violated"\n')
    project.sweep("--pair-with", "latest")
    assert sys.modules[WORDS] is not words
    # The agent's module did not change, and it holds the old ``words``: it is imported again.
    assert sys.modules[AGENT] is not agent
    assert sys.modules[OUTSIDE] is outside and outside.STATE == ["kept"]
    assert len(sys.modules[AGENT].CALLS) == 2


def test_the_python_api_runs_the_edited_code_as_the_terminal_app_does(project: Project) -> None:
    """``core.plan`` then ``core.start``, twice in one process: the terminal app's own route."""
    store = core.open_store(project.store)
    spec = core.read_spec(project.folder / "prove.toml")
    options: dict[str, Any] = {"max_mde": 1}
    first = core.start(core.plan(spec, store=store, overrides={**options, "salt": "0123456789abcdef"}))
    project.write(WORDS, 'OUTCOME = "violated"\n')
    second = core.start(core.plan(spec, store=store, overrides={**options, "pair_with": "latest"}))
    assert project.outcomes(first.run_id) == ["resolved"]
    assert project.outcomes(second.run_id) == ["violated"]


def test_installed_packages_prove_itself_and_main_are_never_the_folders_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A virtual environment inside the spec's folder, Prove's own modules when the folder holds
    its checkout, and ``__main__`` are not the person's modules: an edit beside them forgets
    none of them."""
    import importlib
    import types

    from poisson_prove import _fresh

    packages = tmp_path / ".venv" / "lib" / "site-packages"
    packages.mkdir(parents=True)
    (packages / "edit65_installed.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / "edit65_mine.py").write_text("X = 1\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(packages))
    monkeypatch.syspath_prepend(str(tmp_path))
    names = ("edit65_installed", "edit65_mine")
    for name in names:
        sys.modules.pop(name, None)
    try:
        installed, mine = (importlib.import_module(name) for name in names)
        inside_prove = types.ModuleType("poisson_prove.edit65_fake")
        inside_prove.__spec__ = importlib.machinery.ModuleSpec(
            "poisson_prove.edit65_fake", None, origin=str(tmp_path / "edit65_fake.py")
        )
        (tmp_path / "edit65_fake.py").write_text("X = 1\n", encoding="utf-8")
        monkeypatch.setitem(sys.modules, "poisson_prove.edit65_fake", inside_prove)
        main_module = sys.modules["__main__"]
        _fresh.remember(tmp_path)
        assert _fresh.forget_edited(tmp_path) == ()
        (tmp_path / "edit65_mine.py").write_text("X = 2\n", encoding="utf-8")
        (packages / "edit65_installed.py").write_text("X = 2\n", encoding="utf-8")
        assert _fresh.forget_edited(tmp_path) == ("edit65_mine",)
        assert "edit65_mine" not in sys.modules
        assert sys.modules["edit65_installed"] is installed
        assert sys.modules["poisson_prove.edit65_fake"] is inside_prove
        assert sys.modules["__main__"] is main_module
        assert mine.X == 1
    finally:
        for name in names:
            sys.modules.pop(name, None)
