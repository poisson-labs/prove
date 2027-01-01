"""Every stop signal that comes while a child process starts reaches its handler.

While Prove starts a child, SIGINT, SIGTERM and SIGHUP are set aside (``_stop.Held``), so that an
interrupt never leaves a child nobody holds. Once the child is held, each distinct signal that came
is delivered once, in the order they came, to the handler that was in place for it. A handler that
raises does not keep the next one from its signal.

The signals are raised from inside ``Popen()`` just after the child exists, every time, so nothing
here is timed.
"""

from __future__ import annotations

import itertools
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from typing import Any

import pytest

from poisson_prove import _session, _stop, executor

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Windows has one of the three signals")

INT, TERM, HUP = signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)
HOLD = [sys.executable, "-I", "-S", "-c", "import time; time.sleep(600)"]


@pytest.fixture(autouse=True)
def handlers() -> Iterator[None]:
    """Python's own handlers, whatever the run was started with; put back after the test."""
    was = {sig: signal.getsignal(sig) for sig in (INT, TERM, HUP)}
    signal.signal(INT, signal.default_int_handler)
    signal.signal(TERM, signal.SIG_DFL)
    signal.signal(HUP, signal.SIG_DFL)
    try:
        yield
    finally:
        for sig, handler in was.items():
            signal.signal(sig, handler)


class Start:
    """What one ``_session.start`` saw: the child, whether it was held, and the handlers' calls."""

    def __init__(self) -> None:
        self.child: int | None = None
        self.held = False
        self.calls: list[tuple[str, int]] = []
        self.frames: list[Any] = []

    def own(self, tag: str = "own", then: BaseException | None = None) -> Callable[[int, Any], None]:
        def handler(signum: int, frame: Any) -> None:
            assert self.held, "delivered before the child was held"
            self.calls.append((tag, signum))
            self.frames.append(frame)
            if then is not None:
                raise then

        return handler


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Start, Callable[..., subprocess.Popen[Any]]]]:
    """``start(SIGNALS)`` starts a child, with ``SIGNALS`` raised inside ``Popen()`` once it exists."""
    seen = Start()
    real = subprocess.Popen

    class Popen(real):  # type: ignore[type-arg,misc,valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            seen.child = self.pid
            for sig in sending:
                signal.raise_signal(sig)
            seen.held = True

    sending: list[int] = []
    monkeypatch.setattr(subprocess, "Popen", Popen)
    procs: list[subprocess.Popen[Any]] = []

    def go(signals: Sequence[int], argv: Sequence[str] = HOLD) -> subprocess.Popen[Any]:
        sending[:] = signals
        procs.append(_session.start(argv))
        return procs[-1]

    try:
        yield seen, go
    finally:
        for proc in procs:
            _session._end(proc)


def reaped(pid: int | None) -> bool:
    assert pid is not None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_a_callers_handler_gets_its_signal_when_another_signal_came_first(start: Any) -> None:
    """Ctrl-C at Python's default and then SIGTERM, which is the caller's: the interrupt is raised,
    the caller's handler has run, and the child is gone."""
    seen, go = start
    signal.signal(TERM, seen.own())
    with pytest.raises(KeyboardInterrupt):
        go([INT, TERM])
    assert seen.calls == [("own", TERM)]
    assert reaped(seen.child)


@pytest.mark.parametrize("order", list(itertools.permutations((INT, TERM, HUP))), ids=lambda o: "-".join(signal.Signals(s).name for s in o))
def test_each_distinct_signal_is_delivered_once_in_the_order_they_came(start: Any, order: tuple[int, ...]) -> None:
    seen, go = start
    for sig in order:
        signal.signal(sig, seen.own(f"handler {sig}"))
    first, second, third = order
    proc = go([first, second, first, third, second])
    assert seen.calls == [(f"handler {sig}", sig) for sig in order]
    assert all(frame is not None for frame in seen.frames)
    assert proc.poll() is None, "no handler raised, so the child runs on"


@pytest.mark.parametrize("raises", [1, 2, 3], ids=["first", "first two", "all three"])
def test_a_handler_that_raises_does_not_lose_the_signals_after_it(start: Any, raises: int) -> None:
    """Every handler runs, whichever raise. The last exception raised is the one that leaves, with
    the one before it as its context, as when the signals come one after another."""
    seen, go = start
    order = (TERM, HUP, INT)
    errors = [SystemExit(signum) for signum in order]
    for index, sig in enumerate(order):
        signal.signal(sig, seen.own(then=errors[index] if index < raises else None))
    with pytest.raises(SystemExit) as caught:
        go(order)
    assert seen.calls == [("own", sig) for sig in order]
    chain, exc = [], caught.value
    while exc is not None:
        chain.append(exc)
        exc = exc.__context__  # type: ignore[assignment]
    assert chain == errors[:raises][::-1]
    assert reaped(seen.child)


def test_signals_held_while_the_start_itself_fails_are_all_delivered(start: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    seen, _ = start
    seen.held = True
    signal.signal(TERM, seen.own())
    signal.signal(HUP, seen.own())

    def no_child(*args: Any, **kwargs: Any) -> Any:
        signal.raise_signal(HUP)
        signal.raise_signal(TERM)
        raise FileNotFoundError("no such program")

    monkeypatch.setattr(subprocess, "Popen", no_child)
    with pytest.raises(FileNotFoundError):
        _session.start(["nothing"])
    assert seen.calls == [("own", HUP), ("own", TERM)]


def test_the_handler_in_place_as_the_start_began_gets_the_signal(start: Any) -> None:
    """The first handler installs another for the second signal: that signal came before it did."""
    seen, go = start

    def first(signum: int, frame: Any) -> None:
        seen.calls.append(("first", signum))
        signal.signal(TERM, seen.own("installed since"))

    signal.signal(INT, first)
    signal.signal(TERM, seen.own("in place"))
    go([INT, TERM])
    assert seen.calls == [("first", INT), ("in place", TERM)]
    signal.raise_signal(TERM)
    assert seen.calls[-1] == ("installed since", TERM), "what the handler installed stays"


def test_a_signal_is_written_once_to_the_wakeup_descriptor(start: Any) -> None:
    """An ``asyncio`` loop runs a signal's callback for each byte on that descriptor."""
    seen, go = start
    signal.signal(INT, seen.own())
    signal.signal(TERM, seen.own())
    read, write = os.pipe()
    os.set_blocking(read, False)
    os.set_blocking(write, False)
    was = signal.set_wakeup_fd(write)
    try:
        go([INT, TERM])
        written = os.read(read, 64)
    finally:
        signal.set_wakeup_fd(was)
        os.close(read)
        os.close(write)
    assert list(written) == [INT, TERM]


@pytest.mark.parametrize("order", [(INT, TERM), (TERM, INT), (HUP, TERM, INT)], ids=lambda o: "-".join(signal.Signals(s).name for s in o))
def test_the_command_lines_first_signal_is_the_one_that_came_first(start: Any, order: tuple[int, ...]) -> None:
    """All of them are the command line's: one interrupt, the others only noted, and the stop's
    document names the signal that came first."""
    seen, go = start
    with _stop.handling():
        with pytest.raises(KeyboardInterrupt) as caught:
            go(order)
        assert caught.value.__context__ is None
        assert _stop.first_signal() == signal.Signals(order[0]).name
        assert _stop.count() == len(order)
    assert reaped(seen.child)


def test_a_rollouts_process_starts_by_the_same_rule() -> None:
    """A rollout under a time limit has a process of its own, started the same way."""
    seen = Start()
    signal.signal(TERM, seen.own())

    class Proc:
        def start(self) -> None:
            signal.raise_signal(INT)
            signal.raise_signal(TERM)
            seen.held = True

    with pytest.raises(KeyboardInterrupt):
        executor._start_held(Proc())
    assert seen.calls == [("own", TERM)]


# ---------- a signal as the handlers themselves are changed ----------


def in_place() -> list[Any]:
    return [signal.getsignal(sig) for sig in (INT, TERM, HUP)]


@pytest.mark.parametrize("when", ["set aside", "put back"])
def test_a_signal_while_the_handlers_are_changed_leaves_every_handler_as_it_was(
    monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """A signal whose own handler is in place, while the handlers of the others are being set aside
    or put back: it is raised to the caller, none of Prove's handlers stays, and a signal already
    held is delivered."""
    seen = Start()
    seen.held = True
    putting_back = when == "put back"
    own = [
        seen.own("int", SystemExit(130) if putting_back else None),
        seen.own("term", SystemExit(143)),
        seen.own("hup"),
    ]
    for sig, handler in zip((INT, TERM, HUP), own, strict=True):
        signal.signal(sig, handler)
    held = _stop.Held() if putting_back else None
    real = signal.signal

    def install(sig: int, handler: Any) -> Any:
        """As the first of the three is changed: a signal that is held, and one that is not."""
        previous = real(sig, handler)
        monkeypatch.setattr(signal, "signal", real)
        for came in (HUP, INT) if putting_back else (INT, TERM):
            signal.raise_signal(came)
        return previous

    monkeypatch.setattr(signal, "signal", install)
    with pytest.raises(SystemExit) as caught:
        if held is None:
            _stop.Held()
        else:
            held.release()
    assert in_place() == own
    assert caught.value.code == (130 if putting_back else 143)
    assert seen.calls == ([("int", INT), ("hup", HUP)] if putting_back else [("term", TERM), ("int", INT)])


# ---------- once the sweep is on its way out ----------


@pytest.mark.parametrize("then", [None, SystemExit(143)], ids=["returns", "raises"])
def test_a_callers_handler_gets_a_signal_that_came_while_the_last_rows_were_written(then: BaseException | None) -> None:
    seen = Start()
    seen.held = True
    signal.signal(TERM, seen.own(then=then))
    held = _stop.Held()
    signal.raise_signal(INT)
    signal.raise_signal(TERM)
    left: BaseException | None = None
    try:
        held.release(deliver=False)
    except (KeyboardInterrupt, SystemExit) as exc:
        left = exc
    assert left is then, "only what the caller's handler raises leaves"
    assert seen.calls == [("own", TERM)]


def test_the_command_lines_signals_are_only_recorded_while_the_last_rows_are_written() -> None:
    with _stop.handling():
        held = _stop.Held()
        signal.raise_signal(TERM)
        signal.raise_signal(INT)
        try:
            held.release(deliver=False)
        except KeyboardInterrupt:
            pytest.fail("the signals interrupted a sweep already on its way out")
        assert (_stop.first_signal(), _stop.count()) == ("SIGTERM", 2)
