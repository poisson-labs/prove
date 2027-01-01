"""A sweep runs the agent's files as they are on disk, whatever their size and time.

Python keeps a compiled copy of each module it imports, in ``__pycache__``, and tells an old copy
from a new one by the size of the source and the whole second it was modified in. An edit that keeps
both, such as one word for another of its length in the second the last sweep ended, would run the
agent as it was before, and a comparison would then compare the agent with itself. So what a sweep
imports of the person's own is compiled from its source each time, and no copy of it is left behind.
Installed packages keep Python's copies.

The tests edit a file so that its size and its second stay, in one process and across two commands.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import py_compile
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from poisson_prove.cli import main
from poisson_prove.store import Store

AGENT = "ondisk_agent"
WORDS = "ondisk_words"
LAZY = "ondisk_lazy"
OUTSIDE = "ondisk_outside"
INSTALLED = "ondisk_installed"
MINE = (AGENT, WORDS, LAZY, OUTSIDE, INSTALLED)

#: The agent answers with one word from each file it is made of.
SOURCES = {
    AGENT: f"""\
from poisson_prove import Episode

import {INSTALLED}
import {OUTSIDE}
import {WORDS}

WORD = "old"


def rollout(cfg, seed):
    import {LAZY}

    words = (WORD, {WORDS}.WORD, {LAZY}.WORD, {OUTSIDE}.WORD)
    return Episode(outcome="-".join(words), t=1, horizon=10)
""",
    WORDS: 'WORD = "old"\n',
    LAZY: 'WORD = "old"\n',
    OUTSIDE: 'WORD = "old"\n',
    INSTALLED: "X = 1\n",
}
SPEC = f"""\
target = "{AGENT}:rollout"
target_id = "agent"
t_unit = "steps"
replicates = 2

[axes.turns]
type = "categorical"
values = [3]
"""
SECOND = 1_781_000_000


class Project:
    """An agent's folder, a folder beside it that is on the import path, and one of installed
    packages."""

    def __init__(self, root: Path) -> None:
        self.folder = root / "project"
        self.beside = root / "beside"
        self.installed = root / "env" / "lib" / "site-packages"
        for folder in (self.folder, self.beside, self.installed):
            folder.mkdir(parents=True)
        for name, text in SOURCES.items():
            self.path(name).write_text(text, encoding="utf-8")
            self.set_time(name, 0.1)
        (self.folder / "prove.toml").write_text(SPEC, encoding="utf-8")

    def path(self, name: str) -> Path:
        folder = {OUTSIDE: self.beside, INSTALLED: self.installed}.get(name, self.folder)
        return folder / f"{name}.py"

    def set_time(self, name: str, after: float) -> None:
        at = int((SECOND + after) * 1e9)
        os.utime(self.path(name), ns=(at, at))

    def edit(
        self, name: str, old: str = '"old"', new: str = '"new"', *, after: float = 0.8
    ) -> None:
        """One word for another of its length, in the second the file was written in."""
        path = self.path(name)
        size = path.stat().st_size
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        self.set_time(name, after)
        assert path.stat().st_size == size and new in path.read_text(encoding="utf-8")

    def here(self, *more: str) -> str:
        """A sweep in this process; the one outcome of its run."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.folder):
            code = main(
                ["sweep", "--yes", "--max-mde", "1", "--json", *more],
                stdout=out,
                stderr=err,
                stdin=io.StringIO(),
            )
        assert code == 0, (out.getvalue(), err.getvalue())
        return self.outcome(out.getvalue())

    def command(self, *words: str) -> subprocess.CompletedProcess[str]:
        """A command in a process of its own, started as a person starts it."""
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(self.beside), str(self.installed)])}
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        return subprocess.run(
            [sys.executable, "-m", "poisson_prove", *words],
            cwd=self.folder,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def by_command(self, *more: str) -> str:
        done = self.command("sweep", "--yes", "--max-mde", "1", "--json", *more)
        assert done.returncode == 0, (done.stdout, done.stderr)
        return self.outcome(done.stdout)

    def outcome(self, document: str) -> str:
        rows = Store(self.folder / "prove-runs").read(json.loads(document)["run_id"], meta=False)
        (outcome,) = set(rows["outcome"])
        return str(outcome)

    def copies(self) -> list[str]:
        """The modules a compiled copy was left of."""
        roots = (self.folder, self.beside, self.installed)
        return sorted(p.name.split(".")[0] for root in roots for p in root.rglob("*.pyc"))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Project]:
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)
    # As a person runs Python: with its compiled copies written.
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "meta_path", list(sys.meta_path))
    made = Project(tmp_path)
    monkeypatch.syspath_prepend(str(made.beside))
    monkeypatch.syspath_prepend(str(made.installed))
    for name in MINE:
        sys.modules.pop(name, None)
    yield made
    for name in MINE:
        sys.modules.pop(name, None)


#: Each file of the agent's own, and the outcome once that file alone is edited.
EDITS = {AGENT: "new-old-old-old", WORDS: "old-new-old-old", LAZY: "old-old-new-old"}


@pytest.mark.parametrize("edited", EDITS)
def test_a_paired_sweep_in_the_same_process_runs_the_edit(project: Project, edited: str) -> None:
    assert project.here("--name", "old") == "old-old-old-old"
    project.edit(edited)
    assert project.here("--pair-with", "old") == EDITS[edited]


@pytest.mark.parametrize("edited", [*EDITS, OUTSIDE])
def test_a_paired_sweep_by_a_second_command_runs_the_edit(project: Project, edited: str) -> None:
    """A module beside the agent's folder, on the import path, is the person's own too."""
    assert project.by_command("--name", "old") == "old-old-old-old"
    project.edit(edited)
    expected = {**EDITS, OUTSIDE: "old-old-old-new"}[edited]
    assert project.by_command("--pair-with", "old") == expected


@pytest.mark.parametrize("edited", EDITS)
def test_an_older_file_put_in_the_place_of_one_is_what_runs(project: Project, edited: str) -> None:
    """A file copied back with its own time is older than the last sweep, and is an edit."""
    project.here("--name", "old")
    project.edit(edited, after=-3600)
    assert project.here("--pair-with", "old") == EDITS[edited]


def test_a_copy_python_left_before_the_edit_is_not_run(project: Project) -> None:
    """The copy may be another program's: a test run, or an earlier release of Prove."""
    for name in (AGENT, WORDS, LAZY):
        py_compile.compile(str(project.path(name)))
        project.edit(name)
    assert project.by_command() == "new-new-new-old"
    assert project.here() == "new-new-new-old"


def test_a_dry_run_reads_the_edited_file(project: Project) -> None:
    py_compile.compile(str(project.path(AGENT)))
    project.edit(AGENT, "(cfg, seed)", "(cfg, *, s)")
    done = project.command("sweep", "--dry-run", "--max-mde", "1")
    assert done.returncode == 1, done.stdout
    assert "the target takes (cfg, *, s)" in done.stderr


def test_one_try_calls_the_edited_file(project: Project) -> None:
    for name in (AGENT, WORDS, LAZY):
        py_compile.compile(str(project.path(name)))
        project.edit(name)
    done = project.command("sweep", "--try", "--max-mde", "1", "--yes")
    assert "new-new-new-old" in done.stdout, (done.stdout, done.stderr)


def test_only_an_installed_package_leaves_a_compiled_copy(project: Project) -> None:
    project.by_command()
    assert project.copies() == [INSTALLED]


def test_an_installed_packages_copy_is_used(project: Project) -> None:
    """A large package would otherwise be compiled again by every sweep."""
    project.by_command()
    (copy,) = project.installed.rglob("*.pyc")
    before = copy.stat().st_mtime_ns
    project.path(AGENT).write_text(
        SOURCES[AGENT].replace('WORD = "old"', f"WORD = str({INSTALLED}.X)"), encoding="utf-8"
    )
    project.edit(INSTALLED, "X = 1", "X = 2")
    assert project.by_command() == "1-old-old-old"
    assert copy.stat().st_mtime_ns == before


def test_an_import_asks_python_for_no_path_once_the_finder_is_in_place(tmp_path: Path) -> None:
    """``sysconfig`` imports a module as it first works out its paths, and from Python 3.13 a finder
    that asks it for them during that import ends the sweep. So they are known by then: here the
    first import of a fresh process is of the person's own module, and ``sysconfig`` answers
    nothing from the moment the finder is in place."""
    (tmp_path / "mine_alone.py").write_text("X = 1\n", encoding="utf-8")
    code = (
        "import sys, sysconfig\n"
        "from poisson_prove import _fresh\n"
        "_fresh.run_from_source()\n"
        "def asked(*a, **k):\n"
        "    raise AssertionError('sysconfig was asked for a path during an import')\n"
        "sysconfig.get_path = sysconfig.get_paths = sysconfig.get_config_vars = asked\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import mine_alone\n"
        "print(type(mine_alone.__loader__).__name__)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=60
    )
    assert (done.returncode, done.stdout) == (0, "_FromSource\n"), done.stderr
