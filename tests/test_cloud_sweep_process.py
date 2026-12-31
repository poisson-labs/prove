"""Which process the record of a cloud sweep names, when the number is still in the machine's list.

- A sweep that was killed stays in that list, with its own number and start, until the program that
  started it asks how it ended. Nothing of it runs, so it no longer holds the account.
- A notebook or a Python program can start two sweeps. While the first runs, the record names the
  very process that asks, and the second is refused as another program's would be.

The sweeps are on the fakes of ``rb_cloud_support.py``: no account is touched.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Iterator

import pytest
from rb_cloud_support import ACCOUNT, CloudWorld, Done, Pool, cloud_table, wait_for
from test_cla_cloud_live_agents import (
    OK,
    agent,
    ask,
    planted_record,
    w,  # noqa: F401 - a fixture
    went_on,
    write,
)

from poisson_prove import _cloud_record as record


@pytest.fixture
def started() -> Iterator[subprocess.Popen[bytes]]:
    proc = subprocess.Popen(["sleep", "600"])
    yield proc
    proc.kill()
    proc.wait()


def test_a_killed_sweep_nobody_collected_no_longer_holds_the_account(started: subprocess.Popen[bytes]) -> None:
    now = time.time()
    left = {"state": "running", "pid": started.pid, "started_at": now, "booted_at": now, "last_alive": now}
    assert record.held_by(left) == started.pid
    started.kill()
    until = time.monotonic() + 10
    while record.held_by(left) is not None and time.monotonic() < until:
        time.sleep(0.05)
    assert record.alive(started.pid), "the number was given back, so this shows nothing"
    assert record.held_by(left) is None


SAME = f"error: another sweep is running on this AWS account in this same program (process {os.getpid()})"
HOLDS = 'if VIEW == "worker":\n    while knob() != "go":\n        time.sleep(0.05)\n' + OK


@pytest.mark.parametrize("when", ["as its nodes start", "as its job runs"])
def test_a_second_sweep_in_the_same_program_is_refused_while_the_first_runs(w: CloudWorld, when: str) -> None:  # noqa: F811
    """The first runs in a thread, as a notebook's or a server's does, and ends as it would have."""
    a = agent(w, HOLDS)
    write(w, a, rehearsal="off")
    if when == "as its nodes start":
        w.script_cluster(boot_s=6)
    ended: list[Done] = []
    first = threading.Thread(target=lambda: ended.append(w.sweep(target=a.target)))
    first.start()
    try:
        if when == "as its nodes start":
            wait_for(lambda: "cluster start" in w.timeline() or ended, 60, "the nodes to start")
        else:
            wait_for(lambda: a.count > 0 or ended, 60, "the job to run")
        assert ended == [] and (w.record() or {})["pid"] == os.getpid(), (ended, w.record())
        for command in ("where", "sweep"):
            done = ask(w, command)
            assert done.code == 1 and [line.replace(",", "") for line in done.errors] == [SAME], (command, done)
        assert not {"cluster stop", "coordinator stop"} & set(w.timeline()), w.timeline()
        assert [e["event"] for e in w.ledger()] == ["open"] and w.ledger("ledger2.jsonl") == [], w.ledger()
    finally:
        a.knob.write_text("go", encoding="utf-8")
        first.join(120)
    (done,) = ended
    went_on(done)
    assert [(e["event"], e.get("ended")) for e in w.ledger()] == [("open", None), ("close", "complete")]
    assert (w.record() or {})["state"] == "stopped"
    # And the account is free again, in the same program.
    pool = Pool(1)
    try:
        w.use_pool(pool)
        assert ask(w, "sweep").code == 0
    finally:
        pool.stop()


def test_a_sweep_lets_go_of_its_own_record_alone(w: CloudWorld) -> None:  # noqa: F811
    """Two that began in the same moment hold one record between them. The first to end leaves the
    number to the other, which the record is of."""
    now = time.time()
    held = record.Record("aws", ACCOUNT)
    for run in ("first", "second"):
        held.write(state="running", pid=os.getpid(), run_id=run, started_at=now, booted_at=now, last_alive=now)
    held.let_go("first")
    assert (held.read() or {})["pid"] == os.getpid() and record.held_by(held.read()) == os.getpid()
    held.let_go("second")
    assert (held.read() or {})["pid"] is None and record.held_by(held.read()) is None


@pytest.mark.parametrize("ps", [True, False], ids=["ps", "no ps"])
def test_an_earlier_sweep_that_had_this_programs_number_is_over(w: CloudWorld, ps: bool) -> None:  # noqa: F811
    """A container gives its programs the same few numbers each time it starts, so a sweep that was
    killed there can have had the number of the program that asks."""
    if not ps:
        w.mp.setenv("PATH", str(w.bin))
        assert record._process(os.getpid()).started is None
    now = time.time()
    w.write_spec(table=cloud_table())
    planted_record(w, os.getpid(), started_at=now, booted_at=now, last_alive=now)
    done = ask(w, "where")
    assert done.code == 0 and done.errors == [], done
    assert (w.record() or {})["state"] == "stopped", w.record()
