"""Print what Poisson Prove 0.5.0 writes to stdout, without ``--json``, for the commands the lab
release's module M2 must leave as they are (F10): ``runs``, a sweep's plan and its done block.

Run once, by the interpreter of a fresh virtualenv that holds ``poisson-prove==0.5.0`` from PyPI::

    /path/to/venv/bin/python print_text.py

It copies the stability corpus's ``work/`` folder (``../stability-0.5.0/work``: the specs, the
rollouts and the stores 0.5.0 wrote) to a temporary folder, runs every command of ``COMMANDS``
there in order, and writes each command's stdout to ``printed/NAME.txt`` and its words and exit
code to ``text.json``. No model, no network, no key. ``tests/test_lr_m2_facts.py`` reads what this
leaves and never runs it.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parent / "stability-0.5.0" / "work"
VERSION = "0.5.0"
ENV = {"NO_COLOR": "1", "PYTHONIOENCODING": "utf-8"}
SWEPT = ("--yes", "--batch-size", "4096", "--store", "text-runs", "--salt", "m2")

#: (name, words after ``poisson-prove``), run in this order in one copy of the folder.
COMMANDS: list[tuple[str, tuple[str, ...]]] = [
    ("runs-quickstart", ("runs", "--store", "quickstart-runs")),
    ("runs-words", ("runs", "--store", "words-runs")),
    ("runs-kindless", ("runs", "--store", "kindless-runs")),
    ("runs-listing", ("runs", "--store", "listing-runs")),
    ("plan-no-cost", ("sweep", "listing.toml", "--dry-run", "--store", "no-runs", "--max-mde", "1", "--salt", "m2")),
    ("plan-with-cost", ("sweep", "prove.toml", "--dry-run", "--store", "no-runs", "--salt", "m2")),
    ("done-no-cost", ("sweep", "listing.toml", *SWEPT, "--name", "plain", "--max-mde", "1")),
    ("done-with-cost", ("sweep", "prove.toml", *SWEPT, "--name", "priced")),
    ("done-paired", ("sweep", "listing.toml", "--yes", "--batch-size", "4096", "--store", "text-runs", "--name", "second",
                     "--max-mde", "1", "--target", "stability_targets:rollout_safer", "--pair-with", "plain")),
    ("stopped-max-rollouts", ("sweep", "listing.toml", *SWEPT, "--name", "short", "--max-mde", "1", "--max-rollouts", "5")),
]


def main() -> None:
    installed = importlib.metadata.version("poisson-prove")
    assert installed == VERSION, f"this interpreter holds poisson-prove {installed}, not {VERSION}"
    printed = HERE / "printed"
    shutil.rmtree(printed, ignore_errors=True)
    printed.mkdir()
    index = []
    with tempfile.TemporaryDirectory(prefix="prove-text-") as scratch:
        work = Path(shutil.copytree(WORK, Path(scratch) / "work", ignore=shutil.ignore_patterns("__pycache__")))
        env = {key: value for key, value in os.environ.items() if not key.startswith(("POISSON_", "PROOFLOAD_", "PYTHON"))}
        env.update(ENV, HOME=str(Path(scratch) / "home"), PYTHONPATH=str(work))
        for name, argv in COMMANDS:
            done = subprocess.run([sys.executable, "-m", "poisson_prove", *argv], cwd=work, env=env,
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
            (printed / f"{name}.txt").write_bytes(done.stdout)
            index.append({"name": name, "argv": list(argv), "exit": done.returncode})
    record = {"printed_by": {"poisson-prove": installed, "python": ".".join(map(str, sys.version_info[:3]))},
              "env": ENV, "commands": index}
    (HERE / "text.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
