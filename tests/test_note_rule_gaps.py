"""Two ways a note got past the note rule.

A note is refused when it holds a format character (Unicode category Cf) other than the zero
width joiner and the zero width non-joiner: the characters that reverse or isolate the direction
of the text after them, the invisible marks and spaces, and the rest of the category, none of
which is a control character. A saved comparison's ``note_a`` and ``note_b`` are read back by
the rule a manifest's note is read by, so a note the rule refuses is in no result.
"""

from __future__ import annotations

import contextlib
import io
import json
import unicodedata
from collections.abc import Iterator
from pathlib import Path

import pytest

from poisson_prove import core
from poisson_prove._names import note_unfit
from poisson_prove.cli import main
from poisson_prove.store import Store

REFUSED = {
    "left-to-right embedding": "‪",
    "right-to-left embedding": "‫",
    "pop directional formatting": "‬",
    "left-to-right override": "‭",
    "right-to-left override": "‮",
    "left-to-right isolate": "⁦",
    "right-to-left isolate": "⁧",
    "first strong isolate": "⁨",
    "pop directional isolate": "⁩",
    "left-to-right mark": "‎",
    "right-to-left mark": "‏",
    "arabic letter mark": "؜",
    "zero width space": "​",
    "word joiner": "⁠",
    "zero width no-break space": "﻿",
    "soft hyphen": "­",
    "mongolian vowel separator": "᠎",
    "a tag character": "\U000e0061",
    "interlinear annotation anchor": "￹",
}
KEPT = {
    "a zero width joiner in an emoji": "ship it \U0001f469‍\U0001f4bb",
    "a zero width non-joiner in Persian": "می‌خواهم",
    "a variation selector": "retry ❤️",
    "right-to-left letters": "שלום retry once",
}


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_note_with_a_format_character_is_refused(name: str) -> None:
    char = REFUSED[name]
    assert unicodedata.category(char) == "Cf"
    why = note_unfit(f"retry once {char}gnp.exe")
    assert why is not None and "format" in why
    assert note_unfit("retry once gnp.exe") is None


@pytest.mark.parametrize("name", sorted(KEPT))
def test_a_note_a_person_writes_is_still_a_note(name: str) -> None:
    assert note_unfit(KEPT[name]) is None


def _run(*words: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(words))
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.chdir(tmp_path)
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)
    assert _run("init", "--example")[0] == 0
    yield tmp_path


SMALL = ("--yes", "--replicates", "3", "--max-mde", "1")


def test_sweep_refuses_a_note_that_reverses_its_text_and_writes_nothing(folder: Path) -> None:
    code, _, err = _run("sweep", *SMALL, "--note", "retry once ‮gnp.exe")
    assert code != 0
    assert "--note cannot be recorded" in err and "format" in err
    assert "‮" not in err
    assert not (folder / "prove-runs").exists() or not Store(folder / "prove-runs").runs()


def test_a_stored_note_with_a_format_character_reads_as_no_note(folder: Path) -> None:
    assert _run("sweep", *SMALL, "--name", "base", "--note", "first note")[0] == 0
    store = Store(folder / "prove-runs")
    (run,) = store.runs()
    path = folder / "prove-runs" / run / "manifest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["note"] == "first note"
    document["note"] = "retry once ‮gnp.exe"
    path.write_text(json.dumps(document), encoding="utf-8")
    assert store.manifest(run).note is None
    code, out, _ = _run("runs", "--json")
    assert code == 0 and "‮" not in out and "\\u202e" not in out


def test_a_saved_comparisons_notes_are_read_back_by_the_note_rule(folder: Path) -> None:
    assert _run("sweep", *SMALL, "--name", "base", "--note", "first note")[0] == 0
    assert _run("sweep", *SMALL, "--pair-with", "base", "--name", "retry", "--note", "second")[0] == 0
    code, _, err = _run("diff", "base", "retry", "--save", "--json")
    assert code in (0, 2, 3), err
    root = folder / "prove-runs"
    (saved,) = (root / ".poisson" / "artifacts" / "comparison").iterdir()
    path = saved / "comparison.json"
    store = core.open_store(root)
    assert core.artifact(store, saved.name).result["note_a"] == "first note"
    assert core.artifact(store, saved.name).result["note_b"] == "second"

    document = json.loads(path.read_text(encoding="utf-8"))
    document["note_a"] = "\x1b[31mzqxmark\x1b[0m\nsecond line"
    document["note_b"] = "  retry once ‮gnp.exe"
    path.write_text(json.dumps(document), encoding="utf-8")
    result = core.artifact(store, saved.name).result
    assert "note_a" not in result and "note_b" not in result
    assert "zqxmark" not in json.dumps(result) and "gnp.exe" not in json.dumps(result)

    document["note_a"] = ["not", "a", "string"]
    document["note_b"] = "  kept, trimmed  "
    path.write_text(json.dumps(document), encoding="utf-8")
    result = core.artifact(store, saved.name).result
    assert "note_a" not in result and result["note_b"] == "kept, trimmed"
