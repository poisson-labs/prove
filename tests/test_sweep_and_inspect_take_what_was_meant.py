"""Three places a first sweep stopped short.

**The defects.** ``sweep --ladder`` in a folder whose spec has a name of its own said ``no sweep spec
here`` and offered only ``init``. ``inspect --where request=cancel`` was refused for want of quotes inside
the value, which ``report --fix`` does without. And a ``sweep --dry-run`` that passed ended with no
``next:`` line.
"""

from __future__ import annotations

import json
import shlex
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from lc_support import prove, strict
from poisson_prove import cli
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash

SPEC = """\
target = "poisson_prove.examples.mock_agent:rollout"
target_id = "support"
t_unit = "tool_calls"
replicates = 2

[axes.task_id]
type = "categorical"
values = ["search"]
"""
SMALL = ("--max-mde", "1")


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    here = tmp_path / "work"
    here.mkdir()
    monkeypatch.chdir(here)
    return here


def _nexts(err: str) -> list[str]:
    return [line.removeprefix("  next: ") for line in err.splitlines() if line.startswith("  next: ")]


def _run(folder: Path, command: str) -> Any:
    """A printed command, run as printed on the store it names."""
    words = shlex.split(command)
    assert words[0] == "poisson-prove" and words[1] == "--store", command
    return prove(words[2], *words[3:])


# ---------- a spec of another name ----------


@pytest.mark.parametrize("argv", [("--ladder",), ("--dry-run", *SMALL), ("--yes", *SMALL)], ids=["ladder", "dry run", "sweep"])
def test_the_spec_that_is_there_is_named_and_the_next_line_runs_on_it(argv: tuple[str, ...], folder: Path) -> None:
    enough = SPEC.replace("replicates = 2", "replicates = 400") if argv == ("--ladder",) else SPEC
    (folder / "support.toml").write_text(enough, encoding="utf-8")
    refused = prove("runs", "sweep", *argv)
    assert refused.code == 1 and "support.toml here is a sweep spec" in refused.err, refused.err
    (command,) = _nexts(refused.err)
    assert command == shlex.join(["poisson-prove", "--store", "runs", "sweep", "support.toml", *argv])
    assert _run(folder, command).code == 0


VERBS = ("init", "sweep", "diff", "report", "paired", "check", "serve", "inspect", "runs", "ui", "where")


@pytest.mark.parametrize("one_word", [False, True], ids=["--store NAME", "--store=NAME"])
@pytest.mark.parametrize("store", VERBS)
def test_the_next_line_runs_as_printed_on_a_store_with_a_verb_s_name(store: str, one_word: bool, folder: Path) -> None:
    """The store is typed before the verb, and the first word with the verb's name can be its."""
    (folder / "support.toml").write_text(SPEC, encoding="utf-8")
    words = [f"--store={store}"] if one_word else ["--store", store]
    refused = _as_typed(*words, "--plain", "sweep", "--dry-run", *SMALL)
    assert refused[0] == 1, refused
    (command,) = _nexts(refused[1])
    assert command == shlex.join(["poisson-prove", *words, "--plain", "sweep", "support.toml", "--dry-run", *SMALL])
    assert _as_typed(*shlex.split(command)[1:])[0] == 0


def _as_typed(*words: str) -> tuple[int, str]:
    out, err = StringIO(), StringIO()
    return cli.main(list(words), stdout=out, stderr=err, stdin=StringIO()), err.getvalue()


def test_each_spec_is_named_and_no_other_file(folder: Path) -> None:
    for name in ("b.toml", "a.toml", "-c.toml"):
        (folder / name).write_text(SPEC, encoding="utf-8")
    (folder / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    (folder / "broken.toml").write_text("axes = [", encoding="utf-8")
    refused = prove("runs", "sweep", "--dry-run")
    assert "-c.toml, a.toml and b.toml here are sweep specs" in refused.err
    assert _nexts(refused.err) == [
        "poisson-prove --store runs sweep --dry-run -- -c.toml",
        "poisson-prove --store runs sweep a.toml --dry-run",
        "poisson-prove --store runs sweep b.toml --dry-run",
    ]
    for name in ("d.toml", "e.toml"):
        (folder / name).write_text(SPEC, encoding="utf-8")
    many = prove("runs", "sweep", "--dry-run")
    assert "-c.toml, a.toml, b.toml and others here are sweep specs" in many.err and len(_nexts(many.err)) == 3


def test_with_no_spec_at_all_it_says_how_to_begin_and_that_a_file_can_be_given(folder: Path) -> None:
    refused = prove("runs", "sweep", "--ladder")
    assert refused.code == 1 and "no ./prove.toml in this folder" in refused.err and "poisson-prove sweep my.toml" in refused.err
    assert _nexts(refused.err)[0] == "poisson-prove init"


# ---------- a value of --where ----------


def _store(root: Path, configs: list[dict[str, Any]], axis_types: dict[str, Any]) -> Path:
    store = Store(root)
    store.create_run(RunManifest(
        run_id="kept", target_id="agent", run_salt="s", t_unit="steps", axis_types=axis_types, backend="local",
        environment={"sweep": {"configs": configs}},
    ))
    store.append("kept", [
        EpisodeRecord(
            run_id="kept", config_hash=config_hash(config), config=config, seed=i, replicate_index=0, outcome="fail", t=2.0,
            horizon=10.0, meta={}, confidence=None, error=None, wall_time=0.1, backend_meta={},
        )
        for i, config in enumerate(configs)
    ])
    store.mark_complete("kept")
    return root


def _kept(root: Path, where: str) -> list[Any]:
    ran = prove(root, "inspect", "latest", "--event", "fail", "--where", where, "--json")
    assert ran.code == 0, ran.err
    key = where.partition("=")[0].strip()
    return [episode["config"][key] for episode in strict(ran.out)["episodes"]]


@pytest.mark.parametrize("where", ["request=cancel", 'request="cancel"', "request='cancel'", " request = cancel "])
def test_a_word_is_the_same_with_and_without_quotes(where: str, tmp_path: Path) -> None:
    root = _store(tmp_path / "runs", [{"request": "cancel"}, {"request": "refund"}], {"request": "categorical"})
    assert (_kept(root, where) if where[0] != " " else _kept(root, where.strip())) == ["cancel"]


@pytest.mark.parametrize("where", ["size=1", 'size="1"', "size='1'"])
def test_every_reading_the_run_holds_matches(where: str, tmp_path: Path) -> None:
    both = _store(tmp_path / "both", [{"size": 1}, {"size": "1"}, {"size": 2}], {"size": "categorical"})
    assert sorted(_kept(both, where), key=repr) == ["1", 1]
    number = _store(tmp_path / "number", [{"size": 1.0}, {"size": 2.0}], {"size": "continuous"})
    assert _kept(number, where) == [1.0]
    text = _store(tmp_path / "text", [{"size": "1"}, {"size": "2"}], {"size": "categorical"})
    assert _kept(text, where) == ["1"]


def test_true_is_the_word_and_the_truth_value_and_never_the_number_one(tmp_path: Path) -> None:
    root = _store(tmp_path / "runs", [{"flag": True}, {"flag": "true"}, {"flag": 1}, {"flag": False}], {"flag": "categorical"})
    kept = _kept(root, "flag=true")
    assert sorted(map(repr, kept)) == ["'true'", "True"]
    assert [repr(v) for v in _kept(root, "flag=1")] == ["1"]


@pytest.mark.parametrize("where, kept", [
    ('tag="a"b"', ['a"b']), ("tag='it's'", ["it's"]), ('tag=a"b', ['a"b']), ('tag=""', [""]),
    # A path as it was typed, and the line break TOML reads in it.
    (r'tag="C:\new"', ["C:\new", r"C:\new"]), (r"tag='C:\new'", [r"C:\new"]), (r"tag=C:\new", [r"C:\new"]),
    (r'tag="\d+"', [r"\d+"]),
])
def test_a_quoted_value_is_the_characters_between_its_quotes(where: str, kept: list[str], tmp_path: Path) -> None:
    """Text that is no TOML string between its quotes was refused, and one that is was read as TOML alone."""
    held = ['a"b', "it's", "", "C:\new", r"C:\new", r"\d+", "d+"]
    root = _store(tmp_path / "runs", [{"tag": value} for value in held], {"tag": "categorical"})
    assert sorted(_kept(root, where)) == sorted(kept)


@pytest.mark.parametrize("where", ["request", "=cancel"])
def test_what_is_no_key_and_value_is_still_refused(where: str, tmp_path: Path) -> None:
    root = _store(tmp_path / "runs", [{"request": "cancel"}], {"request": "categorical"})
    refused = prove(root, "inspect", "latest", "--event", "fail", "--where", where)
    assert refused.code == 1 and refused.out == "" and "--where" in refused.err


# ---------- after a dry run ----------


def test_a_dry_run_that_passes_ends_with_the_sweep_as_typed(folder: Path) -> None:
    (folder / "my spec.toml").write_text(SPEC, encoding="utf-8")
    typed = ("sweep", "my spec.toml", "--dry-run", *SMALL, "--note", "a new prompt")
    passed = prove("runs", *typed)
    assert passed.code == 0
    last = passed.out.splitlines()[-1]
    assert last == '  next: poisson-prove --store runs sweep "my spec.toml" --max-mde 1 --note "a new prompt"'
    document = json.loads(prove("runs", *typed, "--json").out)
    assert document["next"] == [f"{last.removeprefix('  next: ')} --json"]
    assert _run(folder, f"{last.removeprefix('  next: ')} --yes").code == 0


def test_a_ladder_and_a_sweep_that_runs_print_no_such_line(folder: Path) -> None:
    (folder / "prove.toml").write_text(SPEC, encoding="utf-8")
    ladder = prove("runs", "sweep", "--ladder", *SMALL)
    assert ladder.code == 0 and "next:" not in ladder.out and "  pick " in ladder.out
    ran = prove("runs", "sweep", "--yes", *SMALL)
    plan = ran.out[: ran.out.index("\ndone  ")]
    assert ran.code == 0 and "next:" not in plan
