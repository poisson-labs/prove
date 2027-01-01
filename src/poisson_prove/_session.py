"""Starting a child in a session of its own without losing it to a stop signal.

A child started with ``start_new_session=True`` is out of the terminal's process group, so the
terminal's Ctrl-C never reaches it: Prove ends it on an interrupt, and only Prove can. That needs
the child's ``Popen``. ``subprocess.Popen()`` forks and execs the child, then waits on a pipe
until the exec is done; a signal that lands in that wait raises ``KeyboardInterrupt`` out of the
constructor, after the child is running and before any caller holds its ``Popen``. Nothing can
end that child, and Prove leaves it behind. On an idle machine the window is short; on a loaded
one the child can be well into its own work before the parent is scheduled again.

``start`` closes the window: on the main thread the stop signals (SIGINT, SIGTERM and SIGHUP) that
arrive while the child is being started are held until its ``Popen`` is in hand. Each is then
delivered once, in the order they came, to the handler that was in place for it, as if it had
arrived a moment later. When a handler raises, the handlers of the others still run, the child's
session is killed and reaped, and the exception is passed on.
"""

from __future__ import annotations

import os
import signal
import subprocess
from collections.abc import Sequence
from typing import Any

from poisson_prove import _stop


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
    """``subprocess.Popen(argv, start_new_session=True, **kwargs)``, with a stop signal during
    the start delivered only once the child is held; the child is ended when a handler raises."""
    held = _stop.Held()
    proc = None
    try:
        proc = subprocess.Popen(argv, start_new_session=True, **kwargs)
    finally:
        try:
            held.release()
        except BaseException:
            # A signal that came is an interrupt: the child goes before it is passed on.
            if proc is not None:
                _end(proc)
            raise
    return proc


def run(
    argv: Sequence[str], *, timeout: float | None, **kwargs: Any
) -> subprocess.CompletedProcess[Any]:
    """``subprocess.run(argv, start_new_session=True, timeout=timeout, **kwargs)`` through
    ``start``: the child is killed on a timeout, which raises ``TimeoutExpired`` as ``run`` does,
    and on any other exception, an interrupt included. ``input`` is written to the child's
    stdin, as ``subprocess.run`` writes it."""
    if kwargs.pop("capture_output", False):
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    given = kwargs.pop("input", None)
    if given is not None:
        kwargs["stdin"] = subprocess.PIPE
    proc = start(argv, **kwargs)
    with proc:
        try:
            stdout, stderr = proc.communicate(given, timeout=timeout)
        except subprocess.TimeoutExpired:
            _end(proc)
            proc.communicate()
            raise
        except BaseException:
            _end(proc)
            raise
    return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)


def reap(proc: subprocess.Popen[Any]) -> None:
    """Wait for a child Prove has just killed, and record how it ended.

    ``Popen.wait()`` and ``Popen.poll()`` take a lock of the ``Popen``'s own and release it in a
    ``finally`` that begins just after the lock is taken. A stop signal whose handler raises in
    that instant leaves the lock held, and every later ``wait()`` blocks on it for good: a stop
    that came while Prove waited on a child would then never end. So the child is reaped by its
    pid, without that lock. Where there is no ``waitpid`` (Windows) it is ``wait()``."""
    if proc.returncode is not None:
        return
    if os.name != "posix":
        proc.wait()
        return
    try:
        _, status = os.waitpid(proc.pid, 0)
    except ChildProcessError:
        return  # already reaped, by a wait or a poll the interrupt left before it noted the code
    proc.returncode = os.waitstatus_to_exitcode(status)
