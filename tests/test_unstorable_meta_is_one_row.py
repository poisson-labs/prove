"""A rollout whose ``meta`` cannot be stored costs its own row and nothing else.

``meta`` is stored as JSON. A rollout that returned an Episode with a ``datetime`` in it was
counted as a good row, and the write of its batch then raised: every other row of the batch was
lost and the sweep ended. That one rollout is now an errored row that says what could not be
stored, and the sweep goes on: on this machine, in a process of its own under
``episode_timeout``, in a Modal container and on a cloud worker.

What decides is what the store itself takes, so a NumPy number or array, which it stores as plain
JSON, is as good as before, and so is a value it stores that cannot be sent from one process to
another. An outcome of a text type of the agent's own is stored, and sent, as the text it is. ``sweep --try`` decides by the same. The trace in ``meta["trace"]`` is judged with it where the run keeps it,
and not where ``retain_traces_for`` leaves it out.

Nothing here reaches Modal, a cloud or a model: a container is the function Prove ships, handed
its batch and handing back its answer as bytes, and the cloud is the fakes of
``rb_cloud_support.py``.
"""

from __future__ import annotations

import collections
import datetime
import io
import itertools
import json
import pickle
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import poisson_prove.executor_modal as em
from isolated_support import FORK_AVAILABLE, isolated
from poisson_prove import trace
from poisson_prove.capture import CaptureSpec
from poisson_prove.cli import main
from poisson_prove.episode import Episode
from poisson_prove.executor import plan, run_local
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_refused_fault_on_a_worker import Remote as Interpreter

CASES = 8
BAD = 3
KIND = "MetaNotSerializable"
SAID = f"{KIND}: the rollout returned an Episode whose meta cannot be stored: "
_N = itertools.count()


def _itself() -> dict[str, Any]:
    loop: dict[str, Any] = {}
    loop["again"] = loop
    return loop


#: What ``meta["at"]`` holds in the one bad case, and how the row's error names it.
UNSTORABLE: dict[str, tuple[Any, str]] = {
    "datetime": (datetime.datetime(2026, 1, 2), "unserializable value at meta.at: datetime"),
    "set": ({1, 2}, "unserializable value at meta.at: set"),
    "nested": ({"a": [{"b": b"raw"}]}, "unserializable value at meta.at.a[0].b: bytes"),
    "key": ({7: "seven"}, "non-string key at meta.at: 7"),
    "function": (lambda: None, "unserializable value at meta.at: function"),
    "numpy-date": (np.datetime64("2026-01-02"), "meta.at: "),
    "itself": (_itself(), "meta.at: "),
}


def rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """Good in every case but one, whose ``meta`` holds what the condition names."""
    if cfg["case"] == BAD:
        return Episode(outcome="solved", t=1, horizon=10, meta={"case": BAD, "at": UNSTORABLE[cfg["holds"]][0]})
    meta = {"case": cfg["case"], "count": np.int64(cfg["case"]), "scores": np.array([0.5, 1.0])}
    return Episode(outcome="solved", t=1, horizon=10, meta=meta)


def spec_of(holds: str, capture: CaptureSpec | None = None) -> SweepSpec:
    return SweepSpec.build(
        [{"case": case, "holds": holds} for case in range(CASES)],
        target_id="t@v0", t_unit="steps", replicates=1, capture=capture,
    )


def rows_of(store: Store, run_id: str) -> dict[int, tuple[str | None, str | None, dict[str, Any]]]:
    """Each case's outcome, error and ``meta``, as stored."""
    found = {}
    for row in store.read(run_id).itertuples():
        error = row.error if isinstance(row.error, str) else None
        found[row.config["case"]] = (row.outcome if error is None else None, error, dict(row.meta))
    return found


def one_errored_row(rows: Mapping[int, tuple[str | None, str | None, dict[str, Any]]], why: str) -> None:
    """Every case is stored; the bad one is an error that says why, the others are whole."""
    assert sorted(rows) == list(range(CASES))
    outcome, error, meta = rows[BAD]
    assert outcome is None and error is not None and error.startswith(SAID) and why in error, error
    assert "\n" not in error and "at" not in meta, rows[BAD]
    for case in set(rows) - {BAD}:
        assert rows[case] == ("solved", None, {"case": case, "count": case, "scores": [0.5, 1.0]}), rows[case]


# ---------- on this machine ----------


@pytest.mark.parametrize("holds", UNSTORABLE)
@pytest.mark.parametrize(
    "timeout", [None, pytest.param(30.0, marks=pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork"))],
    ids=["in-process", "episode-timeout"],
)
def test_on_this_machine_it_is_one_errored_row(tmp_path: Path, holds: str, timeout: float | None) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec_of(holds), store)
    summary = run_local(p, rollout, store, episode_timeout=timeout)
    assert (summary.n_ok, summary.n_errored, summary.n_timeout) == (CASES - 1, 1, 0)
    assert summary.complete and store.manifest(p.run_id).status == "complete"
    one_errored_row(rows_of(store, p.run_id), UNSTORABLE[holds][1])


# ---------- a meta the store takes and a process cannot send ----------


def counted(cfg: Mapping[str, Any], seed: int) -> Episode:
    """A dict that counts from a function: plain JSON to the store, and not to be pickled."""
    words: collections.defaultdict[str, int] = collections.defaultdict(lambda: 0)
    words["seen"] += cfg["case"]
    return Episode(outcome="solved", t=1, horizon=10, meta={"case": cfg["case"], "words": words})


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
def test_a_meta_that_cannot_be_pickled_is_stored_the_same_with_and_without_a_timeout(tmp_path: Path) -> None:
    found = []
    for timeout in (None, 30.0):
        store = Store(tmp_path / f"store-{timeout}")
        p = plan(spec_of("nothing"), store)
        run_local(p, counted, store, episode_timeout=timeout)
        found.append(rows_of(store, p.run_id))
    without, under = found
    assert without == {case: ("solved", None, {"case": case, "words": {"seen": case}}) for case in range(CASES)}
    assert under == without


def counted_in_the_trace(cfg: Mapping[str, Any], seed: int) -> Episode:
    with trace.collect() as collected:
        with trace.record("tool", "count") as step:
            step.output = collections.defaultdict(lambda: 0, {"seen": cfg["case"]})
    return Episode(outcome="solved", t=1, horizon=10, meta={"trace": collected.trace.to_dict()})


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-process", "episode-timeout"])
def test_a_trace_that_cannot_be_pickled_is_stored(tmp_path: Path, timeout: float | None) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec_of("nothing"), store)
    summary = run_local(p, counted_in_the_trace, store, episode_timeout=timeout)
    assert (summary.n_ok, summary.n_errored) == (CASES, 0)
    rows = rows_of(store, p.run_id)
    assert [rows[case][2]["trace"]["spans"][0]["output"] for case in range(CASES)] == [
        {"seen": case} for case in range(CASES)
    ]


# ---------- an outcome of the agent's own text type ----------


def labelled(cfg: Mapping[str, Any], seed: int) -> Episode:
    """An outcome of a class made inside the rollout, which no other process can read. It prints
    itself in words of its own, and those are not what is stored."""

    class Label(str):
        def __str__(self) -> str:
            return f"Label.{super().__str__()}"

    return Episode(outcome=Label("solved"), t=1, horizon=10, meta={"case": cfg["case"]})


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-process", "episode-timeout"])
def test_an_outcome_of_a_text_type_of_the_agents_own_is_stored_as_the_text_it_is(
    tmp_path: Path, timeout: float | None
) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec_of("nothing"), store)
    summary = run_local(p, labelled, store, episode_timeout=timeout)
    assert (summary.n_ok, summary.n_errored) == (CASES, 0), store.read(p.run_id)["error"][0]
    assert rows_of(store, p.run_id) == {case: ("solved", None, {"case": case}) for case in range(CASES)}


OWN_WORDS = """
import enum

from poisson_prove.episode import Episode


class Kind(str, enum.Enum):
    GOOD = "good"


def rollout(cfg, seed):
    return Episode(outcome=Kind.GOOD, t=1, horizon=10, meta={"case": cfg["case"], "kind": Kind.GOOD})
"""


def test_a_word_of_the_agents_own_class_comes_back_from_a_container_as_the_text_it_is(tmp_path: Path) -> None:
    """In the outcome and in ``meta``. This machine has no such module to read the class from; the
    container does."""
    name = f"unstorable_meta_words_{next(_N)}"
    package = tmp_path / "pkgs" / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(OWN_WORDS, encoding="utf-8")
    target = f"{name}:rollout"
    store, remote = Store(tmp_path / "store"), Interpreter(tmp_path / "pkgs")
    p = plan(spec_of("nothing"), store, backend="modal", import_path=target)
    options = em.ModalOptions(batch_size=CASES, infra_retries=0)
    summary = em.run_with_mapper(p, em._ModalMapper(remote, target, None), store, options=options)
    assert (summary.n_ok, summary.n_errored) == (CASES, 0), store.read(p.run_id)["error"][0]
    assert all((row[0], row[2]["kind"]) == ("good", "good") for row in rows_of(store, p.run_id).values())


# ---------- a trace that holds one ----------


def traced(cfg: Mapping[str, Any], seed: int) -> Episode:
    """A tool step whose output, kept in the rollout's own trace, cannot be stored in one case."""
    with trace.collect() as collected:
        with trace.record("tool", "look_up") as step:
            step.output = UNSTORABLE[cfg["holds"]][0] if cfg["case"] == BAD else "noon"
    meta = {"case": cfg["case"], "trace": collected.trace.to_dict()}
    return Episode(outcome="solved", t=1, horizon=10, meta=meta)


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-process", "episode-timeout"])
@pytest.mark.parametrize("holds", ["datetime", "function"])
def test_a_trace_that_cannot_be_stored_costs_its_own_row_too(
    tmp_path: Path, holds: str, timeout: float | None
) -> None:
    store = Store(tmp_path / "store")
    p = plan(spec_of(holds), store)
    summary = run_local(p, traced, store, episode_timeout=timeout)
    assert summary.complete and (summary.n_ok, summary.n_errored) == (CASES - 1, 1)
    rows = rows_of(store, p.run_id)
    kind = UNSTORABLE[holds][1].rpartition(" ")[2]
    assert rows[BAD][:2] == (None, f"{SAID}unserializable value at meta.trace.spans[0].output: {kind}")
    assert all(row[0] == "solved" and row[2]["trace"]["spans"] for case, row in rows.items() if case != BAD)


def bad_twice(cfg: Mapping[str, Any], seed: int) -> Episode:
    """In one case neither ``meta`` nor the trace beside it can be stored, or the trace can and cannot
    be sent from one process to another."""
    if cfg["case"] != BAD:
        return rollout(cfg, seed)
    held = {"function": lambda: None, "nothing": collections.defaultdict(lambda: 0, {"seen": BAD})}
    with trace.collect() as collected:
        with trace.record("tool", "look_up") as step:
            step.output = held[cfg["holds"]]
    at = UNSTORABLE["datetime"][0]
    return Episode(outcome="solved", t=1, horizon=10, meta={"at": at, "trace": collected.trace.to_dict()})


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-process", "episode-timeout"])
@pytest.mark.parametrize("holds", ["function", "nothing"], ids=["trace-not-storable", "trace-storable"])
def test_a_meta_that_cannot_be_stored_gives_its_reason_beside_a_trace_that_cannot_be_sent(
    tmp_path: Path, holds: str, timeout: float | None
) -> None:
    """The row says the same with a timeout as without one, and keeps the trace where it can be stored."""
    store = Store(tmp_path / "store")
    p = plan(spec_of(holds), store)
    summary = run_local(p, bad_twice, store, episode_timeout=timeout)
    assert summary.complete and (summary.n_ok, summary.n_errored) == (CASES - 1, 1)
    rows = rows_of(store, p.run_id)
    one_errored_row(rows, UNSTORABLE["datetime"][1])
    kept = [span["output"] for span in rows[BAD][2].get("trace", {}).get("spans", [])]
    assert kept == ([] if holds == "function" else [{"seen": BAD}]), rows[BAD]


@pytest.mark.parametrize(("kept", "errored"), [(("solved",), 1), (("lost",), 0)], ids=["kept", "left-out"])
def test_a_trace_the_run_does_not_keep_is_not_judged(tmp_path: Path, kept: tuple[str, ...], errored: int) -> None:
    store = Store(tmp_path / "store")
    configs = [{"case": case, "holds": "datetime"} for case in range(CASES)]
    spec = SweepSpec.build(configs, target_id="t@v0", t_unit="steps", replicates=1, retain_traces_for=kept)
    summary = run_local(plan(spec, store), traced, store)
    assert summary.complete and (summary.n_ok, summary.n_errored) == (CASES - errored, errored)


# ---------- the command, and a captured trace ----------


def test_the_command_ends_well_and_inspect_finds_the_row_by_its_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = f"unstorable_meta_agent_{next(_N)}"
    (tmp_path / f"{name}.py").write_text(
        "import datetime\n\nfrom poisson_prove import Episode\n\n\n"
        "def rollout(cfg, seed):\n"
        f"    at = datetime.datetime(2026, 1, 2) if cfg['case'] == {BAD} else 'noon'\n"
        "    return Episode(outcome='solved', t=1, horizon=10, meta={'at': at})\n",
        encoding="utf-8",
    )
    (tmp_path / "prove.toml").write_text(
        f'target = "{name}:rollout"\ntarget_id = "t@v0"\nt_unit = "steps"\nreplicates = 1\n\n'
        f'[axes.case]\ntype = "categorical"\nvalues = {list(range(CASES))}\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for variable in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE"):
        monkeypatch.delenv(variable, raising=False)
    out, err = io.StringIO(), io.StringIO()
    code = main(["sweep", "--yes", "--max-mde", "1", "--json"], stdout=out, stderr=err, stdin=io.StringIO())
    assert code == 0, (out.getvalue(), err.getvalue())
    done = json.loads(out.getvalue())
    assert (done["status"], done["with_outcome"], done["no_outcome"]) == ("complete", CASES - 1, 1), done
    out = io.StringIO()
    code = main(["inspect", "latest", "--event", KIND, "--json"], stdout=out, stderr=err, stdin=io.StringIO())
    assert code == 0, err.getvalue()
    assert [e["config"]["case"] for e in json.loads(out.getvalue())["episodes"]] == [BAD], out.getvalue()


@pytest.mark.parametrize(
    ("held", "stored"),
    [
        ("np.int64(3)", True),
        ("np.array([0.5, 1.0])", True),
        ("{7: 'seven'}", False),
        ("datetime.datetime(2026, 1, 2)", False),
    ],
    ids=["numpy-number", "numpy-array", "whole-number-key", "datetime"],
)
def test_a_trial_call_takes_and_refuses_what_the_sweep_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: str, stored: bool
) -> None:
    name = f"unstorable_meta_agent_{next(_N)}"
    (tmp_path / f"{name}.py").write_text(
        "import datetime\n\nimport numpy as np\n\nfrom poisson_prove import Episode\n\n\n"
        f"def rollout(cfg, seed):\n    return Episode(outcome='solved', t=1, horizon=10, meta={{'at': {held}}})\n",
        encoding="utf-8",
    )
    (tmp_path / "prove.toml").write_text(
        f'target = "{name}:rollout"\ntarget_id = "t@v0"\nt_unit = "steps"\nreplicates = 2\n\n'
        '[axes.case]\ntype = "categorical"\nvalues = [1]\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    for variable in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE"):
        monkeypatch.delenv(variable, raising=False)

    def sweep(*more: str) -> tuple[int, dict[str, Any]]:
        out, err = io.StringIO(), io.StringIO()
        code = main(["sweep", "--yes", "--json", *more], stdout=out, stderr=err, stdin=io.StringIO())
        return code, json.loads(out.getvalue())

    store = Store(tmp_path / "prove-runs")
    [row, _] = store.read(sweep("--max-mde", "1")[1]["run_id"]).itertuples()
    code, tried = sweep("--try", "--config", '{"case": 1}', "--seed", "1")
    if stored:
        assert row.outcome == "solved" and (code, tried["verdict"]) == (0, "ok"), (row, code, tried)
        assert tried["try"]["meta"] == dict(row.meta)
    else:
        assert (code, tried["verdict"]) == (1, "failed") and tried["call"]["ended"] == "unstorable", (row, tried)
        assert row.error == f"{KIND}: {tried['sentence']}"


def test_a_trial_call_is_not_misled_by_a_file_named_like_a_standard_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent's own ``calendar.py`` beside the spec: Prove's part of the trial, which loads more
    than the agent does, takes the standard library's."""
    name = f"unstorable_meta_agent_{next(_N)}"
    (tmp_path / "calendar.py").write_text("raise RuntimeError('the wrong calendar')\n", encoding="utf-8")
    (tmp_path / f"{name}.py").write_text(
        "from poisson_prove import Episode\n\n\n"
        "def rollout(cfg, seed):\n    return Episode(outcome='solved', t=1, horizon=10)\n",
        encoding="utf-8",
    )
    (tmp_path / "prove.toml").write_text(
        f'target = "{name}:rollout"\ntarget_id = "t@v0"\nt_unit = "steps"\nreplicates = 2\n\n'
        '[axes.case]\ntype = "categorical"\nvalues = [1]\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    out, err = io.StringIO(), io.StringIO()
    argv = ["sweep", "--try", "--yes", "--json", "--config", '{"case": 1}', "--seed", "1"]
    code = main(argv, stdout=out, stderr=err, stdin=io.StringIO())
    assert (code, json.loads(out.getvalue())["verdict"]) == (0, "ok"), err.getvalue()


def _captured(root: str, timeout: float | None) -> list[tuple[str | None, list[str]]]:
    """A sweep under ``[capture]`` whose bad rollout made a span: each row's error and span names."""
    from opentelemetry.trace import get_tracer

    def spanned(cfg: Mapping[str, Any], seed: int) -> Episode:
        with get_tracer("test").start_as_current_span(f"step {cfg['case']}"):
            return rollout(cfg, seed)

    store = Store(Path(root))
    p = plan(spec_of("datetime", CaptureSpec(max_observation_bytes=1000)), store)
    run_local(p, spanned, store, episode_timeout=timeout)
    return [
        (error, [span["name"] for span in meta.get("trace", {}).get("spans", [])])
        for _, (_, error, meta) in sorted(rows_of(store, p.run_id).items())
    ]


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-process", "episode-timeout"])
def test_the_errored_row_keeps_the_trace_the_rollout_made(tmp_path: Path, timeout: float | None) -> None:
    pytest.importorskip("opentelemetry.sdk", reason="the trace is made with the OpenTelemetry SDK")
    rows = isolated(_captured, str(tmp_path / "store"), timeout)
    assert [spans for _, spans in rows] == [[f"step {case}"] for case in range(CASES)], rows
    assert [case for case, (error, _) in enumerate(rows) if error is not None] == [BAD], rows
    assert str(rows[BAD][0]).startswith(SAID), rows[BAD]


# ---------- in a Modal container ----------


class Remote:
    """What ``app.function(...)`` hands back: ``map`` runs each input through the function a
    container runs. The batch and the answer cross as bytes, as they do on Modal."""

    def __init__(self) -> None:
        self.inputs = 0

    def map(self, items: Any, **_: Any) -> Iterator[Any]:
        for item in items:
            self.inputs += 1
            yield pickle.loads(pickle.dumps(em._container_batch(pickle.loads(pickle.dumps(item)))))


def _on_modal(root: str, holds: str, timeout: float | None, function: str = "rollout") -> tuple[Any, ...]:
    target = f"{__name__}:{function}"
    store, remote = Store(Path(root)), Remote()
    p = plan(spec_of(holds), store, backend="modal", import_path=target)
    options = em.ModalOptions(batch_size=4, infra_retries=2, episode_timeout=timeout)
    summary = em.run_with_mapper(p, em._ModalMapper(remote, target, timeout), store, options=options)
    return remote.inputs, summary.n_ok, summary.n_errored, summary.n_infra_failed, rows_of(store, p.run_id)


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
@pytest.mark.parametrize("timeout", [None, 30.0], ids=["in-the-container", "episode-timeout"])
@pytest.mark.parametrize("holds", ["datetime", "function"])
def test_in_a_modal_container_it_is_one_errored_row(tmp_path: Path, holds: str, timeout: float | None) -> None:
    """Two batches of four, each sent once: a batch is not run again for a row that errored."""
    inputs, n_ok, n_errored, n_infra, rows = isolated(_on_modal, str(tmp_path / "store"), holds, timeout)
    assert (inputs, n_ok, n_errored, n_infra) == (2, CASES - 1, 1, 0)
    one_errored_row(rows, UNSTORABLE[holds][1])


@pytest.mark.skipif(not FORK_AVAILABLE, reason="needs fork")
def test_a_trace_from_a_modal_container_costs_its_own_row_too(tmp_path: Path) -> None:
    """It crosses as it is, and is judged on this machine, which knows what the run keeps."""
    inputs, n_ok, n_errored, n_infra, rows = isolated(
        _on_modal, str(tmp_path / "store"), "datetime", None, "traced"
    )
    assert (inputs, n_ok, n_errored, n_infra) == (2, CASES - 1, 1, 0)
    assert rows[BAD][1] == f"{SAID}unserializable value at meta.trace.spans[0].output: datetime"


# ---------- on a cloud account ----------

CLOUD_AGENT = """
import collections
import datetime

from poisson_prove.episode import Episode


def rollout(cfg, seed):
    at = {"date": datetime.datetime(2026, 1, 2), "function": lambda: None}.get(cfg["cell"], "noon")
    words = collections.defaultdict(lambda: 0, {"seen": 1}) if cfg["cell"] == "counted" else {}
    return Episode(outcome="solved", t=1.0, horizon=10.0, meta={"at": at, "words": words})
"""


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool(1)  # one worker, so the batches run in order
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
            yield made
    finally:
        pool.stop()


def test_on_a_cloud_worker_it_is_one_errored_row(w: CloudWorld) -> None:
    """Four conditions in one batch: the good one, and one whose ``meta`` the store takes and the
    worker's reply cannot carry, are stored beside the two that cannot be."""
    name = f"unstorable_meta_cloud_{next(_N)}"
    package = w.root / "pkgs" / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(CLOUD_AGENT, encoding="utf-8")
    w.write_spec(table=cloud_table(packages=[name], batch_size=4), replicates=1,
                 cells=("good", "date", "function", "counted"))
    try:
        done = w.sweep(target=f"{name}:rollout")
        assert done.code == 0, done
        [run] = w.runs()
        store = Store(w.store)
        rows = {row.config["cell"]: row for row in store.read(run["run_id"]).itertuples()}
        assert run["status"] == "complete" and sorted(rows) == ["counted", "date", "function", "good"]
        assert rows["good"].outcome == "solved" and rows["good"].meta["at"] == "noon"
        assert rows["counted"].outcome == "solved" and rows["counted"].meta["words"] == {"seen": 1}
        assert rows["date"].error == f"{SAID}unserializable value at meta.at: datetime"
        assert rows["function"].error == f"{SAID}unserializable value at meta.at: function"
        assert w.not_terminated() == [], "the cluster was left running"
    finally:
        sys.modules.pop(name, None)
