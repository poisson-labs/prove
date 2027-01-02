"""A module imported from a zip archive in the spec's folder is watched by the archive.

Such a module has no file of its own on disk. While the archive is as it was, a second sweep in the
same process forgets nothing and what the modules keep lives on; once any part of the archive has
changed, every module loaded from the spec's folder is imported again and the new code runs.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import py_compile
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from poisson_prove import _fresh
from poisson_prove.cli import main
from poisson_prove.store import Store

AGENT = "arch65_agent"
WORDS = "arch65_words"
PACKAGE = "arch65_pkg"
OTHER = "arch65_other"
OWN = (AGENT, WORDS, PACKAGE, OTHER)

AGENT_SOURCE = f"""\
import os
import sys

from poisson_prove import Episode

ARCHIVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor.zip")
if ARCHIVE not in sys.path:
    sys.path.insert(0, ARCHIVE)

import {WORDS}
from {PACKAGE} import inner

CALLS = []


def rollout(cfg, seed):
    CALLS.append(seed)
    return Episode(outcome={WORDS}.OUTCOME + inner.SUFFIX, t=1, horizon=10)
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


def pack(archive: Path, files: dict[str, str], *, compiled: bool = False) -> None:
    """Write ``files`` into ``archive``: as they are, or only the compiled copy of each."""
    made = archive.with_suffix(".new")
    with zipfile.ZipFile(made, "w") as held:
        for name, text in files.items():
            if not compiled:
                held.writestr(name, text)
                continue
            source = archive.parent / "to-compile.txt"
            source.write_text(text, encoding="utf-8")
            copy = py_compile.compile(str(source), cfile=str(source) + "c", doraise=True)
            held.write(str(copy), name + "c")
    os.replace(made, archive)


def vendored(outcome: str = "resolved", suffix: str = "") -> dict[str, str]:
    return {
        f"{WORDS}.py": f'OUTCOME = "{outcome}"\n',
        f"{PACKAGE}/__init__.py": "",
        f"{PACKAGE}/inner.py": f'SUFFIX = "{suffix}"\n',
    }


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    made = tmp_path / "project"
    made.mkdir()
    (made / f"{AGENT}.py").write_text(AGENT_SOURCE, encoding="utf-8")
    (made / "prove.toml").write_text(SPEC, encoding="utf-8")
    monkeypatch.chdir(made)
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)
    path = list(sys.path)

    def forget() -> None:
        for name in [n for n in sys.modules if n.partition(".")[0] in OWN]:
            del sys.modules[name]

    forget()
    yield made
    forget()
    sys.path[:] = path
    importlib.invalidate_caches()


def sweep(folder: Path) -> list[str]:
    """One sweep through the command's entry point, in this process: the outcomes it stored."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(["sweep", "--yes", "--max-mde", "1", "--json"])
    assert code == 0, (out.getvalue(), err.getvalue())
    run = str(json.loads(out.getvalue())["run_id"])
    return sorted(set(Store(folder / "prove-runs").read(run, meta=False)["outcome"]))


@pytest.mark.parametrize("compiled", [False, True], ids=["source", "compiled-only"])
def test_while_the_archive_is_as_it_was_nothing_is_loaded_again(folder: Path, compiled: bool) -> None:
    pack(folder / "vendor.zip", vendored(), compiled=compiled)
    assert sweep(folder) == ["resolved"]
    before = {name: sys.modules[name] for name in (AGENT, WORDS, PACKAGE, f"{PACKAGE}.inner")}
    assert sweep(folder) == ["resolved"]
    assert sweep(folder) == ["resolved"]
    assert {name: sys.modules[name] for name in before} == before
    assert len(before[AGENT].CALLS) == 6, "what the agent keeps between sweeps was lost"


@pytest.mark.parametrize("compiled", [False, True], ids=["source", "compiled-only"])
def test_a_changed_archive_loads_the_folder_again_and_the_new_code_runs(
    folder: Path, compiled: bool
) -> None:
    pack(folder / "vendor.zip", vendored(), compiled=compiled)
    assert sweep(folder) == ["resolved"]
    agent = sys.modules[AGENT]
    pack(folder / "vendor.zip", vendored("violated"), compiled=compiled)
    assert sweep(folder) == ["violated"]
    assert sys.modules[AGENT] is not agent, "the agent holds the old module, and was kept"
    pack(folder / "vendor.zip", vendored("violated", "-inside"), compiled=compiled)
    assert sweep(folder) == ["violated-inside"]


def test_an_archive_of_the_same_size_and_time_is_still_seen_to_have_changed(folder: Path) -> None:
    """The digest of its bytes decides, as it does for a source file."""
    archive = folder / "vendor.zip"
    pack(archive, vendored("resolved"))
    assert sweep(folder) == ["resolved"]
    was = archive.stat()
    pack(archive, vendored("violated"))
    os.utime(archive, ns=(was.st_atime_ns, was.st_mtime_ns))
    assert archive.stat().st_size == was.st_size
    assert sweep(folder) == ["violated"]


def test_an_archive_is_read_once_in_a_look_however_many_modules_it_has(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = folder / "vendor.zip"
    pack(archive, vendored())
    sweep(folder)
    read: list[Path] = []
    digest = _fresh._digest  # noqa: SLF001
    monkeypatch.setattr(_fresh, "_digest", lambda path: read.append(path) or digest(path))
    assert _fresh.forget_edited(folder) == ()
    assert read.count(archive.resolve()) == 1, read


def test_an_archive_from_another_place_or_of_installed_packages_is_not_the_folders(
    folder: Path, tmp_path: Path
) -> None:
    """A changed archive outside the folder forgets nothing, nor does one in ``site-packages``, nor
    one that holds a ``site-packages`` of its own, which hold what is installed."""
    site = folder / ".venv" / "lib" / "site-packages"
    site.mkdir(parents=True)
    kept = [
        (tmp_path / "elsewhere.zip", ""),
        (site / "installed.zip", ""),
        (folder / "deps.zip", "site-packages"),
    ]
    pack(folder / "vendor.zip", vendored())
    sweep(folder)
    for archive, inside in kept:
        name = f"{inside}/{OTHER}.py" if inside else f"{OTHER}.py"
        pack(archive, {name: "X = 1\n"})
        sys.path.insert(0, os.path.join(archive, inside) if inside else str(archive))
        sys.modules.pop(OTHER, None)
        importlib.invalidate_caches()
        loaded = importlib.import_module(OTHER)
        assert str(archive) in str(loaded.__file__)
        _fresh.remember(folder)
        pack(archive, {name: "X = 22\n"})
        assert _fresh.forget_edited(folder) == (), archive
        assert sys.modules[OTHER] is loaded
