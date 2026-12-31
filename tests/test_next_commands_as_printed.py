"""Every ``next:`` command runs as printed, and acts on what was typed.

A person copies a ``next:`` line and runs it. Each test here does the same: it runs a command in a
process of its own, takes the line it printed, and runs that line word for word. What is pinned:

- a sweep of the packaged example carries ``--replicates`` and ``--max-mde`` to its patched twin, and
  a run that ``--resume`` finished carries the size it was asked for, as if it had not stopped;
- a line carries the spec, the target and the store that were typed;
- a paired sweep whose ``diff`` could not choose its events ends on a ``diff`` that names one;
- a refusal that sends the reader to a page gives an address a browser opens;
- a dry run and a sweep take the same rollouts: every one their call can pass two values to.

The commands that go to a cloud account are in ``test_rb_cloud_names.py`` and
``test_rb_cloud_stop.py``, on the fakes of the cloud.
"""

from __future__ import annotations

import ast
import json
import re
import shlex
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import skip_if_still_writable
from shell_support import as_read
from test_next_chain import COMMAND, PLACEHOLDER, ROOT, SRC, Result, child_env

EXAMPLE_PATCHED = "poisson_prove.examples.mock_agent:rollout_patched"
#: A size the gate refuses unless the change accepted is typed too.
SIZE = ("--replicates", "40", "--max-mde", "0.6")

AGENT = """\
import functools

from poisson_prove import Episode


def _ended(how):
    return Episode(outcome=how, t=1.0, horizon=1.0)


def one(cfg, seed):
    return _ended("ok")


def tied(cfg, seed):
    return _ended("ok" if cfg["cell"] in ("a", "b", "c", "d") else "bad")


def many(cfg, seed):
    return _ended("ok" if cfg["cell"] == "a" else "bad " + cfg["cell"])


def errors(cfg, seed):
    raise ValueError("this rollout always raises")


def config_seed(config, seed):
    return _ended("ok" if isinstance(config, dict) and isinstance(seed, int) else "swapped")


def underscored(_cfg, _seed):
    return _ended("ok")


def positional_only(a, b, /):
    return _ended("ok")


def with_default(cfg, seed, retries=2, *, model="m"):
    return _ended("ok")


def stars(*args, **kwargs):
    return _ended("ok")


def _with_model(fn):
    @functools.wraps(fn)
    def called(cfg, seed):
        return fn("m", cfg, seed)

    return called


def _passed_on(fn):
    @functools.wraps(fn)
    def called(*args, **kwargs):
        return fn(*args, **kwargs)

    return called


@_with_model
def filled_in(model, cfg, seed):
    return _ended("ok" if model == "m" and isinstance(seed, int) else "swapped")


@_passed_on
def decorated(cfg, seed):
    return _ended("ok")


def no_argument():
    return _ended("ok")


def one_argument(cfg):
    return _ended("ok")


def three_arguments(cfg, seed, model):
    return _ended("ok")


def seed_by_name(cfg, *, seed):
    return _ended("ok")


def needs_a_keyword(cfg, seed, *, model):
    return _ended("ok")


def seed_first(seed, cfg):
    return _ended("ok")


@functools.wraps(config_seed)
def wrapped_in_one_argument(cfg):
    return config_seed(cfg, 0)


@functools.wraps(config_seed)
def wrapped_with_seed_by_name(cfg, *, seed):
    return config_seed(cfg, seed)
"""

SPEC = """\
target_id = "agent"
t_unit = "steps"
replicates = 200
target = "agent:one"

[axes.cell]
type = "categorical"
values = ["a", "b", "c", "d", "e", "f", "g", "h"]
"""


def prove(folder: Path, *argv: str) -> Result:
    """The command as a person types it, in ``folder``, its output read from a pipe."""
    done = subprocess.run(
        [sys.executable, "-m", "poisson_prove", *argv],
        cwd=folder,
        env=child_env(folder),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=300,
    )
    return Result(
        done.returncode,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"),
    )


def follow(folder: Path, command: str, *more: str) -> Result:
    """A printed ``next:`` command run as it is, word for word, as a real shell reads it."""
    words = as_read(command)
    assert words[0] == COMMAND, command
    return prove(folder, *words[1:], *more)


@pytest.fixture
def here(tmp_path: Path) -> Path:
    """A folder with an agent and a spec that is not the default ``prove.toml``."""
    (tmp_path / "agent.py").write_text(AGENT, encoding="utf-8")
    (tmp_path / "old.toml").write_text(SPEC, encoding="utf-8")
    return tmp_path


def only(result: Result) -> str:
    (command,) = result.nexts
    return command


def errors(result: Result) -> list[str]:
    return [line for line in result.err.splitlines() if line.startswith("error: ")]


# ---------- the packaged example ----------


@pytest.mark.parametrize("store", [(), ("--store", "s")], ids=["default-store", "store-typed"])
def test_the_examples_next_sweep_carries_the_size_typed_and_the_chain_runs_to_diff(
    tmp_path: Path, store: tuple[str, ...]
) -> None:
    assert prove(tmp_path, "init", "--example").code == 0
    first = prove(tmp_path, "sweep", "--yes", *SIZE, *store)
    assert first.code == 0, first
    command = only(first)
    assert shlex.split(command) == [
        COMMAND,
        "sweep",
        "--target",
        EXAMPLE_PATCHED,
        "--pair-with",
        "latest",
        *SIZE,
        *store,
    ], command
    second = follow(tmp_path, command, "--yes")
    assert second.code == 0, second
    compared = follow(tmp_path, only(second))
    assert compared.code == 0, compared


def test_the_examples_next_sweep_is_the_quickstarts_line_when_no_option_was_typed(
    tmp_path: Path,
) -> None:
    from poisson_prove.core import _ops

    after, then = _ops._after_sweep(
        {"typed": ["sweep"]}, _ops._empty_index(_ops.open_store(tmp_path)), "r", _ops.MOCK_ROLLOUT
    )
    assert (
        after == [f"{COMMAND} sweep --target {EXAMPLE_PATCHED} --pair-with latest"] and then is None
    )


@pytest.mark.parametrize("target", [None, "agent:tied"], ids=["the-example", "ones-own-agent"])
def test_a_resumed_sweep_ends_on_the_line_it_would_have_had_it_not_stopped(
    here: Path, target: str | None
) -> None:
    """``--resume`` is typed without the size, which the run remembers; the sweep paired with that
    run needs it all the same."""
    if target is None:
        assert prove(here, "init", "--example").code == 0
    spec, options = ([], []) if target is None else (["old.toml"], ["--target", target])
    size = ["--replicates", "20", "--max-mde", "0.8"]
    stopped = prove(here, "sweep", *spec, "--yes", *options, *size, "--max-rollouts", "9")
    assert stopped.code == 3, stopped
    finished = prove(here, "sweep", *spec, "--resume", "--yes", "--replicates", "20", *options)
    assert finished.code == 0, finished
    words = shlex.split(only(finished))
    assert (
        words[words.index("--max-mde") + 1] == "0.8"
        and words[words.index("--replicates") + 1] == "20"
    ), words
    second = follow(here, only(finished), "--yes")
    assert second.code == 0, second


def test_a_resume_that_types_no_size_ends_on_a_line_with_the_size_the_run_was_asked_for(
    here: Path,
) -> None:
    """And with the target: the spec names another, which is not the one the run called."""
    size = ["--replicates", "210", "--max-mde", "0.3"]
    first = ["--target", "agent:tied", *size, "--max-rollouts", "9"]
    assert prove(here, "sweep", "old.toml", "--yes", *first).code == 3
    finished = prove(here, "sweep", "old.toml", "--resume", "--yes")
    assert finished.code == 0, finished
    words = shlex.split(only(finished))
    assert (
        words[words.index("--replicates") + 1] == "210"
        and words[words.index("--max-mde") + 1] == "0.3"
    ), words
    assert words[words.index("--target") + 1] == "agent:tied", words
    second = follow(here, only(finished), "--yes")
    assert second.code == 0 and "agent:tied" in second.out, second


def test_a_resumed_run_that_was_named_and_stops_again_is_the_one_its_line_resumes(
    here: Path,
) -> None:
    """``--resume`` alone takes up the latest partial run, which is another one here."""
    for name in ("older", "newer"):
        stopped = prove(here, "sweep", "old.toml", "--yes", "--name", name, "--max-rollouts", "9")
        assert stopped.code == 3, stopped
    again = prove(here, "sweep", "old.toml", "--yes", "--resume", "older", "--max-rollouts", "9")
    assert again.code == 3, again
    finished = follow(here, only(again), "--yes")
    assert finished.code == 0 and 'run "older" (complete)' in finished.out, (again, finished)


# ---------- the spec, the target and the store that were typed ----------


def paired(here: Path, *more: str, target: str = "agent:tied") -> Result:
    """Two sweeps of ``old.toml`` into the store ``s``, the second paired with the first."""
    typed = ("sweep", "old.toml", "--store", "s", "--target", target, "--yes", *more)
    first = prove(here, *typed)
    assert first.code == 0, first
    second = prove(here, *typed, "--pair-with", "latest")
    assert second.code == 0, second
    return second


def test_diffs_next_report_reads_the_store_diff_read(here: Path) -> None:
    paired(here)
    compared = prove(here, "diff", "--store", "s", "--event", "bad")
    assert compared.code == 0, compared
    command = only(compared)
    assert shlex.split(command)[-2:] == ["--store", "s"] and command.count("--store") == 1, command
    document = prove(here, "diff", "--store=s", "--event", "bad", "--json")
    assert json.loads(document.out)["next"] == [command.removesuffix(" --store s")], document
    reported = follow(here, command, "--event", "bad", "--out", "out")
    assert reported.code == 0, reported


def test_a_saved_comparison_names_no_store_as_it_is_read_from_any_folder(here: Path) -> None:
    paired(here)
    shown = prove(here, "diff", "--save", "--store", "s", "--event", "bad")
    files = (here / "s").rglob("comparison.json")
    saved = [json.loads(path.read_text(encoding="utf-8"))["next"] for path in files]
    assert only(shown).endswith(" --store s") and only(shown).count("--store") == 1, shown
    assert saved == [[only(shown).removesuffix(" --store s")]], (saved, shown)


def test_diffs_next_names_no_store_when_none_was_typed(here: Path) -> None:
    for more in ([], ["--pair-with", "latest"]):
        assert prove(here, "sweep", "old.toml", "--target", "agent:tied", "--yes", *more).code == 0
    compared = prove(here, "diff", "--event", "bad")
    assert compared.code == 0 and "--store" not in only(compared), compared


def test_try_with_an_option_it_does_not_take_gives_the_trial_that_was_typed_without_it(
    here: Path,
) -> None:
    typed = ("sweep", "old.toml", "--store", "s", "--target", "agent:tied", "--try")
    for more in (["--dry-run"], ["--resume"], ["--pair-with", "latest"], ["--resume", "a-run"]):
        refused = prove(here, *typed, *more)
        assert refused.code == 2, refused
        assert refused.nexts == [f"{COMMAND} {' '.join(typed)}", f"{COMMAND} sweep --help"], refused
    tried = follow(here, refused.nexts[0], "--yes")
    assert tried.code == 0, tried


def test_runs_baseline_without_json_gives_the_line_for_the_store_typed(here: Path) -> None:
    paired(here)
    refused = prove(here, "runs", "--store", "s", "--baseline")
    assert refused.code == 2, refused
    listed = follow(here, refused.nexts[0])
    assert listed.code == 0 and len(json.loads(listed.out)["runs"]) == 2, (refused, listed)


def test_two_runs_with_no_condition_in_common_list_the_runs_of_the_store_typed(here: Path) -> None:
    assert prove(here, "sweep", "old.toml", "--store", "s", "--yes").code == 0
    other = SPEC.replace('["a", "b", "c", "d", "e", "f", "g", "h"]', '["y", "z"]')
    (here / "other.toml").write_text(other, encoding="utf-8")
    assert prove(here, "sweep", "other.toml", "--store", "s", "--yes").code == 0
    refused = prove(here, "diff", "--store", "s", "--event", "ok")
    assert refused.code == 1, refused
    assert follow(here, only(refused)).code == 0, refused


def test_a_resume_with_nothing_to_resume_gives_the_sweep_that_was_typed(here: Path) -> None:
    refused = prove(
        here, "sweep", "old.toml", "--store", "s", "--target", "agent:tied", "--resume", "--yes"
    )
    assert refused.code == 1 and "no partial run to resume" in refused.err, refused
    command = only(refused)
    assert command == f"{COMMAND} sweep old.toml --store s --target agent:tied --yes", command
    assert follow(here, command).code == 0


@pytest.mark.parametrize("store", ["a-file", "a-file/under"], ids=["a-file", "under-a-file"])
def test_a_store_that_cannot_hold_a_run_gives_the_sweep_typed_with_another_store_to_name(
    here: Path, store: str
) -> None:
    (here / "a-file").write_text("", encoding="utf-8")
    refused = prove(here, "sweep", "old.toml", "--store", store, "--target", "agent:tied", "--yes")
    assert refused.code == 1, refused
    command = only(refused)
    typed = f"{COMMAND} sweep old.toml --store PATH --target agent:tied --yes"
    assert command == typed, command
    assert follow(here, command.replace("PATH", "elsewhere")).code == 0


def test_the_note_on_a_dashboard_not_refreshed_names_the_store_typed(here: Path) -> None:
    paired(here)
    # The first save makes the folder a later one writes into.
    assert prove(here, "diff", "--store", "s", "--event", "ok", "--save").code == 0
    assert prove(here, "ui", "--store", "s").code == 0
    dot = here / "s" / ".poisson"
    mode = dot.stat().st_mode
    for typed in (["diff", "--event", "bad", "--save"], ["sweep", "old.toml", "--yes"]):
        # The pages are rebuilt beside the ones that stand, which a read-only folder refuses.
        dot.chmod(stat.S_IRUSR | stat.S_IXUSR)
        try:
            skip_if_still_writable(dot)
            done = prove(here, *typed, "--store", "s")
        finally:
            dot.chmod(mode)
        assert done.code == 0, done
        (note,) = [line for line in done.err.splitlines() if "were not refreshed" in line]
        assert note.endswith(f"; run {COMMAND} ui --store s"), note


# ---------- a comparison that cannot choose its events ----------


@pytest.mark.parametrize("target", ["one", "tied", "many"])
def test_a_paired_sweep_ends_on_a_diff_that_runs_when_no_outcome_is_declared(
    here: Path, target: str
) -> None:
    """One outcome alone, two that tie for the most frequent, and more than ``diff`` infers from:
    in each it cannot tell which outcomes are the events, and says so when none is named."""
    second = paired(here, target=f"agent:{target}")
    command = only(second)
    assert shlex.split(command)[:2] == [COMMAND, "diff"] and "--event" in command, command
    assert not PLACEHOLDER.search(command), command
    compared = follow(here, command)
    assert compared.code == 0, compared
    (then,) = [line for line in second.out.splitlines() if line.startswith("  then  ")]
    assert "[declare]" in then and "old.toml" in then, then


@pytest.mark.parametrize("target", ["one", "tied", "many"])
def test_the_refused_diff_gives_the_same_line_with_its_event_named(here: Path, target: str) -> None:
    paired(here, target=f"agent:{target}")
    refused = prove(here, "diff", "--store", "s", "--q", "0.1")
    assert refused.code == 1 and "cannot infer the event set" in refused.err, refused
    command = only(refused)
    assert not PLACEHOLDER.search(command), command
    assert "--store s" in command and "--q 0.1" in command, command
    assert follow(here, command).code == 0


def test_a_report_of_one_run_that_cannot_choose_its_events_names_one(here: Path) -> None:
    assert prove(here, "sweep", "old.toml", "--store", "s", "--yes").code == 0
    refused = prove(here, "report", "latest", "--x", "cell", "--store", "s", "--out", "out")
    assert refused.code == 1 and "cannot infer the event set" in refused.err, refused
    command = only(refused)
    assert not PLACEHOLDER.search(command), command
    assert follow(here, command).code == 0


def test_a_paired_sweep_with_a_declared_outcome_still_ends_on_the_bare_diff(here: Path) -> None:
    (here / "old.toml").write_text(
        SPEC + '\n[declare]\nfailures = ["bad"]\nsuccesses = ["ok"]\n', encoding="utf-8"
    )
    second = paired(here, target="agent:one")
    assert only(second) == f"{COMMAND} diff --store s", second
    assert "  then  " not in second.out, second
    assert follow(here, only(second)).code == 0


# ---------- the page a refusal names ----------


def test_a_refusal_names_a_page_by_an_address_whose_section_the_page_has(here: Path) -> None:
    refused = prove(here, "sweep", "old.toml", "--dry-run", "--target", "agent:one_argument")
    assert refused.code == 1, refused
    found = re.search(
        r"https://poissonlabs\.ai/docs/prove/your-own-agent/#([a-z-]+)", only(refused)
    )
    assert found, refused
    page = (ROOT / "docs" / "your-own-agent.md").read_text(encoding="utf-8")
    sections = {
        re.sub(r"[^a-z0-9 -]", "", line[3:].lower()).replace(" ", "-")
        for line in page.splitlines()
        if line.startswith("## ")
    }
    assert found[1] == "the-rollout-contract" and found[1] in sections, sections


def test_nothing_prove_prints_names_a_docs_file_of_the_repository() -> None:
    """``pip install`` brings no ``docs`` folder, so a path into it is a page the reader lacks.
    Docstrings and comments, which only a reader of the source sees, may name one."""
    named = []
    for path in sorted((SRC / "poisson_prove").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        prose = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in prose
            ):
                if re.search(r"(?<![\w/])docs/[\w./-]+\.md", node.value):
                    named.append(f"{path.name}:{node.lineno}")
    assert named == [], named


# ---------- the rollouts a sweep can call ----------

RUNS = {
    "config_seed": "(imports; takes (config, seed), given cfg and seed in that order)",
    "underscored": "(imports; takes (_cfg, _seed), given cfg and seed in that order)",
    "positional_only": "(imports; takes (a, b), given cfg and seed in that order)",
    "with_default": "(imports, takes cfg and seed)",
    "stars": "(imports; takes (*args, **kwargs), given cfg and seed in that order)",
    # What a decorator fills in is not the call's to give; one that passes all on takes the same.
    "filled_in": "(imports, takes cfg and seed)",
    "decorated": "(imports, takes cfg and seed)",
}
REFUSED = {
    "no_argument": "()",
    "one_argument": "(cfg)",
    "three_arguments": "(cfg, seed, model)",
    "seed_by_name": "(cfg, *, seed)",
    "needs_a_keyword": "(cfg, seed, *, model)",
    "seed_first": "(seed, cfg)",
    # The wrapper is what is called, whatever the function it wraps takes.
    "wrapped_in_one_argument": "(cfg)",
    "wrapped_with_seed_by_name": "(cfg, *, seed)",
}


@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_dry_run_passes_every_rollout_the_sweep_can_call(here: Path, name: str) -> None:
    typed = ("sweep", "old.toml", "--target", f"agent:{name}")
    checked = prove(here, *typed, "--dry-run")
    assert checked.code == 0, checked
    swept = prove(here, *typed, "--yes")
    assert swept.code == 0, swept
    line = f"  target  agent:{name} {RUNS[name]}"
    assert line in checked.out.splitlines() and line in swept.out.splitlines(), (checked, swept)
    (run,) = json.loads(prove(here, "runs", "--json").out)["runs"]
    assert run["outcomes"]["by_name"] == {"ok": 1600}, run["outcomes"]


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_dry_run_and_a_sweep_refuse_the_same_rollouts_in_the_same_words(
    here: Path, name: str
) -> None:
    typed = ("sweep", "old.toml", "--target", f"agent:{name}")
    checked, swept = prove(here, *typed, "--dry-run"), prove(here, *typed, "--yes")
    assert checked.code == swept.code == 1, (checked, swept)
    assert errors(checked) == errors(swept) and checked.nexts == swept.nexts, (checked, swept)
    assert errors(checked)[0].startswith(f"error: the target takes {REFUSED[name]}; "), checked
    assert not (here / "prove-runs").exists(), "a refused sweep stored a run"
