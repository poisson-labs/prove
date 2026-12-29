"""The example on a real model, and what the setup skill says of the same four things.

The example's model was one its provider switches off on 2027-01-14, and it caught the provider's
error without keeping its name, so ``inspect`` could not say why a sweep had ended in ``api_error``.
Its README sent the reader to a line of ``diff`` that is not printed unless it is asked for.

These run the example's rollout against a stand-in for the client, and read the pages as they ship.
No model is called.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from test_setup_skill_sizing_and_cost import step

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "your-first-real-agent"
MODEL = "gpt-6-luna"
#: The models the pages named, which their provider has stopped or will stop serving.
ENDED = re.compile(r"\bgpt-4\.1(?:-mini|-nano)?\b")


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_no_page_and_no_example_names_a_model_that_has_an_end_date() -> None:
    pages = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md"), *EXAMPLE.rglob("*.md"), *EXAMPLE.rglob("*.py"),
             *(ROOT / "src").rglob("*.md")]
    named = {str(p.relative_to(ROOT)): found for p in pages if (found := ENDED.findall(p.read_text(encoding="utf-8")))}
    assert named == {}
    assert f'MODEL = "{MODEL}"' in (EXAMPLE / "agent.py").read_text(encoding="utf-8")


class Refused(Exception):
    """The client's own base error, as the example catches it."""


class KeyRefused(Refused):
    pass


def _agent(monkeypatch: pytest.MonkeyPatch, reply: str | Exception) -> Any:
    """The example's module over a client that answers ``reply`` or raises it."""

    def create(**asked: Any) -> Any:
        if isinstance(reply, Exception):
            raise reply
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=reply))])

    completions = types.SimpleNamespace(create=create)
    client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=completions))
    openai = types.ModuleType("openai")
    openai.APIError, openai.OpenAI = Refused, lambda *a, **k: client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openai", openai)
    spec = importlib.util.spec_from_file_location("first_real_agent_under_test", EXAMPLE / "agent.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CFG = {"case": "capital", "temperature": 0.0}


def test_an_episode_keeps_the_answer_or_the_name_of_the_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """What ``inspect`` can show of an episode is what its ``meta`` holds: the answer as the model gave
    it, right or wrong, and the error's name when the provider refused."""
    ended = {}
    for reply in ("Paris.", "The capital of France is Paris.", KeyRefused("no such key")):
        episode = _agent(monkeypatch, reply).rollout(CFG, 7)
        ended[str(reply)] = (episode.outcome, episode.meta.get("answer"), episode.meta.get("error"))
        assert episode.meta["case_id"] == "capital"
    assert ended == {
        "Paris.": ("correct", "Paris.", None),
        "The capital of France is Paris.": ("wrong", "The capital of France is Paris.", None),
        "no such key": ("api_error", None, "KeyRefused"),
    }


def test_inspect_shows_what_the_example_keeps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The name of the error is on the episode ``inspect`` prints, so ``api_error`` can be explained
    without opening the store."""
    from lc_support import prove
    from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash

    episode = _agent(monkeypatch, KeyRefused("no such key")).rollout(CFG, 7)
    store, run_id = Store(tmp_path), "20261220T100000Z-aaaa"
    store.create_run(RunManifest(
        run_id=run_id, target_id="first-real-agent", t_unit="calls", run_salt="s" * 32, backend="local",
        axis_types={"case": "categorical", "temperature": "continuous"}, environment={}, created_at="2026-12-20T10:00:00Z",
    ))
    store.append(run_id, [EpisodeRecord(
        run_id=run_id, config_hash=config_hash(CFG), config=CFG, seed=7, replicate_index=0, outcome=episode.outcome, t=1.0,
        horizon=1.0, error=None, confidence=None, meta=episode.meta, wall_time=0.1, backend_meta={},
    )])
    store.mark_complete(run_id)
    ran = prove(tmp_path, "inspect", run_id, "--event", "api_error")
    assert 'meta: {"case_id": "capital", "error": "KeyRefused"}' in ran.out.splitlines(), ran.out


def test_the_examples_page_says_how_to_read_api_error_and_that_a_sweep_runs_one_at_a_time() -> None:
    page = flat(EXAMPLE / "README.md")
    assert "poisson-prove diff --event api_error" in page
    assert "poisson-prove inspect latest --event api_error" in page
    assert "one at a time" in page
    assert "own line in the comparison" not in page


def test_the_setup_skill_covers_an_answer_with_no_steps_a_failed_provider_a_neither_and_no_seed() -> None:
    """One sentence each, in the steps where the wrapper and the outcomes are written, and the rule on a
    failed provider is the one ``check`` applies: it is declared neither, so it is never an answer."""
    wrapper, outcomes = step(2), step(4)
    assert "`t=1` and `horizon=1`" in wrapper and '`t_unit = "calls"`' in wrapper, wrapper
    assert "takes no seed" in wrapper, wrapper
    assert "`api_error`" in wrapper and "never a failure of the agent" in wrapper, wrapper
    assert "declare it neither" in outcomes and "`poisson-prove check` fails a condition" in outcomes, outcomes
    assert "is a success" in outcomes, outcomes
