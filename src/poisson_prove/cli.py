"""The command line, a face over the core.

Ten verbs: ``init`` writes a sweep spec, ``prove.toml``, and nothing else; ``sweep`` runs a plan
on a backend after showing the plan and asking; ``diff``, ``report``, ``check`` and ``serve``
operate on stored runs; ``inspect`` prints the ``(config, seed)`` pairs behind an event plus a
reproduction snippet; ``runs`` lists the store; ``paired`` asserts that a declaration's arms were
the same request replayed and writes the paired-replay files; ``ui`` builds the static dashboard
over the store. ``report`` and ``serve`` save the comparison they show into the store, ``diff``
and ``check`` save theirs with ``--save``. ``serve`` is the one verb that binds a socket: a
loopback listener holding one page built before the bind, which dies with the process.

This module computes nothing and decides nothing: it parses arguments, calls the core
(``poisson_prove.core``), and renders what comes back with the shared formatting. Every number it
prints is a field on a result object, spelled the way every Poisson Labs tool spells it: the look.

**The look, in one paragraph.** The first line a verb prints is its verdict: a lowercase word,
two spaces, one sentence; detail follows as indented ``label  value`` lines or as a report
after one blank line. A problem is one ``error:`` line on stderr followed only by ``  next:``
lines naming the exact command to run; a warning Prove raises is one ``note:`` line. Exit codes
mean one thing each: 0 done, 1 refused with nothing spent or written, 2 a wrong command line,
3 stopped or failed after work started, 4 a check that did not pass, 130 interrupted. An
unexpected failure names a log instead of printing a traceback. ``--json`` makes stdout one
strict JSON document whose first keys are ``schema``, ``verdict`` and ``sentence``. The tool's
own options (``--store``, ``--plain``, ``--debug``) go before or after the verb, and an
abbreviated option is refused. Numbers follow rule 10 (``_look``).

``main`` writes through the streams it was given (``sys.*`` by default), which is what makes the
whole command line testable in-process. It looks after the process's own only, and only those it
writes to: one a caller passed is never settled, closed or moved. Exceptions map to
exit codes in exactly one place, ``_dispatch``.
"""

from __future__ import annotations

import argparse
import dataclasses
import html
import json
import math
import os
import re
import select
import shutil
import stat
import sys
import tempfile
import time
import warnings
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, TextIO

if TYPE_CHECKING:
    from _typeshed import SupportsWrite

from poisson_prove import _facts, _look, _passed, _reason, _start, _stop, _where_checks, core
from poisson_prove._render_term import Terminal, is_table_line
from poisson_prove.core import (
    CAUSES,
    COVERAGE_COLUMNS,
    DEFAULT_DEPTH,
    DEFAULT_MAX_GROUP_MDE,
    DEFAULT_PERMUTATIONS,
    DEFAULT_SEED,
    DEPTHS,
    PAIRED_METHODS,
    TASK_FAMILY_KEYS,
    WHOLE_GRID,
    __version__,
)
from poisson_prove.executor import ExecutorError
from poisson_prove.report import (
    MultiReport,
    ReportError,
    ReportSpec,
    SurvivalReport,
    _interval_lines,
    build_multi_report,
    build_survival_report,
)
from poisson_prove.sampler import SamplerError
from poisson_prove.store import StoreError
from poisson_prove.viewer import _HOST, ViewerError, build_structure, render_html, serve_page

__all__ = ["main"]

_COMMAND = "poisson-prove"
_ENV_STORE = core.ENV_STORE
_DEFAULT_STORE = core.DEFAULT_STORE
_DEFAULT_SPEC = core.DEFAULT_SPEC
_DEFAULT_BATCH_SIZE = 64
_DEFAULT_Q = core.DEFAULT_Q
_METHODS: tuple[str, ...] = core.METHODS
_LATEST_PARTIAL = core.LATEST_PARTIAL
_REPORT_FILES = ("report.md", "heatmap.svg", "receipt.html")
_SNIPPET_MARKER = "# reproduce one episode"
#: The largest seed ``sweep --try --seed`` takes: a signed 64-bit whole number.
_SEED_TOP = 2**63 - 1
_DIFF_ONLY_FLAGS = (
    "method",
    "methods",
    "q",
    "permutations",
    "seed",
    "by",
    "max_group_mde",
    "depth",
    "paired",
)
_RUN_ONLY_FLAGS = ("horizon",)
_REPORT_FORMS = (
    "report A B --x AXIS [...]  (two runs, or none for previous and latest: a comparison) or "
    "report RUN --x AXIS [...]  (one run: a survival report)"
)
_SERVE_FORM = (
    "serve A B --event NAME --x AXIS [...]  (two runs, or none for previous and latest: a "
    "comparison view)"
)
#: The tool's own options, accepted before or after the verb.
_GLOBAL_OPTIONS = ("--store", "--plain", "--debug")
#: How many episodes ``inspect`` shows a person at a terminal who typed no ``--limit``.
_INSPECT_SHOWN = 3
_VERB_NAMES = (
    "init",
    "sweep",
    "diff",
    "check",
    "report",
    "paired",
    "serve",
    "inspect",
    "runs",
    "ui",
    "where",
)
_SCHEMAS = {verb: f"{_COMMAND}.{verb}/1" for verb in _VERB_NAMES}
_ERRORS_LOG = "~/.cache/poisson-prove/errors.log"


# ---------- streams, exits, parser ----------


class _Pipe:
    """One of the command's output streams, whose reader may leave before the command ends
    (``| head``). The first write, flush or ``probe`` that finds the reader gone points the
    stream's file descriptor at the null device, and with it every standard descriptor on the
    same pipe (under ``--json`` descriptor 1 is a copy of stderr's), so nothing at exit fails on
    it either, and from then on every write to it is dropped, Prove's and the target's alike.
    Nothing is said about it, and the command goes on to the end it would have had: what it does
    and the exit code it ends in never depend on whether its output was read. Everything else is
    the stream's own.

    ``standard`` names the standard descriptors that may be pointed there with it. ``None`` is for
    a stream that is the caller's: writes to it are dropped the same way, and nothing is moved."""

    def __init__(self, stream: TextIO, standard: tuple[int, ...] | None = (1, 2)) -> None:
        self._stream = stream
        self._standard = standard
        #: True once the reader has gone.
        self.closed_pipe = False

    def write(self, text: str) -> int:
        if not self.closed_pipe:
            try:
                return self._stream.write(text)
            except BrokenPipeError:
                self._reader_gone()
        return len(text)

    def flush(self) -> None:
        if not self.closed_pipe:
            try:
                self._stream.flush()
            except BrokenPipeError:
                self._reader_gone()

    def probe(self) -> None:
        """Ask whether the reader has gone, without writing: a target that prints to this pipe
        before Prove next writes to it would otherwise be the one to find out."""
        if not self.closed_pipe and _reader_has_gone(self._stream):
            self._reader_gone()

    def _reader_gone(self) -> None:
        self.closed_pipe = True
        if self._standard is not None:
            _to_null_device(self._stream, self._standard)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def _pipe_of(fd: int) -> tuple[int, int] | None:
    """Which pipe ``fd`` is on, or None when it is not on one that can be told from another."""
    try:
        status = os.fstat(fd)
    except OSError:
        return None
    if not stat.S_ISFIFO(status.st_mode) or not status.st_ino:
        return None
    return status.st_dev, status.st_ino


def _reader_has_gone(stream: Any) -> bool:
    """True when ``stream`` is on a pipe whose reading end is closed. Asked of the system, with
    nothing written; False wherever that cannot be asked."""
    if not hasattr(select, "poll"):
        return False
    try:
        fd = stream.fileno()
    except (OSError, ValueError, AttributeError):
        return False
    if _pipe_of(fd) is None:
        return False
    try:
        asked = select.poll()
        asked.register(fd, select.POLLOUT)
        events = asked.poll(0)
    except (OSError, ValueError):
        return False
    return any(event & (select.POLLERR | select.POLLHUP) for _, event in events)


def _to_null_device(stream: Any, standard: tuple[int, ...] = (1, 2)) -> None:
    """Point ``stream``'s file descriptor at the null device, and with it standard output and
    standard error where they are on the same pipe: a reader that left one has left them all, and
    whatever a target prints to either is dropped as Prove's own lines are. ``standard`` is which
    of the two may be moved. A stream with no descriptor is left as it is."""
    try:
        fd = stream.fileno()
    except (OSError, ValueError, AttributeError):
        return
    pipe = _pipe_of(fd)
    same = [
        other for other in standard if other != fd and pipe is not None and _pipe_of(other) == pipe
    ]
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
    except OSError:
        return
    try:
        for each in (fd, *same):
            os.dup2(devnull, each)
    except OSError:
        pass
    finally:
        os.close(devnull)


def _settle_at_exit(stream: Any, standard: tuple[int, ...] = (1, 2)) -> None:
    """Flush one of the process's own streams before the interpreter does. Text a target left
    in its buffer for a reader that has gone is dropped here; left there, the interpreter's last
    flush would fail on it and end the process with a code of its own (120). A reader that has
    gone is found with the buffer empty too, for what is written after this. ``standard`` is as
    ``_to_null_device`` takes it."""
    if _reader_has_gone(stream):
        _to_null_device(stream, standard)
    for _ in range(2):
        try:
            stream.flush()
            return
        except BrokenPipeError:
            _to_null_device(stream, standard)
        except (OSError, ValueError, AttributeError):
            return


#: The process's own standard streams, by descriptor.
_STANDARD = {1: "stdout", 2: "stderr"}
#: Those a command of this process has written to.
_WRITTEN_TO: set[int] = set()


def _own_streams(stdout: TextIO | None, stderr: TextIO | None) -> tuple[int, ...]:
    """Which of ``main``'s streams are the process's own, by descriptor: one left to it, or given
    as ``sys.stdout`` or ``sys.stderr`` itself, and on its standard descriptor. Any other is the
    caller's, one the caller has put in ``sys.stdout``'s place included."""
    own = []
    for (fd, name), given in zip(_STANDARD.items(), (stdout, stderr), strict=True):
        stream = getattr(sys, name)
        try:
            if (given is None or given is stream) and stream.fileno() == fd:
                own.append(fd)
        except (OSError, ValueError, AttributeError):
            continue
    return tuple(own)


def _settle_streams(own: tuple[int, ...]) -> None:
    for fd in own:
        _settle_at_exit(getattr(sys, _STANDARD[fd]), own)


def _settle_streams_last(own: tuple[int, ...] = ()) -> None:
    """Have the process's own streams in ``own`` settled as the process ends, with those of every
    earlier call, and no other.

    The exit hook that does it is registered once, by the first command of the process, whatever
    streams that one was given. Exit hooks run newest first, so it runs after every hook
    registered later: a target's, and, under the ``poisson-prove`` command, which registers it
    before any other module loads, ``logging.shutdown`` and ``multiprocessing``'s finalizers. What
    one of those prints to a reader that has gone is dropped here, and leaves nothing for the
    interpreter's own last flush to fail on.

    Hooks registered before that come after it: those of a program that calls ``main`` itself and
    of what it had imported, and of what Python loads as it starts. What one of them prints is
    dropped when the reader had gone by the time this one ran; when the reader leaves later still,
    that last flush meets it and can end the process with exit 120."""
    _WRITTEN_TO.update(own)
    _start.settle_last(lambda: _settle_streams(tuple(sorted(_WRITTEN_TO))))


@dataclass
class _IO:
    """The streams, and what each kind of line is. Off a terminal every line is written as it is
    (plain, one line per fact); on a terminal each stream draws through its ``Terminal`` (plain's
    own wrapping, or pretty), told the kind of each line by the method that wrote it."""

    out: TextIO
    err: TextIO
    inp: TextIO
    #: True when stdout cannot carry the glyphs plain output uses: ASCII stands in.
    ascii: bool = False
    #: How stdout and stderr draw on a terminal; ``None`` for a stream that is not one.
    out_term: Terminal | None = None
    err_term: Terminal | None = None
    #: Body text written to a terminal and not yet drawn: a line not yet ended, a table not yet
    #: whole.
    _partial: str = ""
    _table: list[str] = field(default_factory=list)

    def _a(self, text: str, stream: TextIO | None = None) -> str:
        """``text`` as ``stream``, stdout by default, can carry it."""
        return _look.ascii_only(text, stream or self.out) if self.ascii else text

    def write(self, text: str) -> None:
        """Body text: on a terminal line by line, a markdown table as a whole."""
        text = self._a(text)
        if self.out_term is None:
            self.out.write(text)
            return
        *lines, self._partial = (self._partial + text).split("\n")
        for line in lines:
            if is_table_line(line):
                self._table.append(line)
                continue
            self._draw_table()
            self.out.write(self.out_term.text(line))

    def _draw_table(self) -> None:
        if self._table and self.out_term is not None:
            self.out.write(self.out_term.markdown_table(self._table))
        self._table = []

    def _drawn(self) -> Terminal | None:
        """stdout's terminal, with the body text before this line drawn."""
        if self.out_term is not None:
            self._draw_table()
            if self._partial:
                self.out.write(self.out_term.text(self._partial))
                self._partial = ""
        return self.out_term

    def flush(self) -> None:
        """Everything written so far on its stream."""
        self._drawn()
        self.out.flush()

    def line(self, text: str = "") -> None:
        self.write(text + "\n")

    def verdict(self, word: str, sentence: str) -> None:
        """A verdict line: ``word  sentence``."""
        term = self._drawn()
        sentence = self._a(sentence)
        self.out.write(f"{word}  {sentence}\n" if term is None else term.verdict(word, sentence))

    def detail(self, label: str, value: str) -> None:
        term = self._drawn()
        value = self._a(value)
        self.out.write(f"  {label}  {value}\n" if term is None else term.detail(label, value))

    def next(self, command: str) -> None:
        self.code(f"  next: {_look.on_one_line(command)}", "next:")

    def code(self, line: str, label: str = "") -> None:
        """A line carrying a command or code to copy, never broken."""
        term = self._drawn()
        line = self._a(line)
        self.out.write(line + "\n" if term is None else term.command(line, label))

    def table(
        self,
        rows: Sequence[Sequence[str]],
        numeric: frozenset[int] = frozenset(),
        key: int | None = None,
        indent: int = 0,
    ) -> None:
        """A table laid out by its columns, its first row the header."""
        term = self._drawn()
        rows = [[self._a(c) for c in row] for row in rows]
        if term is not None:
            self.out.write(term.table(rows, numeric, key=key, indent=indent))
            return
        widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
        for row in rows:
            cells = (c.ljust(w) for c, w in zip(row, widths, strict=True))
            self.out.write((" " * indent + "  ".join(cells)).rstrip() + "\n")

    def probe(self) -> None:
        """Ask of both streams whether their reader has gone (see ``_Pipe.probe``)."""
        for stream in (self.out, self.err):
            probe = getattr(stream, "probe", None)
            if callable(probe):
                probe()

    def err_write(self, text: str) -> None:
        """A write to stderr, after stdout is flushed: when the two streams share a pipe, what
        was printed first arrives first."""
        try:
            self.flush()
        except (OSError, ValueError):
            pass
        self.err.write(self._a(text, self.err))

    def err_line(self, text: str) -> None:
        """A line on stderr that is none of the kinds below (a traceback's, under ``--debug``)."""
        self.err_write(text + "\n")

    def note(self, text: str) -> None:
        """A ``note:`` line on stderr."""
        self._err(f"note: {text}", lambda term, t: term.note(t[len("note: ") :]))

    def error(self, text: str) -> None:
        """An ``error:`` line on stderr."""
        self._err(f"error: {text}", lambda term, t: term.error(t[len("error: ") :]))

    def err_next(self, command: str) -> None:
        self._err(f"  next: {_look.on_one_line(command)}", lambda term, t: term.command(t, "next:"))

    def err_detail(self, label: str, value: str) -> None:
        """A ``label  value`` line under an ``error:`` line, on stderr."""
        self._err(
            f"  {label}  {value}", lambda term, t: term.detail(label, self._a(value, self.err))
        )

    def _err(self, line: str, draw: Callable[[Terminal, str], str]) -> None:
        line = self._a(line, self.err)
        if self.err_term is None:
            self.err_write(line + "\n")
            return
        try:
            self.flush()
        except (OSError, ValueError):
            pass
        self.err.write(draw(self.err_term, line))

    def progress(self, text: str) -> None:
        """The live progress line on a terminal's stderr, drawn over itself."""
        assert self.err_term is not None
        self.err.write(self.err_term.progress(text))
        self.err.flush()

    def progress_end(self) -> None:
        assert self.err_term is not None
        self.err.write(self.err_term.progress_end())


@dataclass
class _State:
    """What the dispatcher needs to tell a refusal from a failure after work started, and to
    say what was kept when the work is interrupted."""

    run_id: str | None = None
    planned: int = 0
    json: bool = False
    verb: str = ""
    debug: bool = False
    argv: list[str] = field(default_factory=list)
    #: Whether the verb saved its comparison before it was interrupted (``serve``), so the
    #: stopped line does not say nothing was written.
    saved: bool = False
    #: The sweep file ``init`` wrote before it asks where sweeps run, or ``where`` changed before it
    #: checks the place: a Ctrl-C after that leaves it so, and the stopped line names it.
    wrote: str | None = None
    #: ``sweep --dry-run``: under ``--json`` its every refusal prints a document.
    dry_run: bool = False
    #: The plan's keys of a sweep's document, once the sweep's plan is made: a sweep that then
    #: fails with no run written still carries them.
    plan_keys: dict[str, Any] = field(default_factory=dict)
    #: The places the verb writes to, each as it was before it could: a Ctrl-C between a write and
    #: the line that says it finds one of them changed, and does not say nothing was written.
    watched: dict[Path, Any] = field(default_factory=dict)

    def watch(self, *places: Path) -> None:
        self.watched.update({place: _as_it_is(place) for place in places})

    def changed(self) -> bool:
        return any(_as_it_is(place) != before for place, before in self.watched.items())


def _as_it_is(place: Path) -> Any:
    """A folder by the names in it, a file by which one it is; None where there is neither."""
    try:
        if place.is_dir():
            return sorted(os.listdir(place))
        at = place.stat()
        return at.st_ino, at.st_size, at.st_mtime_ns
    except OSError:
        return None


def _watch(state: _State, ns: argparse.Namespace, store: Any) -> None:
    """The places a verb other than a sweep, which says what it kept itself, writes to."""
    if ns.verb == "sweep":
        return
    own = Path(store.root) / ".poisson"
    saved = own / "artifacts"
    state.watch(own, saved, saved / "comparison", saved / "check", own / "ui")
    if ns.verb in ("init", "where"):
        spec = Path(getattr(ns, "out", None) or getattr(ns, "spec", None) or _DEFAULT_SPEC)
        state.watch(Path(), spec.parent, spec)
        if ns.verb == "init":
            repo = Path(ns.repo or ".")
            skills = [repo / tool / "skills" for tool in (".agents", ".claude")]
            state.watch(repo, *skills, *(folder.parent for folder in skills))
    elif ns.verb in ("report", "paired"):
        out = Path(ns.out or ".")
        state.watch(out.parent, out)


class _Exit(Exception):
    """argparse wanted to exit after printing help or the version; carries the status."""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


#: The keys diff/1 and check/1 gained in 0.6.0: the two runs and their prices.
_PAIR_KEYS = ("runs", "run_names", "cost")


class _Usage(Exception):
    """The command line is wrong. Exit 2: one ``error:`` line, then ``next:`` lines."""

    def __init__(self, message: str, nexts: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.nexts = list(nexts)


class _Refusal(Exception):
    """A verb refused before doing any work. Exit 1: one ``error:`` line, then ``next:`` lines."""

    def __init__(self, message: str, nexts: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.nexts = list(nexts)


class _Parser(argparse.ArgumentParser):
    """argparse that writes to the streams ``main`` was given, never calls ``sys.exit``, prints
    no usage line before an error, and shows the options a verb needs as required."""

    io: _IO | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        super().__init__(*args, **kwargs)

    def _print_message(self, message: str, file: SupportsWrite[str] | None = None) -> None:
        if not message or self.io is None:
            return
        if file is sys.stderr:
            self.io.err.write(message)
        else:
            self.io.write(message)

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            self._print_message(message, sys.stderr)
        raise _Exit(status)

    def error(self, message: str) -> NoReturn:
        raise _Usage(_look.plain_words(message), [f"{self.prog} --help"])

    def _shown_required(self) -> list[argparse.Action]:
        return [a for a in self._actions if getattr(a, "shown_required", False)]

    def format_usage(self) -> str:
        shown = self._shown_required()
        for action in shown:
            action.required = True
        try:
            return super().format_usage()
        finally:
            for action in shown:
                action.required = False

    def format_help(self) -> str:
        shown = self._shown_required()
        for action in shown:
            action.required = True
        try:
            return super().format_help()
        finally:
            for action in shown:
                action.required = False


def _add_global_options(p: argparse.ArgumentParser, *, top: bool) -> None:
    """The tool's own options. On the top-level parser they carry their defaults; on a verb's
    parser they are set only when given, so a verb never overrides what came before it."""
    p.add_argument(
        "--store",
        metavar="PATH",
        default=None if top else argparse.SUPPRESS,
        help=f"the store folder (default: ${_ENV_STORE} when set, else {_DEFAULT_STORE})",
    )
    p.add_argument(
        "--plain",
        action="store_true",
        default=False if top else argparse.SUPPRESS,
        help=(
            "print plain text, as a pipe gets it, on a terminal too (default: pretty on a "
            "terminal, plain otherwise)"
        ),
    )
    p.add_argument(
        "--debug",
        action="store_true",
        default=False if top else argparse.SUPPRESS,
        help="also print the traceback of an unexpected failure",
    )


def _add_json_option(p: argparse.ArgumentParser, what: str, after: str = "") -> None:
    p.add_argument(
        "--json",
        action="store_true",
        help=f"print {what} as one JSON document instead of text{after}",
    )


def _build_parser(io: _IO) -> _Parser:
    parser = _Parser(
        prog=_COMMAND,
        description=(
            "A statistical instrument for finding where autonomous and agentic systems break.\n"
            "Run a sweep of your agent over its conditions, store every episode, and compare\n"
            "two runs condition by condition, with stated error bounds and detection limits."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} sweep prove.toml --target my_agent:rollout\n"
            f"  {_COMMAND} diff previous latest\n"
            f"  {_COMMAND} runs"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{_COMMAND} {__version__} (Python {sys.version_info.major}."
        f"{sys.version_info.minor}.{sys.version_info.micro})",
        help="print the version and exit",
    )
    _add_global_options(parser, top=True)
    sub = parser.add_subparsers(
        dest="verb", title="verbs", metavar="VERB", help="what to do; each verb has its own --help"
    )

    init_p = sub.add_parser(
        "init",
        help=(
            f"write {_DEFAULT_SPEC}, a sweep spec to edit, or the keyless example; with --agent, "
            "your coding agent's setup"
        ),
        description=(
            f"Write a sweep spec, ./{_DEFAULT_SPEC} unless --out names another file, and nothing\n"
            "else: a commented template to edit, or with --example the keyless quickstart,\n"
            "runnable as it is. With --agent, write instead the setup your own coding agent\n"
            "follows (a skill and the prompt to give it), in the two folders coding agents read\n"
            "skills from. With --demo, write instead a small support bot that needs no key, to\n"
            "try Prove on. In a terminal, init then asks where sweeps of a spec it wrote should\n"
            "run; --runs-on answers that on the command line, and off a terminal nothing is\n"
            "asked."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} init --example\n"
            f"  {_COMMAND} init --target my_agent:rollout\n"
            f"  {_COMMAND} init --agent\n"
            f"  {_COMMAND} init --demo"
        ),
    )
    init_p.add_argument(
        "--example",
        action="store_true",
        help="write the keyless quickstart, which runs as it is (default: the template)",
    )
    init_p.add_argument(
        "--target",
        metavar="pkg.module:rollout",
        help="fill the template's target with this rollout (default: a commented placeholder)",
    )
    init_p.add_argument(
        "--out",
        metavar="PATH",
        help=f"the file to write (default: ./{_DEFAULT_SPEC})",
    )
    init_p.add_argument(
        "--force",
        action="store_true",
        help="replace what init writes if it exists (default: refuse)",
    )
    init_p.add_argument(
        "--runs-on",
        choices=("local", "modal", "cloud"),
        help="where sweeps of this spec run: this machine, Modal or your cloud account "
        "(default: asked in a terminal, this machine otherwise)",
    )
    init_p.add_argument(
        "--agent",
        action="store_true",
        help="write the setup your own coding agent follows, a skill and its prompt, instead of "
        "a sweep spec",
    )
    init_p.add_argument(
        "--repo",
        metavar="DIR",
        help="with --agent or --demo: the folder to write into, made by --demo when it is "
        "missing (default: this folder)",
    )
    init_p.add_argument(
        "--print",
        action="store_true",
        help="with --agent: print the skill and write nothing (default: write the files)",
    )
    init_p.add_argument(
        "--demo",
        action="store_true",
        help="write the demo agent, a support bot that needs no key (support_bot.py, "
        "prompts.py, demo.md), instead of a sweep spec",
    )
    init_p.add_argument(
        "--with-setup",
        action="store_true",
        help="with --demo: also write the two files a coding agent would, prove_rollout.py and "
        f"{_DEFAULT_SPEC} (default: the demo alone)",
    )
    _add_json_option(init_p, "the file written")
    _add_global_options(init_p, top=False)

    sweep = sub.add_parser(
        "sweep",
        help="run a sweep spec on a backend after showing the plan",
        description=(
            "Run every condition of a sweep spec, N replicates each, on the local machine or a\n"
            "remote backend. The plan is printed first, with its cost estimate, and the sweep\n"
            "starts only after a yes. With --try, call the rollout once instead, on this\n"
            "machine, and say how it ended; nothing is stored."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} sweep\n"
            f"  {_COMMAND} sweep --try\n"
            f"  {_COMMAND} sweep --target my_agent:rollout_patched --pair-with latest --yes\n"
            f"  {_COMMAND} sweep other.toml --target my_agent:rollout --replicates 300"
        ),
    )
    sweep.add_argument(
        "spec",
        metavar="SPEC.toml",
        nargs="?",
        help=f"the sweep spec: the target, the axes, the replicates (default: ./{_DEFAULT_SPEC})",
    )
    sweep.add_argument(
        "--target",
        metavar="pkg.module:rollout",
        help="import path of the rollout function; wins over the spec's target (default: the "
        "spec's target)",
    )
    sweep.add_argument(
        "--replicates",
        type=int,
        metavar="N",
        help="replicates per condition for this run, recorded in its manifest (default: the "
        "spec's replicates; on --resume, never fewer than the run's)",
    )
    sweep.add_argument(
        "--backend",
        choices=("local", "modal", "cloud", "burla"),
        metavar="{local,modal,cloud}",
        help="where the rollouts run: local (this machine), modal, or cloud (your own cloud "
        "account; Prove starts the cluster and stops it after) (default: where the spec says, "
        "see the where verb; local when it says nothing)",
    )
    identity = sweep.add_mutually_exclusive_group()
    identity.add_argument(
        "--salt", metavar="HEX", help="the run salt seeds are derived from (default: a fresh one)"
    )
    identity.add_argument(
        "--pair-with",
        metavar="RUN",
        help="inherit that run's salt, so the two runs share their seeds (default: none)",
    )
    identity.add_argument(
        "--resume",
        metavar="RUN",
        nargs="?",
        const=_LATEST_PARTIAL,
        help="continue that partial run where it stopped; alone, the latest partial run; "
        "written after SPEC.toml when a spec is given, so the spec is not read as the run "
        "(default: none)",
    )
    sweep.add_argument(
        "--name", metavar="TEXT", help="the name the new run goes by (default: computed)"
    )
    sweep.add_argument(
        "--note",
        metavar="TEXT",
        help="what changed for this run, one line of at most 200 characters, shown beside it "
        "wherever a comparison shows it (default: none)",
    )
    sweep.add_argument(
        "--episode-timeout",
        type=float,
        metavar="S",
        help="seconds an episode may take before it is recorded as timed out (default: no "
        "limit; with --try, 300)",
    )
    sweep.add_argument(
        "--max-rollouts",
        type=int,
        metavar="N",
        help="stop after N rollouts and leave the run partial (default: run them all)",
    )
    sweep.add_argument(
        "--batch-size",
        type=int,
        metavar="N",
        help=f"rows written to the store at a time (default: {_DEFAULT_BATCH_SIZE})",
    )
    sweep.add_argument(
        "--max-mde",
        type=float,
        metavar="FRACTION",
        help="the largest minimum detectable effect you accept for this design (default: 0.200)",
    )
    sweep.add_argument(
        "--dry-run", action="store_true", help="print the plan and stop; nothing is run or written"
    )
    sweep.add_argument(
        "--ladder",
        action="store_true",
        help="print the plan with what it takes to catch the change you accept, one and a half "
        "times it and half of it: the replicates, the price and the command of each; nothing is "
        "run or written",
    )
    sweep.add_argument(
        "--try",
        dest="try_once",
        action="store_true",
        help="call the rollout once, for real, on this machine, on the spec's first condition, "
        "and say how it ended; nothing is stored (default: run the sweep)",
    )
    sweep.add_argument(
        "--config",
        metavar="JSON",
        help="with --try, the condition to call the rollout on, a JSON object, or @PATH to read "
        "it from a file; a named case is one call, not sized by the power check (default: the "
        "spec's first condition)",
    )
    sweep.add_argument(
        "--seed",
        metavar="N",
        help=f"with --try, the seed to call the rollout with, 0 to {_SEED_TOP}; a named case is "
        "one call, not sized by the power check (default: the seed replicate 0 of the condition "
        "gets under the salt)",
    )
    sweep.add_argument(
        "--yes",
        action="store_true",
        help="skip the question after the plan, or with --try the question before the call",
    )
    _add_json_option(sweep, "the plan and the result")
    remote = sweep.add_argument_group(
        "remote backends (override the [modal] table; --infra-retries, --max-cost and "
        "--est-seconds also override [cloud]; --max-cost holds a sweep on this machine too)"
    )
    remote.add_argument(
        "--concurrency", type=int, metavar="N", help="containers at once (default: the table's)"
    )
    remote.add_argument(
        "--infra-retries", type=int, metavar="N", help="retries per batch (default: the table's)"
    )
    remote.add_argument(
        "--max-cost",
        type=float,
        metavar="USD",
        help="refuse before anything starts when what the plan priced is above this: the "
        "compute estimate, and your agent's own calls when [cost] declares them (default: no cap)",
    )
    remote.add_argument(
        "--est-seconds",
        type=float,
        metavar="S",
        help="seconds per episode, for the estimate (default: the table's)",
    )
    remote.add_argument(
        "--app-name", metavar="NAME", help="the Modal app name (default: the table's)"
    )
    remote.add_argument(
        "--image",
        default="image",
        metavar="SECTION",
        help="the [modal.SECTION] image table to build from (default: image)",
    )
    _add_global_options(sweep, top=False)

    diff_p = sub.add_parser(
        "diff",
        help="compare two stored runs condition by condition, per event",
        description=(
            "Compare two stored runs condition by condition: which conditions got worse, which\n"
            "got safer, and how large a change the comparison would catch."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} diff previous latest\n"
            f"  {_COMMAND} diff previous latest --event violated --json"
        ),
    )
    diff_p.add_argument(
        "runs",
        nargs="*",
        metavar="RUN",
        help="the baseline and the candidate (default: previous and latest)",
    )
    _add_event_argument(
        diff_p,
        "default: the failures and successes the runs declare, else every outcome present "
        "but the most frequent",
    )
    _add_method_arguments(diff_p, defaults=True)
    diff_p.add_argument(
        "--methods",
        choices=("all",),
        help="also run the other two methods and print them side by side (default: one method)",
    )
    diff_p.add_argument(
        "--full",
        action="store_true",
        help="also print the machine sections: the per-event tables by hash, the coverage table, "
        "the omnibus, the fault lines and the bound (default: the verdict and one table of the "
        "conditions)",
    )
    _add_json_option(diff_p, "the comparison")
    diff_p.add_argument(
        "--conversations",
        action="store_true",
        help="with --json, also list every conversation with how it ended in each run, matched "
        "by seed; printed, never saved (default: not listed)",
    )
    diff_p.add_argument(
        "--save",
        action="store_true",
        help="save the comparison into the store, under .poisson/artifacts/ (default: not saved)",
    )
    _add_tree_arguments(diff_p, defaults=True)
    _add_global_options(diff_p, top=False)

    report_p = sub.add_parser(
        "report",
        help="write report.md, heatmap.svg and receipt.html for two runs, or one, and save the "
        "comparison",
        description=(
            "Write a report folder: two runs give the comparison with its heatmap, one run gives\n"
            "its survival report. The folder holds report.md, heatmap.svg and receipt.html. A\n"
            "comparison is also saved into the store, under .poisson/artifacts/."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} report previous latest --x tool_fail_rate --y task_id\n"
            f"  {_COMMAND} report latest --x tool_fail_rate --event violated"
        ),
    )
    report_p.add_argument(
        "runs",
        nargs="*",
        metavar="RUN",
        help="A B for a comparison, one RUN for a survival report (default: previous and latest)",
    )
    _add_event_argument(
        report_p,
        "default: the failures and successes the runs declare, else every outcome present "
        "but the most frequent",
    )
    _add_method_arguments(report_p, defaults=False)
    report_p.add_argument(
        "--methods",
        choices=("all",),
        help="add the method comparison table (default: one method; two runs only)",
    )
    _add_tree_arguments(report_p, defaults=False)
    x = report_p.add_argument(
        "--x",
        metavar="AXIS",
        help="required: the config key on the x axis (omitted: lists the axes and events the "
        "runs carry; no default)",
    )
    x.shown_required = True  # type: ignore[attr-defined]
    report_p.add_argument(
        "--y", metavar="AXIS", help="the config key on the y axis (default: none)"
    )
    report_p.add_argument(
        "--fix",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="pin a config key to one value; repeatable (default: nothing pinned)",
    )
    report_p.add_argument(
        "--horizon",
        type=float,
        metavar="T",
        help="truncate a survival report at this time (default: the run's own horizon)",
    )
    report_p.add_argument(
        "--theme",
        choices=("dark", "light"),
        default="dark",
        help="the report's colours (default: dark)",
    )
    report_p.add_argument(
        "--top-n", type=int, default=10, metavar="N", help="worst conditions listed (default: 10)"
    )
    report_p.add_argument(
        "--forest",
        choices=("auto", "always", "never"),
        default="auto",
        help="single-axis panels as a forest plot: auto, always or never (default: auto)",
    )
    report_p.add_argument(
        "--out",
        metavar="DIR",
        help="the folder to write (default: ./prove-report-A-vs-B, or ./prove-report-RUN)",
    )
    report_p.add_argument(
        "--title", metavar="TEXT", help="the report's title (default: the runs and the events)"
    )
    report_p.add_argument(
        "--force", action="store_true", help="write into a folder that is not empty"
    )
    report_p.add_argument(
        "--paired",
        metavar="DECL",
        help="a paired-replay declaration whose sweep (A, B) is; folds its sections into the "
        "report and writes its files beside it (default: none; two runs only)",
    )
    _add_json_option(report_p, "the comparison and the files written")
    _add_global_options(report_p, top=False)

    paired_p = sub.add_parser(
        "paired",
        help="assert that a declaration's arms replayed the same requests, then write its files",
        description=(
            "Assert that a declaration's arms were the same request replayed, then write the\n"
            "paired-replay files: the assertion, the contingency and interval tables, the\n"
            "windows, the cost and, at three arms or more, the replicates."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} paired --declaration paired.toml\n"
            f"  {_COMMAND} paired --declaration paired.toml --cap-check"
        ),
    )
    paired_p.add_argument(
        "--declaration",
        required=True,
        metavar="DECL",
        help="the paired-replay declaration, a TOML file (no default)",
    )
    paired_p.add_argument(
        "--out",
        metavar="DIR",
        help="the folder to write (default: ./prove-paired-<the declaration's digest>)",
    )
    paired_p.add_argument(
        "--cap-check",
        action="store_true",
        help="say whether the recorded input tokens are under the declared cap, write nothing, "
        "and exit 4 at or above it",
    )
    paired_p.add_argument(
        "--force", action="store_true", help="write into a folder that is not empty"
    )
    _add_json_option(paired_p, "the files' contents", ", writing nothing")
    _add_global_options(paired_p, top=False)

    check_p = sub.add_parser(
        "check",
        help="gate on a comparison: passed exits 0, failed exits 4",
        description=(
            "Gate on a comparison of two runs over the events you name: passed exits 0 and\n"
            "failed exits 4, so a pipeline can stop on a change for the worse."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} check previous latest --event violated\n"
            f"  {_COMMAND} check previous latest --event violated --fail-on any"
        ),
    )
    check_p.add_argument(
        "runs",
        nargs="*",
        metavar="RUN",
        help="the baseline and the candidate (default: previous and latest)",
    )
    _add_event_argument(
        check_p,
        "required: a gate never infers its events; omitted: lists the events the runs carry; "
        "no default",
        shown=True,
    )
    _add_method_arguments(check_p, defaults=True)
    check_p.add_argument(
        "--fail-on",
        choices=("worse", "any", "higher", "lower"),
        default="worse",
        help="fail on a condition significantly worse, on any significant change, or on a rate "
        "that rose (higher) or fell (lower); worse needs each event's kind (default: worse)",
    )
    _add_json_option(check_p, "the verdict and the comparison")
    check_p.add_argument(
        "--save",
        action="store_true",
        help="save the check into the store, under .poisson/artifacts/ (default: not saved)",
    )
    _add_global_options(check_p, top=False)

    serve_p = sub.add_parser(
        "serve",
        help="serve a read-only page comparing two runs on a loopback port, and save the "
        "comparison",
        description=(
            "Serve a read-only page for one pair of runs on an ephemeral loopback port, built\n"
            "before the bind; the comparison it shows is saved into the store, under\n"
            ".poisson/artifacts/, before the page is served; Ctrl-C stops it."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} serve previous latest --x tool_fail_rate --event violated\n"
            f"  {_COMMAND} serve previous latest --x tool_fail_rate --event violated --json"
        ),
    )
    serve_p.add_argument(
        "runs",
        nargs="*",
        metavar="RUN",
        help="the baseline and the candidate, in that order (default: previous and latest)",
    )
    _add_event_argument(
        serve_p,
        "required: for runs that declare no kinds, since a picture never infers its event, "
        "and omitted lists the axes and events the runs carry; default: the failures and "
        "successes the runs declare",
        shown=True,
    )
    _add_method_arguments(serve_p, defaults=True)
    # ``serve`` takes the five tree flags through the helper ``report`` already uses, with
    # ``defaults=True``: like ``diff`` and unlike ``report``, it takes two runs, has no
    # single-run form to refuse, and so needs no ``None`` to tell an unset flag from the tree's
    # own value.
    _add_tree_arguments(serve_p, defaults=True)
    sx = serve_p.add_argument(
        "--x",
        metavar="AXIS",
        help="required: the config key on the x axis (omitted: lists the axes and events the "
        "runs carry; no default)",
    )
    sx.shown_required = True  # type: ignore[attr-defined]
    serve_p.add_argument("--y", metavar="AXIS", help="the config key on the y axis (default: none)")
    serve_p.add_argument(
        "--fix",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="pin a config key to one value; repeatable (default: nothing pinned)",
    )
    serve_p.add_argument(
        "--theme",
        choices=("dark", "light"),
        default="dark",
        help="the page's colours (default: dark)",
    )
    serve_p.add_argument(
        "--top-n", type=int, default=10, metavar="N", help="worst conditions listed (default: 10)"
    )
    serve_p.add_argument(
        "--forest",
        choices=("auto", "always", "never"),
        default="auto",
        help="single-axis panels as a forest plot: auto, always or never (default: auto)",
    )
    serve_p.add_argument(
        "--title", metavar="TEXT", help="the page's title (default: the runs and the events)"
    )
    serve_p.add_argument(
        "--json",
        action="store_true",
        help="print the page's structure as one JSON document and exit; bind nothing",
    )
    _add_global_options(serve_p, top=False)

    inspect_p = sub.add_parser(
        "inspect",
        help="print the episodes behind an event, with a snippet to reproduce one",
        description=(
            "Print the episodes of a run that ended in an event, or in an error of a kind,\n"
            "each with its config and seed, then a snippet that reproduces one of them."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} inspect latest --event violated\n"
            f"  {_COMMAND} inspect latest --event timeout --limit 5"
        ),
    )
    inspect_p.add_argument(
        "run",
        nargs="?",
        default="latest",
        metavar="RUN",
        help="the run to inspect (default: latest)",
    )
    ev = inspect_p.add_argument(
        "--event",
        metavar="NAME",
        help="required: the outcome, or the error kind, to show (omitted: lists the outcomes "
        "and the errors the run carries; no default)",
    )
    ev.shown_required = True  # type: ignore[attr-defined]
    inspect_p.add_argument(
        "--where",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="keep only episodes whose config has this value; repeatable (default: all)",
    )
    inspect_p.add_argument(
        "--limit",
        type=int,
        metavar="N",
        help=f"show at most N episodes (default: all; on a terminal, the first {_INSPECT_SHOWN})",
    )
    _add_json_option(inspect_p, "the episodes")
    _add_global_options(inspect_p, top=False)

    runs_p = sub.add_parser(
        "runs",
        help="list the runs in the store",
        description=(
            "List every run in the store with its status, backend, target and row counts,\n"
            "so the next command can name one."
        ),
        epilog=(
            f"examples:\n  {_COMMAND} runs\n  {_COMMAND} runs --json\n"
            f"  {_COMMAND} runs --json --baseline"
        ),
    )
    _add_json_option(runs_p, "the list")
    runs_p.add_argument(
        "--baseline",
        action="store_true",
        help=(
            "with --json, give each complete run that declares a failure or a success its "
            "baseline: per condition, the smallest change a paired comparison of the same size "
            "would catch (computed from the stored rows, so slower on a large store)"
        ),
    )
    _add_global_options(runs_p, top=False)

    ui_p = sub.add_parser(
        "ui",
        help="build the static dashboard over the store and say where it is",
        description=(
            "Build the static dashboard in the store's .poisson/ui/: the runs, the saved\n"
            "comparisons, their verdicts and charts, as pages opened from disk with nothing\n"
            "loaded from the network. Every command that writes a run or saves a comparison\n"
            "refreshes a dashboard the store already has."
        ),
        epilog=f"examples:\n  {_COMMAND} ui\n  {_COMMAND} ui --open",
    )
    ui_p.add_argument(
        "--open",
        action="store_true",
        help="open the dashboard in the browser (default: not opened)",
    )
    _add_json_option(ui_p, "where the dashboard is")
    _add_global_options(ui_p, top=False)

    where_p = sub.add_parser(
        "where",
        help="say where sweeps of the spec in this folder run, or change it",
        description=(
            f"Say where sweeps of ./{_DEFAULT_SPEC} run (this machine, Modal or your own cloud\n"
            "account) and whether that is ready on this machine; or, with local, modal or\n"
            "cloud, set it, by writing the matching table into the spec and nothing else.\n"
            "In a terminal it asks for what no option gives and the spec does not hold;\n"
            "--yes takes the defaults instead. It asks for no secret and signs in to\n"
            "nothing: a cloud is reached through that cloud's own sign-in on this machine."
        ),
        epilog=(
            "examples:\n"
            f"  {_COMMAND} where\n"
            f"  {_COMMAND} where cloud\n"
            f"  {_COMMAND} where cloud --region us-east-2 --nodes 4 --yes\n"
            f"  {_COMMAND} where modal --max-cost 5\n"
            f"  {_COMMAND} where local"
        ),
    )
    where_p.add_argument(
        "choice",
        nargs="?",
        choices=("local", "modal", "cloud"),
        metavar="{local,modal,cloud}",
        help="where sweeps run from now on (default: only say where they run)",
    )
    where_p.add_argument(
        "--spec",
        metavar="PATH",
        help=f"the sweep spec to read or change (default: ./{_DEFAULT_SPEC})",
    )
    where_p.add_argument(
        "--cloud", metavar="NAME", help="with cloud: which cloud (default: aws, the one offered)"
    )
    where_p.add_argument(
        "--region", metavar="REGION", help="with cloud: where the nodes start (default: us-east-2)"
    )
    where_p.add_argument(
        "--machine-type",
        metavar="TYPE",
        help="with cloud: the nodes' machine type (default: m7i.2xlarge)",
    )
    where_p.add_argument(
        "--nodes",
        type=int,
        metavar="N",
        help="with cloud: how many nodes Prove starts (default: 4)",
    )
    where_p.add_argument(
        "--max-vcpus",
        type=int,
        metavar="N",
        help="with cloud: the vCPU ceiling (default: the nodes times the machine's vCPUs)",
    )
    where_p.add_argument(
        "--stop-cost",
        type=float,
        metavar="USD",
        help="with cloud: the spend at which Prove stops the sweep (default: 2)",
    )
    where_p.add_argument(
        "--max-cost",
        type=float,
        metavar="USD",
        help="with cloud or modal: the estimate above which a sweep is refused (default: 3 on a "
        "cloud account, no cap on Modal)",
    )
    where_p.add_argument(
        "--yes",
        action="store_true",
        help="take the default for what no option gives, and ask nothing (default: ask in a "
        "terminal)",
    )
    _add_json_option(where_p, "where sweeps run")
    _add_global_options(where_p, top=False)

    for p in (parser, *sub.choices.values()):
        if isinstance(p, _Parser):
            p.io = io
    return parser


def _add_event_argument(p: argparse.ArgumentParser, note: str, *, shown: bool = False) -> None:
    action = p.add_argument(
        "--event",
        action="append",
        metavar="NAME",
        help=f"an outcome that counts as the event; repeatable ({note})",
    )
    if shown:
        action.shown_required = True  # type: ignore[attr-defined]


def _add_method_arguments(p: argparse.ArgumentParser, *, defaults: bool) -> None:
    """``--method`` and ``--q``. Without defaults the namespace keeps ``None`` for a flag the
    user did not pass, so the single-run report can name the diff-only flags it was given.
    ``--method`` keeps ``None`` either way: the default test is the comparison's to choose from
    the two manifests, and whether it was named is what every surface says."""
    p.add_argument(
        "--method",
        choices=_METHODS,
        default=None,
        help="the per-condition test: fisher_bh treats the two runs as separate samples, "
        "mcnemar_bh pairs them on their shared seeds, logrank_bh is time to the event "
        "(default: mcnemar_bh for runs paired at sweep time, else fisher_bh)",
    )
    p.add_argument(
        "--q",
        type=float,
        default=_DEFAULT_Q if defaults else None,
        metavar="Q",
        help=(
            "the level of the per-condition flags (false discovery rate) and of the verdict "
            f"(family-wise) (default: {_DEFAULT_Q})"
        ),
    )


def _add_tree_arguments(p: argparse.ArgumentParser, *, defaults: bool) -> None:
    """The five flags that move the tree, in the two groups ``diff`` has always printed, with one
    help text for every verb that takes them. Without defaults the namespace keeps ``None`` for a
    flag the user did not pass, so the single-run report can name the diff-only flags it was
    given and a pair can put the constants in by name."""
    omnibus_group = p.add_argument_group("the omnibus over the whole family")
    omnibus_group.add_argument(
        "--permutations",
        type=int,
        default=DEFAULT_PERMUTATIONS if defaults else None,
        metavar="N",
        help=f"within-cell permutations behind the omnibus (default: {DEFAULT_PERMUTATIONS})",
    )
    omnibus_group.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED if defaults else None,
        metavar="N",
        help=f"the permutation seed (default: {DEFAULT_SEED})",
    )
    fault_group = p.add_argument_group("the fault lines under the omnibus")
    fault_group.add_argument(
        "--by",
        metavar="KEY",
        help="the grouping for the fault lines: an axis both runs declare, "
        f"{'/'.join(TASK_FAMILY_KEYS)}, or {WHOLE_GRID} "
        "(default: resolved in a stated order and named either way)",
    )
    fault_group.add_argument(
        "--max-group-mde",
        type=float,
        metavar="FRACTION",
        help="the largest group-level minimum detectable effect you accept "
        f"(default: {DEFAULT_MAX_GROUP_MDE:.3f}, the constant sweep's --max-mde uses)",
    )
    fault_group.add_argument(
        "--depth",
        type=int,
        choices=DEPTHS,
        default=DEFAULT_DEPTH if defaults else None,
        metavar="N",
        help="levels the procedure tests: 2 stops at the fault lines, 3 adds the cells under "
        f"each rejecting group (default: {DEFAULT_DEPTH}); the bound is computed from this and "
        "the grouping's shape, never from what rejected",
    )


# ---------- entry point ----------

#: The process's own stdout, kept for ``--json``'s document once file descriptor 1 has been moved.
_DOCUMENT: TextIO | None = None


def _document_stream(args: Sequence[str]) -> TextIO | None:
    """Where ``--json``'s document goes when the caller left stdout to the process: a private copy
    of stdout, with file descriptor 1 pointed at stderr for the rest of the process's life.

    Rule 9 says stdout is exactly one document. The target runs in this process and shares its
    stdout, and so does every program either starts, so the only stdout nothing else can reach is
    one nothing else holds. The copy is not inherited by a child, so a child that outlives the
    command neither writes after the document nor keeps the reader waiting. Descriptor 1 is not
    put back, because an ``atexit`` hook writes after the document; every later call in the same
    process, with ``--json`` or without, writes its own output to the same copy.

    ``sys.stdout`` stays the interpreter's own object, on descriptor 1, so a target that closes
    it closes that and not stderr. It is made to write a line as soon as it is whole, as it would
    on a terminal, so the text arrives while the work runs and beside the progress lines.

    ``None`` leaves everything as it is: no ``--json`` in this call or any before it, a
    ``sys.stdout`` the caller replaced (a redirect is the caller's own choice of where the
    document goes), or a stdout or stderr that is not an open file descriptor.
    """
    global _DOCUMENT
    out = sys.__stdout__
    if out is None or sys.stdout is not out:
        return None
    if _DOCUMENT is not None:
        return _DOCUMENT
    words = list(args[: args.index("--")] if "--" in args else args)
    if "--json" not in words:
        return None
    try:
        if out.fileno() != 1:
            return None
        out.flush()
        os.fstat(2)
        kept = os.dup(1)  # not inheritable
    except (AttributeError, OSError, ValueError):
        return None
    try:
        os.dup2(2, 1)
    except OSError:
        os.close(kept)
        return None
    # The copy lives as long as the process, so nothing closes it and nothing warns that nobody did.
    _DOCUMENT = open(kept, "w", encoding=out.encoding, errors=out.errors, closefd=False)
    try:
        out.reconfigure(line_buffering=True, write_through=True)
    except (AttributeError, OSError, ValueError):  # a text layer that cannot be re-set still works
        pass
    return _DOCUMENT


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    stdin: TextIO | None = None,
) -> int:
    """Entry point. Streams default to ``sys.*``; tests pass ``StringIO``. Returns the exit code.

    With ``--json`` and no ``stdout`` given, the document is written to a private copy of the
    process's stdout and file descriptor 1 is pointed at stderr until the process ends (see
    ``_document_stream``), so a caller in the same process that prints afterwards prints to stderr.

    A stream given here stays the caller's: when its reader has gone, what would have been written
    to it is dropped, and the stream and its descriptor are left as they are.
    """
    try:
        _start.no_verb_yet()
        return _main(argv, stdout, stderr, stdin)
    except KeyboardInterrupt:
        # Before a verb began, as the streams are set up, or after it ended, as they are settled.
        words = list(sys.argv[1:] if argv is None else argv)
        return _start.interrupted(words, stdout, stderr)


def _main(
    argv: Sequence[str] | None, stdout: TextIO | None, stderr: TextIO | None, stdin: TextIO | None
) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    # Before anything is imported or opened: whatever writes from here on finds stdout moved.
    document = _document_stream(args) if stdout is None else None
    out = stdout if stdout is not None else sys.stdout if document is None else document
    own = _own_streams(stdout, stderr)
    io = _IO(
        out=_Pipe(out, own if 1 in own else None),  # type: ignore[arg-type]
        err=_Pipe(  # type: ignore[arg-type]
            sys.stderr if stderr is None else stderr, own if 2 in own else None
        ),
        inp=sys.stdin if stdin is None else stdin,
    )
    io.ascii = not _look.can_encode(getattr(io.out, "encoding", None))
    # A reader that has already gone is found before the target is imported, so what the target
    # prints there is dropped from its first line.
    io.probe()
    _settle_streams_last(own)
    store = _app_store(args)
    if store is not None and _app_wanted(io):
        return _open_app(io, store or None)
    try:
        _terminal_rendering(io, args)
    except KeyboardInterrupt:
        return _interrupted_first(io, args)
    # A reader that went away is not a result: the streams drop what it would have read (see
    # ``_Pipe``), so the code is the one the command would have had with its output read.
    code = _run(args, io)
    io.flush()
    io.err.flush()
    _settle_streams(own)
    return code


def _tty(stream: Any) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def _app_store(args: Sequence[str]) -> str | None:
    """The store the terminal app opens on when the command line names no verb: ``""``
    for none given, the ``--store`` value as typed; ``None`` when the command line is not one that
    opens the app."""
    if not args:
        return ""
    if len(args) == 2 and args[0] == "--store":
        return args[1]
    if len(args) == 1 and args[0].startswith("--store="):
        return args[0].split("=", 1)[1]
    return None


def _app_wanted(io: _IO) -> bool:
    """Whether the bare command opens the terminal app: stdin and stdout terminals, ``CI`` unset
    (set to anything, empty included, is CI) and ``TERM`` not ``dumb``."""
    return (
        _tty(io.inp)
        and _tty(io.out)
        and os.environ.get("CI") is None
        and os.environ.get("TERM") != "dumb"
    )


def _open_app(io: _IO, store: str | None) -> int:
    """The terminal app, until it is left; its exit code. A Prove that cannot import Textual says so
    in one line. What the app leaves to say once it has left the terminal (a sweep stopped
    by Ctrl-C) is printed as the command prints it."""
    try:
        from poisson_prove._cli_app import ProveApp
    except ImportError:
        io.error("the terminal app cannot start: Textual cannot be imported")
        io.err_next(f"{_COMMAND} --help")
        return 1
    except KeyboardInterrupt:
        return _interrupted_first(io, [])
    app = ProveApp(store=store)
    _start.verb_begins()
    # Textual draws on stderr; the app belongs on the terminal stdout is, so a piped stderr takes
    # stdout's terminal for as long as the app runs.
    saved = None
    if not _tty(sys.__stderr__):
        saved = os.dup(2)
        os.dup2(1, 2)
    try:
        app.run()
    finally:
        if saved is not None:
            os.dup2(saved, 2)
            os.close(saved)
    if app.after is not None:
        _terminal_rendering(io, [])
        word, sentence, nexts = app.after
        io.verdict(word, sentence)
        for label, value in app.after_details:
            io.detail(label, value)
        for command in nexts:
            io.next(command)
        io.flush()
    return int(app.return_code or 0)


def _width(stream: Any) -> int:
    try:
        return os.get_terminal_size(stream.fileno()).columns
    except (OSError, ValueError, AttributeError):
        return shutil.get_terminal_size().columns


def _terminal_rendering(io: _IO, args: Sequence[str]) -> None:
    """How output renders. A stream that is a terminal draws through a ``Terminal``: pretty when
    stdout and stderr are both terminals, ``NO_COLOR`` unset or empty, ``CI`` unset, ``TERM`` not
    ``dumb``, stdout UTF-8, and neither ``--json`` nor ``--plain`` was given, and Rich can be
    imported; otherwise plain's own wrapping. ``--json`` keeps stdout's document as it is."""
    words = list(args[: args.index("--")] if "--" in args else args)
    asked_json, asked_plain = "--json" in words, "--plain" in words
    out_tty, err_tty = _tty(io.out), _tty(io.err)
    encoding = (getattr(io.out, "encoding", "") or "").lower().replace("-", "").replace("_", "")
    styler = None
    if (
        out_tty
        and err_tty
        and not os.environ.get("NO_COLOR")
        and os.environ.get("CI") is None
        and os.environ.get("TERM") != "dumb"
        and encoding == "utf8"
        and not asked_json
        and not asked_plain
    ):
        from poisson_prove import _render_pretty

        styler = _render_pretty.styler()
    if out_tty and not asked_json:
        io.out_term = Terminal(_width(io.out), styler)
    if err_tty:
        io.err_term = Terminal(_width(io.err), styler)


def _scan_globals(args: list[str]) -> None:
    """The tokens before the verb: only the tool's own options may stand there, spelled out in
    full. An abbreviation or an unknown option is a wrong command line, named."""
    known = {*_GLOBAL_OPTIONS, "--version", "--help", "-h"}
    skip = False
    for token in args:
        if skip:
            skip = False
            continue
        if token == "--":
            return
        if not token.startswith("-"):
            return
        name = token.split("=", 1)[0]
        if name not in known:
            raise _Usage(f"unknown option {name}", [f"{_COMMAND} --help"])
        if name == "--store" and "=" not in token:
            skip = True


def _interrupted_first(io: _IO, args: Sequence[str]) -> int:
    """A Ctrl-C before the verb started: the line and the exit code of one that comes later. Under
    ``--json`` stdout holds a document or nothing, so the line is on stderr."""
    sentence = "interrupted; nothing was written"
    if "--json" in (args[: args.index("--")] if "--" in args else args):
        io.err_write(f"stopped  {sentence}\n")
    else:
        io.verdict("stopped", sentence)
    io.flush()
    io.err.flush()
    return 130


def _run(args: list[str], io: _IO) -> int:
    try:
        parser = _build_parser(io)
        _scan_globals(args)
        ns = parser.parse_args(args)
    except _Exit as exc:
        return exc.code
    except _Usage as exc:
        _write_error(io, str(exc), exc.nexts)
        return 2
    except KeyboardInterrupt:
        return _interrupted_first(io, args)
    if ns.verb is None:
        _write_error(io, "no verb given", [f"{_COMMAND} --help"])
        return 2
    _start.verb_begins()
    if ns.verb != "sweep":
        return _dispatch(ns, io, args)
    # For the whole of a sweep, a dry run and a trial call included, SIGTERM and SIGHUP are
    # taken as Ctrl-C is: until the last line is out, so a stop signal never ends the command
    # between its rows and what it says about them.
    with _stop.handling():
        code = _dispatch(ns, io, args)
        io.flush()
        io.err.flush()
        return code


def _write_error(io: _IO, message: str, nexts: Sequence[str] = ()) -> None:
    io.error(_look.reprint(_look.one_line(_look.plain_words(message))))
    for command in nexts:
        io.err_next(command)


def _refused(io: _IO, exc: core.Refusal) -> None:
    """A core refusal: its sentence as it is, then its commands."""
    for note in exc.notes:
        io.note(note)
    io.error(str(exc))
    for command in exc.next:
        io.err_next(command)


def _notes_of(io: _IO, result: Any) -> None:
    for note in getattr(result, "notes", ()):
        io.note(note)


@contextmanager
def _notes(io: _IO) -> Iterator[None]:
    """Every warning Prove raises outside the core reaches the user as one ``note:`` line; a
    library's warning is not shown."""

    package = os.path.dirname(os.path.abspath(__file__))

    def show(
        message: Any, category: Any, filename: str, lineno: int, file: Any = None, line: Any = None
    ) -> None:
        module = getattr(category, "__module__", "") or ""
        raised_here = os.path.abspath(filename).startswith(package) if filename else False
        if not module.startswith("poisson_prove") and not raised_here:
            return
        text = _look.one_line(_look.plain_words(str(message)))
        io.note(_look.reprint(text))

    with warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.showwarning = show
        yield


def _dispatch(ns: argparse.Namespace, io: _IO, argv: list[str]) -> int:
    """The single exception-to-exit-code map."""
    state = _State(
        json=bool(getattr(ns, "json", False)),
        verb=ns.verb,
        debug=bool(getattr(ns, "debug", False)),
        argv=list(argv),
        # A ladder is a dry run that prints more.
        dry_run=ns.verb == "sweep" and bool(ns.dry_run or ns.ladder),
    )
    try:
        with _notes(io):
            if ns.verb == "sweep" and ns.backend == "burla":
                raise _Usage(
                    "--backend burla is now --backend cloud, and Prove starts and stops the "
                    "cluster itself",
                    [_where_command(Path(ns.spec or _DEFAULT_SPEC), "cloud")],
                )
            if ns.verb == "sweep" and ns.backend == "cloud" and os.name == "nt":
                # Before the store is opened or the spec read; a spec that chooses the cloud is
                # refused with the same sentence once it is read.
                raise _reason.tagged(_Refusal(_where_checks.NOT_ON_WINDOWS), "setup")
            # ``where`` reads the spec, not the store: like ``init`` it needs no run to exist.
            opens_as = "init" if ns.verb == "where" else ns.verb
            with _reason.about("store"):
                store = core.open_store(getattr(ns, "store", None), verb=opens_as)
            for note in store.notes:
                io.note(note)
            _watch(state, ns, store)
            return _VERBS[ns.verb](ns, io, store, state)
    except _Usage as exc:
        _write_error(io, str(exc), exc.nexts)
        return 2
    except _Refusal as exc:
        if state.json and state.dry_run:
            sentence = _look.reprint(_look.one_line(_look.plain_words(str(exc))))
            _write_json(io, state.verb, "refused", sentence, _refused_keys(exc, None), exc.nexts)
        _write_error(io, str(exc), exc.nexts)
        return 1
    except core.Refusal as exc:
        if exc.plan is not None and not state.json:
            _print_plan(io, exc.plan)
        if state.json and exc.document is not None:
            _write_json(io, state.verb, "refused", str(exc), exc.document, exc.next)
        elif state.json and state.dry_run and not exc.usage:
            # A refused dry run always has a document: what the refusal is about, and the
            # plan's keys when the plan was made before it. A wrong command line (exit 2) and
            # the same refusal outside a dry run print none.
            _write_json(io, state.verb, "refused", str(exc), _refused_keys(exc, exc.plan), exc.next)
        _refused(io, exc)
        return 2 if exc.usage else 1
    except (ReportError, ViewerError) as exc:
        _write_error(io, str(exc), getattr(exc, "nexts", ()))
        return 1
    except core.Stopped as exc:
        # The verdict says which it was: ``failed`` for an error after work started, ``stopped``
        # for a limit the sweep file set. With --json the document names the run and counts
        # what was kept; stderr is the one error line either way.
        if state.json:
            _write_json(io, state.verb, exc.verdict, exc.sentence, exc.payload, exc.next)
        else:
            io.verdict(exc.verdict, exc.sentence)
            for label, value in exc.details:
                io.detail(label, value)
            for command in exc.next:
                io.next(command)
        io.error(exc.error)
        return 3
    except core.Interrupted as exc:
        # An interrupt is 130 whatever the state of the output: a reader that left with the
        # Ctrl-C (``| head``) gets nothing more, and the exit code carries the result.
        if state.json:
            _write_json(io, state.verb, "stopped", exc.sentence, _signalled(exc.payload), exc.next)
        else:
            io.verdict("stopped", exc.sentence)
            for label, value in exc.details:
                io.detail(label, value)
            for command in exc.next:
                io.next(command)
        io.flush()
        return 130
    except KeyboardInterrupt:
        if state.wrote is not None:
            sentence = f"interrupted; {state.wrote} was written"
        elif state.saved or state.changed():
            sentence = "interrupted"
        else:
            sentence = "interrupted; nothing was written"
        # A sweep says what stopped it, and which signal when one did; the other verbs print
        # the four keys they always have.
        payload = _signalled({"stopped_by": "interrupt"}) if state.verb == "sweep" else {}
        if state.json:
            _write_json(io, state.verb, "stopped", sentence, payload, [])
        else:
            io.verdict("stopped", sentence)
        io.flush()
        return 130
    except SystemExit as exc:
        # The target ended the process (``sys.exit`` at import or in a rollout). That would be an
        # exit code of the target's choosing, 0 included, so with --json or without it is a
        # failure with its line, exit 3.
        return _unexpected(io, state, exc)
    except Exception as exc:
        return _unexpected(io, state, exc)


def _unexpected(io: _IO, state: _State, exc: BaseException) -> int:
    """An unexpected failure: the log gets the command and the traceback, the user gets one
    line naming the log. Exit 3. A sweep that wrote its run says what it kept as a sweep that
    failed on an error Prove names does: the ``failed`` line with the command that resumes it,
    and the run's id at the end of the error line. Under ``--json`` a sweep prints its document,
    verdict ``failed``: the run and what it kept when the run was written, the plan's keys when
    only the plan was made."""
    sentence = _record_failure([_COMMAND, *state.argv], exc)
    if state.debug:
        io.err_write(_passed.reported(exc))
    failure = getattr(exc, "sweep_failure", None) if state.verb == "sweep" else None
    if not isinstance(failure, core.Failure):
        failure = None
    if state.json and state.verb == "sweep":
        if failure is not None:
            said, payload, nexts = failure.sentence or sentence, failure.payload, failure.next
        else:
            said, payload, nexts = sentence, {**state.plan_keys, "stopped_by": "error"}, ()
        _write_json(io, state.verb, "failed", said, payload, nexts)
    elif failure is not None and failure.sentence is not None:
        io.verdict("failed", failure.sentence)
        for label, value in failure.details:
            io.detail(label, value)
        for command in failure.next:
            io.next(command)
    io.error(_failure_line(sentence, failure))
    return 3


def _failure_line(sentence: str, failure: core.Failure | None) -> str:
    """The error line of an unexpected failure: ``sentence``, which names the log, and the id of
    the run when the sweep had written one."""
    run_id = failure.payload.get("run_id") if failure is not None else None
    return sentence if run_id is None else f'{sentence} (run "{run_id}")'


#: The plan's keys of a sweep's document.
_PLAN_KEYS = ("plan", "cost", "run_salt", "target_file", "design_mde", "design_paired", "ladder")


def _plan_keys(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {key: payload[key] for key in _PLAN_KEYS if key in payload}


def _refused_keys(exc: BaseException, plan: Any) -> dict[str, Any]:
    """A refused dry run's keys between ``sentence`` and ``next``: ``reason``, one word for what
    the refusal is about, and the plan's keys when the plan was made before it. No key of a run
    and none of the power gate's reading: that refusal carries its own document."""
    keys: dict[str, Any] = {"reason": _reason.of(exc) or _reason_by_kind(exc)}
    if plan is not None:
        payload = getattr(plan, "payload", None) or {}
        keys.update({key: payload[key] for key in ("run_salt", "target_file") if key in payload})
        keys.update({key: value for key, value in _plan_keys(payload).items() if key not in keys})
    return keys


def _reason_by_kind(exc: BaseException) -> str:
    """The word for a refusal that does not say what it is about, by the error it came from: a
    store's is about the store, a sampler's about the sweep file, an executor's about the run
    named. Anything else is about the sweep file, where most of what a person writes is."""
    at: BaseException | None = exc
    seen: set[int] = set()
    while at is not None and id(at) not in seen:
        seen.add(id(at))
        for kind, word in ((StoreError, "store"), (SamplerError, "spec"), (ExecutorError, "run")):
            if isinstance(at, kind):
                return word
        at = at.__cause__
    return "spec"


def _signalled(payload: Mapping[str, Any]) -> dict[str, Any]:
    """An interrupted sweep's keys, with ``signal`` after ``stopped_by`` when a stop signal
    caused the interrupt: the first that came. An interrupt nothing signalled (a rollout that
    raised it) has none."""
    name = _stop.first_signal()
    out: dict[str, Any] = {}
    for key, value in payload.items():
        out[key] = value
        if key == "stopped_by" and name is not None:
            out["signal"] = name
    return out


def _record_failure(typed: Sequence[str], exc: BaseException) -> str:
    """Append the command as typed and the traceback to the errors log; the sentence that names
    the failure and the log. The terminal app reports a failure inside it the same way."""
    where = _ERRORS_LOG
    try:
        home = Path.home()
        path = home / ".cache" / "poisson-prove" / "errors.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            fh.write(f"{stamp}  {_look.command(*typed)}\n")
            fh.write(_passed.reported(exc))
            fh.write("\n")
        if not path.is_relative_to(home):
            where = str(path)
    except Exception:  # noqa: BLE001 - the log is best effort; the line below is not
        pass
    kind = _passed.carried(exc).mask(type(exc).__name__)
    return f"an unexpected failure inside {_COMMAND} ({kind}); the details are in {where}"


def _write_json(
    io: _IO,
    verb: str,
    verdict: str,
    sentence: str,
    payload: Mapping[str, Any],
    nexts: Sequence[str] | None,
) -> None:
    """One strict JSON document: ``schema``, ``verdict`` and ``sentence`` first, the verb's own
    keys, and ``next`` last (``serve`` has none)."""
    schema = "poisson-prove.viewpair/7" if verb == "serve" else _SCHEMAS[verb]
    document: dict[str, Any] = {"schema": schema, "verdict": verdict, "sentence": sentence}
    for key, value in payload.items():
        if key != "schema":
            document[key] = value
    if nexts is not None:
        document["next"] = list(nexts)
    text = json.dumps(_look.strict(document), indent=2, allow_nan=False, ensure_ascii=io.ascii)
    io.write(text + "\n")


def _print_result(io: _IO, verb: str, result: Any) -> None:
    """A core result's document, the verb's schema in place of the result's."""
    doc = result.to_json()
    _write_json(io, verb, doc["verdict"], doc["sentence"], doc, doc["next"])


def _slug(name: str) -> str:
    """A run's name as a folder name: lower case, spaces and slashes as dashes."""
    return name.lower().replace(" ", "-").replace("/", "-")


def _add_names(node: Any, names: Mapping[str, str]) -> Any:
    """A document with ``run_name`` placed after every key named exactly ``run_id``."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            out[key] = _add_names(value, names)
            if isinstance(value, str) and key == "run_id":
                out["run_name"] = names.get(value, value)
        return out
    if isinstance(node, list):
        return [_add_names(v, names) for v in node]
    return node


def _two_runs(verb: str, words: Sequence[str]) -> tuple[str | None, str | None]:
    if len(words) == 0:
        return None, None
    if len(words) == 2:
        return words[0], words[1]
    raise _Usage(f"{verb} takes two runs or none, got {len(words)}", [f"{_COMMAND} {verb} --help"])


# ---------- rendering ----------


def _verdict_block(
    io: _IO,
    result: core.Comparison,
    saved: core.ArtifactRef | None = None,
    *,
    intervals: bool = False,
) -> None:
    """The verdict line, then its detail lines, as the result gives them, then what was saved;
    a blank line ends it. The line on how the intervals are computed is printed only with
    ``intervals``, when the text under the block prints them."""
    io.verdict(result.verdict, result.sentence)
    for label, text in result.detail:
        if label != "intervals" or intervals:
            io.detail(label, text)
    if saved is not None:
        io.detail("saved", f"{saved.kind} {_look.fmt_hash(saved.id)}")
    io.line()


def _save(
    io: _IO, store: Any, result: core.Comparison, argv: Sequence[str]
) -> core.ArtifactRef | None:
    """Save the result the verb computed; a store that cannot be written to gets one note and
    the command goes on. ``argv`` is the command as typed."""
    try:
        saved: core.ArtifactRef = core.save(store, result)
    except core.Unsaved as exc:
        io.note(str(exc))
        return None
    if saved.unrefreshed is not None:
        # The pages are derived and the previous ones stand; the one line says so and names ui.
        io.note(_look.dashboard_note(saved.unrefreshed, _look.typed_store(argv)))
    return saved


def _with_saved(doc: Mapping[str, Any], saved: core.ArtifactRef | None) -> dict[str, Any]:
    """A result's document with ``saved`` (the artifact's folder, relative to the store) before
    ``next``."""
    if saved is None:
        return dict(doc)
    out = {k: v for k, v in doc.items() if k != "next"}
    out["saved"] = saved.path
    if "next" in doc:
        out["next"] = doc["next"]
    return out


def _method_markdown(markdown: str, line: str, pair: Sequence[str] = ()) -> str:
    """``report.md`` with the method's line as a paragraph of its own at the end of the header,
    just before the picture or the first section, and the two runs by name and id before it; the
    lines under the title keep their places."""
    block = "".join(f"{entry}\n" for entry in pair) + ("\n" if pair else "") + f"method: {line}\n"
    ends = [at for mark in ("\n\n![", "\n\n## ") if (at := markdown.find(mark)) >= 0]
    if not ends:
        return f"{markdown.rstrip(chr(10))}\n\n{block}"
    at = min(ends)
    return f"{markdown[: at + 2]}{block}\n{markdown[at + 2 :]}"


def _method_html(page: str, line: str, *, pair: Sequence[str] = ()) -> str:
    """A page with the method's line as a paragraph of its own under its ``<h1>``, the two runs by
    name and id before it."""
    runs = "".join(f"\n<p>{html.escape(entry)}</p>" for entry in pair)
    return page.replace("</h1>", f"</h1>{runs}\n<p>method: {html.escape(line)}</p>", 1)


def _noted(markdown: str, page: str, line: str) -> tuple[str, str]:
    """One run's ``report.md`` and ``receipt.html`` with the run's note: a paragraph of its own
    under the title of each. The note is the user's text, so the page gets it escaped."""
    head, gap, rest = markdown.partition("\n\n")
    markdown = f"{head}\n\n{line}\n\n{rest}" if gap else f"{markdown.rstrip(chr(10))}\n\n{line}\n"
    return markdown, page.replace("</h1>", f"</h1>\n<p>{html.escape(line)}</p>", 1)


def _method_of(result: core.Comparison) -> str:
    return next(text for label, text in result.detail if label == "method")


def _method_table(results: Sequence[Any]) -> str:
    """The ``--methods all`` table: each method's counts per event, in the one form it has
    always had. The two count columns are an event's safer and worse with a kind, and its falls
    and rises (lower, higher) without one, named so in the header, and named as flagged conditions
    where some of them do not count for the verdict."""
    known = all(m.all_kinds_known() for m in results)
    apart = any(ev.counted() != ev.counts() for m in results for ev in m.by_event.values())
    ways = _facts.count_heads(("safer", "worse") if known else ("lower", "higher"), apart)
    header = ("method", "event", "pairing", *ways, "unchanged", "max_mde")
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    for m in results:
        pairing = "paired" if m.method in PAIRED_METHODS else "unpaired"
        for e in m.events:
            ev = m.by_event[e]
            n_down, n_up = (ev.n_safer, ev.n_worse) if known else (ev.n_lower, ev.n_higher)
            lines.append(
                f"| {m.method} | {e} | {pairing} | {_look.fmt_count(n_down)} | "
                f"{_look.fmt_count(n_up)} | {_look.fmt_count(ev.n_unchanged)} | "
                f"{_look.fmt_rate(ev.max_mde)} |"
            )
    return "\n".join(lines) + "\n"


def _md_cell(value: Any, column: str | None = None) -> str:
    """A table cell, in the look's forms for its column."""
    if isinstance(value, Mapping):
        return json.dumps(_look.native(value), sort_keys=True, separators=(",", ":"))
    plain = _look.native(value)
    if column is not None and _look.active():
        if column in ("config_hash", "max_mde_unchanged_cell"):
            return _look.fmt_hash(plain)
        if isinstance(plain, bool) or plain is None or isinstance(plain, str):
            return str(plain)
        if isinstance(plain, int):
            return _look.fmt_count(plain)
        if isinstance(plain, float):
            return _look.fmt_num(plain)
        return str(plain)
    if isinstance(plain, float):
        return f"{plain:.6g}"
    return str(plain)


def _coverage_block(multi: Any) -> str:
    """The coverage facts ``diff``'s text output appends, after the markdown and after the
    ``--methods all`` table."""
    frame = multi.coverage
    if frame is None:  # never from the core; a hand-built result says nothing.
        return ""
    holes = frame[~frame["comparable"]]
    counts = {cause: int((holes["cause"] == cause).sum()) for cause in CAUSES}
    cols = list(COVERAGE_COLUMNS)
    n = _look.fmt_count
    lines = [
        f"coverage: holes={n(len(holes))} (only_a={n(counts['only_a'])}, "
        f"only_b={n(counts['only_b'])}, no_outcome_a={n(counts['no_outcome_a'])}, "
        f"no_outcome_b={n(counts['no_outcome_b'])}, "
        f"no_outcome_both={n(counts['no_outcome_both'])}), "
        f"no_outcome a={n(int(frame['no_outcome_a'].sum()))} "
        f"b={n(int(frame['no_outcome_b'].sum()))}",
        "",
        "## coverage",
        "",
        "| " + " | ".join(cols) + " |",
        "|" + "|".join("---" for _ in cols) + "|",
    ]
    for record in frame.to_dict(orient="records"):
        lines.append("| " + " | ".join(_md_cell(record[col], col) for col in cols) + " |")
    return "\n".join(lines) + "\n"


def _interval_block(multi: Any) -> str:
    lines = _interval_lines(multi)
    return "\n".join([lines[0], *(f"  {line}" for line in lines[1:])]) + "\n"


def _omnibus_block(dual_root: Any) -> str:
    """The tree's root, the block ``diff``'s text output appends after the interval block."""
    n, p_ = _look.fmt_count, _look.fmt_p
    verdict = "rejected" if dual_root.rejects else "not rejected"
    sign = "<" if dual_root.rejects else ">="
    lines = [
        f'omnibus: "no cell changed" is {verdict} (p = {p_(dual_root.p_omnibus)} {sign} q '
        f"{p_(dual_root.q)}) over {_look.counted(dual_root.n_cells, 'cell')} x "
        f"{_look.counted(len(dual_root.events), 'event')}",
        f"  min-p of location and dispersion; "
        f"{_look.counted(dual_root.n_permutations, 'within-cell permutation')}, "
        f"{dual_root.scheme}, seed {dual_root.seed}",
        f"  p floor {p_(dual_root.p_floor)}: the smallest p "
        f"{_look.counted(dual_root.n_permutations, 'permutation')} can express; a p at the floor "
        "is a bound, not a measurement",
    ]
    for event in dual_root.events:
        lines.append(
            f"  location    {event}: mean delta {_look.fmt_rate(dual_root.location[event])}, "
            f"p = {p_(dual_root.p_location[event])}"
        )
    for event in dual_root.events:
        lines.append(
            f"  dispersion  {event}: rms delta {_look.fmt_rate(dual_root.dispersion[event])}, "
            f"p = {p_(dual_root.p_dispersion[event])}"
        )
    lines.append(
        f"  informative cells: {n(dual_root.n_informative_cells)} of {n(dual_root.n_cells)}; "
        f"{n(dual_root.n_uninformative_cells)} unchanged by every exchange"
    )
    return "\n".join(lines) + "\n"


def _fault_lines_head(cut: Any, fault: Any) -> str:
    n = _look.fmt_count
    return (
        f"fault lines: grouping {cut.key} ({cut.resolved_by}), "
        f"{_look.counted(cut.n_groups, 'group')}; "
        f"cells per group min {n(cut.size_min)} / median {_look.fmt_num(cut.size_median)} / "
        f"max {n(cut.size_max)}; {n(fault.n_degenerate_groups)} degenerate; "
        f"{n(cut.n_resolvable_groups)} of {_look.counted(cut.n_groups, 'group')} "
        f"{'resolves' if cut.n_groups == 1 else 'resolve'} "
        f"{_look.fmt_rate(cut.max_group_mde)} at alpha {_look.fmt_p(cut.alpha_floor)}"
    )


def _fault_lines_null(fault: Any) -> str:
    if fault.tested:
        return (
            f'  "{fault.null}" tested by BH across {_look.counted(fault.n_groups, "group")} at '
            f"q {_look.fmt_p(fault.q)}: {_look.fmt_count(fault.n_rejected_groups)} rejected"
        )
    if fault.reason == "one_group":
        return f'  "{fault.null}" not tested: one group is the whole family restated'
    return f'  "{fault.null}" not tested: the root did not reject'


def _fault_lines_group(key: str, group: Any) -> str:
    n = _look.fmt_count
    line = (
        f"  {key}={group.label}  {_look.counted(group.n_cells, 'cell')}, "
        f"{n(group.n_informative_cells)} informative, "
        f"{n(group.n_uninformative_cells)} unchanged by every exchange; "
        f"{_look.counted(group.n_a, 'unit')} in a, {n(group.n_b)} in b; "
        f"group MDE {_look.fmt_rate(group.mde)}"
    )
    if group.n_discordant is not None:
        line = f"{line}; {_look.counted(group.n_discordant, 'discordant pair')}"
    if group.p_group is None or group.q_group is None:
        return line
    verdict = "rejected" if group.rejects else "not rejected"
    return f"{line}; p {_look.fmt_p(group.p_group)}, q {_look.fmt_p(group.q_group)}: {verdict}"


def _fault_lines_block(nested: Any) -> str:
    lines = [_fault_lines_head(nested.grouping, nested.fault_lines)]
    for refusal in nested.grouping.refused:
        lines.append(
            f"  refused {refusal.key} ({refusal.rung}): {refusal.reason}; "
            f"{_look.reprint(refusal.detail)} next: {refusal.next_rung}"
        )
    lines.append(_fault_lines_null(nested.fault_lines))
    if nested.fault_lines.tested:
        lines.append(
            f"  group p floor {_look.fmt_p(nested.root.p_floor)}: the same "
            f"{_look.counted(nested.root.n_permutations, 'permutation')}; a group p at the "
            "floor is a bound, not a measurement"
        )
    for group in nested.fault_lines.groups:
        lines.append(_fault_lines_group(nested.grouping.key, group))
    return "\n".join(lines) + "\n"


def _rate_or_none(value: float) -> str:
    return "none" if math.isnan(value) else _look.fmt_rate(value)


def _cells_head(leaves: Any, bound: Any) -> str:
    n = _look.fmt_count
    if leaves.tested:
        return (
            f'cells: "{leaves.null}" tested by BH within each of '
            f"{_look.counted(leaves.n_families, 'rejecting group')} at q "
            f"{_look.fmt_p(leaves.q)}: {n(leaves.n_rejected)} of {n(leaves.n_tests)} rejected"
        )
    if leaves.reason == "depth":
        return f"cells: not tested: depth {n(bound.depth_configured)}"
    if leaves.reason == "root_not_rejected":
        return "cells: not tested: the root did not reject"
    return "cells: not tested: no group rejected"


def _cells_family(family: Any) -> str:
    return (
        f"  {family.key}={family.label}  {_look.counted(family.n_tests, 'test')}, "
        f"{_look.fmt_count(family.n_rejected)} rejected; cell MDE median "
        f"{_rate_or_none(family.mde_median)} / max {_rate_or_none(family.mde_max)}"
    )


def _cells_leaf(leaf: Any) -> str:
    config = ", ".join(f"{key}={value}" for key, value in leaf.config.items())
    return (
        f"    {config}  {leaf.event}: delta {_look.fmt_rate(leaf.delta)}, "
        f"q {_look.fmt_p(leaf.q_within)}, MDE {_facts.limits_shown(vars(leaf), _look.fmt_rate)}"
    )


def _cells_block(nested: Any) -> str:
    lines = [_cells_head(nested.leaves, nested.bound)]
    for family in nested.leaves.families:
        lines.append(_cells_family(family))
        for leaf in family.cells:
            if leaf.rejects:
                lines.append(_cells_leaf(leaf))
    return "\n".join(lines) + "\n"


def _bound_block(bound: Any) -> str:
    n = _look.fmt_count
    lines = [
        f"bound: depth {n(bound.depth)} ({n(bound.depth_configured)} configured); "
        f"outer-nodes false discovery rate at most {_look.fmt_rate(bound.bound)} = "
        f"2 x {n(bound.depth)} x {_look.fmt_p(bound.q)} x {_look.fmt_rate(bound.delta_star)}",
        "  Yekutieli (2008) Corollary A.2, which assumes each p-value is independent of its "
        "ancestors; this tree's group and root statistics aggregate their own cells, so that "
        "assumption is not established here",
    ]
    return "\n".join(lines) + "\n"


def _write_summary(io: _IO, result: core.Comparison) -> None:
    """Inference line when inferred, each event's counts, the method by the name ``diff`` gives
    it, and the trade line when present."""
    multi = result.multi
    inferred = multi.inferred_line()
    if inferred is not None:
        io.line(inferred)
    counts, _, _ = multi.headline().partition("\n")
    io.line(counts)
    flags = _facts.flags_words(multi.method, multi.q, multi.n_tests)
    io.line(f"method: {_method_of(result)}{flags}")
    trade = multi.trade_line()
    if trade is not None:
        io.line(trade)


def _cluster_words(detail: Mapping[str, Any]) -> str | None:
    """One of the cluster's progress lines (``rehearsed``, before it is started, then
    ``starting``, ``ready``, ``stopping``, ``stopped``) as the command line and the terminal app
    both show it; ``None`` for any other phase."""
    phase = detail.get("phase")
    n = int(detail.get("nodes", 0) or 0)
    nodes = f"{_look.fmt_count(n)} node{'s' if n != 1 else ''}"
    seconds = _look.fmt_duration(float(detail.get("seconds", 0.0) or 0.0))
    if phase == "starting":
        return (
            f"starting  {n} × {detail['machine_type']} in {detail['region']}  "
            f"{_look.fmt_count(int(detail.get('ready', 0)))} of {_look.fmt_count(n)} ready"
            f" · {seconds}"
        )
    if phase == "ready":
        return f"ready  {nodes} · {_look.fmt_count(int(detail['vcpus']))} vCPU · {seconds}"
    if phase == "stopping":
        return "stopping  the cluster"
    if phase == "stopped":
        return f"stopped  {nodes}, up {seconds}"
    if phase == "rehearsed":
        return f"rehearsed  {detail['sentence']}"
    return None


class TimeLeft:
    """How long a sweep on this machine still takes: its rollouts run one at a time, so those that
    ended since it started say how long the rest will. It is made just before the sweep starts,
    since the sweep's own ``started`` is sent only once its first rollout has ended. A resumed sweep
    counts none it did not run itself, and one that stops after ``limit`` rollouts has only those to
    run."""

    def __init__(self, limit: int | None = None) -> None:
        self.began = time.monotonic()
        self.held = 0
        self.limit = limit

    def begin(self, detail: Mapping[str, Any]) -> None:
        """At ``started`` or ``resumed``: the rollouts the run held before this sweep."""
        self.held = int(detail.get("already_stored", 0))

    def words(self, done: int, total: int) -> str:
        """`` · about 2 min 42 s left``; empty before the first rollout has ended, once the last
        has, and for less than a second."""
        ended = done - self.held
        last = total if self.limit is None else min(total, self.held + self.limit)
        if ended < 1 or done >= last:
            return ""
        left = (time.monotonic() - self.began) / ended * (last - done)
        if left < 1:
            return ""
        shown = f"{round(left)} s" if round(left) < 60 else _look.fmt_duration(round(left))
        return f" · about {shown} left"


def time_left(planned: core.Plan) -> TimeLeft | None:
    """What times a plan's sweep: one on this machine alone, where rollouts run one at a time."""
    if planned.inner.backend != "local":
        return None
    return TimeLeft(planned.options.get("max_rollouts"))


class _Progress:
    """The sweep's progress events as ``done/total`` on stderr: one live line when stderr is a
    terminal (pretty removes it when the work ends), else one line per tenth, counts with
    separators. ``left``, given for a sweep on this machine, stands beside the count."""

    def __init__(self, io: _IO, left: TimeLeft | None = None) -> None:
        self.io = io
        self.left = left
        self.live = io.err_term is not None
        self.decile = 0
        self.dirty = False
        self.shown_starting = False

    def __call__(self, event: Any) -> None:
        doc = event.to_json()
        if doc["kind"] == "cluster":
            self.cluster(doc["detail"])
            return
        if doc["kind"] in ("started", "resumed") and self.left is not None:
            self.left.begin(doc["detail"])
        if doc["kind"] != "progress":
            return
        # Between two printed lines a reader may leave; the next rollout's own print should not
        # be what finds out.
        self.io.probe()
        done, total = int(doc["detail"]["done"]), int(doc["detail"]["total"])
        text = f"{_look.fmt_count(done)}/{_look.fmt_count(total)}"
        if self.left is not None:
            text += self.left.words(done, total)
        if self.live:
            self.io.flush()
            self.io.progress(text)
            self.dirty = True
            return
        decile = done * 10 // total if total else 10
        if decile > self.decile:
            self.decile = decile
            self.io.err_write(f"{text}\n")
            self.io.err.flush()

    def cluster(self, detail: Mapping[str, Any]) -> None:
        """The cluster's lines on stderr: a live line in a terminal, each once when piped. What a
        rehearsal found stays on the screen: it is the one place a first rollout that failed
        quietly shows before the nodes start."""
        phase = detail.get("phase")
        if phase == "note":
            self.io.note(str(detail["sentence"]))
            return
        text = _cluster_words(detail)
        if text is None:
            return
        if self.live and phase != "rehearsed":
            self.io.progress(text)
            self.dirty = True
            return
        if phase == "starting":
            if self.shown_starting:
                return
            self.shown_starting = True
        self.io.err_write(f"{text}\n")
        self.io.err.flush()

    def finish(self) -> None:
        if self.dirty:
            self.io.progress_end()


def _print_plan(io: _IO, p: core.Plan) -> None:
    io.verdict("plan", p.sentence)
    if p.ladder is not None:
        io.verdict("ladder", p.ladder.sentence)
        io.table(p.ladder.table, numeric=frozenset({1}), indent=2)
        for size, command in p.ladder.picks:
            io.code(f"  pick {size}  {command}", f"pick {size}")
        for label, value in p.ladder.details:
            io.detail(label, value)
    for line in p.lines:
        io.line(f"  {line}")
    if p.order_line is not None:
        io.line(f"  {p.order_line}")
    if p.design_line is not None:
        io.line(p.design_line)
    if p.paired_line is not None:
        io.line(p.paired_line)


# ---------- sweep ----------


def _sweep_overrides(ns: argparse.Namespace, state: _State) -> dict[str, Any]:
    keys = (
        "target",
        "replicates",
        "backend",
        "image",
        "salt",
        "pair_with",
        "resume",
        "name",
        "note",
        "max_mde",
        "episode_timeout",
        "max_rollouts",
        "batch_size",
        "concurrency",
        "infra_retries",
        "max_cost",
        "est_seconds",
        "app_name",
        "ladder",
    )
    out = {key: getattr(ns, key, None) for key in keys}
    out["typed"] = _as_a_dry_run(state.argv) if ns.ladder else list(state.argv)
    out["spec_typed"] = ns.spec
    out["dry_run"] = state.dry_run
    out["try"] = bool(getattr(ns, "try_once", False))
    return out


def _as_a_dry_run(argv: Sequence[str]) -> list[str]:
    """The words of a ``--ladder`` as the dry run it is, ``--dry-run`` in them once. A refusal's
    ``next:`` lines are made of these: the ladder above them has answered, and what the person
    tries next is a size of their own."""
    from poisson_prove.core._ops import drop_flags

    asked = ("--ladder", "--dry-run")
    first = min(argv.index(flag) for flag in asked if flag in argv)
    return [*argv[:first], "--dry-run", *drop_flags(argv[first:], *asked)]


#: A seed as ``--seed`` takes it: ASCII decimal digits, no sign, no leading zero.
_SEED_DIGITS = re.compile(r"0|[1-9][0-9]*")


def _seed_of(text: str) -> int:
    """``--seed`` as the whole number it names, or a wrong command line."""
    if text.isascii() and _SEED_DIGITS.fullmatch(text) and int(text) <= _SEED_TOP:
        return int(text)
    raise _Usage(
        f"--seed takes a whole number from 0 to {_SEED_TOP} (2^63 - 1), written in decimal "
        f"digits with no sign and no leading zero; got {_look.shown(text)}",
        [f"{_COMMAND} sweep --help"],
    )


def _strict_json_object(text: str) -> dict[str, Any]:
    """A JSON object read strictly: no ``NaN`` or infinity, no number a 64-bit float cannot
    hold, no key given twice, an object at the top. Raises ``ValueError`` saying what is wrong;
    the object keeps its keys in the order given and each value as ``json`` reads it."""

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        held: dict[str, Any] = {}
        for key, value in items:
            if key in held:
                raise ValueError(f"the key {json.dumps(key)} is given twice in one object")
            held[key] = value
        return held

    def constant(word: str) -> Any:
        raise ValueError(f"{word} is not a JSON number")

    def check(value: Any) -> None:
        if isinstance(value, dict):
            for item in value.values():
                check(item)
        elif isinstance(value, list):
            for item in value:
                check(item)
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError("a number is too large for a 64-bit float")
        elif isinstance(value, int) and not isinstance(value, bool):
            try:
                float(value)
            except OverflowError:
                raise ValueError("an integer is too large for a 64-bit float") from None

    value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    if not isinstance(value, dict):
        raise ValueError(f"the top level is {type(value).__name__}, not an object")
    check(value)
    return value


def _config_of(text: str) -> dict[str, Any]:
    """``--config`` as the object it gives: JSON on the command line, or ``@PATH``, the same
    read from that file as UTF-8. Anything else is a wrong command line."""
    from poisson_prove.store import config_hash

    shown = "--config"
    if text.startswith("@"):
        path = text[1:]
        shown = f"--config @{path}"
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            why = exc.strerror if isinstance(exc, OSError) and exc.strerror else "not UTF-8 text"
            raise _Usage(
                f"{shown}: the file {_look.shown(path)} cannot be read ({why.lower()}); --config "
                "takes a JSON object, or @PATH to read one from a file",
                [f"{_COMMAND} sweep --help"],
            ) from None
    try:
        config = _strict_json_object(text)
        config_hash(config)
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        reason = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        raise _Usage(
            f"{shown} takes one JSON object, read as strict JSON: {reason}",
            [f"{_COMMAND} sweep --help"],
        ) from None
    return config


def _named_case(ns: argparse.Namespace) -> dict[str, Any]:
    """The case ``--config`` and ``--seed`` name, read and checked before the spec is: the
    overrides they add to the trial's plan, empty for a plain trial."""
    config, seed = getattr(ns, "config", None), getattr(ns, "seed", None)
    if config is None and seed is None:
        return {}
    if seed is not None and ns.salt is not None:
        raise _Usage(
            "--seed names the seed, and --salt derives one; give one of the two",
            [f"{_COMMAND} sweep --help"],
        )
    sizing = [
        flag
        for flag, value in (("--replicates", ns.replicates), ("--max-mde", ns.max_mde))
        if value is not None
    ]
    if sizing:
        raise _Usage(
            f"{' and '.join(sizing)} size a sweep, and a case named by --config or --seed is one "
            "call, not sized",
            [f"{_COMMAND} sweep --help"],
        )
    named: dict[str, Any] = {"named": True}
    if config is not None:
        named["case_config"] = _config_of(config)
    if seed is not None:
        named["case_seed"] = _seed_of(seed)
    return named


def _plain_trial(ns: argparse.Namespace, state: _State) -> str:
    """The trial as typed, without the options ``--try`` does not take."""
    from poisson_prove.core._ops import drop_flags, drop_option

    words = drop_option(state.argv, "--pair-with")
    if ns.resume not in (None, _LATEST_PARTIAL):
        words = drop_option(words, "--resume")
    return _look.command(_COMMAND, *drop_flags(words, "--dry-run", "--ladder", "--resume"))


def _cmd_try(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    """``sweep --try``: check the setup as ``--dry-run`` does, say what the one call is, ask, make
    the call in a process of its own and say how it ended. Nothing is stored. What the rollout
    writes goes to stderr as it arrives, never to stdout. Exit 0 for a call that returned an
    Episode the sweep could store and for a no at the question; 1 for a call that was made and
    did not, and for a setup the check refuses; 2 for a wrong command line, which a stdin that is
    not a terminal without ``--yes`` is here."""
    given = [
        flag
        for flag, on in (
            ("--dry-run", ns.dry_run),
            ("--ladder", ns.ladder),
            ("--resume", ns.resume is not None),
            ("--pair-with", ns.pair_with is not None),
        )
        if on
    ]
    if given:
        raise _Usage(
            f"--try calls the rollout once and stores nothing; it takes no {', '.join(given)}",
            [_plain_trial(ns, state), f"{_COMMAND} sweep --help"],
        )
    named = _named_case(ns)
    planned = core.plan(None, store=store, overrides={**_sweep_overrides(ns, state), **named})
    state.plan_keys = _plan_keys(planned.payload)
    _notes_of(io, planned)
    if not ns.json:
        io.verdict("try", core.trial_sentence(planned))
        io.detail("cost", core.trial_cost(planned))
    if not ns.yes and not io.inp.isatty():
        raise _Usage(
            "stdin is not a terminal, so the question before the call cannot be asked; --yes "
            "makes the call without it",
            [_with_option(planned.options["typed_named"], "--yes")],
        )
    if not ns.yes:
        io.err_write("Call it? [y/N] ")
        io.err.flush()
        answer = io.inp.readline().strip().lower()
        if answer not in ("y", "yes"):
            sentence = "the rollout was not called: declined at the question; nothing was run"
            if ns.json:
                _write_json(io, "sweep", "stopped", sentence, {}, [])
            else:
                io.verdict("stopped", sentence)
            return 0
    try:
        io.flush()
    except (OSError, ValueError):
        pass
    last = {"text": "\n"}

    def passed_on(stream: str, text: str) -> None:
        # The rollout's stdout and stderr both: stdout holds Prove's own lines and nothing else.
        io.err.write(text)
        io.err.flush()
        last["text"] = text[-1:]

    try:
        result = core.try_once(planned, on_output=passed_on)
    finally:
        if last["text"] != "\n":
            # What the rollout left without a newline at its end does not run into Prove's lines.
            io.err.write("\n")
            io.err.flush()
    _notes_of(io, result)
    if result.failed:
        if state.debug and result.traceback:
            io.err_write(result.traceback)
        io.error(result.error or result.sentence)
        for label, value in result.frames:
            io.err_detail(label, value)
        for command in result.next:
            io.err_next(command)
        if ns.json:
            # The call was made and did not end in a good Episode: one document says so, after
            # the stderr lines, which are the same with --json or without.
            _write_json(io, "sweep", result.verdict, result.sentence, result.payload, result.next)
        return 1
    if ns.json:
        _write_json(io, "sweep", result.verdict, result.sentence, result.payload, result.next)
        return 0
    io.verdict(result.verdict, result.sentence)
    for label, value in result.details:
        io.detail(label, value)
    for command in result.next:
        io.next(command)
    return 0


def _cmd_sweep(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    if ns.try_once:
        return _cmd_try(ns, io, store, state)
    if ns.ladder:
        _whole_designs_only(ns, state)
    given = [flag for flag in ("config", "seed") if getattr(ns, flag, None) is not None]
    if given:
        raise _Usage(
            f"{' and '.join('--' + flag for flag in given)}: given only with --try, to name the "
            "one case it calls",
            [f"{_COMMAND} sweep --help"],
        )
    try:
        planned = core.plan(None, store=store, overrides=_sweep_overrides(ns, state))
    except core.Refusal as exc:
        if not state.dry_run:
            _stop_left_behind_ledger(io, store, Path(ns.spec or _DEFAULT_SPEC), exc)
        raise
    state.plan_keys = _plan_keys(planned.payload)
    _notes_of(io, planned)
    if not ns.json:
        _print_plan(io, planned)
    if state.dry_run:
        if ns.json:
            _print_result(io, "sweep", planned)
        else:
            for command in planned.next:
                io.next(command)
        return 0
    if not ns.yes and not io.inp.isatty():
        raise _Refusal(
            "stdin is not a terminal, so the question after the plan cannot be asked",
            [_with_option(planned.options["typed_named"], "--yes")],
        )
    if not ns.yes:
        io.err_write("Proceed? [y/N] ")
        io.err.flush()
        answer = io.inp.readline().strip().lower()
        if answer not in ("y", "yes"):
            raise _Refusal("declined at the question; nothing was run")
    from poisson_prove.core._ops import as_run

    state.plan_keys = _plan_keys(as_run(planned).payload)
    progress = _Progress(io, time_left(planned))
    state.watch(store.root)
    try:
        result = core.start(planned, on_event=progress)
    finally:
        progress.finish()
    _notes_of(io, result)
    if ns.json:
        _print_result(io, "sweep", result)
    else:
        io.verdict(result.verdict, result.sentence)
        for label, value in result.details:
            io.detail(label, value)
        for command in result.next:
            io.next(command)
    if result.error is not None:
        io.error(result.error)
    return 3 if result.stopped else 0


def _whole_designs_only(ns: argparse.Namespace, state: _State) -> None:
    """Refuse ``--ladder`` beside an option that runs part of a design: a row's replicates and its
    price are a whole one's."""
    from poisson_prove.core._ops import drop_flags, drop_option

    given = [
        flag
        for flag, value in (("--resume", ns.resume), ("--max-rollouts", ns.max_rollouts))
        if value is not None
    ]
    if not given:
        return
    words = drop_option(state.argv, "--max-rollouts")
    if ns.resume == _LATEST_PARTIAL:
        words = drop_flags(words, "--resume")
    elif ns.resume is not None:
        words = drop_option(words, "--resume")
    raise _Usage(
        f"each row of --ladder is a whole design; it takes no {' or '.join(given)}",
        [_look.command(_COMMAND, *words)],
    )


def _stop_left_behind_ledger(io: _IO, store: Any, spec: Path, refused: core.Refusal) -> None:
    """A cloud sweep refused at its plan because the ledger cannot be read never gets to stop what
    an earlier sweep left, so it is stopped here. Raises when that has more to say than the
    refusal: the nodes may still be up, or whose charge the ledger may lack."""
    from poisson_prove import _where, executor_cloud

    if not isinstance(refused.__cause__, executor_cloud.CloudLedgerError):
        return
    # The account is asked for as ``where`` asks for it: a refused plan does not say which it was.
    kind, answers = _where.current(spec)
    account = _where.ready(kind, answers).account if kind == "cloud" else None
    if account is None:
        return
    try:
        _stop_what_was_left(io, store, answers, account)
    except (executor_cloud.CloudLedgerError, executor_cloud.CloudStopUnconfirmed) as exc:
        nexts = [_where.on_spec(command, spec) for command in getattr(exc, "nexts", ())]
        raise _Refusal(_where.on_spec(str(exc), spec), nexts) from None
    except executor_cloud.CloudRefusal:
        return  # another sweep's or a stranger's cluster is not touched; the refusal stands


# ---------- init ----------


def _cmd_init(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    """Write one sweep spec and nothing else, or with ``--agent`` the setup for the person's own
    coding agent. In a terminal it then asks where sweeps should run; off one, under ``--json``
    or with ``--runs-on``, it asks nothing. With ``--demo`` it writes the demo agent and asks
    nothing."""
    if ns.demo:
        given = [
            flag
            for flag, on in (
                ("--example", ns.example),
                ("--target", ns.target is not None),
                ("--out", ns.out is not None),
                ("--runs-on", ns.runs_on is not None),
                ("--agent", ns.agent),
                ("--print", ns.print),
            )
            if on
        ]
        if given:
            raise _Usage(
                f"--demo writes the demo agent; it takes no {', '.join(given)}",
                [f"{_COMMAND} init --demo", f"{_COMMAND} init --help"],
            )
        return _cmd_init_demo(ns, io, state)
    if ns.with_setup:
        raise _Usage(
            "--with-setup goes with --demo",
            [f"{_COMMAND} init --demo --with-setup", f"{_COMMAND} init --help"],
        )
    if ns.agent:
        given = [
            flag
            for flag, on in (
                ("--example", ns.example),
                ("--target", ns.target is not None),
                ("--out", ns.out is not None),
                ("--runs-on", ns.runs_on is not None),
            )
            if on
        ]
        if given:
            raise _Usage(
                f"--agent writes the setup for your coding agent; it takes no {', '.join(given)}",
                [f"{_COMMAND} init --agent", f"{_COMMAND} init --help"],
            )
        if ns.print and ns.json:
            raise _Usage(
                "--print prints the skill itself; it takes no --json",
                [f"{_COMMAND} init --agent --print"],
            )
        return _cmd_init_agent(ns, io, state)
    if ns.repo is not None or ns.print:
        flag = "--repo" if ns.repo is not None else "--print"
        repo = _look.option("--repo", ns.repo) if ns.repo is not None else []
        shown = _look.command(_COMMAND, "init", "--agent", *repo)
        if ns.print:
            raise _Usage(
                f"{flag} goes with --agent", [shown + " --print", f"{_COMMAND} init --help"]
            )
        raise _Usage(
            "--repo goes with --agent or --demo",
            [shown, _look.command(_COMMAND, "init", "--demo", *repo), f"{_COMMAND} init --help"],
        )
    if ns.runs_on == "cloud":
        _refuse_cloud_on_windows()
    written = core.init(
        ns.out, example=ns.example, target=ns.target, force=ns.force, typed=state.argv
    )
    spec = Path(written.paths[0])
    state.wrote = _look.one_line(str(spec))
    if ns.json:
        if ns.runs_on is None:
            _print_result(io, "init", written)
            return 0
        # ``--runs-on`` under ``--json``: the same document, with where the spec runs, whether
        # that is ready on this machine, and the next that follows from it.
        placed = _place(io, spec, ns.runs_on, {}, state, ask=False, yes=True)
        doc = dict(written.to_json())
        doc.update(runs_on=placed.choice, ready=not placed.readiness.failed)
        nexts = list(written.next) if placed.choice == "local" else placed.nexts
        _write_json(io, "init", doc["verdict"], doc["sentence"], doc, nexts)
        return 0
    io.verdict("ok", written.sentence)
    ask = ns.runs_on is None and _tty(io.inp) and _tty(io.err)
    choice = ns.runs_on or (_ask_where(io, spec) if ask else "local")
    if choice == "local":
        for command in written.next:
            io.next(command)
        return 0
    try:
        placed = _place(io, spec, choice, {}, state, ask=ask, yes=not ask)
    except _Refusal as exc:
        # The spec is written and runs on this machine; ``where`` asks again.
        raise _Refusal(str(exc), [_where_command(spec, choice)]) from None
    _print_placed(io, placed, verdict=False)
    return 0


def _cmd_init_demo(ns: argparse.Namespace, io: _IO, state: _State) -> int:
    written = core.init_demo(ns.repo, with_setup=ns.with_setup, force=ns.force, typed=state.argv)
    if ns.json:
        _print_result(io, "init", written)
        return 0
    io.verdict("ok", written.sentence)
    for path in written.payload["wrote"]:
        io.detail("wrote", path)
    for line in written.next:
        io.next(line)
    return 0


def _cmd_init_agent(ns: argparse.Namespace, io: _IO, state: _State) -> int:
    written = core.init_agent(ns.repo, force=ns.force, write=not ns.print, typed=state.argv)
    if ns.print:
        io.write(written.text)
        return 0
    if ns.json:
        _print_result(io, "init", written)
        return 0
    io.verdict("ok", written.sentence)
    for path in written.payload["wrote"]:
        io.detail("wrote", path)
    if ns.repo is not None and _another_folder(ns.repo):
        # The skill is read from the folder the coding agent is opened in.
        io.detail("open", f"your coding agent in {ns.repo}")
    io.detail("prompt", written.payload["prompt"])
    # The prompt is where the person says what else to compare; the skill adds no axis unasked.
    io.detail("more", "to compare more than your cases, add it to the prompt in your own words")
    for line in written.next:
        io.next(line)
    return 0


def _another_folder(folder: str) -> bool:
    """Whether ``folder`` is another folder than the one the command runs in, read after links
    and relative parts are resolved."""
    try:
        return Path(folder).resolve() != Path.cwd().resolve()
    except OSError:
        return True


# ---------- diff / report / check ----------


#: The options that shape a machine section of ``diff``'s output: each asks for that section by
#: name, so typing one prints the full output.
_SHAPING_OPTIONS = ("--by", "--depth", "--permutations", "--seed", "--max-group-mde")
#: The plain reading's table: the terminal app's conditions screen without its ``p`` and ``q``.
_CONDITION_COLUMNS = ("condition", "event", "before", "after", "change", "verdict", "rise", "fall")


def _typed(argv: Sequence[str], options: Sequence[str]) -> bool:
    """Whether any of ``options`` was typed, as ``--name VALUE`` or ``--name=VALUE``."""
    return any(word == name or word.startswith(f"{name}=") for word in argv for name in options)


def _share_cell(share: Mapping[str, Any] | None) -> str:
    return "none" if share is None else _look.fmt_rate(share["value"])


def _limit_cell(record: Mapping[str, Any], way: str) -> str:
    """A direction's limit as a number, or the reason it has none."""
    value = record.get(f"mde_{way}")
    if value is None:
        return str(record.get(f"mde_{way}_note") or "none detectable")
    return _look.fmt_rate(value)


def _conditions_rows(result: core.Comparison) -> list[list[str]]:
    """The plain reading's one table, its first row the header: a row per condition and event,
    ordered by the condition's axis values and then by the event in the order the verdict names
    them, so what one condition did stays on adjacent rows."""
    multi = result.multi
    events = multi.ordered_events()
    rank = {event: i for i, event in enumerate(events)}
    entries = [(event, record) for event in events for record in multi.by_event[event].records()]
    entries.sort(key=lambda item: (_look.axis_order(item[1]["config"]), rank[item[0]]))
    rows = [list(_CONDITION_COLUMNS)]
    for event, record in entries:
        delta = record.get("delta")
        rows.append(
            [
                _look.condition_words(record["config"]),
                event,
                _share_cell(record.get("share_a")),
                _share_cell(record.get("share_b")),
                "none" if delta is None else _look.fmt_signed(delta),
                str(record["verdict"]),
                _limit_cell(record, "rise"),
                _limit_cell(record, "fall"),
            ]
        )
    return rows


def _plain_reading(io: _IO, result: core.Comparison) -> None:
    """What ``diff`` prints after the verdict block by default: which events were compared when
    none was named, the table of the conditions, what the comparison left out (in words, only when
    there is any), and the flag that prints the rest."""
    multi = result.multi
    n = _look.fmt_count
    inferred = multi.inferred_line()
    if inferred is not None:
        io.line(inferred)
        io.line()
    io.table(_conditions_rows(result), numeric=frozenset({2, 3, 4}))
    if result.others:
        # The methods' table keeps the one form it has always had.
        with _look.rule10():
            io.write("\n" + _method_table([multi, *result.others.values()]))
    io.line()
    left_out = _facts.not_compared(multi)
    if left_out is not None:
        io.detail("not compared", left_out)
    frame = multi.coverage
    if frame is not None:
        before, after = int(frame["no_outcome_a"].sum()), int(frame["no_outcome_b"].sum())
        if before or after:
            io.detail(
                "no outcome",
                f"{_look.counted(before, 'episode')} of the first run and {n(after)} of the second "
                "ended with none, and are in neither the shares nor the tests",
            )
    if multi.truncated:
        io.detail(
            "cut",
            f"{_look.counted(multi.truncated, 'episode')} "
            f"{'reached or ran past' if getattr(multi, 'horizons_differ', False) else 'ran past'} "
            f"the comparison's horizon of {_look.fmt_num(multi.horizon)} and "
            f"{'counts' if multi.truncated == 1 else 'count'} as not having "
            "ended by it",
        )
    io.detail(
        "more",
        "--full prints the per-event tables by hash, the coverage, the omnibus, the fault lines "
        "and the bound",
    )


def _full_reading(io: _IO, result: core.Comparison, nested: Any) -> None:
    """Every machine section, in the order ``diff`` has always printed them, from the tree the
    caller grew before anything was printed."""
    multi = result.multi
    with _look.rule10():
        io.write(multi.to_markdown())
        if result.others:
            io.write("\n" + _method_table([multi, *result.others.values()]))
        coverage = _coverage_block(multi)
        if coverage:
            io.write("\n" + coverage)
        io.write("\n" + _interval_block(multi))
        io.write("\n")
        io.write(_omnibus_block(nested.root))
        io.write("\n")
        io.write(_fault_lines_block(nested))
        io.write("\n")
        io.write(_cells_block(nested))
        io.write("\n")
        io.write(_bound_block(nested.bound))


def _cmd_diff(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    if ns.conversations and not ns.json:
        # Refused before any run is read or anything saved: the text of diff has no list.
        raise _Usage(
            "--conversations needs --json: the conversations are listed only in the JSON document",
            [_with_option(state.argv, "--json")],
        )
    a, b = _two_runs("diff", ns.runs)
    result = core.compare(
        store,
        a,
        b,
        events=ns.event,
        method=ns.method,
        q=ns.q,
        methods=ns.methods,
        by=ns.by,
        permutations=ns.permutations,
        seed=ns.seed,
        max_group_mde=ns.max_group_mde,
        depth=ns.depth,
        typed=state.argv,
        conversations=ns.conversations,
    )
    _notes_of(io, result)
    saved = _save(io, store, result, state.argv) if ns.save else None
    if ns.json:
        doc = _with_saved(result.to_json(), saved)
        _write_json(io, "diff", doc["verdict"], doc["sentence"], doc, doc["next"])
        return 0
    full = ns.full or _typed(state.argv, _SHAPING_OPTIONS)
    # The tree grows before anything is printed: a refusal of one of its options leaves stdout
    # empty, as every refusal does.
    nested = result.tree if full else None
    _verdict_block(io, result, saved, intervals=full)
    if full:
        _full_reading(io, result, nested)
    else:
        _plain_reading(io, result)
    typed_store = _look.typed_store(state.argv)
    for command in result.next:
        io.write("\n")
        # The document's ``next`` names no store: ``diff/1`` is read and kept away from the folder
        # the command was typed in. A person runs the printed line in that folder.
        io.next(_look.command(*_look.split(command), *typed_store))
    return 0


def _ns_argv(ns: argparse.Namespace) -> list[str]:
    return list(getattr(ns, "typed", []))


def _prepare_out_dir(
    ns: argparse.Namespace, default: str, named: Sequence[str] | None = None
) -> Path:
    """Refuse a non-empty ``--out`` before any work unless ``--force``; nothing is created yet."""
    out_dir = Path(ns.out) if ns.out else Path(default)
    if out_dir.exists():
        if not out_dir.is_dir():
            raise _Refusal(f"--out {out_dir} exists and is not a folder")
        if any(out_dir.iterdir()) and not ns.force:
            raise _Refusal(
                f"--out {out_dir} exists and is not empty",
                [_with_option(named if named is not None else _ns_argv(ns), "--force")],
            )
    return out_dir


@contextmanager
def _staged(out_dir: Path) -> Iterator[Path]:
    """A folder to write into that becomes ``out_dir`` last: an interrupt or a failure while
    writing leaves no half-written folder behind."""
    parent = Path(os.path.abspath(out_dir)).parent
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.", dir=parent))
    mask = os.umask(0)
    os.umask(mask)
    os.chmod(staging, 0o777 & ~mask)
    try:
        yield staging
        if out_dir.exists():
            for item in staging.iterdir():
                target = out_dir / item.name
                if target.is_dir():
                    shutil.rmtree(target)
                elif target.exists():
                    target.unlink()
                shutil.move(str(item), str(target))
            shutil.rmtree(staging, ignore_errors=True)
        else:
            os.replace(staging, out_dir)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _write_report_files(
    io: _IO,
    out_dir: Path,
    report: MultiReport | SurvivalReport,
    receipt: MultiReport | SurvivalReport,
    bundle: Any = None,
    method_line: str | None = None,
    pair: Sequence[str] = (),
    note: str | None = None,
) -> list[Path]:
    written: list[Path] = []
    with _staged(out_dir) as staging:
        with _look.rule10():
            markdown, page, figure = report.to_markdown(), receipt.to_html(), report.to_svg()
        if bundle is not None:
            markdown, page = bundle.fold_markdown(markdown), bundle.fold_html(page)
        if note:
            markdown, page = _noted(markdown, page, f"note  {note}")
        if method_line is not None:
            markdown = _method_markdown(markdown, method_line, pair)
            page = _method_html(page, method_line, pair=pair)
        (staging / "report.md").write_text(markdown, encoding="utf-8")
        (staging / "heatmap.svg").write_text(figure, encoding="utf-8")
        (staging / "receipt.html").write_text(page, encoding="utf-8")
        written.extend(out_dir / name for name in _REPORT_FILES)
        if bundle is not None:
            for name, text in bundle.texts.items():
                (staging / name).write_text(text, encoding="utf-8")
                written.append(out_dir / name)
    return written


def _wrote_sentence(out_dir: Path, written: Sequence[Path]) -> str:
    count = len(written)
    return f"wrote {out_dir} ({_look.fmt_count(count)} file{'' if count == 1 else 's'})"


def _wrote(io: _IO, out_dir: Path, written: Sequence[Path]) -> None:
    io.verdict("ok", _wrote_sentence(out_dir, written))
    for path in written:
        io.detail("wrote", str(path))


def _name_provenance(provenance: dict[str, object], result: core.Comparison) -> None:
    """For a pair of one run written under the old name and one this build wrote, a provenance
    line per old run saying which run that was, by name, beside the pair's run ids."""
    writers = result.writers
    added = {
        f"run_{'a' if role == 'before' else 'b'}": (
            f'"{result.names.get(run_id, run_id)}", {writers[role]}'
        )
        for role, run_id in (("before", result.run_a), ("after", result.run_b))
        if role in writers
    }
    if not added:
        return
    items = list(provenance.items())
    provenance.clear()
    for key, value in items:
        provenance[key] = value
        if key == "run_salt":
            provenance.update(added)
            added = {}
    provenance.update(added)


def _report_next(state: _State) -> str:
    """What follows a report: the dashboard, over the store that was typed."""
    return _look.command(_COMMAND, "ui", *_look.typed_store(state.argv))


def _cmd_report(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    """The positional arity picks the verb: two runs (or none) compare, one run is a survival
    report."""
    ns.typed = list(state.argv)
    words: list[str] = list(ns.runs)
    if len(words) not in (0, 1, 2):
        raise _Usage(
            f"report takes one or two runs, or none, got {len(words)}: {_REPORT_FORMS}",
            [f"{_COMMAND} report --help"],
        )
    if len(words) == 1:
        return _report_run(ns, io, store, words[0], state)
    return _report_pair(ns, io, store, words, state)


def _report_pair(
    ns: argparse.Namespace, io: _IO, store: Any, words: Sequence[str], state: _State
) -> int:
    a, b = _two_runs("report", words)
    if ns.x is None:
        core.compare(store, a, b, verb="report", require_x=True, typed=state.argv)
    stray = [f"--{name}" for name in _RUN_ONLY_FLAGS if getattr(ns, name) is not None]
    if stray:
        raise _Refusal(
            f"{', '.join(stray)}: single-run flag{'s' if len(stray) > 1 else ''}; a diff report "
            f"takes its horizon from the two runs ({_REPORT_FORMS})"
        )
    if a is None or b is None:
        from poisson_prove.core._ops import two_newest

        first, second = two_newest(store, "report", state.argv)
    else:
        first, second = core.resolve(store, a), core.resolve(store, b)
    named = core.runs(store, counted=False)
    names = {run.run_id: run.run_name for run in named}
    out_dir = _prepare_out_dir(
        ns,
        f"./prove-report-{_slug(names.get(first, first))}-vs-{_slug(names.get(second, second))}",
        _named_words(state.argv, named),
    )
    result = core.compare(
        store,
        a,
        b,
        events=ns.event,
        method=ns.method,
        q=_DEFAULT_Q if ns.q is None else ns.q,
        methods=ns.methods,
        by=ns.by,
        permutations=ns.permutations,
        seed=ns.seed,
        max_group_mde=ns.max_group_mde,
        depth=ns.depth,
        verb="report",
        for_report=True,
        fix=ns.fix,
        paired=ns.paired,
        typed=state.argv,
    )
    _notes_of(io, result)
    multi = result.multi
    spec = ReportSpec(
        title=ns.title if ns.title else result.title,
        x_axis=ns.x,
        y_axis=ns.y,
        fixed=dict(result.fixed),
        comparison=dict(result.others),
        theme=ns.theme,
        top_n=ns.top_n,
        forest=ns.forest,
    )
    with _look.rule10():
        report = build_multi_report(
            multi,
            spec,
            manifests=result.manifests,
            tree=result.tree,
            observations=result.observations,
            declarations=result.declarations,
        )
        receipt = (
            report
            if spec.theme == "light"
            else build_multi_report(
                multi,
                dataclasses.replace(spec, theme="light"),
                manifests=result.manifests,
                tree=result.tree,
                observations=result.observations,
                declarations=result.declarations,
            )
        )
    for built in {id(report): report, id(receipt): receipt}.values():
        _name_provenance(built.provenance, result)
        # Each run's id is in the header beside its name, so the provenance list gives it no more.
        built.provenance.pop("run_id_a", None)
        built.provenance.pop("run_id_b", None)
    # Each run by name and id, its note (when it has one) on the line under it, as diff prints.
    pair: list[str] = []
    for role, run_id, manifest in zip(
        ("before", "after"), (result.run_a, result.run_b), result.manifests, strict=True
    ):
        pair.append(f"{role}  {result.names.get(run_id, run_id)} ({run_id})")
        if manifest.note:
            pair.append(f"{role} note  {manifest.note}")
    written = _write_report_files(
        io, out_dir, report, receipt, result.bundle, _method_of(result), pair
    )
    saved = _save(io, store, result, state.argv)
    if ns.json:
        doc = result.to_json()
        payload = {"out": str(out_dir), "wrote": [str(p) for p in written]}
        # Under --methods all the comparison's document holds one per method; the report's
        # carries the one it rendered, flat.
        body = doc[result.method] if result.others else doc
        # report/1 gains none of the comparison's runs, run_names or cost.
        dropped = ("schema", "verdict", "sentence", "next", "omnibus", "tree", *_PAIR_KEYS)
        payload.update({k: v for k, v in body.items() if k not in dropped})
        if saved is not None:
            payload["saved"] = saved.path
        _write_json(
            io, "report", "ok", _wrote_sentence(out_dir, written), payload, [_report_next(state)]
        )
        return 0
    _wrote(io, out_dir, written)
    if saved is not None:
        io.detail("saved", f"{saved.kind} {_look.fmt_hash(saved.id)}")
    io.line()
    for clause in _facts.no_answers_clauses(multi):
        io.line(clause)
    _write_summary(io, result)
    io.line()
    io.next(_report_next(state))
    return 0


def _named_words(argv: Sequence[str], named: Sequence[Any]) -> list[str]:
    """The command as typed with every run id replaced by its name."""
    by_id = {run.run_id: run for run in named}
    return [by_id[token].run_name if token in by_id else token for token in argv]


def _report_run(ns: argparse.Namespace, io: _IO, store: Any, word: str, state: _State) -> int:
    if ns.x is None:
        core.run(store, word, require_x=True, typed=state.argv)
    run_id = core.resolve(store, word)
    given = [
        f"--{name.replace('_', '-')}" for name in _DIFF_ONLY_FLAGS if getattr(ns, name) is not None
    ]
    if given:
        raise _Refusal(
            f"{', '.join(given)}: diff-only flag{'s' if len(given) > 1 else ''}; "
            f"a single-run report compares nothing ({_REPORT_FORMS})"
        )
    named = core.runs(store, counted=False)
    name = next((run.run_name for run in named if run.run_id == run_id), run_id)
    out_dir = _prepare_out_dir(ns, f"./prove-report-{_slug(name)}", _named_words(state.argv, named))
    # The word as typed, so the note on what latest, previous and the numbers leave out is said.
    detail = core.run(
        store, word, events=ns.event, horizon=ns.horizon, fix=ns.fix, typed=state.argv
    )
    _notes_of(io, detail)
    events = detail.events
    spec = ReportSpec(
        title=ns.title if ns.title else f"{detail.run_name}: {', '.join(events)}",
        x_axis=ns.x,
        y_axis=ns.y,
        fixed=dict(detail.fixed),
        theme=ns.theme,
        top_n=ns.top_n,
        forest=ns.forest,
    )
    kwargs: dict[str, Any] = dict(
        events=events,
        horizon=detail.horizon,
        manifest=detail.manifest,
        observations=detail.observations,
        declarations=detail.declarations,
        shares=detail.shares,
        design_mde=detail.design,
        no_answers=detail.no_answers,
        kinds=detail.kinds,
    )
    with _look.rule10():
        report = build_survival_report(detail.cells, spec, **kwargs)
        receipt = (
            report
            if spec.theme == "light"
            else build_survival_report(
                detail.cells, dataclasses.replace(spec, theme="light"), **kwargs
            )
        )
    written = _write_report_files(io, out_dir, report, receipt, note=detail.manifest.note)
    if ns.json:
        doc = detail.to_json()
        payload = {"out": str(out_dir), "wrote": [str(p) for p in written]}
        if detail.manifest.note:
            payload["note"] = detail.manifest.note
        for key in (
            "run_id",
            "run_name",
            "events",
            "non_event",
            "horizon",
            "by_event",
            "design_mde",
            "no_answers",
        ):
            if key in doc:
                payload[key] = doc[key]
        _write_json(
            io, "report", "ok", _wrote_sentence(out_dir, written), payload, [_report_next(state)]
        )
        return 0
    _wrote(io, out_dir, written)
    io.line()
    if detail.inference is not None:
        io.line(detail.inference)
    io.line(
        f'"{detail.run_name}": survival report over {", ".join(events)} at horizon '
        f"{_look.fmt_num(report.provenance['horizon'])}"
    )
    if detail.no_answers is not None:
        io.line(detail.no_answers)
    io.line()
    io.next(_report_next(state))
    return 0


def _cmd_paired(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    """The paired-replay files; ``--json`` prints the combined payload and writes nothing;
    ``--cap-check`` says whether the recorded input tokens are under the declared cap, writes
    nothing, and exits 4 at or above it."""
    ns.typed = list(state.argv)
    result = core.paired(store, ns.declaration, cap_check=ns.cap_check)
    if ns.cap_check:
        code = 4 if result.cap_reached else 0
        if ns.json:
            _print_result(io, "paired", result)
            return code
        io.verdict(result.verdict, result.sentence)
        for label, value in result.details:
            io.detail(label, value)
        return code
    if ns.json:
        _print_result(io, "paired", result)
        return 0
    out_dir = _prepare_out_dir(ns, result.default_out)
    written: list[Path] = []
    with _staged(out_dir) as staging:
        for name, text in result.artifacts.items():
            (staging / name).write_text(text, encoding="utf-8")
            written.append(out_dir / name)
    _wrote(io, out_dir, written)
    io.detail(
        "not recorded",
        "the harness's digest and the client's version (the runs did not record them)",
    )
    return 0


def _cmd_check(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    a, b = _two_runs("check", ns.runs)
    result = core.check(
        store,
        a,
        b,
        events=ns.event,
        fail_on=ns.fail_on,
        method=ns.method,
        q=ns.q,
        typed=state.argv,
    )
    _notes_of(io, result)
    code = 0 if result.passed else 4
    saved = _save(io, store, result, state.argv) if ns.save else None
    if ns.json:
        doc = _with_saved(result.to_json(), saved)
        _write_json(io, "check", doc["verdict"], doc["sentence"], doc, doc["next"])
        return code
    _verdict_block(io, result, saved)
    _write_summary(io, result)
    return code


def _cmd_serve(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    """``report`` up to the report, then a structure instead of three files. The structure is
    complete before anything binds; ``--json`` returns having bound nothing at all."""
    words: list[str] = list(ns.runs)
    if len(words) not in (0, 2):
        raise _Usage(
            f"serve takes two runs or none, got {len(words)}: {_SERVE_FORM}",
            [f"{_COMMAND} serve --help"],
        )
    a, b = _two_runs("serve", words)
    if ns.x is None or ns.event is None:
        core.compare(
            store,
            a,
            b,
            verb="serve",
            require_x=ns.x is None,
            require_events=ns.event is None,
            typed=state.argv,
        )
    result = core.compare(
        store,
        a,
        b,
        events=ns.event,
        method=ns.method,
        q=ns.q,
        by=ns.by,
        permutations=ns.permutations,
        seed=ns.seed,
        max_group_mde=ns.max_group_mde,
        depth=ns.depth,
        verb="serve",
        for_report=True,
        fix=ns.fix,
        typed=state.argv,
    )
    _notes_of(io, result)
    spec = ReportSpec(
        title=ns.title if ns.title else result.title,
        x_axis=ns.x,
        y_axis=ns.y,
        fixed=dict(result.fixed),
        theme=ns.theme,
        top_n=ns.top_n,
        forest=ns.forest,
    )
    report = build_multi_report(
        result.multi,
        spec,
        manifests=result.manifests,
        observations=result.observations,
        declarations=result.declarations,
    )
    _name_provenance(report.provenance, result)
    nested = result.tree
    structure = build_structure(
        report,
        result.multi,
        tree=nested,
        manifest_a=result.manifests[0],
        manifest_b=result.manifests[1],
        rows_a=result.rows_counts[0],
        rows_b=result.rows_counts[1],
        tally_a=result.tallies[0],
        tally_b=result.tallies[1],
        store_root=str(store.shown),
    )
    structure = {"method": result.method, "method_chosen": result.method_chosen, **structure}
    a_name = result.names.get(result.run_a, result.run_a)
    b_name = result.names.get(result.run_b, result.run_b)
    # The comparison the page shows is saved before anything binds; the page structure keeps
    # its keys, so the save shows in the store and, once bound, on the line after the address.
    saved = _save(io, store, result, state.argv)
    state.saved = saved is not None
    if ns.json:
        sentence = f'the page comparing "{a_name}" with "{b_name}", bound nowhere'
        structure = _add_names(structure, result.names)
        _write_json(io, "serve", "ok", sentence, structure, None)
        return 0
    # The page names the test as every other page does; the document keeps the estimators' names.
    with _look.rule10():
        named = result.multi.headline()
    drawn = dataclasses.replace(report, headline=named).to_svg()
    rows = {event: ev.records() for event, ev in result.multi.by_event.items()}
    page = render_html({**structure, "headline": named, "heatmap_svg": drawn, "rows": rows})
    page = _method_html(page, _method_of(result))

    def announce(srv: Any) -> None:
        io.verdict(
            "ok",
            f'serving "{a_name}" against "{b_name}" at '
            f"http://{_HOST}:{srv.server_address[1]}/ (Ctrl-C stops)",
        )
        if saved is not None:
            io.detail("saved", f"{saved.kind} {_look.fmt_hash(saved.id)}")
        io.flush()

    serve_page(page, on_bind=announce)
    return 0


# ---------- inspect / runs ----------


def _meta_text(meta: Mapping[str, Any]) -> str:
    """What an episode kept in ``meta``, as one line of JSON, cut where it is long."""
    return _look.cut(json.dumps(meta, sort_keys=True, ensure_ascii=False, default=str))


def _inspect_episode(io: _IO, row: Mapping[str, Any], result: Any, *, one_line: bool) -> None:
    """One episode ``inspect`` lists: its fields one to a line, or on one line under the
    traceback its group shares; then its trace, when the run stored one."""
    fields = [
        ("config_hash", _look.fmt_hash(row["config_hash"])),
        ("config", json.dumps(row["config"], sort_keys=True)),
        ("seed", str(row["seed"])),
        ("replicate_index", _look.fmt_count(row["replicate_index"])),
    ]
    if one_line:
        io.line(" · ".join(f"{label}: {value}" for label, value in fields))
    else:
        for label, value in fields:
            io.line(f"{label}: {value}")
        if isinstance(row["error"], str):
            io.line("outcome: -")
            io.line("t: -")
            io.line(f"error: {row['error']}")
        else:
            io.line(f"t: {_look.fmt_num(row['t'])}")
        if row["meta"]:
            io.line(f"meta: {_meta_text(row['meta'])}")
    trace = row["trace"]
    if trace is None:
        return
    if trace.truncated is not None:
        io.line(f"trace: truncated ({trace.truncated})")
    cut = [(j, span) for j, span in enumerate(trace.ordered()) if span.truncated == "observation"]
    if cut:
        limits = result.observation_cap
        limit = (
            "not recorded"
            if limits is None
            else ", ".join(f"{name}={value}" for name, value in limits.items())
        )
        sizes = [
            f"span {j}"
            if span.bytes_original is None
            else f"span {j}: {span.bytes_original} "
            f"{_look.noun(span.bytes_original, 'byte')} originally"
            for j, span in cut
        ]
        io.line(f"observation: cut ({'; '.join([f'limit {limit}', *sizes])})")
    for j, span in enumerate(trace.ordered()):
        duration = span.duration_ms
        io.line(
            f"  {j}\t{span.kind or '-'}\t{span.name or '-'}\t"
            f"{'-' if duration is None else duration}\t"
            f"{'-' if span.error in (None, '') else span.error}\t"
            f"{'-' if span.step_name is None else span.step_name}\t"
            f"{'-' if span.attempt is None else span.attempt}\t"
            f"{'-' if span.outcome is None else span.outcome}\t"
            f"{'-' if span.gate is None else span.gate}"
        )


def _cmd_inspect(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    from poisson_prove.core._ops import RECORD_STEPS

    result = core.inspect(
        store,
        ns.run,
        event=ns.event,
        where=ns.where,
        limit=ns.limit,
        typed=state.argv,
    )
    _notes_of(io, result)
    if ns.json:
        _print_result(io, "inspect", result)
        return 0
    io.verdict("ok", result.sentence)
    if result.payload.get("note"):
        io.detail("note", str(result.payload["note"]))
    if not result.rows:
        return 0
    for line in result.provenance:
        io.line(line)
    io.line()
    counts = dict(result.errors)
    grouped: set[str] = set()
    rows = result.rows
    if ns.limit is None and io.out_term is not None and not ns.plain:
        # A person at a terminal is shown the first few and how to print them all; a pipe,
        # --plain and a typed --limit print every row asked for.
        rows = rows[:_INSPECT_SHOWN]
    for row in rows:
        error = row["error"]
        if not isinstance(error, str) or counts.get(error, 1) == 1:
            # An outcome, or an error only one episode has: nothing repeats, so the episode
            # prints as it always has.
            _inspect_episode(io, row, result, one_line=False)
            io.line()
            continue
        if error in grouped:
            continue
        # Identical errors, byte for byte: the traceback once, with how many episodes have it
        # (every match, before --limit), then each listed episode on a line of its own.
        grouped.add(error)
        io.line(f"error: {_look.counted(counts[error], 'episode')} with this error")
        io.line(error.rstrip("\n"))
        for same in rows:
            if same["error"] == error:
                _inspect_episode(io, same, result, one_line=True)
        io.line()
    listed = {row["error"] for row in rows if isinstance(row["error"], str)}
    hidden = [(error, k) for error, k in result.errors if error not in listed]
    more = len(result.rows) - len(rows)
    if more:
        every = _look.on_one_line(_with_option(state.argv, "--limit", str(len(result.rows))))
        io.code(f"{_look.counted(more, 'more episode')}; to print them all: {every}")
        io.line()
    elif hidden:
        total = sum(k for _, k in hidden)
        kinds = _look.counted(len(hidden), "other error")
        io.line(f"{_look.counted(total, 'episode')} with {kinds}, not shown")
        io.line()
    bare = sum(row["trace"] is None or not row["trace"].spans for row in rows)
    if bare and result.replay is None:
        of = "" if bare == len(rows) else f" for {_look.fmt_count(bare)} of these {len(rows)}"
        io.detail("steps", f"none recorded{of}; {RECORD_STEPS}")
        io.line()
    if result.replay is not None:
        for label, value in result.replay:
            io.detail(label, value)
        return 0
    reproduce = result.reproduce
    io.code(_SNIPPET_MARKER)
    io.code(f"from {reproduce['module']} import {reproduce['function']}")
    config = _python_literal(reproduce["config"])
    io.code(f"{reproduce['function']}({config}, seed={reproduce['seed']})")
    if result.try_line is not None:
        if result.try_first is not None:
            io.detail("first", result.try_first)
        io.next(result.try_line)
    return 0


def _with_option(argv: Sequence[str], *option: str) -> str:
    """The command as typed with one option more, before a ``--`` that ends the options."""
    return _look.command(_COMMAND, *_look.with_options(argv, *option))


def _python_string(text: str) -> str:
    """A string as a Python literal in double quotes, ASCII only: JSON's own escapes, which
    Python reads the same, and ``\\U`` for a character JSON would write as two halves."""
    if all(ord(ch) <= 0xFFFF for ch in text):
        return json.dumps(text)
    return (
        '"'
        + "".join(json.dumps(ch)[1:-1] if ord(ch) <= 0xFFFF else f"\\U{ord(ch):08x}" for ch in text)
        + '"'
    )


def _python_literal(value: Any) -> str:
    """A stored config as Python source that evaluates to it: ``True``, ``False`` and ``None``
    where JSON has ``true``, ``false`` and ``null``, strings in double quotes, keys sorted. For a
    config of strings and numbers it reads the same as JSON."""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return _python_string(value)
    if isinstance(value, Mapping):
        items = (f"{_python_string(str(k))}: {_python_literal(value[k])}" for k in sorted(value))
        return "{" + ", ".join(items) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_python_literal(item) for item in value) + "]"
    return _python_string(str(value))


def _cmd_runs(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    if ns.baseline and not ns.json:
        typed_store = _look.typed_store(state.argv)
        raise _Usage(
            "--baseline goes with --json",
            [
                _look.command(_COMMAND, "runs", "--json", "--baseline", *typed_store),
                f"{_COMMAND} runs --help",
            ],
        )
    listed = core.runs(store, baseline=ns.baseline)
    if ns.json:
        _print_result(io, "runs", listed)
        return 0
    io.verdict("ok", listed.sentence)
    if listed.unreadable:
        io.note(
            f"{_look.fmt_count(len(listed.unreadable))} of this store's runs could not be "
            f"read and are not listed; each has a manifest.json that is damaged or carries no "
            f"start time: {', '.join(listed.unreadable)}"
        )
    if not listed:
        for command in listed.next:
            io.next(command)
        return 0
    header: tuple[str, ...] = (
        "#",
        "name",
        "id",
        "status",
        "backend",
        "target",
        "rows",
        "rows without an outcome",
        "created",
    )
    # A last column for the notes, only when a listed run has one: a store with no note lists
    # as it always has.
    noted = any(run.entry.get("note") for run in listed)
    if noted:
        header = (*header, "note")
    lines: list[tuple[str, ...]] = [header]
    for run in listed:
        entry = run.entry
        lines.append(
            (
                "" if entry["number"] is None else str(entry["number"]),
                str(entry["run_name"]),
                str(entry["run_id"]),
                run.shown_status,
                str(entry["backend"]),
                str(entry["target_id"]),
                _look.fmt_count(entry["rows"]),
                _look.fmt_count(entry["no_outcome"]),
                run.created,
                *((str(entry.get("note") or "-"),) if noted else ()),
            )
        )
    io.line()
    io.table(lines, numeric=frozenset({0, 6, 7}), key=1)
    return 0


def _cmd_ui(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    """Build the dashboard and say where it is; ``--open`` opens it in the browser, once."""
    import webbrowser

    built = core.build_ui(store)
    _notes_of(io, built)
    if ns.json:
        _print_result(io, "ui", built)
    else:
        io.verdict("ok", f"dashboard at {built.location}")
    if ns.open:
        io.flush()
        webbrowser.open(built.location)
    return 0


# ---------- where ----------

#: ``where``'s options that describe a cloud account, and so go with ``where cloud`` alone.
_CLOUD_ONLY = (
    ("cloud", "--cloud"),
    ("region", "--region"),
    ("machine_type", "--machine-type"),
    ("nodes", "--nodes"),
    ("max_vcpus", "--max-vcpus"),
    ("stop_cost", "--stop-cost"),
)


@dataclass(frozen=True)
class _Placed:
    """What setting where a spec runs did: the answer, what was written, and how ready it is."""

    choice: str
    spec: Path
    sentence: str
    readiness: Any
    wrote: str | None
    nexts: list[str]


def _refuse_cloud_on_windows() -> None:
    if os.name == "nt":
        raise _Refusal(
            "your cloud account is not available on Windows yet; run sweeps there from macOS "
            "or Linux"
        )


def _where_command(spec: Path, choice: str | None = None) -> str:
    """``where`` as it is typed for ``spec``: the default spec is not named."""
    words = [_COMMAND, "where", *([choice] if choice else [])]
    if spec != Path(_DEFAULT_SPEC):
        words += _look.spec_option(str(spec))
    return _look.command(*words)


def _sweep_command(spec: Path, *, dry_run: bool) -> str:
    named = None if spec == Path(_DEFAULT_SPEC) else str(spec)
    options = ["--dry-run"] if dry_run else []
    return _look.command(_COMMAND, "sweep", *_look.with_file(named, options))


def _ask(io: _IO, prompt: str) -> str:
    """One question on stderr, and the line typed for it; the end of the input is Enter."""
    io.err_write(prompt + " ")
    io.err.flush()
    return io.inp.readline().strip()


def _ask_where(io: _IO, spec: Path) -> str:
    """The one question, on stderr; Enter keeps this machine, and so does anything that is not
    one of the answers offered, with a note."""
    from poisson_prove import _where

    text, unavailable = _where.question()
    for line in unavailable:
        io.err_write(line + "\n")
    typed = _ask(io, text)
    choice = _where.answer(typed)
    if choice is None:
        io.note(
            f'"{typed}" is not one of the answers, so sweeps run on this machine; '
            f"{_where_command(spec)} changes it"
        )
        return "local"
    return choice


def _place(
    io: _IO,
    spec: Path,
    choice: str,
    given: Mapping[str, Any],
    state: _State,
    *,
    ask: bool,
    yes: bool,
) -> _Placed:
    """Write ``choice`` into ``spec`` as its where-to-run table and check it on this machine.

    A value ``given`` lacks and the spec's table does not hold is the default under ``yes``,
    asked for on stderr under ``ask``, and otherwise refused naming its flag. A value Prove
    cannot use is refused and nothing is written; what depends on this machine's state (the
    extra, the sign-in, the quota) is written anyway and reported as not ready."""
    from poisson_prove import _where

    held = _where.tables(spec)
    kind, existing = _where.current(spec)
    answers: dict[str, Any] = {}
    try:
        if choice == "cloud":
            _refuse_cloud_on_windows()
            base = _where.carried(choice, kind, existing)
            values = {k: v for k, v in given.items() if v is not None}
            if ask:
                for line in _where.not_offered():
                    io.err_write(line + "\n")
            for q in _where.QUESTIONS:
                if q.key in values or q.key in base:
                    continue
                if yes:
                    values[q.key] = q.default
                elif ask:
                    values[q.key] = q.parse(_ask(io, q.prompt()))
                else:
                    raise _Refusal(
                        f"{q.flag} is not given and stdin is not a terminal, so it cannot be "
                        "asked for; give it, or --yes to take the defaults"
                    )
            answers = _where.cloud_answers(base, values)
            _where.usable(answers)
        elif choice == "modal":
            base = _where.carried(choice, kind, existing)
            cap = given.get("max_cost")
            if cap is None and "max_cost" not in base and ask:
                cap = _where.MODAL_CAP.parse(_ask(io, _where.MODAL_CAP.prompt()))
            answers = _where.modal_answers(base, {"max_cost": cap})
        _where.write(spec, _where.table(choice, answers))
    except _where.WhereError as exc:
        raise _Refusal(str(exc)) from None
    if choice != "local":
        wrote: str | None = f"[{choice}] into {spec}"
    elif held:
        wrote = f"{spec} without {' and '.join(f'[{name}]' for name in held)}"
    else:
        wrote = None
    if wrote is not None:
        state.wrote = _look.one_line(str(spec))
    readiness = _where.ready(choice, answers)
    sentence = _where.sentence(choice, answers, list(readiness.checks))
    if readiness.failed:
        nexts = list(readiness.nexts)
    else:
        nexts = [_sweep_command(spec, dry_run=choice != "local")]
    return _Placed(choice, spec, sentence, readiness, wrote, nexts)


def _print_placed(io: _IO, placed: _Placed, *, verdict: bool) -> None:
    """The readiness lines, what was written and the one next; under ``init``, whose own verdict
    stands above them, the reason an answer is not ready is a line of its own."""
    if verdict:
        io.verdict("where", placed.sentence)
    for c in placed.readiness.shown:
        io.detail(c.label, c.value)
    for note in placed.readiness.notes:
        io.note(note)
    if placed.wrote is not None:
        io.detail("wrote", placed.wrote)
    if not verdict and placed.readiness.failed:
        io.detail("not ready", placed.readiness.failed[0].value)
    for command in placed.nexts:
        io.next(command)


def _where_document(placed: _Placed) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "runs_on": placed.choice,
        "spec": str(placed.spec),
        "ready": not placed.readiness.failed,
        "checks": [
            {"label": c.label, "value": c.value, "ok": c.ok, "next": c.next}
            for c in placed.readiness.checks
        ],
    }
    if placed.wrote is not None:
        doc["wrote"] = [str(placed.spec)]
    return doc


def _stop_what_was_left(io: _IO, store: Any, answers: Mapping[str, Any], account: str) -> None:
    """A cluster an earlier sweep left on this account is stopped here, as the next cloud sweep
    would stop it, with that sweep's note."""
    from poisson_prove import executor_cloud
    from poisson_prove.core._ops import _index, _opened

    def name_of(run_id: str) -> str:
        try:
            return str(_index(_opened(store)).name_of(run_id))
        except Exception:  # noqa: BLE001 - the note names the run by its id then
            return run_id

    def on_cluster(detail: dict[str, Any]) -> None:
        if detail.get("phase") == "note":
            io.note(str(detail["sentence"]))

    executor_cloud.finish_what_was_left(
        str(answers.get("provider")),
        account,
        str(answers.get("region")),
        name_of=name_of,
        on_cluster=on_cluster,
    )


def _cmd_where(ns: argparse.Namespace, io: _IO, store: Any, state: _State) -> int:
    from poisson_prove import _where, executor_cloud

    spec = Path(ns.spec or _DEFAULT_SPEC)
    stray = [flag for key, flag in _CLOUD_ONLY if getattr(ns, key) is not None]
    if ns.choice != "cloud" and stray:
        raise _Usage(
            f"{', '.join(stray)} {'go' if len(stray) > 1 else 'goes'} with where cloud",
            [_where_command(spec, "cloud") + " --help"],
        )
    if ns.max_cost is not None and ns.choice not in ("cloud", "modal"):
        raise _Usage(
            "--max-cost goes with where cloud or where modal",
            [f"{_COMMAND} where --help"],
        )
    if ns.yes and ns.choice is None:
        raise _Usage(
            "--yes goes with local, modal or cloud; bare where only says where sweeps run",
            [f"{_COMMAND} where --help"],
        )
    if ns.max_cost is not None and not (math.isfinite(ns.max_cost) and ns.max_cost > 0):
        raise _Usage(f"--max-cost takes an amount in dollars above 0, not {ns.max_cost:g}")
    if not spec.is_file():
        if ns.spec is None:
            raise _Refusal(
                f"no sweep spec here: no ./{_DEFAULT_SPEC} in this folder", [f"{_COMMAND} init"]
            )
        raise _Refusal(
            f"no sweep spec at {spec}",
            [_look.command(_COMMAND, "init", *_look.option("--out", str(spec)))],
        )
    try:
        held = _where.tables(spec)
        kind, answers = _where.current(spec)
    except _where.WhereError as exc:  # not a spec sweep could read either
        raise _Refusal(str(exc)) from None
    if ns.choice is not None:
        given = {
            "provider": ns.cloud,
            "region": ns.region,
            "machine_type": ns.machine_type,
            "nodes": ns.nodes,
            "max_vcpus": ns.max_vcpus,
            "stop_cost": ns.stop_cost,
            "max_cost": ns.max_cost,
        }
        ask = not ns.yes and not ns.json and _tty(io.inp)
        placed = _place(io, spec, ns.choice, given, state, ask=ask, yes=ns.yes)
        if ns.json:
            for note in placed.readiness.notes:
                io.note(note)
            _write_json(
                io, "where", "where", placed.sentence, _where_document(placed), placed.nexts
            )
        else:
            _print_placed(io, placed, verdict=True)
        return 0
    if "modal" in held and len(held) > 1:
        raise _Refusal(_where.both(spec))
    if kind == _where.OLD_TABLE:
        sentence = _where.moved()
        move = _where_command(spec, "cloud")
        if ns.json:
            doc = {"runs_on": "cloud", "spec": str(spec), "ready": False, "checks": []}
            _write_json(io, "where", "where", sentence, doc, [move])
        else:
            io.verdict("where", sentence)
            io.next(move)
        return 0
    readiness = _where.ready(kind, answers)
    if kind == "cloud" and readiness.account is not None:
        try:
            _stop_what_was_left(io, store, answers, readiness.account)
        except (executor_cloud.CloudStopUnconfirmed, executor_cloud.CloudLedgerError) as exc:
            io.error(_where.on_spec(str(exc), spec))
            return 3
        except executor_cloud.CloudRefusal as exc:
            raise _Refusal(str(exc)) from None
    sentence = _where.sentence(kind, answers, list(readiness.checks))
    nexts = list(readiness.nexts) if readiness.failed else [_sweep_command(spec, dry_run=False)]
    placed = _Placed(kind, spec, sentence, readiness, None, nexts)
    if ns.json:
        for note in readiness.notes:
            io.note(note)
        _write_json(io, "where", "where", sentence, _where_document(placed), nexts)
    else:
        _print_placed(io, placed, verdict=True)
    return 0


_VERBS: dict[str, Callable[[argparse.Namespace, _IO, Any, _State], int]] = {
    "ui": _cmd_ui,
    "init": _cmd_init,
    "sweep": _cmd_sweep,
    "diff": _cmd_diff,
    "report": _cmd_report,
    "check": _cmd_check,
    "serve": _cmd_serve,
    "inspect": _cmd_inspect,
    "runs": _cmd_runs,
    "paired": _cmd_paired,
    "where": _cmd_where,
}
