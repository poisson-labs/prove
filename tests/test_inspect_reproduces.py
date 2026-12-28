"""``inspect`` ends in a way to reproduce an episode: a person sees it, and it runs from where they stand.

**The defects.** On a terminal ``inspect`` printed every episode, so on a run of thousands the lines
that reproduce one were behind thousands of others. And its ``next:`` command named the spec by its
file name alone, which is right only in the folder the sweep was run in: from any other the command
stopped with "no such file", and a target whose module is not on Python's path stopped the same way.

**What is pinned.**

- On a terminal with no ``--limit``: the first three episodes, one line with how many more there are
  and the command that prints them all, then the lines that reproduce one. The first line counts all.
- A pipe, ``--plain``, ``--json`` and a typed ``--limit`` print every episode they were asked for.
- The printed command names the spec by its path from this folder, found by its recorded digest here
  or beside the store; run as printed, it runs the episode.
- When the file is in neither place, or Python does not find the target's module, a ``first`` line
  says so before the command.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pf6_support import run_pty, strip_escapes
from pf12_support import SRC, shared_world

SWEEP = """\
target = "registry:rollout"
target_id = "desk"
t_unit = "steps"
replicates = 12

[axes.case]
type = "categorical"
values = ["a", "b"]

[declare]
outcomes = ["passed", "failed"]
failures = ["failed"]
successes = ["passed"]
"""
REGISTRY = """\
from poisson_prove import Episode


def rollout(cfg, seed):
    return Episode(outcome="failed" if seed % 3 == 0 and cfg["case"] == "b" else "passed", t=1, horizon=5)
"""


def _env(home: Path, *paths: Path) -> dict[str, str]:
    drop = ("POISSON_PROVE_STORE", "PROOFLOAD_STORE", "PYTHONWARNINGS", "CI", "BROWSER", "PYTHONPATH")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    home.mkdir(exist_ok=True)
    env.update(PYTHONPATH=os.pathsep.join(str(p) for p in (SRC, *paths)), HOME=str(home), NO_COLOR="1", PYTHONIOENCODING="utf-8")
    return env


def _prove(folder: Path, home: Path, *argv: str, paths: tuple[Path, ...] = ()) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "poisson_prove", *argv], cwd=folder, env=_env(home, *paths), stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", timeout=300,
    )


def _build(root: Path) -> dict[str, str]:
    """A folder the way an example lays one out: the spec and the store together in a folder of their
    own, the target's module in a folder beside them that only the maker puts on the path."""
    work = root / "work"
    (work / "desk" / "modules").mkdir(parents=True)
    (work / "desk" / "sweep.toml").write_text(SWEEP, encoding="utf-8")
    (work / "desk" / "modules" / "registry.py").write_text(REGISTRY, encoding="utf-8")
    done = _prove(
        work / "desk", root / "home", "--store", "runs", "sweep", "sweep.toml", "--yes", "--max-mde", "1", "--salt", "0123456789abcdef",
        paths=(work / "desk" / "modules",),
    )
    assert done.returncode == 0, done.stderr[-800:]
    return {"work": str(work)}


@pytest.fixture
def desk(tmp_path_factory: pytest.TempPathFactory, tmp_path: Path) -> Path:
    """A copy of the made folder, a test's own to change: the folder a person stands in, above ``desk/``."""
    _, made = shared_world(tmp_path_factory, "inspect-reproduces", _build)
    return Path(shutil.copytree(made["work"], tmp_path / "work"))


ARGV = ("--store", "desk/runs", "inspect", "latest", "--event", "passed")


def _next(text: str) -> str:
    (line,) = [line for line in text.splitlines() if line.startswith("  next: ")]
    return line.removeprefix("  next: ")


def _first(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("  first  ")]


# ---------- what a terminal shows ----------


def _on_a_terminal(desk: Path, *argv: str) -> str:
    home = desk.parent / "home"
    home.mkdir(exist_ok=True)
    run = run_pty(list(argv), home=home, cwd=desk, cols=200, rows=60, stdin="null")
    assert run.code == 0, run.err[-400:]
    return strip_escapes(run.out)


def _episodes(text: str) -> int:
    return len(re.findall(r"(?m)^seed: ", text))


def _total(desk: Path) -> int:
    document = json.loads(_prove(desk, desk.parent / "home", *ARGV, "--json").stdout)
    return len(document["episodes"])


def test_a_terminal_shows_three_episodes_the_count_of_the_rest_and_how_to_print_them_all(desk: Path) -> None:
    every = _total(desk)
    assert every > 10
    shown = _on_a_terminal(desk, *ARGV)
    assert f"{every} episodes" in shown.splitlines()[0], shown[:300]
    assert _episodes(shown) == 3
    lines = shown.splitlines()
    (more,) = [i for i, line in enumerate(lines) if " more episodes" in line]
    said = re.fullmatch(rf"{every - 3} more episodes; to print them all: (.+)", lines[more])
    assert said is not None, lines[more]
    reproduce = next(i for i, line in enumerate(lines) if "# reproduce one episode" in line)
    assert more < reproduce and lines[-1].startswith("  next: "), shown[-600:]
    typed = shlex.split(said.group(1))
    assert typed[0] == "poisson-prove"
    assert _episodes(_on_a_terminal(desk, *typed[1:])) == every


def test_a_terminal_with_three_episodes_or_fewer_says_nothing_of_more(desk: Path) -> None:
    where = ("--where", 'case="b"', "--event", "failed")
    argv = (*ARGV[:4], *where)
    few = len(json.loads(_prove(desk, desk.parent / "home", *argv, "--json").stdout)["episodes"])
    assert 0 < few <= 3, few
    shown = _on_a_terminal(desk, *argv)
    assert _episodes(shown) == few and "more episode" not in shown


@pytest.mark.parametrize("more", [("--plain",), ("--limit", "5")], ids=["plain", "limit"])
def test_a_person_who_asked_for_a_rendering_or_a_number_gets_what_they_asked_for(more: tuple[str, ...], desk: Path) -> None:
    shown = _on_a_terminal(desk, *ARGV, *more)
    piped = _prove(desk, desk.parent / "home", *ARGV, *more)
    assert piped.returncode == 0, piped.stderr
    assert _episodes(shown) == _episodes(piped.stdout) == (5 if more[0] == "--limit" else _total(desk))
    assert "to print them all" not in shown and "to print them all" not in piped.stdout


def test_a_pipe_prints_every_episode(desk: Path) -> None:
    piped = _prove(desk, desk.parent / "home", *ARGV)
    assert piped.returncode == 0, piped.stderr
    assert _episodes(piped.stdout) == _total(desk) and "to print them all" not in piped.stdout


# ---------- the command it prints ----------


def test_the_printed_command_names_the_spec_from_this_folder_and_runs_as_printed(desk: Path) -> None:
    home, modules = desk.parent / "home", desk / "desk" / "modules"
    piped = _prove(desk, home, *ARGV, paths=(modules,))
    command = shlex.split(_next(piped.stdout))
    assert command[command.index("--try") + 1] == "desk/sweep.toml", command
    assert _first(piped.stdout) == []
    ran = _prove(desk, home, *command[1:], "--yes", paths=(modules,))
    assert ran.returncode == 0, ran.stderr[-600:]
    assert 'returned "passed"' in ran.stdout + ran.stderr


def test_in_the_folder_of_the_sweep_the_spec_is_named_by_its_file_name_as_before(desk: Path) -> None:
    piped = _prove(desk / "desk", desk.parent / "home", "--store", "runs", *ARGV[2:], paths=(desk / "desk" / "modules",))
    command = shlex.split(_next(piped.stdout))
    assert command[command.index("--try") + 1] == "sweep.toml" and _first(piped.stdout) == []


def test_a_spec_of_the_same_name_here_does_not_stand_in_for_the_one_that_was_swept(desk: Path) -> None:
    """The recorded digest says which file it was: another ``sweep.toml`` here is not it."""
    (desk / "sweep.toml").write_text(SWEEP.replace('"a", "b"', '"x"'), encoding="utf-8")
    piped = _prove(desk, desk.parent / "home", *ARGV, paths=(desk / "desk" / "modules",))
    command = shlex.split(_next(piped.stdout))
    assert command[command.index("--try") + 1] == "desk/sweep.toml"


def test_a_spec_edited_since_the_sweep_is_still_the_one_beside_the_store(desk: Path) -> None:
    with (desk / "desk" / "sweep.toml").open("a", encoding="utf-8") as file:
        file.write("# a line added since\n")
    piped = _prove(desk, desk.parent / "home", *ARGV, paths=(desk / "desk" / "modules",))
    command = shlex.split(_next(piped.stdout))
    assert command[command.index("--try") + 1] == "desk/sweep.toml" and _first(piped.stdout) == []


def test_a_spec_that_is_in_neither_place_is_named_before_the_command(desk: Path) -> None:
    (desk / "desk" / "sweep.toml").rename(desk / "elsewhere.toml")
    piped = _prove(desk, desk.parent / "home", *ARGV, paths=(desk / "desk" / "modules",))
    (said,) = _first(piped.stdout)
    assert "the folder that holds sweep.toml" in said and "not here or beside the store" in said
    lines = piped.stdout.splitlines()
    assert lines.index(said) < next(i for i, line in enumerate(lines) if line.startswith("  next: "))


def test_a_module_python_does_not_find_is_named_before_the_command(desk: Path) -> None:
    """The run records the module's name and not its folder, so the line says which folder to add."""
    home = desk.parent / "home"
    piped = _prove(desk, home, *ARGV)
    (said,) = _first(piped.stdout)
    assert "put the folder that holds registry on PYTHONPATH" in said
    command = shlex.split(_next(piped.stdout))
    stopped = _prove(desk, home, *command[1:], "--yes")
    assert stopped.returncode != 0
    ran = _prove(desk, home, *command[1:], "--yes", paths=(desk / "desk" / "modules",))
    assert ran.returncode == 0, ran.stderr[-600:]


def test_the_document_holds_the_same_next_command_and_no_new_key(desk: Path) -> None:
    piped = _prove(desk, desk.parent / "home", *ARGV, "--json")
    document = json.loads(piped.stdout)
    assert list(document) == ["schema", "verdict", "sentence", "run_id", "run_name", "event", "episodes", "reproduce", "next"]
