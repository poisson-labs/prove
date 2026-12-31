"""Planning a sweep on a cloud account does not call the rollout.

The plan imports the target from the unpacked bundle in the worker's view (an interpreter of its
own, the bundle and the venv's packages on its path, an empty environment, connections off this
machine refused) and checks it takes ``(cfg, seed)``. Job 0 is run in both views, and the two
compared, only once the sweep is confirmed, before a node is started or the ledger written.

Each rollout here writes one file per call, so "not called" is counted, not inferred.

- **n1** ``--dry-run`` calls nothing, and its ``Worker view:`` line does not say job 0 was run
- **n2** a sweep refused at the cap calls nothing
- **n3** a sweep the power check refuses calls nothing
- **n4** a sweep declined at the question calls nothing
- **n5** a confirmed sweep runs job 0 twice before anything is started, then the sweep
- **n6** a confirmed sweep whose job 0 differs between the views is refused after those two calls,
  with nothing started, written or stored
- **n7** a target that does not import in the worker's view is refused at the plan, uncalled
- **n8** a target that a call with ``(cfg, seed)`` does not fit in the worker's view is refused, uncalled
- **n9** a target whose import connects off this machine is refused, and nothing is connected to
"""

from __future__ import annotations

import contextlib
import io
import itertools
import subprocess
import textwrap
from collections.abc import Iterator
from pathlib import Path
import pytest
from rb_cloud_support import CloudWorld, Done, Pool, cloud_table, world

import poisson_prove.executor_cloud as ec
from poisson_prove import cli

_N = itertools.count()

HEAD = """
import os, uuid
from typing import Any

from poisson_prove.episode import Episode

MARKERS = {markers!r}


def _mark() -> None:
    with open(os.path.join(MARKERS, uuid.uuid4().hex), "w") as fh:
        fh.write("called")
"""

PLAIN = """
def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

DRIFTS = """
def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    seen = os.environ.get("NC_DRIFT_MARKER", "absent-in-the-worker-view")
    return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"seen": seen})
"""

#: The same, and an error in every view for as long as the file ``fails`` is beside its marks.
FAILS_THEN_DRIFTS = """
def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    if os.path.exists(os.path.join(os.path.dirname(MARKERS), "fails")):
        raise RuntimeError("not yet")
    seen = os.environ.get("NC_DRIFT_MARKER", "absent-in-the-worker-view")
    return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"seen": seen})
"""

HOST_ONLY = """
if "NC_HOST_ONLY" not in os.environ:
    raise ImportError("imports only where NC_HOST_ONLY is set")


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

ONE_PARAMETER = """
def rollout(cfg: dict[str, Any]) -> Episode:
    _mark()
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

OTHER_NAMES = """
def rollout(config: dict[str, Any], _seed: int) -> Episode:
    _mark()
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

SEED_FIRST = """
def rollout(seed: int, cfg: dict[str, Any]) -> Episode:
    _mark()
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

SHORT_WRAPPER = """
import functools


def _agent(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    return Episode(outcome="survived", t=1.0, horizon=10.0)


@functools.wraps(_agent)
def rollout(cfg: dict[str, Any]) -> Episode:
    return _agent(cfg, 0)
"""

# 192.0.2.1 is TEST-NET-1 (RFC 5737), which routes nowhere; the plan refuses before a packet is sent.
CONNECTS = """
import socket

socket.create_connection(("192.0.2.1", 9), timeout=1)


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""


class Terminal(io.StringIO):
    """Typed answers on a stdin that says it is a terminal, so the question after the plan is asked."""

    def isatty(self) -> bool:
        return True


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
            yield made
    finally:
        pool.stop()


def target(w: CloudWorld, body: str) -> tuple[Path, str]:
    """A package under a name of its own: this process keeps an imported package, so a second
    one under the same name would bundle the first."""
    name = f"nc_target_{next(_N)}"
    markers = w.root / "markers"
    markers.mkdir(exist_ok=True)
    package = w.root / "pkgs" / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        textwrap.dedent(HEAD.format(markers=str(markers))) + textwrap.dedent(body), encoding="utf-8"
    )
    return markers, name


def calls(markers: Path) -> int:
    return len(list(markers.iterdir()))


def nothing_started(w: CloudWorld) -> None:
    assert w.heads() == [] and w.instances() == [], (w.heads(), w.instances())
    assert "cluster start" not in w.timeline() and "job" not in w.timeline(), w.timeline()
    assert w.ledger() == [] and w.runs() == [], (w.ledger(), w.runs())


def test_n1_a_dry_run_calls_nothing(w: CloudWorld) -> None:
    markers, name = target(w, PLAIN)
    w.write_spec(table=cloud_table(packages=[name]))
    done = w.sweep("--dry-run", target=f"{name}:rollout")
    assert done.code == 0, done
    assert calls(markers) == 0
    line = next(
        line.strip() for line in done.out.splitlines() if line.strip().startswith("Worker view:")
    )
    assert "imports" in line and "matches" not in line, line
    nothing_started(w)


def test_n2_a_sweep_refused_at_the_cap_calls_nothing(w: CloudWorld) -> None:
    markers, name = target(w, PLAIN)
    w.write_spec(table=cloud_table(packages=[name], stop_cost=0.001, max_cost=0.001))
    done = w.sweep(target=f"{name}:rollout")
    assert done.code == 1, done
    assert calls(markers) == 0
    nothing_started(w)


def test_n3_a_sweep_the_power_check_refuses_calls_nothing(w: CloudWorld) -> None:
    markers, name = target(w, PLAIN)
    w.write_spec(table=cloud_table(packages=[name]))
    done = w.run("sweep", w.spec.name, "--target", f"{name}:rollout", "--backend", "cloud", "--yes")
    assert done.code == 1, done
    assert calls(markers) == 0
    nothing_started(w)


def test_n4_a_sweep_declined_at_the_question_calls_nothing(w: CloudWorld) -> None:
    markers, name = target(w, PLAIN)
    w.write_spec(table=cloud_table(packages=[name]))
    out, err = io.StringIO(), io.StringIO()
    argv = w.argv(
        "sweep", w.spec.name, "--target", f"{name}:rollout", "--backend", "cloud", "--max-mde", "1"
    )
    code = cli.main(argv, stdout=out, stderr=err, stdin=Terminal("n\n"))
    assert code == 1, (out.getvalue(), err.getvalue())
    assert "Proceed?" in err.getvalue() and "nothing was run" in err.getvalue(), err.getvalue()
    assert calls(markers) == 0
    nothing_started(w)


def test_n5_a_confirmed_sweep_rehearses_job_0_and_then_runs(w: CloudWorld) -> None:
    markers, name = target(w, PLAIN)
    w.write_spec(table=cloud_table(packages=[name], rehearsal="compare"))
    done: Done = w.sweep(target=f"{name}:rollout")
    assert done.code == 0, done
    stored = sum(int(run["rows"]) for run in w.runs())
    assert stored > 0
    # Job 0 in each of the two views, then every rollout of the sweep.
    assert calls(markers) == 2 + stored


def test_n6_a_confirmed_sweep_whose_job_0_differs_is_refused_with_nothing_started(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NC_DRIFT_MARKER", "host-value-9d2a")
    markers, name = target(w, DRIFTS)
    w.write_spec(table=cloud_table(packages=[name], rehearsal="compare"))
    dry = w.sweep("--dry-run", target=f"{name}:rollout")
    assert dry.code == 0 and calls(markers) == 0, dry
    done = w.sweep(target=f"{name}:rollout")
    assert done.code == 1, done
    assert "host-value-9d2a" in done.err and "absent-in-the-worker-view" in done.err, done.err
    assert calls(markers) == 2
    nothing_started(w)


def test_n6_a_resume_whose_job_0_differs_is_refused_with_nothing_of_the_resume_written(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A resumed run is already in the store. The rehearsal still comes before anything of the
    resume is written, so a job 0 that differs is a refusal (exit 1, nothing on stdout) and not a
    run that stopped (exit 3, a document, lines added to the run's log).

    The first sweep's rollout stores an error: a run that holds a worker's outcome is resumed with
    no rehearsal."""
    markers, name = target(w, FAILS_THEN_DRIFTS)
    fails = markers.parent / "fails"
    fails.touch()
    w.write_spec(table=cloud_table(packages=[name], rehearsal="compare"))
    first = w.sweep("--max-rollouts", "1", target=f"{name}:rollout")
    (run,) = w.runs()
    assert int(run["rows"]) >= 1 and run["status"] == "partial", (first, run)
    log = w.store / str(run["run_id"]) / "events.jsonl"
    fails.unlink()
    before, called, started = log.read_bytes(), calls(markers), w.timeline()
    monkeypatch.setenv("NC_DRIFT_MARKER", "host-value-9d2a")
    done = w.sweep("--resume", "--json", target=f"{name}:rollout")
    assert done.code == 1, done
    assert done.out == "", done.out
    assert "job 0 differs" in done.err and "host-value-9d2a" in done.err, done.err
    assert log.read_bytes() == before
    assert calls(markers) == called + 2
    assert w.timeline() == started, w.timeline()
    assert [int(r["rows"]) for r in w.runs()] == [int(run["rows"])]


def test_n6_a_rehearsal_that_runs_past_its_limit_is_refused(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Job 0 that does not come back in a view within the limit is a refusal Prove names (exit 1),
    as an import that does not come back is, and not an unexpected failure (exit 3)."""
    markers, name = target(w, PLAIN)
    w.write_spec(table=cloud_table(packages=[name], rehearsal="compare"))
    real = ec._session.run

    def slow(argv: list[str], **kwargs: object) -> object:
        if ec._REHEARSAL in argv:
            raise subprocess.TimeoutExpired(argv, 600)
        return real(argv, **kwargs)

    monkeypatch.setattr(ec._session, "run", slow)
    done = w.sweep("--json", target=f"{name}:rollout")
    assert done.code == 1, done
    assert done.out == "", done.out
    assert "the rehearsal of job 0 in this machine's view took over 600 s" in done.err, done.err
    assert calls(markers) == 0
    nothing_started(w)


EXITS = """
import sys


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    sys.exit(1)
"""

ENDS_ITS_PROCESS = """
def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    os._exit(7)
"""


@pytest.mark.parametrize(
    ("body", "opening"),
    [(EXITS, "job 0 does not run in this machine's view"),
     (ENDS_ITS_PROCESS, "the rehearsal of job 0 in this machine's view failed to run")],
    ids=["sys.exit", "os._exit"],
)
def test_n6_each_way_the_first_rollout_ends_the_rehearsal_has_its_own_refusal(
    w: CloudWorld, body: str, opening: str
) -> None:
    """How the ``error:`` line starts says what happened: a ``sys.exit`` in the first rollout is
    a call that raised out of the rollout; a process that ended without a reply failed to run."""
    markers, name = target(w, body)
    w.write_spec(table=cloud_table(packages=[name], rehearsal="compare"))
    done = w.sweep("--json", target=f"{name}:rollout")
    assert done.code == 1, done
    assert done.out == "", done.out
    assert any(line.startswith(f"error: {opening}") for line in done.errors), done.err
    assert calls(markers) == 1
    nothing_started(w)


RAISES = """
def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    raise RuntimeError("boom")
"""

NEEDS_A_MODULE_THE_BUNDLE_LACKS = """
def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    import {extra}

    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

RAISES_IN_THE_WORKERS_VIEW = """
def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    if "NC_HOST_ONLY" not in os.environ:
        raise RuntimeError("only where NC_HOST_ONLY is set")
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""

EXITS_IN_THE_WORKERS_VIEW = """
import sys


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    _mark()
    if "NC_HOST_ONLY" not in os.environ:
        sys.exit(1)
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""


def test_n6_the_same_error_in_both_views_is_a_result_and_the_sweep_is_not_refused(w: CloudWorld) -> None:
    """An error the rollout raises is a result like any other: the same one in both views is no
    difference, so the rehearsal passes and the sweep goes on to its nodes."""
    markers, name = target(w, RAISES)
    w.write_spec(table=cloud_table(packages=[name]))
    done = w.sweep(target=f"{name}:rollout")
    assert not any(line.startswith(("error: job 0", "error: the rehearsal")) for line in done.errors), done.err
    assert "cluster start" in w.timeline(), w.timeline()
    assert calls(markers) > 2


def test_n6_an_error_in_one_view_only_is_a_difference(w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """An Episode here and an error in the worker's view are two results that differ."""
    monkeypatch.setenv("NC_HOST_ONLY", "1")
    markers, name = target(w, RAISES_IN_THE_WORKERS_VIEW)
    w.write_spec(table=cloud_table(packages=[name]))
    done = w.sweep(target=f"{name}:rollout")
    assert done.code == 1, done
    assert any(line.startswith("error: job 0 differs between this machine and the worker's view")
               for line in done.errors), done.err
    assert calls(markers) == 2
    nothing_started(w)


def test_n6_a_module_the_bundle_lacks_is_refused_before_any_call(w: CloudWorld) -> None:
    """A module this machine has and the bundle lacks, imported inside the rollout, is found
    by reading the target, before the sweep is confirmed: no call, no rehearsal."""
    extra = f"nc_extra_{next(_N)}"
    (w.root / "pkgs" / extra).mkdir(parents=True)
    (w.root / "pkgs" / extra / "__init__.py").write_text("", encoding="utf-8")
    markers, name = target(w, NEEDS_A_MODULE_THE_BUNDLE_LACKS.format(extra=extra))
    w.write_spec(table=cloud_table(packages=[name]))
    done = w.sweep(target=f"{name}:rollout")
    assert done.code == 1, done
    assert any(line.startswith(f"error: the bundle does not carry {extra}") for line in done.errors), done.err
    assert calls(markers) == 0
    nothing_started(w)


def test_n6_a_first_rollout_that_exits_in_the_workers_view_only_does_not_run_there(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both calls were made, stdout is empty and the line does not start ``job 0 differs``: the
    refusal after two calls that names the view the call did not run in."""
    monkeypatch.setenv("NC_HOST_ONLY", "1")
    markers, name = target(w, EXITS_IN_THE_WORKERS_VIEW)
    w.write_spec(table=cloud_table(packages=[name], rehearsal="compare"))
    done = w.sweep("--json", target=f"{name}:rollout")
    assert done.code == 1, done
    assert done.out == "", done.out
    assert any(line.startswith("error: job 0 does not run in the worker's view") for line in done.errors), done.err
    assert calls(markers) == 2
    nothing_started(w)


def test_n7_a_target_that_does_not_import_in_the_workers_view_is_refused_at_the_plan(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NC_HOST_ONLY", "1")
    markers, name = target(w, HOST_ONLY)
    w.write_spec(table=cloud_table(packages=[name]))
    for flag in (["--dry-run"], []):
        done = w.sweep(*flag, target=f"{name}:rollout")
        assert done.code == 1, (flag, done)
        assert (
            "worker's view" in done.err and "imports only where NC_HOST_ONLY is set" in done.err
        ), done.err
    assert calls(markers) == 0
    nothing_started(w)


def worker_view(w: CloudWorld, body: str) -> tuple[Path, str]:
    markers, name = target(w, body)
    return markers, name


def test_n8_a_target_that_does_not_take_cfg_and_seed_in_the_workers_view_is_refused(
    w: CloudWorld,
) -> None:
    markers, name = worker_view(w, ONE_PARAMETER)
    bundle = ec._build_bundle((name,))
    with pytest.raises(ec.CloudBackendError, match=r"takes \(cfg\).*\(cfg, seed\)"):
        ec._worker_view_import(f"{name}:rollout", bundle)
    assert calls(markers) == 0


@pytest.mark.parametrize(("body", "refused"), [(OTHER_NAMES, None), (SEED_FIRST, r"takes \(seed, cfg\)"), (SHORT_WRAPPER, r"takes \(cfg\)")], ids=["other-names", "seed-first", "short-wrapper"])
def test_a_target_is_called_by_position_so_only_the_order_matters_in_the_workers_view(
    w: CloudWorld, body: str, refused: str | None
) -> None:
    markers, name = worker_view(w, body)
    bundle = ec._build_bundle((name,))
    expected = contextlib.nullcontext() if refused is None else pytest.raises(ec.CloudBackendError, match=refused)
    with expected:
        ec._worker_view_import(f"{name}:rollout", bundle)
    assert calls(markers) == 0


def test_n8_a_target_that_takes_cfg_and_seed_passes(w: CloudWorld) -> None:
    markers, name = worker_view(w, PLAIN)
    ec._worker_view_import(f"{name}:rollout", ec._build_bundle((name,)))
    with pytest.raises(ec.CloudBackendError, match="no callable"):
        ec._worker_view_import(f"{name}:missing", ec._build_bundle((name,)))
    assert calls(markers) == 0


def test_n9_a_target_whose_import_connects_off_this_machine_is_refused(w: CloudWorld) -> None:
    markers, name = worker_view(w, CONNECTS)
    bundle = ec._build_bundle((name,))
    with pytest.raises(ec.CloudBackendError, match=r"tried to connect to 192\.0\.2\.1:9"):
        ec._worker_view_import(f"{name}:rollout", bundle)
    assert calls(markers) == 0
