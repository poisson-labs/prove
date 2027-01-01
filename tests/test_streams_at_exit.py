"""What is written as the process ends never changes the command's exit code, and a stream a caller
passed to the command is left alone.

**As the process ends.** A target's exit hooks run after the command's last line. Under the
``poisson-prove`` command Prove settles stdout and stderr after all of them: the hooks of
``logging`` and ``multiprocessing`` too, whose modules the command itself loads. What one of them
prints to a reader that has gone is dropped, and the code is the one the command had; left in the
stream's buffer, it makes the interpreter's own last flush fail and end the process with 120.

**In process.** ``cli.main`` takes streams of the caller's. Those, and the process's own stdout or
stderr where a caller's stream stands in for it, are never settled, closed or moved.

Every case is a real process whose stdout or stderr is a pipe. Where the reader leaves late, the
hook says it has started and waits to be told that the reader has gone, so nothing is timed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
SPEC = """target_id = "at-exit@v0"
t_unit = "steps"
replicates = 4

[axes.cell]
type = "categorical"
values = ["a", "b"]
"""
#: ``gone()`` returns once the reader has left.
GONE = """import os
import time
from pathlib import Path


def gone():
    here = Path(os.environ["AT_EXIT"])
    (here / "hook-runs").write_text("", encoding="utf-8")
    deadline = time.monotonic() + 60
    while not (here / "reader-gone").exists() and time.monotonic() < deadline:
        time.sleep(0.01)


"""
ROLLOUT = """
from poisson_prove.episode import Episode


def rollout(cfg, seed):
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""
#: What a target leaves to be printed as the process ends, by what prints it.
HOOKS = {
    "logging": """import logging
import logging.handlers
import sys


class Late(logging.handlers.MemoryHandler):
    def flush(self):
        if self.buffer:
            gone()
        super().flush()


log = logging.getLogger("at-exit")
log.setLevel(logging.INFO)
log.propagate = False
log.addHandler(Late(100, target=logging.StreamHandler(sys.stdout)))
log.info("bye")
""",
    "multiprocessing": """import multiprocessing.util


def late():
    gone()
    print("bye")


multiprocessing.util.Finalize(None, late, exitpriority=0)
""",
    "atexit": """import atexit


def late():
    gone()
    print("bye")


atexit.register(late)
""",
}


def env(folder: Path) -> dict[str, str]:
    drop = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "PYTHONWARNINGS", "CI", "PYTHONUNBUFFERED")
    (folder / "home").mkdir(exist_ok=True)
    return {
        **{key: value for key, value in os.environ.items() if key not in drop},
        "PYTHONPATH": str(SRC), "HOME": str(folder / "home"), "NO_COLOR": "1", "PYTHONIOENCODING": "utf-8",
        "AT_EXIT": str(folder),
    }


def ends(folder: Path, argv: Sequence[str], *, piped: str = "stdout") -> int:
    """The exit code of ``python ARGV`` with stdout or stderr on a pipe whose reader leaves as the
    hook that prints runs."""
    read, write = os.pipe()
    streams = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, piped: write}
    proc = subprocess.Popen(
        [sys.executable, *argv], cwd=folder, env=env(folder), stdin=subprocess.DEVNULL, **streams,
    )
    os.close(write)
    try:
        deadline = time.monotonic() + 240
        while not (folder / "hook-runs").exists():
            assert proc.poll() is None, f"ended before the hook ran: {proc.returncode}"
            assert time.monotonic() < deadline, "the hook never ran"
            time.sleep(0.01)
        os.close(read)
        (folder / "reader-gone").write_text("", encoding="utf-8")
        return proc.wait(timeout=240)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def target(folder: Path, hook: str) -> None:
    (folder / "prove.toml").write_text(SPEC, encoding="utf-8")
    (folder / "at_exit_target.py").write_text(GONE + HOOKS[hook] + ROLLOUT, encoding="utf-8")


SWEEP = ("--store", "store", "sweep", "prove.toml", "--target", "at_exit_target:rollout", "--max-mde", "1", "--yes")


# ---------- the command ----------


@pytest.mark.parametrize(
    ("more", "code"), [((), 0), (("--max-rollouts", "3"), 3)], ids=["complete", "stopped"]
)
@pytest.mark.parametrize("piped", ["stdout", "stderr"])
@pytest.mark.parametrize("hook", list(HOOKS))
def test_what_a_hook_prints_once_the_reader_has_gone_keeps_the_commands_code(
    tmp_path: Path, hook: str, piped: str, more: tuple[str, ...], code: int
) -> None:
    """The target's prints go to stdout, or with ``--json`` to stderr."""
    target(tmp_path, hook)
    argv = ("-m", "poisson_prove", *SWEEP, *more, *(["--json"] if piped == "stderr" else []))
    assert ends(tmp_path, argv, piped=piped) == code


def test_a_hook_older_than_prove_prints_to_nobody_once_the_reader_is_known_to_have_gone(tmp_path: Path) -> None:
    """A hook registered before Prove is loaded runs after Prove's. The reader left once the
    command had written its last line, with nothing in a buffer to find it by."""
    (tmp_path / "store").mkdir()
    code = (
        "import atexit, os, sys\n"
        "atexit.register(print, 'bye')\n"
        "read, write = os.pipe()\nos.dup2(write, 1)\nos.close(write)\n"
        "from poisson_prove._start import main\n"
        "assert main(['--store', 'store', 'runs']) == 0\n"
        "os.close(read)\n"
        "sys.exit(4)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env(tmp_path), stdin=subprocess.DEVNULL, timeout=240, check=False)
    assert done.returncode == 4


def test_the_version_line_loads_nothing_for_the_end_of_the_process() -> None:
    code = (
        "import sys\n"
        "before = set(sys.modules)\n"
        "from poisson_prove._start import main\n"
        "assert main(['--version']) == 0\n"
        "print(sorted(set(sys.modules) - before - {'__future__'}))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(SRC)}, capture_output=True, text=True,
        timeout=120, check=True,
    )
    assert done.stdout.splitlines()[1] == "['poisson_prove', 'poisson_prove._start']"


# ---------- a caller in the same process ----------


def test_a_later_call_on_the_processs_streams_settles_them_after_an_earlier_calls_target(tmp_path: Path) -> None:
    """The first call is given both streams and imports the target, whose hook is registered then;
    the second writes to the process's own."""
    target(tmp_path, "atexit")
    code = (
        "import io, sys\n"
        "from poisson_prove import cli\n"
        f"assert cli.main({list(SWEEP)!r}, stdout=io.StringIO(), stderr=io.StringIO()) == 0\n"
        "assert cli.main(['--store', 'store', 'runs']) == 0\n"
        "sys.exit(4)\n"
    )
    assert ends(tmp_path, ("-c", code)) == 4


#: Run with descriptors 1 and 2 on two pipes, each with its reader gone. ``last`` is registered
#: before Prove is loaded, so it runs after everything of Prove's, and writes down which
#: descriptors were moved to the null device.
CALLER = """import atexit, contextlib, io, json, os, sys

null = os.stat(os.devnull)
watched = {"1": 1, "2": 2}


def moved(fd):
    return (os.fstat(fd).st_dev, os.fstat(fd).st_ino) == (null.st_dev, null.st_ino)


def last():
    with open("moved.json", "w") as f:
        json.dump(sorted(name for name, fd in watched.items() if moved(fd)), f)


def mine(fd):
    watched["mine"] = os.dup(fd)
    return open(watched["mine"], "w", closefd=False)


atexit.register(last)
from poisson_prove import _start, cli

ARGV = ["--store", "store", "runs"]


def pressed(*args):
    raise KeyboardInterrupt


"""


def moved(folder: Path, body: str, *, one_pipe: bool = False) -> tuple[list[str], int]:
    """Which descriptors Prove moved by the end of ``body``'s process, and its exit code."""
    (folder / "store").mkdir()
    ends_ = []
    for _ in range(2):
        read, write = os.pipe()
        os.close(read)
        ends_.append(write)
    done = subprocess.run(
        [sys.executable, "-c", CALLER + body], cwd=folder, env=env(folder), stdin=subprocess.DEVNULL,
        stdout=ends_[0], stderr=ends_[0] if one_pipe else ends_[1], timeout=240, check=False,
    )
    for fd in ends_:
        os.close(fd)
    return json.loads((folder / "moved.json").read_text(encoding="utf-8")), done.returncode


def test_a_call_given_only_stdout_leaves_the_processs_stdout_alone(tmp_path: Path) -> None:
    """Text of the caller's waits in ``sys.stdout``: what becomes of it is the caller's, and the
    process ends as it does when Prove is never called, with the interpreter's own code."""
    body = "sys.stdout.write('pending')\n"
    assert moved(tmp_path, body + "assert cli.main(ARGV, stdout=io.StringIO()) == 0\n") == (["2"], 120)


def test_a_call_given_both_streams_leaves_the_processs_alone(tmp_path: Path) -> None:
    body = "sys.stdout.write('pending')\n"
    assert moved(tmp_path, body + "assert cli.main(ARGV, stdout=io.StringIO(), stderr=io.StringIO()) == 0\n") == ([], 120)


@pytest.mark.parametrize("one_pipe", [False, True], ids=["two pipes", "one pipe"])
@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ("cli.main(ARGV, stdout=mine(1), stderr=io.StringIO())", []),
        ("cli.main(['no-such-verb'], stdout=io.StringIO(), stderr=mine(2))", []),
        ("cli.main(ARGV, stdout=open(1, 'w', closefd=False), stderr=io.StringIO())", []),
        ("cli.main(ARGV, stdout=mine(1))", ["2"]),
        ("cli.main(['no-such-verb'], stderr=mine(2))", ["1"]),
        ("cli.main(ARGV, stdout=io.StringIO())", ["2"]),
    ],
    ids=["stdout, other captured", "stderr, other captured", "its own file on descriptor 1", "stdout", "stderr", "captured stdout"],
)
def test_a_stream_of_the_callers_whose_reader_has_gone_is_not_moved(
    tmp_path: Path, call: str, expected: list[str], one_pipe: bool
) -> None:
    """Prove drops what it would have written there. The caller's descriptor stays where it was, and
    so does the process's own stream that the caller's stands in for."""
    assert moved(tmp_path, call + "\n", one_pipe=one_pipe)[0] == expected


def test_a_stream_the_caller_put_in_stdouts_place_is_not_moved(tmp_path: Path) -> None:
    body = (
        "with contextlib.redirect_stdout(mine(1)):\n"
        "    assert cli.main(ARGV, stderr=io.StringIO()) == 0\n"
    )
    assert moved(tmp_path, body)[0] == []


def test_a_reader_that_leaves_after_the_call_takes_only_the_stream_prove_wrote_to(tmp_path: Path) -> None:
    """Both of the process's streams are on one pipe, and the call was given its own stdout."""
    body = (
        "read, write = os.pipe()\nos.dup2(write, 1)\nos.dup2(write, 2)\nos.close(write)\n"
        "assert cli.main(ARGV, stdout=io.StringIO()) == 0\n"
        "os.close(read)\n"
    )
    assert moved(tmp_path, body) == (["2"], 0)


@pytest.mark.parametrize("given", ["", "stdout=sys.stdout, stderr=sys.stderr"], ids=["left out", "passed as they are"])
def test_the_processs_own_streams_are_settled(tmp_path: Path, given: str) -> None:
    body = f"sys.stdout.write('pending')\nassert cli.main(ARGV, {given}) == 0\nsys.exit(4)\n"
    assert moved(tmp_path, body) == (["1", "2"], 4)


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ("cli.main(['runs'], stdout=mine(1), stderr=io.StringIO())", []),
        ("cli.main(['runs'], stdout=open(1, 'w', closefd=False), stderr=io.StringIO())", []),
        ("cli.main(['runs'], stdout=sys.stdout, stderr=io.StringIO())", ["1"]),
        ("cli.main(['runs', '--json'], stdout=io.StringIO())", ["2"]),
        ("cli.main(['runs', '--json'], stdout=io.StringIO(), stderr=mine(2))", []),
    ],
    ids=["the caller's stdout", "its own file on descriptor 1", "the process's stdout", "the process's stderr", "the caller's stderr"],
)
def test_the_line_for_a_ctrl_c_moves_only_the_processs_stream_it_was_written_to(
    tmp_path: Path, call: str, expected: list[str]
) -> None:
    """Ctrl-C as the streams are set up, before the command has asked about any reader."""
    body = f"cli._Pipe = pressed\nassert {call} == 130\n"
    assert moved(tmp_path, body)[0] == expected


def test_the_line_for_a_ctrl_c_does_not_move_a_stream_in_stdouts_place(tmp_path: Path) -> None:
    body = (
        "cli._Pipe = pressed\n"
        "with contextlib.redirect_stdout(mine(1)):\n"
        "    assert cli.main(['runs'], stderr=io.StringIO()) == 130\n"
    )
    assert moved(tmp_path, body)[0] == []
