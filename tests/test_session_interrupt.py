"""A Ctrl-C while Prove is starting a child in a session of its own leaves no child behind.

Such a child is outside the terminal's process group, so the terminal's Ctrl-C never reaches it
and only Prove can end it. ``subprocess.Popen()`` forks and execs the child and then waits for
the exec; a SIGINT in that wait raises out of the constructor with the child running and no
``Popen`` to end it by. On a loaded machine that is where the terminal's Ctrl-C can land: the
cloud check's Ctrl-C test then found its probe still running, orphaned, after Prove had exited
130. Here the SIGINT is sent from inside ``Popen()`` just after the child exists, every time, so
the window is hit on an idle machine too.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

#: Runs in a process of its own, so the SIGINT and the default handler are that process's own.
#: The child's pid is written as soon as ``Popen`` has it, before the SIGINT is sent.
_DRIVER = textwrap.dedent(
    """
    import json, os, signal, subprocess, sys

    pidfile, which = sys.argv[1], sys.argv[2]
    real = subprocess.Popen._execute_child

    def execute_child(self, *args, **kwargs):
        real(self, *args, **kwargs)
        with open(pidfile, "w") as fh:
            fh.write(str(self.pid))
        os.kill(os.getpid(), signal.SIGINT)

    subprocess.Popen._execute_child = execute_child
    hold = [sys.executable, "-I", "-c", "import time; time.sleep(600)"]
    try:
        if which == "start":
            from poisson_prove import _session
            _session.start(hold, stdin=subprocess.DEVNULL)
        elif which == "run":
            from poisson_prove import _session
            _session.run(hold, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
        else:
            from poisson_prove import _where_checks, executor_cloud
            executor_cloud._head_argv = lambda: hold
            _where_checks._probe("aws", "us-east-1")
    except KeyboardInterrupt:
        print(json.dumps({"interrupted": True}))
    else:
        print(json.dumps({"interrupted": False}))
    """
)


def _gone(pid: int, within: float = 30.0) -> bool:
    until = time.time() + within
    while time.time() < until:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("which", ["start", "run", "probe"])
def test_a_ctrl_c_during_the_start_ends_the_child_and_still_interrupts(
    which: str, tmp_path: Path
) -> None:
    pidfile = tmp_path / "child.pid"
    done = subprocess.run(
        [sys.executable, "-c", _DRIVER, str(pidfile), which],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert pidfile.is_file(), done.stderr
    child = int(pidfile.read_text())
    try:
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout.strip().splitlines()[-1]) == {"interrupted": True}
        assert _gone(child), "the child was left running"
    finally:
        try:
            os.killpg(child, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
