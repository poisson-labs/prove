"""A printed command arrives as it was meant when it is pasted into sh, bash or zsh.

Python's ``shlex`` reads a line by a shell's quoting and by nothing else: to it ``#plan.toml`` and
``=plan.toml`` are words like any other. A shell drops the rest of the line at the first and puts a
command's path for the second (zsh). Each line here is given to the shells themselves
(``shell_support``), and what the command receives is compared with what was meant.

A shell's name in a test's id is the shell that ran it. ``sh`` and ``bash`` are never skipped; ``zsh`` is
skipped, by name, on a machine without it.
"""

from __future__ import annotations

import html
import json
import re
import string
from pathlib import Path

import pytest

from poisson_prove import _look
from shell_support import SHELLS, STARTED, arrived, as_read
from test_next_chain import COMMAND, Result
from test_next_commands_as_printed import errors, follow, only, prove
from test_next_lines_keep_what_was_typed import AGENT, MODAL_TABLE, SPEC, manifests

#: Names a person can give a file, a folder, an outcome or an axis, and a shell reads as something else.
HARD = ("#plan.toml", "=plan.toml", "-x.toml", "two words", "a'b", 'a"b', "a$b", "a!b", "a;b", "a*b", "~plan.toml", "prüfung–1")
shells = pytest.mark.parametrize("shell", [
    pytest.param(name, marks=pytest.mark.skipif(name == "zsh" and name not in SHELLS, reason="zsh is not on this machine"))
    for name in STARTED])


# ---------- one word ----------


@shells
def test_every_character_arrives_wherever_it_stands_in_a_word(shell: str) -> None:
    """Every printable ASCII character alone, first, last, inside, doubled and after an option's ``=``; the hard
    names; and ``=ls``, a command zsh does find."""
    words = [w for c in string.printable[:95] for w in (c, f"{c}ab", f"ab{c}", f"a{c}b", f"{c}{c}a", f"--x={c}a", f"{c}1")]
    words += [*HARD, "", "=ls", "#", "#2", "a!!b", "!!", "a\\", "$(ls)", "`ls`", "$HOME", "~", "{a,b}", "a\nb"]
    got = arrived(shell, [_look.command(COMMAND, "sweep", w, "--resume") for w in words])
    assert got == [["sweep", w, "--resume"] for w in words]


def test_an_ordinary_word_is_printed_as_it_is() -> None:
    inside = "_./:@%+=,#-"
    for word in ("plan.toml", "a#b", "a=b", "a#", "a=", "--fix", "-x", "--store=-kept", "--config=#a", "k=v", *(f"a{c}b" for c in inside)):
        assert _look.command(COMMAND, word) == f"{COMMAND} {word}"
    assert [_look.word(w) for w in ("#2", "=plan.toml", "#", "=")] == ['"#2"', '"=plan.toml"', '"#"', '"="']


def test_a_sentence_gives_a_value_back_without_the_quotes_only_a_command_needs() -> None:
    assert [_look.shown(w) for w in ("#2", "=x", "a", "two words")] == ["#2", "=x", "a", '"two words"']


# ---------- the lines Prove prints ----------

#: The yes and the size a sweep of 20 replicates a condition needs.
GO = ("--yes", "--max-mde", "1")
hard = pytest.mark.parametrize("name", HARD)


@pytest.fixture
def here(tmp_path: Path) -> Path:
    (tmp_path / "agent.py").write_text(AGENT, encoding="utf-8")
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    return tmp_path


def opt(flag: str, value: str) -> list[str]:
    """An option as it has to arrive: a value that begins with ``-`` in one word with it."""
    return [f"{flag}={value}"] if value.startswith("-") else [flag, value]


def filed(file: str, *options: str) -> list[str]:
    """``sweep`` with its file, which stands behind a bare ``--`` where it begins with ``-``."""
    return [COMMAND, "sweep", *([*options, "--", file] if file.startswith("-") else [file, *options])]


def line_of(result: Result, meant: list[str]) -> str:
    """The one line ``result`` ends on, once every shell here has read ``meant`` from it."""
    line = only(result)
    assert as_read(line) == meant, (line, meant)
    return line


def go(folder: Path, line: str) -> Result:
    """A printed sweep, as the shells read it, with its yes given."""
    words = as_read(line)
    assert words[:2] == [COMMAND, "sweep"], line
    done = prove(folder, "sweep", "--yes", *words[2:])
    assert done.code == 0, (line, done)
    return done


@hard
def test_a_file_a_store_a_run_and_a_target_arrive_in_the_lines_that_go_on_with_a_sweep(tmp_path: Path, name: str) -> None:
    """The line of a stopped sweep, of the next one and of the comparison, each run as printed."""
    store, module, run = f"{name}-kept", name.replace(".", "/"), "one" if name[0] in "#-" else name
    source = tmp_path / f"{module}.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(AGENT, encoding="utf-8")
    (tmp_path / name).write_text(SPEC, encoding="utf-8")
    target = opt("--target", f"{name}:before")
    typed = [*GO, *target, *opt("--store", store), "--name", run]
    stopped = prove(tmp_path, "sweep", *typed, "--max-rollouts", "9", "--", name)
    assert stopped.code == 3, stopped
    rest = go(tmp_path, line_of(stopped, filed(name, "--resume", *target, *opt("--store", store))))
    after = filed(name, "--pair-with", run, *target, "--max-mde", "1", *opt("--store", store))
    second = go(tmp_path, line_of(rest, after))
    compared = prove(tmp_path, *as_read(line_of(second, [COMMAND, "diff", *opt("--store", store)]))[1:])
    assert compared.code == 0, compared
    assert [m["status"] for m in manifests(tmp_path, store)] == ["complete"] * 2
    assert not (tmp_path / "prove-runs").exists()


@hard
def test_an_outcome_and_an_axis_arrive_in_the_lines_that_look_at_a_run(here: Path, name: str) -> None:
    (here / "agent.py").write_text(AGENT.replace('"bad"', json.dumps(name)), encoding="utf-8")
    (here / "prove.toml").write_text(SPEC.replace("[axes.cell]", f"[axes.{json.dumps(name)}]"), encoding="utf-8")
    assert prove(here, "sweep", *GO, "--name", "one").code == 0
    assert prove(here, "sweep", *GO, "--name", "two", "--target", "agent:after", "--pair-with", "one").code == 0
    asked = prove(here, "inspect", "one", "--limit", "1")
    seen = follow(here, line_of(asked, [COMMAND, "inspect", "one", "--limit", "1", *opt("--event", name)]))
    assert seen.code == 0, seen
    compared = prove(here, "diff", "--store", "prove-runs")
    across, down = sorted([name, "kind"])
    placed = [*opt("--x", across), *opt("--y", down), "--store", "prove-runs"]
    line = line_of(compared, [COMMAND, "report", *placed])
    assert [_look.split(c) for c in json.loads(prove(here, "diff", "--json").out)["next"]] == [[COMMAND, "report", *placed[:-2]]]
    assert follow(here, line).code == 0


@hard
def test_a_file_arrives_in_the_sentence_that_names_where(here: Path, name: str) -> None:
    """The sentence gives three words to choose from; one of them is put for the three, as a person does."""
    (here / name).write_text(SPEC + MODAL_TABLE + '\n[cloud]\nprovider = "aws"\n', encoding="utf-8")
    refused = prove(here, "sweep", "--dry-run", "--max-mde", "1", "--", name)
    (said,) = errors(refused)
    printed = said.partition("keep one table with ")[2]
    assert printed.endswith(" cloud, modal or local"), said
    words = as_read(printed.removesuffix(" cloud, modal or local") + " local")
    assert words == [COMMAND, "where", *opt("--spec", name), "local"], said
    kept = prove(here, *words[1:], "--yes")
    assert kept.code == 0 and "[cloud]" not in (here / name).read_text(encoding="utf-8"), kept


def test_a_store_arrives_in_the_form_of_a_first_sweep_and_in_the_terminal_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from poisson_prove import core
    from poisson_prove._cli_app import ProveApp
    from poisson_prove.core._ops import _first_sweep

    monkeypatch.chdir(tmp_path)
    form = ["sweep", "SPEC.toml", "--target", "pkg.module:rollout"]
    for name in HARD:
        (tmp_path / name).mkdir()
        (line,) = core.runs(core.open_store(name)).next
        assert as_read(line) == [COMMAND, *opt("--store", name), *form]
        assert as_read(_first_sweep(Path(name))) == [COMMAND, *opt("--store", name), *form]
        app = ProveApp(store=name)
        report = _look.command(COMMAND, "report", *opt("--x", name))
        assert as_read(app.on_store(report)) == [COMMAND, "report", *opt("--x", name), *opt("--store", name)]
        dashed = f"{COMMAND} sweep --max-mde 1 -- -x.toml"
        assert as_read(app.on_store(dashed)) == [COMMAND, "sweep", "--max-mde", "1", *opt("--store", name), "--", "-x.toml"]


def test_every_outcome_arrives_in_the_command_on_its_page(here: Path) -> None:
    """The dashboard's episode pages of two runs whose rollouts end in each of the hard names. The salt
    is typed, since one drawn at random leaves out one of the twelve names about once in 2,000."""
    ends = f'\n\nNAMES = {HARD!r}\n\n\ndef hard(cfg, seed):\n    return _ended("ok" if seed % 2 else NAMES[seed // 2 % len(NAMES)])\n'
    (here / "agent.py").write_text(AGENT + ends, encoding="utf-8")
    run = 'a "run" $1'
    for name, more in ((run, ("--salt", "0123456789abcdef")), ("two", ("--pair-with", run))):
        assert prove(here, "sweep", *GO, "--replicates", "60", "--target", "agent:hard", "--name", name, *more).code == 0
    assert prove(here, "diff", *(w for name in HARD for w in opt("--event", name)), "--save").code == 0
    assert prove(here, "ui").code == 0
    pages = (here / "prove-runs" / ".poisson" / "ui" / "runs").glob("*/episodes/*/*.html")
    said = {html.unescape(found) for page in pages for found in re.findall(rf">[^<]*printed by ({COMMAND} inspect [^<]*)<", page.read_text(encoding="utf-8"))}
    read = [as_read(line) for line in said]
    assert sorted(read) == sorted([COMMAND, "inspect", name, *opt("--event", event)] for name in (run, "two") for event in HARD)
    assert f'{COMMAND} inspect "two" --event "two words"' in said, said
    for line in (f'{COMMAND} inspect "two" --event "two words"', next(c for c in said if "\\$1" in c)):
        assert follow(here, line).code == 0, line


# ---------- a run's number ----------


def test_a_runs_number_is_quoted_in_a_command_and_bare_in_a_sentence(here: Path) -> None:
    for name in ("one", "two"):
        assert prove(here, "sweep", *GO, "--name", name).code == 0
    asked = prove(here, "inspect", "#2")
    assert only(asked) == f'{COMMAND} inspect "#2" --event bad', asked
    seen = follow(here, only(asked))
    assert seen.code == 0 and 'in run "one"' in seen.out, seen
    unknown = prove(here, "inspect", "#9")
    assert "there is no run #9" in unknown.err, unknown
    seed = prove(here, "sweep", "--try", "--seed", "#5")
    assert errors(seed)[0].endswith("; got #5"), seed
    config = prove(here, "sweep", "--try", "--config", "@#5.json")
    assert "the file #5.json cannot be read" in errors(config)[0], config


def test_the_errors_log_holds_the_command_as_a_shell_reads_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from poisson_prove import cli

    monkeypatch.setenv("HOME", str(tmp_path))
    cli._record_failure(["sweep", "=plan.toml", "--store", "two words"], ValueError("no"))
    (logged,) = [line for line in (tmp_path / ".cache/poisson-prove/errors.log").read_text(encoding="utf-8").splitlines() if "plan.toml" in line]
    assert as_read(f"{COMMAND} {logged.partition('  ')[2]}") == [COMMAND, "sweep", "=plan.toml", "--store", "two words"]


# ---------- an axis typed in one word ----------


@pytest.fixture(scope="module")
def two_axes(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("two-axes")
    (folder / "agent.py").write_text(AGENT, encoding="utf-8")
    (folder / "prove.toml").write_text(SPEC, encoding="utf-8")
    assert prove(folder, "sweep", *GO, "--name", "one").code == 0
    assert prove(folder, "sweep", *GO, "--name", "two", "--target", "agent:after", "--pair-with", "one").code == 0
    return folder


@pytest.mark.parametrize(("typed", "added"), [
    ("--y=cell", "--x kind"), ("--y cell", "--x kind"), ("--y=kind", "--x cell"),
    ("--fix=cell=a", "--x kind"), ("--fix cell=a", "--x kind"), ("--y=kind --y=cell", "--x kind"), ("", "--x cell --y kind"),
])
def test_the_report_a_refusal_offers_keeps_the_axes_typed_and_places_the_others(two_axes: Path, tmp_path: Path, typed: str, added: str) -> None:
    refused = prove(two_axes, "report", *typed.split())
    assert refused.code == 1 and only(refused) == " ".join([COMMAND, "report", *typed.split(), added]), refused
    done = follow(two_axes, only(refused), "--out", str(tmp_path / "out"))
    assert done.code == 0, done


def test_a_third_axis_is_pinned_where_the_other_two_are_across_and_down(here: Path) -> None:
    (here / "prove.toml").write_text(SPEC + '\n[axes.last]\ntype = "categorical"\nvalues = ["only"]\n', encoding="utf-8")
    assert prove(here, "sweep", *GO, "--name", "one").code == 0
    assert prove(here, "sweep", *GO, "--name", "two", "--pair-with", "one").code == 0
    refused = prove(here, "report", "--y=cell")
    assert only(refused) == f"{COMMAND} report --y=cell --x kind --fix last=only", refused
    assert follow(here, only(refused)).code == 0


def test_a_report_with_every_axis_placed_offers_no_command(two_axes: Path) -> None:
    """Nothing is left to put across, so no command that keeps what was typed can run."""
    refused = prove(two_axes, "report", "--fix=cell=a", "--y=kind")
    assert refused.code == 1 and refused.nexts == [] and "report requires --x AXIS" in refused.err, refused
