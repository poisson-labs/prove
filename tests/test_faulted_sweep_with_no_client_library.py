"""A faulted sweep whose agent has loaded no client library says why it cannot run.

A fault is put into the replies of ``httpx`` or ``httpx2``. With neither loaded when the sweep starts
there is nothing to put it into, and the sweep stops before it calls the agent. That used to read as
an unexpected failure, exit 3, with the reason only in ``errors.log``. It is a refusal: exit 1, the
reason on the ``error:`` line, a ``next:`` line, and nothing written; a resumed run is left as it was.

Each sweep runs in a process of its own, as which libraries a process has loaded is what is tested.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from test_next_chain import child_env
from test_next_commands_as_printed import errors, prove

AGENT = """\
from pathlib import Path

{imports}
from poisson_prove import Episode


def rollout(cfg, seed):
    with open(Path(__file__).with_name("called"), "a") as held:
        held.write("call\\n")
    return Episode(outcome="ok", t=1, horizon=10)
"""
SPEC = """\
target = "agent:rollout"
target_id = "agent"
t_unit = "steps"
replicates = 2

[axes.cell]
type = "categorical"
values = ["a"]
"""


def chaos(fault: str) -> str:
    return f'\n[chaos]\nfault = "{fault}"\n'


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "agent.py").write_text(AGENT.format(imports=""), encoding="utf-8")
    (tmp_path / "prove.toml").write_text(SPEC + chaos("llm_empty_single"), encoding="utf-8")
    return tmp_path


def calls(folder: Path) -> int:
    held = folder / "called"
    return len(held.read_text(encoding="utf-8").splitlines()) if held.exists() else 0


@pytest.mark.parametrize("more", [(), ("--json",)], ids=["text", "json"])
def test_the_reason_is_on_the_error_line_and_nothing_ran(folder: Path, more: tuple[str, ...]) -> None:
    done = prove(folder, "sweep", "--yes", "--max-mde", "1", *more)
    assert done.code == 1, done
    (line,) = errors(done)
    assert "httpx" in line and "httpx2" in line and "unexpected failure" not in line, line
    assert len(done.nexts) == 1 and "import" in done.nexts[0], done.nexts
    assert calls(folder) == 0 and not (folder / "prove-runs").exists()
    assert not (folder / "home" / ".cache" / "poisson-prove" / "errors.log").exists()
    if more:
        assert done.out == "", done.out


def test_a_resume_refused_for_it_leaves_the_run_as_it_was(folder: Path) -> None:
    (folder / "plain.toml").write_text(SPEC, encoding="utf-8")
    stopped = prove(folder, "sweep", "--yes", "--max-mde", "1", "--max-rollouts", "1", "--batch-size", "1", "plain.toml")
    (run,) = (p.parent for p in (folder / "prove-runs").glob("*/manifest.json"))
    before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
    assert calls(folder) == 1, stopped
    done = prove(folder, "sweep", "--yes", "--max-mde", "1", "--resume", "--replicates", "3")
    assert done.code == 1 and "httpx" in errors(done)[0], done
    assert {p: p.read_bytes() for p in run.rglob("*") if p.is_file()} == before
    assert calls(folder) == 1


def test_the_control_arm_and_an_agent_with_its_client_loaded_run(folder: Path) -> None:
    """``fault = "none"`` needs no client library, and a library the agent's module imports is one."""
    pytest.importorskip("httpx", reason="the client library the second agent imports")
    (folder / "none.toml").write_text(SPEC + chaos("none"), encoding="utf-8")
    assert prove(folder, "sweep", "--yes", "--max-mde", "1", "none.toml").code == 0
    (folder / "agent.py").write_text(AGENT.format(imports="import httpx  # noqa: F401"), encoding="utf-8")
    done = prove(folder, "sweep", "--yes", "--max-mde", "1")
    assert done.code == 0 and calls(folder) == 4, done


LEAVES_IT = """\
import sys

import httpx

from poisson_prove.cli import main

own = (httpx.Client.send, httpx.AsyncClient.send)
code = main(["sweep", "--yes", "--max-mde", "1"])
print("restored", code, (httpx.Client.send, httpx.AsyncClient.send) == own)
"""


def test_a_faulted_sweep_leaves_the_client_library_as_it_found_it(folder: Path) -> None:
    """Asking whether the fault has a client puts the fault in; a program that sweeps gets its library back."""
    pytest.importorskip("httpx", reason="the client library the program imports")
    done = subprocess.run(
        [sys.executable, "-c", LEAVES_IT], cwd=folder, env=child_env(folder), stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0 and "restored 0 True" in done.stdout, done
    assert calls(folder) == 2
