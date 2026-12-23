"""On Windows a cloud sweep is refused before anything else, also when it is the spec that chooses
the cloud. ``--backend cloud`` was the only way in that was checked: a spec with a ``[cloud]``
table and no flag planned, rehearsed the rollout and then failed inside, and ``where`` and the
terminal app called it ready.

No command here passes ``--backend``. Windows is ``os.name`` read as ``nt``, as
``test_rb_cloud_readiness.py`` has it; the cloud is the fakes of ``rb_cloud_support.py``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

import poisson_prove.executor_cloud as ec
from poisson_prove import _where, core
from poisson_prove.executor import plan
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_rb_cloud_readiness import simulate_windows

SENTENCE = (
    "your cloud account is not available on Windows yet; run the sweep from macOS or Linux"
)
COUNTED = """
import os, uuid
from poisson_prove.episode import Episode


def rollout(cfg, seed):
    open(os.path.join({calls!r}, uuid.uuid4().hex), "w").close()
    return Episode(outcome="survived", t=1.0, horizon=10.0)
"""


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            (tmp_path / "calls").mkdir()
            package = tmp_path / "pkgs" / "win_agent"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text(
                COUNTED.format(calls=str(tmp_path / "calls")), encoding="utf-8"
            )
            monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
            made.write_spec(table=cloud_table(packages=["win_agent"]), target="win_agent:rollout")
            with monkeypatch.context() as inner:
                simulate_windows(inner)
                yield made
    finally:
        pool.stop()


def untouched(w: CloudWorld) -> None:
    assert list((w.root / "calls").iterdir()) == [], "the rollout was called"
    assert w.aws_calls() == [] and w.software_starts() == [], (w.aws_calls(), w.software_starts())
    assert w.ledger() == [] and w.records() == {} and not w.store.exists()


@pytest.mark.parametrize("mode", ["--dry-run", "--yes"])
def test_a_sweep_of_a_cloud_spec_is_refused_with_the_flags_sentence(w: CloudWorld, mode: str) -> None:
    done = w.run("sweep", "prove.toml", "--max-mde", "1", mode)
    assert done.code == 1 and done.out == "" and done.errors == [f"error: {SENTENCE}"], done
    untouched(w)
    flagged = w.run("sweep", "prove.toml", "--max-mde", "1", mode, "--backend", "cloud")
    assert (flagged.code, flagged.err) == (done.code, done.err)


def test_windows_is_said_before_what_else_is_wrong(w: CloudWorld) -> None:
    """A target that is not there, a flag the cloud does not take and a table with a key missing
    would each be refused; none can be put right into a sweep that runs here."""
    w.write_spec(table=cloud_table(nodes=None), target="win_not_there:rollout")
    done = w.run("sweep", "prove.toml", "--dry-run", "--concurrency", "2")
    assert done.code == 1 and done.errors == [f"error: {SENTENCE}"], done
    untouched(w)


def test_a_dry_runs_document_says_it_is_about_the_setup(w: CloudWorld) -> None:
    done = w.run("sweep", "prove.toml", "--max-mde", "1", "--dry-run", "--json")
    document = json.loads(done.out)
    assert done.code == 1 and document["verdict"] == "refused" and document["reason"] == "setup"
    assert document["sentence"] == SENTENCE


def test_the_python_plan_is_refused(w: CloudWorld) -> None:
    with pytest.raises(core.Refusal) as refused:
        core.plan(
            core.read_spec("prove.toml"), store=core.open_store(str(w.store), verb="sweep"),
            overrides={"max_mde": 1.0},
        )
    assert str(refused.value) == SENTENCE
    untouched(w)


def test_run_cloud_is_refused(w: CloudWorld) -> None:
    store = Store(w.store)
    p = plan(SweepSpec.load("prove.toml"), store, backend="cloud", import_path="win_agent:rollout")
    options = ec.CloudOptions(**cloud_table(packages=["win_agent"]))
    with pytest.raises(ec.CloudRefusal) as refused:
        ec.run_cloud(p, "win_agent:rollout", store, options=options, account="603052864933")
    assert str(refused.value) == SENTENCE
    assert w.software_starts() == [] and w.ledger() == [] and w.records() == {}


def test_where_does_not_say_ready(w: CloudWorld) -> None:
    done = w.run("where")
    assert done.code == 0 and "ready" not in done.out.replace("not ready", ""), done
    assert f"not ready: {SENTENCE}" in done.out, done
    document = json.loads(w.run("where", "--json").out)
    assert document["ready"] is False, document
    untouched(w)


def test_the_apps_page_does_not_say_ready(w: CloudWorld) -> None:
    kind, answers = _where.current("prove.toml")
    found = _where.ready(kind, answers)
    assert _where.sentence(kind, answers, list(found.checks)).endswith(f"not ready: {SENTENCE}")
    untouched(w)


def test_a_trial_call_of_a_cloud_spec_still_runs_here(w: CloudWorld) -> None:
    """``sweep --try`` makes its one call on this machine whatever the spec says."""
    done = w.run("sweep", "prove.toml", "--max-mde", "1", "--try", "--yes")
    assert done.code == 0, done
    assert len(list((w.root / "calls").iterdir())) == 1
