"""A name is printed as itself where the output is not UTF-8.

Into such an output Prove writes its own separators, arrows and dashes in ASCII. A name can hold the
same characters: a file called ``none–a.toml``, with an en dash, is not the file ``none-a.toml``.

- **What the output can carry is printed as it is.** Windows' cp1252 has the en dash.
- **In a command**, a character the output cannot carry is written the way a shell reads it back, so the
  pasted line names the same file, also where the name holds a line break. Each line here is read by
  the real shells. Half of a character pair has no bytes a shell could print, so it is its escape.
- **Anywhere else** it is written as its escape, ``none\\u2013a.toml``, as Python writes it to stderr.
- **Prove's own characters** are in ASCII as they were, and a UTF-8 output is not touched.
"""

from __future__ import annotations

import io
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from poisson_prove import _look, cli

SRC = Path(__file__).resolve().parents[1] / "src"
SHELLS = ("sh", "bash", "zsh")

#: Names a file, a store or a run can have, each with a character ASCII does not.
NAMES = ["none–a", "none—a", "none→b", "a·b", "2×3", "wait…", "±5", "prüfung–1", "a – b", "a → b", "$a–`b`", 'a"–"b', "it's–a", "–", "日本", "a–!b", "one\ntwo–a", "–\n–", "it's\na–b", 'a"\n–"b', "a!\n–b", "a\\\n–b"]


def stream(encoding: str, errors: str = "strict") -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors=errors, newline="")


def written(to: io.TextIOWrapper) -> str:
    to.flush()
    return to.buffer.getvalue().decode(to.encoding)  # type: ignore[attr-defined]


def run(encoding: str, *argv: str) -> tuple[int, str, str]:
    """A command's exit code, stdout and stderr, both streams in ``encoding``."""
    out, err = stream(encoding), stream(encoding)
    code = cli.main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())
    return code, written(out), written(err)


def shown(line: str, encoding: str, errors: str = "strict") -> str:
    """A line of the command's output, as it arrives in an output that is not UTF-8."""
    to = stream(encoding, errors)
    cli._IO(out=to, err=to, inp=io.StringIO(), ascii=True).line(line)
    to.flush()
    return to.buffer.getvalue().decode(encoding, errors).removesuffix("\n")  # type: ignore[attr-defined]


def read_by(shell: str, line: str) -> list[str]:
    """The words after the command's name, as ``shell`` reads the line."""
    if shutil.which(shell) is None:
        pytest.skip(f"no {shell} here")
    command, _, words = line.partition(" ")
    assert command == "poisson-prove", line
    done = subprocess.run([shell, "-c", f"printf '%s\\0' {words}"], capture_output=True, timeout=60, env={"PATH": os.environ["PATH"], "LC_ALL": "C"})
    assert done.returncode == 0 and not done.stderr, (line, done.stderr)
    return [os.fsdecode(word) for word in done.stdout.split(b"\0")[:-1]]


def only_next(text: str) -> str:
    (line,) = [line for line in text.splitlines() if line.startswith("  next: ")]
    return line.removeprefix("  next: ")


# ---------- one command, end to end ----------


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("encoding", ["ascii", "latin-1", "cp1252"])
@pytest.mark.parametrize("name", ["none–a.toml", "none→b.toml", "prüfung–1.toml"])
def test_a_printed_command_names_the_file_that_was_typed(
    name: str, encoding: str, shell: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    code, _, err = run(encoding, "where", "--spec", name)
    assert code == 1
    assert read_by(shell, only_next(err)) == ["init", "--out", name], err


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("encoding", ["ascii", "cp1252"])
def test_a_printed_command_names_the_store_that_was_typed(
    encoding: str, shell: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The form for a first sweep, which names the store in the middle of the line."""
    monkeypatch.chdir(tmp_path)
    code, _, err = run(encoding, "--store", "kept–a", "runs")
    first = next(line for line in err.splitlines() if "SPEC.toml" in line).removeprefix("  next: ")
    assert code == 1
    assert read_by(shell, first)[:3] == ["--store", "kept–a", "sweep"], err


@pytest.mark.parametrize(
    ("encoding", "shown"),
    [("cp1252", "none–a.toml"), ("latin-1", "none\\u2013a.toml"), ("ascii", "none\\u2013a.toml"), ("utf-8", "none–a.toml")],
)
def test_a_sentence_never_gives_another_files_name(
    encoding: str, shown: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _, _, err = run(encoding, "where", "--spec", "none–a.toml")
    assert err.splitlines()[0] == f"error: no sweep spec at {shown}"


def test_each_stream_is_given_what_it_can_carry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """stdout decides that Prove's own characters are in ASCII. A name on stderr is stderr's to carry."""
    monkeypatch.chdir(tmp_path)
    for err in (stream("utf-8"), io.StringIO()):
        cli.main(["where", "--spec", "none–a.toml"], stdout=stream("ascii"), stderr=err, stdin=io.StringIO())
        said = err.getvalue() if isinstance(err, io.StringIO) else written(err)
        assert said == 'error: no sweep spec at none–a.toml\n  next: poisson-prove init --out "none–a.toml"\n'


# ---------- every name, in every shell ----------


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("encoding", ["ascii", "latin-1", "cp1252"])
def test_every_hard_name_is_read_back_from_a_command(encoding: str, shell: str) -> None:
    for name in NAMES:
        for word in (_look.word(name), shlex.quote(name)):
            printed = shown(f"poisson-prove --store {word} runs", encoding)
            assert read_by(shell, printed) == ["--store", name, "runs"], printed
            assert shown(printed, encoding) == printed


def test_a_name_in_a_command_inside_a_sentence_is_kept_too() -> None:
    said = '3 more episodes · to print them all: poisson-prove inspect "one–a" --limit 3'
    printed = shown(said, "ascii")
    before, _, command = printed.partition(": ")
    assert before == "3 more episodes | to print them all"
    assert read_by("sh", command) == ["inspect", "one–a", "--limit", "3"]


def test_a_byte_that_is_no_character_goes_through_as_it_came() -> None:
    """Under the C locale Python holds such a byte of a name as a lone surrogate, and a stream made for
    it writes the byte back. A stream that cannot is given its escape."""
    name = os.fsdecode(b"none\xffa")
    assert shown(f"no file {name} · here", "ascii", "surrogateescape") == f"no file {name} | here"
    assert shown(f"no file {name}", "ascii") == "no file none\\udcffa"


def test_the_lines_after_a_command_are_not_taken_for_a_word_of_it() -> None:
    """A quote that ends a word, or stands inside one, opens nothing on the next line."""
    own = 'run "poisson-prove sweep" first\n2 axes · 4 cells – "b–c"\nrun poisson-prove sweep 5" · x\n1 → 2 "–"\n'
    ascii_ = 'run "poisson-prove sweep" first\n2 axes | 4 cells - "b\\u2013c"\nrun poisson-prove sweep 5" | x\n1 -> 2 "\\u2013"\n'
    assert shown(own, "ascii") == ascii_


@pytest.mark.parametrize("encoding", ["ascii", "latin-1", "cp1252"])
@pytest.mark.parametrize("half", ["\ud800", "\udbff", "\udc00", "\udfff"])
def test_half_of_a_character_pair_in_a_command_is_written_out(half: str, encoding: str) -> None:
    """As a sentence writes it. A character beside it is still put back by the shell."""
    escape = half.encode("ascii", "backslashreplace").decode()
    assert shown(f'poisson-prove inspect "#1" --event "{half}"', encoding) == f'poisson-prove inspect "#1" --event "{escape}"'
    printed = shown(f'poisson-prove inspect "#1" --event "日{half}日"', encoding)
    assert printed == f"poisson-prove inspect \"#1\" --event \"$(printf '\\346\\227\\245'){escape}$(printf '\\346\\227\\245')\""
    assert shown(f"no outcome {half}", encoding) == f"no outcome {escape}"


# ---------- Prove's own characters ----------


@pytest.mark.parametrize("encoding", ["ascii", "latin-1", "cp1252"])
def test_proves_own_characters_are_in_ascii_as_they_were(encoding: str) -> None:
    own = "ok  2 axes · 4 cells · N=40 → 80 rollouts\n2 × m5.large | sha256 0a1b2c…\n– \nbracket = ±MDE, a — b\n"
    ascii_ = "ok  2 axes | 4 cells | N=40 -> 80 rollouts\n2 x m5.large | sha256 0a1b2c...\n- \nbracket = +/-MDE, a - b\n"
    assert shown(own, encoding) == ascii_


# ---------- a sweep and what is read from it ----------

AGENT = """\
from poisson_prove import Episode


def rollout(cfg, seed):
    return Episode(outcome="went–bad" if seed % 4 == 0 else "ok", t=1.0, horizon=1.0)
"""
SPEC = """\
target = "agent:rollout"
target_id = "my–agent"
t_unit = "steps"
replicates = 20

[axes."cell–id"]
type = "categorical"
values = ["a–x", "küche"]

[declare]
failures = ["went–bad"]
successes = ["ok"]
"""


@pytest.fixture(scope="module")
def printed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[tuple[int, str]]]:
    """Two sweeps and what is read from them, once into UTF-8 and once into ASCII, each in a process of
    its own: the exit code and stdout of each command."""
    commands = [
        ["sweep", "plan–ü.toml", "--name", "one–a", "--max-mde", "1", "--salt", "s", "--yes"],
        ["sweep", "plan–ü.toml", "--name", "two–ü", "--max-mde", "1", "--salt", "s", "--yes"],
        ["runs"],
        ["diff", "one–a", "two–ü"],
        ["inspect", "one–a", "--event", "went–bad", "--limit", "1"],
    ]
    found = {}
    for encoding in ("utf-8", "ascii"):
        base = tmp_path_factory.mktemp(encoding)
        (base / "agent.py").write_text(AGENT, encoding="utf-8")
        (base / "plan–ü.toml").write_text(SPEC, encoding="utf-8")
        env = {name: value for name, value in os.environ.items() if name not in ("POISSON_PROVE_STORE", "PROOFLOAD_STORE", "CI")}
        env.update(PYTHONPATH=os.pathsep.join([str(SRC), str(base)]), HOME=str(base), PYTHONIOENCODING=encoding)
        ran = [
            subprocess.run([sys.executable, "-m", "poisson_prove", "--store", "kept–ü", *argv], cwd=base, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
            for argv in commands
        ]
        found[encoding] = [(r.returncode, r.stdout.decode(encoding)) for r in ran]
    return found


def test_the_same_commands_end_the_same_way_into_ascii(printed: dict[str, list[tuple[int, str]]]) -> None:
    """A letter the output could not carry ended the command in exit 3, after ``sweep`` had its plan."""
    assert [code for code, _ in printed["utf-8"]] == [0] * 5
    assert [code for code, _ in printed["ascii"]] == [0] * 5


def test_no_name_is_printed_as_another(printed: dict[str, list[tuple[int, str]]]) -> None:
    ascii_ = "\n".join(text for _, text in printed["ascii"])
    utf8 = "\n".join(text for _, text in printed["utf-8"])
    for name in ("plan–ü", "one–a", "two–ü", "kept–ü", "my–agent", "went–bad", "a–x"):
        assert name in utf8
        assert name.replace("–", "-").replace("ü", "\\xfc") not in ascii_ and name.replace("–", "-") not in ascii_, name
        assert name.encode("ascii", "backslashreplace").decode() in ascii_, name
    assert "Sweep: 1 axis | 2 cells | N=20 -> 40 rollouts" in ascii_


@pytest.mark.parametrize("shell", SHELLS)
def test_the_next_commands_name_what_was_typed(shell: str, printed: dict[str, list[tuple[int, str]]]) -> None:
    sweep, _, _, diff, inspect = (only_next(text) if "  next: " in text else "" for _, text in printed["ascii"])
    words = read_by(shell, sweep)
    assert words[:4] == ["sweep", "plan–ü.toml", "--pair-with", "one–a"] and words[-2:] == ["--store", "kept–ü"], sweep
    assert read_by(shell, diff) == ["report", "one–a", "two–ü", "--x", "cell–id", "--store", "kept–ü"], diff
    assert "plan–ü.toml" in read_by(shell, inspect) and read_by(shell, inspect)[-1] == "kept–ü", inspect


def test_a_table_keeps_its_columns(printed: dict[str, list[tuple[int, str]]]) -> None:
    """An escape is longer than its character, so a column is as wide as what is printed in it."""
    header, *rows = [line for line in printed["ascii"][2][1].splitlines() if line[:1] in "#12"][-3:]
    at = header.index("status")
    assert len(rows) == 2 and all(row[at - 2 : at] == "  " and row[at:].startswith("complete") for row in rows), (header, rows)
