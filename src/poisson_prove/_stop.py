"""The stop signals of ``sweep``: SIGINT (Ctrl-C), SIGTERM (``kill``) and SIGHUP (a closed
terminal).

**The command line's handlers.** ``handling()`` installs one handler for the three signals for
as long as the ``sweep`` verb runs, on the main thread only, and only over a default: a process
started with SIGHUP ignored (``nohup``) or SIGINT ignored (a background shell) keeps ignoring it,
and a handler some other code installed is left alone. The Python API installs nothing, with one
exception: a cloud sweep started on the main thread takes a signal whose handler is still Python's
default, so that a caller who installed none has the cluster stopped (``executor_cloud``, with
``counting()``). A caller of ``poisson_prove.core`` keeps every handler it installed, but for the
moment a child process starts (``Held`` below).

A stop signal is an interrupt: the handler raises ``KeyboardInterrupt``, so SIGTERM and SIGHUP
take every path Ctrl-C takes. Three things make that safe around rows that are being kept:

- **The first signal is remembered** (``first_signal``), so the stop's document can name it.
- **Once a sweep's loop has begun, a signal interrupts only a rollout's call.** ``settle()``
  switches the handler to noting; ``arm()`` and ``disarm()`` bracket the one place where raising
  is wanted. Everywhere else the loop asks ``pending()`` at its next boundary. A write is
  therefore never interrupted, and a signal that arrives once nothing is left to run changes
  nothing.
- **An interrupt already on its way is not interrupted again.** While a ``KeyboardInterrupt``
  is being handled or is unwinding through ``finally`` blocks, a further signal is only noted:
  the stop it would ask for is the one in hand. A rollout that caught the interrupt and went on
  is interrupted again by the next signal.

**While a child starts.** ``Held`` sets the three signals aside while a process is forked or
started: Python never raises what a handler raises inside ``os.fork()``, and ``subprocess.Popen``
waits on a pipe after its child exists, so an interrupt taken there is dropped or leaves a child
nobody holds. ``release()`` puts the handlers back and delivers the first signal that came, as
itself, from inside the caller's ``try`` whose ``finally`` ends the child. It works with or
without the command line's handlers: any handler Python can call is set aside.
"""

from __future__ import annotations

import contextlib
import os
import signal
import sys
import threading
from collections.abc import Iterator
from types import FrameType
from typing import Any

#: The stop signals this platform has. Windows has no SIGHUP, and its SIGTERM ends a process
#: without running a handler, so there only Ctrl-C is taken.
SIGNALS: tuple[int, ...] = tuple(
    getattr(signal, name)
    for name in (("SIGINT",) if os.name == "nt" else ("SIGINT", "SIGTERM", "SIGHUP"))
    if hasattr(signal, name)
)


class _State:
    """What the command line's handler has seen and how it answers the next signal."""

    def __init__(self) -> None:
        self.active = False
        self.first: int | None = None
        self.count = 0
        self.settled = False
        self.armed = False


_state = _State()


def in_flight() -> tuple[BaseException, ...]:
    """The exceptions this thread is handling now, with those each was raised while handling: for
    a sweep to set aside, as they are its caller's, not its own (``interrupts(outer=...)``)."""
    found: list[BaseException] = []
    stack: list[BaseException | None] = [sys.exc_info()[1]]
    while stack:
        exc = stack.pop()
        if exc is None or any(exc is old for old in found):
            continue
        found.append(exc)
        stack += [exc.__cause__, exc.__context__]
    return tuple(found)


def _interrupt_in_flight(outer: tuple[BaseException, ...] = ()) -> bool:
    """Whether this thread is handling a ``KeyboardInterrupt`` now: in an ``except`` block for
    it, or in a ``finally`` or ``__exit__`` it is unwinding through, or for an exception raised
    while one was. ``outer``'s exceptions, and those they were raised while handling, are left
    out: an interrupt the caller was handling when the sweep began is not the sweep's."""
    seen: set[int] = set()
    stack: list[BaseException | None] = [sys.exc_info()[1]]
    while stack:
        exc = stack.pop()
        if exc is None or id(exc) in seen or any(exc is old for old in outer):
            continue
        seen.add(id(exc))
        if isinstance(exc, KeyboardInterrupt):
            return True
        stack += [exc.__cause__, exc.__context__]
    return False


def answering(outer: tuple[BaseException, ...] = ()) -> bool:
    """Whether an interrupt of this sweep is being answered now, ``outer``'s left out: the one a
    handler raised, or the one the sweep raised itself for a signal noted while rows were
    written."""
    return _interrupt_in_flight(outer)


def interrupts(outer: tuple[BaseException, ...] = ()) -> bool:
    """Whether a stop signal taken now interrupts the sweep. It does not while rows are written,
    nor once the sweep has settled (outside ``arm()`` and ``disarm()``), nor while an earlier
    interrupt is being answered: there it is only noted. ``outer`` is what the caller was
    handling when the sweep began (``in_flight()``), which does not count as an interrupt."""
    state = _state
    return not (state.settled and not state.armed) and not _interrupt_in_flight(outer)


def _handler(signum: int, frame: FrameType | None) -> None:
    note(signum)
    if interrupts():
        raise KeyboardInterrupt


def takes(sig: int) -> bool:
    """Whether ``sig`` is the command line's to answer now: its handler is the one installed. False
    under the Python API, where the caller's handlers stand, and for a signal that is ignored."""
    return signal.getsignal(sig) is _handler


def is_default(sig: int) -> bool:
    """Whether ``sig``'s handler is still Python's own: ``SIG_DFL``, or for SIGINT the handler that
    raises ``KeyboardInterrupt``. A caller of the Python API who installed none has these; an
    ignored signal is not one of them."""
    default = signal.default_int_handler if sig == signal.SIGINT else signal.SIG_DFL
    return signal.getsignal(sig) is default


@contextlib.contextmanager
def counting() -> Iterator[None]:
    """Stop signals are counted for the block (``note``, ``pending``, ``first_signal``), as under
    the command line's handlers, with no handler installed: for a handler that takes them on
    the command line's behalf where it has none (a cloud sweep's, over Python's defaults). Off
    the main thread, or inside ``handling()`` or another ``counting()``, it changes nothing."""
    state = _state
    if state.active or threading.current_thread() is not threading.main_thread():
        yield
        return
    state.first, state.count, state.settled, state.armed = None, 0, False, False
    state.active = True
    try:
        yield
    finally:
        state.active = False
        state.settled = state.armed = False


@contextlib.contextmanager
def handling() -> Iterator[None]:
    """The command line's handlers, for the block. Off the main thread, or inside another
    ``handling()``, nothing is installed."""
    if _state.active or threading.current_thread() is not threading.main_thread():
        yield
        return
    replaced: dict[int, Any] = {}
    with counting():
        try:
            for sig in SIGNALS:
                if is_default(sig):
                    replaced[sig] = signal.signal(sig, _handler)
            yield
        finally:
            for sig, previous in replaced.items():
                signal.signal(sig, previous)


def note(signum: int) -> None:
    """Record a stop signal some other handler took (the cloud backend's, a held one)."""
    state = _state
    if not state.active:
        return
    if state.first is None:
        state.first = signum
    state.count += 1


def first_signal() -> str | None:
    """The name of the first stop signal the command took, or None when none came."""
    if not _state.active or _state.first is None:
        return None
    return signal.Signals(_state.first).name


def count() -> int:
    """How many stop signals the command has taken; 0 without the command line's handlers."""
    return _state.count if _state.active else 0


def pending() -> bool:
    """Whether a stop signal has come. Always False without the command line's handlers."""
    return _state.active and _state.count > 0


def settle() -> None:
    """From here a stop signal is only noted, except between ``arm()`` and ``disarm()``."""
    _state.settled = True


def arm() -> None:
    """A stop signal interrupts from here, until ``disarm()``."""
    _state.armed = True


def disarm() -> None:
    _state.armed = False


@contextlib.contextmanager
def writing() -> Iterator[None]:
    """A stop signal that comes inside the block is only noted; the caller asks ``count()`` or
    ``pending()`` afterwards."""
    state = _state
    settled, armed = state.settled, state.armed
    state.settled, state.armed = True, False
    try:
        yield
    finally:
        state.settled, state.armed = settled, armed


class Held:
    """The stop signals set aside from construction until ``release()``. Only on the main
    thread, and only a handler Python can call: an ignored signal stays ignored, and a signal
    at its default (no handler of the command line's, as under the Python API) keeps it."""

    def __init__(self) -> None:
        self.previous: dict[int, Any] = {}
        self.noted: list[int] = []
        if threading.current_thread() is not threading.main_thread():
            return
        for sig in SIGNALS:
            previous = signal.getsignal(sig)
            if callable(previous):
                self.previous[sig] = previous
                signal.signal(sig, self._note)

    def _note(self, signum: int, frame: FrameType | None) -> None:
        self.noted.append(signum)

    def release(self, *, deliver: bool = True) -> None:
        """Put the handlers back. With ``deliver`` the first signal that came meanwhile is
        raised again as itself, so the handler in place sees the signal that came; without, the
        signals are recorded and nothing is raised."""
        previous, self.previous = self.previous, {}
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        noted, self.noted = self.noted, []
        if not noted:
            return
        if deliver:
            for signum in noted[1:]:
                note(signum)
            signal.raise_signal(noted[0])
        else:
            for signum in noted:
                note(signum)


def in_child(*, own_session: bool) -> None:
    """Called first in a process forked to run one rollout or one capture check. The handlers
    it was forked with are its parent's: each goes back to its default, so the parent can end
    this process with SIGTERM. With ``own_session`` the process leaves its parent's session and
    process group, so a signal sent to the sweep's group does not reach it and the parent can
    end it together with everything it starts."""
    _state.active = False
    # The session first: until the handlers below are put back, a signal sent to the sweep's
    # group that still reaches this process is only noted by the handler it was forked with.
    if own_session and hasattr(os, "setsid"):
        with contextlib.suppress(OSError):
            os.setsid()
    for sig in SIGNALS:
        if callable(signal.getsignal(sig)):
            default = signal.default_int_handler if sig == signal.SIGINT else signal.SIG_DFL
            signal.signal(sig, default)
