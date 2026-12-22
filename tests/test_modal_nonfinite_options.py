"""A number that is not finite, in ``[modal]`` or in the options that override it, is refused
when the sweep is planned.

``nan`` compares false with everything, so a check written ``value < 0`` or
``estimate > max_cost`` lets it through: an estimate of ``nan`` passed any cap, a cap of ``nan``
held nothing, and a timeout of ``nan`` reached the container. ``inf`` is a cap that holds nothing
and a timeout that never ends. ``[cloud]`` refuses both; these tests hold ``[modal]`` to the same.

No Modal account is touched: the runner is driven through an in-process mapper, and the command
line runs beside a stand-in ``modal`` package that writes down every name of it reached.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.executor_modal as executor_modal
from poisson_prove import _where
from poisson_prove.episode import Episode
from poisson_prove.executor import ExecutorError, plan
from poisson_prove.executor_modal import Job, ModalOptions, Result, run_with_mapper, worker_batch
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store

NAN = float("nan")
INF = float("inf")
NOT_FINITE = [pytest.param(NAN, id="nan"), pytest.param(INF, id="inf")]
NUMBERS = ("max_cost", "est_seconds_per_episode", "episode_timeout")
PATH = f"{__name__}:rollout"


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    return Episode(outcome="survived", t=1.0, horizon=1.0)


class CountingMapper:
    def __init__(self) -> None:
        self.batches = 0

    def __call__(self, batches: Sequence[Sequence[Job]]) -> Iterator[tuple[int, list[Result]]]:
        for index, jobs in enumerate(batches):
            self.batches += 1
            yield index, worker_batch(jobs, PATH, None)


def _plan(tmp_path: Path) -> tuple[Any, Store]:
    spec = SweepSpec.build([{"x": 0.1}, {"x": 0.2}], replicates=3, target_id="t", t_unit="steps")
    store = Store(tmp_path / "store")
    return plan(spec, store, backend="modal"), store


# ---------- the option checks ----------


@pytest.mark.parametrize("value", NOT_FINITE)
@pytest.mark.parametrize("key", NUMBERS)
def test_a_modal_table_value_that_is_not_finite_is_the_wrong_kind(key: str, value: float) -> None:
    said = executor_modal.wrong_types({key: value})
    assert said is not None and key in said and "finite" in said, said


@pytest.mark.parametrize("key", NUMBERS)
def test_a_finite_modal_table_value_is_still_the_right_kind(key: str) -> None:
    assert executor_modal.wrong_types({key: 1.5}) is None
    assert executor_modal.wrong_types({key: 2}) is None


@pytest.mark.parametrize("value", NOT_FINITE)
@pytest.mark.parametrize("key", NUMBERS)
def test_the_runner_refuses_an_option_that_is_not_finite_before_the_mapper_is_called(
    tmp_path: Path, key: str, value: float
) -> None:
    p, store = _plan(tmp_path)
    mapper = CountingMapper()
    options = ModalOptions(**{"est_seconds_per_episode": 60.0, key: value})
    with pytest.raises(ExecutorError) as refused:
        run_with_mapper(p, mapper, store, options=options)
    assert key in str(refused.value) and "finite" in str(refused.value), refused.value
    assert mapper.batches == 0 and store.runs() == []


@pytest.mark.parametrize(
    "key", ["concurrency", "batch_size", "infra_retries", "max_rollouts", *NUMBERS]
)
def test_the_runner_refuses_a_boolean_where_a_number_goes(tmp_path: Path, key: str) -> None:
    p, store = _plan(tmp_path)
    mapper = CountingMapper()
    with pytest.raises(ExecutorError) as refused:
        run_with_mapper(p, mapper, store, options=ModalOptions(**{key: True}))
    assert key in str(refused.value), refused.value
    assert mapper.batches == 0 and store.runs() == []


def test_a_cap_that_is_not_a_number_does_not_let_an_estimate_through(tmp_path: Path) -> None:
    """The case the cap exists for: the estimate is above any cap that holds, and the run starts
    only because the comparison with ``nan`` is false."""
    p, store = _plan(tmp_path)
    for options in (
        ModalOptions(max_cost=NAN, est_seconds_per_episode=60.0),
        ModalOptions(max_cost=1e-7, est_seconds_per_episode=NAN),
    ):
        mapper = CountingMapper()
        with pytest.raises(ExecutorError):
            run_with_mapper(p, mapper, store, options=options)
        assert mapper.batches == 0


@pytest.mark.parametrize("value", NOT_FINITE)
def test_the_worker_refuses_a_timeout_that_is_not_finite(value: float) -> None:
    job: Job = ({"x": 0.1}, 1, 0, "hash", 0)
    with pytest.raises(ValueError, match="episode_timeout"):
        worker_batch([job], PATH, value)


def test_the_outer_timeout_of_every_accepted_option_is_a_whole_number_of_seconds() -> None:
    for timeout in (None, 0.5, 300.0, 1e9):
        seconds = executor_modal._outer_timeout(ModalOptions(episode_timeout=timeout))
        assert isinstance(seconds, int) and seconds >= 1


# ---------- the command line ----------


RECORDING_MODAL = """\
from pathlib import Path

__version__ = "99.0.0"


class StandInUsed(AttributeError):
    pass


def __getattr__(name):
    if not name.startswith("__"):
        with open(Path(__file__).resolve().parents[1] / "modal-reached.txt", "a", encoding="utf-8") as fh:
            fh.write(name + "\\n")
    raise StandInUsed(f"the stand-in modal package was used: modal.{name}")
"""

SPEC = (
    'target = "nf_target:rollout"\ntarget_id = "nf"\nt_unit = "steps"\nreplicates = 8\n\n'
    '[axes.cell]\ntype = "categorical"\nvalues = ["a", "b"]\n'
)

TARGET = (
    "from poisson_prove.episode import Episode\n\n\n"
    "def rollout(cfg, seed):\n"
    '    return Episode(outcome="survived", t=1.0, horizon=1.0)\n'
)


class Scene:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.work = root / "work"
        self.home = root / "home"
        self.fake = root / "fake-modal"
        self.store = root / "runs"
        for folder in (self.work, self.home, self.fake / "modal", self.work / "nf_target"):
            folder.mkdir(parents=True)
        (self.fake / "modal" / "__init__.py").write_text(RECORDING_MODAL, encoding="utf-8")
        (self.work / "nf_target" / "__init__.py").write_text(TARGET, encoding="utf-8")
        self.spec = self.work / "prove.toml"
        self.spec.write_text(SPEC, encoding="utf-8")

    @property
    def reached(self) -> str:
        path = self.fake / "modal-reached.txt"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def prove(self, *argv: str) -> Any:
        import test_pf1_look as pf1

        return pf1.prove(
            ["--store", str(self.store), *argv],
            home=self.home,
            cwd=self.work,
            paths=(self.work, self.fake),
        )

    def sweep(self, *argv: str) -> Any:
        return self.prove("sweep", "--backend", "modal", "--max-mde", "0.9", *argv)


@pytest.fixture
def scene(tmp_path: Path) -> Scene:
    return Scene(tmp_path)


OPTIONS = [
    pytest.param(
        ("--max-cost", "0.0000001", "--est-seconds", "nan"),
        "est_seconds_per_episode",
        id="est-seconds-nan",
    ),
    pytest.param(
        ("--max-cost", "5", "--est-seconds", "inf"), "est_seconds_per_episode", id="est-seconds-inf"
    ),
    pytest.param(("--max-cost", "nan", "--est-seconds", "60"), "max_cost", id="max-cost-nan"),
    pytest.param(("--max-cost", "inf", "--est-seconds", "60"), "max_cost", id="max-cost-inf"),
    pytest.param(("--episode-timeout", "nan"), "episode_timeout", id="episode-timeout-nan"),
    pytest.param(("--episode-timeout", "inf"), "episode_timeout", id="episode-timeout-inf"),
]


@pytest.mark.parametrize("mode", ["--dry-run", "--yes"])
@pytest.mark.parametrize(("options", "named"), OPTIONS)
def test_a_modal_sweep_refuses_an_option_that_is_not_finite(
    scene: Scene, mode: str, options: tuple[str, ...], named: str
) -> None:
    done = scene.sweep(mode, *options)
    assert done.code == 1, (done.code, done.err)
    assert named in done.err and "finite" in done.err, done.err
    assert "unexpected failure" not in done.err and "nan" not in done.out.lower(), (
        done.out,
        done.err,
    )
    assert scene.reached == "" and not scene.store.exists()


def test_the_control_a_finite_cap_and_estimate_still_plan(scene: Scene) -> None:
    done = scene.sweep("--dry-run", "--max-cost", "5", "--est-seconds", "60")
    assert done.code == 0, done.err
    assert scene.reached == ""


@pytest.mark.parametrize(
    "line",
    ["max_cost = nan", "max_cost = inf", "est_seconds_per_episode = nan", "episode_timeout = inf"],
)
def test_a_modal_sweep_refuses_a_table_value_that_is_not_finite(scene: Scene, line: str) -> None:
    scene.spec.write_text(SPEC + f"\n[modal]\n{line}\n", encoding="utf-8")
    done = scene.sweep("--dry-run", "--est-seconds", "60")
    assert done.code == 1, (done.code, done.err)
    assert "[modal]" in done.err and line.split(" = ")[0] in done.err and "finite" in done.err, (
        done.err
    )
    assert "unexpected failure" not in done.err


@pytest.mark.parametrize("amount", ["inf", "nan", "-inf"])
def test_where_modal_refuses_a_cap_that_is_not_finite(scene: Scene, amount: str) -> None:
    before = scene.spec.read_text(encoding="utf-8")
    done = scene.prove("where", "modal", "--yes", "--max-cost", amount)
    assert done.code == 2, (done.code, done.err)
    assert "--max-cost" in done.err and "unexpected failure" not in done.err, done.err
    assert scene.spec.read_text(encoding="utf-8") == before


def test_the_where_table_text_refuses_a_number_that_is_not_finite() -> None:
    for value in (NAN, INF):
        with pytest.raises(_where.WhereError):
            _where.table("modal", {"max_cost": value})
    assert math.isfinite(5.0) and "max_cost = 5.0" in _where.table("modal", {"max_cost": 5.0})
