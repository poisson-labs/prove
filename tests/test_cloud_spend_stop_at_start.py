"""A cloud sweep whose spend stop has already passed at its start, or by the time the job's
launcher starts.

The sweep sets the spend stop's deadline to the moment before the cluster boots when ``stop_cost``
does not cover the boot and idle allowances (``executor_cloud``: ``start + max(0, ...)``). With
``boot_minutes`` 0 and ``idle_minutes`` 2 the allowance is 120 seconds of the node's price, so any
``stop_cost`` under that puts the deadline at the start, and no node is asked for. A deadline that
passes between the last node's start and the launcher's is the launcher's to find.

The launcher must report that as the spend stop it is: verdict ``stopped``, ``stopped_by``
``stop_cost``, exit 3, the run partial with what it holds, and the cluster stopped. Reported any
other way (the launcher exiting before it says why) the sweep reads it as a refused run and
prints ``failed``.

Runs on the cloud test world (``rb_cloud_support``): no cloud, no Burla, no network.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from rb_cloud_support import MACHINE, CloudWorld, Pool, cloud_module, cloud_table, world

from poisson_prove import _prices_cloud
from poisson_prove.store import Store

#: Each under the 120 seconds of allowance at the node's price, so the deadline is the start.
STOPS = [0.001, 0.0156]


@pytest.fixture(scope="module")
def pool() -> Any:
    shared = Pool(2)
    yield shared
    shared.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


def allowance_cost() -> float:
    """What the boot and idle allowances of ``cloud_table`` cost on its one node."""
    table = cloud_table()
    row = _prices_cloud.price(table["provider"], table["region"], MACHINE)
    assert row is not None, (table["region"], MACHINE)
    seconds = (table["boot_minutes"] + table["idle_minutes"]) * 60
    return table["nodes"] * row.usd_per_node_hour * seconds / 3600


def spend_stop_at_start(w: CloudWorld, stop_cost: float, *args: str) -> Any:
    assert stop_cost < allowance_cost(), (stop_cost, allowance_cost())
    w.write_spec(
        table=cloud_table(stop_cost=stop_cost, max_cost=0.02, est_seconds_per_episode=0.01),
        cells=("a", "b"),
        replicates=4,
    )
    return w.sweep(*args, target="bu_targets.cloud:slow")


def run_folders(w: CloudWorld) -> list[str]:
    return [p.name for p in w.store.iterdir() if p.is_dir() and not p.name.startswith(".")]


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


@pytest.mark.parametrize("stop_cost", STOPS)
def test_a_spend_stop_already_past_when_the_launcher_starts_exits_3_stopped_by_stop_cost(
    w: CloudWorld, stop_cost: float
) -> None:
    done = spend_stop_at_start(w, stop_cost, "--json")
    assert done.code == 3, done
    doc = json.loads(done.out)
    assert (doc["verdict"], doc["stopped_by"]) == ("stopped", "stop_cost"), doc
    assert "LauncherExited" not in done.err, done
    assert "signal" not in doc and "call" not in doc, sorted(doc)
    (run,) = run_folders(w)
    assert doc["run_id"] == run and doc["status"] == "partial", doc
    assert doc["rows"] == Store(w.store).count(run), doc
    assert len(done.errors) == 1 and "next:" not in done.err, done
    assert ended_clean(w) == [], done


@pytest.mark.parametrize("stop_cost", STOPS)
def test_a_spend_stop_already_past_when_the_launcher_starts_prints_stopped_without_json(
    w: CloudWorld, stop_cost: float
) -> None:
    done = spend_stop_at_start(w, stop_cost)
    assert done.code == 3, done
    assert "LauncherExited" not in done.err, done
    verdicts = [
        line.split("  ")[0]
        for line in done.out.splitlines()
        if line.startswith(("stopped  ", "failed  ", "done  "))
    ]
    assert verdicts == ["stopped"], done
    assert ended_clean(w) == [], done


@pytest.mark.parametrize("args", [("--json",), ()], ids=["json", "text"])
def test_a_spend_stop_that_passes_between_the_boot_and_the_launcher_is_told_as_the_stop(
    w: CloudWorld, args: tuple[str, ...]
) -> None:
    """The nodes started inside the stop, and the stop passed before the launcher began."""
    start_nodes = cloud_module()._start_nodes  # noqa: SLF001
    launched: list[list[str]] = []
    launcher = cloud_module()._launcher_argv  # noqa: SLF001

    def until_the_stop(*given: Any) -> Any:
        *head, deadline, on_cluster = given
        answer = start_nodes(*head, deadline + 60, on_cluster)
        time.sleep(max(0.0, deadline - time.time()) + 0.1)
        return answer

    def noted() -> list[str]:
        launched.append(launcher())
        return launched[-1]

    w.mp.setattr(cloud_module(), "_start_nodes", until_the_stop)
    w.mp.setattr(cloud_module(), "_launcher_argv", noted)
    # Ten seconds past the allowance: long enough to reach the boot, whose own wait is then held.
    stop = allowance_cost() * (120 + 10) / 120
    w.write_spec(
        table=cloud_table(stop_cost=stop, max_cost=1.0, est_seconds_per_episode=0.01),
        cells=("a", "b"),
        replicates=4,
    )
    done = w.sweep(*args, target="bu_targets.cloud:slow")
    assert done.code == 3, done
    assert len(launched) == 1, launched
    assert "LauncherExited" not in done.err and len(done.errors) == 1, done
    if args:
        doc = json.loads(done.out)
        assert (doc["verdict"], doc["stopped_by"], doc["rows"]) == ("stopped", "stop_cost", 0), doc
        assert doc["cluster"]["nodes"] == 1, doc
    else:
        assert "\nstopped  " in "\n" + done.out and "\nfailed  " not in done.out, done
    assert ended_clean(w) == [], done
