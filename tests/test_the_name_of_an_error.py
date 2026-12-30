"""An error is named by the class of what left the rollout, whatever its message holds.

The store keeps an error as the traceback Python wrote, and a sweep's end, ``inspect`` and its list of
errors name it by its class. The name was read from the text's last line, which is the exception's own
only when its message is one line: a message of several lines gave a name out of the message, one whose
last line ended in a full stop gave none, and a sweep that kept one such error beside another ended in
a traceback of Prove's own after its last rollout was stored.

**What is pinned.** Real sweeps, whose rollouts raise what a rollout can raise. The ``errors`` line
counts every episode with no outcome, each under its class; ``inspect --event`` finds an episode by the
name the line gives; and bare ``inspect`` lists the same names. A text of Prove's own, which is no
traceback, has the name it had.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from lc_support import Result, prove, strict
from poisson_prove.core import _ops
from poisson_prove.store import Store

TARGETS = '''\
import subprocess
import sys

from poisson_prove import Episode

CHILD = """Traceback (most recent call last):
  File "child.py", line 1, in <module>
KeyError: 'a'

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "child.py", line 3, in <module>
ChildError: it stopped
"""


class Refused(Exception):
    pass


def chained():
    try:
        raise KeyError("inner")
    except KeyError as exc:
        raise TypeError("outer\\nInner: text") from exc


def while_handling():
    try:
        chained()
    except TypeError:
        raise ChildProcessError


def noted():
    error = BufferError("full")
    error.add_note("Note: one\\n\\nLast: two.")
    raise error


def quoted_source():
    # The traceback quotes the line below, and U+2028 is no line end in Python's source.
    raise NameError("one\u2028Two: three")


def raised(error):
    raise error


CASES = {
    "one line": lambda: raised(ConnectionError("no route")),
    "several lines": lambda: raised(ValueError("not a reply:\\nKeyError: b\\n  File x")),
    "an empty line": lambda: raised(AttributeError("first\\n\\nName: text\\n")),
    "a full stop": lambda: raised(RuntimeError("it broke.\\nsee above.")),
    "other line ends": lambda: raised(IndexError("page one\\x0cpage: two\\u2028three.\\x85four: five")),
    "a source line": quoted_source,
    "no message": lambda: raised(LookupError),
    "an empty message": lambda: raised(ArithmeticError("\\n")),
    "a chain": chained,
    "a chain of three": while_handling,
    "a note": noted,
    "a child's traceback": lambda: raised(OSError(CHILD)),
    "a group": lambda: raised(ExceptionGroup("two\\nOther: text", [ValueError("x\\ny: z"), TypeError("q.")])),
    "a group from another": lambda: grouped(),
    "the rollout's own": lambda: raised(Refused("no.\\n.")),
    "a syntax error": lambda: compile("x = = 1", "agent.py", "exec"),
}


def grouped():
    try:
        raise ExceptionGroup("first", [KeyError("k")])
    except ExceptionGroup as exc:
        raise NotImplementedError("later\\nLast: line") from exc


def every(cfg, seed):
    CASES[cfg["case"]]()


def two(cfg, seed):
    calls.append(seed)
    if len(calls) == 2:
        raise ValueError("not a reply")
    if len(calls) == 5:
        raise RuntimeError("it broke.\\nsee above.")
    return Episode(outcome="ok", t=1, horizon=1)


calls = []
'''
#: case -> the class of the error that left the rollout.
NAMES = {
    "one line": "ConnectionError",
    "several lines": "ValueError",
    "an empty line": "AttributeError",
    "a full stop": "RuntimeError",
    "other line ends": "IndexError",
    "a source line": "NameError",
    "no message": "LookupError",
    "an empty message": "ArithmeticError",
    "a chain": "TypeError",
    "a chain of three": "ChildProcessError",
    "a note": "BufferError",
    "a child's traceback": "OSError",
    "a group": "ExceptionGroup",
    "a group from another": "NotImplementedError",
    "the rollout's own": "Refused",
    "a syntax error": "SyntaxError",
}
SPEC = """\
target_id = "agent"
t_unit = "calls"
replicates = {replicates}

[axes.case]
type = "categorical"
values = {values}
"""


def _sweep(folder: Path, monkeypatch: pytest.MonkeyPatch, target: str, cases: list[str], replicates: int, *more: str) -> Result:
    name = "named_" + re.sub(r"\W", "_", folder.name)
    (folder / f"{name}.py").write_text(TARGETS, encoding="utf-8")
    values = "[" + ", ".join(f'"{case}"' for case in cases) + "]"
    (folder / "prove.toml").write_text(SPEC.format(replicates=replicates, values=values), encoding="utf-8")
    monkeypatch.chdir(folder)
    return prove("prove-runs", "sweep", "--yes", "--max-mde", "1", "--target", f"{name}:{target}", *more)


def _detail(text: str, label: str) -> str:
    (line,) = [line for line in text.splitlines() if line.startswith(f"  {label}  ")]
    return line[len(label) + 4 :]


def test_every_error_is_named_by_the_class_of_what_left_the_rollout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _sweep(tmp_path, monkeypatch, "every", list(NAMES), 1)
    assert "every rollout errored" in ran.out, (ran.out, ran.err)
    frame = Store("prove-runs").read(Store("prove-runs").runs()[0], meta=False)
    stored = {row["config"]["case"]: row["error"] for row in frame.to_dict(orient="records")}
    assert {case: _ops._error_kind(text) for case, text in stored.items()} == NAMES
    for case, name in NAMES.items():
        found = strict(prove("prove-runs", "inspect", "latest", "--event", name, "--json").out)["episodes"]
        assert [e["config"]["case"] for e in found] == [case], name
    listed = prove("prove-runs", "inspect").err
    assert f"; errors: {', '.join(sorted(NAMES.values()))}." in listed, listed


def test_a_sweep_that_kept_such_an_error_ends_as_any_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _sweep(tmp_path, monkeypatch, "two", ["a", "b"], 5)
    assert ran.code == 0, (ran.out, ran.err)
    done = ran.out.split("\ndone  ", 1)[1]
    assert _detail(done, "errors") == "RuntimeError 1 · ValueError 1", done
    assert _detail(done, "episodes with no outcome") == "2"
    (look,) = [shlex.split(line)[2:] for line in done.splitlines() if line.startswith("  next: ") and " inspect " in line]
    looked = prove("prove-runs", *look)
    assert "it broke." in looked.out, looked.out


def _without_a_word(run: Path) -> int:
    """The stored rows with no outcome, their error's text taken away: a row another program wrote with
    neither, which the store counts as an episode with no outcome. How many there are."""
    n = 0
    for part in sorted(run.rglob("*.parquet")):
        table = pq.read_table(part)
        n += table.column("outcome").null_count
        at = table.schema.get_field_index("error")
        pq.write_table(table.set_column(at, table.schema.field(at), pa.nulls(len(table), table.schema.field(at).type)), part)
    return n


def test_an_episode_with_neither_an_outcome_nor_an_error_is_counted_and_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sweep(tmp_path, monkeypatch, "two", ["a", "b"], 5, "--name", "held", "--max-rollouts", "6")
    (run_id,) = Store("prove-runs").runs()
    assert _without_a_word(tmp_path / "prove-runs" / run_id) == 2
    ran = prove("prove-runs", "sweep", "--yes", "--max-mde", "1", "--resume", "held")
    done = ran.out.split("\ndone  ", 1)[1]
    assert _detail(done, "errors") == "unknown 2", done
    assert _detail(done, "episodes with no outcome") == "2"
    found = strict(prove("prove-runs", "inspect", "held", "--event", "unknown", "--json").out)["episodes"]
    assert [e["outcome"] for e in found] == [None, None]


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("timeout", "episode_timeout"),
        ("infra: ConnectionError('a: b')", "infra"),
        ("MetaNotSerializable: the rollout returned an Episode whose meta cannot be stored: meta.a: x", "MetaNotSerializable"),
        ("UnicodeEncodeError: the rollout returned an Episode whose outcome is not valid Unicode: a\\udcff", "UnicodeEncodeError"),
        ("rollout worker exited with code -9", "rollout worker exited with code -9"),
        ("rollout returned int, expected Episode", "rollout returned int, expected Episode"),
        # Another tool's text, which is no traceback Python wrote whole.
        ("the job failed\nagent.errors.Refused: no", "Refused"),
        ("it broke.", "it broke"),
        ("...", "..."),
        (" \n", "unknown"),
        ("", "unknown"),
        ("Traceback (most recent call last):", "Traceback (most recent call last)"),
    ],
)
def test_a_text_that_is_no_traceback_keeps_its_name_and_none_is_without_one(text: str, name: str) -> None:
    assert _ops._error_kind(text) == name
