"""Ctrl-C is answered with one plain line, and the line is true of what is on disk.

- **While the command is still loading.** The command's modules take about a second to load, more on
  a small machine, and a Ctrl-C in that time printed Python's traceback. It gives the line a Ctrl-C
  gives later, and exit 130. Under ``--json`` stdout stays empty, so a reader of the document never
  meets a line that is not JSON; the line is on stderr.
- **At a question ``init`` asks after it wrote the sweep file.** The line said that nothing was
  written. It names the file, and a Ctrl-C before the file is written still says nothing was.
- **While ``where`` checks the place it has just written into the sweep file.** The same.
- **As the streams are set up, during ``--version``, and once the verb is over.** Each printed a
  traceback. The first gives the plain line, the second ends quietly, and the last says only that the
  command was interrupted: it may have written what it had to by then.

The first kind runs in an interpreter of its own, which sends itself the signal at the moment a
module is asked for. The others run in this process.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import _start, _where, cli, core

NOTHING = "stopped  interrupted; nothing was written"

# ---------- while the command loads ----------

#: The command, in a process that presses Ctrl-C on itself as the module named first is imported.
CHILD = """\
import os, signal, sys


class Press:
    def __init__(self, name):
        self.name = name

    def find_spec(self, name, path=None, target=None):
        if name == self.name:
            sys.meta_path.remove(self)
            os.kill(os.getpid(), signal.SIGINT)
        return None


sys.meta_path.insert(0, Press(sys.argv[1]))
from poisson_prove._start import main

code = main(sys.argv[2:])
sys.stdout.flush()
sys.exit(code)
"""

#: From the first module of the command to one of the last, each loaded before the words are read.
LOADING = ["poisson_prove.cli", "numpy", "poisson_prove.core", "poisson_prove.core._ops"]


def pressed(folder: Path, module: str, *words: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith(("PROOFLOAD_", "POISSON_PROVE_"))}
    env["PYTHONPATH"] = os.pathsep.join([str(Path(cli.__file__).resolve().parents[1]), env.get("PYTHONPATH", "")])
    return subprocess.run(
        [sys.executable, "-c", CHILD, module, *words],
        cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120,
    )


posix = pytest.mark.skipif(os.name == "nt", reason="a process cannot send itself Ctrl-C there")


@posix
@pytest.mark.parametrize("module", LOADING)
def test_ctrl_c_while_the_command_loads_gives_the_plain_line(tmp_path: Path, module: str) -> None:
    done = pressed(tmp_path, module, "init", "--example")
    assert (done.returncode, done.stdout, done.stderr) == (130, NOTHING + "\n", ""), done
    assert list(tmp_path.iterdir()) == []


@posix
@pytest.mark.parametrize("module", [LOADING[0], LOADING[-1]])
def test_under_json_the_line_is_on_stderr_and_stdout_is_empty(tmp_path: Path, module: str) -> None:
    done = pressed(tmp_path, module, "runs", "--json")
    assert (done.returncode, done.stdout) == (130, ""), done
    assert done.stderr == NOTHING + "\n", done


@posix
def test_the_child_runs_the_command_when_nothing_is_pressed(tmp_path: Path) -> None:
    """The other tests' child is the command itself: with no such module to wait for, it writes."""
    done = pressed(tmp_path, "no_module_of_this_name", "init", "--example")
    assert done.returncode == 0 and (tmp_path / "prove.toml").is_file(), done


def ended(words: list[str], out: io.StringIO, err: io.StringIO, typed: io.StringIO) -> int:
    """The exit code of the command run here. A Ctrl-C that it lets out would end the tests too."""
    try:
        return cli.main(words, stdout=out, stderr=err, stdin=typed)
    except KeyboardInterrupt:
        pytest.fail("the Ctrl-C left the command as a KeyboardInterrupt")


def interrupts(*_: Any, **__: Any) -> Any:
    raise KeyboardInterrupt


def test_ctrl_c_while_the_command_line_is_read_gives_the_plain_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_build_parser", interrupts)
    out, err = io.StringIO(), io.StringIO()
    assert ended(["runs"], out, err, io.StringIO()) == 130
    assert (out.getvalue(), err.getvalue()) == (NOTHING + "\n", "")


def test_ctrl_c_while_the_terminal_app_loads_gives_the_plain_line(monkeypatch: pytest.MonkeyPatch) -> None:
    class Press:
        @staticmethod
        def find_spec(name: str, path: Any = None, target: Any = None) -> None:
            if name == "poisson_prove._cli_app":
                raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_app_wanted", lambda io: True)
    monkeypatch.delitem(sys.modules, "poisson_prove._cli_app", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Press, *sys.meta_path])
    out, err = io.StringIO(), io.StringIO()
    assert ended([], out, err, io.StringIO()) == 130
    assert (out.getvalue(), err.getvalue()) == (NOTHING + "\n", "")


# ---------- after init wrote the sweep file ----------


class Terminal(io.StringIO):
    """A stream that says it is a terminal. As stdin it gives its lines and then Ctrl-C."""

    def isatty(self) -> bool:
        return True

    def readline(self, *args: Any) -> str:
        line = super().readline(*args)
        if not line:
            raise KeyboardInterrupt
        return line


def init(*words: str, typed: str = "") -> tuple[int, str, str]:
    out, err = Terminal(), Terminal()
    code = ended(["init", *words], out, err, Terminal(typed))
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "200")
    return tmp_path


@pytest.mark.parametrize(
    ("words", "typed", "name"),
    [
        (("--example",), "", "prove.toml"),
        (("--target", "my_rollout:rollout", "--out", "mine.toml"), "", "mine.toml"),
        (("--example",), "2\n", "prove.toml"),
    ],
    ids=["where-sweeps-run", "the-persons-own-agent", "the-question-after-it"],
)
def test_ctrl_c_at_a_question_after_the_file_is_written_names_the_file(
    folder: Path, words: tuple[str, ...], typed: str, name: str
) -> None:
    code, out, err = init(*words, typed=typed)
    assert code == 130 and "where should sweeps run?" in err, (out, err)
    assert (folder / name).is_file()
    last = out.splitlines()[-1]
    assert last.startswith("stopped  interrupted") and name in last, out
    assert "nothing was written" not in out + err, (out, err)


def test_ctrl_c_before_the_file_is_written_says_nothing_was(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core, "init", interrupts)
    code, out, _ = init("--example")
    assert (code, out) == (130, NOTHING + "\n")
    assert not (folder / "prove.toml").exists()


@pytest.mark.parametrize("stop", ["before", "after"])
def test_the_json_document_says_it_too_with_the_keys_it_had(
    folder: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    places: dict[str, tuple[Any, str]] = {"before": (core, "init"), "after": (_where, "write")}
    monkeypatch.setattr(*places[stop], interrupts)
    code, out, _ = init("--example", "--runs-on", "modal", "--json")
    document = json.loads(out)
    assert code == 130 and list(document) == ["schema", "verdict", "sentence", "next"], document
    assert document["verdict"] == "stopped" and document["next"] == [], document
    written = (folder / "prove.toml").is_file()
    assert written is (stop == "after")
    assert ("prove.toml" in document["sentence"]) is written, document
    assert ("nothing was written" in document["sentence"]) is not written, document


# ---------- after where changed the sweep file ----------


@pytest.mark.parametrize(
    ("choice", "stopped_at", "changed"),
    [("modal", "ready", True), ("modal", "write", False), ("local", "ready", False)],
    ids=["checking-the-place-written", "before-it-is-written", "nothing-to-change"],
)
@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
def test_ctrl_c_in_where_says_whether_the_sweep_file_was_changed(
    folder: Path, monkeypatch: pytest.MonkeyPatch, choice: str, stopped_at: str, changed: bool, as_json: bool
) -> None:
    assert init("--example", "--runs-on", "local")[0] == 0
    before = (folder / "prove.toml").read_text(encoding="utf-8")
    monkeypatch.setattr(_where, stopped_at, interrupts)
    out, err = io.StringIO(), io.StringIO()
    words = ["where", choice, "--yes", *(["--json"] if as_json else [])]
    assert ended(words, out, err, io.StringIO()) == 130
    assert ((folder / "prove.toml").read_text(encoding="utf-8") != before) is changed
    said = json.loads(out.getvalue())["sentence"] if as_json else out.getvalue().splitlines()[-1]
    assert ("prove.toml was written" in said) is changed, said
    assert ("nothing was written" in said) is not changed, said


# ---------- at the other moments of a start, and at the end ----------

def test_ctrl_c_ends_version_quietly(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys.stdout, "write", interrupts)
    try:
        code = _start.main(["--version"])
    except KeyboardInterrupt:
        pytest.fail("the Ctrl-C left the command as a KeyboardInterrupt")
    monkeypatch.undo()
    said = capsys.readouterr()
    assert (code, said.out, said.err) == (130, "", "")


def test_the_package_loads_none_of_its_modules_before_the_command_can_answer() -> None:
    """The command's entry is a module of the package, so what the package loads by itself loads
    before a Ctrl-C can be answered. The public names are there when they are asked for."""
    said = subprocess.run(
        [sys.executable, "-c", "import sys, poisson_prove._start; print(sorted(m for m in sys.modules if 'poisson_prove' in m));"
         "import poisson_prove as p; print([getattr(p, n).__name__ for n in p.__all__ if n != '__version__'], p.trace.__name__)"],
        env={**os.environ, "PYTHONPATH": str(Path(cli.__file__).resolve().parents[1])},
        capture_output=True, text=True, timeout=120, check=True,
    ).stdout.splitlines()
    assert said == [
        "['poisson_prove', 'poisson_prove._start']",
        "['Episode', 'EpisodeValidationError', 'Rollout', 'record', 'step'] poisson_prove.trace",
    ], said


@pytest.mark.parametrize("name", ["_document_stream", "_settle_streams_last", "_app_store"])
@pytest.mark.parametrize("words", [["runs"], ["runs", "--json"]], ids=["text", "json"])
def test_ctrl_c_as_the_streams_are_set_up_gives_the_plain_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str, words: list[str]
) -> None:
    monkeypatch.setattr(cli, name, interrupts)
    try:
        code = cli.main(words)
    except KeyboardInterrupt:
        pytest.fail("the Ctrl-C left the command as a KeyboardInterrupt")
    said = capsys.readouterr()
    assert code == 130
    assert (said.out, said.err) == (("", NOTHING + "\n") if "--json" in words else (NOTHING + "\n", ""))


def test_ctrl_c_after_the_command_wrote_its_file_never_says_nothing_was_written(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As its last line is flushed: the file is there, and the line for the Ctrl-C claims nothing."""
    ran = cli._run

    def then_pressed(args: list[str], io: Any) -> int:
        code = ran(args, io)
        monkeypatch.setattr(type(io), "flush", interrupts)
        return code

    monkeypatch.setattr(cli, "_run", then_pressed)
    out, err = io.StringIO(), io.StringIO()
    assert ended(["init", "--example"], out, err, io.StringIO()) == 130
    assert (folder / "prove.toml").is_file()
    assert err.getvalue().splitlines()[-1] == "stopped  interrupted", (out.getvalue(), err.getvalue())
    assert "nothing was written" not in out.getvalue() + err.getvalue()


def test_ctrl_c_between_the_file_and_the_note_of_it_never_says_nothing_was_written(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file is written and the call that wrote it has not come back yet."""
    wrote = core.init

    def then_pressed(*args: Any, **options: Any) -> Any:
        wrote(*args, **options)
        raise KeyboardInterrupt

    monkeypatch.setattr(core, "init", then_pressed)
    code, out, err = init("--example")
    assert (folder / "prove.toml").is_file()
    assert (code, out) == (130, "stopped  interrupted\n"), (out, err)
