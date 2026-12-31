"""A process's number is printed as digits alone, so it can be pasted into ``kill`` or ``ps``.

Prove spells a count of four digits or more with separators, and a process's number is not a
count. The number here is always over 10,000, whatever this machine gives its processes.

- **p1** every line of a cloud sweep that names a process: another sweep on the account, a
  coordinator Prove did not start, and one that did not stop
- **p2** ``where`` names it the same way
- **p3** the counts on the same line keep their separators
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from rb_cloud_support import ACCOUNT, CloudWorld, Pool, cloud_table, world

import poisson_prove._cloud_record as cloud_record
import poisson_prove.executor_cloud as ec
from poisson_prove import _look

PID = 91625
SECOND = f"error: another sweep is running on this AWS account from this machine (process {PID})"


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    started = Pool()
    yield started
    started.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


def another_sweep(w: CloudWorld) -> None:
    """The account's record, held by a sweep whose process has that number."""
    now = time.time()
    cloud_record.Record("aws", ACCOUNT).write(
        state="running", pid=PID, started_at=now, booted_at=now, last_alive=now, region="us-east-2"
    )
    w.mp.setattr(cloud_record, "alive", lambda pid: pid == PID)
    w.mp.setattr(cloud_record, "_process", lambda pid: cloud_record._Process(started=now - 60))


def a_foreign_coordinator(w: CloudWorld) -> None:
    foreign = ec._foreign
    w.start_foreign_head()
    w.mp.setattr(ec, "_foreign", lambda name, pid: foreign(name, PID))


def a_coordinator_that_stays(w: CloudWorld) -> None:
    stop: Any = ec._stop_coordinator
    stays: Any = SimpleNamespace(
        provider="aws", account=ACCOUNT, head=lambda *asked: {"stopped": False}, note=lambda said: None
    )
    w.mp.setattr(ec, "alive", lambda pid: True)
    w.mp.setattr(ec, "_stop_coordinator", lambda _, record, pid, told: stop(stays, record, PID, told))


@pytest.mark.parametrize(
    ("made", "line"),
    [
        (another_sweep, SECOND),
        (
            a_foreign_coordinator,
            f"error: a cluster coordinator Prove did not start is running for this AWS account (process {PID}); "
            "Prove does not change or stop what it did not start",
        ),
        (
            a_coordinator_that_stays,
            f"note: the cluster software Prove started on this machine did not stop (process {PID}); the next "
            "cloud sweep stops it",
        ),
    ],
    ids=["another sweep", "a foreign coordinator", "a coordinator that stays"],
)
def test_p1_a_sweep_names_a_process_in_digits_alone(w: CloudWorld, made: Any, line: str) -> None:
    w.write_spec(table=cloud_table(max_cost=20.0))
    made(w)
    done = w.sweep()
    assert line in done.err.splitlines(), done


def test_p2_where_names_it_the_same_way(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table())
    another_sweep(w)
    done = w.run("where", "--spec", w.spec.name)
    assert f"(process {PID})" in done.out + done.err, done


def test_p3_the_counts_beside_it_keep_their_separators() -> None:
    assert _look.reprint("12000 rollouts in process 91625; 4000 left") == "12,000 rollouts in process 91625; 4,000 left"
