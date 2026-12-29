"""A store path a sweep could not write to is refused when the sweep is planned.

``poisson-prove --store PATH sweep`` writes its run into the folder ``PATH``, making it when it
is not there. Seven paths can never hold a run: an existing file, a path under a file, a folder
this user may not create files in, a path that is not there under a folder this user may not
create a folder in, a folder this user may not enter, a path under one, and a folder whose files
this user may not list. Each is refused while the sweep is planned, so the dry run, the sweep and
the trial call say the same thing before any rollout is called: exit 1, one ``error:`` line that
names the path, and under ``sweep --dry-run --json`` one refused document whose ``reason`` is
``store``.

| What is held | Tests |
|---|---|
| the dry run is refused, with its document | ``test_the_dry_run_is_refused_*`` |
| the sweep is refused as the dry run is, and calls no rollout | ``test_the_sweep_is_refused_*`` |
| the trial call is refused as the dry run is, and calls no rollout | ``test_the_trial_call_is_refused_*`` |
| stderr is the same with and without ``--json``, which its ``next:`` line repeats | ``test_stderr_is_the_same_*`` |
| a refusal writes nothing | ``test_a_refusal_writes_nothing`` |
| the store named by the environment is checked the same way | ``test_a_store_from_the_environment_*`` |
| a store that can be made or written is still planned | ``test_a_store_that_*`` |

The command line runs in this process, in a folder of its own with a home of its own. The
cases about permissions are not run where a folder's mode does not hold this process: on
Windows, and as root.
"""

from __future__ import annotations

import io
import json
import os
import stat
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import cli

SCHEMA = "poisson-prove.sweep/1"
STORE_VARIABLES = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE")
#: The keys a plan's document carries: the store is checked before the plan is made.
PLAN_KEYS = ("plan", "cost", "run_salt", "target_file", "design_mde", "design_paired")
RUN_KEYS = ("run_id", "run_name", "stopped_by", "status", "rows")

SPEC = (
    'target = "store_path_agent:rollout"\ntarget_id = "sized"\nt_unit = "tool_calls"\n'
    "replicates = 2\n"
    '\n[axes.task_id]\ntype = "categorical"\nvalues = ["search"]\n'
    '\n[axes.tool_fail_rate]\ntype = "continuous"\nvalues = [0.3]\n'
    '\n[declare]\nfailures = ["violated"]\n'
)
#: The keyless mock agent, leaving one line in ``called`` beside it for each call.
AGENT = (
    "from pathlib import Path\n\n"
    "from poisson_prove.examples.mock_agent import rollout as _mock\n\n\n"
    "def rollout(cfg, seed):\n"
    '    with Path(__file__).with_name("called").open("a") as held:\n'
    '        held.write("call\\n")\n'
    "    return _mock(cfg, seed)\n"
)

modes_hold = pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="a folder's mode does not stop this process from writing in it",
)


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str


class Scene:
    def __init__(self, root: Path, home: Path) -> None:
        self.root = root
        self.home = home
        self.locked: list[Path] = []

    def run(self, *argv: str) -> Result:
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())
        return Result(code, out.getvalue(), err.getvalue())

    def sweep(self, store: str | None, *more: str) -> Result:
        typed = [] if store is None else ["--store", store]
        return self.run(*typed, "sweep", "case.toml", "--max-mde", "1", *more)

    def lock(self, folder: Path) -> None:
        """``folder`` read and entered, never written in."""
        folder.chmod(stat.S_IRUSR | stat.S_IXUSR)
        self.locked.append(folder)

    def shut(self, folder: Path) -> None:
        """``folder`` not entered: what is in it cannot be reached, or seen to be there."""
        folder.chmod(0)
        self.locked.append(folder)

    def hide(self, folder: Path) -> None:
        """``folder`` entered and written in, its files never listed."""
        folder.chmod(stat.S_IWUSR | stat.S_IXUSR)
        self.locked.append(folder)

    def calls(self) -> int:
        held = self.root / "called"
        return len(held.read_text(encoding="utf-8").splitlines()) if held.exists() else 0

    def listing(self) -> list[str]:
        return sorted(
            str(p.relative_to(self.root.parent))
            for p in self.root.parent.rglob("*")
            if "__pycache__" not in p.parts
        )


@pytest.fixture
def scene(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Scene]:
    root = tmp_path / "work"
    root.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    (root / "case.toml").write_text(SPEC, encoding="utf-8")
    (root / "store_path_agent.py").write_text(AGENT, encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    for name in STORE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(root)
    # Each test's agent is its own file: one an earlier test imported is not called for this one.
    sys.modules.pop("store_path_agent", None)
    made = Scene(root, home)
    yield made
    sys.modules.pop("store_path_agent", None)
    for folder in made.locked:
        folder.chmod(stat.S_IRWXU)


def a_file(scene: Scene) -> tuple[str, str]:
    (scene.root / "notes.txt").write_text("not a store\n", encoding="utf-8")
    return "notes.txt", "notes.txt"


def under_a_file(scene: Scene) -> tuple[str, str]:
    (scene.root / "notes.txt").write_text("not a store\n", encoding="utf-8")
    return os.path.join("notes.txt", "runs"), "notes.txt"


def a_folder_not_written(scene: Scene) -> tuple[str, str]:
    (scene.root / "kept").mkdir()
    scene.lock(scene.root / "kept")
    return "kept", "kept"


def under_a_folder_not_written(scene: Scene) -> tuple[str, str]:
    (scene.root / "kept").mkdir()
    scene.lock(scene.root / "kept")
    return os.path.join("kept", "deeper", "runs"), "kept"


def a_folder_not_entered(scene: Scene) -> tuple[str, str]:
    (scene.root / "shut").mkdir()
    scene.shut(scene.root / "shut")
    return "shut", "shut"


def under_a_folder_not_entered(scene: Scene) -> tuple[str, str]:
    a_folder_not_entered(scene)
    return os.path.join("shut", "deeper", "runs"), "shut"


def a_folder_not_listed(scene: Scene) -> tuple[str, str]:
    (scene.root / "hidden").mkdir()
    scene.hide(scene.root / "hidden")
    return "hidden", "hidden"


#: Each case arranges the folder and gives the store path as typed and the path its line names.
CASES = [
    pytest.param(a_file, id="a-file"),
    pytest.param(under_a_file, id="under-a-file"),
    pytest.param(a_folder_not_written, id="a-folder-not-written", marks=modes_hold),
    pytest.param(under_a_folder_not_written, id="under-a-folder-not-written", marks=modes_hold),
    pytest.param(a_folder_not_entered, id="a-folder-not-entered", marks=modes_hold),
    pytest.param(under_a_folder_not_entered, id="under-a-folder-not-entered", marks=modes_hold),
    pytest.param(a_folder_not_listed, id="a-folder-not-listed", marks=modes_hold),
]


def error_line(r: Result) -> str:
    """The one ``error:`` line of stderr, less ``error: ``."""
    lines = [line for line in r.err.splitlines() if line.startswith("error: ")]
    assert len(lines) == 1, r
    return lines[0][len("error: "):]


def next_lines(r: Result) -> list[str]:
    return [line[len("  next: "):] for line in r.err.splitlines() if line.startswith("  next: ")]


def another_store(*more: str) -> list[str]:
    """The ``next:`` line of a sweep typed with ``more``: that sweep, on a store to be named."""
    return [" ".join(["poisson-prove --store PATH sweep case.toml --max-mde 1", *more])]


def refused(r: Result, store: str, named: str) -> str:
    """The checks every refusal here passes: exit 1 and one ``error:`` line that names the store
    as typed and the path in the way, and is no unexpected failure. Gives the line."""
    assert r.code == 1, r
    line = error_line(r)
    assert store in line and named in line, line
    assert "unexpected failure" not in r.err and "Error" not in r.err, r.err
    return line


def document(r: Result) -> dict[str, Any]:
    assert r.out.endswith("}\n"), r
    read = json.loads(r.out)
    assert isinstance(read, dict), r.out
    return read


@pytest.mark.parametrize("case", CASES)
def test_the_dry_run_is_refused_with_a_document_whose_reason_is_store(case: Any, scene: Scene) -> None:
    store, named = case(scene)
    r = scene.sweep(store, "--dry-run", "--json")
    line = refused(r, store, named)
    read = document(r)
    assert (read["schema"], read["verdict"], read["reason"]) == (SCHEMA, "refused", "store"), read
    assert read["sentence"] == line, (read["sentence"], r.err)
    assert read["next"] == next_lines(r) == another_store("--dry-run", "--json"), (read["next"], r.err)
    assert [key for key in (*PLAN_KEYS, *RUN_KEYS) if key in read] == [], read
    assert scene.calls() == 0


def test_the_dry_run_says_a_file_is_a_file(scene: Scene) -> None:
    store, _ = a_file(scene)
    r = scene.sweep(store, "--dry-run")
    assert "is a file" in refused(r, store, store), r.err
    assert r.out == "", r


@pytest.mark.parametrize("case", CASES)
def test_the_sweep_is_refused_as_the_dry_run_is_and_calls_no_rollout(case: Any, scene: Scene) -> None:
    store, named = case(scene)
    planned = scene.sweep(store, "--dry-run", "--json")
    r = scene.sweep(store, "--yes", "--json")
    assert r.out == "", r
    assert refused(r, store, named) == refused(planned, store, named)
    assert next_lines(r) == another_store("--yes", "--json")
    assert scene.calls() == 0
    assert not (scene.home / ".cache" / "poisson-prove" / "errors.log").exists()


@pytest.mark.parametrize("case", CASES)
def test_the_trial_call_is_refused_as_the_dry_run_is_and_calls_no_rollout(case: Any, scene: Scene) -> None:
    store, named = case(scene)
    planned = scene.sweep(store, "--dry-run", "--json")
    r = scene.sweep(store, "--try", "--json")
    assert r.out == "", r
    assert refused(r, store, named) == refused(planned, store, named)
    assert scene.calls() == 0


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("mode", ["--dry-run", "--yes"])
def test_stderr_is_the_same_with_json_and_without(case: Any, mode: str, scene: Scene) -> None:
    store, named = case(scene)
    plain = scene.sweep(store, mode)
    under_json = scene.sweep(store, mode, "--json")
    assert plain.out == "", plain
    assert refused(plain, store, named) == refused(under_json, store, named)
    assert next_lines(plain) == another_store(mode)
    assert next_lines(under_json) == another_store(mode, "--json")


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("mode", ["--dry-run", "--yes", "--try"])
def test_a_refusal_writes_nothing(case: Any, mode: str, scene: Scene) -> None:
    store, _ = case(scene)
    before = scene.listing()
    assert scene.sweep(store, mode, "--json").code == 1
    assert scene.listing() == before


@pytest.mark.parametrize("mode", ["--dry-run", "--yes"])
def test_a_store_from_the_environment_is_checked_the_same_way(
    mode: str, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, named = a_file(scene)
    monkeypatch.setenv("POISSON_PROVE_STORE", store)
    r = scene.sweep(None, mode, "--json")
    refused(r, store, named)
    assert scene.calls() == 0


def test_the_default_store_is_checked_the_same_way(scene: Scene) -> None:
    (scene.root / "prove-runs").write_text("not a store\n", encoding="utf-8")
    for mode in ("--dry-run", "--yes"):
        refused(scene.sweep(None, mode, "--json"), "prove-runs", "prove-runs")
    assert scene.calls() == 0


def test_a_store_that_is_not_there_yet_is_planned_and_made_by_the_sweep(scene: Scene) -> None:
    store = os.path.join("deeper", "runs")
    planned = scene.sweep(store, "--dry-run", "--json")
    assert (planned.code, document(planned)["verdict"]) == (0, "plan"), planned
    assert not (scene.root / "deeper").exists()
    r = scene.sweep(store, "--yes", "--json")
    assert (r.code, document(r)["verdict"]) == (0, "done"), r
    assert (scene.root / "deeper" / "runs").is_dir() and scene.calls() == 2


def test_a_store_that_is_a_link_to_a_folder_is_planned(scene: Scene) -> None:
    (scene.root / "elsewhere").mkdir()
    try:
        (scene.root / "runs").symlink_to(scene.root / "elsewhere", target_is_directory=True)
    except OSError:
        pytest.skip("this account may not make a link")
    planned = scene.sweep("runs", "--dry-run", "--json")
    assert (planned.code, document(planned)["verdict"]) == (0, "plan"), planned
