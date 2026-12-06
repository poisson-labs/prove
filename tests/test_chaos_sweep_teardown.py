"""A local sweep run from Python leaves the chaos seam as it found it.

``chaos.install`` arms the seam once per process and remembers it. A local sweep arms it in the
process that runs the sweep, so before this was fixed a sweep run from Python (``cli.main``,
``core.run`` or the executor) left the seam armed when it returned: a second sweep in the same
process with another ``[chaos]`` fault ran as the first one's arm, recorded the first one's fault
in its manifest, and left ``httpx`` patched for everything after it.

Each case runs its sweeps in a Python process of its own, started for the test, so the pytest
process (from which the chaos tests fork their children) is never armed here.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("httpx", reason="a faulted arm needs the client loaded")

SALT = "0123456789abcdef"
FAULT = "llm_error_single"

ROLLOUT = '''\
from poisson_prove import Episode


def rollout(cfg, seed):
    return Episode(outcome="resolved", t=1, horizon=10)


def interrupted(cfg, seed):
    raise KeyboardInterrupt
'''


def spec(target: str, fault: str) -> str:
    return textwrap.dedent(
        f"""\
        target = "{target}"
        target_id = "teardown"
        t_unit = "steps"
        replicates = 2

        [axes.body]
        type = "categorical"
        values = ["a"]

        [chaos]
        fault = "{fault}"
        """
    )


#: Runs in the child: the sweeps given on the command line, one after another, in this one
#: process, and after each whether the seam is armed and whether httpx's send is its own.
CHILD = '''\
import io, json, sys

import httpx

from poisson_prove import chaos, cli

originals = (httpx.Client.send, httpx.AsyncClient.send)
report = []
for name in json.loads(sys.argv[1]):
    code = cli.main(
        ["--store", "runs", "sweep", name, "--yes", "--max-mde", "1", "--salt", "SALT"],
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        stdin=io.StringIO(),
    )
    report.append(
        {
            "spec": name,
            "code": code,
            "armed": chaos._STATUS is not None,
            "own_send": (httpx.Client.send, httpx.AsyncClient.send) == originals,
        }
    )
print(json.dumps(report))
'''.replace("SALT", SALT)


def sweeps(folder: Path, *names: str) -> list[dict[str, object]]:
    done = subprocess.run(
        [sys.executable, "-c", CHILD, json.dumps(list(names))],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=300,
        env={
            "PATH": str(Path(sys.executable).parent),
            "HOME": str(folder),
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            "OPENBLAS_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
        },
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def manifests(store: Path) -> dict[str, dict[str, object]]:
    """Each run's recorded ``[chaos]``, by the fault its spec asked for."""
    out = {}
    for run in sorted(p for p in store.iterdir() if (p / "manifest.json").is_file()):
        recorded = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        chaos = recorded["environment"]["chaos"]
        out[chaos["fault"]] = chaos
    return out


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "teardown_target.py").write_text(ROLLOUT, encoding="utf-8")
    (tmp_path / "calm.toml").write_text(spec("teardown_target:rollout", "none"), encoding="utf-8")
    (tmp_path / "faulted.toml").write_text(spec("teardown_target:rollout", FAULT), encoding="utf-8")
    (tmp_path / "interrupted.toml").write_text(
        spec("teardown_target:interrupted", FAULT), encoding="utf-8"
    )
    return tmp_path


def test_a_sweep_disarms_the_seam_it_armed_when_it_returns(folder: Path) -> None:
    (first, second) = sweeps(folder, "calm.toml", "faulted.toml")
    assert first == {"spec": "calm.toml", "code": 0, "armed": False, "own_send": True}, first
    assert second == {"spec": "faulted.toml", "code": 0, "armed": False, "own_send": True}, second


def test_a_second_sweep_in_the_process_arms_its_own_fault_not_the_first_ones(folder: Path) -> None:
    sweeps(folder, "calm.toml", "faulted.toml")
    recorded = manifests(folder / "runs")
    assert set(recorded) == {"none", FAULT}, recorded
    assert recorded["none"]["hooks"] == [], recorded["none"]
    assert recorded[FAULT]["hooks"], recorded[FAULT]


def test_an_interrupted_sweep_disarms_the_seam_too(folder: Path) -> None:
    (interrupted, after) = sweeps(folder, "interrupted.toml", "calm.toml")
    assert interrupted == {
        "spec": "interrupted.toml",
        "code": 130,
        "armed": False,
        "own_send": True,
    }, interrupted
    assert after["code"] == 0 and after["armed"] is False, after
    assert set(manifests(folder / "runs")) == {FAULT, "none"}
