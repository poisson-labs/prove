"""What an agent wrote stands on one line, and a command that holds it finds what it names.

An outcome's name, an error's and the place of a transcript are the agent's or another tool's text. A
line break in one broke the line it was printed on in two, and a character a terminal acts on reached
the terminal; the ``next:`` line of a run with such a name could not be read as one line.

**What is pinned.**

- Each such text is written as ``inspect``'s ``meta:`` line writes its own: a character that is not
  printable as its escape. The place of a transcript is cut at the same length.
- ``--json`` and the store keep the text as it is.
- A ``next:`` line with such a name is one line, and bash and zsh, given it as printed, find the
  episodes. A name no shell can be given has no such line, in text or in ``--json``.
- ``inspect`` reads a run whose ``produced_by`` another tool wrote as something other than a table.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from lc_support import Result, prove, strict
from poisson_prove import _look, cli
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration
from shell_support import SHELLS, arrived
from test_check_gate import A, B, _pair

SRC = Path(__file__).resolve().parents[1] / "src"
#: Outcomes an agent can end in: a line break and a colour, and what a shell reads inside quotes too.
NAME = "api\nerror \x1b[31m$HOME `x` \"q\" it's\u202e!\t"
SEEN = "api\\nerror \\u001b[31m$HOME `x` \"q\" it's\\u202e!\\t"
NAMES = [NAME, "\nfirst", "last\n", "a\r\nb", "\x07", "a\u00a0b", "one\\\ntwo", "\u2028", "a!\n!b", "'\n'", "\x9b1m"]
DECLARED = Declaration(outcomes=("fail", "ok"), failures=("fail",), successes=("ok",))
HELD: Mapping[str | None, int] = {"fail": 10, "ok": 90}
FEW: Mapping[str | None, int] = {"fail": 1, "ok": 9}


def _is_plain(text: str) -> bool:
    return all(line.isprintable() for line in text.split("\n"))


def _nexts(text: str) -> list[str]:
    return [line.removeprefix("  next: ") for line in text.splitlines() if line.startswith("  next: ")]


# ---------- one command ----------


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_a_name_with_a_line_break_is_one_line_and_arrives_as_it_is(shell: str) -> None:
    if shell not in SHELLS:
        pytest.skip(f"no {shell} here")
    lines = [_look.on_one_line(_look.command("poisson-prove", "inspect", "latest", "--event", name)) for name in NAMES]
    assert all(line.isprintable() for line in lines), lines
    assert arrived(shell, lines) == [["inspect", "latest", "--event", name] for name in NAMES]


def test_a_command_with_nothing_to_escape_is_printed_as_it_was() -> None:
    for line in (_look.command("poisson-prove", "inspect", word) for word in ("a b", "a–b", "prüfung!", '"')):
        assert _look.on_one_line(line) == line


# ---------- a comparison and its gate ----------


def test_the_gate_and_the_comparison_name_such_an_outcome_on_one_line(tmp_path: Path) -> None:
    root = _pair(tmp_path / "prove-runs", {"w": HELD, "x": HELD, "y": {NAME: 100}}, {"w": HELD, "x": HELD, "y": {NAME: 100}}, (DECLARED, DECLARED))
    words = f"all 100 ended in {SEEN}"
    checked = prove(root, "check", A, B, "--event", "fail")
    assert words in checked.out.splitlines()[0] and _is_plain(checked.out), checked.out
    document = strict(prove(root, "check", A, B, "--event", "fail", "--json").out)
    assert [row["outcomes"] for row in document["no_answers"]] == [{NAME: 100}] * 2
    assert words in document["sentence"]
    compared = prove(root, "diff", A, B)
    assert words in compared.out.splitlines()[0], compared.out
    listed = prove(root, "inspect", A)
    assert f"events: {SEEN}, fail, ok." in listed.err and _is_plain(listed.err), listed.err
    looked = prove(root, "inspect", A, "--event", NAME, "--limit", "1")
    assert looked.out.splitlines()[0] == f'ok  1 of 100 episodes with outcome or error "{SEEN}" in run "{_name(root, A)}"'
    empty = prove(root, "inspect", A, "--event", "no\nsuch")
    assert empty.out.splitlines()[0].startswith('ok  no rows with outcome or error "no\\nsuch"'), empty.out


def _name(root: Path, run_id: str) -> str:
    return str(strict(prove(root, "inspect", run_id, "--event", "fail", "--json").out)["run_name"])


# ---------- a sweep, and its commands in the shells ----------

TARGET = '''\
from poisson_prove import Episode

NAME = {name!r}


class Odd(Exception):
    pass


Odd.__name__ = Odd.__qualname__ = "Odd\\x1b[31mly"


def ended(cfg, seed):
    if cfg["case"] == "b":
        return Episode(outcome=NAME, t=1, horizon=1)
    return Episode(outcome="ok", t=1, horizon=1)


def errored(cfg, seed):
    if cfg["case"] == "b":
        raise Odd("first\\rline\\nsecond")
    return Episode(outcome="ok", t=1, horizon=1)


def all_errored(cfg, seed):
    raise Odd("first\\rline\\nsecond")
'''
SPEC = """\
target_id = "agent"
t_unit = "calls"
replicates = 3

[axes.case]
type = "categorical"
values = ["a", "b"]

[declare]
failures = ["fail"]
successes = ["ok"]
"""


def _swept(folder: Path, monkeypatch: pytest.MonkeyPatch, target: str, name: str = NAME, *more: str) -> Result:
    module = f"wrote_{folder.name.replace('-', '_')}"
    (folder / f"{module}.py").write_text(TARGET.format(name=name), encoding="utf-8")
    (folder / "prove.toml").write_text(SPEC, encoding="utf-8")
    monkeypatch.chdir(folder)
    monkeypatch.delenv("POISSON_PROVE_STORE", raising=False)
    out, err = StringIO(), StringIO()
    # No ``--store``: the printed line is run from this folder as it stands.
    code = cli.main(["sweep", "--yes", "--max-mde", "1", "--target", f"{module}:{target}", *more], stdout=out, stderr=err, stdin=StringIO())
    return Result(code, out.getvalue(), err.getvalue())


def _run_in(shell: str, line: str, folder: Path) -> str:
    """The printed command, run by ``shell`` as it stands; its stdout."""
    command = f'poisson-prove() {{ "{sys.executable}" -m poisson_prove "$@"; }}\n{line} --json'
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    done = subprocess.run([shell, "-c", command], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, (line, done.stderr)
    return done.stdout


@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize(
    ("target", "shown", "found"),
    [
        ("ended", f"fail 0 · ok 3 · {SEEN} 3", {"outcome": NAME}),
        ("errored", "Odd\\u001b[31mly 3", {"outcome": None}),
        ("all_errored", "Odd\\u001b[31mly: first\\rline (6 of 6)", {"outcome": None}),
    ],
)
def test_a_sweep_ends_on_lines_of_one_line_each_whose_command_finds_the_episodes(
    shell: str, target: str, shown: str, found: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shell not in SHELLS:
        pytest.skip(f"no {shell} here")
    ran = _swept(tmp_path, monkeypatch, target)
    assert _is_plain(ran.out) and _is_plain(ran.err), (ran.out, ran.err)
    label = {"ended": "outcomes", "errored": "errors", "all_errored": "the commonest error"}[target]
    # The plan has an ``outcomes`` line of its own, above.
    line = [line for line in ran.out.splitlines() if line.startswith(f"  {label}  ")][-1].removeprefix(f"  {label}  ")
    if target == "all_errored":
        line = line.removeprefix(f"wrote_{tmp_path.name.replace('-', '_')}.")
        assert "commonest Odd\\u001b[31mly\n" in ran.out, ran.out
    assert line == shown
    if target == "ended":
        assert f"ended in {SEEN}" in ran.err, ran.err
    (look,) = [line for line in _nexts(ran.out) if " inspect " in line]
    episodes = json.loads(_run_in(shell, look, tmp_path))["episodes"]
    assert len(episodes) == 3 and {e["outcome"] for e in episodes} == {found["outcome"]}, episodes


def test_the_document_of_a_sweep_keeps_the_name_as_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    document = strict(_swept(tmp_path, monkeypatch, "ended", NAME, "--json").out)
    assert document["outcomes"]["by_name"][NAME] == 3
    (look,) = [line for line in document["next"] if " inspect " in line]
    assert _look.split(look)[4] == NAME


@pytest.mark.parametrize("more", [(), ("--json",)])
def test_a_name_no_shell_can_be_given_has_no_command(more: tuple[str, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _swept(tmp_path, monkeypatch, "ended", "a\0b", *more)
    assert ran.code == 0, ran.err
    nexts = strict(ran.out)["next"] if more else _nexts(ran.out)
    assert nexts and not [line for line in nexts if " inspect " in line], nexts
    if not more:
        assert "  outcomes  fail 0 · ok 3 · a\\u0000b 3\n" in ran.out and _is_plain(ran.out), ran.out
    listed = prove("prove-runs", "inspect")
    assert "a\\u0000b" in listed.err and _is_plain(listed.err), listed.err


# ---------- the place of a transcript ----------


def _imported(root: Path, transcript: str, produced_by: Any) -> str:
    """A run as another tool writes one: a transcript in ``meta``, and ``produced_by`` as it likes."""
    store, run_id, config = Store(root), "desk-aaaaaa", {"setting": "d1"}
    store.create_run(
        RunManifest(
            run_id=run_id, target_id="desk", t_unit="jobs", run_salt="s" * 32, axis_types={"setting": "categorical"},
            backend="other", environment={}, created_at="2026-12-20T10:00:00Z", name=run_id,
        )
    )
    store.append(run_id, [EpisodeRecord(
        run_id=run_id, config_hash=config_hash(config), config=config, seed=1, replicate_index=0, outcome="failed", t=1.0,
        horizon=1.0, error=None, confidence=None, meta={"transcript": transcript}, wall_time=0.1, backend_meta={},
    )])
    store.mark_complete(run_id)
    path = root / run_id / "manifest.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "produced_by": produced_by}), encoding="utf-8")
    return run_id


def _opened_at(root: Path, transcript: str, produced_by: Any) -> str:
    ran = prove(root, "inspect", _imported(root, transcript, produced_by), "--event", "failed")
    assert ran.code == 0, ran.err
    (line,) = [line for line in ran.out.splitlines() if line.startswith("  opened at  ")]
    return line.removeprefix("  opened at  ")


def test_the_place_of_a_transcript_is_one_line_cut_as_meta_is(tmp_path: Path) -> None:
    made = {"tool": "a\ntool", "from": [{"folder": "de\x1bsk"}]}
    assert _opened_at(tmp_path / "short", "one\ntwo.json", made) == "one\\ntwo.json in de\\u001bsk, the folder a\\ntool made this run from"
    assert _opened_at(tmp_path / "long", "x" * 700, {}) == "x" * 500 + "… (700 characters)"


@pytest.mark.parametrize("produced_by", ["by hand", ["a", "b"], 3, True, None, {"from": "desk"}])
def test_a_run_whose_maker_is_no_table_is_inspected(produced_by: Any, tmp_path: Path) -> None:
    assert _opened_at(tmp_path, "one.json", produced_by) == "one.json"


# ---------- the lines around a comparison, a plan and a list ----------


def test_the_outcomes_an_inferred_comparison_leaves_out_are_on_its_line(tmp_path: Path) -> None:
    ends = {"w": HELD, "x": HELD, "y": {NAME: 40, "fail": 10, "ok": 50}}
    declared = Declaration(outcomes=("fail", "ok", NAME), failures=("fail",), successes=("ok",))
    root = _pair(tmp_path / "prove-runs", ends, ends, (declared, declared))
    for words in (("diff", A, B), ("report", A, "--x", "case", "--out", str(tmp_path / "one"))):
        said = prove(root, *words)
        lines = [line for line in (said.out + said.err).split("\n") if SEEN in line and "inferred" in line]
        assert len(lines) == 1 and _is_plain(lines[0]), (words, said)
    assert strict(prove(root, "diff", A, B, "--json").out)["left_out"] == [NAME]


@pytest.mark.parametrize("verb", ["diff", "check"])
def test_the_outcomes_a_refusal_lists_are_on_its_line(tmp_path: Path, verb: str) -> None:
    ends = {"w": HELD, "x": HELD, "y": {NAME: 40, "ok": 60}}
    root = _pair(tmp_path / "prove-runs", ends, ends, (DECLARED, DECLARED))
    refused = prove(root, verb, A, B, "--event", "no\nsuch")
    assert refused.code == 1 and _is_plain(refused.err), refused
    first = refused.err.splitlines()[0]
    assert "no\\nsuch" in first and SEEN in first, refused.err


def test_the_outcomes_a_plan_lists_are_on_its_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = SPEC.replace('failures = ["fail"]', f"failures = [{json.dumps(NAME)}]")
    monkeypatch.setitem(globals(), "SPEC", spec)
    planned = _swept(tmp_path, monkeypatch, "ended", NAME, "--dry-run")
    (line,) = [line for line in planned.out.split("\n") if line.startswith("  outcomes  ")]
    assert SEEN in line and line.isprintable(), planned


def test_what_the_agents_file_raised_as_it_was_imported_is_on_the_refusals_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raised = "bad \x1b[31mred\nline"
    monkeypatch.setitem(globals(), "TARGET", f"raise RuntimeError({raised!r})\n# {{name!r}}\n")
    refused = _swept(tmp_path, monkeypatch, "ended")
    first = refused.err.split("\n")[0]
    assert refused.code == 1 and first.isprintable(), refused
    assert "could not be imported (RuntimeError: bad \\u001b[31mred" in first, first


@pytest.mark.parametrize("ends", ["an outcome", "an error"])
def test_the_apps_list_of_episodes_shows_what_one_ended_in_on_one_line(tmp_path: Path, ends: str) -> None:
    """The list of an error's name is opened as the app opens it, by the run, the name and the
    condition."""
    from pf6_support import drive

    root, run_id, config = tmp_path / "prove-runs", "desk-aaaaaa", {"setting": "d1"}
    event, raised = (NAME, None) if ends == "an outcome" else ("Odd", "Traceback (most recent call last):\nOdd: first\rline \x1b[31mred")
    store = Store(root)
    store.create_run(RunManifest(
        run_id=run_id, target_id="desk", t_unit="jobs", run_salt="s" * 32, axis_types={"setting": "categorical"},
        backend="local", environment={}, created_at="2026-12-20T10:00:00Z", name=run_id,
    ))
    t = 1.0 if raised is None else None
    store.append(run_id, [EpisodeRecord(
        run_id=run_id, config_hash=config_hash(config), config=config, seed=1, replicate_index=0,
        outcome=NAME if raised is None else None, t=t, horizon=t, error=raised, confidence=None, meta={}, wall_time=0.1,
        backend_meta={},
    )])
    store.mark_complete(run_id)

    async def scenario(s: Any) -> str:
        s.app.open_episodes(run_id, event, config_hash(config), None)
        text = str((await s.wait_title("episodes")).text())
        await s.press("q")
        return text

    _, text = drive(scenario, cwd=tmp_path, store="prove-runs", size=(240, 50))
    assert _is_plain(text), [line for line in text.split("\n") if not line.isprintable()]
    assert (SEEN if raised is None else "error: Traceback (most recent call last):\\nOdd: first\\rline \\u001b[31mred") in text, text
