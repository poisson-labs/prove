"""The command's entry point: the version line answers before the command's modules load."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    words = sys.argv[1:] if argv is None else argv
    if words == ["--version"]:
        from poisson_prove import __version__

        v = sys.version_info
        sys.stdout.write(f"poisson-prove {__version__} (Python {v.major}.{v.minor}.{v.micro})\n")
        return 0
    from poisson_prove.cli import main as full

    return full(argv)
