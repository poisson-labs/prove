"""Print the power gate's refusals in text, the way a person types them, with the Prove the
running interpreter imports; one file per command: stdout, stderr and the exit code."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

MOCK = "poisson_prove.examples.mock_agent:rollout"


def spec(replicates: int, tasks: list[str], rates: list[float], failures: list[str], cost: bool = False) -> str:
    return (
        f'target = "{MOCK}"\ntarget_id = "sized"\nt_unit = "tool_calls"\nreplicates = {replicates}\n\n'
        f'[axes.task_id]\ntype = "categorical"\nvalues = {json.dumps(tasks)}\n\n'
        f'[axes.tool_fail_rate]\ntype = "continuous"\nvalues = {json.dumps(rates)}\n\n'
        f"[declare]\nfailures = {json.dumps(failures)}\n" + ("\n[cost]\nusd_per_rollout = 0\n" if cost else "")
    )


SPECS = {
    "example.toml": spec(194, ["search", "checkout", "refund"], [0.0, 0.3, 0.55], ["timeout", "violated"], cost=True),
    "small.toml": spec(40, ["search", "refund"], [0.3, 0.55], ["violated"]),
    "fisher.toml": spec(107, ["search"], [0.3], ["violated"]),
    "one.toml": spec(1, ["search"], [0.3], ["violated"]),
}
SETUP = [["--store", "runs", "sweep", "small.toml", "--yes", "--replicates", "20", "--max-mde", "1", "--name", "base20"]]
COMMANDS = {
    "paired-dry-run": ["--store", "runs", "sweep", "example.toml", "--replicates", "20", "--dry-run"],
    "paired-yes": ["--store", "runs", "sweep", "example.toml", "--replicates", "20", "--yes"],
    "paired-try": ["--store", "runs", "sweep", "example.toml", "--replicates", "20", "--try", "--yes"],
    "fisher-dry-run": ["--store", "runs", "sweep", "fisher.toml", "--dry-run"],
    "fisher-yes": ["--store", "runs", "sweep", "fisher.toml", "--yes"],
    "none-dry-run": ["--store", "runs", "sweep", "one.toml", "--dry-run"],
    "none-yes": ["--store", "runs", "sweep", "one.toml", "--yes"],
    "earlier-dry-run": ["--store", "runs", "sweep", "small.toml", "--pair-with", "base20", "--max-mde", "0.4", "--dry-run"],
    "earlier-yes": ["--store", "runs", "sweep", "small.toml", "--pair-with", "base20", "--max-mde", "0.4", "--yes"],
}


def env(home: Path) -> dict[str, str]:
    drop = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "PYTHONWARNINGS", "CI", "BROWSER", "PYTHONHASHSEED", "COLUMNS")
    out = {k: v for k, v in os.environ.items() if k not in drop}
    out.update(HOME=str(home), NO_COLOR="1", LC_ALL="C.UTF-8", PYTHONIOENCODING="utf-8")
    return out


def run(work: Path, argv: list[str]) -> dict[str, object]:
    done = subprocess.run([sys.executable, "-m", "poisson_prove", *argv], cwd=work, env=env(work.parent / "home"),
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
    return {"argv": argv, "exit": done.returncode, "stdout": done.stdout.decode("utf-8"), "stderr": done.stderr.decode("utf-8")}


def main(out: Path) -> None:
    work = out / "work"
    shutil.rmtree(out, ignore_errors=True)
    work.mkdir(parents=True)
    for name, text in SPECS.items():
        (work / name).write_text(text, encoding="utf-8")
    for argv in SETUP:
        assert run(work, argv)["exit"] == 0
    printed = {name: run(work, argv) for name, argv in COMMANDS.items()}
    (out / "printed.json").write_text(json.dumps(printed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
