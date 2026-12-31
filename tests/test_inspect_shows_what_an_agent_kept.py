"""What ``inspect`` gives of an episode: its ``meta`` in the document, how to record its steps, and no
line for what the run never declared.

**The defects.** ``inspect --json`` left out each episode's ``meta``, which the screen shows. An episode
with no steps printed nothing about them, so nobody learned that they can be recorded. On a run that
declares only its outcomes, lines such as ``declared steps: none`` stood above the answer. And the
document's ``next`` was empty where the screen prints a command.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from lc_support import Result, prove, strict
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration, collect, record

ANSWER = {"answer": "I can't cancel order 7 for Ana.\nSorry.", "model": "m-1", "tokens": {"in": 12}, "run_id": "r-9"}
HOW = "to see what the agent did, record each step with poisson_prove.step, or with a [capture] table"


def _trace() -> dict[str, Any]:
    with collect() as collected, record("tool", "lookup", step_name="lookup"):
        pass
    return dict(collected.trace.to_dict())


def _run(root: Path, metas: list[dict[str, Any]], *, declared: Declaration | None = None, import_path: str | None = "agent:rollout") -> Path:
    """One run whose every episode failed, each with the ``meta`` given."""
    environment: dict[str, Any] = {"sweep": {"configs": [{"case": "a"}]}}
    if import_path is not None:
        environment["import_path"] = import_path
    store = Store(root)
    run = "kept"
    store.create_run(RunManifest(
        target_id="agent", run_id=run, run_salt="s", t_unit="steps", axis_types={"case": "categorical"},
        backend="local", environment=environment, declared=declared,
    ))
    store.append(run, [
        EpisodeRecord(
            run_id=run, config_hash=config_hash({"case": "a"}), config={"case": "a"}, seed=i, replicate_index=i, outcome="fail", t=2.0,
            horizon=10.0, meta=m, confidence=None, error=None, wall_time=0.1, backend_meta={},
        )
        for i, m in enumerate(metas)
    ])
    store.mark_complete(run)
    return root


def _inspect(root: Path, *argv: str) -> Result:
    ran = prove(root, "inspect", "latest", "--event", "fail", *argv)
    assert ran.code == 0, ran
    return ran


# ---------- meta in the document ----------


def test_the_document_has_each_episodes_meta_whole(tmp_path: Path) -> None:
    long = {"note": "x" * 2000}
    traced = {"answer": "yes", "trace": _trace()}
    metas: list[dict[str, Any]] = [ANSWER, {}, long, traced]
    root = _run(tmp_path / "runs", metas)
    document = strict(_inspect(root, "--json").out)
    assert [episode["meta"] for episode in document["episodes"]] == metas
    stored = Store(root).read(document["run_id"]).sort_values("replicate_index")
    assert [episode["meta"] for episode in document["episodes"]] == [dict(meta) for meta in stored["meta"]]
    # The screen cuts a long one, and shows the trace step by step.
    screen = _inspect(root).out
    assert "x" * 2000 not in screen and "x" * 400 in screen


def test_the_episodes_of_the_apps_list_carry_no_meta(tmp_path: Path) -> None:
    from poisson_prove import core

    root = _run(tmp_path / "runs", [ANSWER])
    page = core.episodes(root, "latest", event="fail")
    assert "meta" not in page.payload["episodes"][0]


# ---------- the steps ----------


@pytest.mark.parametrize("declared", [None, Declaration(outcomes=("fail", "ok"))], ids=["nothing declared", "outcomes declared"])
def test_an_episode_with_no_steps_is_followed_by_how_to_record_them_once(declared: Declaration | None, tmp_path: Path) -> None:
    out = _inspect(_run(tmp_path / "runs", [ANSWER, {}, {}], declared=declared)).out
    lines = [line for line in out.splitlines() if line.startswith("  steps  ")]
    assert len(lines) == 1 and lines[0].startswith(f"  steps  none recorded; {HOW}"), out
    assert out.index(lines[0]) < out.index("# reproduce one episode")


def test_only_the_episodes_with_no_steps_are_counted(tmp_path: Path) -> None:
    traced = {"trace": _trace()}
    some = _inspect(_run(tmp_path / "some", [traced, ANSWER, {}])).out
    assert f"  steps  none recorded for 2 of these 3; {HOW}" in some
    every = _inspect(_run(tmp_path / "every", [traced, traced])).out
    assert "  steps  " not in every and "\tlookup\t" in every


def test_a_run_with_no_rollout_to_sweep_again_is_not_told_to_record_steps(tmp_path: Path) -> None:
    out = _inspect(_run(tmp_path / "runs", [ANSWER], import_path=None)).out
    assert "  replay  none: this run records no rollout to import" in out and "  steps  " not in out


# ---------- what was declared ----------


def _declared_lines(root: Path) -> list[str]:
    return [line for line in _inspect(root).out.splitlines() if line.startswith("- ")]


def test_a_kind_the_run_declared_none_of_has_no_line(tmp_path: Path) -> None:
    traced = {"trace": _trace()}
    outcomes = _run(tmp_path / "outcomes", [ANSWER], declared=Declaration(outcomes=("fail", "ok")))
    assert _declared_lines(outcomes) == ["- declared outcomes: fail, ok", "- undeclared outcomes: none"]
    steps = _run(tmp_path / "steps", [traced], declared=Declaration(steps=("lookup", "verify")))
    assert _declared_lines(steps) == [
        "- declared steps: lookup, verify", "- never reached: verify", "- undeclared steps: none", "- undeclared outcomes: fail",
    ]
    # What the run did and the declaration does not name is a finding, whichever kind was declared.
    seen = _run(tmp_path / "seen", [traced], declared=Declaration(outcomes=("fail",)))
    assert _declared_lines(seen) == ["- undeclared steps: lookup", "- declared outcomes: fail", "- undeclared outcomes: none"]


# ---------- next ----------


def test_the_document_has_the_command_the_screen_prints(tmp_path: Path) -> None:
    root = _run(tmp_path / "runs", [ANSWER])
    screen, document = _inspect(root), strict(_inspect(root, "--json").out)
    assert len(document["next"]) == 1 and document["next"][0].startswith("poisson-prove sweep --try ")
    assert f"  next: {document['next'][0]}" in screen.out.splitlines()


@pytest.mark.parametrize("argv", [("--where", "case=\"none\"",), ()], ids=["no episode", "no rollout to import"])
def test_where_the_screen_prints_no_command_the_document_has_none(argv: tuple[str, ...], tmp_path: Path) -> None:
    root = _run(tmp_path / "runs", [ANSWER], import_path="agent:rollout" if argv else None)
    assert "next:" not in _inspect(root, *argv).out
    assert json.loads(_inspect(root, *argv, "--json").out)["next"] == []
