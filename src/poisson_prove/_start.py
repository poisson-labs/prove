"""The command's entry point: the version line answers before the command's modules load, and a
Ctrl-C while they load gets the line it gets later."""

from __future__ import annotations

import os
import sys

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from typing import TextIO

INTERRUPTED = "stopped  interrupted; nothing was written"

#: Whether a verb has begun in this process: from then on a Ctrl-C that nothing else answered may
#: come after something was written, and the line for it claims nothing.
_BEGUN = {"verb": False}

#: What settles the process's own streams as the process ends: nothing until a command sets it.
_SETTLE: list[Callable[[], None]] = []
_SETTLED_LAST = {"registered": False}


def main(argv: list[str] | None = None) -> int:
    try:
        no_verb_yet()
        if (sys.argv[1:] if argv is None else argv) == ["--version"]:
            return _version()
        # Before the command's modules load: ``logging`` and ``multiprocessing`` register exit
        # hooks as they are imported, and the last registered runs first.
        settle_last()
        from poisson_prove.cli import main as full

        return full(argv)
    except KeyboardInterrupt:
        words = sys.argv[1:] if argv is None else argv
        return 130 if words == ["--version"] else interrupted(words)


def _version() -> int:
    from poisson_prove import __version__

    v = sys.version_info
    try:
        sys.stdout.write(f"poisson-prove {__version__} (Python {v.major}.{v.minor}.{v.micro})\n")
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader went away: nothing more to say, and nothing to say about it, as for
        # every other command.
        _quiet_closed_pipe()
    return 0


def settle_last(settle: Callable[[], None] | None = None) -> None:
    """Have ``settle`` run as the process ends, after every exit hook registered from the first
    call on. That first call comes before the command's modules load, with nothing to settle yet:
    exit hooks run newest first, so the place in the order is taken then, once."""
    if settle is not None:
        _SETTLE[:] = [settle]
    if _SETTLED_LAST["registered"]:
        return
    _SETTLED_LAST["registered"] = True
    import atexit

    atexit.register(_settle)


def _settle() -> None:
    for settle in _SETTLE:
        settle()


def no_verb_yet() -> None:
    _BEGUN["verb"] = False


def verb_begins() -> None:
    _BEGUN["verb"] = True


def interrupted(
    words: Sequence[str], stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    """A Ctrl-C before a verb began, or after it ended: the line and the exit code of one that comes
    while it runs. Under ``--json`` stdout holds a document or nothing, and once a verb has begun
    it may hold all the verb had to say, so the line is then on stderr."""
    options = words[: words.index("--")] if "--" in words else words
    begun = _BEGUN["verb"]
    on_stderr = begun or "--json" in options
    given = stderr if on_stderr else stdout
    stream = given if given is not None else sys.stderr if on_stderr else sys.stdout
    try:
        stream.write(("stopped  interrupted" if begun else INTERRUPTED) + "\n")
        stream.flush()
    except BrokenPipeError:
        # Only the stream the line went to, and only the process's own: a caller's is the caller's.
        if stream is (sys.stderr if on_stderr else sys.stdout):
            _quiet_closed_pipe(stream)
    return 130


def _quiet_closed_pipe(*streams: TextIO) -> None:
    """Point ``streams``, by default stdout and stderr, at the null device, so the flush at exit
    has nowhere to fail. One that is not on a standard descriptor was put there by a caller, and is
    left as it is. The same as the command's own handling, kept here so the version line loads
    nothing more."""
    for stream in streams or (sys.stdout, sys.stderr):
        try:
            fd = stream.fileno()
        except (OSError, ValueError, AttributeError):
            continue
        if fd not in (1, 2):
            continue
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, fd)
            os.close(devnull)
        except OSError:
            pass
