"""Print what a sweep's start says and writes, as Poisson Prove 0.7.5 did.

    python -I print_main.py OUT

run by the interpreter of an environment that holds the build to print. It writes three files into
``OUT``:

- ``designs.json``: every field of the power gate's reading but ``worst_power``, for ``DESIGNS``;
- ``commands.json``: the exit code, stdout and stderr of each of ``COMMANDS``;
- ``files.json``: the files a dry run and a whole sweep leave in a machine's empty folders.

``tests/test_sweep_start.py`` imports the designs, the commands and the helpers below, and holds
the checkout's own answers to the three files. No test runs ``main``.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NamedTuple

ROLLOUT = "poisson_prove.examples.mock_agent:rollout"
PATCHED = "poisson_prove.examples.mock_agent:rollout_patched"
Q, POWER = 0.05, 0.8

# ---------- the designs read in process ----------


class Read(NamedTuple):
    """A design of ``tests`` conditions with one outcome each, both arms ``n``, read with ``test``."""

    tests: int
    n: int
    accepted: float
    test: str


#: Every size by every number of tests, accepted change and test: from sizes that can flag nothing to
#: ones that pass, and the few counts around 102 where one count reaches the power and the next does not.
GRID = [
    Read(tests, n, accepted, test)
    for n in (2, 3, 5, 8, 12, 20, 33, 60, 101, 102, 103, 150, 194, 242)
    for tests in (1, 2, 8, 18)
    for accepted in (0.2, 0.3, 0.5)
    for test in ("fisher", "mcnemar")
]
#: Designs whose answer is easy to move: the quickstart, 40 conditions by 500, counts refused for a
#: larger one, accepted changes off the grid of base rates, a large paired design and the smallest one
#: the docs print.
AT_STAKE = [
    Read(18, 194, 0.2, "fisher"),
    Read(18, 194, 0.2, "mcnemar"),
    Read(80, 500, 0.2, "fisher"),
    Read(80, 500, 0.2, "mcnemar"),
    Read(1, 102, 0.2, "fisher"),
    Read(3, 137, 0.2, "fisher"),
    Read(3, 138, 0.2, "fisher"),
    Read(3, 139, 0.2, "fisher"),
    Read(3, 140, 0.2, "fisher"),
    Read(18, 188, 0.2, "fisher"),
    Read(18, 127, 0.054, "fisher"),
    Read(1, 74, 0.142, "fisher"),
    Read(9, 113, 0.096, "fisher"),
    Read(2, 24, 0.143, "fisher"),
    Read(18, 1400, 0.2, "mcnemar"),
    Read(18, 20, 0.2, "mcnemar"),
]
DESIGNS = [*GRID, *AT_STAKE]


def answer(limits: Any, read: Read, *, n_a: int | None = None, power: float = POWER) -> dict[str, Any]:
    """Every field of the reading that ``limits`` (a build's ``_limits`` module) gives but
    ``worst_power``, a power no command prints or records."""
    found = limits.design(
        conditions=read.tests, events=1, n_a=read.n if n_a is None else n_a, n_b=read.n,
        threshold=read.accepted, q=Q, power=power, test=read.test,
    )
    fields = dataclasses.asdict(found)
    del fields["worst_power"]
    return fields


# ---------- the commands ----------


def spec(replicates: int, tasks: Sequence[str], rates: Sequence[float]) -> str:
    """The mock agent over ``tasks`` by ``rates`` with two failure outcomes."""
    return (
        f'target = "{ROLLOUT}"\ntarget_id = "mock-agent"\nt_unit = "tool_calls"\nreplicates = {replicates}\n\n'
        f'[axes.task_id]\ntype = "categorical"\nvalues = {json.dumps(list(tasks))}\n\n'
        f'[axes.tool_fail_rate]\ntype = "continuous"\nvalues = {json.dumps(list(rates))}\n\n'
        '[declare]\nfailures = ["timeout", "violated"]\n\n[cost]\nusd_per_rollout = 0\n'
    )


#: The folder a command runs in: 9 conditions by 194 (the quickstart's design), 40 by 500, 4 by 31.
SPECS = {
    "quickstart": spec(194, ("search", "checkout", "refund"), (0.0, 0.3, 0.55)),
    "large": spec(500, ("search", "checkout"), [round(0.03 * i, 2) for i in range(20)]),
    "small": spec(31, ("search", "checkout"), (0.0, 0.3)),
}
#: In the quickstart's folder: ``one`` holds a run of it, ``two`` that run and the patched agent's.
SALT = "0123456789abcdef"
FIRST = ("sweep", "--yes", "--name", "before", "--store", "one")
SECOND = ("sweep", "--yes", "--name", "after", "--store", "two", "--target", PATCHED, "--pair-with", "latest")
PAIRED = ("--store", "one", "--target", PATCHED, "--pair-with", "latest")

COMMANDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "plan": ("quickstart", ("sweep", "--dry-run")),
    "plan-paired": ("quickstart", ("sweep", "--dry-run", *PAIRED)),
    "refused-100": ("quickstart", ("sweep", "--dry-run", "--replicates", "100")),
    "refused-188": ("quickstart", ("sweep", "--dry-run", "--replicates", "188")),
    "refused-2": ("quickstart", ("sweep", "--dry-run", "--replicates", "2")),
    "refused-for-the-earlier-run": (
        "quickstart", ("sweep", "--dry-run", *PAIRED, "--replicates", "300", "--max-mde", "0.1")),
    "accept-any-change": ("quickstart", ("sweep", "--dry-run", "--replicates", "2", "--max-mde", "1")),
    "plan-400": ("quickstart", ("sweep", "--dry-run", "--replicates", "400", "--max-mde", "0.15")),
    "plan-large": ("large", ("sweep", "--dry-run")),
    "plan-small": ("small", ("sweep", "--dry-run", "--max-mde", "0.55")),
    "diff": ("quickstart", ("diff", "--store", "two")),
    "check-without-an-event": ("quickstart", ("check", "--store", "two")),
    "check-timeout": ("quickstart", ("check", "--store", "two", "--event", "timeout")),
    "runs-baseline": ("quickstart", ("runs", "--store", "two", "--baseline")),
}
COMMANDS |= {f"{name}-json": (folder, (words[0], "--json", *words[1:])) for name, (folder, words) in COMMANDS.items()}

#: Runs the command in this interpreter and writes, to the file named first, whether
#: ``scipy.stats`` was loaded when it ended and the process's id. A salt, when one is given, is the new run's.
PROBE = """\
import json, os, sys
out, salt, *words = sys.argv[1:]
if salt:
    from poisson_prove import executor
    executor.new_run_salt = lambda: salt
try:
    from poisson_prove._start import main
    code = main(words)
finally:
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"loaded": "scipy.stats" in sys.modules, "pid": os.getpid()}, f)
sys.exit(code)
"""
#: What would change the words a command prints from one machine to the next.
UNSET = ("CI", "COLUMNS", "FORCE_COLOR", "LINES", "NO_COLOR", "POISSON_PROVE_STORE", "PROOFLOAD_STORE")


class Ran(NamedTuple):
    code: int
    stdout: str
    stderr: str
    #: Whether ``scipy.stats`` was loaded when the command ended.
    loaded: bool
    pid: int


def run(folder: Path, words: Sequence[str], *, salt: str = "", env: dict[str, str] | None = None) -> Ran:
    """``poisson-prove WORDS`` in ``folder``, in an interpreter of its own that leaves nothing there."""
    kept = {name: value for name, value in os.environ.items() if name not in UNSET}
    with tempfile.TemporaryDirectory(prefix="sweep-start-") as outside:
        out = Path(outside) / "seen.json"
        done = subprocess.run(
            [sys.executable, "-I", "-c", PROBE, str(out), salt, *words],
            cwd=folder, env={**kept, **(env or {})}, stdin=subprocess.DEVNULL, capture_output=True, timeout=600,
        )
        stdout, stderr = done.stdout.decode("utf-8"), done.stderr.decode("utf-8")
        assert out.exists(), stderr
        seen = json.loads(out.read_text(encoding="utf-8"))
    return Ran(done.returncode, stdout, stderr, seen["loaded"], seen["pid"])


def make(base: Path) -> None:
    """The three folders, and the quickstart's two stores."""
    for name, text in SPECS.items():
        (base / name).mkdir()
        (base / name / "prove.toml").write_text(text, encoding="utf-8")
    here = base / "quickstart"
    first = run(here, FIRST, salt=SALT)
    assert first.code == 0, first.stderr
    shutil.copytree(here / "one", here / "two")
    second = run(here, SECOND)
    assert second.code == 0, second.stderr


#: What differs between two runs of one command on one build: a run's id, salt and start, the name a
#: run gets from the day it starts, the version that made the store's runs, and where Prove is installed.
OWN = [
    (re.compile(r'"(run_id|run_salt|created_at|poisson_prove_version)": "[^"]*"'), r'"\1": "..."'),
    (re.compile(r'"run_name": "mock-agent \d{4}-\d\d-\d\d [a-z]+"'), '"run_name": "..."'),
    (re.compile(r'"target_file": "[^"]*(poisson_prove[^"]*)"'), r'"target_file": ".../\1"'),
    (re.compile(r"\b\d{8}T\d{6}Z-[0-9a-f]{4}\b"), "RUN"),
]


def shown(text: str) -> list[str]:
    """The lines a command printed, with what is each run's own taken out."""
    for own, instead in OWN:
        text = own.sub(instead, text)
    return text.splitlines()


# ---------- the files ----------

#: The folders of a machine a start could write to, each made empty, by the variable that names it.
FOLDERS = {"HOME": "home", "XDG_CACHE_HOME": "cache", "XDG_STATE_HOME": "state", "TMPDIR": "tmp"}
SMALL_SWEEP = ("sweep", "--yes", "--max-mde", "0.55")
SMALL_PLAN = ("sweep", "--dry-run", "--max-mde", "0.55")


def left(base: Path, words: Sequence[str]) -> list[str]:
    """Every file under ``base`` after a command in ``base/work``, which holds the 4 by 31 spec, with
    ``FOLDERS`` beside it; a run's folder is written ``RUN``."""
    for name in (*FOLDERS.values(), "work"):
        (base / name).mkdir()
    (base / "work" / "prove.toml").write_text(SPECS["small"], encoding="utf-8")
    ran = run(base / "work", words, env={name: str(base / folder) for name, folder in FOLDERS.items()})
    assert ran.code == 0, ran.stderr
    files = [path.relative_to(base).as_posix() for path in base.rglob("*") if not path.is_dir()]
    return sorted(OWN[-1][0].sub("RUN", name) for name in files)


# ---------- the three files ----------


def main(out: Path) -> None:
    import poisson_prove
    from poisson_prove import _limits

    rows = [json.dumps({"read": list(read), "answer": answer(_limits, read)}) for read in DESIGNS]
    (out / "designs.json").write_text("[\n" + ",\n".join(rows) + "\n]\n", encoding="utf-8")
    with tempfile.TemporaryDirectory() as held:
        base = Path(held)
        make(base)
        printed = {}
        for name, (folder, words) in COMMANDS.items():
            ran = run(base / folder, words)
            printed[name] = {"exit": ran.code, "stdout": shown(ran.stdout), "stderr": shown(ran.stderr)}
        files = {}
        for name, words in (("plan", SMALL_PLAN), ("sweep", SMALL_SWEEP)):
            (base / name).mkdir()
            files[name] = left(base / name, words)
    for name, document in (("commands.json", printed), ("files.json", files)):
        text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
        (out / name).write_text(text, encoding="utf-8")
    print(f"wrote {out} with poisson-prove {poisson_prove.__version__} at {poisson_prove.__file__}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
