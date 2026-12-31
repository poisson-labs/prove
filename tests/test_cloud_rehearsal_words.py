"""What a cloud sweep's rehearsal says of job 0 when the rollout ends its program or writes a
character a terminal acts on.

- under an episode timeout a rollout runs in a process of its own, where a ``sys.exit``, a Ctrl-C
  raised in it and a ``BaseExceptionGroup`` leave it as any error does: each is known by its class
- a line break or a terminal's code in what the agent wrote is printed as its escape, on the
  ``rehearsed`` line and in a refusal, and stored as it is

On the fakes of ``rb_cloud_support.py``: no account is touched.
"""

from __future__ import annotations

import json

import pytest
from rb_cloud_support import CloudWorld
from test_cla_cloud_live_agents import (
    DIFFERS,
    HINT,
    OK,
    agent,
    check_printed,
    rehearsed,
    rows,
    said_there_and_here,
    sweep,
    w,  # noqa: F401 - a fixture
    went_on,
)

EXIT, CTRL_C = "sys.exit(1)\n", "raise KeyboardInterrupt\n"
GROUP = 'raise BaseExceptionGroup("g", [KeyboardInterrupt(), ValueError("x")])\n'
AN_EPISODE = "an Episode, outcome survived"
#: What the rollout does as a worker, what it does here, and what both are said to be, or the
#: ``here:`` and ``worker:`` words that tell them apart.
ENDS: dict[str, tuple[str, str, str | tuple[str, str]]] = {
    "an exit in both": (EXIT, "sys.exit(2)\n", "SystemExit"),
    "an exit with no code": ("sys.exit()\n", OK, (AN_EPISODE, "SystemExit")),
    "an exit, then an Episode": (EXIT, OK, (AN_EPISODE, "SystemExit: 1")),
    "an exit, then Ctrl-C": (EXIT, CTRL_C, ("KeyboardInterrupt", "SystemExit: 1")),
    "Ctrl-C in both": (CTRL_C, CTRL_C, "KeyboardInterrupt"),
    "a group in both": (GROUP, GROUP, "BaseExceptionGroup of KeyboardInterrupt, ValueError"),
    "an exit, then a group": (
        EXIT, GROUP, ("BaseExceptionGroup of KeyboardInterrupt, ValueError: g (2 sub-exceptions)", "SystemExit: 1")),
    "an exit, then a process that ended": (EXIT, "os._exit(1)\n", ("its process ended with exit code 1", "SystemExit: 1")),
}


@pytest.mark.parametrize("case", ENDS)
def test_a_rollout_that_ends_its_program_is_known_by_its_class(w: CloudWorld, case: str) -> None:  # noqa: F811
    there, here, said = ENDS[case]
    done = sweep(w, agent(w, said_there_and_here(there, here)), episode_timeout=60.0)
    if isinstance(said, str):
        check_printed(done, f"job 0 gave the same error in both views: {said} · 2 calls, not stored")
    else:
        check_printed(done, [DIFFERS, f"  here:   {said[0]}", f"  worker: {said[1]}", HINT])


@pytest.mark.parametrize("mode", ["run", "compare"])
def test_such_an_end_with_no_episode_timeout_is_refused_as_before(w: CloudWorld, mode: str) -> None:  # noqa: F811
    done = sweep(w, agent(w, EXIT), rehearsal=mode)
    view = "the worker's view" if mode == "run" else "this machine's view"
    assert done.code == 1 and f"error: job 0 does not run in {view}: SystemExit: 1" in done.err, done


# ---------- a character a terminal acts on ----------

#: As the agent wrote it, and as a line prints it. The bell alone is a character Python's own
#: spelling keeps apart from the rest, so a printed dict is read back whole.
WROTE = {"a colour and a line break": ("re\x1b[31md\nx", "re\\u001b[31md\\nx"), "a bell": ("di\x07ng", "di\\u0007ng")}


def plain(text: str) -> bool:
    return all(line.isprintable() for line in text.splitlines())


@pytest.mark.parametrize("wrote", WROTE)
@pytest.mark.parametrize("mode", ["run", "compare"])
def test_an_outcome_is_printed_as_its_escape_and_stored_as_it_is(w: CloudWorld, mode: str, wrote: str) -> None:  # noqa: F811
    outcome, shown = WROTE[wrote]
    a = agent(w, f"return Episode(outcome={outcome!r}, t=1.0, horizon=10.0)\n")
    done = sweep(w, a, "--json", rehearsal=mode)
    went_on(done)
    first = "job 0 ran as a worker would run it: outcome {} · 1 call" if mode == "run" else "job 0 gave equal results in both views: outcome {} · 2 calls"
    assert rehearsed(done) == [f"rehearsed  {first.format(shown)}, not stored"], done
    assert plain(done.err), done
    assert rows(w)["outcome"].tolist() == [outcome] * 4
    assert outcome in json.dumps(json.loads(done.out), ensure_ascii=False).encode().decode("unicode_escape"), done


@pytest.mark.parametrize("wrote", WROTE)
@pytest.mark.parametrize("mode", ["run", "compare"])
def test_what_differs_is_printed_as_its_escape(w: CloudWorld, mode: str, wrote: str) -> None:  # noqa: F811
    text = WROTE[wrote][0]
    there = f'raise type("Odd" + {text!r}, (Exception,), {{}})({text!r})\n' if mode == "run" else (
        f"return Episode(outcome={text!r}, t=1.0, horizon=10.0, meta={{{text!r}: [1, {text!r}]}})\n")
    done = sweep(w, agent(w, said_there_and_here(there, f"return Episode(outcome={text!r}, t=1.0, horizon=10.0)\n")), rehearsal=mode)
    assert done.code == 1 and "error: job 0 differs" in done.err and plain(done.err), done


def test_the_name_both_views_share_is_printed_as_its_escape(w: CloudWorld) -> None:  # noqa: F811
    odd = 'raise type("Odd\\x1b[31m", (Exception,), {})("no")\n'
    a = agent(w, said_there_and_here(odd, odd))
    done = sweep(w, a)
    check_printed(done, f"job 0 gave the same error in both views: {a.name}.Odd\\u001b[31m · 2 calls, not stored")


@pytest.mark.parametrize("body", [
    'raise SystemExit("a\\x07b\\x1b[31m")\n',
    'print("a\\x07b\\x1b[31m", file=sys.stderr, flush=True)\nos._exit(7)\n',
], ids=["an exit", "a process that ended"])
def test_what_ends_the_call_is_printed_as_its_escape(w: CloudWorld, body: str) -> None:  # noqa: F811
    done = sweep(w, agent(w, body))
    assert done.code == 1 and "a\\u0007b\\u001b[31m" in done.err and plain(done.err), done
