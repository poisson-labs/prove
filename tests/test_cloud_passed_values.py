"""The values a cloud sweep passes to its workers.

- A failure of Prove's own while it holds one is logged, and shown under ``--debug``, with the
  value replaced by its variable's name. So is the name of an error's class.
- One that is gone by the time the sweep starts is refused before anything is started, whether or
  not job 0 is rehearsed, and the values asked for then are the ones that are sent.

On the fakes of ``rb_cloud_support.py``: no account is touched.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from typing import Any

import pytest
from rb_cloud_support import CloudWorld, Done, cloud_table
from test_cla_cloud_live_agents import (
    AS_A_WORKER,
    EMPTY,
    KEY,
    KEYED,
    UNSET,
    Agent,
    Asked,
    agent,
    errors_log,
    partial,
    refusal,
    rows,
    snapshot,
    sweep,
    w,  # noqa: F401 - a fixture
    went_on,
    words,
    write,
)

import poisson_prove.executor_cloud as ec
from poisson_prove import cli
from poisson_prove.core import _ops

VALUE = "planted-value-7c1f"


@pytest.mark.parametrize("fails", ["rehearse_cloud", "run_cloud"])
@pytest.mark.parametrize("flags", [(), ("--json",), ("--debug",)], ids=["plain", "json", "debug"])
def test_a_failure_of_proves_own_never_shows_a_passed_value(
    w: CloudWorld,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch, fails: str, flags: tuple[str, ...]
) -> None:
    def fail(*_: Any, **__: Any) -> None:
        raise ZeroDivisionError(f"while it held {VALUE}")

    monkeypatch.setenv("PV_KEY", VALUE)
    monkeypatch.setattr(_ops, fails, fail)
    w.write_spec(table=cloud_table(pass_env=["PV_KEY"]))
    done = w.sweep(*flags)
    log = (w.home / ".cache" / "poisson-prove" / "errors.log").read_text(encoding="utf-8")
    assert done.code == 3, done
    assert VALUE not in done.out + done.err + log, (done, log)
    assert "while it held <PV_KEY>" in log, log
    assert ("while it held <PV_KEY>" in done.err) == ("--debug" in flags), done


# ---------- a value in the name of an error's class ----------

NAMED = 'raise type("Err_" + os.environ["LA_KEY"], ({},), {{}})("boom")\n'


@pytest.mark.parametrize("flags", [("--dry-run",), ("--dry-run", "--json"), (), ("--json",), ("--debug",)], ids=" ".join)
@pytest.mark.parametrize("base", ["Exception", "SystemExit"])
def test_a_value_in_the_name_of_an_errors_class_is_masked(w: CloudWorld, base: str, flags: tuple[str, ...]) -> None:  # noqa: F811
    """An error as the target is first imported; one that ends the command is another road."""
    done = sweep(w, agent(w, top=NAMED.format(base)), *flags, pass_env=["LA_KEY"])
    assert done.code != 0 and KEY not in done.out + done.err + errors_log(w), done
    assert "Err_<LA_KEY>" in done.err, done
    if "--json" in flags and done.out:
        assert "Err_<LA_KEY>" in json.loads(done.out)["sentence"], done


def test_a_value_in_the_name_of_a_parameter_is_masked(w: CloudWorld) -> None:  # noqa: F811
    top = 'exec("def named(" + os.environ["LA_KEY"] + ", b, c): pass")\n'
    w.mp.setenv("LA_KEY", "planted_key_5e1c7a90d2")
    a = agent(w, top=top)
    write(w, a, pass_env=["LA_KEY"])
    for flags in (("--dry-run",), ()):
        done = w.sweep(*flags, target=f"{a.name}:named")
        assert done.code == 1 and "the target takes (<LA_KEY>, b, c)" in done.err, done
        assert "planted_key" not in done.out + done.err, done


def test_a_value_in_the_name_of_a_parameter_the_plan_prints_is_masked(w: CloudWorld) -> None:  # noqa: F811
    w.mp.setenv("LA_KEY", "planted_key_5e1c7a90d2")
    a = agent(w, top='exec("def named(" + os.environ["LA_KEY"] + ", b): return Episode(outcome=\'survived\', t=1.0, horizon=10.0)")\n')
    write(w, a, pass_env=["LA_KEY"])
    for flags in (("--dry-run",), ("--dry-run", "--json"), ()):
        done = w.sweep(*flags, target=f"{a.name}:named")
        assert done.code == 0 and "takes (<LA_KEY>, b), given cfg and seed" in done.out + done.err, done
        assert "planted_key" not in done.out + done.err, done


def test_a_value_in_the_name_of_a_parameter_only_a_worker_has_is_masked(w: CloudWorld) -> None:  # noqa: F811
    top = ('def named(cfg, seed):\n    pass\n\n\n' + AS_A_WORKER
           + '    exec("def named(" + os.environ["LA_KEY"] + ", b, c): pass")\n')
    w.mp.setenv("LA_KEY", "planted_key_5e1c7a90d2")
    a = agent(w, top=top)
    write(w, a, pass_env=["LA_KEY"])
    done = w.sweep("--dry-run", target=f"{a.name}:named")
    assert done.code == 1 and "the target takes (<LA_KEY>, b, c) in the worker's view" in done.err, done
    assert "planted_key" not in done.out + done.err, done


def test_a_failure_after_the_run_is_written_is_masked_in_the_log_of_the_run(w: CloudWorld) -> None:  # noqa: F811
    real = _ops.run_cloud

    def ran_and_failed(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        raise type(f"Err_{KEY}", (Exception,), {})(f"while it held {KEY}")

    w.mp.setattr(_ops, "run_cloud", ran_and_failed)
    done = sweep(w, agent(w), pass_env=["LA_KEY"])
    (run,) = w.runs()
    log = (w.store / str(run["run_id"]) / "events.jsonl").read_text(encoding="utf-8")
    assert done.code == 3 and "Err_<LA_KEY>: while it held <LA_KEY>" in log, (done, log)
    assert KEY not in log + done.out + done.err + errors_log(w), (done, log)


# ---------- a variable that is gone by the start ----------


def answered(w: CloudWorld, a: Agent, meanwhile: Callable[[], None], *args: str) -> Done:  # noqa: F811
    """The sweep of the spec as written, with ``meanwhile`` done before the question's yes."""
    out, err = io.StringIO(), io.StringIO()
    argv = w.argv("sweep", w.spec.name, "--target", a.target, "--backend", "cloud", "--max-mde", "1", *args)
    code = cli.main(argv, stdout=out, stderr=err, stdin=Asked(meanwhile))
    return Done(code, out.getvalue(), err.getvalue())


@pytest.mark.parametrize("gone", ["unset", "empty"])
@pytest.mark.parametrize("sweep_", ["not rehearsed", "resumed", "gone after the rehearsal"])
def test_a_variable_gone_by_the_start_is_refused_with_nothing_started(w: CloudWorld, sweep_: str, gone: str) -> None:  # noqa: F811
    a = agent(w, KEYED)
    if sweep_ == "resumed":
        partial(w, a, pass_env=["LA_KEY"])
    write(w, a, pass_env=["LA_KEY"], rehearsal="off" if sweep_ == "not rehearsed" else "run")

    def go() -> None:
        if gone == "unset":
            w.mp.delenv("LA_KEY")
        else:
            w.mp.setenv("LA_KEY", "")

    if sweep_ == "gone after the rehearsal":
        real = ec.rehearse_cloud

        def rehearse(*args: Any, **kwargs: Any) -> None:
            real(*args, **kwargs)
            go()

        w.mp.setattr(_ops, "rehearse_cloud", rehearse)
    before = (w.timeline(), w.ledger(), w.record(), {str(run["run_id"]): snapshot(w.store / str(run["run_id"])) for run in w.runs()})
    done = answered(w, a, (lambda: None) if sweep_ == "gone after the rehearsal" else go, *(["--resume"] if sweep_ == "resumed" else []))
    assert done.code == 1, done
    said = refusal(Done(1, "", done.err[done.err.index("error:"):]))
    assert said == words(UNSET.replace("entry 2", "entry 1") if gone == "unset" else EMPTY.replace("LA_EMPTY", "LA_KEY")), done
    after = (w.timeline(), w.ledger(), w.record(), {str(run["run_id"]): snapshot(w.store / str(run["run_id"])) for run in w.runs()})
    assert after == before


def test_the_values_asked_for_at_the_start_are_the_ones_sent(w: CloudWorld) -> None:  # noqa: F811
    a = agent(w, KEYED)
    real = ec._start_nodes

    def start(*args: Any, **kwargs: Any) -> Any:
        w.mp.delenv("LA_KEY", raising=False)
        return real(*args, **kwargs)

    w.mp.setattr(ec, "_start_nodes", start)
    went_on(sweep(w, a, pass_env=["LA_KEY"], rehearsal="off"))
    assert rows(w)["outcome"].tolist() == ["survived"] * 4
