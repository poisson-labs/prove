"""A ``next:`` command keeps what was typed, and does what the line above it says.

Each test runs a command, takes the ``next:`` line it printed and runs that line word for word.

- **Where the next sweep runs, and under which cap.** A finished sweep's next sweep is typed with the
  ``--backend``, the ``--max-cost`` and that backend's own options this one was typed with: on this
  machine, on Modal and on a cloud account. What the sweep file sets is not repeated. A comparison that
  finds one run in the store names the backend too; a run records no cap, so that line names none.
- **The rest of a stopped sweep.** The ``--resume`` line keeps the same words, however the sweep stopped.
  Its cap is the one typed: where that held only the first rollouts, the rest is refused and nothing runs.
- **How long an episode may take.** A typed ``--episode-timeout`` is in the next sweep's line, in the
  stopped sweep's and in a trial's, so both runs of a pair, and all of one run, have one limit.
- **A sweep file whose name begins with ``-``** stands behind a bare ``--``, where it is read as a file.
- **Any other value that begins with ``-``** is in one word with its option, ``--store=-kept``: a store, a
  target, an image, a Modal app's name, a folder or a file ``init`` writes, an axis, an outcome, and the last
  line of an error. In two words the command line reads it as an option of its own.
- **The new baseline.** When the earlier run of a pair is too small, the first command sweeps the agent
  that run called, not the changed one, and leaves out the name and the note typed for the change.
- **A bare ``--``.** An option a command adds to the words that were typed goes before the ``--`` that
  ends the options, where the command line reads it.

Modal is a stand-in for its client that runs the container's function in this machine's own process, and
the cloud is the fakes of ``rb_cloud_support``. No test here makes a paid call or needs an account.
"""

from __future__ import annotations

import html
import json
import re
import shlex
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from conftest import skip_if_still_writable
from poisson_prove.store import Store
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from shell_support import as_read
from stop_support import FAKE_MODAL, Child, reap
from test_next_chain import COMMAND, Result, child_env
from test_next_commands_as_printed import errors, follow, only, prove

PATCHED = "poisson_prove.examples.mock_agent:rollout_patched"
#: A size the power check passes for a change of 0.6, and its options as typed.
SIZE = ("--replicates", "40", "--max-mde", "0.6")

AGENT = """\
import os
import sys
import time

from poisson_prove import Episode


def _ended(how):
    return Episode(outcome=how, t=1.0, horizon=1.0)


def before(cfg, seed):
    return _ended("bad" if seed % 4 == 0 else "ok")


def after(cfg, seed):
    return _ended("bad" if seed % 4 == 1 else "ok")


def always(cfg, seed):
    return _ended("ok")


def _first(name):
    if os.path.exists(name):
        return False
    with open(name, "w") as fh:
        fh.write(str(os.getpid()))
    return True


def held(cfg, seed):
    if cfg["cell"] == "b" and _first("marker.txt"):
        time.sleep(600)
    return _ended("ok")


def leaves(cfg, seed):
    if cfg["cell"] == "b" and _first("left.txt"):
        sys.exit(7)
    return _ended("ok")


def stuck(cfg, seed):
    if cfg == {"cell": "b", "kind": "y"}:
        time.sleep(6)
    return _ended("ok")
"""
SPEC = """\
target_id = "agent"
t_unit = "steps"
replicates = 20
target = "agent:before"

[axes.cell]
type = "categorical"
values = ["a", "b"]

[axes.kind]
type = "categorical"
values = ["x", "y"]
"""
PRICED = "\n[cost]\nusd_per_rollout = 0.01\n"
MODAL_TABLE = '\n[modal]\nconcurrency = 1\nbatch_size = 40\n\n[modal.image]\npython = "3.11"\n\n[modal.other]\npython = "3.12"\n'


@pytest.fixture
def here(tmp_path: Path) -> Path:
    (tmp_path / "agent.py").write_text(AGENT, encoding="utf-8")
    (tmp_path / "prove.toml").write_text(SPEC + PRICED, encoding="utf-8")
    (tmp_path / "modal").mkdir()
    (tmp_path / "modal" / "__init__.py").write_text(FAKE_MODAL, encoding="utf-8")
    return tmp_path


def manifests(folder: Path, store: str = "prove-runs") -> list[dict[str, Any]]:
    """The runs' manifests, oldest first."""
    found = [json.loads(p.read_text(encoding="utf-8")) for p in (folder / store).glob("*/manifest.json")]
    return sorted(found, key=lambda m: m["created_at"])


def rows(folder: Path) -> list[Any]:
    """Each run's rollouts, oldest run first."""
    store = Store(folder / "prove-runs")
    return [store.read(m["run_id"]) for m in manifests(folder)]


def timed_out(folder: Path) -> list[int]:
    """How many rollouts of each run were ended at their limit, oldest run first."""
    return [int(run["error"].fillna("").str.contains("timeout").sum()) for run in rows(folder)]


def planned(folder: Path, command: str) -> dict[str, Any]:
    """The plan of a printed sweep, run as printed with ``--dry-run --json``."""
    done = follow(folder, command, "--dry-run", "--json")
    assert done.code == 0, (command, done)
    return json.loads(done.out)


# ---------- where the next sweep runs, and under which cap ----------


@pytest.mark.parametrize("cap", [("--max-cost", "2"), ("--max-cost=2",)], ids=["spaced", "joined"])
def test_on_this_machine_the_next_sweep_is_held_to_the_cap_that_was_typed(here: Path, cap: tuple[str, ...]) -> None:
    first = prove(here, "sweep", "--yes", "--max-mde", "1", "--name", "first", *cap)
    assert first.code == 0, first
    command = only(first)
    assert command == f"{COMMAND} sweep --pair-with first --max-mde 1 --max-cost 2", command
    plan = planned(here, command)
    assert plan["cost"]["cap_usd"] == 2.0 and plan["plan"]["backend"] == "local", plan
    second = follow(here, command, "--yes")
    assert second.code == 0 and follow(here, only(second)).code == 0, second


def test_the_examples_next_sweep_is_held_to_the_cap_that_was_typed(tmp_path: Path) -> None:
    assert prove(tmp_path, "init", "--example").code == 0
    first = prove(tmp_path, "sweep", "--yes", *SIZE, "--max-cost", "2")
    assert first.code == 0, first
    command = only(first)
    assert command == f"{COMMAND} sweep --target {PATCHED} --pair-with latest {' '.join(SIZE)} --max-cost 2", command
    assert planned(tmp_path, command)["cost"]["cap_usd"] == 2.0
    second = follow(tmp_path, command, "--yes")
    assert second.code == 0, second
    assert follow(tmp_path, only(second)).code == 0


def test_an_option_typed_twice_is_carried_as_it_was_read(here: Path) -> None:
    first = prove(here, "sweep", "--yes", "--max-mde", "0.9", "--max-mde", "1", "--max-cost", "9", "--max-cost=2", "--name", "first")
    assert first.code == 0, first
    assert only(first) == f"{COMMAND} sweep --pair-with first --max-mde 1 --max-cost 2", first


def test_what_the_sweep_file_sets_and_nobody_typed_is_not_repeated(here: Path) -> None:
    (here / "prove.toml").write_text(SPEC + MODAL_TABLE.replace("batch_size", "max_cost = 3\nest_seconds_per_episode = 1\nbatch_size"), encoding="utf-8")
    first = prove(here, "sweep", "--yes", "--max-mde", "1", "--name", "first")
    assert first.code == 0 and manifests(here)[0]["backend"] == "modal", first
    assert only(first) == f"{COMMAND} sweep --pair-with first --max-mde 1", first
    second = follow(here, only(first), "--yes")
    assert second.code == 0 and manifests(here)[1]["backend"] == "modal", second


def test_on_modal_the_next_sweep_runs_on_modal_with_the_options_that_were_typed(here: Path) -> None:
    """The file's own ``[modal]`` table says something else for each of them, which the second sweep must not go back
    to."""
    (here / "prove.toml").write_text(SPEC + MODAL_TABLE.replace("[modal]\n", "[modal]\nmax_cost = 9\nest_seconds_per_episode = 1\n"), encoding="utf-8")
    where = ("--backend", "modal", "--concurrency", "2", "--infra-retries", "1", "--max-cost", "4", "--est-seconds", "3",
             "--app-name", "mine", "--image", "other")
    first = prove(here, "sweep", "--yes", "--max-mde", "1", "--name", "first", *where)
    assert first.code == 0, first
    command = only(first)
    assert command == f"{COMMAND} sweep --pair-with first --max-mde 1 {' '.join(where)}", command
    plan = planned(here, command)
    assert (plan["plan"]["backend"], plan["cost"]["cap_usd"]) == ("modal", 4.0), plan
    second = follow(here, command, "--yes")
    assert second.code == 0, second
    ran = [(m["backend"], *(m["environment"][k] for k in ("modal_app", "concurrency", "infra_retries", "image"))) for m in manifests(here)]
    assert ran[0] == ran[1] and ran[0][:4] == ("modal", "mine", 2, 1), ran


@pytest.mark.parametrize("typed", ["modal", "local"])
def test_a_comparison_that_finds_one_run_names_the_backend_the_sweep_file_does_not(here: Path, typed: str) -> None:
    """``diff`` over one run prints the sweep that makes the second, word for word what the first run's own sweep
    printed: with no table in the file a run on Modal is named so, and one on this machine where a ``[modal]`` table
    would send the next one there."""
    (here / "prove.toml").write_text(SPEC + (MODAL_TABLE if typed == "local" else ""), encoding="utf-8")
    first = prove(here, "sweep", "--yes", "--max-mde", "1", "--name", "first", "--backend", typed)
    assert first.code == 0 and manifests(here)[0]["backend"] == typed, first
    assert only(first) == f"{COMMAND} sweep --pair-with first --max-mde 1 --backend {typed}", first
    compared = prove(here, "diff")
    assert compared.code == 1 and only(compared) == only(first), compared
    second = follow(here, only(compared), "--yes")
    assert second.code == 0 and manifests(here)[1]["backend"] == typed, second


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    p = Pool(2)
    yield p
    p.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as one:
        yield one


@pytest.mark.parametrize("tables", ["cloud", "cloud-and-modal"])
def test_on_a_cloud_account_the_next_sweep_runs_there_under_the_cap_that_was_typed(w: CloudWorld, tables: str) -> None:
    """With a ``[modal]`` table beside ``[cloud]`` the file does not say where, so ``diff``'s line says it too."""
    w.write_spec(table=cloud_table(max_cost=9.0), extra=MODAL_TABLE if tables == "cloud-and-modal" else "")
    where = ("--infra-retries", "1", "--max-cost", "6", "--est-seconds", "0.02")
    first = w.sweep(*where, "--name", "first")
    assert first.code == 0, first
    (line,) = [n.removeprefix("next: ") for n in first.nexts]
    words = as_read(line)
    kept = ["--target", "bu_targets.cloud:quick", "--max-mde", "1", "--backend", "cloud", *where, "--store", str(w.store)]
    assert words == [COMMAND, "sweep", w.spec.name, "--pair-with", "first", *kept] or words == [
        COMMAND, "sweep", w.spec.name, "--pair-with", "first", *kept[:-2]], line
    plan = w.run(*words[1:], "--dry-run", "--json")
    assert plan.code == 0, plan
    document = json.loads(plan.out)
    assert (document["plan"]["backend"], document["cost"]["cap_usd"]) == ("cloud", 6.0), document
    if tables == "cloud-and-modal":
        compared = w.run("diff")
        assert compared.code == 1 and "--backend cloud" in compared.nexts[0], compared
    second = w.run(*words[1:], "--yes")
    assert second.code == 0, second
    assert [r["backend"] for r in w.runs()] == ["cloud", "cloud"], w.runs()


# ---------- the rest of a stopped sweep ----------

#: Where a sweep ran, as typed, over a file whose ``[modal]`` table says something else for each option.
PLACES = {
    "local": ("--backend", "local", "--max-cost", "2"),
    "modal": ("--backend", "modal", "--concurrency", "2", "--infra-retries", "1", "--max-cost", "4", "--est-seconds", "3",
              "--app-name", "mine", "--image", "other"),
}
#: What else was typed that belongs to one command and is not carried.
ONCE = ("--yes", "--max-mde", "1", "--batch-size", "10", "--name", "first")


def by_hand(folder: Path, *argv: str) -> Result:
    """The command, with a terminal's Ctrl-C once its agent holds."""
    child = Child(folder, argv)
    try:
        child.held()
        child.send_group("SIGINT")
        return Result(child.finish(), child.stdout, child.stderr)
    finally:
        reap(folder)


@pytest.mark.parametrize(
    ("place", "how"),
    [("local", "by hand"), ("local", "--max-rollouts"), ("local", "the agent ends the process"),
     ("modal", "by hand"), ("modal", "--max-rollouts"), ("modal", "the backend fails")],
)
def test_a_stopped_sweep_goes_on_where_it_ran_and_under_its_cap(here: Path, place: str, how: str) -> None:
    table = MODAL_TABLE.replace("[modal]\n", "[modal]\nmax_cost = 9\nest_seconds_per_episode = 1\n")
    (here / "prove.toml").write_text(SPEC + PRICED + table, encoding="utf-8")
    where = PLACES[place]
    argv = ["sweep", *ONCE, *where]
    target: tuple[str, ...] = ()
    if how == "--max-rollouts":
        stopped = prove(here, *argv, "--max-rollouts", "9")
    elif how == "by hand":
        target = ("--target", "agent:held")
        stopped = by_hand(here, *argv, *target)
    elif how == "the agent ends the process":
        target = ("--target", "agent:leaves")
        stopped = prove(here, *argv, *target)
    else:
        fails = 'for n, item in enumerate(items):\n            if n == 2: raise RuntimeError("the workspace is gone")\n'
        client = here / "modal" / "__init__.py"
        client.write_text(FAKE_MODAL.replace("for item in items:\n", fails), encoding="utf-8")
        stopped = prove(here, *argv)
        client.write_text(FAKE_MODAL, encoding="utf-8")
    assert stopped.code == (130 if how == "by hand" else 3), stopped
    (first,) = manifests(here)
    kept = len(rows(here)[0])
    assert first["status"] == "partial" and 0 < kept < 80, (kept, stopped)
    command = only(stopped)
    assert command == " ".join([COMMAND, "sweep", "--resume", *target, *where]), command
    plan = planned(here, command)
    assert (plan["plan"]["backend"], plan["cost"]["cap_usd"]) == (place, float(where[where.index("--max-cost") + 1])), plan
    rest = follow(here, command, "--yes")
    assert rest.code == 0, rest
    (whole,) = manifests(here)
    assert (whole["status"], whole["backend"], len(rows(here)[0])) == ("complete", place, 80), whole
    assert only(rest) == " ".join([COMMAND, "sweep", "--pair-with", "first", *target, "--max-mde", "1", *where]), rest


def test_a_cap_that_held_only_the_first_rollouts_refuses_the_rest_and_the_refusal_names_one_that_fits(here: Path) -> None:
    """80 rollouts at $0.01, and a cap of $0.10 that holds the 9 ``--max-rollouts`` lets run."""
    stopped = prove(here, "sweep", "--yes", "--max-mde", "1", "--max-cost", "0.10", "--max-rollouts", "9", "--name", "first")
    assert stopped.code == 3 and only(stopped) == f"{COMMAND} sweep --resume --max-cost 0.10", stopped
    refused = follow(here, only(stopped), "--yes")
    assert refused.code == 1 and len(rows(here)[0]) == 9, refused
    assert ["is over --max-cost $0.10" in line for line in errors(refused)] == [True], refused
    assert refused.nexts[0] == f"{COMMAND} sweep --resume --max-cost 0.71 --yes", refused
    rest = follow(here, refused.nexts[0])
    assert rest.code == 0 and len(rows(here)[0]) == 80, rest


def test_a_stopped_sweeps_line_names_no_cap_where_none_was_typed(here: Path) -> None:
    stopped = prove(here, "sweep", "--yes", "--max-mde", "1", "--max-rollouts", "9")
    assert stopped.code == 3 and only(stopped) == f"{COMMAND} sweep --resume", stopped


def on_the_cloud(w: CloudWorld, line: str, *more: str) -> Any:
    """A printed line run as printed, on the fakes. The world's store is named in its environment and in the line."""
    words = as_read(line.removeprefix("next: "))
    assert words[:2] == [COMMAND, "sweep"], line
    return w.run(*words[1:], *more)


def test_on_a_cloud_account_a_stopped_sweep_goes_on_there_under_its_cap(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(max_cost=9.0), extra=MODAL_TABLE)
    where = ("--infra-retries", "1", "--max-cost", "6", "--est-seconds", "0.02", "--episode-timeout", "30")
    stopped = w.sweep(*where, "--max-rollouts", "2", "--batch-size", "1")
    assert stopped.code == 3, stopped
    (line,) = stopped.nexts
    kept = f"--resume --target bu_targets.cloud:quick --backend cloud {' '.join(where)}"
    assert line.startswith(f"next: {COMMAND} sweep {w.spec.name} {kept}"), line
    plan = on_the_cloud(w, line, "--dry-run", "--json")
    assert plan.code == 0, plan
    document = json.loads(plan.out)
    assert (document["plan"]["backend"], document["cost"]["cap_usd"]) == ("cloud", 6.0), document
    rest = on_the_cloud(w, line, "--yes")
    assert rest.code == 0 and [(r["backend"], r["status"]) for r in w.runs()] == [("cloud", "complete")], rest


def test_a_cloud_sweep_ended_by_its_stop_goes_on_as_printed_once_the_stop_is_raised(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.001, max_cost=9.0))
    stopped = w.sweep("--max-cost", "0.5")
    assert stopped.code == 3 and "continues it once the stop is raised" in stopped.err, stopped
    (line,) = stopped.nexts
    assert "--resume --target bu_targets.cloud:quick --backend cloud --max-cost 0.5" in line, line
    w.write_spec(table=cloud_table(stop_cost=0.4, max_cost=9.0))
    rest = on_the_cloud(w, line, "--yes")
    assert rest.code == 0 and [r["status"] for r in w.runs()] == ["complete"], rest


# ---------- how long an episode may take ----------

#: Eight rollouts, two of them of the one condition whose agent sleeps past the limit.
LIMITED = ("--target", "agent:stuck", "--replicates", "2", "--max-mde", "1", "--episode-timeout", "2")
#: What the end of such a sweep prints after its next sweep: how to look at the episodes that timed out.
LOOK = f"{COMMAND} inspect first --event episode_timeout --limit 3"


@pytest.mark.parametrize("backend", ["local", "modal"])
def test_the_next_sweep_gives_an_episode_the_time_that_was_typed(here: Path, backend: str) -> None:
    (here / "prove.toml").write_text(SPEC + (MODAL_TABLE if backend == "modal" else ""), encoding="utf-8")
    first = prove(here, "sweep", "--yes", "--name", "first", *LIMITED)
    assert first.code == 0 and timed_out(here) == [2], first
    assert first.nexts == [f"{COMMAND} sweep --pair-with first {' '.join(LIMITED)}", LOOK], first
    second = follow(here, first.nexts[0], "--yes")
    assert second.code == 0 and timed_out(here) == [2, 2], second
    assert [m["backend"] for m in manifests(here)] == [backend] * 2, manifests(here)


@pytest.mark.parametrize("backend", ["local", "modal"])
def test_the_rest_of_a_stopped_sweep_gives_an_episode_the_time_that_was_typed(here: Path, backend: str) -> None:
    (here / "prove.toml").write_text(SPEC + (MODAL_TABLE if backend == "modal" else ""), encoding="utf-8")
    stopped = prove(here, "sweep", "--yes", "--name", "first", *LIMITED, "--batch-size", "1", "--max-rollouts", "1")
    assert stopped.code == 3 and timed_out(here) == [0], stopped
    ran = "--backend modal " if backend == "modal" else ""  # a stopped sweep's line says so, typed or not
    assert only(stopped) == f"{COMMAND} sweep --resume --target agent:stuck --replicates 2 {ran}--episode-timeout 2", stopped
    rest = follow(here, only(stopped), "--yes")
    assert rest.code == 0 and timed_out(here) == [2], rest
    sized = "--target agent:stuck --replicates 2 --max-mde 1"
    assert rest.nexts == [f"{COMMAND} sweep --pair-with first {sized} {ran}--episode-timeout 2", LOOK], rest


def test_the_lines_after_a_trial_give_an_episode_the_time_that_was_typed(here: Path) -> None:
    tried = prove(here, "sweep", "--try", "--yes", *LIMITED)
    assert tried.code == 0 and only(tried) == f"{COMMAND} sweep {' '.join(LIMITED)}", tried
    swept = follow(here, only(tried), "--yes")
    assert swept.code == 0 and timed_out(here) == [2], swept
    case = ("--config", '{"cell":"b","kind":"y"}', "--seed", "7")
    failed = prove(here, "sweep", "--try", "--yes", "--target", "agent:stuck", "--episode-timeout", "2", *case)
    again = only(failed)
    assert failed.code != 0 and "--episode-timeout 2" in again, failed
    assert follow(here, again, "--yes").code == failed.code, again


# ---------- a sweep file whose name begins with - ----------


@pytest.fixture
def dashed(here: Path) -> Path:
    (here / "prove.toml").rename(here / "-x.toml")
    return here


def test_a_sweep_file_named_like_an_option_is_read_as_a_file_in_the_next_sweep(dashed: Path) -> None:
    first = prove(dashed, "sweep", "--yes", "--max-mde", "1", "--name", "first", "--", "-x.toml")
    assert only(first) == f"{COMMAND} sweep --pair-with first --max-mde 1 -- -x.toml", first
    compared = prove(dashed, "diff")
    assert only(compared) == only(first), compared
    second = follow(dashed, only(first).replace(" -- ", " --yes -- "))
    assert second.code == 0 and len(manifests(dashed)) == 2, second


def test_a_sweep_file_named_like_an_option_is_read_as_a_file_in_a_stopped_sweeps_line(dashed: Path) -> None:
    stopped = prove(dashed, "sweep", "--yes", "--max-mde", "1", "--max-rollouts", "9", "--max-cost", "2", "--", "-x.toml")
    assert only(stopped) == f"{COMMAND} sweep --resume --max-cost 2 -- -x.toml", stopped
    rest = follow(dashed, only(stopped).replace(" -- ", " --yes -- "))
    assert rest.code == 0 and [m["status"] for m in manifests(dashed)] == ["complete"], rest


def test_a_sweep_file_named_like_an_option_is_read_as_a_file_in_the_lines_of_a_trial(dashed: Path) -> None:
    tried = prove(dashed, "sweep", "--try", "--yes", "--max-mde", "1", "--", "-x.toml")
    assert only(tried) == f"{COMMAND} sweep --max-mde 1 -- -x.toml", tried
    assert follow(dashed, only(tried).replace(" -- ", " --yes -- ")).code == 0
    case = ("--config", '{"cell":"a","kind":"x"}', "--seed", "7")
    named = prove(dashed, "sweep", "--try", "--yes", *case, "--", "-x.toml")
    assert named.code == 0 and only(named) == f"{COMMAND} sweep --dry-run -- -x.toml", named
    dry = follow(dashed, only(named))
    assert dry.code in (0, 1) and "unrecognized arguments" not in dry.err, dry
    failed = prove(dashed, "sweep", "--try", "--yes", "--target", "agent:leaves", "--config", '{"cell":"b","kind":"x"}',
                   "--seed", "7", "--", "-x.toml")
    again = only(failed)
    assert failed.code != 0 and again.startswith(f"{COMMAND} sweep --try --target ") and again.endswith(" -- -x.toml"), failed
    assert follow(dashed, again.replace(" -- ", " --yes -- ")).code == 0, again


def test_a_sweep_file_with_the_name_of_an_option_stays_in_the_line_that_leaves_the_option_out(here: Path) -> None:
    """The commands that drop a typed ``--resume`` or ``--dry-run`` drop the option, not the file."""
    (here / "prove.toml").rename(here / "--resume")
    refused = prove(here, "sweep", "--resume", "--max-mde", "1", "--", "--resume")
    assert refused.code == 1 and only(refused) == f"{COMMAND} sweep --max-mde 1 -- --resume", refused
    assert follow(here, only(refused).replace(" -- ", " --yes -- ")).code == 0
    for option in ("--dry-run", "--ladder"):
        (here / "--resume").rename(here / option)
        tried = prove(here, "sweep", "--try", "--max-mde", "1", option, "--", option)
        assert tried.code == 2 and tried.nexts[0] == f"{COMMAND} sweep --try --max-mde 1 -- {option}", tried
        assert follow(here, tried.nexts[0].replace(" -- ", " --yes -- ")).code == 0
        (here / option).rename(here / "--resume")


def test_a_sweep_file_named_like_an_option_is_read_as_a_file_in_inspects_line(dashed: Path) -> None:
    assert prove(dashed, "sweep", "--yes", "--max-mde", "1", "--name", "first", "--", "-x.toml").code == 0
    seen = prove(dashed, "inspect", "first", "--event", "bad", "--limit", "1")
    (command,) = [n for n in seen.nexts if " sweep " in n]
    assert command.startswith(f"{COMMAND} sweep --try --target agent:before ") and command.endswith(" -- -x.toml"), command
    tried = follow(dashed, command.replace(" -- ", " --yes -- "))
    assert tried.code == 0 and 'returned "bad"' in tried.out, tried


def test_a_sweep_file_named_like_an_option_is_read_as_a_file_after_init_and_where(tmp_path: Path) -> None:
    made = prove(tmp_path, "init", "--example", "--out=-y.toml")
    assert made.code == 0 and only(made) == f"{COMMAND} sweep -- -y.toml", made
    here_ = prove(tmp_path, "where", "local", "--spec=-y.toml", "--yes")
    assert here_.code == 0 and only(here_) == f"{COMMAND} sweep -- -y.toml", here_
    plan = follow(tmp_path, only(here_).replace("sweep --", "sweep --dry-run --"))
    assert plan.code in (0, 1) and "unrecognized arguments" not in plan.err, plan


def test_a_sweep_file_named_like_an_option_is_read_as_a_file_by_where(dashed: Path) -> None:
    (dashed / "-x.toml").write_text(SPEC + MODAL_TABLE + '\n[cloud]\nprovider = "aws"\n', encoding="utf-8")
    refused = prove(dashed, "sweep", "--dry-run", "--max-mde", "1", "--", "-x.toml")
    (said,) = errors(refused)
    found = re.search(rf"keep one table with ({COMMAND} where \S+) cloud, modal or local$", said)
    assert found is not None and found[1] == f"{COMMAND} where --spec=-x.toml", said
    kept = follow(dashed, f"{COMMAND} where local --spec=-x.toml", "--yes")
    assert kept.code == 0 and "[cloud]" not in (dashed / "-x.toml").read_text(encoding="utf-8"), kept
    (dashed / "-x.toml").write_text(SPEC + '\n[burla]\nhead_url = "https://example.invalid"\n', encoding="utf-8")
    moved = prove(dashed, "sweep", "--dry-run", "--max-mde", "1", "--", "-x.toml")
    assert only(moved) == f"{COMMAND} where cloud --spec=-x.toml", moved
    taken = follow(dashed, only(moved))
    assert "expected one argument" not in taken.err and "unrecognized arguments" not in taken.err, taken


# ---------- the sweep after a trial ----------


def test_the_sweep_after_a_trial_keeps_the_backend_and_the_cap(here: Path) -> None:
    (here / "prove.toml").write_text(SPEC, encoding="utf-8")
    where = ("--backend", "modal", "--concurrency", "2", "--max-cost", "4", "--est-seconds", "3")
    tried = prove(here, "sweep", "--try", "--yes", "--max-mde", "1", *where)
    assert tried.code == 0 and only(tried) == f"{COMMAND} sweep --max-mde 1 {' '.join(where)}", tried
    swept = follow(here, only(tried), "--yes")
    assert swept.code == 0 and manifests(here)[0]["backend"] == "modal", swept


@pytest.mark.parametrize("priced", [True, False], ids=["priced", "not-priced"])
def test_the_sweep_after_a_trial_has_the_cap_only_where_it_holds_something(here: Path, priced: bool) -> None:
    """A trial takes a cap with a note and is not held to it. A sweep on this machine of a spec that prices no call
    refuses one, so the line that follows the trial leaves it out."""
    (here / "prove.toml").write_text(SPEC + (PRICED if priced else ""), encoding="utf-8")
    tried = prove(here, "sweep", "--try", "--yes", "--max-mde", "1", "--max-cost", "2")
    assert tried.code == 0, tried
    assert only(tried) == f"{COMMAND} sweep --max-mde 1" + (" --max-cost 2" if priced else ""), tried
    assert follow(here, only(tried), "--yes").code == 0


# ---------- any other value that begins with - ----------

KEPT = "--store=-kept"
#: The yes and the size a sweep of 20 replicates a condition needs.
GO = ("--yes", "--max-mde", "1")
#: What a store's first sweep is offered as where no sweep file is found, and the same with its two words filled in.
FORM = "sweep SPEC.toml --target pkg.module:rollout"
FILLED = "sweep mine.toml --target agent:before"
#: An error whose text ends on a line that begins with ``-``: the word ``inspect`` finds it by.
LISTS = '''

def lists(cfg, seed):
    raise ValueError("two fields are missing:\\n-b: not given")
'''


def test_a_store_named_like_an_option_is_read_from_the_first_sweep_to_the_dashboard(here: Path) -> None:
    none = prove(here, KEPT, "runs")
    assert none.nexts[0] == f"{COMMAND} --store=-kept sweep", none
    first = follow(here, none.nexts[0], *GO, "--name", "one")
    assert first.code == 0 and only(first) == f"{COMMAND} sweep --pair-with one --max-mde 1 --store=-kept", first
    alone = prove(here, "diff", KEPT)
    assert only(alone) == only(first), alone
    second = follow(here, only(first), "--yes", "--target", "agent:after", "--name", "two")
    assert second.code == 0 and only(second) == f"{COMMAND} diff --store=-kept", second
    compared = follow(here, only(second))
    assert compared.code == 0 and only(compared) == f"{COMMAND} report --x cell --y kind --store=-kept", compared
    reported = follow(here, only(compared))
    assert reported.code == 0 and only(reported) == f"{COMMAND} ui --store=-kept", reported
    built = follow(here, only(reported))
    assert built.code == 0 and "-kept/.poisson/ui/index.html" in built.out, built
    assert len(manifests(here, "-kept")) == 2 and not (here / "prove-runs").exists()


def test_a_store_with_a_space_in_its_name_is_in_one_word_however_it_was_typed(here: Path) -> None:
    """``-`` and a space is the one name the command line reads in two words, so it can be typed so."""
    first = prove(here, "sweep", *GO, "--store", "-my runs", "--name", "one")
    assert first.code == 0 and only(first) == f'{COMMAND} sweep --pair-with one --max-mde 1 "--store=-my runs"', first
    second = follow(here, only(first), "--yes")
    assert second.code == 0 and len(manifests(here, "-my runs")) == 2, second


def test_a_store_named_like_an_option_is_read_in_the_lines_that_go_on_with_a_sweep(here: Path) -> None:
    tried = prove(here, "sweep", "--try", *GO, KEPT)
    assert tried.code == 0 and only(tried) == f"{COMMAND} sweep --max-mde 1 --store=-kept", tried
    stopped = follow(here, only(tried), "--yes", "--name", "one", "--max-rollouts", "9")
    assert stopped.code == 3 and only(stopped) == f"{COMMAND} sweep --resume --store=-kept", stopped
    rest = follow(here, only(stopped), "--yes")
    assert rest.code == 0 and [m["status"] for m in manifests(here, "-kept")] == ["complete"], rest


def test_a_store_named_like_an_option_is_read_in_the_lines_that_look_into_it(here: Path) -> None:
    assert prove(here, "sweep", *GO, KEPT, "--name", "one").code == 0
    seen = prove(here, KEPT, "inspect", "one", "--event", "bad", "--limit", "1")
    (command,) = [n for n in seen.nexts if " sweep " in n]
    assert command.startswith(f"{COMMAND} sweep --try --target agent:before ") and command.endswith(" --store=-kept"), command
    assert 'returned "bad"' in follow(here, command, "--yes").out
    refused = prove(here, "runs", "--baseline", KEPT)
    assert refused.nexts[0] == f"{COMMAND} runs --json --baseline --store=-kept", refused
    assert follow(here, refused.nexts[0]).code == 0
    unknown = prove(here, KEPT, "diff", "nosuch", "one")
    assert only(unknown) == f"{COMMAND} --store=-kept runs", unknown
    assert follow(here, only(unknown)).code == 0
    (here / "-kept" / "trace-names.toml").write_text('version = 1\n\n[names]\n"old" = "gone"\n', encoding="utf-8")
    stale = prove(here, KEPT, "runs")
    assert only(stale) == "poisson-trace name old --forget --store=-kept", stale  # Trace's command, which is not installed here


@pytest.mark.parametrize("argv", [("runs",), ("diff",)])
@pytest.mark.parametrize("folder", ["missing", "empty"])
def test_a_store_named_like_an_option_is_read_in_the_form_of_a_first_sweep(here: Path, folder: str, argv: tuple[str, ...]) -> None:
    (here / "prove.toml").rename(here / "mine.toml")
    if folder == "empty":
        (here / "-kept").mkdir()
    done = prove(here, KEPT, *argv)
    assert done.nexts[0] == f"{COMMAND} --store=-kept {FORM}", done
    swept = follow(here, done.nexts[0].replace(FORM, FILLED), *GO)
    assert swept.code == 0 and len(manifests(here, "-kept")) == 1, swept


def test_an_error_and_a_store_named_like_options_are_read_by_inspect(here: Path) -> None:
    """The whole of a sweep on this machine, the first batch of one on Modal, and a comparison of such a run."""
    (here / "agent.py").write_text(AGENT + LISTS, encoding="utf-8")
    (here / "prove.toml").write_text(SPEC + MODAL_TABLE, encoding="utf-8")
    errored = "--event=-b --limit 3 --store=-kept"
    whole = prove(here, "sweep", *GO, KEPT, "--target", "agent:lists", "--name", "one", "--backend", "local")
    assert whole.code == 3 and only(whole) == f"{COMMAND} inspect latest {errored}", whole
    batch = prove(here, "sweep", *GO, KEPT, "--target", "agent:lists", "--name", "two")
    assert batch.code == 3 and only(batch) == f"{COMMAND} inspect two {errored}", batch
    compared = prove(here, KEPT, "diff", "one", "one")
    assert compared.nexts == [f"{COMMAND} inspect one {errored}"], compared
    for command in (only(whole), only(batch), only(compared)):
        seen = follow(here, command)
        assert seen.code == 0 and 'with outcome or error "-b"' in seen.out, seen


def test_a_store_named_like_an_option_is_read_after_the_note_on_a_dashboard_not_refreshed(here: Path) -> None:
    assert prove(here, "sweep", *GO, KEPT, "--name", "one").code == 0
    assert prove(here, "sweep", *GO, KEPT, "--name", "two", "--pair-with", "one").code == 0
    assert prove(here, "diff", KEPT, "--event", "ok", "--save").code == 0 and prove(here, "ui", KEPT).code == 0
    dot = here / "-kept" / ".poisson"
    mode = dot.stat().st_mode
    dot.chmod(stat.S_IRUSR | stat.S_IXUSR)  # the pages are rebuilt beside the ones that stand
    try:
        skip_if_still_writable(dot)
        done = prove(here, "diff", KEPT, "--event", "bad", "--save")
    finally:
        dot.chmod(mode)
    (note,) = [line for line in done.err.splitlines() if "were not refreshed" in line]
    command = note.rpartition("; run ")[2]
    assert command == f"{COMMAND} ui --store=-kept", note
    assert follow(here, command).code == 0


def test_a_store_named_like_an_option_is_read_in_the_terminal_apps_lines(here: Path) -> None:
    from poisson_prove._cli_app import ProveApp

    assert prove(here, "sweep", *GO, KEPT, "--name", "one").code == 0
    command = ProveApp(store="-kept").on_store(f"{COMMAND} runs")
    assert command == f"{COMMAND} runs --store=-kept"
    assert "1 run in -kept" in follow(here, command).out


def test_an_image_and_an_app_named_like_options_are_read_where_the_sweep_goes_on(here: Path) -> None:
    (here / "prove.toml").write_text(SPEC + MODAL_TABLE.replace("[modal.other]", "[modal.-other]"), encoding="utf-8")
    typed = "--app-name=-app --image=-other"
    tried = prove(here, "sweep", "--try", *GO, *typed.split())
    assert tried.code == 0 and only(tried) == f"{COMMAND} sweep --max-mde 1 {typed}", tried
    stopped = follow(here, only(tried), "--yes", "--name", "one", "--max-rollouts", "9")
    assert stopped.code == 3 and only(stopped) == f"{COMMAND} sweep --resume --backend modal {typed}", stopped
    rest = follow(here, only(stopped), "--yes")
    assert rest.code == 0 and only(rest) == f"{COMMAND} sweep --pair-with one --max-mde 1 --backend modal {typed}", rest
    second = follow(here, only(rest), "--yes")
    assert second.code == 0, second
    ran = [(m["environment"]["modal_app"], m["environment"]["image"]["python"]) for m in manifests(here)]
    assert ran == [("-app", "3.12")] * 2, ran


#: A sweep a script plans and stops, which prints the command that goes on with it: no command was typed.
SCRIPT = """
from poisson_prove import core
store = core.open_store("prove-runs", verb="sweep")
asked = {"max_mde": 1, "max_rollouts": 9, "backend": "modal", "image": "-other"}
print(core.start(core.plan(None, store=store, overrides=asked)).next[0])
"""


def test_an_image_named_like_an_option_is_read_after_a_sweep_a_script_stopped(here: Path) -> None:
    (here / "prove.toml").write_text(SPEC + MODAL_TABLE.replace("[modal.other]", "[modal.-other]"), encoding="utf-8")
    done = subprocess.run([sys.executable, "-c", SCRIPT], cwd=here, env=child_env(here), capture_output=True, text=True, timeout=300)
    command = done.stdout.strip()
    assert command == f"{COMMAND} sweep --resume --backend modal --image=-other", (command, done.stderr[-2000:])
    rest = follow(here, command, "--yes")
    assert rest.code == 0 and [m["status"] for m in manifests(here)] == ["complete"], rest


@pytest.fixture
def option_like(here: Path) -> Path:
    """The agent in a module whose name begins with ``-``."""
    (here / "agent.py").rename(here / "-agent.py")
    return here


def test_a_target_named_like_an_option_is_read_where_the_sweep_goes_on(option_like: Path) -> None:
    typed = "--target=-agent:before"
    tried = prove(option_like, "sweep", "--try", *GO, typed)
    assert tried.code == 0 and only(tried) == f"{COMMAND} sweep {typed} --max-mde 1", tried
    stopped = follow(option_like, only(tried), "--yes", "--name", "one", "--max-rollouts", "9")
    assert stopped.code == 3 and only(stopped) == f"{COMMAND} sweep --resume {typed}", stopped
    rest = follow(option_like, only(stopped), "--yes")
    assert rest.code == 0 and only(rest) == f"{COMMAND} sweep --pair-with one {typed} --max-mde 1", rest
    alone = prove(option_like, "diff")
    assert only(alone) == only(rest), alone
    seen = prove(option_like, "inspect", "one", "--event", "bad", "--limit", "1")
    (command,) = [n for n in seen.nexts if " sweep " in n]
    assert command.startswith(f"{COMMAND} sweep --try {typed} --config "), command
    assert 'returned "bad"' in follow(option_like, command, "--yes").out
    second = follow(option_like, only(rest), "--yes")
    assert second.code == 0 and [m["environment"]["import_path"] for m in manifests(option_like)] == ["-agent:before"] * 2, second


@pytest.mark.parametrize("typed", [("--target", "agent:after"), ()], ids=["over-a-typed-target", "over-the-files"])
def test_a_new_baseline_reads_a_target_named_like_an_option(here: Path, typed: tuple[str, ...]) -> None:
    """The earlier run's own agent, put where the changed one was typed, or after what was typed."""
    (here / "-agent.py").write_text(AGENT, encoding="utf-8")
    (here / "prove.toml").write_text(SPEC.replace("agent:before", "agent:after"), encoding="utf-8")
    assert prove(here, "sweep", *GO, "--target=-agent:before", "--name", "short").code == 0
    command, size = refused_for_its_baseline(here, *typed)
    assert command == f"{COMMAND} sweep --yes --target=-agent:before --replicates {size}", command
    swept = follow(here, command)
    assert swept.code == 0 and manifests(here)[-1]["environment"]["import_path"] == "-agent:before", swept


@pytest.mark.parametrize("typed", [("--target", "agent:after"), ()], ids=["over-a-typed-target", "over-the-files"])
def test_a_ladders_new_baseline_reads_a_target_named_like_an_option(here: Path, typed: tuple[str, ...]) -> None:
    """The earlier run is too short for the smaller change, so that row's command sweeps its agent again."""
    (here / "-agent.py").write_text(AGENT, encoding="utf-8")
    (here / "prove.toml").write_text(SPEC.replace("agent:before", "agent:after"), encoding="utf-8")
    assert prove(here, "sweep", *GO, "--target=-agent:before", "--name", "short").code == 0
    asked = prove(here, "sweep", "--ladder", "--max-mde", "0.6", "--pair-with", "short", *typed)
    (command,) = re.findall(r"^ *pick 0\.300 +(.+)$", asked.out, re.M)
    size = shlex.split(command)[-3]
    assert command == f"{COMMAND} sweep --target=-agent:before --replicates {size} --max-mde 0.3", asked
    swept = follow(here, command, "--yes")
    assert swept.code == 0 and manifests(here)[-1]["environment"]["import_path"] == "-agent:before", swept


def test_a_folder_a_file_and_a_target_named_like_options_are_read_by_init(tmp_path: Path) -> None:
    alone = prove(tmp_path, "init", "--repo=-demo")
    assert alone.code == 2 and alone.nexts[:2] == [f"{COMMAND} init --agent --repo=-demo", f"{COMMAND} init --demo --repo=-demo"], alone
    made = follow(tmp_path, alone.nexts[1])
    assert made.code == 0 and only(made) == f"{COMMAND} init --agent --repo=-demo", made
    assert follow(tmp_path, only(made)).code == 0 and (tmp_path / "-demo" / ".agents").is_dir()
    absent = prove(tmp_path, "where", "--spec=-y.toml")
    assert only(absent) == f"{COMMAND} init --out=-y.toml", absent
    assert follow(tmp_path, only(absent)).code == 0 and (tmp_path / "-y.toml").is_file()
    both = prove(tmp_path, "init", "--example", "--target=-agent:before")
    assert both.code == 2 and both.nexts[1] == f"{COMMAND} init --target=-agent:before", both
    assert follow(tmp_path, both.nexts[1]).code == 0
    assert 'target = "-agent:before"' in (tmp_path / "prove.toml").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def named_like_options(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two paired runs whose three axes and whose one bad outcome have names that begin with ``-``."""
    folder = tmp_path_factory.mktemp("named-like-options")
    agent = AGENT.replace('"bad"', '"-bad"')
    (folder / "agent.py").write_text(agent, encoding="utf-8")
    axes = SPEC.replace("[axes.cell]", "[axes.-cell]").replace("[axes.kind]", "[axes.-kind]")
    (folder / "prove.toml").write_text(axes + '\n[axes.-last]\ntype = "categorical"\nvalues = ["only"]\n', encoding="utf-8")
    assert prove(folder, "sweep", *GO, "--name", "one").code == 0
    assert prove(folder, "sweep", *GO, "--name", "two", "--target", "agent:after", "--pair-with", "one").code == 0
    return folder


def test_axes_and_an_outcome_named_like_options_are_read_in_the_command_a_refusal_fills_in(named_like_options: Path) -> None:
    placed = "--x=-cell --y=-kind"
    for argv, filled in (("report", f"{placed} --fix=-last=only"), ("inspect one", "--event=-bad"), ("check", "--event=-bad")):
        refused = prove(named_like_options, *argv.split())
        assert refused.code == 1 and only(refused) == f"{COMMAND} {argv} {filled}", refused
        followed = follow(named_like_options, only(refused), *(("--fail-on", "higher") if argv == "check" else ()))
        assert followed.code in ((0, 4) if argv == "check" else (0,)), followed


def test_axes_named_like_options_are_read_in_the_report_diff_offers(here: Path) -> None:
    axes = SPEC.replace("[axes.cell]", "[axes.-cell]").replace("[axes.kind]", "[axes.-kind]")
    (here / "prove.toml").write_text(axes, encoding="utf-8")
    assert prove(here, "sweep", *GO, "--name", "one").code == 0
    assert prove(here, "sweep", *GO, "--pair-with", "one").code == 0
    compared = prove(here, "diff")
    assert only(compared) == f"{COMMAND} report --x=-cell --y=-kind", compared
    assert follow(here, only(compared)).code == 0


def test_an_outcome_named_like_an_option_is_read_after_a_pair_that_declares_none(here: Path) -> None:
    (here / "agent.py").write_text(AGENT.replace('"ok"', '"-ok"'), encoding="utf-8")
    assert prove(here, "sweep", *GO, "--target", "agent:always", "--name", "one").code == 0
    second = prove(here, "sweep", *GO, "--target", "agent:always", "--pair-with", "one")
    assert second.code == 0 and only(second) == f"{COMMAND} diff --event=-ok", second
    refused = prove(here, "diff")
    assert refused.code == 1 and only(refused) == only(second), refused
    assert follow(here, only(refused)).code == 0


def test_an_outcome_named_like_an_option_is_read_in_the_command_on_its_page(named_like_options: Path) -> None:
    assert prove(named_like_options, "diff", "--event=-bad", "--save").code == 0 and prove(named_like_options, "ui").code == 0
    pages = (named_like_options / "prove-runs" / ".poisson" / "ui" / "runs").glob("*/episodes/*/*.html")
    said = {html.unescape(found) for page in pages for found in re.findall(rf">[^<]*printed by ({COMMAND} inspect [^<]*)<", page.read_text(encoding="utf-8"))}
    assert f'{COMMAND} inspect "one" --event=-bad' in said, said
    for command in said:
        assert follow(named_like_options, command).code == 0, command


# ---------- the new baseline ----------

SHORT = ("--replicates", "20", "--max-mde", "1")
CHANGE = ("--name", "change", "--note", "a new prompt")
SAID = (
    'error: underpowered design: run "short" has 20 replicates, and a sweep paired with it needs {n} on both sides; '
    "sweep a new baseline at {n}, then your change with --pair-with latest --replicates {n}"
)


def refused_for_its_baseline(here: Path, *typed: str) -> tuple[str, str]:
    """A change paired with a run too small for it: the first ``next:`` command, and the replicates it names."""
    refused = prove(here, "sweep", "--yes", "--pair-with", "short", *typed)
    assert refused.code == 1, refused
    words = shlex.split(refused.nexts[0])
    size = words[words.index("--replicates") + 1]
    assert errors(refused) == [SAID.format(n=size)], refused
    return refused.nexts[0], size


@pytest.mark.parametrize("typed", [("--target", "agent:after"), ("--target=agent:after",)], ids=["spaced", "joined"])
def test_the_new_baseline_sweeps_the_agent_the_earlier_run_called(here: Path, typed: tuple[str, ...]) -> None:
    assert prove(here, "sweep", "--yes", "--name", "short", *SHORT).code == 0
    command, size = refused_for_its_baseline(here, *typed, *CHANGE)
    assert command == f"{COMMAND} sweep --yes --replicates {size}", command
    baseline = follow(here, command)
    assert baseline.code == 0, baseline
    made = manifests(here)[-1]
    assert made["environment"]["import_path"] == "agent:before" and not made.get("note"), made
    # Then the change, as the sentence says it: paired with the new baseline, at its size.
    change = prove(here, "sweep", "--yes", *typed, *CHANGE, "--pair-with", "latest", "--replicates", size)
    assert change.code == 0, change
    assert manifests(here)[-1]["environment"]["import_path"] == "agent:after", manifests(here)[-1]


def test_the_new_baseline_names_the_earlier_runs_target_where_the_sweep_file_names_another(here: Path) -> None:
    """The earlier run was swept with ``--target``, and the change is the sweep file's own agent."""
    assert prove(here, "sweep", "--yes", "--name", "short", "--target", "agent:after", *SHORT).code == 0
    command, size = refused_for_its_baseline(here, *CHANGE)
    assert command == f"{COMMAND} sweep --yes --target agent:after --replicates {size}", command
    assert follow(here, command).code == 0
    assert manifests(here)[-1]["environment"]["import_path"] == "agent:after"


def test_the_new_baseline_keeps_the_typed_words_where_the_earlier_run_recorded_no_target(here: Path) -> None:
    assert prove(here, "sweep", "--yes", "--name", "short", *SHORT).code == 0
    (path,) = (here / "prove-runs").glob("*/manifest.json")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    del manifest["environment"]["import_path"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    command, size = refused_for_its_baseline(here, "--target", "agent:after", *CHANGE)
    assert command == f'{COMMAND} sweep --yes --target agent:after --name change --note "a new prompt" --replicates {size}', command
    assert follow(here, command).code == 0


# ---------- a bare -- ----------


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The agent's folder with two paired runs, ``one`` and ``two``, and a report already written to ``rep``."""
    folder = tmp_path_factory.mktemp("two-runs")
    (folder / "agent.py").write_text(AGENT, encoding="utf-8")
    (folder / "prove.toml").write_text(SPEC + PRICED, encoding="utf-8")
    assert prove(folder, "sweep", "--yes", "--max-mde", "1", "--name", "one").code == 0
    more = ("--name", "two", "--target", "agent:after", "--pair-with", "one")
    assert prove(folder, "sweep", "--yes", "--max-mde", "1", *more).code == 0
    (folder / "rep").mkdir()
    (folder / "rep" / "mine.txt").write_text("kept\n", encoding="utf-8")
    (folder / "a-file").write_text("", encoding="utf-8")
    return folder


#: What was typed before the ``--``, the arguments after it, and the option each ``next:`` line adds. ``serve``'s
#: line starts a server, so it is run below with ``--json``.
DASHED = {
    "more-replicates": ("sweep --dry-run", "prove.toml", ["--replicates {n}", "--max-mde {n}"]),
    "a-larger-cap": ("sweep --dry-run --max-mde 1 --max-cost 0.1", "prove.toml", ["--max-cost 0.80"]),
    "the-question-of-a-sweep": ("sweep --max-mde 1", "prove.toml", ["--yes"]),
    "the-question-of-a-trial": ("sweep --max-mde 1 --try", "prove.toml", ["--yes"]),
    "a-store-to-name": ("sweep --max-mde 1 --yes --store a-file", "prove.toml", ["--store PATH"]),
    "diff-json": ("diff --conversations --event bad", "one two", ["--json"]),
    "check-event": ("check", "one two", ["--event bad"]),
    "check-kind": ("check --event bad", "one two", ["--fail-on higher", "--event bad:failure"]),
    "report-axes": ("report --event bad", "one two", ["--x cell --y kind"]),
    "report-axes-of-one-run": ("report --event bad", "one", ["--x cell --y kind"]),
    "report-force": ("report --x cell --y kind --event bad --out rep", "one two", ["--force"]),
    "inspect-event": ("inspect", "one", ["--event bad"]),
}


@pytest.mark.parametrize("name", DASHED)
def test_an_option_a_command_adds_goes_before_a_bare_double_dash_and_is_taken(two_runs: Path, tmp_path: Path, name: str) -> None:
    typed, arguments, added = DASHED[name]
    folder = tmp_path / "folder"
    shutil.copytree(two_runs, folder)
    refused = prove(folder, *typed.split(), "--", *arguments.split())
    commands = [n for n in refused.nexts if n.startswith(COMMAND)]
    assert refused.code in (1, 2) and len(commands) == len(added), refused
    for command, option in zip(commands, added, strict=True):
        words = shlex.split(command)
        assert words[words.index("--") :] == ["--", *arguments.split()], command
        wanted, end = option.split(), words.index("--")
        at = words.index(wanted[0])
        assert at < end and all(got == want or want == "{n}" for got, want in zip(words[at:end], wanted)), command
        done = follow(folder, command.replace("PATH", "elsewhere"))
        # The runs' seeds are drawn, so a gate that reads its line passes (0) or fails (4).
        read = (0, 4) if typed.startswith("check") else (0,)
        assert (done.code in read and not errors(done)) or done.nexts, (command, done)
        assert done.code != 2 and "unrecognized arguments" not in done.err, (command, done)
        assert [e for e in errors(done) if e in errors(refused)] == [], (command, done)


def test_a_comparison_that_cannot_tell_its_event_names_one_before_a_bare_double_dash(here: Path) -> None:
    """Every episode of both runs ended in one outcome, so no event can be inferred."""
    for name, more in (("one", ()), ("two", ("--pair-with", "one"))):
        assert prove(here, "sweep", "--yes", "--max-mde", "1", "--target", "agent:always", "--name", name, *more).code == 0
    command = only(prove(here, "diff", "--", "one", "two"))
    assert command == f"{COMMAND} diff --event ok -- one two"
    done = follow(here, command)
    assert done.code == 0 and errors(done) == [], done


def test_serves_filled_command_is_read_with_a_bare_double_dash(two_runs: Path) -> None:
    """Read with ``--json``, which prints the picture's numbers and starts no server."""
    command = only(prove(two_runs, "serve", "--", "one", "two"))
    words = shlex.split(command)
    assert words[:6] == [COMMAND, "serve", "--x", "cell", "--y", "kind"] and words[-3:] == ["--", "one", "two"], command
    done = prove(two_runs, "serve", "--json", *words[2:])
    assert done.code == 0 and json.loads(done.out), (command, done)


def test_a_pair_with_an_imported_run_names_another_before_a_bare_double_dash(two_runs: Path, tmp_path: Path) -> None:
    folder = tmp_path / "folder"
    shutil.copytree(two_runs, folder)
    for path in (folder / "prove-runs").glob("*/manifest.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest["name"] == "two":
            path.write_text(json.dumps({**manifest, "backend": "import:table"}), encoding="utf-8")
    refused = prove(folder, "sweep", "--dry-run", "--max-mde", "1", "--pair-with=latest", "--", "prove.toml")
    assert refused.nexts == [
        f"{COMMAND} sweep --dry-run --max-mde 1 --pair-with=one -- prove.toml",
        f"{COMMAND} sweep --dry-run --max-mde 1 -- prove.toml",
    ], refused
    assert [follow(folder, command).code for command in refused.nexts] == [0, 0]
