"""A ``next:`` command keeps what was typed, and does what the line above it says.

Each test runs a command, takes the ``next:`` line it printed and runs that line word for word.

- **Where the next sweep runs, and under which cap.** A finished sweep's next sweep is typed with the
  ``--backend``, the ``--max-cost`` and that backend's own options this one was typed with: on this
  machine, on Modal and on a cloud account. What the sweep file sets is not repeated. A comparison that
  finds one run in the store names the backend too; a run records no cap, so that line names none.
- **The new baseline.** When the earlier run of a pair is too small, the first command sweeps the agent
  that run called, not the changed one, and leaves out the name and the note typed for the change.
- **A bare ``--``.** An option a command adds to the words that were typed goes before the ``--`` that
  ends the options, where the command line reads it.

Modal is a stand-in for its client that runs the container's function in this machine's own process, and
the cloud is the fakes of ``rb_cloud_support``. No test here makes a paid call or needs an account.
"""

from __future__ import annotations

import json
import shlex
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from stop_support import FAKE_MODAL
from test_next_chain import COMMAND
from test_next_commands_as_printed import errors, follow, only, prove

PATCHED = "poisson_prove.examples.mock_agent:rollout_patched"
#: A size the power check passes for a change of 0.6, and its options as typed.
SIZE = ("--replicates", "40", "--max-mde", "0.6")

AGENT = """\
from poisson_prove import Episode


def _ended(how):
    return Episode(outcome=how, t=1.0, horizon=1.0)


def before(cfg, seed):
    return _ended("bad" if seed % 4 == 0 else "ok")


def after(cfg, seed):
    return _ended("bad" if seed % 4 == 1 else "ok")


def always(cfg, seed):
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
    words = shlex.split(line)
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
