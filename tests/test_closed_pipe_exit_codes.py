"""A closed output pipe keeps the exit code the command would have had.

``poisson-prove check A B | head -1`` in CI, under ``pipefail``: once ``head`` has exited, stdout
is a pipe nobody reads, and the write that finds it closed must not decide the command's result.
A failed gate still exits 4, a refusal 1, a wrong command line 2, a stop or failure after work
started 3, an interrupt 130; a command that succeeded still exits 0. The same holds when stderr's
reader has gone too (``2>&1 | head``), and nothing is said about the closed pipe on either stream.

A closed pipe is also not a reason to stop: the output it would have carried is dropped, and the
work goes on to the end it would have had. A sweep whose stderr reader has gone runs every rollout,
where it used to end at its first ``note:`` or progress line with nothing run.

**How it is reached.** The issue's commands run as real processes whose stdout (and, where named,
stderr) is a pipe with its reading end closed before the process starts, so the first write finds
it closed whatever the timing. Every verb and every code is then held in-process, with streams
that refuse every write as a closed pipe does, and a stand-in for the verb that writes and then
ends in the code under test: what is held there is the dispatcher, the one place every ending
passes through.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import types
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import cli, core

TESTS = Path(__file__).resolve().parent
SRC = TESTS.parent / "src"
OLD = TESTS / "fixtures" / "stores-0.0.1"
OLD_RUNS: dict[str, str] = json.loads((OLD / "runs.json").read_text(encoding="utf-8"))
A, B = OLD_RUNS["quickstart_before"], OLD_RUNS["quickstart_after"]
MOCK = "poisson_prove.examples.mock_agent:rollout"
SPEC = """target_id = "closed-pipe@v0"
t_unit = "steps"
replicates = 4

[axes.cell]
type = "categorical"
values = ["a", "b"]
"""
#: The ways a reader can leave: stdout's alone (``| head``), or both streams' (``2>&1 | head``).
CLOSED = {"stdout": ("stdout",), "stdout and stderr": ("stdout", "stderr")}


# ---------- real processes ----------


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("closed-pipe")
    shutil.copytree(OLD / "store", base / "store")
    (base / "home").mkdir()
    (base / "prove.toml").write_text(SPEC, encoding="utf-8")
    return base


def _env(base: Path) -> dict[str, str]:
    drop = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "PYTHONWARNINGS", "CI", "PYTHONUNBUFFERED")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    env.update(PYTHONPATH=str(SRC), HOME=str(base / "home"), NO_COLOR="1", PYTHONIOENCODING="utf-8")
    return env


def _closed_pipe() -> int:
    """A pipe's writing end, its reading end already gone."""
    read, write = os.pipe()
    os.close(read)
    return write


def run(base: Path, argv: Sequence[str], closed: Sequence[str], store: str = "store") -> tuple[int, str]:
    """``python -m poisson_prove --store STORE ARGV`` from ``base`` with the streams named in
    ``closed`` on a closed pipe. Returns the exit code and stderr, when stderr was read."""
    out = _closed_pipe()
    err = _closed_pipe() if "stderr" in closed else subprocess.PIPE
    try:
        done = subprocess.run(
            [sys.executable, "-m", "poisson_prove", "--store", store, *argv], cwd=base, env=_env(base),
            stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=300, check=False,
        )
    finally:
        os.close(out)
        if isinstance(err, int) and err >= 0:
            os.close(err)
    return done.returncode, (done.stderr or b"").decode("utf-8", "replace")


def read_whole(base: Path, argv: Sequence[str], store: str = "store") -> int:
    """The control: the same command with both streams read to the end."""
    done = subprocess.run(
        [sys.executable, "-m", "poisson_prove", "--store", store, *argv], cwd=base, env=_env(base),
        stdin=subprocess.DEVNULL, capture_output=True, timeout=300, check=False,
    )
    return done.returncode


def assert_quiet(err: str) -> None:
    for word in ("Traceback", "BrokenPipe", "Exception ignored", "Broken pipe"):
        assert word not in err, err[-1500:]


#: The issue's endings, each with the code it has when its output is read: a failed gate in text
#: and in JSON, a gate that passed, a refused dry run whose document goes to stdout, a refusal and
#: a wrong command line that write only to stderr, and a sweep stopped by ``--max-rollouts`` in
#: text and in JSON.
ENDINGS: dict[str, tuple[tuple[str, ...], int]] = {
    "check failed": (("check", A, B, "--event", "violated", "--fail-on", "lower"), 4),
    "check failed --json": (("check", A, B, "--event", "violated", "--fail-on", "lower", "--json"), 4),
    "check passed": (("check", A, B, "--event", "violated", "--fail-on", "higher"), 0),
    "diff printed": (("diff", A, B), 0),
    "sweep --dry-run refused --json": (("sweep", "nope.toml", "--dry-run", "--json"), 1),
    "diff refused": (("diff", A, "no-such-run"), 1),
    "diff refused --json": (("diff", A, "no-such-run", "--json"), 1),
    "diff wrong command line": (("diff", "--no-such-option"), 2),
    "runs wrong command line": (("runs", "--no-such-option"), 2),
}
STOPPED = ("sweep", "prove.toml", "--target", MOCK, "--max-mde", "1", "--yes", "--max-rollouts", "3")


@pytest.mark.parametrize("closed", list(CLOSED), ids=list(CLOSED))
@pytest.mark.parametrize("ending", list(ENDINGS), ids=list(ENDINGS))
def test_a_closed_pipe_keeps_the_code_the_command_would_have_had(folder: Path, ending: str, closed: str) -> None:
    argv, code = ENDINGS[ending]
    assert read_whole(folder, argv) == code, "the control: the code with the output read"
    got, err = run(folder, argv, CLOSED[closed])
    assert got == code, (ending, closed, got, err[-1500:])
    assert_quiet(err)


@pytest.mark.parametrize("closed", list(CLOSED), ids=list(CLOSED))
@pytest.mark.parametrize("json_doc", [False, True], ids=["text", "json"])
def test_a_stopped_sweep_into_a_closed_pipe_still_exits_3(tmp_path: Path, folder: Path, closed: str, json_doc: bool) -> None:
    (tmp_path / "home").mkdir()
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    argv = [*STOPPED, *(["--json"] if json_doc else [])]
    got, err = run(tmp_path, argv, CLOSED[closed])
    assert got == 3, (got, err[-1500:])
    assert_quiet(err)
    (run_id,) = [p.name for p in (tmp_path / "store").iterdir() if (p / "manifest.json").is_file()]
    manifest = json.loads((tmp_path / "store" / run_id / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "partial", manifest


@pytest.mark.parametrize("closed", ["stderr", "stdout and stderr"])
def test_a_sweep_whose_reader_has_gone_runs_every_rollout_and_exits_0(tmp_path: Path, closed: str) -> None:
    """The sweep's ``note:`` and progress lines go to stderr while it runs. With nobody reading
    them it still runs to its end: every rollout stored, the run complete, exit 0."""
    (tmp_path / "home").mkdir()
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    argv = ("sweep", "prove.toml", "--target", MOCK, "--max-mde", "1", "--yes")
    out = subprocess.PIPE if closed == "stderr" else _closed_pipe()
    err = _closed_pipe()
    try:
        done = subprocess.run(
            [sys.executable, "-m", "poisson_prove", "--store", "store", *argv], cwd=tmp_path, env=_env(tmp_path),
            stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=300, check=False,
        )
    finally:
        os.close(err)
        if isinstance(out, int) and out >= 0:
            os.close(out)
    assert done.returncode == 0, (done.returncode, done.stdout)
    store = tmp_path / "store"
    assert store.is_dir(), "the sweep ran nothing"
    (run_id,) = [p.name for p in store.iterdir() if (p / "manifest.json").is_file()]
    manifest = json.loads((store / run_id / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "complete", manifest


# ---------- every verb, every code, in-process ----------


class ClosedPipe(io.TextIOBase):
    """A text stream whose reader has gone: every write and every flush raises, as a pipe's do."""

    encoding = "utf-8"
    errors = "strict"

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self) -> None:
        raise BrokenPipeError(32, "Broken pipe")

    def isatty(self) -> bool:
        return False


#: A command line each verb parses; the verb itself is a stand-in.
ARGV: dict[str, tuple[str, ...]] = {
    "init": ("init",),
    "sweep": ("sweep", "prove.toml"),
    "diff": ("diff", "a", "b"),
    "check": ("check", "a", "b"),
    "report": ("report", "a", "b"),
    "paired": ("paired", "--declaration", "d.toml"),
    "serve": ("serve", "a", "b"),
    "inspect": ("inspect", "r"),
    "runs": ("runs",),
    "ui": ("ui",),
    "where": ("where",),
}


def test_every_verb_has_a_command_line_here() -> None:
    assert set(ARGV) == set(cli._VERB_NAMES)


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """Every verb replaced by one that writes a body line, a verdict line, a ``next:`` line and an
    ``error:`` line, flushes, and then does what ``how["end"]`` says: return a code, or raise."""
    how: dict[str, Any] = {"end": 0, "ran": []}
    monkeypatch.setattr(core, "open_store", lambda *a, **k: types.SimpleNamespace(notes=[]))

    def verb(ns: Any, io_: Any, store: Any, state: Any) -> int:
        how["ran"].append(ns.verb)
        io_.line("a body line")
        io_.verdict("failed", "a sentence")
        io_.next("poisson-prove runs")
        io_.error("an error line")
        io_.flush()
        io_.err.flush()
        end = how["end"]
        if isinstance(end, BaseException):
            raise end
        return int(end)

    for name in cli._VERB_NAMES:
        monkeypatch.setitem(cli._VERBS, name, verb)
    yield how


def _main(argv: Sequence[str], closed: Sequence[str]) -> int:
    out = ClosedPipe() if "stdout" in closed else io.StringIO()
    err = ClosedPipe() if "stderr" in closed else io.StringIO()
    return cli.main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())


@pytest.mark.parametrize("closed", list(CLOSED), ids=list(CLOSED))
@pytest.mark.parametrize("code", [0, 1, 2, 3, 4])
@pytest.mark.parametrize("verb", list(ARGV))
def test_every_verb_keeps_its_code_into_a_closed_pipe(stand_in: dict[str, Any], verb: str, code: int, closed: str) -> None:
    stand_in["end"] = code
    assert _main(ARGV[verb], CLOSED[closed]) == code
    assert stand_in["ran"] == [verb]


@pytest.mark.parametrize("closed", list(CLOSED), ids=list(CLOSED))
@pytest.mark.parametrize("verb", list(ARGV))
def test_an_unexpected_failure_after_a_closed_pipe_exits_3(
    stand_in: dict[str, Any], verb: str, closed: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    stand_in["end"] = RuntimeError("something nobody expected")
    assert _main(ARGV[verb], CLOSED[closed]) == 3


@pytest.mark.parametrize("closed", list(CLOSED), ids=list(CLOSED))
@pytest.mark.parametrize("verb", list(ARGV))
def test_an_interrupt_with_a_closed_pipe_exits_130(stand_in: dict[str, Any], verb: str, closed: str) -> None:
    stand_in["end"] = KeyboardInterrupt()
    assert _main(ARGV[verb], CLOSED[closed]) == 130


@pytest.mark.parametrize("closed", list(CLOSED), ids=list(CLOSED))
def test_a_wrong_command_line_into_a_closed_pipe_exits_2(closed: str) -> None:
    assert _main(["diff", "--no-such-option"], CLOSED[closed]) == 2


@pytest.mark.parametrize("closed", list(CLOSED), ids=list(CLOSED))
def test_help_into_a_closed_pipe_exits_0(closed: str) -> None:
    assert _main(["--help"], CLOSED[closed]) == 0
    assert _main(["diff", "--help"], CLOSED[closed]) == 0
