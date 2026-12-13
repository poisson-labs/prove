"""The command's entry point: the version line answers before the command's modules load."""

from __future__ import annotations

import os
import sys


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
    from poisson_prove.cli import main as full

    return full(argv)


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
