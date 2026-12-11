"""``poisson-prove --version`` answers without importing the numeric stack, and prints the line
it printed before.

The command is run as a user runs it: the installed console script, in a process of its own, with
Python's import log on (``PYTHONPROFILEIMPORTTIME``), which names every module the process imports
on stderr. None of numpy, pandas, pyarrow and scipy may be among them. The line on stdout is held
whole: the command, the installed version and ``(Python X.Y.Z)``.

Amendment 2026-12-10 (PR-11): written for 0.7.1's faster version line.
"""

from __future__ import annotations

import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

NUMERIC = ("numpy", "pandas", "pyarrow", "scipy")


def script() -> str:
    """The console script installed beside this Python."""
    beside = Path(sys.executable).parent / ("poisson-prove.exe" if os.name == "nt" else "poisson-prove")
    found = str(beside) if beside.exists() else shutil.which("poisson-prove")
    if found is None:
        pytest.skip("no poisson-prove console script beside this Python")
    return found


def run_version(**more: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(more)
    return subprocess.run([script(), "--version"], capture_output=True, text=True, env=env, timeout=300, check=False)


def imported(stderr: str) -> set[str]:
    """The modules Python's import log names."""
    out = set()
    for line in stderr.splitlines():
        found = re.match(r"import time:\s+\d+\s+\|\s+\d+\s+\|\s+(\S.*)$", line)
        if found:
            out.add(found.group(1).strip())
    return out


def test_the_version_command_imports_none_of_the_numeric_stack() -> None:
    ran = run_version(PYTHONPROFILEIMPORTTIME="1")
    assert ran.returncode == 0, ran.stderr[-2000:]
    modules = imported(ran.stderr)
    assert "poisson_prove" in {m.split(".")[0] for m in modules}, "the import log named no module of the package"
    heavy = sorted(m for m in modules if m.split(".")[0] in NUMERIC)
    assert not heavy, heavy[:20]


def test_the_version_line_is_the_command_the_version_and_the_python() -> None:
    ran = run_version()
    assert (ran.returncode, ran.stderr) == (0, ""), ran
    v = sys.version_info
    assert ran.stdout == f"poisson-prove {importlib.metadata.version('poisson-prove')} (Python {v.major}.{v.minor}.{v.micro})\n"


def test_the_import_log_names_the_numeric_stack_when_a_command_needs_it() -> None:
    """The control: the same reading sees numpy when a command does import it."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["PYTHONPROFILEIMPORTTIME"] = "1"
    ran = subprocess.run([sys.executable, "-c", "import poisson_prove.stats"], capture_output=True, text=True, env=env, timeout=300, check=False)
    assert ran.returncode == 0, ran.stderr[-2000:]
    assert "numpy" in imported(ran.stderr)
