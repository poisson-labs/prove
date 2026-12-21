"""A sweep that fails unexpectedly says what it kept, where, and how to go on, with ``--json`` or
without.

A sweep that ends on an error Prove names prints ``failed  N of M rollouts kept in run "..."``,
a ``next:`` line that resumes it, and an ``error:`` line that ends with the run's id. A sweep that
ends on an error Prove does not expect, a target that calls ``sys.exit`` among them, keeps the
same rows and now says the same: the ``failed`` line and its ``next:`` line on stdout, the same
sentence and commands its ``--json`` document carries, and the run's id at the end of the one
``error:`` line on stderr, which still names the errors log. Exit 3 either way.

**How it is reached.** A real process: a local sweep of eight rollouts whose third (or first) calls
``sys.exit(7)``, with no ``--episode-timeout``, so the exit is raised in the sweep's own process.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
SPEC = """target_id = "exits@v0"
t_unit = "steps"
replicates = 4

[axes.cell]
type = "categorical"
values = ["a", "b"]
"""
#: The target: rollout number ``EXIT_AT`` (counted in a file) ends the process with code 7.
TARGET = """\
import sys
from poisson_prove.episode import Episode

COUNT = {count!r}
EXIT_AT = {exit_at}


def rollout(cfg, seed):
    with open(COUNT, "a") as fh:
        fh.write(".")
    with open(COUNT) as fh:
        n = len(fh.read())
    if n == EXIT_AT:
        sys.exit(7)
    return Episode(outcome="survived", t=1.0, horizon=1.0)
"""
UNEXPECTED = re.compile(
    r"error: an unexpected failure inside poisson-prove \(SystemExit\); the details are in (?P<log>\S+)"
    r"(?: \(run \"(?P<run>[^\"]+)\"\))?"
)


def sweep(base: Path, exit_at: int, *more: str) -> tuple[int, str, str]:
    (base / "home").mkdir(exist_ok=True)
    (base / "prove.toml").write_text(SPEC, encoding="utf-8")
    (base / "exits.py").write_text(TARGET.format(count=str(base / "count.txt"), exit_at=exit_at), encoding="utf-8")
    drop = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "PYTHONWARNINGS", "CI", "PYTHONUNBUFFERED")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    env.update(PYTHONPATH=os.pathsep.join([str(SRC), str(base)]), HOME=str(base / "home"), NO_COLOR="1",
               PYTHONIOENCODING="utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "poisson_prove", "--store", "store", "sweep", "prove.toml", "--target", "exits:rollout",
         "--max-mde", "1", "--yes", *more],
        cwd=base, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=300, check=False,
    )
    return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")


def the_run(base: Path) -> tuple[str, dict[str, Any]]:
    store = base / "store"
    (run_id,) = [p.name for p in store.iterdir() if (p / "manifest.json").is_file()]
    return run_id, json.loads((store / run_id / "manifest.json").read_text(encoding="utf-8"))


def error_line(err: str) -> re.Match[str]:
    errors = [line for line in err.splitlines() if line.startswith("error:")]
    assert len(errors) == 1, err
    match = UNEXPECTED.fullmatch(errors[0])
    assert match, errors[0]
    return match


@pytest.mark.parametrize("exit_at", [3, 1], ids=["third rollout", "first rollout"])
def test_without_json_the_failed_line_names_the_run_and_how_to_resume_it(tmp_path: Path, exit_at: int) -> None:
    code, out, err = sweep(tmp_path, exit_at)
    assert code == 3, (code, out, err)
    run_id, manifest = the_run(tmp_path)
    assert manifest["status"] == "partial", manifest
    kept = exit_at - 1
    lines = out.splitlines()
    failed = [line for line in lines if line.startswith("failed  ")]
    assert len(failed) == 1 and re.fullmatch(rf'failed  {kept} of 8 rollouts kept in run "exits@v0 [^"]+" \(partial\)', failed[0]), out
    # The verdict is the last thing but its commands: the resume follows it.
    after = lines[lines.index(failed[0]) + 1 :]
    assert after and all(line.startswith("  next: ") for line in after), out
    assert any("--resume" in line for line in after), out
    assert error_line(err)["run"] == run_id, err


@pytest.mark.parametrize("exit_at", [3, 1], ids=["third rollout", "first rollout"])
def test_with_json_the_error_line_names_the_run_too(tmp_path: Path, exit_at: int) -> None:
    code, out, err = sweep(tmp_path, exit_at, "--json")
    assert code == 3, (code, out, err)
    doc = json.loads(out)
    run_id, _ = the_run(tmp_path)
    assert (doc["verdict"], doc["stopped_by"], doc["run_id"]) == ("failed", "error", run_id), doc
    assert error_line(err)["run"] == run_id, err


def test_the_text_says_what_the_json_document_says(tmp_path: Path) -> None:
    """The ``failed`` line's sentence and its ``next:`` commands are the document's, word for word."""
    plain, as_json = tmp_path / "plain", tmp_path / "json"
    plain.mkdir()
    as_json.mkdir()
    _, out, _ = sweep(plain, 3)
    _, doc_text, _ = sweep(as_json, 3, "--json")
    doc = json.loads(doc_text)
    lines = out.splitlines()
    (failed,) = [line for line in lines if line.startswith("failed  ")]
    nexts = [line[len("  next: ") :] for line in lines[lines.index(failed) + 1 :]]
    # Each sweep names its own run and its own folder: compare with the names swapped.
    plain_name = re.search(r'run "([^"]+)"', failed)[1]  # type: ignore[index]
    assert failed == f"failed  {doc['sentence']}".replace(doc["run_name"], plain_name), (failed, doc["sentence"])
    assert len(nexts) == len(doc["next"]) and all(n.endswith("--resume --target exits:rollout --store store") for n in nexts), (nexts, doc["next"])
    assert [n.split()[:3] for n in nexts] == [n.split()[:3] for n in doc["next"]]


def test_the_log_still_holds_the_traceback(tmp_path: Path) -> None:
    code, _, err = sweep(tmp_path, 3)
    assert code == 3
    log = error_line(err)["log"]
    path = Path(log.replace("~", str(tmp_path / "home"), 1))
    assert path.is_file() and "SystemExit" in path.read_text(encoding="utf-8"), log
