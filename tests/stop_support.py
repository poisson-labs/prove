"""What the stop tests share: ``poisson-prove`` as a child process that a test signals, a target
whose result depends only on ``(cfg, seed)``, and the hooks that put a signal at an exact point.

**The child.** ``python -m poisson_prove ARGV`` in a session of its own, with SIGINT, SIGTERM and
SIGHUP at their defaults unless a test asks for one ignored (a test run started from a background
shell or under ``nohup`` would otherwise hand down an ignored signal). Stdout and stderr go to
files, so nothing blocks on a pipe. ``Child.alive_after`` says whether any process the command
forked is still running once it has exited: the command is handed the writing end of a pipe, every
forked child inherits it, and the reading end reaches end-of-file only when the last holder is gone.

**The target** (``TARGET``) counts its calls in a file, since a rollout may run in a process of its
own, and is steered by environment variables, so one file serves every test:

- ``HOLD_AT=n``: call ``n`` writes its pid to ``marker.txt`` and then holds as ``HOLD_HOW`` says:
  ``sleep`` (ten minutes, in short steps), ``swallow`` (catches whatever interrupts the sleep and
  returns an Episode), ``wrap`` (turns it into a ``RuntimeError``), ``release`` (returns once the
  file ``release`` exists), ``spawn`` (starts ``sleep 600``, writes that pid to ``spawned.txt``,
  sleeps).
- ``SIGNAL_AT=n:SIGNAME``: call ``n`` sends the signal to its own process, then sleeps
  ``SIGNAL_THEN`` seconds (default 2) and returns its Episode.
- ``ERR_AT=3,5``: those calls raise ``ValueError``. ``EXIT_AT=n:code``: ``sys.exit``.
  ``OSEXIT_AT=n:code``: ``os._exit``. ``KILL_AT=n``: SIGKILL at its own pid. ``RAISE_AT=n``: raises
  ``KeyboardInterrupt`` itself, with no signal sent.
- ``SPAN=1``: the holding call first opens and ends one span, ``before-the-hold``.
- ``RECORD=1``: the holding call first writes the handlers it sees for the three signals to
  ``handlers.txt`` and installs a SIGINT handler of its own that appends to ``received.txt``.
- ``TAKE=SIGNAME``: the holding call sends the signal to its own process once its marker is
  written, from inside one instruction that is not a call. Python runs a handler only at certain
  points between instructions (after a call returns, at a loop's jump back), so the handler has
  not run when the hold begins: where a signal sent from outside lands when it arrives in the
  instant before a rollout blocks.

**The hooks** (``at_import``) run when the target is imported by the sweeping process. They wrap
public seams only: ``Store.append``, ``Store.mark_complete``, ``Store.tally``, ``json.dumps`` and
the opening of a run's ``events.jsonl``. Each sends a signal to its own process at one point (the
handler runs before the next line does, so nothing is timed) or raises, once, and writes a line to
``fired.txt`` so a test can tell the point was reached. ``LAUNCH`` runs a hooks file in the command's
own process for the cases where the target is imported only by a child (a dry run, ``--try``).
"""

from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
WAIT_S = 120.0
SIGNALS = {"SIGINT": signal.SIGINT, "SIGTERM": signal.SIGTERM, "SIGHUP": signal.SIGHUP}
#: The codes ``sweep`` may end with; a process that dies of a signal reads as a negative code.
CODES = {0, 1, 2, 3, 130}

TARGET = '''\
import os, signal, subprocess, sys, time
from poisson_prove.episode import Episode

HERE = os.path.dirname(os.path.abspath(__file__))
PID = os.getpid()


def _path(name):
    return os.path.join(HERE, name)


def _note(name, text):
    with open(_path(name), "a") as fh:
        fh.write(text + "\\n")


def _calls():
    _note("count.txt", ".")
    with open(_path("count.txt")) as fh:
        return len(fh.read().split())


def _at(name):
    value = os.environ.get(name, "")
    number, _, rest = value.partition(":")
    return (int(number), rest) if number else (0, "")


def episode(cfg, seed):
    """The same Episode for the same (cfg, seed), whatever process or call it is made in."""
    outcome = ("completed", "abandoned", "escalated")[seed % 3]
    return Episode(outcome=outcome, t=float(seed % 7 + 1), horizon=10.0)


def _record():
    names = {signal.SIG_DFL: "default", signal.SIG_IGN: "ignored"}
    seen = [names.get(signal.getsignal(s), "handler") for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)]
    _note("handlers.txt", " ".join(seen))
    try:
        signal.signal(signal.SIGINT, lambda signum, frame: _note("received.txt", "SIGINT"))
    except ValueError:
        pass  # not the main thread: nothing to install


_TAKE = None
if os.environ.get("TAKE"):
    import ctypes, functools

    class _Take:
        """``-_TAKE`` sends this process the signal ``TAKE`` names from inside the one
        instruction, so no handler has run when the next statement starts."""

        __neg__ = staticmethod(
            functools.partial(getattr(ctypes.CDLL(None), "raise"), int(getattr(signal, os.environ["TAKE"])))
        )

    _TAKE = _Take()


def _sleep(seconds=600.0):
    """Sleep in short steps. A signal that Python has taken but whose handler has not yet run
    when a sleep begins is acted on only when that sleep returns: at the next step, a twentieth
    of a second later, where one long sleep would run to its end."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        time.sleep(0.05)


def _hold(cfg, seed):
    how = os.environ.get("HOLD_HOW", "sleep")
    if os.environ.get("RECORD"):
        _record()
    if os.environ.get("SPAN"):
        from opentelemetry import trace

        with trace.get_tracer("held").start_as_current_span("before-the-hold"):
            pass
    if how == "spawn":
        child = subprocess.Popen(["sleep", "600"])
        _note("spawned.txt", str(child.pid))
    _note("marker.txt", str(os.getpid()))
    take = _TAKE
    if take is not None:
        -take
    if how == "release":
        while not os.path.exists(_path("release")):
            time.sleep(0.02)
        return episode(cfg, seed)
    if how == "swallow":
        try:
            _sleep()
        except BaseException:
            pass
        return episode(cfg, seed)
    if how == "wrap":
        try:
            _sleep()
        except BaseException as exc:
            raise RuntimeError("the rollout turned its interrupt into this") from exc
    _sleep()
    return episode(cfg, seed)

{at_import}

def rollout(cfg, seed):
    n = _calls()
    if n == _at("HOLD_AT")[0]:
        return _hold(cfg, seed)
    at, name = _at("SIGNAL_AT")
    if n == at:
        _note("marker.txt", str(os.getpid()))
        os.kill(os.getpid(), getattr(signal, name))
        time.sleep(float(os.environ.get("SIGNAL_THEN", "2")))
        return episode(cfg, seed)
    if str(n) in os.environ.get("ERR_AT", "").split(","):
        raise ValueError("this rollout raises")
    at, code = _at("EXIT_AT")
    if n == at:
        sys.exit(int(code))
    at, code = _at("OSEXIT_AT")
    if n == at:
        os._exit(int(code))
    if n == _at("KILL_AT")[0]:
        os.kill(os.getpid(), signal.SIGKILL)
    if n == _at("RAISE_AT")[0]:
        raise KeyboardInterrupt
    return episode(cfg, seed)
'''

#: ``Store.append`` wrapped. ``APPEND=WHEN:WHAT[:SIGNAME]``. WHEN is a call number, ``last`` (the
#: append that holds the sweep's last rollout, ``TOTAL`` rows in all) or ``stop`` (the first append
#: after the target sent a signal from a rollout). WHAT is ``signal-before`` or ``signal-after``
#: (the signal is sent to this process before or after the rows are written), ``known`` or
#: ``unexpected`` (the write raises a ``StoreError`` or a ``RuntimeError`` and writes nothing),
#: ``known-after`` (the rows are written and then the ``StoreError`` is raised, as when the failure
#: comes after the part is in place) or ``known-next`` (``known``, carrying a command to run next).
#: Every call is logged to ``appends.txt``.
HOOK_APPEND = '''
from poisson_prove import store as _store

_real_append = _store.Store.append
_state = {"calls": 0, "rows": 0, "fired": False}


def _append(self, run_id, records):
    records = list(records)
    if os.getpid() != PID:
        return _real_append(self, run_id, records)
    _state["calls"] += 1
    _note("appends.txt", f"{_state['calls']} {len(records)}")
    when, what, name = (os.environ.get("APPEND", "::") + "::").split(":")[:3]
    last = _state["rows"] + len(records) >= int(os.environ.get("TOTAL", "0") or 0)
    hit = not _state["fired"] and (
        when == str(_state["calls"])
        or (when == "last" and last)
        or (when == "stop" and os.path.exists(_path("marker.txt")))
    )
    _state["rows"] += len(records)
    if not hit:
        return _real_append(self, run_id, records)
    _state["fired"] = True
    _note("fired.txt", f"append {what}")
    if what == "signal-before":
        os.kill(os.getpid(), getattr(signal, name))
        return _real_append(self, run_id, records)
    if what == "signal-after":
        written = _real_append(self, run_id, records)
        os.kill(os.getpid(), getattr(signal, name))
        return written
    if what == "unexpected":
        raise RuntimeError("the store broke in a way nobody expected")
    if what == "known-after":
        _real_append(self, run_id, records)
    error = _store.StoreError("the disk the store is on is full")
    if what == "known-next":
        error.nexts = ["df -h"]
    raise error


_store.Store.append = _append
'''

#: A signal sent to this process once the run is marked complete. ``AFTER=POINT:SIGNAME``; POINT is
#: ``marked`` (as ``Store.mark_complete`` returns), ``facts`` (the first ``Store.tally`` of the
#: complete run), ``finished`` (as the ``finished`` line goes into ``events.jsonl``) or ``printing``
#: (as the ``done`` document is turned into text).
HOOK_AFTER = '''
import builtins, io, json
from poisson_prove import store as _store_after

_point, _, _signame = os.environ.get("AFTER", ":").partition(":")
_after = {"fired": False}


def _fire(point):
    if _point == point and not _after["fired"] and os.getpid() == PID:
        _after["fired"] = True
        _note("fired.txt", f"after {point}")
        os.kill(os.getpid(), getattr(signal, _signame))


_real_mark = _store_after.Store.mark_complete
_real_tally = _store_after.Store.tally
_real_dumps = json.dumps


def _mark(self, run_id):
    done = _real_mark(self, run_id)
    _fire("marked")
    return done


def _tally(self, run_id):
    if self.manifest(run_id).status == "complete":
        _fire("facts")
    return _real_tally(self, run_id)


def _dumps(obj, *args, **kwargs):
    if isinstance(obj, dict) and obj.get("verdict") == "done" and "schema" in obj:
        _fire("printing")
    return _real_dumps(obj, *args, **kwargs)


_store_after.Store.mark_complete = _mark
_store_after.Store.tally = _tally
json.dumps = _dumps
'''

#: A signal sent to this process as one kind of line goes into a run's ``events.jsonl``.
#: ``EVENT=KIND:SIGNAME``; the signal is sent before the line is written.
HOOK_EVENT = '''
import builtins, io

_kind, _, _event_signal = os.environ.get("EVENT", ":").partition(":")
_real_open = io.open
_event = {"fired": False}


class _Watched:
    def __init__(self, fh):
        self._fh = fh

    def write(self, text):
        if f'"{_kind}"' in text and not _event["fired"] and os.getpid() == PID:
            _event["fired"] = True
            _note("fired.txt", f"event {_kind}")
            os.kill(os.getpid(), getattr(signal, _event_signal))
        return self._fh.write(text)

    def __enter__(self):
        self._fh.__enter__()
        return self

    def __exit__(self, *exc):
        return self._fh.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self._fh, name)


def _open(file, mode="r", *args, **kwargs):
    fh = _real_open(file, mode, *args, **kwargs)
    if _kind and str(file).endswith("events.jsonl") and "a" in mode and "b" not in mode:
        return _Watched(fh)
    return fh


io.open = builtins.open = _open
'''

#: A signal sent to this process while it starts a rollout's process: from an after-fork callback
#: (where Python never raises what a handler raises), or once the child exists and before the start
#: returns. ``STARTING=WHERE:SIGNAME``, WHERE ``inside`` or ``after``. Sent once.
HOOK_FORK = '''
import multiprocessing.context as _mpc

_where, _, _fork_signal = os.environ.get("STARTING", ":").partition(":")
_fork = {"fired": False}


def _send_once():
    if not _fork["fired"] and os.getpid() == PID:
        _fork["fired"] = True
        _note("fired.txt", f"starting {_where}")
        os.kill(os.getpid(), getattr(signal, _fork_signal))


if _where == "inside":
    os.register_at_fork(after_in_parent=_send_once)
elif _where == "after":
    _real_start = _mpc.ForkProcess.start

    def _start(self):
        _real_start(self)
        _send_once()

    _mpc.ForkProcess.start = _start
'''

#: ``Store.create_run`` raises something nobody expected: the plan is made and no run is written.
HOOK_CREATE = '''
from poisson_prove import store as _store_create


def _create(self, *args, **kwargs):
    raise RuntimeError("the store broke before the run was written")


_store_create.Store.create_run = _create
'''

#: Run in the command's own process by ``LAUNCH``: the core's ``plan`` (``BREAK=plan``) or its one
#: trial call (``BREAK=try``) raises something nobody expected.
HOOKS_BREAK = '''
import os
import poisson_prove.core as core

_name = {"plan": "plan", "try": "try_once"}[os.environ["BREAK"]]


def _broken(*args, **kwargs):
    raise RuntimeError("the core broke in a way nobody expected")


setattr(core, _name, _broken)
'''

#: Run in the command's own process by ``LAUNCH``: a signal sent to this process once a child it
#: starts with ``subprocess`` exists and before the start returns. ``STARTING=popen:SIGNAME``. The
#: child's pid goes to ``started.txt`` in the working folder first.
HOOKS_POPEN = '''
import os, signal, subprocess

_PID = os.getpid()
_signame = os.environ["STARTING"].partition(":")[2]
_real_execute = subprocess.Popen._execute_child
_sent = {"fired": False}


def _execute(self, *args, **kwargs):
    _real_execute(self, *args, **kwargs)
    if not _sent["fired"] and os.getpid() == _PID:
        _sent["fired"] = True
        with open("started.txt", "a") as fh:
            fh.write(f"{self.pid}\\n")
        with open("fired.txt", "a") as fh:
            fh.write("starting popen\\n")
        os.kill(os.getpid(), getattr(signal, _signame))


subprocess.Popen._execute_child = _execute
'''

#: Run in the command's own process by ``LAUNCH``: the signal ``TAKEN=SIGNAME`` is taken in the
#: instant after a ``Popen``'s wait or poll takes the ``Popen``'s own lock and before the ``try``
#: that releases it, once the target holds (``marker.txt`` names a process). ``raise_signal`` runs
#: the handler before it returns, so the handler's interrupt leaves that lock held, as a signal
#: arriving in that instant does. Once only; ``fired.txt`` says it was reached.
HOOKS_WAIT_LOCK = '''
import os, signal, subprocess

_PID = os.getpid()
_signame = os.environ["TAKEN"]
_real_init = subprocess.Popen.__init__
_sent = {"fired": False}


def _holds():
    try:
        with open("marker.txt") as fh:
            return fh.read().strip() != ""
    except OSError:
        return False


class _Lock:
    def __init__(self, real):
        self.real = real

    def acquire(self, blocking=True, timeout=-1):
        got = self.real.acquire(blocking, timeout)
        if got and not blocking and not _sent["fired"] and _holds():
            _sent["fired"] = True
            with open("fired.txt", "a") as fh:
                fh.write("lock taken\\n")
            signal.raise_signal(getattr(signal, _signame))
        return got

    def release(self):
        self.real.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


def _init(self, *args, **kwargs):
    _real_init(self, *args, **kwargs)
    if os.getpid() == _PID:
        self._waitpid_lock = _Lock(self._waitpid_lock)


subprocess.Popen.__init__ = _init
'''

#: ``python -c LAUNCH HOOKS.py ARGV``: the hooks file runs first, then the command's own entry point.
LAUNCH = (
    "import runpy, sys\n"
    "hooks = sys.argv[1]\n"
    "sys.argv = ['poisson-prove', *sys.argv[2:]]\n"
    "runpy.run_path(hooks)\n"
    "from poisson_prove._start import main\n"
    "sys.exit(main())\n"
)

#: A stand-in for Modal's client, a package on the child's path. ``map`` runs Prove's container
#: function on each item in this process, in order. ``run`` does what Modal's own does with an
#: interrupt raised inside it: it stops the app and returns without raising it again.
FAKE_MODAL = '''\
import contextlib, types


class _Image:
    def __getattr__(self, name):
        return lambda *args, **kwargs: self


class _Function:
    def __init__(self, fn):
        self.fn = fn

    def map(self, items, **kwargs):
        for item in items:
            yield self.fn(item)


class App:
    def __init__(self, *args, **kwargs):
        pass

    def function(self, **kwargs):
        return _Function

    @contextlib.contextmanager
    def run(self):
        try:
            yield self
        except KeyboardInterrupt:
            return


Image = types.SimpleNamespace(debian_slim=lambda *a, **k: _Image(), from_dockerfile=lambda *a, **k: _Image())
Secret = types.SimpleNamespace(from_name=lambda *a, **k: object())
'''
MODAL_TABLE = '\n[modal]\nconcurrency = 1\nbatch_size = 4\n\n[modal.image]\npython = "3.11"\n'
CAPTURE_TABLE = "\n[capture]\nmax_observation_bytes = 16384\n"

#: An instrumentor a sweep file can name in ``[capture].instrument``: a distribution on the child's
#: path whose entry point runs ``INSTRUMENT`` in the process that installs capture.
DIST_INFO = {
    "METADATA": "Metadata-Version: 2.1\nName: stop-held-instrumentor\nVersion: 0.0.0\n",
    "entry_points.txt": "[opentelemetry_instrumentor]\nheld = stop_held_instrumentor:Held\n",
}
INSTRUMENTOR = '''\
import os, signal, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))


class Held:
    def instrument(self, **kwargs):
        path = os.path.join(HERE, "probe.txt")
        first = not os.path.exists(path)
        with open(path, "a") as fh:
            fh.write(f"{os.getpid()}\\n")
        # Only the first process to install capture, the probe, holds or lingers.
        how = os.environ.get("PROBE", "") if first else ""
        if how == "hold":
            time.sleep(600)
        if how in ("deaf", "silent"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if how == "deaf":
            # Reports, then stays: SIGTERM is ignored and a thread keeps the process from ending.
            threading.Thread(target=time.sleep, args=(600,)).start()
        if how == "silent":
            # Never reports, and SIGTERM is ignored.
            time.sleep(600)
'''


def spec_text(*, replicates: int = 4, cells: Sequence[str] = ("a", "b"), tables: str = "") -> str:
    values = ", ".join(json.dumps(cell) for cell in cells)
    return (
        f'target_id = "stop@v0"\nt_unit = "steps"\nreplicates = {replicates}\n\n'
        f'[axes.cell]\ntype = "categorical"\nvalues = [{values}]\n{tables}'
    )


def folder(
    base: Path,
    *,
    replicates: int = 4,
    cells: Sequence[str] = ("a", "b"),
    tables: str = "",
    at_import: str = "",
    modal: bool = False,
    instrumentor: bool = False,
) -> Path:
    """The sweep's folder: ``prove.toml``, the target ``held.py`` and, when asked, the stand-in for
    Modal's client and the instrumentor. Returns the marker's path."""
    base.mkdir(parents=True, exist_ok=True)
    (base / "held.py").write_text(TARGET.replace("{at_import}", at_import), encoding="utf-8")
    capture = '\n[capture]\nmax_observation_bytes = 16384\ninstrument = ["held"]\n' if instrumentor else ""
    text = spec_text(replicates=replicates, cells=cells, tables=tables + capture + (MODAL_TABLE if modal else ""))
    (base / "prove.toml").write_text(text, encoding="utf-8")
    if modal:
        (base / "modal").mkdir(exist_ok=True)
        (base / "modal" / "__init__.py").write_text(FAKE_MODAL, encoding="utf-8")
    if instrumentor:
        info = base / "stop_held_instrumentor-0.0.0.dist-info"
        info.mkdir(exist_ok=True)
        for name, body in DIST_INFO.items():
            (info / name).write_text(body, encoding="utf-8")
        (base / "stop_held_instrumentor.py").write_text(INSTRUMENTOR, encoding="utf-8")
    return base / "marker.txt"


SWEEP = ("--store", "store", "sweep", "prove.toml", "--target", "held:rollout", "--max-mde", "1", "--yes")


def child_env(base: Path, **more: str) -> dict[str, str]:
    drop = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "PYTHONWARNINGS", "CI", "BROWSER", "PYTHONUNBUFFERED")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    home = base / "home"
    home.mkdir(exist_ok=True)
    env.update(PYTHONPATH=os.pathsep.join([str(SRC), str(base)]), HOME=str(home), NO_COLOR="1",
               PYTHONIOENCODING="utf-8")
    env.update(more)
    return env


class Child:
    """``python -m poisson_prove ARGV`` from ``base``, in a session of its own. ``ignore`` names the
    signals it is started with ignored; ``hooks`` is a file ``LAUNCH`` runs in the command's process
    first."""

    def __init__(self, base: Path, argv: Sequence[str], *, ignore: Sequence[str] = (),
                 hooks: Path | None = None, **env: str) -> None:
        self.base = base
        self.out_path, self.err_path = base / "stdout.txt", base / "stderr.txt"
        self.alive_r, alive_w = os.pipe()
        ignored = [SIGNALS[name] for name in ignore]

        def dispositions() -> None:
            for sig in SIGNALS.values():
                signal.signal(sig, signal.SIG_IGN if sig in ignored else signal.SIG_DFL)

        command = [sys.executable, "-m", "poisson_prove", *argv]
        if hooks is not None:
            command = [sys.executable, "-c", LAUNCH, str(hooks), *argv]
        with self.out_path.open("wb") as out, self.err_path.open("wb") as err:
            self.proc = subprocess.Popen(
                command, cwd=base, env=child_env(base, **env), stdin=subprocess.DEVNULL, stdout=out,
                stderr=err, start_new_session=True, preexec_fn=dispositions, pass_fds=(alive_w,),
            )
        os.close(alive_w)

    def until(self, ready: Callable[[], bool], what: str) -> None:
        deadline = time.monotonic() + WAIT_S
        while not ready():
            if self.proc.poll() is not None:
                raise AssertionError(f"the command ended ({self.proc.returncode}) before {what}: {self.report()}")
            if time.monotonic() > deadline:
                self.kill()
                raise AssertionError(f"timed out waiting for {what}: {self.report()}")
            time.sleep(0.01)

    def held(self, marker: Path | None = None) -> None:
        """Wait until the target holds: its marker names a process."""
        path = self.base / "marker.txt" if marker is None else marker
        self.until(lambda: path.exists() and path.read_text(encoding="utf-8").strip() != "", f"{path.name}")

    def send(self, name: str) -> None:
        self.proc.send_signal(SIGNALS[name])

    def send_group(self, name: str) -> None:
        """As a terminal does: to every process of the command's own group."""
        os.killpg(self.proc.pid, SIGNALS[name])

    def kill(self) -> None:
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def finish(self, timeout: float = WAIT_S) -> int:
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.kill()
            self.proc.wait()
            raise AssertionError(f"the command did not end within {timeout} s: {self.report()}") from None

    def alive_after(self, grace: float = 3.0) -> bool:
        """Whether a process the command forked still runs ``grace`` seconds after it exited."""
        ready, _, _ = select.select([self.alive_r], [], [], grace)
        gone = bool(ready) and os.read(self.alive_r, 1) == b""
        os.close(self.alive_r)
        self.alive_r = -1
        return not gone

    @property
    def stdout(self) -> str:
        return self.out_path.read_text(encoding="utf-8", errors="replace")

    @property
    def stderr(self) -> str:
        return self.err_path.read_text(encoding="utf-8", errors="replace")

    def document(self) -> dict[str, Any]:
        """Stdout as exactly one JSON document."""
        text = self.stdout
        assert text.strip(), f"stdout is empty: {self.report()}"
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"stdout is not one JSON document ({exc}): {self.report()}") from None
        assert isinstance(doc, dict), doc
        return doc

    def error_lines(self) -> list[str]:
        return [line for line in self.stderr.splitlines() if line.startswith("error:")]

    def report(self) -> str:
        return f"stdout {self.stdout[-800:]!r}; stderr {self.stderr[-1500:]!r}"


def run(base: Path, argv: Sequence[str], *, timeout: float = WAIT_S, **kwargs: Any) -> tuple[int, Child]:
    """The command run to its end with nothing sent to it."""
    child = Child(base, argv, **kwargs)
    return child.finish(timeout), child


def stop(base: Path, argv: Sequence[str], signame: str, **kwargs: Any) -> tuple[int, Child]:
    """The command started, signalled once its target holds, and waited for; whatever the target
    left running is ended afterwards."""
    child = Child(base, argv, **kwargs)
    try:
        child.held()
        child.send(signame)
        return child.finish(), child
    finally:
        reap(base)


def pids(base: Path, name: str = "marker.txt") -> list[int]:
    path = base / name
    if not path.exists():
        return []
    return [int(word) for word in path.read_text(encoding="utf-8").split()]


def running(pid: int) -> bool:
    """Whether the process is still running (a process that ended and is not yet reaped is not)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    done = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(done.stdout.strip()) and not done.stdout.strip().startswith("Z")


def gone(pid: int, within: float = 3.0) -> bool:
    deadline = time.monotonic() + within
    while running(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


def reap(base: Path) -> None:
    """End anything a holding target left behind."""
    for name in ("marker.txt", "spawned.txt", "probe.txt", "started.txt"):
        for pid in pids(base, name):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def fired(base: Path) -> list[str]:
    path = base / "fired.txt"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def appends(base: Path) -> list[tuple[int, int]]:
    """Every ``Store.append`` the sweeping process made: its number and its rows."""
    path = base / "appends.txt"
    if not path.exists():
        return []
    return [(int(a), int(b)) for a, b in (line.split() for line in path.read_text(encoding="utf-8").splitlines())]


def the_store(base: Path) -> Any:
    from poisson_prove.store import Store

    return Store(base / "store")


def run_ids(base: Path) -> list[str]:
    store = base / "store"
    if not store.is_dir():
        return []
    return sorted(p.name for p in store.iterdir() if (p / "manifest.json").is_file())


def events(base: Path, run_id: str) -> list[dict[str, Any]]:
    """The run's ``events.jsonl``, whole lines only. No file is an empty list."""
    path = base / "store" / run_id / "events.jsonl"
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def kinds(base: Path, run_id: str) -> list[str]:
    return [event["kind"] for event in events(base, run_id)]


def rows(base: Path, run_id: str) -> Any:
    return the_store(base).read(run_id)


def manifest_file(base: Path, run_id: str) -> Mapping[str, Any]:
    text = (base / "store" / run_id / "manifest.json").read_text(encoding="utf-8")
    loaded: Mapping[str, Any] = json.loads(text)
    return loaded
