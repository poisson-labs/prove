"""A sweep that is stopped: SIGINT, SIGTERM and SIGHUP on this machine, on Modal and on a cloud
account, in the command line and in the terminal app.

The rule: a stop signal ends ``sweep`` as Ctrl-C does. Every conversation that had finished is in
the store, the run's ``events.jsonl`` ends with ``interrupted`` counting the rows kept, the exit
code is 130, ``sweep --resume`` finishes the run with the rows one uninterrupted sweep would have
made, and no process the sweep started is left running. The conversation in flight is never stored.
A sweep that had already finished is not stopped: it ends ``done``.

**How it is reached.** Every case is a real ``poisson-prove`` process (``stop_support.Child``) that
the test signals once the target says it is mid-rollout, or that the target signals itself at an
exact point: as a part lands, as the run is marked complete, as a line goes into the event log, as
a child process starts. Nothing is timed. The cloud cases use the cloud backend's fakes
(``rb_cloud_support``); the terminal app runs on a pseudo-terminal (``pf6_support``).
"""

from __future__ import annotations

import contextlib
import json
import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from pf6_support import MOCK, Step, after_app, cli, run_pty
from rb_cloud_support import PROVE, CloudWorld, Pool, alive, cloud_table, wait_for, world
from stop_support import (
    CAPTURE_TABLE,
    CODES,
    HOOK_AFTER,
    HOOK_EVENT,
    HOOK_APPEND,
    HOOK_FORK,
    HOOKS_POPEN,
    HOOKS_WAIT_LOCK,
    SIGNALS,
    SWEEP,
    Child,
    appends,
    events,
    fired,
    folder,
    gone,
    kinds,
    pids,
    reap,
    rows,
    run,
    run_ids,
    stop,
    the_store,
)

FORKS = "fork" in multiprocessing.get_all_start_methods()
needs_fork = pytest.mark.skipif(not FORKS, reason="a rollout's process is forked only where fork exists")
TIMEOUT = ("--episode-timeout", "600")
MODAL = ("--backend", "modal")
#: What a row is compared on: a resumed run against one uninterrupted run.
COMPARED = ["config_hash", "replicate_index", "seed", "config", "outcome", "t"]


def the_run(base: Path) -> str:
    (run_id,) = run_ids(base)
    return run_id


def interrupted(base: Path, run_id: str) -> dict[str, Any]:
    """The detail of the ``interrupted`` line the run's event log ends with."""
    log = events(base, run_id)
    assert log and log[-1]["kind"] == "interrupted", [event["kind"] for event in log]
    detail: dict[str, Any] = log[-1]["detail"]
    return detail


def assert_stopped_with(base: Path, kept: int) -> str:
    """The one run holds ``kept`` rows, is partial, and its log ends ``interrupted`` counting them."""
    run_id = the_run(base)
    store = the_store(base)
    assert store.count(run_id) == kept, (store.count(run_id), kept)
    assert store.manifest(run_id).status == "partial"
    detail = interrupted(base, run_id)
    assert detail["kept"] == kept and detail["status"] == "partial", detail
    return run_id


def assert_first_rollout_log(base: Path, run_id: str) -> None:
    """A run stopped during its first rollout still has its log: ``planned``, ``started``, then
    ``interrupted``, with nothing but progress between."""
    log = kinds(base, run_id)
    assert log[:2] == ["planned", "started"] and log[-1] == "interrupted", log
    assert set(log[2:-1]) <= {"progress"}, log


def no_errored_row(base: Path, run_id: str) -> bool:
    frame = rows(base, run_id)
    return bool(frame["error"].isna().all()) and bool(frame["outcome"].notna().all())


# ---------- SR.1, SR.2, SR.6: the signal ends the sweep as Ctrl-C does ----------


@pytest.mark.parametrize("finished", [0, 5], ids=["first-rollout", "sixth-rollout"])
def test_sr1_sigterm_during_a_rollout_keeps_what_finished_logs_interrupted_and_exits_130(
    tmp_path: Path, finished: int
) -> None:
    """The default batch is 64, so nothing is in a part when the signal comes: the rows are there
    only if the stop writes them. During the first rollout the log is still there."""
    folder(tmp_path)
    code, child = stop(tmp_path, SWEEP, "SIGTERM", HOLD_AT=str(finished + 1))
    assert code == 130, (code, child.report())
    run_id = assert_stopped_with(tmp_path, finished)
    if finished == 0:
        assert_first_rollout_log(tmp_path, run_id)
    assert "Traceback" not in child.stderr, child.report()


@pytest.mark.parametrize("finished", [0, 5], ids=["first-rollout", "sixth-rollout"])
def test_sr2_sighup_ends_a_local_sweep_the_same_way(tmp_path: Path, finished: int) -> None:
    folder(tmp_path)
    code, child = stop(tmp_path, SWEEP, "SIGHUP", HOLD_AT=str(finished + 1))
    assert code == 130, (code, child.report())
    run_id = assert_stopped_with(tmp_path, finished)
    if finished == 0:
        assert_first_rollout_log(tmp_path, run_id)


def test_sr2_sighup_ends_a_modal_sweep_the_same_way(tmp_path: Path) -> None:
    folder(tmp_path, replicates=10, modal=True)
    code, child = stop(tmp_path, [*SWEEP, *MODAL], "SIGHUP", HOLD_AT="13")
    assert code == 130, (code, child.report())
    assert_stopped_with(tmp_path, 12)


def test_sr6_sigterm_ends_a_modal_sweep_with_every_batch_that_arrived(tmp_path: Path) -> None:
    """Batches of four: three had arrived, the fourth was in flight."""
    folder(tmp_path, replicates=10, modal=True)
    code, child = stop(tmp_path, [*SWEEP, *MODAL], "SIGTERM", HOLD_AT="13")
    assert code == 130, (code, child.report())
    run_id = assert_stopped_with(tmp_path, 12)
    assert no_errored_row(tmp_path, run_id)
    assert "Traceback" not in child.stderr, child.report()


# ---------- SR.3: exactly the finished rows, whatever the batch held ----------

#: Under the default batch of 64: every count a pending batch can hold, and one past a full batch.
EVERY_K = [*range(1, 64), 65]


@pytest.mark.parametrize(
    ("signame", "k"),
    [(name, k) for name in SIGNALS for k in EVERY_K],
    ids=lambda value: str(value),
)
def test_sr3_a_sweep_stopped_after_k_rollouts_holds_exactly_k_rows(tmp_path: Path, signame: str, k: int) -> None:
    folder(tmp_path, replicates=35)
    code, child = stop(tmp_path, [*SWEEP, "--json"], signame, HOLD_AT=str(k + 1))
    assert code == 130, (code, child.report())
    run_id = the_run(tmp_path)
    assert the_store(tmp_path).count(run_id) == k
    assert len(rows(tmp_path, run_id)) == k
    assert interrupted(tmp_path, run_id)["kept"] == k
    assert child.document()["rows"] == k, child.report()


@pytest.mark.parametrize("how", ["sleep", "swallow", "wrap", "spawn"])
@pytest.mark.parametrize("signame", list(SIGNALS))
def test_a_signal_taken_in_the_instant_before_the_rollout_blocks_still_stops_the_sweep(
    tmp_path: Path, signame: str, how: str
) -> None:
    """Python runs a signal's handler only at certain points between instructions. A signal that
    arrives after the last of them and before a blocking call begins is not acted on until that
    call returns, so a target that marks itself and then holds in one long call can be signalled
    and never stop. The fourth rollout takes the signal at exactly that point, then holds as every
    holding target here does: the sweep stops as for a signal that came a moment later."""
    folder(tmp_path)
    child = Child(tmp_path, [*SWEEP, "--json"], HOLD_AT="4", HOLD_HOW=how, TAKE=signame)
    try:
        code = child.finish()
    finally:
        reap(tmp_path)
    assert code == 130, (code, child.report())
    assert_stopped_with(tmp_path, 3)
    document = child.document()
    assert (document["rows"], document["signal"]) == (3, signame), child.report()


# ---------- SR.4, SR.5, SR.52, SR.53: a rollout in a process of its own ----------


@needs_fork
@pytest.mark.parametrize("signame", list(SIGNALS))
def test_sr4_a_stopped_sweep_leaves_no_process_and_no_row_for_the_rollout_in_flight(
    tmp_path: Path, signame: str
) -> None:
    """The rollout in flight had started a process of its own. After the sweep's exit neither the
    rollout's process nor that one is running, and the store holds the three finished rows only."""
    folder(tmp_path)
    child = Child(tmp_path, [*SWEEP, *TIMEOUT], HOLD_AT="4", HOLD_HOW="spawn")
    try:
        child.held()
        child.send(signame)
        code = child.finish()
        assert code == 130, (code, child.report())
        assert not child.alive_after(), "a process the sweep forked outlived it"
        (rollout_pid,) = pids(tmp_path)
        (started_by_rollout,) = pids(tmp_path, "spawned.txt")
        assert gone(rollout_pid) and gone(started_by_rollout), (rollout_pid, started_by_rollout)
    finally:
        reap(tmp_path)
    run_id = assert_stopped_with(tmp_path, 3)
    assert no_errored_row(tmp_path, run_id)


@needs_fork
@pytest.mark.parametrize("capture", [False, True], ids=["plain", "capture"])
def test_sr5_a_rollout_past_its_timeout_is_still_ended_and_stored_as_timed_out(tmp_path: Path, capture: bool) -> None:
    """One rollout of two holds past a one-second timeout. It is a timed-out row, with the span it
    had ended when the run captures, and the sweep goes on. The rollout's process starts with
    SIGTERM and SIGHUP at their defaults (with capture, SIGTERM is the handler that sends the trace)."""
    folder(tmp_path, replicates=1, tables=CAPTURE_TABLE if capture else "")
    code, child = run(tmp_path, [*SWEEP, "--episode-timeout", "1"], HOLD_AT="1", RECORD="1", SPAN="1")
    assert code == 0, (code, child.report())
    run_id = the_run(tmp_path)
    store = the_store(tmp_path)
    assert store.manifest(run_id).status == "complete"
    tally = store.tally(run_id)
    assert (tally.rows, tally.timed_out, tally.with_outcome) == (2, 1, 1), tally
    _, sigterm, sighup = (tmp_path / "handlers.txt").read_text(encoding="utf-8").split()
    assert sighup == "default" and sigterm == ("handler" if capture else "default"), (sigterm, sighup)
    assert gone(pids(tmp_path)[0])
    if capture:
        frame = rows(tmp_path, run_id)
        (timed_out,) = [meta for meta, outcome in zip(frame["meta"], frame["outcome"], strict=True) if outcome is None]
        assert "before-the-hold" in json.dumps(timed_out, default=str), timed_out


@needs_fork
@pytest.mark.parametrize(("how", "code_in_error"), [("OSEXIT_AT", "7"), ("KILL_AT", "-9")], ids=["os-exit", "sigkill"])
def test_sr52_a_rollouts_process_that_dies_without_reporting_is_one_errored_row(
    tmp_path: Path, how: str, code_in_error: str
) -> None:
    folder(tmp_path)
    code, child = run(tmp_path, [*SWEEP, *TIMEOUT], **{how: "3:7" if how == "OSEXIT_AT" else "3"})
    assert code == 0, (code, child.report())
    run_id = the_run(tmp_path)
    store = the_store(tmp_path)
    assert store.manifest(run_id).status == "complete"
    tally = store.tally(run_id)
    assert (tally.rows, tally.no_outcome, tally.timed_out) == (8, 1, 0), tally
    (error,) = [text for text in rows(tmp_path, run_id)["error"] if text is not None]
    assert "exited" in error and code_in_error in error, error


@needs_fork
def test_sr53_a_signal_sent_to_the_group_does_not_reach_the_rollout(tmp_path: Path) -> None:
    """A terminal's Ctrl-C goes to every process of the foreground group. The rollout, which
    records any SIGINT it receives, records none: the sweep ends it."""
    folder(tmp_path)
    child = Child(tmp_path, [*SWEEP, *TIMEOUT], HOLD_AT="3", RECORD="1")
    try:
        child.held()
        child.send_group("SIGINT")
        code = child.finish()
    finally:
        reap(tmp_path)
    assert code == 130, (code, child.report())
    assert not (tmp_path / "received.txt").exists(), (tmp_path / "received.txt").read_text(encoding="utf-8")
    assert_stopped_with(tmp_path, 2)


@needs_fork
def test_sr53_a_timeout_ends_what_the_rollout_started(tmp_path: Path) -> None:
    folder(tmp_path, replicates=1)
    try:
        code, child = run(tmp_path, [*SWEEP, "--episode-timeout", "1"], HOLD_AT="1", HOLD_HOW="spawn")
        assert code == 0, (code, child.report())
        (started_by_rollout,) = pids(tmp_path, "spawned.txt")
        assert gone(started_by_rollout), started_by_rollout
    finally:
        reap(tmp_path)


# ---------- SR.9, SR.10, SR.55: the write ----------


@pytest.mark.parametrize(
    ("first", "second"),
    [("SIGINT", "SIGINT"), ("SIGTERM", "SIGTERM"), ("SIGINT", "SIGTERM"), ("SIGTERM", "SIGHUP")],
    ids=lambda value: str(value),
)
def test_sr9_a_second_signal_while_the_stop_writes_its_part_loses_nothing(
    tmp_path: Path, first: str, second: str
) -> None:
    """The sixth rollout is interrupted by ``first``; ``second`` arrives as the stop begins to write
    the five finished rows. The part is whole, the log ends ``interrupted``, the exit is 130, and
    the process ends by itself."""
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, [*SWEEP, "--json"], SIGNAL_AT=f"6:{first}", SIGNAL_THEN="600",
                      APPEND=f"stop:signal-before:{second}")
    assert fired(tmp_path) == ["append signal-before"], child.report()
    assert code == 130, (code, child.report())
    assert_stopped_with(tmp_path, 5)
    assert child.document()["rows"] == 5


@pytest.mark.parametrize("signame", list(SIGNALS))
def test_sr10_a_signal_between_a_part_landing_and_the_batch_being_cleared_stores_each_row_once(
    tmp_path: Path, signame: str
) -> None:
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, [*SWEEP, "--batch-size", "4"], APPEND=f"1:signal-after:{signame}")
    assert fired(tmp_path) == ["append signal-after"], child.report()
    assert code == 130, (code, child.report())
    run_id = assert_stopped_with(tmp_path, 4)
    frame = rows(tmp_path, run_id)
    assert not frame.duplicated(["config_hash", "replicate_index"]).any()
    assert child.error_lines() == [], child.report()


@pytest.mark.parametrize(("what", "kept"), [("known", 0), ("known-after", 4)])
def test_sr55_a_write_that_raises_is_not_tried_again(tmp_path: Path, what: str, kept: int) -> None:
    """The first batch's write raises, before or after its part is in place. One write was tried,
    the error on stderr is that write's, and no row is refused as already stored."""
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, [*SWEEP, "--batch-size", "4"], APPEND=f"1:{what}")
    assert code == 3, (code, child.report())
    assert appends(tmp_path) == [(1, 4)], appends(tmp_path)
    (error,) = child.error_lines()
    assert "the disk the store is on is full" in error, error
    assert the_store(tmp_path).count(the_run(tmp_path)) == kept


# ---------- SR.11, SR.12: the conversation in flight is never stored ----------


@pytest.mark.parametrize("signame", list(SIGNALS))
def test_sr11_a_rollout_that_swallows_the_interrupt_does_not_keep_the_sweep_running(
    tmp_path: Path, signame: str
) -> None:
    folder(tmp_path)
    code, child = stop(tmp_path, SWEEP, signame, HOLD_AT="4", HOLD_HOW="swallow")
    assert code == 130, (code, child.report())
    run_id = assert_stopped_with(tmp_path, 3)
    assert no_errored_row(tmp_path, run_id)
    calls = len((tmp_path / "count.txt").read_text(encoding="utf-8").split())
    assert calls == 4, f"{calls} rollouts were called; the sweep went on after the fourth"


@pytest.mark.parametrize("signame", list(SIGNALS))
def test_sr12_a_rollout_that_turns_the_interrupt_into_an_error_leaves_no_errored_row(
    tmp_path: Path, signame: str
) -> None:
    folder(tmp_path)
    code, child = stop(tmp_path, SWEEP, signame, HOLD_AT="4", HOLD_HOW="wrap")
    assert code == 130, (code, child.report())
    run_id = assert_stopped_with(tmp_path, 3)
    assert no_errored_row(tmp_path, run_id)


# ---------- SR.13: stopped and resumed equals run once ----------


def compared(base: Path, run_id: str) -> list[tuple[Any, ...]]:
    frame = rows(base, run_id)
    table = [
        (h, int(i), int(seed), json.dumps(config, sort_keys=True, default=str), outcome, float(t))
        for h, i, seed, config, outcome, t in zip(*(frame[name] for name in COMPARED), strict=True)
    ]
    return sorted(table)


RESUME = ("--store", "store", "sweep", "prove.toml", "--resume", "--target", "held:rollout", "--yes")
#: Twelve rollouts in batches of four; the rollout in flight when the signal comes.
POINTS = {"first-rollout": 1, "mid-batch": 7, "batch-edge": 5, "last-rollout": 12}


def stopped_resumed_and_once(
    tmp_path: Path, at: int, more: tuple[str, ...], started_with: tuple[str, ...] = (), signame: str = "SIGTERM"
) -> None:
    stopped, once = tmp_path / "stopped", tmp_path / "once"
    folder(stopped, replicates=6)
    code, child = stop(stopped, [*SWEEP, "--batch-size", "4", *more, *started_with], signame, HOLD_AT=str(at))
    assert code == 130, (code, child.report())
    run_id = the_run(stopped)
    salt = the_store(stopped).manifest(run_id).run_salt
    code, again = run(stopped, [*RESUME, "--batch-size", "4", *more])
    assert code == 0, (code, again.report())
    assert the_store(stopped).manifest(run_id).status == "complete"
    folder(once, replicates=6)
    code, whole = run(once, [*SWEEP, "--batch-size", "4", *more, *started_with, "--salt", salt])
    assert code == 0, (code, whole.report())
    resumed, uninterrupted = compared(stopped, run_id), compared(once, the_run(once))
    assert len(uninterrupted) == len({(row[0], row[1]) for row in uninterrupted})
    assert resumed == uninterrupted
    log = kinds(stopped, run_id)
    assert log[-1] == "finished" and log.index("interrupted") + 1 == log.index("resumed"), log


@pytest.mark.parametrize("point", list(POINTS))
@pytest.mark.parametrize("path", ["serial", pytest.param("timeout", marks=needs_fork)])
def test_sr13_a_sweep_stopped_and_resumed_holds_the_rows_of_the_sweep_run_once(
    tmp_path: Path, path: str, point: str
) -> None:
    stopped_resumed_and_once(tmp_path, POINTS[point], TIMEOUT if path == "timeout" else ())


def test_sr13_a_resume_runs_the_replicates_the_sweep_was_started_with(tmp_path: Path) -> None:
    """Started with ``--replicates 9`` over a file that says 6, stopped with Ctrl-C, and resumed
    with a plain ``sweep --resume``: the eighteen rows of the sweep run once with ``--replicates 9``.
    Ctrl-C, so that this case holds the replicates alone; the cases above hold the other signals."""
    stopped_resumed_and_once(tmp_path, 7, (), ("--replicates", "9"), "SIGINT")
    (run_id,) = run_ids(tmp_path / "stopped")
    assert the_store(tmp_path / "stopped").count(run_id) == 18


# ---------- SR.14: before the run is written ----------

IMPORT_HOLDS = '_note("marker.txt", str(os.getpid()))\ntime.sleep(600)\n'


@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
@pytest.mark.parametrize("phase", ["dry-run-import", "try-call", pytest.param("capture-probe", marks=needs_fork)])
def test_sr14_a_signal_before_the_run_is_written_exits_130_and_ends_the_child(
    tmp_path: Path, phase: str, signame: str
) -> None:
    """While a dry run imports the target, while ``--try`` makes its one call, and while the
    capture probe installs: exit 130, the bare document, nothing written, and the process Prove had
    started is not running afterwards."""
    marker = "marker.txt"
    env: dict[str, str] = {}
    if phase == "dry-run-import":
        folder(tmp_path, at_import=IMPORT_HOLDS)
        argv = [*SWEEP, "--dry-run", "--json"]
    elif phase == "try-call":
        folder(tmp_path)
        argv = [*SWEEP, "--try", "--json"]
        env["HOLD_AT"] = "1"
    else:
        folder(tmp_path, instrumentor=True)
        argv = [*SWEEP, *TIMEOUT, "--json"]
        marker, env["PROBE"] = "probe.txt", "hold"
    child = Child(tmp_path, argv, **env)
    try:
        child.held(tmp_path / marker)
        child.send(signame)
        code = child.finish()
        assert code == 130, (code, child.report())
        (started,) = pids(tmp_path, marker)
        assert gone(started), started
        assert not child.alive_after()
    finally:
        reap(tmp_path)
    doc = child.document()
    assert doc["verdict"] == "stopped" and "run_id" not in doc and "rows" not in doc, doc
    assert run_ids(tmp_path) == []


# ---------- SR.15, SR.16: what is left alone ----------


@pytest.mark.parametrize("backend", ["local", "modal"])
@pytest.mark.parametrize("signame", ["SIGHUP", "SIGINT"])
def test_sr15_a_sweep_started_with_the_signal_ignored_is_not_stopped_by_it(
    tmp_path: Path, backend: str, signame: str
) -> None:
    folder(tmp_path, modal=backend == "modal")
    child = Child(tmp_path, [*SWEEP, *(MODAL if backend == "modal" else ())], ignore=[signame],
                  HOLD_AT="3", HOLD_HOW="release")
    try:
        child.held()
        child.send(signame)
        time.sleep(0.5)
        assert child.proc.poll() is None, (child.proc.returncode, child.report())
        (tmp_path / "release").write_text("", encoding="utf-8")
        code = child.finish()
    finally:
        reap(tmp_path)
    assert code == 0, (code, child.report())
    store = the_store(tmp_path)
    assert store.manifest(the_run(tmp_path)).status == "complete" and store.count(the_run(tmp_path)) == 8


def test_sr16_the_core_started_off_the_main_thread_runs_to_its_end_and_installs_no_handler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from poisson_prove import core

    folder(tmp_path)
    monkeypatch.chdir(tmp_path)
    before = {name: signal.getsignal(sig) for name, sig in SIGNALS.items()}
    during: dict[str, Any] = {}
    done: dict[str, Any] = {}

    def watch(event: Any) -> None:
        if not during:
            during.update({name: signal.getsignal(sig) for name, sig in SIGNALS.items()})

    def sweep() -> None:
        try:
            store = core.open_store(tmp_path / "store")
            spec = core.read_spec(tmp_path / "prove.toml")
            planned = core.plan(spec, store=store, overrides={"target": "held:rollout", "max_mde": 1})
            done["result"] = core.start(planned, on_event=watch)
        except BaseException as exc:  # noqa: BLE001 - reported by the assertion below
            done["raised"] = exc

    thread = threading.Thread(target=sweep)
    thread.start()
    thread.join(120)
    assert not thread.is_alive()
    assert "raised" not in done, done
    assert done["result"].verdict == "done", done["result"]
    after = {name: signal.getsignal(sig) for name, sig in SIGNALS.items()}
    assert during == before and after == before, (before, during, after)


# ---------- SR.17: no seventh code ----------

#: Where the signal finds the sweep: the argv after ``SWEEP``'s own words, the environment, the
#: file that says the target (or the probe) holds, and what the folder needs.
PHASES: dict[str, dict[str, Any]] = {
    "dry-run-import": {"argv": ("--dry-run",), "at_import": IMPORT_HOLDS},
    "try-call": {"argv": ("--try",), "env": {"HOLD_AT": "1"}},
    "first-rollout": {"env": {"HOLD_AT": "1"}},
    "a-later-rollout": {"env": {"HOLD_AT": "4"}},
    "timeout-path": {"argv": TIMEOUT, "env": {"HOLD_AT": "4"}, "fork": True},
    "capture-probe": {"argv": TIMEOUT, "env": {"PROBE": "hold"}, "instrumentor": True, "marker": "probe.txt",
                      "fork": True},
    "modal": {"argv": MODAL, "env": {"HOLD_AT": "6"}, "modal": True},
}


@pytest.mark.parametrize("signame", list(SIGNALS))
@pytest.mark.parametrize("phase", list(PHASES))
def test_sr17_no_ending_under_a_stop_signal_leaves_a_code_outside_the_six(
    tmp_path: Path, phase: str, signame: str
) -> None:
    case = PHASES[phase]
    if case.get("fork") and not FORKS:
        pytest.skip("a rollout's process is forked only where fork exists")
    folder(tmp_path, at_import=case.get("at_import", ""), modal=case.get("modal", False),
           instrumentor=case.get("instrumentor", False))
    child = Child(tmp_path, [*SWEEP, *case.get("argv", ())], **case.get("env", {}))
    try:
        child.held(tmp_path / case.get("marker", "marker.txt"))
        child.send(signame)
        code = child.finish()
    finally:
        reap(tmp_path)
    assert code in CODES, (code, child.report())
    assert code == 130, (code, child.report())


# ---------- SR.19, SR.50: a sweep that had finished is not stopped ----------


@pytest.mark.parametrize("signame", list(SIGNALS))
@pytest.mark.parametrize(
    ("point", "as_json"),
    [("marked", True), ("facts", True), ("finished", True), ("printing", True),
     ("marked", False), ("facts", False), ("finished", False)],
    ids=lambda value: {True: "json", False: "text"}.get(value, str(value)),
)
def test_sr19_a_signal_after_the_run_is_marked_complete_changes_nothing(
    tmp_path: Path, point: str, as_json: bool, signame: str
) -> None:
    """As the run is marked complete, as its facts are read, as ``finished`` goes into the log, as
    the result is printed: ``done``, exit 0, the log ends ``finished``."""
    hook = HOOK_AFTER if point != "finished" else ""
    folder(tmp_path, at_import=hook + (HOOK_EVENT if point == "finished" else ""))
    env = {"EVENT": f"finished:{signame}"} if point == "finished" else {"AFTER": f"{point}:{signame}"}
    code, child = run(tmp_path, [*SWEEP, *(["--json"] if as_json else [])], **env)
    assert len(fired(tmp_path)) == 1, (fired(tmp_path), child.report())
    assert code == 0, (code, child.report())
    run_id = the_run(tmp_path)
    assert the_store(tmp_path).manifest(run_id).status == "complete"
    assert kinds(tmp_path, run_id)[-1] == "finished"
    assert "nothing was written" not in child.stdout + child.stderr, child.report()
    if as_json:
        assert child.document()["verdict"] == "done"
    else:
        assert any(line.startswith("done  ") for line in child.stdout.splitlines()), child.report()


@pytest.mark.parametrize("signame", list(SIGNALS))
@pytest.mark.parametrize("when", ["signal-before", "signal-after"])
def test_sr50_a_signal_while_the_last_part_is_written_ends_the_sweep_done(
    tmp_path: Path, when: str, signame: str
) -> None:
    """Eight rollouts in batches of four; the signal comes as the second part, which holds the
    last rollout, is written. Never ``partial`` with every row stored."""
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, [*SWEEP, "--batch-size", "4", "--json"], APPEND=f"last:{when}:{signame}", TOTAL="8")
    assert fired(tmp_path) == [f"append {when}"], child.report()
    assert code == 0, (code, child.report())
    run_id = the_run(tmp_path)
    store = the_store(tmp_path)
    assert store.manifest(run_id).status == "complete" and store.count(run_id) == 8
    assert kinds(tmp_path, run_id)[-1] == "finished"
    doc = child.document()
    assert (doc["verdict"], doc["status"], doc["rows"]) == ("done", "complete", 8), doc


# ---------- SR.51: a signal while a child is being started ----------


def assert_stopped_by(child: Child, code: int, signame: str) -> dict[str, Any]:
    assert code == 130, (code, child.report())
    doc = child.document()
    assert doc["verdict"] == "stopped" and doc.get("signal") == signame, doc
    assert "Exception ignored" not in child.stderr and "Traceback" not in child.stderr, child.report()
    return doc


@needs_fork
@pytest.mark.parametrize("signame", list(SIGNALS))
@pytest.mark.parametrize("where", ["inside", "after"])
def test_sr51_a_signal_while_a_rollouts_process_starts_is_neither_dropped_nor_orphans_it(
    tmp_path: Path, where: str, signame: str
) -> None:
    """Sent from inside the fork, and once the child exists and before the start returns. Every
    rollout would hold for ten minutes: a sweep that dropped the signal is still running."""
    folder(tmp_path, at_import=HOOK_FORK)
    try:
        code, child = run(tmp_path, [*SWEEP, *TIMEOUT, "--json"], STARTING=f"{where}:{signame}", HOLD_AT="1")
        assert fired(tmp_path) == [f"starting {where}"], child.report()
        assert_stopped_by(child, code, signame)
        assert not child.alive_after(), "the rollout's process outlived the sweep"
    finally:
        reap(tmp_path)
    store = the_store(tmp_path)
    assert store.manifest(the_run(tmp_path)).status == "partial" and store.count(the_run(tmp_path)) == 0


@needs_fork
@pytest.mark.parametrize("signame", list(SIGNALS))
def test_sr51_a_signal_while_the_capture_probe_starts_stops_the_sweep_before_a_run_exists(
    tmp_path: Path, signame: str
) -> None:
    folder(tmp_path, at_import=HOOK_FORK, instrumentor=True)
    try:
        code, child = run(tmp_path, [*SWEEP, *TIMEOUT, "--json"], STARTING=f"inside:{signame}", PROBE="hold")
        assert fired(tmp_path) == ["starting inside"], child.report()
        doc = assert_stopped_by(child, code, signame)
        assert not child.alive_after(), "the capture probe outlived the sweep"
    finally:
        reap(tmp_path)
    assert "run_id" not in doc and run_ids(tmp_path) == []


@pytest.mark.parametrize("signame", list(SIGNALS))
@pytest.mark.parametrize("verb", ["dry-run", "try"])
def test_sr51_a_signal_while_a_checked_import_or_a_trial_call_starts_ends_that_child(
    tmp_path: Path, verb: str, signame: str
) -> None:
    """The signal comes once the child process exists and before its start returns."""
    folder(tmp_path, at_import=IMPORT_HOLDS if verb == "dry-run" else "")
    hooks = tmp_path / "hooks.py"
    hooks.write_text(HOOKS_POPEN, encoding="utf-8")
    try:
        code, child = run(tmp_path, [*SWEEP, f"--{verb}", "--json"], hooks=hooks, STARTING=f"popen:{signame}",
                          HOLD_AT="1")
        assert fired(tmp_path) == ["starting popen"], child.report()
        doc = assert_stopped_by(child, code, signame)
        (started,) = pids(tmp_path, "started.txt")
        assert gone(started), started
    finally:
        reap(tmp_path)
    assert "run_id" not in doc and run_ids(tmp_path) == []


@pytest.mark.parametrize("signame", list(SIGNALS))
@pytest.mark.parametrize("verb", ["dry-run", "try"])
def test_a_signal_taken_as_a_childs_wait_takes_its_lock_still_ends_the_child_and_the_command(
    tmp_path: Path, verb: str, signame: str
) -> None:
    """While the checked import or the trial call holds, the signal is taken in the instant after
    the wait on that child takes the ``Popen``'s own lock and before that lock can be released,
    so the lock stays held. Ending the child must not wait on it: exit 130, the stop document,
    the child not running, and no run written."""
    folder(tmp_path, at_import=IMPORT_HOLDS if verb == "dry-run" else "")
    hooks = tmp_path / "hooks.py"
    hooks.write_text(HOOKS_WAIT_LOCK, encoding="utf-8")
    try:
        code, child = run(tmp_path, [*SWEEP, f"--{verb}", "--json"], hooks=hooks, TAKEN=signame, HOLD_AT="1")
        assert fired(tmp_path) == ["lock taken"], child.report()
        doc = assert_stopped_by(child, code, signame)
        (started,) = pids(tmp_path, "marker.txt")
        assert gone(started), started
    finally:
        reap(tmp_path)
    assert "run_id" not in doc and run_ids(tmp_path) == []


# ---------- SR.54: the capture probe ----------

SHORT_PROBE = "import poisson_prove.executor as _executor\n_executor._PROBE_TIMEOUT_S = 1.0\n"


@needs_fork
@pytest.mark.parametrize("probe", ["deaf", "silent"])
def test_sr54_a_capture_probe_that_ignores_sigterm_is_ended_and_nothing_raises(tmp_path: Path, probe: str) -> None:
    """The probe's process ignores SIGTERM: it reports and then stays, or never reports (the wait
    for it is shortened to a second). It is ended, the sweep runs to its end, and a probe that
    reported nothing is recorded as capture not active."""
    folder(tmp_path, replicates=1, at_import=SHORT_PROBE, instrumentor=True)
    try:
        code, child = run(tmp_path, [*SWEEP, *TIMEOUT], timeout=40, PROBE=probe)
        assert code == 0, (code, child.report())
        assert "Traceback" not in child.stderr and child.error_lines() == [], child.report()
        assert gone(pids(tmp_path, "probe.txt")[0])
    finally:
        reap(tmp_path)
    run_id = the_run(tmp_path)
    store = the_store(tmp_path)
    assert store.manifest(run_id).status == "complete" and store.count(run_id) == 2
    if probe == "silent":
        recorded = store.manifest(run_id).environment["capture"]
        assert recorded["active"] is False and isinstance(recorded["reason"], str), recorded


# ---------- on a cloud account ----------

NOTE_SECOND = ("note: stopping the cluster; press Ctrl-C again to leave it, and the nodes will stop "
               "themselves within 5 min")
#: The stop document's keys before a run is written, a signal having caused it.
CLOUD_BARE = {"schema", "verdict", "sentence", "stopped_by", "signal", "next"}


# ---------- the cloud backend's fakes ----------


@pytest.fixture(scope="module")
def pool() -> Any:
    shared = Pool(2)
    yield shared
    shared.stop()


@pytest.fixture
def fresh_pool() -> Any:
    own = Pool(2)
    yield own
    own.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


@pytest.fixture
def held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fresh_pool: Pool) -> Iterator[CloudWorld]:
    """A world whose job holds its second batch until signalled, on workers of its own."""
    with world(tmp_path, monkeypatch, fresh_pool) as made:
        yield made


def spawn(w: CloudWorld, *args: str, ignore: Sequence[str] = (), target: str = "bu_targets.cloud:hold",
          path: Path | None = None) -> subprocess.Popen[bytes]:
    """``sweep`` on the fakes as a process and session of its own, started with the three stop
    signals at their defaults but for the ones ``ignore`` names."""
    ignored = [SIGNALS[name] for name in ignore]

    def dispositions() -> None:
        for sig in SIGNALS.values():
            signal.signal(sig, signal.SIG_IGN if sig in ignored else signal.SIG_DFL)

    command = ["sweep", w.spec.name, "--target", target, "--backend", "cloud", "--max-mde", "1", "--yes", *args]
    return subprocess.Popen(
        [sys.executable, str(PROVE), str(w.config()), *w.argv(*command)], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=w.root,
        env=dict(os.environ) if path is None else {**os.environ, "PYTHONPATH": str(path)},
        start_new_session=True, preexec_fn=dispositions,
    )


def finish(proc: subprocess.Popen[bytes], within: float = 120) -> tuple[int, str, str]:
    try:
        out, err = proc.communicate(timeout=within)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
        pytest.fail(f"the sweep did not end within {within} s: stdout {out[-300:]!r} stderr {err[-800:]!r}")
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def start_held(w: CloudWorld, *args: str, ignore: Sequence[str] = (), **over: Any) -> subprocess.Popen[bytes]:
    """A sweep whose job holds in its second batch; returns once it holds."""
    marker = w.root / "held.marker"
    w.write_spec(table=cloud_table(**over), cells=("fast", "hold"), replicates=2, axes={"marker": [str(marker)]})
    proc = spawn(w, *args, ignore=ignore)
    wait_for(lambda: marker.exists() or proc.poll() is not None, 120, "the job to hold")
    assert proc.poll() is None, proc.communicate(timeout=10)
    return proc


def stops(w: CloudWorld) -> int:
    return w.timeline().count("cluster stop")


def run_folders(w: CloudWorld) -> list[str]:
    if not w.store.exists():
        return []
    return [p.name for p in w.store.iterdir() if p.is_dir() and not p.name.startswith(".")]


def the_partial_run(w: CloudWorld) -> str:
    """The one run, partial, its event log ending ``interrupted``."""
    (run,) = run_folders(w)
    assert w.manifest(run)["status"] == "partial", w.manifest(run)["status"]
    events = w.events(run)
    assert events and events[-1]["kind"] == "interrupted", events[-1:]
    return run


def ended_clean(w: CloudWorld) -> list[str]:
    problems = []
    if w.listed_nodes():
        problems.append(f"nodes still listed: {w.listed_nodes()}")
    if w.alive_heads():
        problems.append(f"a coordinator is alive: {w.alive_heads()}")
    record = w.record()
    if record is not None and record.get("state") != "stopped":
        problems.append(f"the record reads {record.get('state')!r}")
    return problems


def document(out: str) -> dict[str, Any]:
    assert out.strip(), "stdout is empty"
    doc = json.loads(out)
    assert isinstance(doc, dict), doc
    return doc


# ---------- SR.7: while the plan is made ----------


#: A rollout that starts a process of its own, says so, and holds: the first job's rehearsal.
REHEARSED = '''\
import os
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def rollout(cfg, seed):
    child = subprocess.Popen(["sleep", "600"])
    with open(os.path.join(HERE, "rehearsal-started.txt.part"), "w") as fh:
        fh.write(f"{os.getpid()} {child.pid}")
    os.replace(os.path.join(HERE, "rehearsal-started.txt.part"), os.path.join(HERE, "rehearsal-started.txt"))
    time.sleep(600)
'''


def hold_the_plan(w: CloudWorld, where: str) -> tuple[subprocess.Popen[bytes], Any]:
    """A cloud sweep held while its plan is made: at the sign-in call of the cloud's own tool, which
    does not answer, or in the rehearsal of the first job, whose rollout holds. Returns the process
    and a function that says whether the process Prove started there is still running."""
    marker = w.root / "held.marker"
    if where == "tool-call":
        w.aws_state(hangs=["sts"])
        w.write_spec(table=cloud_table())
        proc = spawn(w, "--json", target="bu_targets.cloud:quick")
        wait_for(lambda: bool(w.aws_calls()) or proc.poll() is not None, 120, "the tool's call")
        assert proc.poll() is None, proc.communicate(timeout=10)
        pid = w.aws_calls()[0]["pid"]
        return proc, lambda: alive(pid)
    # The first cell holds, so the first job, which the plan rehearses on this machine, holds.
    w.write_spec(table=cloud_table(), cells=("hold", "fast"), replicates=2, axes={"marker": [str(marker)]})
    proc = spawn(w, "--json")
    wait_for(lambda: marker.exists() or proc.poll() is not None, 120, "the rehearsal to hold")
    assert proc.poll() is None, proc.communicate(timeout=10)
    return proc, None


@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
@pytest.mark.parametrize("where", ["tool-call", "rehearsal"])
def test_sr7_a_cloud_sweep_signalled_while_its_plan_is_made_exits_130_with_nothing_written_and_no_node(
    w: CloudWorld, where: str, signame: str
) -> None:
    proc, _ = hold_the_plan(w, where)
    os.kill(proc.pid, SIGNALS[signame])
    code, out, err = finish(proc)
    assert code == 130, (code, out, err[-800:])
    doc = document(out)
    assert set(doc) == CLOUD_BARE, sorted(doc)
    assert (doc["verdict"], doc["stopped_by"], doc["signal"]) == ("stopped", "interrupt", signame), doc
    assert run_folders(w) == [], run_folders(w)
    assert "cluster start" not in w.timeline() and "job" not in w.timeline(), w.timeline()
    assert w.listed_nodes() == [] and w.instances() == [], (w.listed_nodes(), w.instances())
    assert w.ledger() == [], w.ledger()
    assert "Traceback" not in err, err


@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
def test_sr14_a_cloud_sweep_signalled_during_a_cloud_tools_call_ends_that_call(w: CloudWorld, signame: str) -> None:
    proc, running = hold_the_plan(w, "tool-call")
    os.kill(proc.pid, SIGNALS[signame])
    code, out, err = finish(proc)
    assert code == 130, (code, out, err[-800:])
    wait_for(lambda: not running(), 10, "the call that did not answer to be ended")


@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
def test_sr14_a_cloud_sweep_signalled_during_the_rehearsal_leaves_no_rollout_running(
    w: CloudWorld, signame: str
) -> None:
    """The rehearsed rollout started a process of its own. Once the sweep has exited neither the
    rehearsal's process nor that one is running."""
    package = w.root / "pkgs" / "stop_rehearsed"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(REHEARSED, encoding="utf-8")
    w.mp.syspath_prepend(str(package.parent))
    started = package / "rehearsal-started.txt"
    w.write_spec(table=cloud_table(packages=["stop_rehearsed"], rehearsal="compare"))
    proc = spawn(w, "--json", target="stop_rehearsed:rollout", path=package.parent)
    try:
        wait_for(lambda: started.exists() or proc.poll() is not None, 120, "the rehearsal to hold")
        assert proc.poll() is None, proc.communicate(timeout=10)
        rehearsal, its_child = (int(word) for word in started.read_text(encoding="utf-8").split())
        assert rehearsal in descendants(proc.pid), "the rollout that holds is not the sweep's rehearsal"
        os.kill(proc.pid, SIGNALS[signame])
        code, out, err = finish(proc)
        assert code == 130, (code, out, err[-800:])
        wait_for(lambda: not alive(rehearsal), 10, "the rehearsal's process to be ended")
        wait_for(lambda: not alive(its_child), 10, "the process the rehearsed rollout started to be ended")
    finally:
        if started.exists():
            for word in started.read_text(encoding="utf-8").split():
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(int(word), signal.SIGKILL)


def descendants(root: int) -> list[int]:
    """Every process on this machine started, at any remove, by ``root``."""
    listed = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=True).stdout
    rows = [tuple(int(word) for word in line.split()) for line in listed.splitlines() if line.strip()]
    found: set[int] = set()
    grew = True
    while grew:
        grew = False
        for pid, ppid in rows:
            if (ppid == root or ppid in found) and pid not in found:
                found.add(pid)
                grew = True
    return sorted(found)


# ---------- SR.8: three presses while the cluster stops ----------


@pytest.mark.parametrize("signame", ["SIGINT", "SIGTERM"])
def test_sr8_a_second_signal_while_the_cluster_stops_notes_once_and_the_stop_completes(
    held: CloudWorld, signame: str
) -> None:
    held.script_cluster(stop_s=3)
    proc = start_held(held, idle_minutes=5)
    os.kill(proc.pid, SIGNALS[signame])
    wait_for(lambda: stops(held) == 1, 60, "the stop to begin")
    time.sleep(0.3)
    os.kill(proc.pid, SIGNALS[signame])
    code, out, err = finish(proc)
    assert code == 130, err
    assert err.splitlines().count(NOTE_SECOND) == 1, err
    the_partial_run(held)
    assert ended_clean(held) == [], err


@pytest.mark.parametrize("signame", ["SIGINT", "SIGTERM"])
def test_sr8_a_third_signal_leaves_at_once_with_the_cluster_still_stopping(held: CloudWorld, signame: str) -> None:
    held.script_cluster(stop_s=20)
    proc = start_held(held, idle_minutes=5)
    os.kill(proc.pid, SIGNALS[signame])
    wait_for(lambda: stops(held) == 1, 60, "the stop to begin")
    time.sleep(0.3)
    os.kill(proc.pid, SIGNALS[signame])
    time.sleep(0.3)
    t0 = time.time()
    os.kill(proc.pid, SIGNALS[signame])
    proc.wait(timeout=30)
    assert time.time() - t0 < 5, "the third signal did not leave at once"
    assert proc.returncode == 130
    record = held.record()
    assert record is not None and record["state"] == "stopping", record
    the_partial_run(held)


# ---------- SR.58: a signal while a cloud sweep writes a batch, and after its last ----------


def signal_at_append(monkeypatch: pytest.MonkeyPatch, at: int, when: str, times: int = 1) -> list[int]:
    """``Store.append`` wrapped: its call number ``at`` (from 1) sends this process SIGTERM
    ``times`` times, ``before`` or ``after`` the rows are written. Returns the sizes written."""
    from poisson_prove.store import Store

    real, sizes = Store.append, []

    def append(self: Any, run_id: str, records: Any) -> int:
        records = list(records)
        sizes.append(len(records))
        hit = len(sizes) == at
        if hit and when == "before":
            for _ in range(times):
                os.kill(os.getpid(), signal.SIGTERM)
        written = real(self, run_id, records)
        if hit and when == "after":
            for _ in range(times):
                os.kill(os.getpid(), signal.SIGTERM)
        return written

    monkeypatch.setattr(Store, "append", append)
    return sizes


def quick_cloud(w: CloudWorld) -> None:
    """Four rollouts in batches of two, each an outcome at once."""
    w.write_spec(table=cloud_table(batch_size=2), cells=("fast", "also"), replicates=2)


@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("when", ["before", "after"])
def test_sr58_a_signal_while_a_cloud_sweep_writes_a_batch_keeps_that_batch(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch, when: str, times: int
) -> None:
    quick_cloud(w)
    sizes = signal_at_append(monkeypatch, 1, when, times)
    r = w.sweep("--json")
    assert r.code == 130, r
    assert sizes == [2], sizes
    doc = document(r.out)
    assert (doc["stopped_by"], doc["signal"], doc["rows"]) == ("interrupt", "SIGTERM", 2), doc
    the_partial_run(w)
    assert stops(w) == 1 and ended_clean(w) == [], r.err


@pytest.mark.parametrize("when", ["before", "after", "marked"])
def test_sr58_a_signal_after_a_cloud_sweeps_last_batch_arrived_ends_it_done(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    from poisson_prove.store import Store

    quick_cloud(w)
    if when == "marked":
        real = Store.mark_complete

        def mark(self: Any, run_id: str) -> None:
            real(self, run_id)
            os.kill(os.getpid(), signal.SIGTERM)

        monkeypatch.setattr(Store, "mark_complete", mark)
    else:
        signal_at_append(monkeypatch, 2, when)
    r = w.sweep("--json")
    assert r.code == 0, r
    doc = document(r.out)
    assert (doc["verdict"], doc["status"], doc["rows"]) == ("done", "complete", 4), doc
    (run_id,) = run_folders(w)
    assert w.manifest(run_id)["status"] == "complete" and w.events(run_id)[-1]["kind"] == "finished"
    assert stops(w) == 1 and ended_clean(w) == [], r.err


def test_sr58_a_second_signal_after_one_while_a_batch_was_written_is_the_note(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first SIGTERM comes while the first batch is written, and the sweep raises the
    interrupt once the batch is stored: the stop is under way from there. A second SIGTERM
    before the cluster's stop begins is the one note, as it is after a first that interrupted at
    once; the stop then runs to its end."""
    from poisson_prove import executor_cloud

    quick_cloud(w)
    signal_at_append(monkeypatch, 1, "before")
    real = executor_cloud._Presses.stop_begins

    def stop_begins(self: Any) -> None:
        os.kill(os.getpid(), signal.SIGTERM)
        real(self)

    monkeypatch.setattr(executor_cloud._Presses, "stop_begins", stop_begins)
    r = w.sweep("--json")
    assert r.code == 130, r
    notes = [line for line in r.err.splitlines() if line.startswith(NOTE_SECOND.split(", and")[0])]
    assert len(notes) == 1, r.err
    assert "Traceback" not in r.err, r.err
    doc = document(r.out)
    assert (doc["stopped_by"], doc["signal"], doc["rows"]) == ("interrupt", "SIGTERM", 2), doc
    the_partial_run(w)
    assert stops(w) == 1 and ended_clean(w) == [], r.err


# ---------- SR.59: a Python caller of a cloud sweep keeps its own handlers; Python's defaults are Prove's ----------


def test_sr59_a_python_callers_own_handler_stays_during_a_cloud_sweep_and_takes_the_signal(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    from poisson_prove import core

    quick_cloud(w)
    taken: list[int] = []

    def own(signum: int, frame: Any) -> None:
        taken.append(signum)

    was = signal.signal(signal.SIGTERM, own)
    try:
        before = {name: signal.getsignal(sig) for name, sig in SIGNALS.items()}
        signal_at_append(monkeypatch, 1, "after")
        during: list[dict[str, Any]] = []
        planned = core.plan(
            core.read_spec(w.spec), store=core.open_store(w.store),
            overrides={"target": "bu_targets.cloud:quick", "backend": "cloud", "max_mde": 1},
        )
        try:
            result = core.start(
                planned,
                on_event=lambda event: during.append({name: signal.getsignal(sig) for name, sig in SIGNALS.items()}),
            )
        except KeyboardInterrupt:
            pytest.fail("the signal interrupted the sweep: Prove's handler took it, not the caller's")
        after = {name: signal.getsignal(sig) for name, sig in SIGNALS.items()}
    finally:
        signal.signal(signal.SIGTERM, was)
    # The caller's own SIGTERM handler is never replaced; a signal it left at Python's default is
    # Prove's while the sweep runs, and every one is as it was afterwards.
    assert during and all(seen["SIGTERM"] is own for seen in during), (before, during)
    assert after == before and taken == [signal.SIGTERM], (after, taken)
    assert result.verdict == "done", result
    assert ended_clean(w) == []


#: Python's own handlers, as a caller who installed none has them.
PYTHON_DEFAULTS = {"SIGINT": signal.default_int_handler, "SIGTERM": signal.SIG_DFL, "SIGHUP": signal.SIG_DFL}


def _handlers() -> dict[str, Any]:
    return {name: signal.getsignal(sig) for name, sig in SIGNALS.items()}


def _set_handlers(handlers: dict[str, Any]) -> None:
    for name, handler in handlers.items():
        if name in SIGNALS:
            signal.signal(SIGNALS[name], handler)


def _signal_after_append(monkeypatch: pytest.MonkeyPatch, at: int, where: str) -> list[Any]:
    """``Store.append`` wrapped: after its call number ``at`` (from 1) has written, SIGTERM's
    handler is recorded and, if it is no longer Python's default, SIGTERM is sent to this process
    (under the default it would end the test run). ``where`` is ``after`` the write or ``inside``
    it: sent while the rows are being written, as a signal during the write lands."""
    from poisson_prove.store import Store

    real, calls, seen = Store.append, [], []

    def append(self: Any, run_id: str, records: Any) -> int:
        calls.append(1)
        hit = len(calls) == at
        if hit:
            seen.append(signal.getsignal(signal.SIGTERM))
        send = hit and seen[0] not in (signal.SIG_DFL, signal.SIG_IGN, None)
        if send and where == "inside":
            os.kill(os.getpid(), signal.SIGTERM)
        written = real(self, run_id, records)
        if send and where == "after":
            os.kill(os.getpid(), signal.SIGTERM)
        return written

    monkeypatch.setattr(Store, "append", append)
    return seen


@pytest.mark.parametrize("where", ["inside", "after"])
def test_sr59_a_python_caller_with_pythons_default_handlers_has_the_cluster_stopped_by_prove(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """A caller of the Python API who installed no handler: SIGTERM during the run is Prove's to
    answer, as on the command line. The sweep is interrupted with the batch kept, the run left
    partial, and Prove stops the cluster before it raises; Python's handlers are back
    afterwards. (Were Python's default still in place, SIGTERM would end this process with the
    cluster running, so it is sent only once Prove's handler is seen to have taken its place.)"""
    from poisson_prove import core

    quick_cloud(w)
    seen = _signal_after_append(monkeypatch, 1, where)
    was = _handlers()
    _set_handlers(PYTHON_DEFAULTS)
    interrupted: KeyboardInterrupt | None = None
    try:
        planned = core.plan(
            core.read_spec(w.spec), store=core.open_store(w.store),
            overrides={"target": "bu_targets.cloud:quick", "backend": "cloud", "max_mde": 1},
        )
        try:
            core.start(planned)
        except KeyboardInterrupt as exc:
            interrupted = exc
        after = _handlers()
    finally:
        _set_handlers(was)
    assert seen and seen[0] is not signal.SIG_DFL, f"Python's default handler stood during the run: {seen}"
    assert interrupted is not None, "the signal did not interrupt the sweep"
    assert "the cluster was stopped" in str(interrupted), interrupted
    assert after == {name: PYTHON_DEFAULTS[name] for name in SIGNALS}, after
    run = the_partial_run(w)
    assert w.events(run)[-1]["detail"]["kept"] == 2, w.events(run)[-1]
    assert stops(w) == 1 and ended_clean(w) == [], w.timeline()


def test_sr59_a_python_callers_own_handler_stays_and_a_signal_left_at_pythons_default_is_taken(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Per signal: the caller's own SIGTERM handler stays in place while rows are written and
    after the run, while SIGINT, left at Python's default, is Prove's while rows are written and
    Python's again after the run."""
    from poisson_prove import core
    from poisson_prove.store import Store

    quick_cloud(w)

    def own(signum: int, frame: Any) -> None:
        pass

    real, during = Store.append, []

    def append(self: Any, run_id: str, records: Any) -> int:
        during.append(_handlers())
        return real(self, run_id, records)

    monkeypatch.setattr(Store, "append", append)
    was = _handlers()
    _set_handlers({**PYTHON_DEFAULTS, "SIGTERM": own})
    try:
        planned = core.plan(
            core.read_spec(w.spec), store=core.open_store(w.store),
            overrides={"target": "bu_targets.cloud:quick", "backend": "cloud", "max_mde": 1},
        )
        result = core.start(planned)
        after = _handlers()
    finally:
        _set_handlers(was)
    assert during, "no rows were written"
    assert all(seen["SIGTERM"] is own for seen in during), during
    assert all(seen["SIGINT"] is not signal.default_int_handler for seen in during), during
    assert after["SIGTERM"] is own and after["SIGINT"] is signal.default_int_handler, after
    assert result.verdict == "done", result
    assert ended_clean(w) == []


def _signal_while_a_batch_is_awaited(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The cloud job's message pipe wrapped: its first wait for a batch records SIGTERM's handler
    and, if it is no longer Python's default, sends this process SIGTERM (under the default it
    would end the test run)."""
    from poisson_prove import executor_cloud

    real, seen = executor_cloud._Pipe.poll, []

    def poll(self: Any, timeout: float) -> list[Any]:
        if not seen:
            seen.append(signal.getsignal(signal.SIGTERM))
            if seen[0] not in (signal.SIG_DFL, signal.SIG_IGN, None):
                os.kill(os.getpid(), signal.SIGTERM)
        return real(self, timeout)

    monkeypatch.setattr(executor_cloud._Pipe, "poll", poll)
    return seen


def test_sr59_a_python_caller_handling_an_interrupt_when_it_starts_a_cloud_sweep_has_the_cluster_stopped(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller with Python's default handlers starts the sweep inside ``except
    KeyboardInterrupt:`` (a resume after its own Ctrl-C). That interrupt is the caller's, not the
    sweep's: SIGTERM while a batch is awaited interrupts the sweep, and Prove stops the cluster
    before it raises."""
    from poisson_prove import core

    quick_cloud(w)
    seen = _signal_while_a_batch_is_awaited(monkeypatch)
    was = _handlers()
    _set_handlers(PYTHON_DEFAULTS)
    interrupted: KeyboardInterrupt | None = None
    result: Any = None
    try:
        planned = core.plan(
            core.read_spec(w.spec), store=core.open_store(w.store),
            overrides={"target": "bu_targets.cloud:quick", "backend": "cloud", "max_mde": 1},
        )
        try:
            raise KeyboardInterrupt
        except KeyboardInterrupt:
            try:
                result = core.start(planned)
            except KeyboardInterrupt as exc:
                interrupted = exc
        after = _handlers()
    finally:
        _set_handlers(was)
    assert seen and seen[0] is not signal.SIG_DFL, f"Python's default handler stood during the run: {seen}"
    assert interrupted is not None, f"the sweep ran on after SIGTERM: {result}"
    assert "the cluster was stopped" in str(interrupted), interrupted
    assert after == {name: PYTHON_DEFAULTS[name] for name in SIGNALS}, after
    assert stops(w) == 1 and ended_clean(w) == [], w.timeline()


def test_sr59_a_signal_while_prove_takes_the_handlers_leaves_none_of_them_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SIGINT arrives once Prove's first handler is installed and before the rest are: the
    interrupt is raised to the caller with every handler as it was and nothing counting."""
    from poisson_prove import _stop, executor_cloud

    real = signal.signal

    def install(sig: int, handler: Any) -> Any:
        previous = real(sig, handler)
        if isinstance(getattr(handler, "__self__", None), executor_cloud._Presses):
            monkeypatch.setattr(signal, "signal", real)
            signal.raise_signal(signal.SIGINT)
        return previous

    was = _handlers()
    _set_handlers(PYTHON_DEFAULTS)
    entered = False
    try:
        monkeypatch.setattr(signal, "signal", install)
        try:
            with executor_cloud._Presses(None, 5):
                entered = True
        except KeyboardInterrupt:
            pass
        after, counting = _handlers(), _stop._state.active
    finally:
        monkeypatch.setattr(signal, "signal", real)
        _set_handlers(was)
        _stop._state.active = False
    assert not entered, "the signal did not reach the handler being installed"
    assert after == {name: PYTHON_DEFAULTS[name] for name in SIGNALS}, after
    assert counting is False


def test_sr59_a_handler_the_caller_installs_during_a_cloud_sweep_stays_after_it(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller with Python's default handlers installs its own SIGTERM handler while the sweep
    runs (from its first progress event): it is still in place when the sweep returns."""
    from poisson_prove import core

    quick_cloud(w)

    def own(signum: int, frame: Any) -> None:
        pass

    installed: list[Any] = []

    def on_event(event: Any) -> None:
        if event.kind == "progress" and not installed:
            installed.append(signal.getsignal(signal.SIGTERM))
            signal.signal(signal.SIGTERM, own)

    was = _handlers()
    _set_handlers(PYTHON_DEFAULTS)
    try:
        planned = core.plan(
            core.read_spec(w.spec), store=core.open_store(w.store),
            overrides={"target": "bu_targets.cloud:quick", "backend": "cloud", "max_mde": 1},
        )
        result = core.start(planned, on_event=on_event)
        after = _handlers()
    finally:
        _set_handlers(was)
    assert result.verdict == "done", result
    assert installed and installed[0] is not signal.SIG_DFL, f"installed outside the sweep: {installed}"
    assert after["SIGTERM"] is own, after
    assert after["SIGINT"] is signal.default_int_handler and after["SIGHUP"] is signal.SIG_DFL, after
    assert ended_clean(w) == []


def test_sr59_a_python_callers_interrupt_while_the_cluster_stops_leaves_a_finished_run_done(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller's own handler that raises ``KeyboardInterrupt`` does so wherever the signal lands,
    the cluster's stop included. The run had finished: it is done, and a note says the stop was
    left."""
    from poisson_prove import core, executor_cloud

    quick_cloud(w)

    def interrupted_stop(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    planned = core.plan(
        core.read_spec(w.spec), store=core.open_store(w.store),
        overrides={"target": "bu_targets.cloud:quick", "backend": "cloud", "max_mde": 1},
    )
    monkeypatch.setattr(executor_cloud, "_stop_all", interrupted_stop)
    said: list[Any] = []
    try:
        result = core.start(planned, on_event=said.append)
    except KeyboardInterrupt:
        pytest.fail("a finished run ended as an interrupted one")
    assert result.verdict == "done", result
    assert any("left before the cluster's stop was confirmed" in str(event) for event in said), said


# ---------- SR.56: an ignored signal, and the signal's name ----------


@pytest.mark.parametrize("signame", ["SIGHUP", "SIGINT"])
def test_sr56_a_cloud_sweep_started_with_the_signal_ignored_is_not_stopped_by_it(held: CloudWorld, signame: str) -> None:
    """The ignored signal is sent while the job holds: no stop begins. The sweep is then ended with
    SIGTERM, which is the first signal that reached it and the one its document names."""
    proc = start_held(held, "--json", ignore=[signame])
    os.kill(proc.pid, SIGNALS[signame])
    time.sleep(1.5)
    assert proc.poll() is None, proc.communicate(timeout=10)
    assert stops(held) == 0, held.timeline()
    os.kill(proc.pid, signal.SIGTERM)
    code, out, err = finish(proc)
    assert code == 130, (code, out, err[-800:])
    assert NOTE_SECOND not in err, err
    assert document(out)["signal"] == "SIGTERM", out
    assert ended_clean(held) == [], err


@pytest.mark.parametrize("signame", list(SIGNALS))
def test_sr56_a_cloud_sweep_stopped_by_a_signal_names_it_in_its_document(held: CloudWorld, signame: str) -> None:
    proc = start_held(held, "--json")
    os.kill(proc.pid, SIGNALS[signame])
    code, out, err = finish(proc)
    assert code == 130, (code, out, err[-800:])
    doc = document(out)
    assert (doc["verdict"], doc["stopped_by"], doc["signal"]) == ("stopped", "interrupt", signame), doc
    run = the_partial_run(held)
    assert doc["run_id"] == run and doc["status"] == "partial", doc
    assert ended_clean(held) == [], err


def test_sr56_the_signal_named_is_the_first_of_two_kinds(held: CloudWorld) -> None:
    held.script_cluster(stop_s=3)
    proc = start_held(held, "--json", idle_minutes=5)
    os.kill(proc.pid, signal.SIGTERM)
    wait_for(lambda: stops(held) == 1, 60, "the stop to begin")
    time.sleep(0.3)
    os.kill(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 130, (code, out, err[-800:])
    assert document(out)["signal"] == "SIGTERM", out


APP_TARGET = '''\
import os
import signal
import time

from poisson_prove.examples import mock_agent

CALLS = 0
HERE = os.path.dirname(os.path.abspath(__file__))


def rollout(cfg, seed):
    global CALLS
    CALLS += 1
    if str(CALLS) == os.environ.get("STOP_APP_ERR"):
        raise ValueError("this rollout raises")
    at, _, what = os.environ.get("STOP_APP", "").partition(":")
    if at and what == "key" and CALLS == int(at) - 1:
        time.sleep(1.2)
    if at and CALLS == int(at):
        with open(os.path.join(HERE, "stop-app-calls.txt"), "w") as fh:
            fh.write(str(CALLS))
        if what == "key":
            with open(os.path.join(HERE, "stop-app-held"), "w"):
                pass
            deadline = time.time() + 60
            while not os.path.exists(os.path.join(HERE, "release")) and time.time() < deadline:
                time.sleep(0.02)
        else:
            os.kill(os.getpid(), getattr(signal, what))
            time.sleep(1.5)
    return mock_agent.rollout(cfg, seed)
'''

#: The app started with the stop signals at their defaults, but for the ones named first.
APP_START = (
    "import runpy, signal, sys\n"
    "ignored = [n for n in sys.argv[1].split(',') if n]\n"
    "for name in ('SIGTERM', 'SIGHUP'):\n"
    "    signal.signal(getattr(signal, name), signal.SIG_IGN if name in ignored else signal.SIG_DFL)\n"
    "sys.argv = ['poisson-prove']\n"
    "runpy.run_module('poisson_prove', run_name='__main__')\n"
)
REPLICATES = 194


def app_folder(tmp_path: Path) -> tuple[Path, Path, int]:
    """A folder with the example sweep at its target ``APP_TARGET``; the home
    folder; the sweep's rollouts."""
    (tmp_path / "stop_app_target.py").write_text(APP_TARGET, encoding="utf-8")
    folder, home = tmp_path / "sweep", tmp_path / "home2"
    folder.mkdir()
    home.mkdir()
    assert cli("init", "--example", cwd=folder).code == 0
    spec = folder / "prove.toml"
    text = spec.read_text(encoding="utf-8")
    assert text.count("replicates = 194") == 1 and text.count(f'target = "{MOCK}:rollout"') == 1, text
    text = text.replace("replicates = 194", f"replicates = {REPLICATES}")
    spec.write_text(text, encoding="utf-8")
    plan = cli("sweep", "--dry-run", "--max-mde", "1", "--json", cwd=folder)
    total = int(json.loads(plan.out)["plan"]["rollouts"])
    spec.write_text(text.replace(f'target = "{MOCK}:rollout"', 'target = "stop_app_target:rollout"'), encoding="utf-8")
    return folder, home, total


def app(folder: Path, home: Path, tmp_path: Path, steps: tuple[Step, ...], *, ignore: str = "", **env: str) -> Any:
    return run_pty([], home=home, cwd=folder, paths=(tmp_path,), cols=120, rows=40, timeout=60, steps=steps,
                   command=["-c", APP_START, ignore], **env)


def app_run(folder: Path) -> tuple[Any, str, list[dict[str, Any]]]:
    from poisson_prove.store import Store

    store = Store(folder / "prove-runs")
    (run_id,) = store.runs()
    lines = (folder / "prove-runs" / run_id / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return store, run_id, [json.loads(line) for line in lines]


START = (Step(b"s", until="poisson-prove · home"), Step(b"y", until="[y/N]"))


@pytest.mark.parametrize("signame", ["SIGTERM", "SIGHUP"])
def test_sr18_a_signal_during_the_apps_sweep_stops_it_as_the_apps_ctrl_c_does(tmp_path: Path, signame: str) -> None:
    """The signal comes during the fifth conversation. That conversation is stored, with the four
    before it, though no part had been written; the app leaves with ``stopped`` and exit 130. The
    second conversation raised: its row has no outcome and is counted as kept all the same."""
    folder, home, total = app_folder(tmp_path)
    assert total > 6, total
    run = app(folder, home, tmp_path, START, STOP_APP=f"5:{signame}", STOP_APP_ERR="2")
    assert run.code == 130, (run.code, after_app(run.out)[-500:])
    store, run_id, events = app_run(folder)
    assert store.manifest(run_id).status == "partial"
    kept = store.count(run_id)
    assert store.tally(run_id).no_outcome == 1, store.tally(run_id)
    assert 5 <= kept < total, kept
    assert events[-1]["kind"] == "interrupted" and events[-1]["detail"]["kept"] == kept, events[-1]
    left = [line for line in after_app(run.out).splitlines() if line.strip()]
    assert len([line for line in left if line.startswith("stopped  ")]) == 1, left[-4:]


def test_sr18_an_app_started_with_sighup_ignored_is_not_stopped_by_it(tmp_path: Path) -> None:
    folder, home, total = app_folder(tmp_path)
    steps = (*START, Step(b"q", until="(complete)"))
    run = app(folder, home, tmp_path, steps, ignore="SIGHUP", STOP_APP="5:SIGHUP")
    assert (tmp_path / "stop-app-calls.txt").read_text(encoding="utf-8") == "5"
    assert run.code == 0, (run.code, after_app(run.out)[-500:])
    store, run_id, events = app_run(folder)
    assert store.manifest(run_id).status == "complete" and store.count(run_id) == total
    assert events[-1]["kind"] == "finished", events[-1]


def test_sr57_a_signal_during_the_last_rollout_of_the_apps_sweep_leaves_the_run_complete_and_done(
    tmp_path: Path,
) -> None:
    folder, home, total = app_folder(tmp_path)
    steps = (*START, Step(b"q", until="(complete)"))
    run = app(folder, home, tmp_path, steps, STOP_APP=f"{total}:SIGTERM")
    assert_done_beside_a_complete_run(run, folder, total)


def test_sr57_the_apps_ctrl_c_during_the_last_rollout_leaves_the_run_complete_and_done(tmp_path: Path) -> None:
    """The last rollout holds until the test lets it go, five seconds after it began to hold; the
    app is sent Ctrl-C as soon as its progress line shows every rollout but that one."""
    folder, home, total = app_folder(tmp_path)
    held_marker = tmp_path / "stop-app-held"

    def release() -> None:
        deadline = time.time() + 100
        while not held_marker.exists() and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(5)
        (tmp_path / "release").write_text("", encoding="utf-8")

    threading.Thread(target=release, daemon=True).start()
    steps = (*START, Step(b"\x03", until=f"{total - 1:,} of {total:,}"), Step(b"q", until="(complete)"))
    run = app(folder, home, tmp_path, steps, STOP_APP=f"{total}:key")
    assert_done_beside_a_complete_run(run, folder, total)


def assert_done_beside_a_complete_run(run: Any, folder: Path, total: int) -> None:
    store, run_id, events = app_run(folder)
    assert store.manifest(run_id).status == "complete" and store.count(run_id) == total
    assert events[-1]["kind"] == "finished", events[-1]
    assert run.code == 0, (run.code, after_app(run.out)[-500:])
    left = [line for line in after_app(run.out).splitlines() if line.strip()]
    assert not [line for line in left if line.startswith("stopped  ")], left[-4:]
