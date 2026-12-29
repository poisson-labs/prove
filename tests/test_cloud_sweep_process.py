"""Which process the record of a cloud sweep names, when the number is still in the machine's list.

A sweep that was killed stays in that list, with its own number and start, until the program that
started it asks how it ended. Nothing of it runs, so it no longer holds the account.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Iterator

import pytest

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
