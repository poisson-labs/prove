"""Two folders swept by one process: each sweep runs the agent of its own spec's folder.

Python keeps an imported module by its name, and ``agent.py`` is what most folders call theirs. A
script that sweeps two folders, or the terminal app, would run the first folder's agent under the
second one's name, exit 0, and say nothing. So before a sweep imports its target, a module the
spec's folder has itself and that was loaded from another place is forgotten, and the import finds
the folder's own. A helper that only the earlier folder has is forgotten too, so an agent that
lacks it is refused as it is when its folder is swept alone.

A Modal sweep and a cloud sweep send the folder's own agent as well, and a sweep planned before
another one started still runs its own.

What came from no swept folder is left alone: a module that both folders' agents import from
somewhere else keeps its state, and so do the standard library and installed packages.

The last tests hold the same for an edit: a module in a folder with no ``__init__.py`` is read
again once it has changed, however it is imported.

Nothing here reaches Modal or a cloud. Modal's client is a stand-in that finds the modules it sends
as the real one does, by asking this process's Python for them by name, and runs each batch in an
interpreter of its own with what it sent; the cloud is the fakes of ``rb_cloud_support.py``.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import itertools
import json
import os
import queue
import shutil
import sys
import time
import types
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import core
from poisson_prove.cli import main
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, table_text, world
from test_rb_cloud_readiness import install_modal
from test_refused_fault_on_a_worker import Remote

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

#: An agent whose helper is imported as the rollout runs, not as the sweep is planned.
SAYS_LATE = f"""\
from poisson_prove import Episode


def rollout(cfg, seed):
    import {WORDS}

    return Episode(outcome={WORDS}.WORD, t=1, horizon=10)
"""

#: What a spec adds to run on Modal, and to send its agent there.
ON_MODAL = f'\n[modal]\nconcurrency = 1\n\n[modal.image]\nlocal_packages = ["{AGENT}"]\n'


class Folder:
    """A spec's folder: its files, its store and its sweeps, all in this process."""

    def __init__(self, path: Path, target: str, files: dict[str, str], tables: str = "") -> None:
        self.path = path
        for name, text in files.items():
            self.write(name, text)
        (path / "prove.toml").write_text(SPEC.format(target=target) + tables, encoding="utf-8")

    def write(self, name: str, text: str) -> None:
        """Write a file, with a modification time later than any reading of it so far."""
        path = self.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        later = time.time_ns() + 2_000_000_000
        os.utime(path, ns=(later, later))

    def command(self, how: str) -> tuple[int, str, str]:
        """``sweep`` through the command's entry point, from this folder."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.path):
            code = main(["sweep", how, "--max-mde", "1", "--json"], stdout=out, stderr=err, stdin=io.StringIO())
        return code, out.getvalue(), err.getvalue()

    def by_command(self) -> str:
        """One sweep through the command's entry point; the run's id."""
        code, out, err = self.command("--yes")
        assert code == 0, (out, err)
        return str(json.loads(out)["run_id"])

    def planned(self) -> Any:
        """A plan made through ``core``, the terminal app's own route, and not started."""
        store = core.open_store(self.path / "prove-runs")
        spec = core.read_spec(self.path / "prove.toml")
        return core.plan(spec, store=store, overrides={"max_mde": 1})

    def by_core(self) -> str:
        """One sweep through ``core``; the run's id."""
        return str(core.start(self.planned()).run_id)

    def refused(self) -> str:
        """What a sweep of this folder says when it is refused with exit 1."""
        code, _, err = self.command("--yes")
        assert code == 1, (code, err, "the sweep was not refused")
        return err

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

    def folder(name: str, files: dict[str, str], target: str = f"{AGENT}:rollout", tables: str = "") -> Folder:
        return Folder(tmp_path / name, target, files, tables)

    forget_mine()
    yield folder
    forget_mine()


class Image:
    """A Modal image that holds the modules the client sent. The client asks this process's Python
    for each by its name, which answers with the module it has imported if there is one."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def pip_install(self, *_: str) -> Image:
        return self

    def add_local_python_source(self, *names: str) -> Image:
        for name in names:
            if name == "poisson_prove":
                continue
            found = importlib.util.find_spec(name)
            if found is None or found.origin is None:
                raise ModuleNotFoundError(f"the client has no module named {name} to send")
            shutil.copy(found.origin, self.folder)
        return self


@pytest.fixture
def modal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Modal client signed in to nothing, whose containers hold what it sent and nothing else of
    a spec's folder."""
    install_modal(monkeypatch, "ak-stand-in")
    images = itertools.count()

    def image(**_: Any) -> Image:
        folder = tmp_path / f"image-{next(images)}"
        folder.mkdir()
        return Image(folder)

    class App:
        def __init__(self, *_: Any) -> None:
            pass

        def function(self, *, image: Image, **_: Any) -> Callable[..., Remote]:
            return lambda body: Remote(image.folder)

        def run(self) -> contextlib.AbstractContextManager[None]:
            return contextlib.nullcontext()

    monkeypatch.setattr(sys.modules["modal"], "Image", types.SimpleNamespace(debian_slim=image))
    monkeypatch.setattr(sys.modules["modal"], "App", App)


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


@pytest.mark.parametrize("init", [False, True], ids=["no-init", "init"])
def test_a_package_the_process_loaded_from_elsewhere_gives_way_with_what_is_in_it(
    make: Callable[..., Folder], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, init: bool
) -> None:
    """A script imported a package of its own, from a folder that was never swept."""
    here = {f"{PACKAGE}/words.py": 'WORD = "ok"\n', **({f"{PACKAGE}/__init__.py": ""} if init else {})}
    elsewhere = tmp_path / "elsewhere" / PACKAGE
    elsewhere.mkdir(parents=True)
    (elsewhere / "words.py").write_text('WORD = "elsewhere"\n', encoding="utf-8")
    if init:
        (elsewhere / "__init__.py").touch()
    monkeypatch.syspath_prepend(str(elsewhere.parent))
    assert importlib.import_module(f"{PACKAGE}.words").WORD == "elsewhere"
    says = SAYS.format(imports=f"import {PACKAGE}.words", says=f"{PACKAGE}.words.WORD")
    assert make("one", {f"{AGENT}.py": says, **here}).swept() == ["ok"]


def test_a_name_that_is_a_file_in_one_folder_and_a_package_in_the_next(make: Callable[..., Folder]) -> None:
    """``agent.py`` here, ``agent/`` with no ``__init__.py`` there, and back."""
    file = make("file", {f"{AGENT}.py": ANSWERS.format(word="file")})
    package = make("package", {f"{AGENT}/run.py": ANSWERS.format(word="package")}, f"{AGENT}.run:rollout")
    assert (file.swept(), package.swept(), file.swept()) == (["file"], ["package"], ["file"])


@pytest.mark.parametrize("first", ["", ON_MODAL], ids=["after-one-here", "after-one-on-modal"])
def test_a_modal_sweep_sends_the_agent_of_its_own_folder(
    make: Callable[..., Folder], modal: None, first: str
) -> None:
    """The plan names the folder's own file, and that file is what the containers ran."""
    files = {word: {f"{AGENT}.py": ANSWERS.format(word=word)} for word in ("ok", "bad")}
    one, two = make("ok", files["ok"], tables=first), make("bad", files["bad"], tables=ON_MODAL)
    before = one.swept()
    code, out, err = two.command("--dry-run")
    assert code == 0, err
    planned = json.loads(out)["target_file"]
    assert (before, planned, two.swept()) == (["ok"], os.path.realpath(two.path / f"{AGENT}.py"), ["bad"])


# ---------- two plans made before either starts ----------


def test_two_plans_made_before_either_starts_each_run_their_own_helper(make: Callable[..., Folder]) -> None:
    """Each agent imports its helper as its rollout runs, so the second sweep would find the first
    one's."""
    one, two = (
        make(word, {f"{AGENT}.py": SAYS_LATE, f"{WORDS}.py": f"WORD = {word!r}\n"}) for word in ("ok", "bad")
    )
    plans = [one.planned(), two.planned()]
    runs = [str(core.start(plan).run_id) for plan in plans]
    assert (one.outcomes(runs[0]), two.outcomes(runs[1])) == (["ok"], ["bad"])


def test_a_modal_plan_started_after_another_folders_plan_sends_its_own_agent(
    make: Callable[..., Folder], modal: None
) -> None:
    files = {word: {f"{AGENT}.py": ANSWERS.format(word=word)} for word in ("ok", "bad")}
    one, two = make("ok", files["ok"]), make("bad", files["bad"], tables=ON_MODAL)
    second, first = two.planned(), one.planned()
    runs = [str(core.start(plan).run_id) for plan in (first, second)]
    assert (one.outcomes(runs[0]), two.outcomes(runs[1])) == (["ok"], ["bad"])


def test_an_edit_between_the_plan_and_its_start_does_not_change_what_runs(make: Callable[..., Folder]) -> None:
    files = {f"{AGENT}.py": f"import {WORDS}\n{SAYS_LATE}", f"{WORDS}.py": 'WORD = "planned"\n'}
    folder = make("one", files)
    plan = folder.planned()
    folder.write(f"{WORDS}.py", 'WORD = "edited"\n')
    assert folder.outcomes(str(core.start(plan).run_id)) == ["planned"]


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool(1)
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


def test_a_cloud_plan_started_after_another_folders_plan_bundles_its_own_agent(
    w: CloudWorld, make: Callable[..., Folder]
) -> None:
    """The first plan is started after the second was made, which is when its package is bundled."""
    tables = table_text("cloud", cloud_table(packages=[AGENT]))
    one, two = (
        make(word, {f"{AGENT}/__init__.py": ANSWERS.format(word=word)}, tables=tables) for word in ("ok", "bad")
    )
    first = one.planned()
    two.planned()
    assert one.outcomes(str(core.start(first).run_id)) == ["ok"]
    assert w.not_terminated() == [], "the cluster was left running"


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


def test_a_folder_on_the_import_path_keeps_nothing_that_holds_its_replaced_module(
    make: Callable[..., Folder], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same, where the first folder's modules stay loaded through the second folder's sweep."""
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
    monkeypatch.syspath_prepend(str(one.path))
    before = one.swept()
    holds = sys.modules[f"{MINE}holds"]
    between = two.swept()
    assert sys.modules[f"{MINE}holds"] is holds
    one.write(f"{WORDS}.py", 'WORD = "edited"\n')
    assert (before, between, one.swept()) == (["ok"], ["bad"], ["edited"])


@pytest.mark.parametrize(
    ("helper", "name"),
    [(f"{WORDS}.py", WORDS), (f"{PACKAGE}/words.py", f"{PACKAGE}.words"), (f"{PACKAGE}/__init__.py", PACKAGE)],
    ids=["file", "no-init", "init"],
)
def test_a_helper_only_the_earlier_folder_has_is_not_lent_to_the_next(
    make: Callable[..., Folder], helper: str, name: str
) -> None:
    """The second folder's agent imports a helper it does not have: it is refused after the first
    folder's sweep in the words it is refused in alone."""
    agent = SAYS.format(imports=f"import {name}", says=f"{name}.WORD")
    one = make("one", {f"{AGENT}.py": agent, helper: 'WORD = "ones"\n'})
    two = make("two", {f"{AGENT}.py": agent})
    alone = two.refused()
    assert "ModuleNotFoundError" in alone
    assert one.swept() == ["ones"]
    assert two.refused() == alone
    assert one.swept() == ["ones"]


def test_a_helper_of_the_earlier_folder_gives_way_to_the_one_python_would_find(
    make: Callable[..., Folder], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first folder has a helper of a name that a third place, on the import path, has too."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / f"{WORDS}.py").write_text('WORD = "shared"\n', encoding="utf-8")
    monkeypatch.syspath_prepend(str(elsewhere))
    agent = SAYS.format(imports=f"import {WORDS}", says=f"{WORDS}.WORD")
    one = make("one", {f"{AGENT}.py": agent, f"{WORDS}.py": 'WORD = "ones"\n'})
    two = make("two", {f"{AGENT}.py": agent})
    assert (one.swept(), two.swept(), one.swept()) == (["ones"], ["shared"], ["ones"])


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


def test_a_helper_of_an_earlier_folder_that_python_still_finds_keeps_its_state(
    make: Callable[..., Folder], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first folder is on the import path of the process, so its helper is there for both."""
    one, two = (
        make(
            word,
            {f"{MINE}{word}.py": SAYS.format(imports=f"import {WORDS}", says=f"{WORDS}.CALLS.append(seed) or {word!r}")},
            f"{MINE}{word}:rollout",
        )
        for word in ("ok", "bad")
    )
    one.write(f"{WORDS}.py", "CALLS = []\n")
    monkeypatch.syspath_prepend(str(one.path))
    first = one.swept()
    words = sys.modules[WORDS]
    assert (first, two.swept()) == (["ok"], ["bad"])
    assert sys.modules[WORDS] is words and len(words.CALLS) == 4


def test_a_helper_that_only_an_editable_install_finds_keeps_its_state(
    make: Callable[..., Folder], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An editable install can add a finder of its own and leave the import path as it is."""
    one, two = (
        make(
            word,
            {f"{MINE}{word}.py": SAYS.format(imports=f"import {WORDS}", says=f"{WORDS}.CALLS.append(seed) or {word!r}")},
            f"{MINE}{word}:rollout",
        )
        for word in ("ok", "bad")
    )
    one.write(f"{WORDS}.py", "CALLS = []\n")

    class Finder:
        @staticmethod
        def find_spec(name: str, path: Any = None, target: Any = None) -> Any:
            return importlib.util.spec_from_file_location(name, one.path / f"{WORDS}.py") if name == WORDS else None

    monkeypatch.setattr(sys, "meta_path", [*sys.meta_path, Finder])
    first = one.swept()
    words = sys.modules[WORDS]
    assert (first, two.swept()) == (["ok"], ["bad"])
    assert sys.modules[WORDS] is words and len(words.CALLS) == 4


@pytest.mark.parametrize("first", [True, False], ids=["finder-first", "finder-last"])
def test_a_module_an_editable_install_provides_keeps_its_state_beside_a_file_of_its_name(
    make: Callable[..., Folder], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: bool
) -> None:
    """The folder has a ``words.py`` too. The import takes the install's while its finder is asked
    before the path, and the folder's own when it is asked after."""
    installed = tmp_path / "checkout" / f"{WORDS}.py"
    installed.parent.mkdir()
    installed.write_text("CALLS = []\n", encoding="utf-8")

    class Finder:
        @staticmethod
        def find_spec(name: str, path: Any = None, target: Any = None) -> Any:
            return importlib.util.spec_from_file_location(name, installed) if name == WORDS else None

    monkeypatch.setattr(sys, "meta_path", [Finder, *sys.meta_path] if first else [*sys.meta_path, Finder])
    before = importlib.import_module(WORDS)
    says = SAYS.format(imports=f"import {WORDS}", says=f"{WORDS}.CALLS.append(seed) or 'ok'")
    folder = make("one", {f"{AGENT}.py": says, f"{WORDS}.py": "CALLS = []\n"})
    assert folder.swept() == ["ok"]
    assert (sys.modules[WORDS] is before) is first
    assert len(before.CALLS) == (2 if first else 0)


def test_a_package_modal_imported_to_send_is_not_lent_to_the_next_folder(
    make: Callable[..., Folder], modal: None
) -> None:
    """Finding a module inside a package imports the package, in this process. The next folder's agent
    imports a package of that name and has none, so it is refused as it is when swept alone."""
    says = SAYS.format(imports=f"import {PACKAGE}", says=f"{PACKAGE}.WORD")
    sends = ON_MODAL.replace(f'["{AGENT}"]', f'["{AGENT}", "{PACKAGE}.tools"]')
    lent = {f"{PACKAGE}/__init__.py": 'WORD = "lent"\n', f"{PACKAGE}/tools.py": ""}
    one = make("one", {f"{AGENT}.py": ANSWERS.format(word="ok"), **lent}, tables=sends)
    two = make("two", {f"{MINE}two.py": says}, f"{MINE}two:rollout")
    alone = two.refused()
    assert one.swept() == ["ok"]
    assert two.refused() == alone and PACKAGE in alone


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
