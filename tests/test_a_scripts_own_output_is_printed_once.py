"""What a script printed before it swept is printed once.

Under ``episode_timeout`` each rollout runs in a process of its own, forked from the script's. Output
the script had written and Python still held was copied into each of them, and each wrote it again as
it ended. It showed where the script had pointed ``sys.stdout`` somewhere else for the sweep, as
``contextlib.redirect_stdout`` does: Python hands on what ``sys.stdout`` holds before it forks, and
not what the script's first output does.

The script is started without ``PYTHONUNBUFFERED``, whatever the tests run under: with it Python holds
no output back, so there is nothing to print twice and the test could not fail.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from isolated_support import FORK_AVAILABLE

SCRIPT = """\
import contextlib
import io
import sys

from poisson_prove.episode import Episode
from poisson_prove.executor import plan, run_local
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store


def rollout(cfg, seed):
    return Episode(outcome="ok", t=1, horizon=10)


print("written before the sweep")
store = Store(sys.argv[1])
p = plan(SweepSpec.build([{"x": 1}], target_id="t@v0", t_unit="steps", replicates=3), store)
with contextlib.redirect_stdout(io.StringIO()):
    summary = run_local(p, rollout, store, episode_timeout=30.0)
print("ok rollouts:", summary.n_ok)
"""


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
def test_a_timed_sweep_does_not_print_the_scripts_waiting_output_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONUNBUFFERED", "1")
    env = {key: value for key, value in os.environ.items() if key != "PYTHONUNBUFFERED"}
    script = tmp_path / "script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(script), str(tmp_path / "store")], env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["written before the sweep", "ok rollouts: 3"]
