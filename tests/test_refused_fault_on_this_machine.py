"""A fault that cannot be applied ends a sweep on this machine, whichever way it is met.

The refusal used to be one errored row, and the sweep ran on to ``complete``, on two ways through:
under ``--episode-timeout``, where each rollout runs in a process of its own and that process
reported the refusal as an error like any other; and where ``position()`` refused the attempt it
was given, which was caught as whatever a rollout raises is. A run like that reads as a
measurement of a fault that was never injected.

Now each ends the sweep with the reason, also where the rollout caught what was raised in it. What had finished is stored and the run is left partial.
Where the fault is not meant, with no ``[chaos]`` table, in the control arm's ``fault = "none"``, at a
``rate`` of 0 or at a step the table does not list, ``position()``'s refusal is still the rollout's own
error, one errored row.

A block of ``chaos.injecting`` used by hand raises the refusal as well, whatever error the code inside
it ended in: an SDK wraps what a call raised in an error of its own.

Workers are held to the same in ``test_refused_fault_on_a_worker.py``.
"""

from __future__ import annotations

import io
import json
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from isolated_support import FORK_AVAILABLE, isolated
from poisson_prove import chaos
from poisson_prove.capture import CaptureSpec
from poisson_prove.chaos import ChaosError, ChaosSpec
from poisson_prove.cli import main
from poisson_prove.episode import Episode
from poisson_prove.executor import plan, run_local
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store

EACH = 3
FAULT = ChaosSpec(fault="llm_empty_single", rate=1.0, steps=("solve",))
#: The reason, in the words the seam gives it.
NOT_THERE = "does not resolve against the response body"
NOT_AN_ATTEMPT = "position() attempt is 1-based"

pytestmark = pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")

TIMEOUTS = pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-process", "episode-timeout"])


# ---------- the rollouts: in cell "a" the fault applies, in cell "b" it cannot ----------


def _note(cfg: Mapping[str, Any]) -> None:
    """Leave a file for this call, so that a test can count the calls of each cell."""
    calls = Path(os.environ["REFUSED_FAULT_CALLS"])
    (calls / f"{cfg['cell']}-{os.getpid()}-{len(list(calls.iterdir()))}").touch()


def _ask(cfg: Mapping[str, Any], attempt: int = 1) -> None:
    """One model call, answered in process. In cell ``b`` the reply has no message to edit."""
    import httpx

    message = {"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
    reply = {"choices": [] if cfg["cell"] == "b" else [message]}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=reply))
    with httpx.Client(transport=transport, base_url="http://model.invalid") as client:
        with chaos.position("solve", attempt):
            client.post("/v1/chat/completions", json={"model": "m", "messages": []})


def no_message(cfg: Mapping[str, Any], seed: int) -> Episode:
    """The reply holds nothing for the fault to edit."""
    _note(cfg)
    _ask(cfg)
    return Episode(outcome="survived", t=1.0, horizon=10.0)


def attempt_zero(cfg: Mapping[str, Any], seed: int) -> Episode:
    """The rollout counts its attempts from 0, which ``position()`` refuses."""
    _note(cfg)
    if cfg["cell"] == "b":
        with chaos.position("solve", 0):
            pass
    return Episode(outcome="survived", t=1.0, horizon=10.0)


def attempt_zero_caught(cfg: Mapping[str, Any], seed: int) -> Episode:
    """The rollout catches ``position()``'s refusal, and carries on with no fault injected."""
    _note(cfg)
    if cfg["cell"] == "b":
        try:
            with chaos.position("solve", 0):
                pass
        except Exception:
            pass
    return Episode(outcome="survived", t=1.0, horizon=10.0)


def asks_again(cfg: Mapping[str, Any], seed: int) -> Episode:
    """The agent takes the refusal for a fault of the network and asks until its time is up."""
    _note(cfg)
    while True:
        try:
            _ask(cfg)
        except Exception:
            time.sleep(0.05)
        else:
            return Episode(outcome="survived", t=1.0, horizon=10.0)


def raises_it(cfg: Mapping[str, Any], seed: int) -> Episode:
    """The rollout raises the refusal itself."""
    _note(cfg)
    if cfg["cell"] == "b":
        raise ChaosError("the agent has no step to inject into")
    return Episode(outcome="survived", t=1.0, horizon=10.0)


ROLLOUTS = {
    "no-message": (no_message, NOT_THERE),
    "attempt-zero": (attempt_zero, NOT_AN_ATTEMPT),
    "attempt-zero-caught": (attempt_zero_caught, NOT_AN_ATTEMPT),
    "asks-again": (asks_again, NOT_THERE),
    "raised-by-the-rollout": (raises_it, "the agent has no step to inject into"),
}


def _swept(
    root: str, which: str, timeout: float | None, fault: ChaosSpec | None = FAULT, captured: bool = False
) -> dict[str, Any]:
    """One sweep of both cells, and how it ended. Runs in a process of its own: the seam and the
    recorder are armed once per process."""
    import httpx  # noqa: F401 - a faulted sweep needs the client library loaded before it starts

    calls = Path(root) / "calls"
    calls.mkdir(parents=True)
    os.environ["REFUSED_FAULT_CALLS"] = str(calls)
    store = Store(Path(root) / "store")
    spec = SweepSpec.build(
        [{"cell": "a"}, {"cell": "b"}], target_id="t@v0", t_unit="steps", replicates=EACH,
        chaos=fault,
        capture=CaptureSpec(max_observation_bytes=1000) if captured else None,
    )
    p = plan(spec, store)
    raised = None
    try:
        run_local(p, ROLLOUTS[which][0], store, episode_timeout=timeout)
    except ChaosError as exc:
        raised = str(exc)
    rows = store.read(p.run_id, meta=False)
    return {
        "raised": raised,
        "status": store.manifest(p.run_id).status,
        "cells": sorted(config["cell"] for config in rows["config"]),
        "errors": [error for error in rows["error"] if isinstance(error, str)],
        "calls": {cell: len(list(calls.glob(f"{cell}-*"))) for cell in "ab"},
    }


@pytest.mark.parametrize(
    ("which", "timeout"),
    [
        ("no-message", 30.0),
        ("asks-again", 3.0),
        ("attempt-zero", None),
        ("attempt-zero", 30.0),
        ("attempt-zero-caught", None),
        ("attempt-zero-caught", 30.0),
        ("raised-by-the-rollout", None),
        ("raised-by-the-rollout", 30.0),
    ],
)
def test_the_sweep_stops_with_the_reason_and_keeps_what_had_finished(
    tmp_path: Path, which: str, timeout: float | None
) -> None:
    """A reply the fault cannot edit always stopped a sweep whose rollouts run in this process, so
    that one is asked only under a timeout, and an agent that never stops asking has to be."""
    ended = isolated(_swept, str(tmp_path), which, timeout)
    assert ended["raised"] is not None and ROLLOUTS[which][1] in ended["raised"], ended
    assert "Traceback" not in ended["raised"], ended
    assert ended["status"] == "partial" and ended["errors"] == [], ended
    assert ended["cells"] == ["a"] * EACH and ended["calls"] == {"a": EACH, "b": 1}, ended


@TIMEOUTS
def test_the_sweep_stops_with_capture_on_too(tmp_path: Path, timeout: float | None) -> None:
    pytest.importorskip("opentelemetry.sdk", reason="capture lives behind the [agent] extra")
    for which in ("attempt-zero", "raised-by-the-rollout"):
        ended = isolated(_swept, str(tmp_path / which), which, timeout, FAULT, True)
        assert ended["raised"] is not None and ROLLOUTS[which][1] in ended["raised"], ended
        assert ended["cells"] == ["a"] * EACH and ended["errors"] == [], ended


NOWHERE = ChaosSpec(fault="llm_empty_single", rate=0.0, steps=("solve",))
NOT_MEANT = pytest.mark.parametrize(
    "fault",
    [
        None,
        ChaosSpec(fault="none"),
        ChaosSpec(fault="llm_empty_single", rate=1.0, steps=("answer",)),
        NOWHERE,
    ],
    ids=["no-table", "control-arm", "another-step", "rate-0"],
)


@TIMEOUTS
@NOT_MEANT
def test_where_no_fault_was_meant_it_is_the_rollouts_own_error(
    tmp_path: Path, fault: ChaosSpec | None, timeout: float | None
) -> None:
    ended = isolated(_swept, str(tmp_path), "attempt-zero", timeout, fault)
    assert ended["raised"] is None and ended["status"] == "complete", ended
    assert len(ended["errors"]) == EACH and all(NOT_AN_ATTEMPT in error for error in ended["errors"]), ended


@TIMEOUTS
def test_where_no_fault_was_meant_it_is_the_rollouts_own_error_with_capture_on_too(
    tmp_path: Path, timeout: float | None
) -> None:
    pytest.importorskip("opentelemetry.sdk", reason="capture lives behind the [agent] extra")
    ended = isolated(_swept, str(tmp_path), "attempt-zero", timeout, NOWHERE, True)
    assert ended["raised"] is None and ended["status"] == "complete", ended
    assert len(ended["errors"]) == EACH and all(NOT_AN_ATTEMPT in error for error in ended["errors"]), ended


@TIMEOUTS
@pytest.mark.parametrize(
    ("fault", "stops"),
    [(NOWHERE, False), (ChaosSpec(fault="llm_empty_single", rate=1.0, steps=("answer",)), True)],
    ids=["rate-0", "another-step"],
)
def test_a_refusal_the_rollout_raises_itself_stops_the_sweep_wherever_a_fault_can_be_injected(
    tmp_path: Path, fault: ChaosSpec, stops: bool, timeout: float | None
) -> None:
    """It names no step, so only a rate of 0 makes it the rollout's own error."""
    ended = isolated(_swept, str(tmp_path), "raised-by-the-rollout", timeout, fault)
    said = ROLLOUTS["raised-by-the-rollout"][1]
    if stops:
        assert ended["raised"] == said and ended["status"] == "partial" and ended["errors"] == [], ended
    else:
        assert ended["raised"] is None and ended["status"] == "complete", ended
        assert len(ended["errors"]) == EACH and all(said in error for error in ended["errors"]), ended


@TIMEOUTS
@NOT_MEANT
def test_a_caught_refusal_where_no_fault_was_meant_costs_nothing(
    tmp_path: Path, fault: ChaosSpec | None, timeout: float | None
) -> None:
    ended = isolated(_swept, str(tmp_path), "attempt-zero-caught", timeout, fault)
    assert ended["raised"] is None and ended["status"] == "complete", ended
    assert ended["errors"] == [] and ended["calls"] == {"a": EACH, "b": EACH}, ended


def _by_command(root: str, *more: str) -> tuple[int, str, str, list[dict[str, Any]], str]:
    """``poisson-prove sweep`` on the first rollout, in a process of its own: its exit code, what
    it printed, the runs it left and the errors log."""
    import httpx  # noqa: F401

    folder = Path(root)
    (folder / "calls").mkdir(parents=True)
    (folder / "home").mkdir()
    os.environ["REFUSED_FAULT_CALLS"] = str(folder / "calls")
    os.environ["HOME"] = str(folder / "home")
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE"):
        os.environ.pop(name, None)
    (folder / "prove.toml").write_text(
        f'target = "{__name__}:no_message"\ntarget_id = "t@v0"\nt_unit = "steps"\nreplicates = {EACH}\n\n'
        '[axes.cell]\ntype = "categorical"\nvalues = ["a", "b"]\n\n'
        '[chaos]\nfault = "llm_empty_single"\nrate = 1.0\nsteps = ["solve"]\n',
        encoding="utf-8",
    )
    os.chdir(folder)

    def run(*argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())
        return code, out.getvalue(), err.getvalue()

    code, out, err = run("sweep", "--yes", "--max-mde", "1", *more)
    runs = json.loads(run("runs", "--json")[1])["runs"]
    log = folder / "home" / ".cache" / "poisson-prove" / "errors.log"
    return code, out, err, runs, log.read_text(encoding="utf-8") if log.is_file() else ""


def test_the_command_ends_the_same_way_with_a_timeout_as_without(tmp_path: Path) -> None:
    without = isolated(_by_command, str(tmp_path / "without"))
    under = isolated(_by_command, str(tmp_path / "under"), "--episode-timeout", "30")
    for code, _, err, runs, log in (without, under):
        assert code == 3 and "ChaosError" in err, (code, err)
        assert [(run["status"], run["rows"]) for run in runs] == [("partial", EACH)], runs
        assert "ChaosError: " in log and NOT_THERE in log, log


# ---------- injecting() used by hand ----------


class SdkError(Exception):
    """What a client library makes of an error raised inside a call."""


def test_a_block_that_ends_in_another_error_raises_the_refusal() -> None:
    with pytest.raises(ChaosError) as refused:
        with chaos.injecting(FAULT, 1):
            try:
                with chaos.position("solve", 0):
                    pass
            except ChaosError as exc:
                raise SdkError("connection error") from exc
    assert NOT_AN_ATTEMPT in str(refused.value)
    # The block is over: a position outside one is refused as it is with no fault at all.
    with chaos.injecting(FAULT, 2) as records:
        pass
    assert records == []


@pytest.mark.parametrize("ending", [KeyboardInterrupt, SystemExit])
def test_a_block_that_a_person_or_the_process_ends_is_not_kept_from_ending(ending: type[BaseException]) -> None:
    with pytest.raises(ending):
        with chaos.injecting(FAULT, 1):
            try:
                with chaos.position("solve", 0):
                    pass
            except ChaosError:
                raise ending from None


def test_a_block_with_no_refusal_raises_its_own_error() -> None:
    with pytest.raises(SdkError):
        with chaos.injecting(FAULT, 1):
            raise SdkError("connection error")
