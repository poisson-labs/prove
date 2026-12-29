"""Two folders swept by one process: each sweep runs the agent of its own spec's folder.

Python keeps an imported module by its name, and ``agent.py`` is what most folders call theirs. A
script that sweeps two folders, or the terminal app, would run the first folder's agent under the
second one's name, exit 0, and say nothing. So before a sweep imports its target, a module the
spec's folder has itself and that was loaded from another place is forgotten, and the import finds
the folder's own.

What the folder does not have itself is left alone: a module that both folders' agents import from
somewhere else keeps its state, and so do the standard library and installed packages.

The last tests hold the same for an edit: a module in a folder with no ``__init__.py`` is read
again once it has changed, however it is imported.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import queue
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from poisson_prove import core
from poisson_prove.cli import main
from poisson_prove.store import Store

#: Every module these tests load starts with this, and is forgotten after each test.
MINE = "own_folder_"
AGENT = f"{MINE}agent"
WORDS = f"{MINE}words"
SHARED = f"{MINE}shared"
INSTALLED = f"{MINE}installed"
PACKAGE = f"{MINE}package"

SPEC = """\
target = "{target}"
target_id = "agent"
t_unit = "steps"
replicates = 2

[axes.turns]
type = "categorical"
values = [3]
"""

#: An agent that answers with one word of its own.
ANSWERS = """\
from poisson_prove import Episode


def rollout(cfg, seed):
    return Episode(outcome={word!r}, t=1, horizon=10)
"""

#: An agent that answers with what ``{imports}`` brought it.
SAYS = """\
from poisson_prove import Episode

{imports}


def rollout(cfg, seed):
    return Episode(outcome={says}, t=1, horizon=10)
"""


class Folder:
    """A spec's folder: its files, its store and its sweeps, all in this process."""

    def __init__(self, path: Path, target: str, files: dict[str, str]) -> None:
        self.path = path
        for name, text in files.items():
            self.write(name, text)
        (path / "prove.toml").write_text(SPEC.format(target=target), encoding="utf-8")

    def write(self, name: str, text: str) -> None:
        """Write a file, with a modification time later than any reading of it so far."""
        path = self.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        later = time.time_ns() + 2_000_000_000
        os.utime(path, ns=(later, later))

    def by_command(self) -> str:
        """One sweep through the command's entry point, from this folder; the run's id."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.path):
            code = main(["sweep", "--yes", "--max-mde", "1", "--json"], stdout=out, stderr=err, stdin=io.StringIO())
        assert code == 0, (out.getvalue(), err.getvalue())
        return str(json.loads(out.getvalue())["run_id"])

    def by_core(self) -> str:
        """One sweep through ``core``, the terminal app's own route; the run's id."""
        store = core.open_store(self.path / "prove-runs")
        spec = core.read_spec(self.path / "prove.toml")
        return str(core.start(core.plan(spec, store=store, overrides={"max_mde": 1})).run_id)

    def outcomes(self, run: str) -> list[str]:
        return sorted(set(Store(self.path / "prove-runs").read(run, meta=False)["outcome"].astype(str)))

    def swept(self) -> list[str]:
        return self.outcomes(self.by_command())


def forget_mine() -> None:
    for name in [name for name in sys.modules if name.startswith(MINE)]:
        del sys.modules[name]


@pytest.fixture
def make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Folder]]:
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)

    def folder(name: str, files: dict[str, str], target: str = f"{AGENT}:rollout") -> Folder:
        return Folder(tmp_path / name, target, files)

    forget_mine()
    yield folder
    forget_mine()


# ---------- the target ----------


@pytest.mark.parametrize("face", ["by_command", "by_core"])
def test_each_sweep_runs_the_agent_of_its_own_folder(make: Callable[..., Folder], face: str) -> None:
    """Three folders, one ``agent.py`` in each, then the first folder again."""
    folders = {word: make(word, {f"{AGENT}.py": ANSWERS.format(word=word)}) for word in ("ok", "bad", "late")}
    found = {}
    for turn, word in enumerate(("ok", "bad", "late", "ok")):
        folder = folders[word]
        run = getattr(folder, face)()
        found[turn, word] = folder.outcomes(run)
        made = Store(folder.path / "prove-runs").manifest_extras(run)["produced_by"]["from"]
        digest = hashlib.sha256((folder.path / f"{AGENT}.py").read_bytes()).hexdigest()
        assert {"name": AGENT, "sha256": digest} in made, (turn, word, made)
    assert found == {(0, "ok"): ["ok"], (1, "bad"): ["bad"], (2, "late"): ["late"], (3, "ok"): ["ok"]}


@pytest.mark.parametrize("init", [{}, {f"{PACKAGE}/__init__.py": ""}], ids=["no-init", "init"])
def test_a_target_inside_a_package_is_its_own_folders_too(make: Callable[..., Folder], init: dict[str, str]) -> None:
    target = f"{PACKAGE}.agent:rollout"
    one, two = (
        make(word, {**init, f"{PACKAGE}/agent.py": ANSWERS.format(word=word)}, target) for word in ("ok", "bad")
    )
    assert (one.swept(), two.swept(), one.swept()) == (["ok"], ["bad"], ["ok"])


def test_a_name_that_is_a_file_in_one_folder_and_a_package_in_the_next(make: Callable[..., Folder]) -> None:
    """``agent.py`` here, ``agent/`` with no ``__init__.py`` there, and back."""
    file = make("file", {f"{AGENT}.py": ANSWERS.format(word="file")})
    package = make("package", {f"{AGENT}/run.py": ANSWERS.format(word="package")}, f"{AGENT}.run:rollout")
    assert (file.swept(), package.swept(), file.swept()) == (["file"], ["package"], ["file"])


# ---------- what the agent imports ----------


def test_a_helper_both_folders_have_is_each_folders_own(make: Callable[..., Folder]) -> None:
    """The agents have names of their own, and the helper they import has one name in both."""
    one, two = (
        make(
            word,
            {
                f"{MINE}{word}.py": SAYS.format(imports=f"import {WORDS}", says=f"{WORDS}.WORD"),
                f"{WORDS}.py": f"WORD = {word!r}\n",
            },
            f"{MINE}{word}:rollout",
        )
        for word in ("ok", "bad")
    )
    assert (one.swept(), two.swept(), one.swept()) == (["ok"], ["bad"], ["ok"])


def test_a_folder_swept_again_keeps_nothing_that_holds_its_replaced_module(make: Callable[..., Folder]) -> None:
    """Between two sweeps of the first folder another folder's helper took the name, and the first
    folder's own helper was edited. The module that imported it did not change and still holds the
    old one, so it is read again with it."""
    one = make(
        "one",
        {
            f"{MINE}one.py": SAYS.format(imports=f"import {MINE}holds", says=f"{MINE}holds.{WORDS}.WORD"),
            f"{MINE}holds.py": f"import {WORDS}\n",
            f"{WORDS}.py": 'WORD = "ok"\n',
        },
        f"{MINE}one:rollout",
    )
    two = make(
        "two",
        {
            f"{MINE}two.py": SAYS.format(imports=f"import {WORDS}", says=f"{WORDS}.WORD"),
            f"{WORDS}.py": 'WORD = "bad"\n',
        },
        f"{MINE}two:rollout",
    )
    before, between = one.swept(), two.swept()
    one.write(f"{WORDS}.py", 'WORD = "edited"\n')
    assert (before, between, one.swept()) == (["ok"], ["bad"], ["edited"])


# ---------- what is left alone ----------


def test_what_the_folder_does_not_have_itself_keeps_its_state(
    make: Callable[..., Folder], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both agents import a helper from a third place and an installed package. The second folder
    also holds files named like the installed package and like a module of the standard library:
    those two are never imported again, whatever a folder holds."""
    elsewhere, installed = tmp_path / "elsewhere", tmp_path / "venv" / "site-packages"
    for place, name in ((elsewhere, SHARED), (installed, INSTALLED)):
        place.mkdir(parents=True)
        (place / f"{name}.py").write_text("CALLS = []\n", encoding="utf-8")
        monkeypatch.syspath_prepend(str(place))
    agent = f"""\
import queue

from poisson_prove import Episode

import {INSTALLED}
import {SHARED}


def rollout(cfg, seed):
    {SHARED}.CALLS.append({{word!r}})
    {INSTALLED}.CALLS.append({{word!r}})
    return Episode(outcome={{word!r}}, t=1, horizon=10)
"""
    one = make("one", {f"{AGENT}.py": agent.format(word="ok")})
    two = make(
        "two",
        {
            f"{AGENT}.py": agent.format(word="bad"),
            f"{INSTALLED}.py": "raise RuntimeError('the installed package was imported again')\n",
            "queue.py": "raise RuntimeError('the standard library was imported again')\n",
        },
    )
    first = one.swept()
    shared, package = sys.modules[SHARED], sys.modules[INSTALLED]
    assert (first, two.swept()) == (["ok"], ["bad"])
    assert sys.modules[SHARED] is shared and shared.CALLS == ["ok", "ok", "bad", "bad"]
    assert sys.modules[INSTALLED] is package and package.CALLS == ["ok", "ok", "bad", "bad"]
    assert sys.modules["queue"] is queue


def test_a_package_spread_over_two_places_loses_only_the_folders_own_part(
    make: Callable[..., Folder], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A package with no ``__init__.py`` may have a part in each folder and one in a third place,
    which both agents share."""
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / PACKAGE).mkdir(parents=True)
    (elsewhere / PACKAGE / "shared.py").write_text("CALLS = []\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(elsewhere))
    says = SAYS.format(
        imports=f"import {PACKAGE}.shared\nimport {PACKAGE}.words",
        says=f"{PACKAGE}.shared.CALLS.append(seed) or {PACKAGE}.words.WORD",
    )
    one, two = (
        make(word, {f"{AGENT}.py": says, f"{PACKAGE}/words.py": f"WORD = {word!r}\n"}) for word in ("ok", "bad")
    )
    first = one.swept()
    shared = sys.modules[f"{PACKAGE}.shared"]
    assert (first, two.swept()) == (["ok"], ["bad"])
    assert sys.modules[f"{PACKAGE}.shared"] is shared and len(shared.CALLS) == 4


def test_a_folder_of_data_named_like_a_shared_module_is_not_that_module(
    make: Callable[..., Folder], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shared module's own place is off the import path by the second sweep, so a folder of
    that name is all Python would find: it has no module in it, and the shared one is kept."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / f"{SHARED}.py").write_text("CALLS = []\n", encoding="utf-8")
    says = SAYS.format(imports=f"import {SHARED}", says=f"{SHARED}.CALLS.append(seed) or {{word!r}}")
    one = make("one", {f"{AGENT}.py": says.format(word="ok")})
    two = make("two", {f"{AGENT}.py": says.format(word="bad"), f"{SHARED}/cases.csv": "case\n1\n"})
    with monkeypatch.context() as path:
        path.syspath_prepend(str(elsewhere))
        first = one.swept()
    shared = sys.modules[SHARED]
    assert (first, two.swept()) == (["ok"], ["bad"])
    assert sys.modules[SHARED] is shared and len(shared.CALLS) == 4


# ---------- an edit in a folder with no __init__.py ----------


def test_an_edited_module_in_a_folder_with_no_init_is_read_again(make: Callable[..., Folder]) -> None:
    """``from folder import module`` reads the module off the folder before it looks for a file."""
    folder = make(
        "one",
        {
            f"{AGENT}.py": SAYS.format(imports=f"from {PACKAGE} import words", says="words.WORD"),
            f"{PACKAGE}/words.py": 'WORD = "before"\n',
        },
    )
    first = folder.swept()
    folder.write(f"{PACKAGE}/words.py", 'WORD = "after"\n')
    assert (first, folder.swept()) == (["before"], ["after"])


def test_an_edited_module_two_folders_down_is_read_again(make: Callable[..., Folder]) -> None:
    says = SAYS.format(imports=f"from {PACKAGE}.deep import words", says="words.WORD")
    folder = make("one", {f"{AGENT}.py": says, f"{PACKAGE}/deep/words.py": 'WORD = "before"\n'})
    first = folder.swept()
    folder.write(f"{PACKAGE}/deep/words.py", 'WORD = "after"\n')
    assert (first, folder.swept()) == (["before"], ["after"])
