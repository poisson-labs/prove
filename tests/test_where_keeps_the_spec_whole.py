"""``where local``, ``modal`` and ``cloud`` change the where-to-run table and nothing else, or
refuse and leave the file as it was.

The tables are found by reading lines, and a line can look like a header without being one (inside
a text or a list written over several lines), or declare a table without looking like one (an
inline table, a dotted key, a quoted header). ``where`` used to say it had written the spec, exit
0, and leave a file that did not parse, or one that still held the table it said it took out.

A spec that no command could read (a mistake in the TOML, a file that is not UTF-8) is refused in
the sentence ``sweep`` refuses it with, exit 1, and not as a failure inside Prove.

One case for each form, under each answer, plus what an ordinary spec keeps. On the fakes of
``rb_cloud_support.py`` and a stand-in ``modal`` client; no account is touched, and Modal's own
client is never loaded into the test process, where a later test would find it.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import _where
from rb_cloud_support import CloudWorld, Pool, world
from test_rb_cloud_readiness import install_modal

HEAD = """target_id = "t@v0"
t_unit = "steps"
replicates = 2

[axes.cell]
type = "categorical"
values = ["a", "b"]
"""
CLOUD = """
["cloud"]
provider = "aws"
region = "us-east-2"
machine_type = "m7i.2xlarge"
nodes = 1
ledger = "ledger.jsonl"
stop_cost = 1.0
max_cost = 1.0
est_seconds_per_episode = 1.0
"""
INLINE = "modal = { max_cost = 5.0 }"
DOTTED = "modal.max_cost = 5.0"
NOTES = '''
[notes]
text = """
how we ran it before:
[modal]
max_cost = 5
"""
owner = "me"
'''
PYTHON = '''
[modal]
max_cost = 5.0

[modal.image]
python = """
[3.12]"""
gpu = "A10G"
'''
NESTED = """
[cloud]
provider = "aws"
packages = [
  ["pkg"],
]
region = "us-east-2"
"""


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    install_modal(monkeypatch, "ak-test-token-id")
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


def rest(text: str) -> dict[str, Any]:
    """The spec without its where-to-run tables."""
    return {k: v for k, v in tomllib.loads(text).items() if k not in ("cloud", "burla", "modal")}


def held(text: str) -> list[str]:
    return [k for k in ("cloud", "burla", "modal") if k in tomllib.loads(text)]


# ---------- a table declared in a form where does not edit ----------


@pytest.mark.parametrize("answer", ["local", "modal", "cloud"])
@pytest.mark.parametrize(
    ("text", "line", "table"),
    [
        pytest.param(f"{INLINE}\n{HEAD}", 1, "modal", id="inline"),
        pytest.param(f"# ours\n{DOTTED}\n{HEAD}", 2, "modal", id="dotted"),
        pytest.param(f"{HEAD}{CLOUD}", 9, "cloud", id="quoted"),
        pytest.param(f"{HEAD}{NOTES}\n['modal']\n", 17, "modal", id="quoted-below-a-text"),
    ],
)
def test_a_table_in_another_form_is_refused_naming_its_line(
    w: CloudWorld, answer: str, text: str, line: int, table: str
) -> None:
    w.spec.write_text(text, encoding="utf-8")
    done = w.run("where", answer, "--yes")
    assert done.code == 1 and done.out == "", done
    [error] = done.errors
    assert f"line {line} of prove.toml sets {table} " in error and f"[{table}] header" in error, error
    assert w.spec.read_text(encoding="utf-8") == text, "the file was changed"


@pytest.mark.parametrize("line", ["image = { python = '3.12' }", "image.python = '3.12'"])
def test_an_image_table_inside_the_modal_table_is_not_lost(w: CloudWorld, line: str) -> None:
    """``where modal`` keeps the image tables. One given inside ``[modal]`` has no header to keep,
    so the change is refused; ``where local`` takes the whole table out."""
    text = f"{HEAD}\n[modal]\n{line}\n"
    w.spec.write_text(text, encoding="utf-8")
    done = w.run("where", "modal", "--max-cost", "5", "--yes")
    assert done.code == 1 and w.spec.read_text(encoding="utf-8") == text, done
    assert "line 10 of prove.toml sets modal.image " in done.errors[0], done
    assert w.run("where", "local").code == 0
    assert w.spec.read_text(encoding="utf-8") == HEAD


# ---------- a line that looks like a header and is not one ----------


@pytest.mark.parametrize("answer", ["local", "modal", "cloud"])
def test_a_text_that_shows_a_modal_header_is_kept(w: CloudWorld, answer: str) -> None:
    text = HEAD + NOTES
    w.spec.write_text(text, encoding="utf-8")
    done = w.run("where", answer, "--yes")
    after = w.spec.read_text(encoding="utf-8")
    assert done.code == 0, done
    assert after.startswith(text) and rest(after) == rest(text)
    assert held(after) == ([] if answer == "local" else [answer]), after


@pytest.mark.parametrize("answer", ["local", "modal", "cloud"])
@pytest.mark.parametrize("table", [PYTHON, NESTED], ids=["modal-image-python", "cloud-packages"])
def test_a_value_with_a_line_that_starts_with_a_bracket_goes_or_stays_whole(
    w: CloudWorld, answer: str, table: str
) -> None:
    text = HEAD + table + '\n[notes]\nowner = "me"\n'
    w.spec.write_text(text, encoding="utf-8")
    done = w.run("where", answer, "--yes")
    after = w.spec.read_text(encoding="utf-8")
    if done.code == 1:
        # ``where cloud`` over a package that is not a name: refused for that, nothing written.
        assert answer == "cloud" and table is NESTED and after == text, done
        return
    assert done.code == 0, done
    assert rest(after) == rest(text)
    assert held(after) == ([] if answer == "local" else [answer]), after
    if answer == "modal" and table is PYTHON:
        assert tomllib.loads(after)["modal"]["image"] == tomllib.loads(text)["modal"]["image"]


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_an_ordinary_list_over_several_lines_is_written_as_before(tmp_path: Path, eol: str) -> None:
    table = '\n[modal]\nsecrets = [\n  "one",\n  "two",\n]\n\n[modal.image]\npip = [\n  "a",\n  "b[extra]",\n]\n'
    spec = tmp_path / "prove.toml"
    text = (HEAD + table + "\n[when]\nat = nan\nday = 2026-12-23\n").replace("\n", eol)
    spec.write_bytes(text.encode())
    _where.write(spec, _where.table("modal", {"max_cost": 5.0, "secrets": ["one", "two"]}))
    after = tomllib.loads(spec.read_bytes().decode())
    assert after["modal"] == {
        "max_cost": 5.0, "secrets": ["one", "two"], "image": {"pip": ["a", "b[extra]"]},
    }
    _where.write(spec, "")
    assert spec.read_bytes().decode() == (HEAD + "\n[when]\nat = nan\nday = 2026-12-23\n").replace("\n", eol)


# ---------- a spec that cannot be read ----------


@pytest.mark.parametrize("words", [(), ("--json",), ("local",), ("modal", "--yes"), ("cloud", "--yes")], ids=lambda w: " ".join(w) or "bare")
@pytest.mark.parametrize("name", ["prove.toml", "old.toml"])
@pytest.mark.parametrize("held", [b'target_id = "t\n', "t_unit = 'étapes'\n".encode("latin-1")], ids=["not-toml", "not-utf-8"])
def test_a_spec_that_cannot_be_read_is_refused_in_the_sweeps_words(
    w: CloudWorld, held: bytes, name: str, words: tuple[str, ...]
) -> None:
    spec = w.root / name
    spec.write_bytes(held)
    named = [] if name == "prove.toml" else ["--spec", name]
    swept = w.run("sweep", name, "--dry-run")
    done = w.run("where", *words, *named)
    assert swept.code == done.code == 1 and done.out == "", (swept, done)
    assert done.errors == swept.errors and name in done.errors[0], (swept, done)
    assert "unexpected failure" not in done.err and done.nexts == [], done
    assert spec.read_bytes() == held
    assert not (w.home / ".cache" / "poisson-prove" / "errors.log").exists()


@pytest.mark.parametrize("words", [(), ("local",)], ids=["bare", "local"])
def test_a_spec_that_cannot_be_read_because_of_its_mode_is_refused_the_same_way(
    w: CloudWorld, words: tuple[str, ...]
) -> None:
    spec = w.root / "prove.toml"
    spec.write_text(HEAD, encoding="utf-8")
    spec.chmod(0)
    try:
        if os.access(spec, os.R_OK):
            pytest.skip("the file can be read although its mode forbids it (as root can)")
        swept = w.run("sweep", "prove.toml", "--dry-run")
        done = w.run("where", *words)
    finally:
        spec.chmod(0o644)
    assert swept.code == done.code == 1 and done.out == "", (swept, done)
    assert done.errors == swept.errors and "prove.toml" in done.errors[0], (swept, done)
    assert "unexpected failure" not in done.err and done.nexts == [], done


# ---------- the check itself ----------


def test_nothing_is_written_that_does_not_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever finds the tables: when it finds a wrong one, the text is read back before it is
    written, and the file stays as it was."""
    spec = tmp_path / "prove.toml"
    spec.write_text(HEAD + PYTHON, encoding="utf-8")
    monkeypatch.setattr(_where, "_segments", lambda lines: [_where._Segment(9, 13, "modal", False)])
    with pytest.raises(_where.WhereError) as refused:
        _where.write(spec, "")
    assert "nothing was written" in str(refused.value)
    assert spec.read_text(encoding="utf-8") == HEAD + PYTHON
    assert [p.name for p in tmp_path.iterdir()] == ["prove.toml"]
