"""The command's entry point: the version line answers before the command's modules load, and a
Ctrl-C while they load gets the line it gets later."""

from __future__ import annotations

import os
import sys

INTERRUPTED = "stopped  interrupted; nothing was written"


def main(argv: list[str] | None = None) -> int:
    words = sys.argv[1:] if argv is None else argv
    if words == ["--version"]:
        from poisson_prove import __version__

        v = sys.version_info
        try:
            sys.stdout.write(
                f"poisson-prove {__version__} (Python {v.major}.{v.minor}.{v.micro})\n"
            )
            sys.stdout.flush()
        except BrokenPipeError:
            # The reader went away: nothing more to say, and nothing to say about it, as for
            # every other command.
            _quiet_closed_pipe()
        return 0
    try:
        from poisson_prove.cli import main as full
    except KeyboardInterrupt:
        return _interrupted(words)
    return full(argv)


def _interrupted(words: list[str]) -> int:
    """A Ctrl-C before the command's modules were loaded: the line and the exit code of one that
    comes later. Under ``--json`` stdout holds a document or nothing, so the line is on stderr."""
    options = words[: words.index("--")] if "--" in words else words
    stream = sys.stderr if "--json" in options else sys.stdout
    try:
        stream.write(INTERRUPTED + "\n")
        stream.flush()
    except BrokenPipeError:
        _quiet_closed_pipe()
    return 130


def _quiet_closed_pipe() -> None:
    """Point stdout and stderr at the null device, so the flush at exit has nowhere to fail.
    The same as the command's own handling, kept here so the version line loads nothing more."""
    for stream in (sys.stdout, sys.stderr):
        try:
            fd = stream.fileno()
        except (OSError, ValueError, AttributeError):
            continue
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, fd)
            os.close(devnull)
        except OSError:
            pass
