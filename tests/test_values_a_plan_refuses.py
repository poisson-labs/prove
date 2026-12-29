"""A value a sweep cannot run with is refused when the sweep is planned.

An ``--episode-timeout`` of ``nan`` or ``inf`` ran with no limit at all, so the rollout that hangs,
which is what the option is for, held up the sweep for ever. In ``[modal.image]``,
``pip = "openai"`` was read as six packages of one letter and ``gpu = 123`` was sent as it was, and in
``[cloud]`` ``packages = "agent"`` was read as five packages. Each is now refused with exit 1 and one line that names the key and what it takes, and never repeats a
value of the image's lists: a requirement can hold a token.

Modal is a stand-in here, signed in and never called, and the cloud is the fakes of
``rb_cloud_support.py``.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import core
from poisson_prove.cli import main
from poisson_prove.executor import ExecutorError, plan, run_local
from poisson_prove.executor_modal import ImageSpec
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_rb_cloud_readiness import install_modal

MOCK = "poisson_prove.examples.mock_agent:rollout"
SPEC = f"""\
target = "{MOCK}"
target_id = "sized"
t_unit = "tool_calls"
replicates = 2

[axes.task_id]
type = "categorical"
values = ["search"]

[axes.tool_fail_rate]
type = "continuous"
values = [0.3]
"""
MODAL = "\n[modal]\nconcurrency = 1\n\n[modal.image]\n"

Command = Callable[..., tuple[int, str, str]]


@pytest.fixture
def command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Command:
    """``poisson-prove`` in this process, from a folder that holds only a sweep spec."""
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)

    def run(*argv: str, spec: str = SPEC) -> tuple[int, str, str]:
        (tmp_path / "prove.toml").write_text(spec, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        code = main(["sweep", "--max-mde", "1", *argv], stdout=out, stderr=err, stdin=io.StringIO())
        assert not (tmp_path / "prove-runs").exists() or code == 0, "a refused sweep left a store"
        return code, out.getvalue(), err.getvalue()

    return run


def refusal(done: tuple[int, str, str]) -> str:
    """The one ``error:`` line of a sweep refused with exit 1 that printed no plan."""
    code, out, err = done
    assert code == 1 and out == "", done
    [line] = [line for line in err.splitlines() if line.startswith("error: ")]
    return line.removeprefix("error: ")


# ---------- the options of a sweep on this machine ----------


@pytest.mark.parametrize("how", ["--dry-run", "--yes"])
@pytest.mark.parametrize("given", ["nan", "inf"])
def test_an_episode_timeout_that_is_not_finite_is_refused(command: Command, given: str, how: str) -> None:
    said = refusal(command(how, "--episode-timeout", given))
    assert said == f"episode_timeout must be a finite number, got {given}"


@pytest.mark.parametrize(
    ("option", "given", "takes"),
    [
        ("episode_timeout", True, "a number"),
        ("episode_timeout", "30", "a number"),
        ("episode_timeout", float("inf"), "a finite number"),
        ("batch_size", True, "a whole number"),
        ("batch_size", 2.5, "a whole number"),
        ("max_rollouts", True, "a whole number"),
        ("max_rollouts", 1.5, "a whole number"),
    ],
)
def test_a_value_of_the_wrong_kind_is_refused_from_python(
    command: Command, tmp_path: Path, option: str, given: Any, takes: str
) -> None:
    """By the plan, and by ``run_local`` called on its own, before a run is made. A refusal quotes
    with double quotes only."""
    said = f"{option} must be {takes}, got {given!r}"
    spec_file = tmp_path / "prove.toml"
    spec_file.write_text(SPEC, encoding="utf-8")
    store = core.open_store(tmp_path / "prove-runs")
    with pytest.raises(core.Refusal) as refused:
        core.plan(core.read_spec(spec_file), store=store, overrides={"max_mde": 1, option: given})
    assert str(refused.value) == said.replace("'", '"')
    runs = Store(tmp_path / "direct")
    p = plan(SweepSpec.build([{"x": 1}], target_id="t", t_unit="steps", replicates=2), runs)
    with pytest.raises(ExecutorError) as raised:
        run_local(p, lambda cfg, seed: pytest.fail("a refused sweep called the rollout"), runs, **{option: given})
    assert str(raised.value) == said and runs.runs() == []


# ---------- [modal.image] ----------


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ('pip = "openai"', "pip must be a list of requirements, got str"),
        ("pip = [1]", "pip[0] must be text, got int"),
        ('pip = ["httpx", ["openai"]]', "pip[1] must be text, got list"),
        ('pip = {openai = ">=2.20"}', "pip must be a list of requirements, got dict"),
        ("pip = 3", "pip must be a list of requirements, got int"),
        ('apt = "git"', "apt must be a list of packages, got str"),
        ("apt = [true]", "apt[0] must be text, got bool"),
        ('local_packages = "agent"', "local_packages must be a list of package names, got str"),
        ("local_packages = [1.5]", "local_packages[0] must be text, got float"),
        ("gpu = 123", 'gpu must be a GPU type such as "A10G", got int'),
        ('gpu = ["A10G"]', 'gpu must be a GPU type such as "A10G", got list'),
        ("dockerfile = 3", "dockerfile must be a path, got int"),
    ],
)
def test_an_image_value_of_the_wrong_kind_is_refused_by_its_key(
    command: Command, monkeypatch: pytest.MonkeyPatch, line: str, said: str
) -> None:
    install_modal(monkeypatch, "ak-stand-in")
    done = command("--dry-run", "--backend", "modal", spec=f"{SPEC}{MODAL}{line}\n")
    assert refusal(done) == f"[modal.image]: {said}"


def test_a_refused_requirement_is_never_repeated_and_a_good_image_still_plans(
    command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A requirement can be an address with a token in it. What the image took before it takes now:
    lists, and any run of names from Python."""
    install_modal(monkeypatch, "ak-stand-in")
    address = "git+https://token-of-mine@example.invalid/agent.git"
    code, out, err = command("--dry-run", "--backend", "modal", spec=f'{SPEC}{MODAL}pip = "{address}"\n')
    assert code == 1 and "token-of-mine" not in out + err, (code, out, err)
    good = 'python = "3.12"\npip = ["openai>=2.20"]\napt = ["git"]\nlocal_packages = ["agent"]\ngpu = "A10G"\n'
    code, out, err = command("--dry-run", "--backend", "modal", spec=f"{SPEC}{MODAL}{good}")
    assert code == 0 and " 1 pip " in out and "A10G" in out, (code, out, err)
    assert ImageSpec(pip=(name for name in ("a", "b")), apt={"git"}).to_dict()["pip"] == ["a", "b"]


# ---------- [cloud] ----------


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool(1)
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ('packages = "bu_targets"', "packages must be a list of package names, got str"),
        ("packages = [1]", "packages[0] must be text, got int"),
        ("packages = {bu_targets = true}", "packages must be a list of package names, got dict"),
        ("packages = 3", "packages must be a list of package names, got int"),
    ],
)
def test_cloud_packages_of_the_wrong_kind_are_refused_by_their_key(w: CloudWorld, line: str, said: str) -> None:
    w.write_spec(table=cloud_table(packages=None), extra=f"{line}\n")
    done = w.sweep("--dry-run", yes=False)
    assert refusal((done.code, done.out, done.err)) == f"[cloud] in prove.toml: {said}"
    assert w.runs() == []
