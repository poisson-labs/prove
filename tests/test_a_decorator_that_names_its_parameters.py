"""A decorated rollout whose decorator names one of its two parameters ``seed`` is read by those.

Prove calls a rollout with its condition and its seed by position, so the order that matters is the
one of the function that is called. A decorator may turn the two round for the function it wraps,
which ``functools.wraps`` shows in its place. One that takes ``*args``, or two names of which none
is ``seed``, says nothing of the order, and the function it wraps is read, as an undecorated one is.
"""

from __future__ import annotations

import contextlib
import functools
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import _signature, cli

MODULE = "deco65_agent"
AGENT = """\
import functools

from poisson_prove import Episode


def _ended(cfg, seed):
    right = isinstance(cfg, dict) and isinstance(seed, int)
    return Episode(outcome="ok" if right else "swapped", t=1, horizon=1)


def cfg_first(cfg, seed):
    return _ended(cfg, seed)


def seed_first(seed, cfg):
    return _ended(cfg, seed)


@functools.wraps(seed_first)
def turned_round(cfg, seed):
    return seed_first(seed, cfg)


@functools.wraps(seed_first)
def turned_round_with_more(cfg, seed, *args, retries=1, **kwargs):
    return seed_first(seed, cfg)


@functools.wraps(seed_first)
def turned_round_by_another_name(config, seed):
    return seed_first(seed, config)


@functools.wraps(cfg_first)
def hands_two_on(a, b):
    return cfg_first(a, b)


@functools.wraps(seed_first)
def hands_a_wrong_order_on(a, b):
    return seed_first(a, b)


@functools.wraps(cfg_first)
def wrong_way(seed, cfg):
    return cfg_first(cfg, seed)


@functools.wraps(cfg_first)
def passes_all_on(*args, **kwargs):
    return cfg_first(*args, **kwargs)


@functools.wraps(seed_first)
def passes_a_wrong_order_on(*args, **kwargs):
    return seed_first(*args, **kwargs)
"""
SPEC = """\
target_id = "agent"
t_unit = "steps"
replicates = 2

[axes.cell]
type = "categorical"
values = ["a"]
"""


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / f"{MODULE}.py").write_text(AGENT, encoding="utf-8")
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def prove(*words: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(words), stdout=out, stderr=err, stdin=io.StringIO())
    return code, out.getvalue(), err.getvalue()


def sweep(name: str, how: str) -> tuple[int, str, str]:
    return prove("sweep", "--max-mde", "1", "--target", f"{MODULE}:{name}", how)


@pytest.mark.parametrize(
    "name", ["turned_round", "turned_round_with_more", "passes_all_on", "hands_two_on"]
)
def test_a_right_order_runs_whatever_the_wrapped_function_calls_its_own(
    here: Path, name: str
) -> None:
    for how in ("--dry-run", "--yes"):
        code, out, err = sweep(name, how)
        assert code == 0, (how, out, err)
        assert f"  target  {MODULE}:{name} (imports, takes cfg and seed)" in out.splitlines(), out
    (run,) = json.loads(prove("runs", "--json")[1])["runs"]
    assert run["outcomes"]["by_name"] == {"ok": 2}, run["outcomes"]


def test_the_condition_may_have_another_name_beside_the_seed(here: Path) -> None:
    code, out, err = sweep("turned_round_by_another_name", "--yes")
    assert code == 0, (out, err)
    shown = "(imports; takes (config, seed), given cfg and seed in that order)"
    assert f"  target  {MODULE}:turned_round_by_another_name {shown}" in out.splitlines(), out
    (run,) = json.loads(prove("runs", "--json")[1])["runs"]
    assert run["outcomes"]["by_name"] == {"ok": 2}, run["outcomes"]


@pytest.mark.parametrize("name", ["wrong_way", "passes_a_wrong_order_on", "hands_a_wrong_order_on"])
def test_a_wrong_order_is_refused_whatever_the_wrapped_function_calls_its_own(
    here: Path, name: str
) -> None:
    for how in ("--dry-run", "--yes"):
        code, out, err = sweep(name, how)
        assert code == 1, (how, out, err)
        assert err.startswith("error: the target takes (seed, cfg); a rollout takes (cfg, seed)"), (
            err
        )
    assert not (here / "prove-runs").exists(), "a refused sweep stored a run"


def _wraps(inner: Callable[..., Any], outer: Callable[..., Any]) -> list[str]:
    made = functools.wraps(inner)(outer)
    seen = _signature.seen(_signature.of(made), _signature.of(made, follow_wrapped=False))
    assert seen is not None
    return [param.name for param in seen]


def test_which_of_the_two_functions_is_read() -> None:
    def inner(seed: int, cfg: dict[str, Any]) -> None: ...

    assert _wraps(inner, lambda cfg, seed: None) == ["cfg", "seed"]
    assert _wraps(inner, lambda cfg, seed, *more: None) == ["cfg", "seed", "more"]
    assert _wraps(inner, lambda *args, **kwargs: None) == ["seed", "cfg"]
    assert _wraps(inner, lambda first, *rest: None) == ["seed", "cfg"]
    # Two names that do not say which is the seed leave the order to the function it wraps.
    assert _wraps(inner, lambda a, b: None) == ["seed", "cfg"]
    assert _wraps(inner, lambda a, b, seed=0: None) == ["seed", "cfg"]
    assert _wraps(inner, lambda config, seed: None) == ["config", "seed"]
    # A call that the decorator's own function does not take is refused for what it takes.
    assert _wraps(inner, lambda cfg: None) == ["cfg"]


def test_a_decorator_that_names_the_seed_is_read_where_the_wrapped_function_cannot_be() -> None:
    called = [_signature.Param(n, "POSITIONAL_OR_KEYWORD", False) for n in ("seed", "cfg")]
    assert _signature.seen(None, called) == called
    stars = [_signature.Param("args", "VAR_POSITIONAL", False)]
    assert _signature.seen(None, stars) is None
    neither = [_signature.Param(n, "POSITIONAL_OR_KEYWORD", False) for n in ("a", "b")]
    assert _signature.seen(None, neither) is None
