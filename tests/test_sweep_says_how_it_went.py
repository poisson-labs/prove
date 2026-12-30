"""A sweep names the errors it kept and says how long it has left, and ``inspect`` names them too.

A sweep counted the episodes with no outcome and did not say what stopped them; bare ``inspect`` listed
the outcomes a run carries and not its errors, so the one episode that failed could be found only by a
person who already knew the name of the exception. A sweep on this machine runs one rollout at a time,
which the plan did not say, and its counter did not say how long the rest would take. And a run made
from another tool's records, which has no rollout to import, was given two lines of Python that cannot
run.

**What is pinned.**

- The end of a sweep counts the errors by name, and gives the ``inspect`` command for the commonest;
  one error alone has its condition and replicate too. The command, run as printed, finds the episodes.
- A sweep stopped before its end, by ``--max-rollouts`` or from the terminal app, says its errors when
  it has no other episode, with the ``inspect`` command after the one that resumes it. One resumed to
  its end with every rollout errored names itself in that command when a newer run is ``latest``.
- Bare ``inspect`` lists the run's errors beside its events.
- A plan for this machine says one rollout runs at a time; the counter has the time left, worked out
  from the rollouts that have ended since this command started.
- ``inspect`` on a run with no rollout to import prints no replay, and says where the attempt can be
  opened when the run holds that.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Any

import pytest

from lc_support import Result, prove, strict
from poisson_prove import _look
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration

TARGETS = """\
import os

from poisson_prove import Episode


def one_failed(cfg, seed):
    calls.append(seed)
    if len(calls) == 7:
        raise ConnectionRefusedError("no route to the model")
    return Episode(outcome="ok", t=1, horizon=1)


def many_failed(cfg, seed):
    calls.append(seed)
    if len(calls) in (3, 9, 12):
        raise TimeoutError("the model took too long")
    if len(calls) == 5:
        raise ValueError("not a reply")
    return Episode(outcome="ok", t=1, horizon=1)


def all_failed(cfg, seed):
    calls.append(seed)
    raise ConnectionRefusedError("no route to the model")


def slow(cfg, seed):
    os.environ["WENT_CLOCK"] = str(float(os.environ["WENT_CLOCK"]) + 30.0)
    return Episode(outcome="ok", t=1, horizon=1)


calls = []
"""
SPEC = """\
target_id = "agent"
t_unit = "calls"
replicates = 10

[axes.case]
type = "categorical"
values = ["a", "b"]

[declare]
outcomes = ["ok", "fail"]
failures = ["fail"]
successes = ["ok"]
"""


def _folder(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A folder with the spec and the targets under a module name of its own, which it returns."""
    name = "went_" + re.sub(r"\W", "_", folder.name)
    (folder / f"{name}.py").write_text(TARGETS, encoding="utf-8")
    (folder / "prove.toml").write_text(SPEC, encoding="utf-8")
    monkeypatch.chdir(folder)
    return name


def _sweep(name: str, target: str, *more: str) -> Result:
    return prove("prove-runs", "sweep", "--yes", "--max-mde", "1", "--target", f"{name}:{target}", *more)


def _detail(text: str, label: str) -> str:
    (line,) = [line for line in text.splitlines() if line.startswith(f"  {label}  ")]
    return line[len(label) + 4 :]


def _next(text: str, verb: str) -> list[str]:
    """The words after ``poisson-prove`` of the one ``next:`` line that runs ``verb``."""
    lines = [shlex.split(line.removeprefix("  next: ")) for line in text.splitlines() if line.startswith("  next: ")]
    (words,) = [words for words in lines if words[1] == verb]
    return words[1:]


# ---------- the errors a sweep kept ----------


def test_one_error_alone_is_named_with_its_condition_and_replicate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _sweep(_folder(tmp_path, monkeypatch), "one_failed")
    assert ran.code == 0, (ran.out, ran.err)
    done = ran.out.split("\ndone  ", 1)[1]
    assert _detail(done, "episodes with no outcome") == "1"
    store = Store("prove-runs")
    (run,) = store.runs()
    frame = store.read(run, meta=False)
    (row,) = frame[frame["outcome"].isna()].to_dict(orient="records")
    assert _detail(done, "errors") == f"ConnectionRefusedError 1 (case {row['config']['case']}, replicate {row['replicate_index']})"
    looked = prove("prove-runs", *_next(done, "inspect"))
    assert looked.code == 0 and "1 of 1 episode" in looked.out.splitlines()[0], looked.out
    assert "no route to the model" in looked.out


def test_several_errors_are_counted_by_name_and_the_commonest_can_be_looked_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = _sweep(_folder(tmp_path, monkeypatch), "many_failed")
    done = ran.out.split("\ndone  ", 1)[1]
    assert _detail(done, "errors") == "TimeoutError 3 · ValueError 1", done
    words = _next(done, "inspect")
    assert words[words.index("--event") + 1] == "TimeoutError", words
    # What comes after a sweep is still first: the sweep to pair with this one.
    assert [line for line in done.splitlines() if line.startswith("  next: ")][0].startswith("  next: poisson-prove sweep "), done


def test_bare_inspect_lists_the_errors_beside_the_events(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _sweep(_folder(tmp_path, monkeypatch), "many_failed")
    ran = prove("prove-runs", "inspect")
    assert ran.code == 1, ran.out
    (error,) = [line for line in ran.err.splitlines() if line.startswith("error: ")]
    assert error.endswith(" carries events: ok; errors: TimeoutError, ValueError."), error


def _finds(command: list[str], folder: str, episodes: int) -> None:
    looked = prove("prove-runs", *command)
    assert looked.code == 0 and "no route to the model" in looked.out, (looked.out, looked.err)
    (run_id,) = [run for run in Store("prove-runs").runs() if Store("prove-runs").manifest(run).name == folder]
    document = strict(prove("prove-runs", *command[: command.index("--limit")], "--json").out)
    assert (document["run_id"], len(document["episodes"])) == (run_id, episodes), document["sentence"]


def test_a_sweep_stopped_short_with_every_rollout_errored_says_its_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _sweep(_folder(tmp_path, monkeypatch), "all_failed", "--name", "half", "--max-rollouts", "3")
    assert ran.code == 3, (ran.out, ran.err)
    done = ran.out.split("\nstopped  ", 1)[1]
    assert _detail(done, "errors") == "ConnectionRefusedError 3", done
    nexts = [line for line in done.splitlines() if line.startswith("  next: ")]
    assert [shlex.split(line)[2] for line in nexts] == ["sweep", "inspect"] and "--resume" in nexts[0], nexts
    _finds(_next(done, "inspect"), "half", 3)


def test_a_sweep_stopped_from_the_terminal_app_says_its_errors_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The app stops a sweep through the token the core is given."""
    import threading

    from poisson_prove import core

    name, stop = _folder(tmp_path, monkeypatch), threading.Event()
    planned = core.plan(None, store="prove-runs", overrides={"target": f"{name}:all_failed", "max_mde": 1.0, "name": "half"})
    result = core.start(planned, on_event=lambda event: stop.set() if event.kind == "progress" else None, cancel=stop)
    details = dict(result.details)
    kept = int(details["episodes with no outcome"])
    assert result.verdict == "stopped" and 0 < kept < 20, result.sentence
    assert details["errors"].startswith(f"ConnectionRefusedError {kept}"), details
    assert [shlex.split(command)[1] for command in result.next] == ["sweep", "inspect"], result.next
    _finds(shlex.split(result.next[1])[1:], "half", kept)


def test_a_resumed_sweep_whose_rollouts_all_errored_is_looked_at_by_its_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    name = _folder(tmp_path, monkeypatch)
    _sweep(name, "all_failed", "--name", "older", "--max-rollouts", "3")
    resume = ("sweep", "--yes", "--max-mde", "1", "--resume", "older")
    _sweep(name, "many_failed", "--name", "newer")
    ran = prove("prove-runs", *resume)
    assert "every rollout errored" in ran.out, (ran.out, ran.err)
    command = _next(ran.out, "inspect")
    assert command[1] == "older", command
    _finds(command, "older", 20)


def test_the_newest_run_whose_rollouts_all_errored_is_still_looked_at_as_the_latest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _sweep(_folder(tmp_path, monkeypatch), "all_failed", "--name", "only")
    assert _next(ran.out, "inspect")[1] == "latest", ran.out
    assert "  errors  " not in ran.out, ran.out


# ---------- one rollout at a time, and the time left ----------


def test_a_plan_for_this_machine_says_one_rollout_runs_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    name = _folder(tmp_path, monkeypatch)
    ran = prove("prove-runs", "sweep", "--dry-run", "--max-mde", "1", "--target", f"{name}:slow")
    assert ran.code == 0, ran.err
    assert _detail(ran.out, "order") == "one rollout at a time: each starts when the one before it has ended"
    # The document of the plan has the lines it had: this one is text for a person.
    document = prove("prove-runs", "sweep", "--dry-run", "--json", "--max-mde", "1", "--target", f"{name}:slow")
    assert not [line for line in strict(document.out)["plan"]["lines"] if line.startswith("order")]


def _counts(err: str) -> dict[str, str]:
    """Each line of the counter on stderr, by its count: what stands after it."""
    found = re.findall(r"^(\d+/\d+)(?: · about (.+) left)?$", err, re.M)
    return dict(found)


def _left(seconds: int) -> str:
    """As the counter says it: whole seconds, since it is a reckoning, and minutes from a minute on."""
    return f"{seconds} s" if seconds < 60 else _look.fmt_duration(seconds)


def test_the_counter_says_how_long_is_left_from_the_rollouts_that_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Twenty rollouts of 30 seconds each by a clock the rollout moves on: after ``n`` of them, the
    other ``20 - n`` take ``30 * (20 - n)`` seconds. The last line has nothing left to say. Then a
    sweep stopped after 8 and resumed: the 8 it did not run now took no time it could measure, so the
    resumed counter reads its own pace and not the whole count's."""
    import os
    import time

    name = _folder(tmp_path, monkeypatch)
    monkeypatch.setenv("WENT_CLOCK", "1000.0")
    monkeypatch.setattr(time, "monotonic", lambda: float(os.environ["WENT_CLOCK"]))
    whole = _counts(_sweep(name, "slow", "--name", "whole").err)
    assert whole.pop("20/20") == "" and len(whole) >= 8, whole
    for count, left in whole.items():
        assert left == _left(30 * (20 - int(count.split("/")[0]))), (count, left)
    _sweep(name, "slow", "--name", "half", "--max-rollouts", "8")
    resumed = _counts(prove("prove-runs", "sweep", "--yes", "--max-mde", "1", "--resume", "half").err)
    assert resumed.pop("20/20") == "" and len(resumed) >= 4, resumed
    for count, left in resumed.items():
        assert left == _left(30 * (20 - int(count.split("/")[0]))), (count, left)


# ---------- a run with no rollout to import ----------


def _imported(root: Path, meta: dict[str, Any], folder: str = "desk-1") -> str:
    """A run as another tool exports its records: no target to import, its folder in ``produced_by``."""
    store, run_id, config = Store(root), f"{folder}-aaaaaa", {"setting": "depth:d1"}
    store.create_run(
        RunManifest(
            run_id=run_id, target_id="desk", t_unit="jobs", run_salt="s" * 32, axis_types={"setting": "categorical"},
            backend="poisson-tasks", environment={"agent": "python v2.py"}, created_at=f"2026-12-20T10:0{folder[-1]}:00Z", name=run_id,
            declared=Declaration(outcomes=("failed", "passed"), failures=("failed",)),
        ),
        produced_by={"tool": "poisson-tasks", "form": "runs-in-prove/1", "from": [{"folder": folder, "version": "0.7.0"}]},
    )
    store.append(run_id, [
        EpisodeRecord(
            run_id=run_id, config_hash=config_hash(config), config=config, seed=11 + i, replicate_index=11 + i,
            outcome="failed", t=1.0, horizon=1.0, error=None, confidence=None, meta=meta, wall_time=0.1, backend_meta={},
        )
        for i in range(2)
    ])
    store.mark_complete(run_id)
    return run_id


def test_a_run_with_no_rollout_to_import_gets_no_replay_and_says_where_the_attempt_is(tmp_path: Path) -> None:
    held = _imported(tmp_path / "held", {"transcript": "episodes/depth-d1-1/1.json"})
    ran = prove(tmp_path / "held", "inspect", held, "--event", "failed")
    assert ran.code == 0, ran.err
    assert "# reproduce one episode" not in ran.out and "your_module" not in ran.out, ran.out
    assert _detail(ran.out, "replay") == "none: this run records no rollout to import"
    assert _detail(ran.out, "opened at") == "episodes/depth-d1-1/1.json in desk-1, the folder poisson-tasks made this run from"
    bare = _imported(tmp_path / "bare", {})
    ran = prove(tmp_path / "bare", "inspect", bare, "--event", "failed")
    assert "opened at" not in ran.out and "your_module" not in ran.out, ran.out
    # The document keeps its four values, whatever the text says.
    document = strict(prove(tmp_path / "bare", "inspect", bare, "--event", "failed", "--json").out)
    assert set(document["reproduce"]) == {"module", "function", "config", "seed"}


def test_the_dashboard_and_the_app_give_such_a_run_no_replay_either(tmp_path: Path) -> None:
    pytest.importorskip("textual")
    from pf6_support import drive
    from poisson_prove import core

    root = tmp_path / "prove-runs"
    runs = [_imported(root, {"transcript": "episodes/depth-d1-1/1.json"}, folder) for folder in ("desk-1", "desk-2")]
    opened = core.open_store(str(root))
    core.save(opened, core.compare(opened, *runs))
    page = core.view(opened, f"runs/{runs[1]}/episodes/failed/{config_hash({'setting': 'depth:d1'})}.html").document
    assert page["reproduce"].startswith("none: this run records no rollout to import. "), page["reproduce"]
    assert page["reproduce"].endswith('is printed by poisson-prove inspect "desk-2-aaaaaa" --event failed'), page["reproduce"]
    assert [row["rollout"] for row in page["episodes"]] == ["none", "none"]

    async def scenario(s: Any) -> str:
        await s.focus_row(lambda row: "desk-2" in row and "→" not in row)
        await s.press("enter")
        await s.wait_title("run")
        await s.focus_row(lambda row: "depth:d1" in row)
        await s.press("enter")
        text = (await s.wait_title("episodes")).text()
        await s.press("q")
        return str(text)

    _, text = drive(scenario, cwd=tmp_path, store="prove-runs", size=(160, 50))
    assert "your_module" not in text and "reproduce one episode" not in text, text
    assert "none: this run records no rollout to import" in text, text
