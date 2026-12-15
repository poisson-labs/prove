"""A Modal sweep whose container runs another Poisson Prove version is refused in one sentence.

This machine sends each batch to the container as a tuple both sides must read the same way. A
container that imports a Poisson Prove of its own (one the image installed) ahead of the copy
this machine sends reads it by another version's rules. Before the check, what came back was the
container's traceback as an errored row for every conversation of the batch, retried first, such
as ``capture payload has unknown field(s)`` for a ``[capture]`` table with
``max_observation_bytes = "none"``; or nothing at all where the two versions happened to agree.

Nothing here touches the network: ``run_modal`` runs against a stand-in ``modal`` module whose
``map`` calls the container's function in this process, with the version the test gives it.
"""

from __future__ import annotations

import contextlib
import importlib.machinery
import sys
import types
from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

import poisson_prove
import poisson_prove.cli as cli
import poisson_prove.executor_modal as executor_modal
from poisson_prove.capture import CaptureSpec
from poisson_prove.episode import Episode
from poisson_prove.executor import plan
from poisson_prove.executor_modal import (
    ImageSpec,
    ModalBackendError,
    ModalOptions,
    ModalTarget,
    run_modal,
    worker_batch,
)
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store

HOST = poisson_prove.__version__
OTHER = "0.0.1"
CELLS = ({"x": 0.1}, {"x": 0.2})
REPLICATES = 4
TOTAL = len(CELLS) * REPLICATES
BATCH = 3
TARGET = f"{__name__}:rollout"


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    return Episode(outcome="resolved", t=1.0, horizon=10.0)


def container_before_the_check(item: Any) -> Any:
    """The function body of a container from before the version check: it reads a batch as six
    values and answers with three."""
    k, jobs, import_path, episode_timeout, capture, chaos = item
    return k, worker_batch(jobs, import_path, episode_timeout, capture=capture, chaos=chaos), None


class Function:
    """``app.function(...)(fn)``. ``map`` runs the container's function in this process, as the
    version ``world.container`` says it is, and hands back what it raises as a value, as Modal
    does under ``return_exceptions=True``."""

    def __init__(self, fn: Any, world: World) -> None:
        self.fn = fn
        self.world = world

    def map(self, items: Any, **kwargs: Any) -> Iterator[Any]:
        self.world.map_calls += 1
        for item in list(items):
            self.world.items.append(item)
            with self.world.inside_the_container():
                try:
                    out = (self.world.body or self.fn)(item)
                except Exception as exc:  # noqa: BLE001 - returned as a value, as Modal does
                    out = exc
            yield out


class Image:
    def pip_install(self, *args: Any, **kwargs: Any) -> Image:
        return self

    def add_local_python_source(self, *args: Any, **kwargs: Any) -> Image:
        return self


class World(types.ModuleType):
    """The ``modal`` module ``run_modal`` imports, and the container it reaches."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__("modal")
        self.__spec__ = importlib.machinery.ModuleSpec("modal", None)  # so it reads as installed
        self.monkeypatch = monkeypatch
        self.container: str | None = None  # the container's version; None is this machine's
        self.capture_fields: tuple[str, ...] | None = None  # the fields that version reads
        self.body: Any = None  # a container function other than this version's
        self.map_calls = 0
        self.items: list[Any] = []
        self.Image = types.SimpleNamespace(debian_slim=lambda **kwargs: Image())
        self.Secret = types.SimpleNamespace(from_name=lambda name: name)

    def App(self, name: str) -> Any:
        world = self
        return types.SimpleNamespace(
            function=lambda **kwargs: lambda fn: Function(fn, world),
            run=contextlib.nullcontext,
        )

    @contextlib.contextmanager
    def inside_the_container(self) -> Iterator[None]:
        with self.monkeypatch.context() as patch:
            if self.container is not None:
                patch.setattr(poisson_prove, "__version__", self.container)
            if self.capture_fields is not None:
                patch.setattr(executor_modal, "_CAPTURE_FIELDS", self.capture_fields)
            yield


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    fake = World(monkeypatch)
    monkeypatch.setitem(sys.modules, "modal", fake)
    return fake


def sweep(tmp_path: Path, *, capture: CaptureSpec | None = None, retries: int = 2) -> tuple[Any, Store]:
    store = Store(tmp_path / "store")
    spec = SweepSpec.build(
        [dict(c) for c in CELLS], replicates=REPLICATES, target_id="t@test", t_unit="steps",
        **({} if capture is None else {"capture": capture}),
    )
    p = plan(spec, store, backend="modal", run_salt="salt")
    return p, store


def run(p: Any, store: Store, retries: int = 2) -> Any:
    options = ModalOptions(batch_size=BATCH, episode_timeout=None, infra_retries=retries)
    return run_modal(p, ModalTarget(import_path=TARGET, image=ImageSpec()), store, options=options)


def refusal_of(p: Any, store: Store) -> str:
    with pytest.raises(ModalBackendError) as caught:
        run(p, store)
    return str(caught.value)


def test_a_container_at_the_same_version_runs_the_sweep(tmp_path: Path, world: World) -> None:
    p, store = sweep(tmp_path)
    summary = run(p, store)
    assert summary.complete is True and summary.n_ok == TOTAL and summary.n_errored == 0
    assert world.map_calls == 1


def test_a_container_at_another_version_is_refused_naming_both_versions(
    tmp_path: Path, world: World
) -> None:
    world.container = OTHER
    p, store = sweep(tmp_path)
    said = refusal_of(p, store)
    assert HOST in said and OTHER in said, said
    assert "this machine" in said and "container" in said, said
    assert "\n" not in said and "Traceback" not in said, said


def test_the_refusal_says_what_to_do(tmp_path: Path, world: World) -> None:
    world.container = OTHER
    p, store = sweep(tmp_path)
    said = refusal_of(p, store)
    assert "[modal.image]" in said and "Dockerfile" in said, said
    assert f"poisson-prove=={HOST}" in said, said


def test_a_mismatch_stores_no_row_and_is_not_tried_again(tmp_path: Path, world: World) -> None:
    world.container = OTHER
    p, store = sweep(tmp_path)
    refusal_of(p, store)
    assert store.count(p.run_id) == 0
    assert world.map_calls == 1, "a version mismatch was retried as if the batch had been lost"


def test_a_none_cap_read_by_another_versions_fields_is_the_same_refusal_not_a_traceback(
    tmp_path: Path, world: World
) -> None:
    """The case as it was met: ``max_observation_bytes = "none"`` crossing to a container whose
    version reads other capture fields. Each conversation used to come back as an errored row
    holding the container's traceback."""
    world.container = OTHER
    world.capture_fields = ("instrument", "content", "max_observation_bytes")
    p, store = sweep(tmp_path, capture=CaptureSpec(max_observation_bytes=None))
    said = refusal_of(p, store)
    assert HOST in said and OTHER in said, said
    assert "capture payload" not in said and "Traceback" not in said, said
    assert store.count(p.run_id) == 0


def test_a_container_from_before_the_check_is_refused_naming_this_version(
    tmp_path: Path, world: World
) -> None:
    world.body = container_before_the_check
    p, store = sweep(tmp_path)
    said = refusal_of(p, store)
    assert HOST in said and "older" in said, said
    assert "too many values" not in said and "\n" not in said, said
    assert store.count(p.run_id) == 0 and world.map_calls == 1


def test_this_container_still_answers_a_machine_from_before_the_check(tmp_path: Path) -> None:
    """A machine on an older version sends six values and reads three back; it gets them."""
    p, _ = sweep(tmp_path)
    jobs = [(dict(q.config), q.seed, i, q.config_hash, q.replicate_index) for i, q in enumerate(p.pairs)]
    out = executor_modal._container_batch((4, jobs[:BATCH], TARGET, None, None, None))
    assert len(out) == 3 and out[0] == 4 and out[2] is None, out
    assert [r["outcome"] for r in out[1]] == ["resolved"] * BATCH


def test_another_failure_inside_the_container_is_still_a_failed_batch(
    tmp_path: Path, world: World
) -> None:
    """A batch that fails for its own reason at the same version is retried and stored as
    errored rows, as before: only a version mismatch is a refusal."""

    def dies(item: Any) -> Any:
        raise ValueError("the container ran out of memory")

    world.body = dies
    p, store = sweep(tmp_path)
    summary = run(p, store, retries=1)
    assert world.map_calls == 2
    assert summary.n_errored > 0 and summary.n_ok == 0


SPEC_FILE = f"""
target = "{TARGET}"
target_id = "t@test"
t_unit = "steps"
replicates = 4

[axes.x]
type = "continuous"
values = [0.1, 0.2]

[modal]
batch_size = 3
max_cost = 100.0
est_seconds_per_episode = 0.5
"""


def test_the_sweep_command_prints_one_error_line_with_both_versions(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.container = OTHER
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "sweep.toml").write_text(SPEC_FILE, encoding="utf-8")
    out, err = StringIO(), StringIO()
    code = cli.main(
        ["--store", str(tmp_path / "runs"), "sweep", str(tmp_path / "sweep.toml"),
         "--backend", "modal", "--yes", "--max-mde", "1"],
        stdout=out, stderr=err, stdin=StringIO(),
    )
    errors = [line for line in err.getvalue().splitlines() if line.startswith("error:")]
    assert code != 0 and len(errors) == 1, (code, err.getvalue())
    assert HOST in errors[0] and OTHER in errors[0], errors
    assert "unexpected failure" not in errors[0] and "Traceback" not in err.getvalue(), err.getvalue()
