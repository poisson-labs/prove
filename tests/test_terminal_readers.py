"""How the tests read a command back through a pseudo-terminal: the three readers that do it,
held to one rule, the rule ``pf6_support.read_to_end`` carries.

The readers: ``pf6_support.run_pty``, ``test_json_stdout._on_a_pty`` and
``test_pf8_public_hygiene.app_home_screen``.

**The rule.** The reader keeps its own copy of each terminal's far end (the end the child is
given) open from the start until the child has exited. While the child runs, it waits on every
stream with a short ``select`` and reads what is ready; a quiet ``select`` ends nothing. Once the
child has exited, it reads each terminal until a read would block, closes its copies of the far
ends, then reads every terminal and pipe to its end: a terminal ends at ``b""`` or at ``EIO``, a
pipe at ``b""``, and any other ``OSError`` is raised. One deadline covers the whole run. Past it
the child's process group is killed and the reader raises ``AssertionError`` saying ``timed out
after <timeout> s``, with the command's arguments and the name of every stream that had not ended.

**Why.** On macOS the last close of a pseudo-terminal's far end waits about 0.6 s for output not
yet read, then throws it away, and the near end reads as ended. A reader that closes its own copy
at once leaves the child's exit as that last close, so a reader held back on a loaded machine
loses the tail of what the child wrote last; and a reader that stops at a quiet ``select`` once
the child has exited loses whatever was still to read.

**How each case is made to happen.** No sleep decides a pass or a failure. The child is a few
lines of Python: for ``run_pty`` its ``command``, for the other two a stand-in ``poisson_prove``
package put first on the child's path. It and the test wait on each other through files. Inside
this process the test wraps ``os.openpty``, ``os.read``, ``os.close``, ``select.select`` and
``subprocess.Popen`` (``monkeypatch``), each acting only on the terminals and pipes of the run
under test, so the reader can be held back until the child has exited, shown a quiet ``select``
at that moment, or given an error.
"""

from __future__ import annotations

import contextlib
import errno
import os
import re
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import pf6_support
import test_json_stdout as JS
import test_pf1_look as PF1
import test_pf8_public_hygiene as PF8

READERS = ("run_pty", "json_stdout", "pf8_app")

#: The arguments a run is given; the child ignores them, and a timeout must show them.
ARGV = ("first-word", "second-word")

#: How long the test waits for an event the run under test must bring (the child's exit, its
#: process group gone). Reached only when the reader is broken.
PATIENCE = 60.0


def _lines(tag: str, count: int, end: str) -> str:
    """``count`` lines of 64 bytes each, the last one holding ``end``."""
    out = [f"{tag} {i:05d} ".ljust(63, ".") + "\n" for i in range(count - 1)]
    return "".join(out) + end.ljust(63, ".") + "\n"


#: 64 KiB, then a tail of 512 bytes: the tail fits in the terminal's output queue on macOS (about
#: 1,024 characters, each line feed with its carriage return), so writing it never blocks.
BODY = _lines("body", 1024, "body-end")
TAIL = _lines("tail", 8, "tail-end")


def _line_read(end: str) -> re.Pattern[bytes]:
    """The whole line holding ``end``, as a terminal gives it back (one or more ``\\r`` before
    its line feed, or none where the reader took them out)."""
    return re.compile(re.escape(end.encode()) + rb"\.*\r*\n")


# ---------- the wrappers ----------


class Watch:
    """What the wrapped calls saw during one reader's run, and what the test has them do."""

    def __init__(self) -> None:
        #: (controller, far end, the far end's device) of every terminal opened.
        self.terminals: list[tuple[int, int, int]] = []
        self.procs: list[subprocess.Popen[bytes]] = []
        #: The far end the child was given as stdout.
        self.stdout_far: int | None = None
        #: Called before a ``select`` on the run's streams; what it returns, unless None, is the
        #: answer, and the real ``select`` is not called.
        self.on_select: Callable[[], tuple[list[int], list[int], list[int]] | None] | None = None
        #: Called before a read of the run's streams (may raise), and after it with the bytes.
        self.before_read: Callable[[int], None] | None = None
        self.after_read: Callable[[int, bytes], None] | None = None
        #: Each far end closed, with whether the child had exited by then.
        self.closes: list[tuple[int, bool]] = []
        #: Processes the child started that the test must not leave behind.
        self.strays: list[int] = []

    @property
    def proc(self) -> subprocess.Popen[bytes]:
        assert len(self.procs) == 1, f"the reader started {len(self.procs)} processes"
        return self.procs[0]

    def controllers(self) -> set[int]:
        return {c for c, _, _ in self.terminals}

    def far_ends(self) -> set[int]:
        return {f for _, f, _ in self.terminals}

    def stdout_controller(self) -> int:
        found = [c for c, f, _ in self.terminals if f == self.stdout_far]
        assert len(found) == 1, "stdout is not on a terminal"
        return found[0]

    def pipes(self) -> set[int]:
        out = set()
        for p in self.procs:
            for stream in (p.stdout, p.stderr):
                if stream is not None and not stream.closed:
                    out.add(stream.fileno())
        return out

    def ours(self, fds: Any) -> bool:
        wanted = self.controllers() | self.pipes()
        try:
            return any((fd if isinstance(fd, int) else fd.fileno()) in wanted for fd in fds)
        except (TypeError, AttributeError, ValueError):
            return False

    def exited(self) -> bool:
        return bool(self.procs) and self.proc.poll() is not None

    def wait_exit(self) -> None:
        """Wait until the child has exited (an event, not a length of time)."""
        stop = time.monotonic() + PATIENCE
        while not self.exited():
            assert time.monotonic() < stop, "the child did not exit"
            time.sleep(0.002)


@pytest.fixture
def watch(monkeypatch: pytest.MonkeyPatch) -> Iterator[Watch]:
    w = Watch()
    real_openpty, real_select, real_read, real_close = os.openpty, select.select, os.read, os.close
    real_popen = subprocess.Popen

    def openpty() -> tuple[int, int]:
        controller, far = real_openpty()
        w.terminals.append((controller, far, os.fstat(far).st_rdev))
        return controller, far

    class Started(real_popen):  # type: ignore[valid-type,misc]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            w.procs.append(self)
            out = kwargs.get("stdout")
            if isinstance(out, int) and out in w.far_ends():
                w.stdout_far = out

    def select_(rlist: Any, wlist: Any, xlist: Any, *timeout: Any) -> Any:
        if w.on_select is not None and w.ours(rlist):
            answer = w.on_select()
            if answer is not None:
                return answer
        return real_select(rlist, wlist, xlist, *timeout)

    def read(fd: int, n: int) -> bytes:
        mine = fd in w.controllers() or fd in w.pipes()
        if mine and w.before_read is not None:
            w.before_read(fd)
        chunk = real_read(fd, n)
        if mine and w.after_read is not None:
            w.after_read(fd, chunk)
        return chunk

    closed: set[int] = set()

    def close(fd: int) -> None:
        if fd in w.far_ends() and fd not in closed:
            closed.add(fd)
            w.closes.append((fd, w.exited()))
        real_close(fd)

    monkeypatch.setattr(os, "openpty", openpty)
    monkeypatch.setattr(os, "read", read)
    monkeypatch.setattr(os, "close", close)
    monkeypatch.setattr(select, "select", select_)
    monkeypatch.setattr(subprocess, "Popen", Started)
    try:
        yield w
    finally:
        monkeypatch.undo()
        for p in w.procs:
            if p.poll() is None:
                pf6_support.kill_group(p)
                for controller, _, _ in w.terminals:
                    with contextlib.suppress(OSError):
                        os.close(controller)
                p.wait()
            for pid in w.strays:
                try:
                    if os.getpgid(pid) == p.pid:
                        os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


# ---------- the child, and a run through each reader ----------

#: The child's first lines. On a terminal for stdin it turns echo off, so that the ``q`` the app's
#: reader types never comes back as output.
CHILD = """\
import os, sys, time
if os.isatty(0):
    import tty
    tty.setcbreak(0)
def put(data, fd=1):
    data = data.encode() if isinstance(data, str) else data
    while data:
        data = data[os.write(fd, data):]
def wait_for(path):
    while not os.path.exists(path):
        time.sleep(0.002)
"""


def _first_on_path(real: Callable[..., dict[str, str]], stand_in: Path) -> Callable[..., dict[str, str]]:
    def env(*args: Any, **kwargs: Any) -> dict[str, str]:
        made = real(*args, **kwargs)
        made["PYTHONPATH"] = os.pathsep.join([str(stand_in), made["PYTHONPATH"]])
        return made

    return env


def through(reader: str, tmp: Path, monkeypatch: pytest.MonkeyPatch, child: str, *, shown: str = "body-end",
            **how: Any) -> tuple[int | None, str]:
    """``child`` (Python, run after ``CHILD``; the child then exits 0) run by ``reader``: the exit
    code and what the reader returned as the child's stdout. ``shown`` is the text the app's
    reader waits for before it types ``q``; ``how`` goes to ``run_pty``."""
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    source = CHILD + child + "\nos._exit(0)\n"
    if reader == "run_pty":
        r = pf6_support.run_pty(list(ARGV), home=home, cwd=tmp, command=["-c", source], **how)
        return r.code, r.out
    stand_in = tmp / "stand-in"
    package = stand_in / "poisson_prove"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(source, encoding="utf-8")
    if reader == "json_stdout":
        monkeypatch.setattr(JS, "_child_env", _first_on_path(JS._child_env, stand_in))
        code, out, _ = JS._on_a_pty(tmp, list(ARGV), pty_is="stdout")
        return code, out.decode("utf-8", "replace")
    monkeypatch.setattr(PF1, "child_env", _first_on_path(PF1.child_env, stand_in))
    return PF8.app_home_screen(tmp, home, [shown])


def lines(out: str) -> str:
    """What a reader returned, with any run of ``\\r`` before a line feed read as a line feed: on
    macOS, when the ``\\r`` the terminal adds before a line feed takes the last slot of its output
    queue, the kernel writes it twice."""
    return re.sub(r"\r+\n", "\n", out)


def differs(got: str, want: str) -> str:
    """Where ``got`` first parts from ``want``, in a few lines."""
    at = next((i for i, (a, b) in enumerate(zip(got, want, strict=False)) if a != b), min(len(got), len(want)))
    return (f"{len(got)} characters read of {len(want)} written; first difference at {at}: "
            f"read {got[at:at + 70]!r}, written {want[at:at + 70]!r}")


def chain(error: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    e: BaseException | None = error
    while e is not None and id(e) not in seen:
        seen.add(id(e))
        yield e
        e = e.__cause__ or e.__context__


def group_gone(pgid: int, wait: float = 10) -> bool:
    """Whether no process of the group is left, waiting up to ``wait`` seconds for a killed one to
    be reaped. ``killpg(pgid, 0)`` answers ESRCH once no process of the group is left. While a killed
    one waits to be reaped it answers success on Linux, and EPERM on macOS when every process left
    is such a one (the kernel signals no zombie, and finding none to signal in a group that still
    exists is EPERM). Both are waited through; only ESRCH is gone."""
    stop = time.monotonic() + wait
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        if time.monotonic() > stop:
            return False
        time.sleep(0.01)


def is_zombie(pid: int) -> bool:
    """Whether ``pid`` has exited and is not yet reaped: its state in ``/proc`` on Linux, by ``ps``
    elsewhere."""
    if Path("/proc/self/stat").exists():
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        except OSError:
            return False
        return stat.rsplit(")", 1)[1].split()[0] == "Z"
    shown = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=30)
    return shown.stdout.strip().startswith("Z")


@pytest.mark.parametrize(("answers", "gone"), [
    (["eperm", "eperm", "esrch"], True),
    (["alive", "eperm", "alive", "esrch"], True),
    (["eperm"] * 1000, False),
    (["alive"] * 1000, False),
], ids=["eperm-then-esrch", "alive-and-eperm-then-esrch", "eperm-throughout", "alive-throughout"])
def test_group_gone_waits_through_eperm_and_is_gone_only_at_esrch(monkeypatch: pytest.MonkeyPatch, answers: list[str],
                                                                  gone: bool) -> None:
    """``group_gone`` over a scripted ``killpg``: EPERM (macOS, every process left a zombie) and
    success (a process left, or on Linux a zombie) are both waited through; ESRCH is gone; past the
    wait it is not gone."""
    left = list(answers)

    def killpg(pgid: int, sig: int) -> None:
        assert (pgid, sig) == (4242, 0)
        answer = left.pop(0) if len(left) > 1 else left[0]
        if answer == "esrch":
            raise ProcessLookupError(errno.ESRCH, "No such process")
        if answer == "eperm":
            raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(os, "killpg", killpg)
    assert group_gone(4242, wait=0.3) is gone


def test_group_gone_on_a_killed_group_not_yet_reaped_then_reaped() -> None:
    """A real group: a child in a session of its own, killed and not yet reaped. ``killpg(pgid, 0)``
    then answers EPERM on macOS and success on Linux, and ``group_gone`` reads both as not gone;
    once the child is reaped it is gone."""
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
        stop = time.monotonic() + PATIENCE
        while not is_zombie(proc.pid):
            assert time.monotonic() < stop, "the killed child never showed as exited and not reaped"
            time.sleep(0.01)
        if sys.platform == "darwin":
            with pytest.raises(PermissionError):
                os.killpg(proc.pid, 0)
        else:
            os.killpg(proc.pid, 0)
        assert not group_gone(proc.pid, wait=0.2), "a killed child not yet reaped is still in its group"
    finally:
        proc.wait()
    assert group_gone(proc.pid, wait=PATIENCE)


# ---------- the tail written at exit is kept ----------


#: The readers whose child has no controlling terminal. ``run_pty``'s child takes its terminal as
#: its controlling one, and on macOS such a child cannot finish exiting while output it wrote
#: there is unread and the far end is held, so its reader cannot be held until that exit; its tail
#: is kept by ``test_pf6_reader.py``, which holds every wait 1 s instead.
WITHOUT_CONTROLLING_TERMINAL = ("json_stdout", "pf8_app")


@pytest.mark.parametrize("reader", WITHOUT_CONTROLLING_TERMINAL)
def test_the_tail_written_at_exit_is_kept(watch: Watch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: str) -> None:
    """The child writes 64 KiB, which is read; then, with the reader held until the child has
    exited, 512 bytes more, and exits. The held wait then says nothing is ready, as a wait that
    timed out while the reader was not scheduled does, so the reader meets the child's exit with
    the tail still to read. Everything the child wrote is read back."""
    body_read, tail_next, holding = tmp_path / "body-read", tmp_path / "tail-next", tmp_path / "holding"
    got = bytearray()

    def after_read(fd: int, chunk: bytes) -> None:
        if fd == watch.stdout_controller() and not body_read.exists():
            got.extend(chunk)
            if _line_read("body-end").search(got):
                body_read.touch()

    state = {"held": False, "answered": False}

    def on_select() -> tuple[list[int], list[int], list[int]] | None:
        if not state["held"] and tail_next.exists():
            state["held"] = True
            holding.touch()
            watch.wait_exit()
        if state["held"] and not state["answered"]:
            state["answered"] = True
            return [], [], []
        return None

    watch.after_read = after_read
    watch.on_select = on_select
    child = (f"put({BODY!r})\nwait_for({str(body_read)!r})\nopen({str(tail_next)!r}, 'w').close()\n"
             f"wait_for({str(holding)!r})\nput({TAIL!r})\n")
    code, out = through(reader, tmp_path, monkeypatch, child)
    assert state["answered"], "the child never wrote its tail"
    assert code == 0
    assert lines(out) == BODY + TAIL, differs(lines(out), BODY + TAIL)


# ---------- the far end is held while the child runs ----------


@pytest.mark.parametrize("reader", READERS)
def test_the_far_end_is_held_while_the_child_runs(watch: Watch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  reader: str) -> None:
    """While the child waits on a file, this process holds an open descriptor on each terminal's
    far end, and no far end is closed before the child has exited."""
    go = tmp_path / "go"
    held: dict[int, bool] = {}

    def on_select() -> None:
        if not go.exists():
            for _, far, device in watch.terminals:
                try:
                    held[far] = os.fstat(far).st_rdev == device
                except OSError:
                    held[far] = False
            go.touch()
        return None

    watch.on_select = on_select
    code, out = through(reader, tmp_path, monkeypatch, f"wait_for({str(go)!r})\nput('done\\n')\n", shown="done")
    assert code == 0
    assert lines(out) == "done\n", out
    assert held, "the reader never waited while the child ran"
    assert all(held.values()), f"far ends not held while the child ran: {[f for f, h in held.items() if not h]}"
    early = [fd for fd, exited in watch.closes if not exited]
    assert not early, f"far ends closed before the child exited: {early}"


# ---------- only the end ends a terminal ----------


@pytest.mark.parametrize("reader", READERS)
def test_an_error_other_than_eio_is_raised(watch: Watch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: str) -> None:
    """A read of stdout's terminal fails once with ``EBADF``: the reader raises that error (or
    one chained from it) and gives no result."""
    injected = OSError(errno.EBADF, "a read that fails with EBADF")
    state = {"raised": False}

    def before_read(fd: int) -> None:
        if not state["raised"] and fd == watch.stdout_controller():
            state["raised"] = True
            raise injected

    watch.before_read = before_read
    with pytest.raises(OSError) as caught:
        through(reader, tmp_path, monkeypatch, "put('before the error\\n')\n", shown="before")
    assert state["raised"]
    assert any(e is injected for e in chain(caught.value)), f"another error was raised: {caught.value!r}"


# ---------- a timeout is loud, and the group goes ----------


@pytest.mark.parametrize("stdout", ["pty", "pipe"])
def test_a_timeout_names_the_streams_not_ended_and_kills_the_group(watch: Watch, tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
    """Through ``run_pty`` with ``timeout=3``: the child shows some text, starts a process of its
    own that keeps its streams open and blocks, and itself blocks. The reader raises
    ``AssertionError`` within 3 s plus 10 s, whose message says ``timed out after 3`` and holds
    the arguments, the names of the streams that had not ended and the text shown; afterwards no
    process of the child's group is left."""
    pid_file = tmp_path / "grandchild"
    child = ("put('partial text\\n')\n"
             + "if os.fork() == 0:\n"
             + f"    open({str(pid_file) + '.part'!r}, 'w').write(str(os.getpid()))\n"
             + f"    os.rename({str(pid_file) + '.part'!r}, {str(pid_file)!r})\n"
             + "    while True:\n        time.sleep(3600)\n"
             + f"wait_for({str(pid_file)!r})\n"
             + "while True:\n    time.sleep(3600)\n")
    how: dict[str, Any] = {"timeout": 3, "stdout": stdout}
    unended = ["main"] if stdout == "pty" else ["errors", "input", "out-pipe"]
    if stdout == "pipe":
        how["stderr"] = "own"
    started = time.monotonic()
    try:
        with pytest.raises(AssertionError) as caught:
            through("run_pty", tmp_path, monkeypatch, child, **how)
    finally:
        if pid_file.exists():
            watch.strays.append(int(pid_file.read_text()))
    took = time.monotonic() - started
    message = str(caught.value)
    assert "timed out after 3" in message, message[:600]
    assert all(a in message for a in ARGV), message[:600]
    listed = re.search(r"not ended: ([\w, -]*)", message)
    assert listed and sorted(n.strip() for n in listed.group(1).split(",")) == unended, message[:600]
    assert "partial text" in message, message[:2000]
    assert took < 3 + 10, f"raised after {took:.1f} s"
    assert group_gone(watch.proc.pid), "a process of the child's group is still alive"
