"""A command that reads a store says why it cannot open the path it was given.

A store path that is a file, or that sits under one, was answered with "No directory exists at that
path" and a sweep into the same path, which a sweep refuses. A store under a folder this user may
not enter, or in a folder whose files this user may not list, ended as an unexpected failure,
exit 3. Each is refused in the words a sweep on that path is refused in, and the one command offered
is the same one on another store.

The sweep's own refusals are in ``test_store_path_not_a_folder.py``, whose folder and cases these
tests use.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from test_store_path_not_a_folder import (
    STORE_VARIABLES,
    Scene,
    a_file,
    a_folder_not_entered,
    a_folder_not_listed,
    error_line,
    modes_hold,
    next_lines,
    scene,
    under_a_file,
    under_a_folder_not_entered,
)

__all__ = ["scene"]

#: Every command that reads a store, as it is typed.
READS = {
    "runs": ("runs",),
    "diff": ("diff",),
    "report": ("report",),
    "check": ("check", "--event", "violated"),
    "inspect": ("inspect",),
    "serve": ("serve",),
    "ui": ("ui",),
}


def a_link_to_nothing(scene: Scene) -> tuple[str, str]:
    (scene.root / "runs").symlink_to(scene.root / "gone")
    return "runs", "runs"


def a_link_into_a_folder_not_entered(scene: Scene) -> tuple[str, str]:
    (scene.root / "shut" / "real").mkdir(parents=True)
    (scene.root / "runs").symlink_to(scene.root / "shut" / "real", target_is_directory=True)
    scene.shut(scene.root / "shut")
    return "runs", "shut"


CASES = [
    pytest.param(a_file, id="a-file"),
    pytest.param(under_a_file, id="under-a-file"),
    pytest.param(a_link_to_nothing, id="a-link-to-nothing"),
    pytest.param(a_folder_not_entered, id="a-folder-not-entered", marks=modes_hold),
    pytest.param(under_a_folder_not_entered, id="under-a-folder-not-entered", marks=modes_hold),
    pytest.param(a_link_into_a_folder_not_entered, id="a-link-into-one", marks=modes_hold),
    pytest.param(a_folder_not_listed, id="a-folder-not-listed", marks=modes_hold),
]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("verb", READS)
def test_a_command_that_reads_is_refused_in_the_sweeps_words(verb: str, case: Any, scene: Scene) -> None:
    store, named = case(scene)
    swept = scene.sweep(store, "--dry-run")
    r = scene.run("--store", store, *READS[verb])
    assert (r.code, swept.code, r.out) == (1, 1, ""), (r, swept)
    line = error_line(r)
    assert line.startswith(error_line(swept)), (line, swept.err)
    assert store in line and named in line and "--store" in line, line
    assert "No directory exists" not in line and "unexpected failure" not in line, line
    assert next_lines(r) == [f"poisson-prove --store PATH {verb}"], r.err
    assert not (scene.home / ".cache" / "poisson-prove" / "errors.log").exists()


def test_a_store_that_is_a_file_is_said_to_be_one(scene: Scene) -> None:
    store, _ = a_file(scene)
    assert "is a file" in error_line(scene.run("--store", store, "runs"))
    under, _ = under_a_file(scene)
    assert "is a file" in error_line(scene.run("--store", under, "runs"))


def test_the_line_says_where_a_store_not_typed_came_from(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    a_file(scene)
    monkeypatch.setenv(STORE_VARIABLES[1], "notes.txt")
    r = scene.run("runs")
    assert r.code == 1 and STORE_VARIABLES[1] in error_line(r), r
    monkeypatch.delenv(STORE_VARIABLES[1])
    (scene.root / "prove-runs").write_text("not a store\n", encoding="utf-8")
    r = scene.run("runs")
    assert r.code == 1 and "prove-runs is a file" in error_line(r) and "sweep" not in r.err, r


def test_a_store_that_is_not_there_is_answered_as_it_was(scene: Scene) -> None:
    r = scene.run("--store", "none", "runs")
    assert r.code == 1 and error_line(r).startswith("no store at none. No directory exists at that path"), r
    assert len(next_lines(r)) == 2 and " sweep" in next_lines(r)[0], r


@modes_hold
def test_the_folder_named_is_the_outermost_one_not_entered(scene: Scene) -> None:
    """A path typed whole is answered with a whole path, and only the folder in the way is named."""
    (scene.root / "open" / "shut").mkdir(parents=True)
    scene.shut(scene.root / "open" / "shut")
    r = scene.run("--store", str(scene.root / "open" / "shut" / "deeper" / "runs"), "runs")
    line = error_line(r)
    assert r.code == 1 and f"{scene.root / 'open' / 'shut'}" in line.replace(
        str(scene.root / "open" / "shut" / "deeper" / "runs"), ""
    ), r


@modes_hold
def test_init_and_where_need_no_store_and_go_on(scene: Scene) -> None:
    store, _ = under_a_folder_not_entered(scene)
    made = scene.run("--store", store, "init", "--example", "--runs-on", "local")
    assert made.code == 0 and Path("prove.toml").is_file(), made
    said = scene.run("--store", store, "where", "local", "--yes")
    assert said.code == 0, said


@modes_hold
def test_a_folder_entered_but_not_written_in_is_still_read(scene: Scene) -> None:
    """A store someone else keeps, read here: only what stops a reader is refused."""
    assert scene.sweep("runs", "--yes").code == 0
    scene.lock(scene.root / "runs")
    r = scene.run("--store", "runs", "runs")
    assert r.code == 0 and os.access(scene.root / "runs", os.W_OK) is False, r
