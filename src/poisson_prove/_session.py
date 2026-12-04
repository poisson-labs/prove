"""Starting a child in a session of its own without losing it to Ctrl-C.

A child started with ``start_new_session=True`` is out of the terminal's process group, so the
terminal's Ctrl-C never reaches it: Prove ends it on an interrupt, and only Prove can. That needs
the child's ``Popen``. ``subprocess.Popen()`` forks and execs the child, then waits on a pipe
until the exec is done; a SIGINT that lands in that wait raises ``KeyboardInterrupt`` out of the
constructor, after the child is running and before any caller holds its ``Popen``. Nothing can
end that child, and Prove leaves it behind. On an idle machine the window is short; on a loaded
one the child can be well into its own work before the parent is scheduled again.

``start`` closes the window: on the main thread a SIGINT that arrives while the child is being
started is held, the child's session is killed and reaped if one came, and the signal is then
delivered to the handler that was in place, as if it had arrived a moment later.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from collections.abc import Sequence
from typing import Any


def _held_interrupt() -> tuple[list[int], Any] | None:
    """Install a handler that only notes a SIGINT, and return the notes and the handler it
    replaced; None where none can be installed (off the main thread) or none is needed (SIGINT
    ignored)."""
    if threading.current_thread() is not threading.main_thread():
        return None
    previous = signal.getsignal(signal.SIGINT)
    if previous is signal.SIG_IGN or previous is None:
        return None
    caught: list[int] = []
    signal.signal(signal.SIGINT, lambda signum, _frame: caught.append(signum))
    return caught, previous


def _end(proc: subprocess.Popen[Any]) -> None:
    """Kill the child's whole session and reap it."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def start(argv: Sequence[str], **kwargs: Any) -> subprocess.Popen[Any]:
    """``subprocess.Popen(argv, start_new_session=True, **kwargs)``, with a Ctrl-C during the
    start delivered only once the child is held and, then, after it has been ended."""
    held = _held_interrupt()
    proc = None
    try:
        proc = subprocess.Popen(argv, start_new_session=True, **kwargs)
    finally:
        if held is not None:
            signal.signal(signal.SIGINT, held[1])
            if held[0]:
                if proc is not None:
                    _end(proc)
                signal.raise_signal(signal.SIGINT)
    return proc


def run(
    argv: Sequence[str], *, timeout: float | None, **kwargs: Any
) -> subprocess.CompletedProcess[Any]:
    """``subprocess.run(argv, start_new_session=True, timeout=timeout, **kwargs)`` through
    ``start``: the child is killed on a timeout, which raises ``TimeoutExpired`` as ``run`` does,
    and on any other exception, a Ctrl-C included."""
    if kwargs.pop("capture_output", False):
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    proc = start(argv, **kwargs)
    with proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _end(proc)
            proc.communicate()
            raise
        except BaseException:
            _end(proc)
            raise
    return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
