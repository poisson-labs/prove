"""What capture records when an episode crashes or times out, read through public entry points only.

Every test drives ``worker_batch`` with a capture payload or ``run_local`` with a ``[capture]``
table and an episode timeout, and reads what comes back: the result list, or the stored rows. A
test that installs capture runs it in a child forked from this process (``isolated``), because
installing a provider is permanent; the pytest process never installs. OpenTelemetry objects are
imported inside function bodies.

An episode's time is counted from its process's start, and a loaded machine can take all of it before
the rollout opens a span. A test of the spans open at the kill therefore has its rollout report that it
got to where it hangs (``_reached``), and a run killed before that is run again with twice the time: it
says nothing of an open span. Each of those tests also runs with its rollout held back past the first
deadline.

The rollouts below are module-level so ``worker_batch`` can resolve them by import path and a
forked episode child can run them.
"""

from __future__ import annotations

import dataclasses
import json
import multiprocessing
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from poisson_prove.episode import Episode
from poisson_prove.executor import plan, run_local
from poisson_prove.executor_modal import Job, worker_batch
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import Store
from poisson_prove.trace import Span, Trace
from isolated_support import isolated

try:
    import opentelemetry.sdk  # noqa: F401
except ImportError:  # pragma: no cover - the [agent] extra is absent
    HAS_OTEL_SDK = False
else:
    HAS_OTEL_SDK = True

MODULE = __name__
FORK_AVAILABLE = "fork" in multiprocessing.get_all_start_methods()
needs_capture = pytest.mark.skipif(not HAS_OTEL_SDK, reason="capture lives behind the [agent] extra")
needs_fork = pytest.mark.skipif(not FORK_AVAILABLE, reason="the timeout path needs the fork start method")

RUN_ID_KEY = "poisson_prove.run_id"
EPISODE_KEY = "poisson_prove.episode"
RUN_ID = "r-capture-behaviour"
SALT = "capture-behaviour-salt"
HORIZON = 10.0
EXCEPTION = "RuntimeError"
MESSAGE = "boom"
NON_EPISODE_TEXT = "rollout returned dict, expected Episode"
POISON = "this child broke Trace.to_dict"
DECLARED_LIMIT = 8192
TIMEOUT_S = 0.5  # the episode deadline
NO_HANG_TIMEOUT_S = 30.0  # the fork path with nothing to kill: every rollout here returns at once
HANG_S = 30.0  # far past every bound below: only a kill ends a hung child in time
LONGEST_TIMEOUT_S = 16.0  # the most time a run is given for its rollout to get to where it hangs
HELD_BACK_S = 0.6  # past ``TIMEOUT_S``: the first run is killed before its rollout opens a span
DRAIN_GRACE_S = 2.0  # the executor's documented wait for the drained snapshot
JOIN_GRACE_S = 5.0  # the executor's documented wait before it kills
BEFORE_KEY = "behaviour.before"
TICK_KEY = "behaviour.tick"
CONTENT_ATTRS = {
    "gen_ai.input.messages": json.dumps([{"role": "user", "content": "plan the refund"}]),
    "server.address": "api.example",
}


# ---------- module-level rollouts ----------


def _tracer() -> Any:
    from opentelemetry import trace

    return trace.get_tracer("behaviour.instrumentation", "0.1.0")


def _episode(seed: int) -> Episode:
    return Episode(outcome="survived", t=HORIZON, horizon=HORIZON)


def _tick() -> None:
    """Wait for the wall clock to tick, so consecutive span starts are strictly increasing."""
    tick = time.time_ns()
    while time.time_ns() == tick:
        pass


#: Set in a test's own child before it sweeps, and inherited by the episode's process: the file
#: ``_reached`` adds to, and how long a rollout holds back before it does anything.
REACHED: Path | None = None
HOLD_BACK_S = 0.0


def _reached() -> None:
    """One byte more in ``REACHED``, in one write, so a kill leaves it whole."""
    if REACHED is not None:
        fd = os.open(REACHED, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        try:
            os.write(fd, b".")
        finally:
            os.close(fd)


def spanless_raising_rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """Raises before its first span: capture holds nothing."""
    raise RuntimeError(f"{MESSAGE} {seed}")


def _raise_at_to_dict(self: Any) -> dict[str, Any]:
    raise RuntimeError(POISON)


def to_meta_poisoning_rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """One span, then ``Trace.to_dict`` broken on the class in this child, then the raise: the
    recorder's ``to_meta()`` raises after the rollout's own exception."""
    with _tracer().start_as_current_span(f"invoke_agent {seed}"):
        Trace.to_dict = _raise_at_to_dict  # type: ignore[method-assign]
        raise RuntimeError(f"{MESSAGE} {seed}")


def dict_returning_rollout(cfg: Mapping[str, Any], seed: int) -> Any:
    """Two closed spans, then a dict where an ``Episode`` was expected."""
    tracer = _tracer()
    with tracer.start_as_current_span(f"invoke_agent {seed}") as root:
        root.set_attribute("gen_ai.operation.name", "invoke_agent")
        with tracer.start_as_current_span(f"chat {seed}") as chat:
            chat.set_attribute("gen_ai.operation.name", "chat")
    return {"outcome": "fell", "t": 1.0, "horizon": HORIZON}


def capped_then_hanging_rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """Three closed spans in start order, then one opened and left open at the kill."""
    time.sleep(HOLD_BACK_S)
    tracer = _tracer()
    for name in ("s0", "s1", "s2"):
        _tick()
        with tracer.start_as_current_span(name) as span:
            span.set_attribute("gen_ai.operation.name", "chat")
    _tick()
    with tracer.start_as_current_span("open-0"):
        _reached()
        time.sleep(HANG_S)
    return _episode(seed)


def ticking_rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """One open span whose attribute keeps changing until the kill, and is reported at each change."""
    time.sleep(HOLD_BACK_S)
    with tracer_span("ticking") as span:
        span.set_attribute(BEFORE_KEY, "set before the hang")
        deadline = time.perf_counter() + HANG_S
        i = 0
        while time.perf_counter() < deadline:
            i += 1
            span.set_attribute(TICK_KEY, i)
            _reached()
            time.sleep(0.01)
    return _episode(seed)


def tracer_span(name: str) -> Any:
    return _tracer().start_as_current_span(name)


def content_hanging_rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """One open span carrying a content attribute and a plain one, hung at the kill."""
    time.sleep(HOLD_BACK_S)
    with tracer_span("chat") as span:
        for key, value in CONTENT_ATTRS.items():
            span.set_attribute(key, value)
        _reached()
        time.sleep(HANG_S)
    return _episode(seed)


def snapshot_failing_rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """``Trace.to_dict`` broken on the class in this child, then a hang: the snapshot at the kill
    cannot become a payload."""
    with tracer_span(f"invoke_agent {seed}"):
        Trace.to_dict = _raise_at_to_dict  # type: ignore[method-assign]
        time.sleep(HANG_S)
    return _episode(seed)


def sigterm_ignoring_rollout(cfg: Mapping[str, Any], seed: int) -> Episode:
    """Ignores SIGTERM and hangs: only the executor's kill ends it."""
    import signal

    with tracer_span(f"invoke_agent {seed}"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(HANG_S)
    return _episode(seed)


# ---------- helpers (copied from the M3 capture tests) ----------


def sweep_toml(*, capture: dict[str, Any] | None, roles: tuple[str, ...] = ("a",)) -> str:
    """A one-axis sweep over ``role`` with one replicate; ``capture`` is its ``[capture]`` table."""
    lines = ['target_id = "capture-behaviour@v0"', 't_unit = "steps"', "replicates = 1", "",
             "[axes.role]", 'type = "categorical"', f"values = {json.dumps(list(roles))}", ""]
    if capture is not None:
        capture = {"max_observation_bytes": DECLARED_LIMIT, **capture}
        lines.append("[capture]")
        lines += [f"{key} = {json.dumps(value)}" for key, value in capture.items()]
    return "\n".join(lines) + "\n"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def jobs_of(p: Any) -> list[Job]:
    return [(dict(pair.config), pair.seed, i, pair.config_hash, pair.replicate_index) for i, pair in enumerate(p.pairs)]


def capture_payload(run_id: str) -> dict[str, Any]:
    return {"run_id": run_id, "instrument": [], "content": False, "max_observation_bytes": DECLARED_LIMIT, "max_spans": 1000}


def _resolve(import_path: str) -> Any:
    import importlib

    module_name, attr = import_path.split(":", 1)
    return getattr(importlib.import_module(module_name), attr)


def child_worker_batch(jobs: list[Job], import_path: str, episode_timeout: float | None) -> list[Any]:
    return worker_batch(jobs, import_path, episode_timeout, capture=capture_payload(RUN_ID))


def child_run_local(store_root: str, toml_path: str, target: str, episode_timeout: float | None) -> dict[str, Any]:
    store = Store(store_root)
    p = plan(SweepSpec.load(toml_path), store, run_salt=SALT, import_path=target)
    t0 = time.perf_counter()
    summary = run_local(p, _resolve(target), store, episode_timeout=episode_timeout)
    return {"run_id": p.run_id, "summary": dataclasses.asdict(summary), "elapsed": time.perf_counter() - t0}


def child_run_held_back(store_root: str, toml_path: str, target: str, episode_timeout: float, reached: str, held_back: float) -> dict[str, Any]:
    global REACHED, HOLD_BACK_S
    REACHED, HOLD_BACK_S = Path(reached), held_back
    return child_run_local(store_root, toml_path, target, episode_timeout)


def one_job(tmp_path: Path) -> list[Job]:
    p = plan(SweepSpec.load(write(tmp_path / "sweep.toml", sweep_toml(capture=None))), Store(tmp_path / "store"), run_salt=SALT)
    return jobs_of(p)


def assert_traceback_of(text: Any, seed: int, frame: str) -> None:
    assert isinstance(text, str), text
    assert text.startswith("Traceback (most recent call last):"), text
    assert text.rstrip("\n").splitlines()[-1] == f"{EXCEPTION}: {MESSAGE} {seed}", text
    assert frame in text, text


def timed_out_run(tmp_path: Path, target: str, capture: dict[str, Any]) -> tuple[dict[str, Any], Any]:
    """One hung episode under ``run_local`` with a ``[capture]`` table and the deadline; returns the
    child's report and the stored row."""
    toml = write(tmp_path / "sweep.toml", sweep_toml(capture=capture))
    r = isolated(child_run_local, str(tmp_path / "store"), str(toml), f"{MODULE}:{target}", TIMEOUT_S)
    return r, timed_out_row(tmp_path / "store", r)


def timed_out_row(store: Path, report: dict[str, Any]) -> Any:
    summary = report["summary"]
    assert (summary["n_timeout"], summary["n_errored"], summary["complete"]) == (1, 1, True), summary
    df = Store(store).read(report["run_id"])
    assert len(df) == 1, df
    row = df.iloc[0]
    assert row["outcome"] is None and row["error"] == "timeout", row
    return row


def killed_where_it_hangs(tmp_path: Path, target: str, capture: dict[str, Any], held_back: float, reports: int = 1) -> tuple[Trace, int]:
    """The stored trace of an episode killed once its rollout had reported ``reports`` times, and how often
    it had by the kill. A run killed before that is run again with twice the time."""
    timeout = TIMEOUT_S
    while timeout <= LONGEST_TIMEOUT_S:
        base = tmp_path / f"{timeout:g}"
        base.mkdir()
        toml, reached = write(base / "sweep.toml", sweep_toml(capture=capture)), base / "reached"
        r = isolated(child_run_held_back, str(base / "store"), str(toml), f"{MODULE}:{target}", timeout, str(reached), held_back)
        row = timed_out_row(base / "store", r)
        count = len(reached.read_bytes()) if reached.exists() else 0
        if count >= reports:
            return Trace.from_dict(row["meta"]["trace"]), count
        timeout *= 2
    raise AssertionError(f"in {LONGEST_TIMEOUT_S:g} s the rollout did not get to where it hangs")


def by_name(trace: Trace) -> dict[str, Span]:
    return {span.name: span for span in trace.spans}


# ---------- a crashed episode with capture on: worker_batch's result forms ----------


@needs_capture
def test_a_capture_on_rollout_that_raises_before_any_span_returns_the_plain_traceback(tmp_path: Path) -> None:
    jobs = one_job(tmp_path)
    (result,) = isolated(child_worker_batch, jobs, f"{MODULE}:spanless_raising_rollout", None)
    assert isinstance(result, str), result  # nothing captured: no dict form, no empty trace
    assert_traceback_of(result, jobs[0][1], "spanless_raising_rollout")


@needs_capture
@needs_fork
def test_a_recorder_whose_to_meta_raises_returns_the_rollouts_own_traceback(tmp_path: Path) -> None:
    jobs = one_job(tmp_path)
    (result,) = isolated(child_worker_batch, jobs, f"{MODULE}:to_meta_poisoning_rollout", NO_HANG_TIMEOUT_S)
    assert isinstance(result, str), result
    assert_traceback_of(result, jobs[0][1], "to_meta_poisoning_rollout")
    assert POISON not in result, result


@needs_capture
def test_a_non_episode_return_after_spans_returns_the_dict_form_with_the_trace(tmp_path: Path) -> None:
    jobs = one_job(tmp_path)
    (result,) = isolated(child_worker_batch, jobs, f"{MODULE}:dict_returning_rollout", None)
    config, seed, _, config_hash, replicate_index = jobs[0]
    assert isinstance(result, dict) and set(result) == {"error", "meta"}, result
    assert result["error"] == NON_EPISODE_TEXT
    assert set(result["meta"]) == {"trace"}, result["meta"]
    trace = Trace.from_dict(result["meta"]["trace"])
    assert trace.truncated is None and trace.dropped == 0 and trace.source == "otel"
    spans = by_name(trace)
    assert set(spans) == {f"invoke_agent {seed}", f"chat {seed}"}, sorted(spans)
    assert spans[f"chat {seed}"].parent_id == spans[f"invoke_agent {seed}"].span_id
    for span in trace.spans:
        assert span.end_ns is not None and span.error is None, span
        assert span.attrs[RUN_ID_KEY] == RUN_ID and span.attrs[EPISODE_KEY] == f"{config_hash}:{replicate_index}", span.attrs


# ---------- a timed-out episode's stored trace ----------


held_back = pytest.mark.parametrize("held_back", [0.0, HELD_BACK_S], ids=["at-once", "held-back"])


@needs_capture
@needs_fork
@held_back
def test_a_timed_out_trace_keeps_its_open_span_past_max_spans(tmp_path: Path, held_back: float) -> None:
    trace, _ = killed_where_it_hangs(tmp_path, "capped_then_hanging_rollout", {"instrument": [], "max_spans": 2}, held_back)
    assert trace.truncated == "timeout", trace.truncated
    assert [s.name for s in trace.ordered()] == ["s0", "s1", "open-0"], [s.name for s in trace.ordered()]
    assert trace.dropped == 1, trace.dropped  # the closed spans stay capped, earliest-started kept
    assert by_name(trace)["open-0"].end_ns is None


@needs_capture
@needs_fork
@held_back
def test_a_timed_out_trace_carries_the_open_spans_attributes_as_they_stood_at_the_kill(tmp_path: Path, held_back: float) -> None:
    trace, ticks = killed_where_it_hangs(tmp_path, "ticking_rollout", {"instrument": []}, held_back, reports=2)
    span = by_name(trace)["ticking"]
    assert span.end_ns is None, span
    assert span.attrs[BEFORE_KEY] == "set before the hang", span.attrs
    # Set again every 10 ms until the kill, and reported after each: read live, so the last value
    # reported, or the next where the kill came between the two.
    assert isinstance(span.attrs.get(TICK_KEY), int) and span.attrs[TICK_KEY] - ticks in (0, 1), (span.attrs, ticks)


@needs_capture
@needs_fork
@held_back
def test_a_timed_out_trace_applies_the_content_policy_to_open_spans(tmp_path: Path, held_back: float) -> None:
    trace, _ = killed_where_it_hangs(tmp_path, "content_hanging_rollout", {"instrument": []}, held_back)
    span = by_name(trace)["chat"]
    assert span.end_ns is None, span
    assert "gen_ai.input.messages" not in span.attrs, span.attrs
    assert span.attrs["server.address"] == "api.example", span.attrs
    assert span.attrs[RUN_ID_KEY] and span.attrs[EPISODE_KEY], span.attrs


# ---------- a child that never drains still times out, within a bound ----------

#: The snapshot-raises child exits from its SIGTERM handler at once; the bound is the deadline,
#: the drain grace and 1.5 s of slack for a loaded machine.
SNAPSHOT_RAISES_BOUND_S = TIMEOUT_S + DRAIN_GRACE_S + 1.5
#: The SIGTERM-ignoring child is killed after both graces (7.5 s by design); 3 s of slack on top.
IGNORES_SIGTERM_BOUND_S = TIMEOUT_S + DRAIN_GRACE_S + JOIN_GRACE_S + 3.0


@needs_capture
@needs_fork
@pytest.mark.parametrize(
    ("target", "bound"),
    [("snapshot_failing_rollout", SNAPSHOT_RAISES_BOUND_S), ("sigterm_ignoring_rollout", IGNORES_SIGTERM_BOUND_S)],
    ids=["snapshot-raises", "ignores-sigterm"],
)
def test_a_child_that_never_drains_still_yields_a_timed_out_row_within_the_bound(
    tmp_path: Path, target: str, bound: float
) -> None:
    r, row = timed_out_run(tmp_path, target, {"instrument": []})
    # Nothing drained: the row carries only the empty envelope an active capture stores for an
    # episode that delivered no trace -- no span, and no "timeout" cut.
    trace = Trace.from_dict(row["meta"]["trace"])
    assert trace.spans == () and trace.truncated is None, row["meta"]
    assert r["elapsed"] < bound, (r["elapsed"], bound)


# ---------- the mock agent's spans follow its task's steps ----------


@pytest.mark.parametrize("task_id", ["search", "checkout", "refund"])
def test_mock_agent_span_names_follow_the_tasks_steps(task_id: str) -> None:
    """The steps are read off the public output: at ``tool_fail_rate`` 0 the agent completes its
    task, one span per step. At 0.45 every span names the step it is on: a failed call repeats it,
    a succeeded one moves to the next."""
    from poisson_prove.examples.mock_agent import rollout

    done = rollout({"task_id": task_id, "tool_fail_rate": 0.0}, 0)
    assert done.outcome == "completed", done
    steps = [s.name for s in Trace.from_dict(done.meta["trace"]).ordered()]
    assert len(steps) == done.t and len(set(steps)) == len(steps), steps
    for seed in range(20):
        tr = Trace.from_dict(rollout({"task_id": task_id, "tool_fail_rate": 0.45}, seed).meta["trace"])
        at = 0
        for span in tr.ordered():
            assert span.name == steps[at], (task_id, seed, span.name, steps[at])
            at += span.error is None
