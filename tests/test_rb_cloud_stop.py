"""The cluster's stop, where the first build of 0.3.0's cloud backend went past its frozen tests.

Pair 2's build added behaviour no test pinned (its yes/no 5, ruled yes: each stands, and each gets
a test here). One test or more per behaviour, on the fakes of ``rb_cloud_support.py``:

- **S1, one signal handler from before the record to after the stop.** Ctrl-C, SIGTERM or SIGHUP
  is an interrupt from the moment the ownership record is written, the coordinator's start
  included; and from the first press on, no later press interrupts the way to the stop: a second
  press that lands while the job is still being cancelled is the stop's one note, and the stop
  completes.
- **S2, the coordinator of a start that failed or was interrupted is stopped.** The cluster
  software starts its coordinator, records it, and only then waits for it; a start that fails or
  is interrupted in that wait leaves the process running (1.8.4 ``_local_head.py:808-834``). It
  is Prove's own, so Prove stops it, and the next sweep is not refused as finding a coordinator
  Prove did not start.
- **S3, what an earlier sweep left is called stopped only when it is.** A leftover whose stop
  cannot be confirmed refuses the new sweep, exit 1, with the line of a stop that could not be
  confirmed and ``next: poisson-prove where``; nothing of the new sweep is recorded or started, the
  record stays as it was, and no ledger line is closed ``lost``. The sweep after, when the stop
  can be confirmed, finishes it.
- **S4, a record ``stopping`` whose process is alive is another sweep**: the second sweep is
  refused as while the first runs, and nothing is called.
- **S5, a coordinator that will not stop** leaves the record ``stopping`` with one note; the next
  cloud sweep stops it.
- **S6, the coordinator's own log is copied beside the record when it stops**, and the record's
  coordinator entry carries its port.
- **S9, an earlier sweep's nodes are stopped before its ledger is read.** With a ledger that has a
  line cut short, or that cannot be opened, ``where`` and the next sweep stop the nodes and the
  coordinator first, then name the ledger and what is wrong with it. Once the file reads again,
  ``where`` closes the line that was left open. A dry run stops nothing.
- **S10, a coordinator started only to stop what was left is recorded even when its start fails**
  or is interrupted, so the next ``where`` or sweep stops it and the nodes.
- **S11, ``stop_cost`` holds while the nodes start.** A start that reaches it, answering or not, ends
  as the job's own spend stop does, the run stored and resumable; with the spend already at the
  stop no node is asked for.
- **S12, a cluster command Prove may end is ended by any exception**, not only a Ctrl-C; the command
  that stops the cluster is ended by neither.
- **S13, a sweep a script starts in the background stops like any other.** A shell without job
  control starts ``poisson-prove sweep --yes &`` with SIGINT ignored, and the launcher of its job
  inherits that. ``stop_cost`` and a ``kill`` still end the job at once, also when they come before
  the cluster software's call has begun.
- **S7, the AWS CLI's calls each run in a session of their own with a 120 s limit**; a sign-in
  call that does not answer reads as not signed in, and a quota call that does not answer as a
  quota not read (one note, the plan goes on).

**What the tests fix that the build left open:**

- The three sentences the build chose (ruled, its yes/no 6) are pinned word for word: the note
  ``the cluster software Prove started on this machine did not stop (process N); the next cloud
  sweep stops it``; the leftover note's ending ``its ledger line was closed when it ended``; and
  nothing else of the stopped verdict.
- The limit of one AWS CLI call is ``_where_checks._CLI_S`` (120 s); the tests shorten it.
- The copied log is ``aws-<account>.head.log`` beside the record.
- **S8, a finding of this pair:** the coordinator's start fails with the software's own text, not
  with a code. 1.8.4 says ``Burla's local service never became ready (see .../head.log).``,
  ``Burla's local service failed to start:`` and ``Burla could not establish its relay tunnel
  through ...`` (``_local_head.py:984-1011``, ``:1104-1122``). The first two are §7.4's "the cluster
  software did not start on this machine; the details are in <log>", the third its "the cluster
  could not open its connection to this machine; ..."; none is an unexpected failure, and the
  software's text stays in the log. A contract test reads the three texts from the installed pin.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rb_cloud_support import (
    ACCOUNT,
    MACHINE,
    PIN,
    PRICE,
    REGION,
    CloudWorld,
    Pool,
    alive,
    cloud_module,
    cloud_table,
    wait_for,
    world,
)
from shell_support import as_read
from test_rb_cloud_life import (
    DONE_ORDER,
    NOTE_SECOND,
    assert_no_forbidden_route,
    count,
    ended_clean,
    finish,
    hold_spec,
    interrupted_run,
    start_held,
    timeline,
)

NOT_STOPPED = re.compile(
    r"^note: the cluster software Prove started on this machine did not stop \(process (?P<pid>\d+)\); "
    r"the next cloud sweep stops it$"
)
LEFT_CLOSED = re.compile(
    r'^note: the cluster from the sweep of "[^"]+" had not stopped; Prove stopped it '
    r"\(up since \d\d:\d\dZ, its ledger line was closed when it ended\)$"
)
UNCONFIRMED = re.compile(
    rf"^error: the nodes may still be running in {REGION}; Prove could not confirm they stopped "
    r"\((?P<listed>\d+) listed after .+\)$"
)
NOT_STARTED = re.compile(r"^error: the cluster software did not start on this machine; the details are in (?P<log>\S+)$")
NO_CONNECTION = ("error: the cluster could not open its connection to this machine; check this machine's "
                 "network and run the sweep again")
#: 1.8.4's own words when its coordinator does not start, as ``ensure_local_head`` raises them.
NEVER_READY = "Burla's local service never became ready (see {log})."
FAILED_TO_START = "Burla's local service failed to start:\nOSError: [Errno 48] address already in use"
NO_RELAY = ("Burla could not establish its relay tunnel through relay.burla.dev:443 using wss.\n"
            "connect to server error: dial tcp: i/o timeout")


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
        assert_no_forbidden_route(made)


@pytest.fixture
def held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fresh_pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, fresh_pool) as made:
        yield made
        assert_no_forbidden_route(made)


def state(w: CloudWorld) -> str | None:
    record = w.record()
    return None if record is None else record.get("state")


def stop_notes(text: str) -> list[str]:
    return [line for line in text.splitlines() if NOT_STOPPED.match(line)]


def head_log(w: CloudWorld) -> Path:
    return w.xdg / "poisson-prove" / "cloud" / f"aws-{ACCOUNT}.head.log"


# ---------- S1: one handler, from the record to the end of the stop ----------


@pytest.mark.parametrize("how", ["sigint", "sigterm", "sighup"])
def test_s1_s2_an_interrupt_while_the_coordinator_starts_stops_it_and_exits_130(held: CloudWorld, how: str) -> None:
    """The record is written, the ledger opened, and the software is waiting for the coordinator it
    just started: an interrupt there ends 130 with that coordinator stopped, the record ``stopped``
    and the ledger's line closed ``cancelled``; no node was asked for."""
    held.script_cluster(head_start_s=60)
    hold_spec(held)
    proc = held.spawn()
    wait_for(lambda: bool(held.alive_heads()) or proc.poll() is not None, 120, "the coordinator to begin")
    assert proc.poll() is None, finish(proc)
    (head,) = held.alive_heads()
    assert state(held) == "starting", held.record()
    time.sleep(0.3)
    if how == "sigint":
        os.killpg(proc.pid, signal.SIGINT)
    else:
        os.kill(proc.pid, signal.SIGTERM if how == "sigterm" else signal.SIGHUP)
    code, out, err = finish(proc)
    assert code == 130, (how, out, err)
    assert "Traceback" not in err, err
    assert not alive(head), "the coordinator the interrupted start began is still running"
    assert ended_clean(held) == [], (how, err)
    assert count(held, "cluster start") == 0 and count(held, "job") == 0, timeline(held)
    assert [e["event"] for e in held.ledger()] == ["open", "close"], held.ledger()
    assert held.ledger()[-1]["ended"] == "cancelled", held.ledger()
    # It was Prove's own: the next sweep starts fresh, and is not refused as finding another's.
    held.script_cluster()
    held.write_spec(table=cloud_table(max_cost=20.0))
    done = held.sweep()
    assert done.code == 0, done
    assert timeline(held)[-len(DONE_ORDER):] == DONE_ORDER, timeline(held)


def wait_for_the_first_part(w: CloudWorld, proc: subprocess.Popen[bytes]) -> None:
    """The job holds in its second batch while the first batch's part may still be written. A
    press during that write waits for the part and prints nothing, so a test that counts notes
    presses only once the part is in place and its temporary file is gone."""

    def written() -> bool:
        episodes = [d / "episodes" for d in w.store.iterdir() if d.is_dir()] if w.store.exists() else []
        parts = [p for d in episodes for p in d.glob("part-*.parquet")]
        writing = [p for d in episodes for p in d.glob("append-*")]
        return bool(parts) and not writing

    wait_for(lambda: written() or proc.poll() is not None, 60, "the first batch's part to be written")
    assert proc.poll() is None, finish(proc)
    time.sleep(0.3)


@pytest.mark.parametrize("second", ["sigint", "sigterm"])
def test_s1_a_second_press_before_the_stop_begins_cannot_interrupt_the_way_to_it(held: CloudWorld, second: str) -> None:
    """The job takes two seconds to come back from its cancel. A second press in that time, after
    the first and before the cluster's stop has begun, is the one note; the stop then runs to its
    end. (Two handlers, one until the stop and one inside it, leave Python's default between
    them: a SIGTERM there ends the process with the nodes up.)"""
    held.script_job(default={"cancel_s": 2.0})
    proc = start_held(held, idle_minutes=5)
    wait_for_the_first_part(held, proc)
    os.killpg(proc.pid, signal.SIGINT)
    time.sleep(0.6)
    assert count(held, "cluster stop") == 0, "the stop began before the second press; the job's cancel was not slow"
    if second == "sigint":
        os.killpg(proc.pid, signal.SIGINT)
    else:
        os.kill(proc.pid, signal.SIGTERM)
    code, out, err = finish(proc)
    assert code == 130, (out, err)
    assert "Traceback" not in err, err
    assert err.splitlines().count(NOTE_SECOND) == 1, err
    assert count(held, "cluster stop") == 1, timeline(held)
    assert ended_clean(held) == [], err
    assert interrupted_run(held) == [], err
    assert held.ledger()[-1]["ended"] == "cancelled", held.ledger()


def test_s1_presses_through_the_whole_stop_leave_only_at_the_third(held: CloudWorld) -> None:
    """The count of presses is one count from the first to the last: with the job's cancel slow and
    the cluster's stop slow, a press in each is the note and then the leave, exit 130 with the
    record ``stopping``. Neither window starts the count again."""
    held.script_job(default={"cancel_s": 2.0})
    held.script_cluster(stop_s=20)
    proc = start_held(held, idle_minutes=5)
    wait_for_the_first_part(held, proc)
    os.killpg(proc.pid, signal.SIGINT)
    time.sleep(0.6)
    os.killpg(proc.pid, signal.SIGINT)
    wait_for(lambda: count(held, "cluster stop") == 1, 60, "the stop to begin")
    time.sleep(0.3)
    t0 = time.time()
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc, within=30)
    assert time.time() - t0 < 5, "the third press did not leave at once"
    assert code == 130, (out, err)
    assert err.splitlines().count(NOTE_SECOND) == 1, err
    assert state(held) == "stopping", held.record()


# ---------- S2: the coordinator of a start that failed ----------


@pytest.mark.parametrize("why", ["never-ready", "no-relay"])
def test_s2_a_coordinator_begun_by_a_start_that_failed_is_stopped(w: CloudWorld, why: str) -> None:
    text = NEVER_READY.format(log=w.state / "clusters" / f"aws-{ACCOUNT}" / "head.log") if why == "never-ready" else NO_RELAY
    w.script_cluster(head_fails_after_start=text)
    w.write_spec(table=cloud_table())
    done = w.sweep()
    assert done.code == 1, done
    assert len(done.errors) == 1, done
    (head,) = w.heads()
    assert not alive(head["pid"]), "the coordinator the failed start began is still running"
    assert count(w, "coordinator stop") == 1, timeline(w)
    assert state(w) == "stopped", w.record()
    assert [e["event"] for e in w.ledger()] == ["open", "close"], w.ledger()
    assert w.runs() == [], w.runs()
    # The next sweep is not refused as finding a coordinator Prove did not start.
    w.script_cluster()
    again = w.sweep()
    assert again.code == 0, again
    assert timeline(w)[-len(DONE_ORDER):] == DONE_ORDER, timeline(w)


def test_s2_s5_a_coordinator_of_a_failed_start_that_will_not_stop_is_not_called_stopped(w: CloudWorld) -> None:
    """Both faults at once: the start fails after the coordinator began, and the coordinator then
    will not stop. The record is not ``stopped``, the one note says so, and the next cloud sweep
    stops it."""
    w.script_cluster(head_fails_after_start=NO_RELAY, head_stop_fails=True)
    w.write_spec(table=cloud_table(max_cost=20.0))
    done = w.sweep()
    assert done.code == 1, done
    (head,) = w.alive_heads()
    (note,) = stop_notes(done.err)
    assert int(NOT_STOPPED.match(note)["pid"]) == head, (note, head)  # type: ignore[index]
    assert state(w) == "stopping", w.record()
    assert [e["event"] for e in w.ledger()] == ["open", "close"], w.ledger()
    w.script_cluster()
    again = w.sweep()
    assert again.code == 0, again
    assert not alive(head), "the next cloud sweep did not stop the coordinator that was left"
    assert ended_clean(w) == [], again


# ---------- S8: the coordinator's start failures, in the software's own words ----------


@pytest.mark.parametrize("why", ["never-ready", "failed-to-start"])
def test_s8_a_coordinator_that_does_not_start_names_the_log_and_keeps_the_softwares_words_there(w: CloudWorld, why: str) -> None:
    software_log = w.state / "clusters" / f"aws-{ACCOUNT}" / "head.log"
    text = NEVER_READY.format(log=software_log) if why == "never-ready" else FAILED_TO_START
    w.script_cluster(head_fails_after_start=text)
    w.write_spec(table=cloud_table())
    done = w.sweep()
    assert done.code == 1, done
    (error,) = done.errors
    match = NOT_STARTED.match(error)
    assert match, done
    assert done.nexts == [], done
    shown = done.out + done.err
    assert "local service" not in shown and "Burla" not in shown.replace("Burla's relay", ""), done
    assert "local service" in Path(match["log"]).read_text(encoding="utf-8"), match["log"]


def test_s8_a_relay_that_does_not_open_at_the_coordinators_start_is_the_connection_line(w: CloudWorld) -> None:
    w.script_cluster(head_fails_after_start=NO_RELAY)
    w.write_spec(table=cloud_table())
    done = w.sweep()
    assert done.code == 1, done
    assert done.errors == [NO_CONNECTION], done
    assert "relay tunnel" not in done.out + done.err and "relay.burla.dev" not in done.out + done.err, done
    log = w.xdg / "poisson-prove" / "cloud" / f"aws-{ACCOUNT}.log"
    assert "relay tunnel" in log.read_text(encoding="utf-8"), log


def test_s8_the_pin_says_these_words_when_its_coordinator_does_not_start() -> None:
    """The contract: read from the installed pin's ``_local_head.py``, no process started. Skipped
    where the cloud extra is not installed at the pin, as the rest of the contract is."""
    spec = importlib.util.find_spec("burla")
    if spec is None or spec.origin is None:
        pytest.skip("the cloud extra is not installed")
    from importlib import metadata

    if metadata.version("burla") != PIN:
        pytest.skip(f"the cluster software is installed at {metadata.version('burla')}, not the pin {PIN}")
    source = (Path(spec.origin).parent / "_local_head.py").read_text(encoding="utf-8")
    for words in ("Burla's local service never became ready", "Burla's local service failed to start",
                  "Burla could not establish its relay tunnel through"):
        assert words in source, words
    wait = source.split("def _wait_for_head_ready(", 1)[1].split("\ndef ", 1)[0]
    assert "HEAD_UNREACHABLE" not in wait and "not become ready" not in wait, "the start fails with a code after all"
    # Recorded before the wait, and nothing in the wait's failure stops the process (S2).
    start = source.split("head_state_path.write_text(json.dumps(head_state))", 1)
    assert len(start) == 2 and "_wait_for_head_ready(" in start[1].split("\ndef ", 1)[0], "the record no longer comes first"


# ---------- S3: a leftover whose stop cannot be confirmed ----------


def _leave_stopping(w: CloudWorld) -> str:
    """A sweep whose stop left a node listed: exit 3, the record ``stopping``, the ledger closed
    ``error``. Returns its run id."""
    w.script_cluster(stop_leaves=1)
    w.set_constant("_STOP_POLL_S", 1.0)
    w.write_spec(table=cloud_table(max_cost=20.0))
    done = w.sweep()
    assert done.code == 3 and state(w) == "stopping", done
    assert w.ledger()[-1]["ended"] == "error", w.ledger()
    return str(w.record()["run_id"])  # type: ignore[index]


@pytest.mark.parametrize("fault", ["nodes-still-listed", "stop-answers-an-error"])
def test_s3_an_unconfirmed_leftover_refuses_the_new_sweep_and_is_left_as_it_was(w: CloudWorld, fault: str) -> None:
    first_run = _leave_stopping(w)
    before = w.record()
    ledger_before = w.ledger()
    runs_before = [r["run_id"] for r in w.runs()]
    if fault == "stop-answers-an-error":
        w.script_cluster(stop_fails={"code": "PROVIDER_ERROR", "message": "terminate refused"}, stop_leaves=1)
    done = w.sweep()
    assert done.code == 1, done
    (error,) = done.errors
    match = UNCONFIRMED.match(error)
    assert match, done
    if fault == "nodes-still-listed":
        assert match["listed"] == "1", error
    assert done.nexts == ["next: poisson-prove where"], done
    assert "Traceback" not in done.err and "unexpected failure" not in done.err, done
    after = w.record()
    assert after is not None and before is not None
    assert after["state"] == "stopping" and after["run_id"] == first_run, after
    assert w.ledger() == ledger_before, "the refused sweep wrote to the ledger"
    assert not [e for e in w.ledger() if e.get("ended") == "lost"], w.ledger()
    assert [r["run_id"] for r in w.runs()] == runs_before, "the refused sweep stored a run"
    assert len(w.listed_nodes()) == 1, w.cluster()


def test_a_stop_not_confirmed_names_the_spec_typed_and_its_line_stops_what_was_left(w: CloudWorld) -> None:
    """The nodes a sweep of ``old.toml`` left are found by the account and region that spec names.
    Both sweeps that could not confirm the stop say so: the one that left them, and the next."""
    w.script_cluster(stop_leaves=1)
    w.set_constant("_STOP_POLL_S", 1.0)
    w.spec = w.root / "old.toml"
    w.write_spec(table=cloud_table(max_cost=20.0))
    left, refused = w.sweep(), w.sweep()
    assert (left.code, refused.code) == (3, 1) and len(w.listed_nodes()) == 1, (left, refused)
    assert left.nexts == refused.nexts == ["next: poisson-prove where --spec old.toml"], (left, refused)
    w.script_cluster()
    found = w.run(*left.nexts[0].split()[2:])
    assert found.code == 0 and w.listed_nodes() == [] and state(w) == "stopped", found


@pytest.mark.parametrize("fault", ["its-log-is-a-folder", "it-is-not-there"])
def test_a_launcher_that_cannot_start_leaves_no_file_open(w: CloudWorld, fault: str) -> None:
    """The two pipes to the launcher are opened before it is started. A program that sweeps again
    and again in one process would run out of descriptors."""
    w.write_spec(table=cloud_table())
    if fault == "its-log-is-a-folder":
        (w.root / "ledger.launcher.log").mkdir()
    else:
        w.mp.setattr(cloud_module(), "_launcher_argv", lambda: [str(w.root / "no-such-program")])
    assert w.sweep().code == 3  # what a first sweep opens once and keeps is open by now
    before = open_files()
    done = w.sweep()
    assert done.code == 3 and "Traceback" not in done.err, done
    assert open_files() - before == set(), (before, open_files())


def open_files() -> set[int]:
    held = set()
    for number in range(256):
        with contextlib.suppress(OSError):
            os.fstat(number)
            held.add(number)
    return held


def test_s3_the_sweep_after_finishes_the_leftover_and_says_its_line_was_already_closed(w: CloudWorld) -> None:
    first_run = _leave_stopping(w)
    assert w.sweep().code == 1
    w.script_cluster()
    t_before = time.time()
    done = w.sweep()
    assert done.code == 0, done
    notes = [line for line in done.err.splitlines() if line.startswith("note: the cluster from")]
    assert len(notes) == 1 and LEFT_CLOSED.match(notes[0]), done.err
    closes = [e for e in w.ledger() if e["event"] == "close" and e["run_id"] == first_run]
    assert [e["ended"] for e in closes] == ["error"], "the line the dead sweep closed was closed again"
    after = [e for e in w.management() if e["time"] > t_before]
    names = [e["route"] for e in after]
    assert names.index("POST /v1/management/cluster/stop") < names.index("PATCH /v1/management/settings"), names
    assert ended_clean(w) == [], done
    assert timeline(w)[-len(DONE_ORDER):] == DONE_ORDER, timeline(w)


def test_s3_a_killed_sweeps_ledger_line_is_not_closed_lost_while_its_stop_is_unconfirmed(held: CloudWorld) -> None:
    """The leftover of a sweep that died (its ledger line still open): while its nodes cannot be
    confirmed stopped, no charge is written for it."""
    proc = start_held(held)
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=30)
    assert state(held) == "running"
    second = Pool(2)
    try:
        held.use_pool(second)
        held.script_cluster(stop_leaves=1)
        held.set_constant("_STOP_POLL_S", 1.0)
        held.write_spec(table=cloud_table(max_cost=20.0))
        done = held.sweep()
        assert done.code == 1, done
        (error,) = done.errors
        assert UNCONFIRMED.match(error), done
        assert [e["event"] for e in held.ledger()] == ["open"], held.ledger()
        assert state(held) == "running", held.record()
        # Once the stop can be confirmed, the line is closed lost, once.
        held.script_cluster()
        again = held.sweep()
        assert again.code == 0, again
        assert [e.get("ended") for e in held.ledger() if e["event"] == "close"][0] == "lost", held.ledger()
        assert ended_clean(held) == [], again
    finally:
        second.stop()


# ---------- S4: a record stopping, its process alive ----------


def test_s4_a_stopping_record_of_a_live_process_is_another_sweep(held: CloudWorld) -> None:
    held.script_cluster(stop_s=30)
    proc = start_held(held, idle_minutes=5)
    os.killpg(proc.pid, signal.SIGINT)
    wait_for(lambda: state(held) == "stopping" and count(held, "cluster stop") == 1, 60, "the stop to begin")
    try:
        before = len(held.management())
        heads = len(held.heads())
        ledger_before = held.ledger()
        held.write_spec(table=cloud_table(ledger="ledger2.jsonl"))
        done = held.sweep()
        assert done.code == 1, done
        assert done.errors == [
            f"error: another sweep is running on this AWS account from this machine (process {proc.pid})"
        ], done
        assert len(held.management()) == before and len(held.heads()) == heads, timeline(held)
        assert held.ledger() == ledger_before and held.ledger("ledger2.jsonl") == []
        assert state(held) == "stopping", held.record()
    finally:
        os.killpg(proc.pid, signal.SIGINT)
        os.killpg(proc.pid, signal.SIGINT)
        finish(proc)


# ---------- S5: a coordinator that will not stop ----------


def test_s5_a_coordinator_that_will_not_stop_leaves_the_record_stopping_with_one_note(w: CloudWorld) -> None:
    w.script_cluster(head_stop_fails=True)
    w.write_spec(table=cloud_table(max_cost=20.0))
    done = w.sweep()
    assert done.code == 0, done
    (head,) = w.alive_heads()
    (note,) = stop_notes(done.err)
    assert int(NOT_STOPPED.match(note)["pid"]) == head, (note, head)  # type: ignore[index]
    assert state(w) == "stopping", w.record()
    assert w.listed_nodes() == [], "the nodes were stopped: only the coordinator is left"
    assert [e["event"] for e in w.ledger()] == ["open", "close"] and w.ledger()[-1]["ended"] == "complete", w.ledger()
    assert "PermissionError" not in done.out + done.err and "Traceback" not in done.err, done
    # The next cloud sweep stops it, says the line was closed, and runs.
    w.script_cluster()
    again = w.sweep()
    assert again.code == 0, again
    assert not alive(head), "the next cloud sweep did not stop the coordinator that was left"
    notes = [line for line in again.err.splitlines() if line.startswith("note: the cluster from")]
    assert len(notes) == 1 and LEFT_CLOSED.match(notes[0]), again.err
    assert stop_notes(again.err) == [], again.err
    assert ended_clean(w) == [], again


def test_s5_while_it_will_not_stop_the_next_sweep_is_refused_not_run_under_it(w: CloudWorld) -> None:
    w.script_cluster(head_stop_fails=True)
    w.write_spec(table=cloud_table(max_cost=20.0))
    assert w.sweep().code == 0
    started = count(w, "cluster start")
    done = w.sweep()
    assert done.code == 1, done
    (error,) = done.errors
    assert UNCONFIRMED.match(error), done
    assert done.nexts == ["next: poisson-prove where"], done
    assert count(w, "cluster start") == started, "a cluster was started beside a coordinator that would not stop"
    assert state(w) == "stopping", w.record()


# ---------- S6: the coordinator's log, and its port ----------


def test_s6_the_coordinators_log_is_copied_beside_the_record_and_the_record_carries_its_port(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table())
    done = w.sweep()
    assert done.code == 0, done
    (head,) = w.heads()
    kept = head_log(w)
    assert kept.is_file(), sorted(p.name for p in kept.parent.iterdir())
    assert f"fake head {head['pid']} for aws-{ACCOUNT} started" in kept.read_text(encoding="utf-8"), kept.read_text(encoding="utf-8")
    record = w.record()
    assert record is not None
    coordinator = record["coordinator"]
    (url,) = {e["head"] for e in w.management() if e.get("head")}
    assert coordinator["pid"] == head["pid"] and coordinator["url"] == url, coordinator
    assert coordinator["port"] == int(url.rsplit(":", 1)[1]), coordinator


def test_s6_the_log_is_the_coordinator_of_this_sweep_after_each_stop(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table())
    assert w.sweep().code == 0
    assert w.sweep().code == 0
    first, second = sorted(w.heads(), key=lambda h: h["started"])
    text = head_log(w).read_text(encoding="utf-8")
    assert f"fake head {second['pid']} " in text, text


# ---------- S9: an earlier sweep's ledger that cannot be read ----------

LEFT_UNREAD = re.compile(
    r'^note: the cluster from the sweep of "(?P<name>[^"]+)" had not stopped; Prove stopped it '
    r"\(up since \d\d:\d\dZ, its ledger could not be read\)$"
)
#: What follows the ledger's own trouble in the error line.
CHARGE_UNSURE = ('; Prove stopped the nodes of the sweep of "{name}" but could not make sure its charge is in that '
                 "file; mend it, then run poisson-prove where")
LEDGERS = ["cut-short", "unreadable", "not-text"]


def _spoil(ledger: Path, how: str) -> str:
    """Spoil the ledger one way; return the words the error names it with."""
    if how == "cut-short":
        with ledger.open("a", encoding="utf-8") as fh:
            fh.write('{"event": "close", "run_id": "2026')
        return "line 3 is not JSON"
    if how == "not-text":
        with ledger.open("ab") as fh:
            fh.write(b"\xff\xfe\n")
        return "cannot be read: it is not UTF-8 text"
    if os.geteuid() == 0:
        pytest.skip("root reads a file whatever its mode")
    ledger.chmod(0)
    return "cannot be read: Permission denied"


def _mend(ledger: Path, how: str) -> None:
    ledger.chmod(0o644)
    if how != "unreadable":
        ledger.write_bytes(b"".join(ledger.read_bytes().splitlines(keepends=True)[:2]))


def _the_ledger_error(done: Any, ledger: Path, words: str, name: str) -> None:
    (error,) = done.errors
    assert error.startswith(f"error: ledger {ledger} ") and words in error, done
    assert error.endswith(CHARGE_UNSURE.format(name=name)), done
    assert "unexpected failure" not in done.err and "Traceback" not in done.err, done


@pytest.mark.parametrize("how", LEDGERS)
@pytest.mark.parametrize("command", ["where", "sweep"])
def test_s9_a_ledger_that_cannot_be_read_does_not_keep_the_nodes_up(w: CloudWorld, command: str, how: str) -> None:
    _leave_stopping(w)
    name = w.runs()[0]["run_name"]
    w.script_cluster()
    ledger = w.root / "ledger.jsonl"
    words = _spoil(ledger, how)
    starts = count(w, "cluster start")
    done = w.run("where") if command == "where" else w.sweep()
    assert done.code == (3 if command == "where" else 1), done
    assert ended_clean(w) == [] and w.not_terminated() == [], done
    (note,) = [line for line in done.err.splitlines() if line.startswith("note: the cluster from")]
    match = LEFT_UNREAD.match(note)
    assert match and match["name"] == name, done
    _the_ledger_error(done, ledger, words, name)
    assert done.err.index(note) < done.err.index("error:"), done
    assert count(w, "cluster start") == starts and len(w.runs()) == 1, timeline(w)
    # Asked again with the file as it is: the same line, and nothing more to stop.
    calls = len(w.routes())
    again = w.run("where")
    assert again.code == 3 and not again.notes, again
    _the_ledger_error(again, ledger, words, name)
    assert not [r for r in w.routes()[calls:] if r.startswith(("POST", "head start"))], w.routes()[calls:]
    # Its line had been closed when the sweep ended, so with the file mended nothing is owed.
    _mend(ledger, how)
    mended = w.run("where")
    assert mended.code == 0 and mended.err == "", mended
    assert [e["event"] for e in w.ledger()] == ["open", "close"], w.ledger()
    assert w.sweep().code == 0


def test_a_ledger_that_cannot_be_read_names_where_for_the_spec_typed(w: CloudWorld) -> None:
    """``where`` with no spec named reads ``prove.toml``, which is not there: it would neither look
    at the account again nor close the line once the file is mended."""
    w.spec = w.root / "old.toml"
    _leave_stopping(w)
    w.script_cluster()
    ledger = w.root / "ledger.jsonl"
    _spoil(ledger, "cut-short")
    swept = w.sweep()
    said = "mend it, then run poisson-prove where --spec old.toml"
    assert swept.code == 1 and swept.errors[0].endswith(said), swept
    typed = as_read(swept.errors[0].rsplit("then run ", 1)[1])
    again = w.run(*typed[1:])
    assert again.code == 3 and again.errors[0].endswith(said), again
    _mend(ledger, "cut-short")
    assert w.run(*typed[1:]).code == 0


def _killed_with_a_node_up(w: CloudWorld) -> tuple[str, float]:
    """A sweep killed while its job ran: a node up, its ledger line open. Its run id and the
    charge its line is closed with, an upper bound."""
    proc = start_held(w, max_cost=20.0)
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=30)
    record = w.record()
    assert record is not None and record["state"] == "running", record
    (opened,) = w.ledger()
    minutes = (record["last_alive"] - opened["start"]) / 60 + 3 + opened["boot_minutes"]
    return str(record["run_id"]), PRICE * minutes / 60


def test_s9_a_line_left_open_is_closed_lost_once_the_ledger_reads_again(held: CloudWorld) -> None:
    """The sweep that left the nodes was killed, so nothing charged it. Its charge is written when
    the file can be read, at the bound of the time it was last seen alive, however late that is."""
    run_id, charge = _killed_with_a_node_up(held)
    name = held.runs()[0]["run_name"]
    ledger = held.root / "ledger.jsonl"
    with ledger.open("a", encoding="utf-8") as fh:
        fh.write('{"event": "cl')
    done = held.run("where")
    assert done.code == 3, done
    assert ended_clean(held) == [] and held.not_terminated() == [], done
    _the_ledger_error(done, ledger, "line 2 is not JSON", name)
    ledger.write_text(ledger.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")
    calls = len(held.routes())
    mended = held.run("where")
    assert mended.code == 0, mended
    (close,) = [e for e in held.ledger() if e["event"] == "close"]
    assert (close["run_id"], close["ended"]) == (run_id, "lost"), close
    assert close["charge"] == pytest.approx(charge, rel=1e-6), (close, charge)
    (note,) = mended.notes
    assert re.fullmatch(rf'note: the sweep of "{re.escape(name)}" was charged \$\S+ to the ledger as an upper bound',
                        note), note
    assert held.routes()[calls:] == [], "a coordinator was started only to write a line"
    quiet = held.run("where")
    assert quiet.code == 0 and quiet.err == "", quiet
    assert len(held.ledger()) == 2, held.ledger()


def test_s9_a_ledger_that_cannot_be_written_does_not_keep_the_nodes_up(held: CloudWorld) -> None:
    if os.geteuid() == 0:
        pytest.skip("root writes a file whatever its mode")
    _killed_with_a_node_up(held)
    name = held.runs()[0]["run_name"]
    ledger = held.root / "ledger.jsonl"
    ledger.chmod(0o444)
    done = held.run("where")
    assert done.code == 3, done
    assert ended_clean(held) == [], done
    _the_ledger_error(done, ledger, "cannot be written: Permission denied", name)
    ledger.chmod(0o644)
    assert held.run("where").code == 0
    assert held.ledger()[-1]["ended"] == "lost", held.ledger()


@pytest.mark.parametrize("args", [("--dry-run",), ("--try",)])
def test_s9_a_sweep_that_only_looks_stops_nothing(w: CloudWorld, args: tuple[str, ...]) -> None:
    _leave_stopping(w)
    w.script_cluster()
    _spoil(w.root / "ledger.jsonl", "cut-short")
    before, calls = w.record(), len(w.routes())
    done = w.sweep(*args)
    assert "Traceback" not in done.err and "unexpected failure" not in done.err, done
    assert w.record() == before and w.routes()[calls:] == [], done
    if args == ("--dry-run",):
        (error,) = done.errors
        assert done.code == 1 and "line 3 is not JSON" in error, done


def test_s9_with_nothing_left_the_ledger_is_named_and_nothing_is_called(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(max_cost=20.0))
    (w.root / "ledger.jsonl").write_text('{"event": "op\n', encoding="utf-8")
    done = w.sweep()
    assert done.code == 1, done
    (error,) = done.errors
    assert "line 1 is not JSON" in error and "Prove stopped" not in error, done
    assert w.routes() == [] and w.records() == {}, w.routes()


# ---------- S10: a restart that fails while an earlier sweep's nodes are being stopped ----------


def _leave_a_node_and_no_coordinator(w: CloudWorld) -> None:
    _leave_stopping(w)
    (old,) = w.alive_heads()
    os.kill(old, signal.SIGKILL)
    wait_for(lambda: not alive(old), 10, "the coordinator to die")


@pytest.mark.parametrize("then", ["where", "sweep"])
@pytest.mark.parametrize("first", ["where", "sweep"])
def test_s10_a_restart_that_fails_after_it_began_is_stopped_by_the_next(w: CloudWorld, first: str, then: str) -> None:
    _leave_a_node_and_no_coordinator(w)
    w.script_cluster(head_fails_after_start=NO_RELAY)
    done = w.run("where") if first == "where" else w.sweep()
    assert done.code == (3 if first == "where" else 1), done
    (error,) = done.errors
    assert UNCONFIRMED.match(error), done
    (fresh,) = w.alive_heads()
    record = w.record()
    assert record is not None and record["coordinator"]["pid"] == fresh, (record, fresh)
    assert record["state"] != "stopped" and len(w.listed_nodes()) == 1, record
    w.script_cluster()
    again = w.run("where") if then == "where" else w.sweep()
    assert again.code == 0, again
    assert not alive(fresh), "the coordinator of the failed restart is still running"
    assert ended_clean(w) == [] and w.not_terminated() == [], again


def test_s10_a_restart_interrupted_after_it_began_is_stopped_by_the_next(held: CloudWorld) -> None:
    # A sweep that was killed: its record's process is gone, as it is for the command that finds it.
    _killed_with_a_node_up(held)
    (old,) = held.alive_heads()
    os.kill(old, signal.SIGKILL)
    wait_for(lambda: not alive(old), 10, "the coordinator to die")
    held.script_cluster(head_start_s=60)
    proc = held.spawn("--store", str(held.store), "where", sweep=False)
    wait_for(lambda: bool(held.alive_heads()) or proc.poll() is not None, 60, "the coordinator to begin")
    assert proc.poll() is None, finish(proc)
    (fresh,) = held.alive_heads()
    time.sleep(0.3)
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 130, (out, err)
    held.script_cluster()
    again = held.run("where")
    assert again.code == 0, again
    assert not alive(fresh) and ended_clean(held) == [], again


def test_s10_a_strangers_coordinator_is_still_never_recorded(w: CloudWorld) -> None:
    """The other side of it: a coordinator someone else runs is refused, and stays theirs."""
    _leave_a_node_and_no_coordinator(w)
    foreign = w.start_foreign_head()
    before = w.record()
    for _ in range(2):
        done = w.run("where")
        assert done.code == 1 and "Prove did not start" in done.errors[0], done
    assert alive(foreign) and w.record() == before, w.record()


# ---------- S11: stop_cost while the nodes start ----------

RATE = PRICE / 3600
#: The ledger charges the idle allowance of ``cloud_table`` (2 min) from the first second.
ALLOWANCE_S = 120


def _boot_to_the_stop(w: CloudWorld, seconds: float, *args: str, limit: float = 45) -> tuple[int, str, str]:
    """A sweep whose ``stop_cost`` is reached ``seconds`` after it starts. A sweep still running
    ``limit`` seconds later did not hold its stop: it is ended here, so the test can say so."""
    w.write_spec(table=cloud_table(stop_cost=(ALLOWANCE_S + seconds) * RATE, max_cost=1.0))
    proc = w.spawn(*args, target="bu_targets.cloud:quick")
    try:
        return finish(proc, within=limit)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGINT)
        finish(proc)
        raise AssertionError(f"still waiting for the nodes {limit} s on; {w.ledger()}") from None


@pytest.mark.parametrize("fault", ["start-hangs", "start-is-slow", "status-hangs"])
def test_s11_a_start_that_reaches_stop_cost_stops_there(held: CloudWorld, fault: str) -> None:
    seconds = 10.0
    held.set_constant("_STATUS_S", 0.2)
    held.script_cluster(**{"start-hangs": {"start_hangs": True}, "start-is-slow": {"boot_s": 300},
                           "status-hangs": {"start_hangs": True, "status_hangs": True}}[fault])
    code, out, err = _boot_to_the_stop(held, seconds, "--json")
    assert code == 3, (out, err)
    doc = json.loads(out)
    assert (doc["verdict"], doc["stopped_by"], doc["status"], doc["rows"]) == ("stopped", "stop_cost", "partial", 0), doc
    run_id = doc["run_id"]
    (error,) = [line for line in err.splitlines() if line.startswith("error:")]
    assert re.fullmatch(
        rf'error: run "{run_id}" stopped at \$\S+ against the stop \$\S+ \(ledger \S+\); the stored batches stay, '
        rf'and --resume {run_id} continues it once the stop is raised in the sweep file\. run "{run_id}": the stop '
        rf'fired at \$\S+ \(run "{run_id}"\)', error), error
    # The spend is held: the nodes are asked to stop at the stop, not when the start gives up, and
    # the ledger is charged what the stop allows and the seconds the stopping took.
    opened, close = held.ledger()
    due = opened["start"] + seconds
    asked = next(e["time"] for e in held.management() if e["route"] == "POST /v1/management/cluster/stop")
    assert due <= asked < due + 5, (asked - due, timeline(held))
    assert close["ended"] == "stopped", close
    assert close["charge"] <= opened["stop_cost"] + RATE * (close["end"] - due) + 1e-9, (opened, close)
    assert close["charge"] < 1.15 * opened["stop_cost"], (opened, close)
    assert ended_clean(held) == [] and held.not_terminated() == [], err
    assert count(held, "job") == 0, timeline(held)
    assert doc["cluster"]["nodes"] == 1 and doc["cluster"]["up_seconds"] > 0, doc
    # What the line promises: the same run goes on once the stop is raised.
    held.script_cluster()
    held.write_spec(table=cloud_table(max_cost=20.0))
    resumed = held.sweep("--resume", run_id)
    assert resumed.code == 0, resumed
    assert held.manifest(run_id)["status"] == "complete", held.manifest(run_id)


def test_s11_with_the_spend_already_at_the_stop_no_node_is_asked_for(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.001, max_cost=1.0))
    done = w.sweep("--json")
    assert done.code == 3, done
    doc = json.loads(done.out)
    assert (doc["verdict"], doc["stopped_by"], doc["status"]) == ("stopped", "stop_cost", "partial"), doc
    assert count(w, "cluster start") == 0 and w.instances() == [], timeline(w)
    assert "cluster" not in doc, doc
    assert ended_clean(w) == [] and w.ledger()[-1]["ended"] == "stopped", done


def test_s11_a_start_well_inside_the_stop_is_left_to_finish(w: CloudWorld) -> None:
    w.set_constant("_STATUS_S", 0.1)
    w.script_cluster(boot_s=1.0)
    w.write_spec(table=cloud_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    # The status is polled all through the boot, so only the other calls have one order.
    calls = [name for name in timeline(w) if name != "status"]
    assert calls == [name for name in DONE_ORDER if name != "status"], timeline(w)


def test_s11_a_ctrl_c_while_the_nodes_start_says_what_they_cost(held: CloudWorld) -> None:
    held.script_cluster(start_hangs=True)
    held.write_spec(table=cloud_table())
    proc = held.spawn("--json", target="bu_targets.cloud:quick")
    wait_for(lambda: bool(held.listed_nodes()) or proc.poll() is not None, 60, "a node to boot")
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 130, (out, err)
    doc = json.loads(out)
    assert (doc["verdict"], doc["sentence"], doc["stopped_by"], doc["signal"]) == (
        "stopped", "interrupted; nothing was written", "interrupt", "SIGINT"), doc
    assert doc["cluster"]["machine_type"] == MACHINE and doc["cluster"]["up_seconds"] > 0, doc
    assert "run_id" not in doc and held.runs() == [], doc
    assert ended_clean(held) == [], err


# ---------- S13: a sweep a script starts in the background ----------


def _launcher_late(w: CloudWorld, seconds: float) -> None:
    """The job's launcher starts ``seconds`` late, as on a busy machine."""
    seams = w.seams()
    seams["_launcher_argv"] = ["/bin/sh", "-c", f'sleep {seconds}; exec "$@"', "sh", *seams["_launcher_argv"]]
    w.mp.setattr(w, "seams", lambda: seams)


@pytest.mark.parametrize("when", ["before-the-call", "during-the-job"])
def test_s13_a_background_sweep_holds_stop_cost(held: CloudWorld, when: str) -> None:
    seconds = 12.0
    if when == "before-the-call":
        _launcher_late(held, seconds)
    # 16 rollouts of 4 s, two at a time: 32 s of work, well past the stop.
    held.write_spec(table=cloud_table(stop_cost=(ALLOWANCE_S + seconds) * RATE, max_cost=1.0), replicates=8)
    code, out, err = finish(held.spawn("--json", target="bu_targets.cloud:slower", background=True))
    opened, close = held.ledger()
    # The money first: the ledger is charged the stop, and the seconds the stopping took.
    late = close["end"] - (opened["start"] + seconds)
    assert late < 10 and close["charge"] < opened["stop_cost"] + 10 * RATE, (late, opened, close, out)
    assert code == 3, (out, err)
    doc = json.loads(out)
    assert (doc["verdict"], doc["stopped_by"], doc["status"]) == ("stopped", "stop_cost", "partial"), doc
    assert doc["rows"] < 16 and (doc["rows"] == 0 or when == "during-the-job"), doc
    assert close["ended"] == "stopped" and ended_clean(held) == [], (close, err)


def test_s13_a_kill_of_a_background_sweep_ends_a_launcher_that_is_still_starting(held: CloudWorld) -> None:
    held.script_job(import_s=60)
    held.write_spec(table=cloud_table())
    proc = held.spawn("--json", target="bu_targets.cloud:quick", background=True)
    importing = held.state / "importing.jsonl"
    wait_for(lambda: importing.exists() or proc.poll() is not None, 60, "the launcher to import the software")
    launcher = json.loads(importing.read_text(encoding="utf-8"))["pid"]
    prove = held.record()["pid"]
    sent = time.monotonic()
    os.kill(prove, signal.SIGTERM)
    code, out, err = finish(proc)
    assert time.monotonic() - sent < 15, (time.monotonic() - sent, err)
    assert code == 130 and json.loads(out)["signal"] == "SIGTERM", (out, err)
    assert not alive(launcher) and count(held, "job") == 0, timeline(held)
    assert ended_clean(held) == [], err


# ---------- S12: a cluster command Prove waits for, and an exception that is not Prove's ----------


class _TheirLimit(Exception):
    """A caller's own time limit, raised by its signal handler."""


@pytest.mark.parametrize("raised", [_TheirLimit, KeyboardInterrupt])
@pytest.mark.parametrize("may_end", [True, False], ids=["a-command-prove-may-end", "the-stop"])
def test_s12_an_exception_while_prove_waits_ends_the_command_but_never_the_stop(
    tmp_path: Path, raised: type[BaseException], may_end: bool
) -> None:
    pid_file = tmp_path / "pid"
    code = (f"import os, time\nopen({str(pid_file)!r} + '.new', 'w').write(str(os.getpid()))\n"
            f"os.replace({str(pid_file)!r} + '.new', {str(pid_file)!r})\ntime.sleep(60)\n")
    software = cloud_module()._Software("aws", ACCOUNT, REGION, tmp_path / "log")  # noqa: SLF001

    def limit(*_: Any) -> None:
        if not pid_file.exists():
            signal.setitimer(signal.ITIMER_REAL, 0.1)
            return
        raise raised

    before = signal.signal(signal.SIGALRM, limit)
    signal.setitimer(signal.ITIMER_REAL, 0.3)
    try:
        with pytest.raises(raised):
            software._run([sys.executable, "-c", code], kill_on_interrupt=may_end, timeout=None)  # noqa: SLF001
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
    pid = int(pid_file.read_text(encoding="utf-8"))
    left = alive(pid)
    if left:
        os.killpg(pid, signal.SIGKILL)
    assert left is not may_end


# ---------- S7: the AWS CLI's calls ----------


def test_s7_the_limit_of_one_call_is_120_seconds() -> None:
    from poisson_prove import _where_checks

    assert _where_checks._CLI_S == 120.0  # noqa: SLF001


def test_s7_each_call_runs_in_a_session_of_its_own(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    calls = w.aws_calls()
    assert len(calls) == 2, calls
    for call in calls:
        assert call["sid"] == call["pid"] and call["sid"] != os.getsid(0), call


def _short_limit(w: CloudWorld, seconds: float = 6.0) -> None:
    from poisson_prove import _where_checks

    w.mp.setattr(_where_checks, "_CLI_S", seconds)


def _call_ended(w: CloudWorld, service: str) -> bool:
    (call,) = [c for c in w.aws_calls() if c["argv"][0] == service]
    return not alive(call["pid"])


def test_s7_a_sign_in_call_that_does_not_answer_reads_as_not_signed_in(w: CloudWorld) -> None:
    _short_limit(w)
    w.aws_state(hangs=["sts"])
    w.write_spec(table=cloud_table())
    t0 = time.time()
    done = w.sweep("--dry-run")
    assert time.time() - t0 < 60, "the limit did not end the call"
    assert done.code == 1, done
    assert done.errors == ["error: this machine is not signed in to AWS"], done
    assert done.nexts == ["next: aws login"], done
    assert [c["argv"][0] for c in w.aws_calls()] == ["sts"], w.aws_calls()
    wait_for(lambda: _call_ended(w, "sts"), 10, "the call that did not answer to be ended")
    assert w.routes() == [] and w.records() == {} and w.ledger() == [], (w.routes(), w.records())


def test_s7_a_quota_call_that_does_not_answer_is_one_note_and_the_plan_goes_on(w: CloudWorld) -> None:
    _short_limit(w)
    w.aws_state(hangs=["service-quotas"])
    w.write_spec(table=cloud_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    quota = [n for n in done.notes if "quota" in n]
    assert len(quota) == 1 and "could not be read" in quota[0], done.notes
    assert done.out.startswith("plan  "), done
    wait_for(lambda: _call_ended(w, "service-quotas"), 10, "the call that did not answer to be ended")


def test_s7_the_limit_is_the_one_the_calls_are_given(w: CloudWorld) -> None:
    """With the limit long, a call that answers late is still read: the limit, not a shorter one
    of the build's own, is what ends a call."""
    from poisson_prove import _where_checks

    assert cloud_module() is not None
    w.mp.setattr(_where_checks, "_CLI_S", 30.0)
    w.aws_state(answers_after=2.0)
    w.write_spec(table=cloud_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert not [n for n in done.notes if "quota" in n], done.notes
