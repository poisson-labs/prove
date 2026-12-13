"""``poisson-prove --version`` into a pipe whose reader has gone: nothing to say, exit 0, and no
line about it on stderr, as for every other command.

The version line is answered before the command's modules load, so it cannot lean on the
command's own handling of a closed stdout; it carries its own. Run through the installed console
script and through ``python -m poisson_prove``, each in a process of its own whose stdout is a
pipe with its read end already closed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def script() -> str:
    """The console script installed beside this Python."""
    beside = Path(sys.executable).parent / ("poisson-prove.exe" if os.name == "nt" else "poisson-prove")
    found = str(beside) if beside.exists() else shutil.which("poisson-prove")
    if found is None:
        pytest.skip("no poisson-prove console script beside this Python")
    return found


def into_closed_pipe(command: list[str]) -> subprocess.CompletedProcess[bytes]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    read, write = os.pipe()
    os.close(read)
    try:
        return subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=write, stderr=subprocess.PIPE, env=env, timeout=300, check=False
        )
    finally:
        os.close(write)


@pytest.mark.parametrize("how", ["console script", "python -m"])
def test_the_version_line_into_a_closed_pipe_exits_0_and_says_nothing(how: str) -> None:
    command = [script(), "--version"] if how == "console script" else [sys.executable, "-m", "poisson_prove", "--version"]
    done = into_closed_pipe(command)
    assert (done.returncode, done.stderr) == (0, b""), done


def test_the_version_line_into_an_open_pipe_is_still_printed() -> None:
    """The control: with a reader on the pipe the line is there, and the exit is 0."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    done = subprocess.run([script(), "--version"], capture_output=True, env=env, timeout=300, check=False)
    assert (done.returncode, done.stderr) == (0, b""), done
    assert done.stdout.startswith(b"poisson-prove "), done.stdout
