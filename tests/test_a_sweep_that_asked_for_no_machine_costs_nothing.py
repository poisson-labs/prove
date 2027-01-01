"""A cloud sweep's line in the spend ledger closes at $0 when no machine was asked for.

The line opens before the coordinator starts, on this machine. Refused or stopped after that and before
a machine is asked for, the sweep left the boot and the idle allowances in the ledger, which count
against ``max_cost``, though nothing could be billed. Once a machine is asked for, the charge is what it
was, the allowances in full, whether or not one came up.

The cloud is the fakes of ``rb_cloud_support.py``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rb_cloud_support import ACCOUNT, PRICE, CloudWorld, Pool, cloud_module, cloud_table, world


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    shared = Pool(1)
    yield shared
    shared.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


def _jobs_there(w: CloudWorld) -> None:
    w.script_cluster(jobs=1)


def _ending(step: str, error: BaseException) -> Any:
    def arrange(w: CloudWorld) -> None:
        cloud = cloud_module()
        asked = getattr(cloud._Software, step)

        def call(self: Any, *words: Any, **options: Any) -> Any:
            if step == "head" and words[0] != "start" or step == "cli" and words[1] != "settings":
                return asked(self, *words, **options)
            raise error

        w.mp.setattr(cloud._Software, step, call)

    return arrange


def _software_error() -> BaseException:
    return cloud_module()._SoftwareError("PROVIDER_ERROR", "not now")


@pytest.mark.parametrize(("arrange", "code", "ended"), [
    (_jobs_there, 1, "error"),
    (_ending("cli", _software_error()), 1, "error"),
    (_ending("head", _software_error()), 1, "error"),
    (_ending("cli", KeyboardInterrupt()), 130, "cancelled"),
], ids=["jobs already there", "settings refused", "no coordinator", "ctrl-c"])
def test_the_line_closes_at_nothing(w: CloudWorld, arrange: Any, code: int, ended: str) -> None:
    w.write_spec(table=cloud_table(nodes=2))
    arrange(w)
    done = w.sweep()
    assert done.code == code, done
    opened, close = w.ledger()
    assert (opened["event"], close["event"], close["ended"]) == ("open", "close", ended)
    assert close["charge"] == 0, close
    assert w.instances() == []


def test_a_spend_stop_that_came_first_says_that_nothing_is_charged(w: CloudWorld) -> None:
    """The allowances alone were over the stop, so no machine was asked for. The line says what
    reached the stop, since $0 against a stop of $0.0010 says nothing."""
    w.write_spec(table=cloud_table(stop_cost=0.001))
    done = w.sweep()
    assert done.code == 3 and w.ledger()[-1]["charge"] == 0, (done, w.ledger())
    (error,) = done.errors
    reached = re.search(
        r" stopped at \$([\d.]+) against the stop \$0\.0010 \(ledger \S+\) before it asked for a machine, "
        r"so nothing is charged; the stored batches stay, ", error
    )
    assert reached and float(reached[1]) > 0.001, error
    assert w.instances() == []


def test_a_machine_asked_for_and_refused_is_charged_the_allowances_as_before(w: CloudWorld) -> None:
    w.script_cluster(start_fails_after={"nodes": 0, "message": "503: {'title': 'UnauthorizedOperation'}"})
    w.write_spec(table=cloud_table(nodes=2))
    assert w.sweep().code == 1
    assert w.instances() == []
    assert w.ledger()[-1]["charge"] >= 2 * PRICE * 2 / 60, w.ledger()


@pytest.mark.parametrize(("asked", "charged"), [("no", False), ("yes", True), ("not said", True)])
def test_a_sweep_killed_before_it_asked_for_a_machine_is_closed_at_nothing(w: CloudWorld, asked: str, charged: bool) -> None:
    """The next cloud sweep closes the line of one that died. Its record says whether it had asked; one
    an earlier Prove wrote does not say, and is charged as before."""
    w.write_spec(table=cloud_table())
    assert w.sweep().code == 0
    ledger = w.ledger()
    path = w.xdg / "poisson-prove" / "cloud" / f"aws-{ACCOUNT}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["booted_at"] is not None
    # As the sweep's process left them when it died: the line open, the record not stopped.
    (Path(record["ledger"])).write_text(json.dumps(ledger[0]) + "\n", encoding="utf-8")
    left = {**record, "state": "starting", "pid": 2**22 + 7, "stopped_at": None}
    if asked == "no":
        left["booted_at"] = None
    elif asked == "not said":
        del left["booted_at"]
    path.write_text(json.dumps(left), encoding="utf-8")
    w.write_spec(table=cloud_table(max_cost=20.0))
    done = w.sweep()
    assert done.code == 0, done
    (lost,) = [e for e in w.ledger() if e.get("ended") == "lost"]
    assert (lost["charge"] > 0) == charged, lost


def test_the_record_says_a_machine_was_not_asked_for_yet(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table())
    seen: list[Any] = []

    def look(self: Any, *_: Any, **__: Any) -> Any:
        seen.append(w.record())
        raise KeyboardInterrupt

    w.mp.setattr(cloud_module()._Software, "start_cluster", look)
    asked = cloud_module()._Software.cli

    def cli(self: Any, url: str, *words: str, **options: Any) -> Any:
        if words[0] == "settings":
            seen.append(w.record())
        return asked(self, url, *words, **options)

    w.mp.setattr(cloud_module()._Software, "cli", cli)
    assert w.sweep().code == 130
    before, after = seen
    assert before["booted_at"] is None and after["booted_at"] is not None
