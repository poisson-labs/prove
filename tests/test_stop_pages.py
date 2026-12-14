"""What the pages say about a sweep that stops, a dry run that is refused, and the names another
tool stands on, held to the pages' own tables and to what the build prints.

The pages are ``docs/stability.md`` ("the page"), ``docs/python.md``, ``docs/commands/sweep.md``
and ``docs/terminal-app.md``. A test here reads a table's rows and cells, the names a paragraph
holds in backticks, and the plain words a fact needs (a signal's name, a number); it never holds a
sentence. How each part is found:

- **The options table** is read as ``test_lr_m1_contract.page_options`` reads it. "Under the table"
  is the text of that section after the table's last row, by paragraph.
- **The promised names** are read as ``test_promised_python_names.promised`` reads them.
- **The manifest's item** is, on ``docs/stability.md`` and on ``docs/python.md``, the one list item
  that opens with ``Store.manifest`` in backticks.
- **The pair document's table** is under the ``###`` heading that holds
  ``poisson-prove.viewpair/7`` in backticks, inside "The named keys": the first table there whose
  first two header cells are ``Key`` and ``Type``; further columns are not read. A key is written
  as the other key tables write one, with ``[]`` after a key for each item of a list and
  ``<side>`` for ``a`` and ``b``. A name written ``.name`` stands beside the key before it and
  replaces as many of its last parts as it has itself, so ``.n_b`` after ``panels[].cells[].n_a``
  is ``panels[].cells[].n_b`` and ``.text.q`` after ``tree.bound.text.bound`` is
  ``tree.bound.text.q``. A type is read up to its first colon or semicolon: ``string``,
  ``number``, ``whole number``, ``true or false``, ``object``, ``list``, ``list of strings``,
  ``list of lists of strings``, ``list of objects``, ``one of`` or ``the string`` with its words in
  backticks, each with ``or null`` where null is allowed.
- **The stop table** is the one table of "The exit codes" whose first header cell is
  ``stopped_by`` in backticks. A row's first cell holds the word in backticks, or says null; its
  verdict is the one word in backticks in the column headed "Verdict"; its code is the number in
  the column headed "Exit".
- **The sweep's key table** is read as ``test_lr_m1_contract`` reads it, and a cell's finer facts
  from the cell itself: the names it holds in backticks, and what follows its
  ``when `verdict` is`` list.
- **A command page's exit codes** are the list items of its "Exit codes" section, each found by
  the code that opens it in backticks.

The runs these tests read are swept once for a whole test run by this build, on this machine, from a
target written here: two axes of two values, 30 replicates, a fixed salt, and an outcome that is a
function of the condition and the seed alone.
"""

from __future__ import annotations

import json
import re
import warnings
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from test_lr_m1_contract import (
    DOCS,
    SWEEP,
    TICK,
    WORDS,
    Kind,
    When,
    _shared,
    key_table,
    page,
    page_options,
    page_rows,
    prove,
    read_keys,
    section,
    strict,
    tables,
)
from test_promised_python_names import calls, promised

VIEWPAIR = "poisson-prove.viewpair/7"


def flat(text: str) -> str:
    return " ".join(text.split())


def plain(text: str) -> str:
    """``text`` on one line with its backticks taken out."""
    return flat(text).replace("`", "")


def blocks(text: str) -> list[str]:
    """The paragraphs and list items of ``text``."""
    return [block for block in re.split(r"\n\s*\n|\n(?=- )", text) if block.strip()]


def sentences(text: str) -> list[str]:
    """``text`` cut after each full stop that ends a sentence."""
    return re.split(r"(?<=\.)\s+", flat(text))


def words_in_backticks(text: str) -> set[str]:
    """Every word ``text`` holds in backticks, a name of several words (a command with its
    options) word by word."""
    return {word for tick in TICK.findall(text) for word in tick.split()}


def manifest_item(name: str) -> str:
    """The list item of ``docs/<name>`` that opens with ``Store.manifest`` in backticks."""
    found = [b for b in blocks((DOCS / name).read_text(encoding="utf-8")) if b.lstrip("- \n").startswith("`Store.manifest")]
    assert len(found) == 1, f"{len(found)} list items of docs/{name} open with `Store.manifest`"
    return found[0]


# ---------- the runs, swept once ----------

TARGET = '''\
from poisson_prove import Episode


def _ended(bad):
    return Episode("bad" if bad else "ok", 1.0, 10.0)


def calm(cfg, seed):
    return _ended(False)


def broken(cfg, seed):
    return _ended(True)


def split(cfg, seed):
    return _ended(cfg["x"] == "p")


def some(cfg, seed):
    return _ended(cfg["x"] == "p" and seed % 10 == 0)
'''
DESIGN = """\
target_id = "stop-pages"
t_unit = "steps"
replicates = 30

[axes.x]
type = "categorical"
values = ["p", "q"]

[axes.y]
type = "categorical"
values = ["u", "v"]
"""
DECLARE = {"outcomes": ["bad", "ok"], "failures": ["bad"], "successes": ["ok"], "steps": ["plan", "act"], "gates": ["act"]}
SWEEP_FILES = {
    "bare.toml": DESIGN,
    "declared.toml": DESIGN + "\n[declare]\n" + "".join(f"{key} = {json.dumps(value)}\n" for key, value in DECLARE.items()),
    "captured.toml": DESIGN + "\n[capture]\nmax_observation_bytes = 1024\n",
    "uncaptured.toml": DESIGN + '\n[capture]\nmax_observation_bytes = 1024\ninstrument = ["no-such-instrumentor"]\n',
}
SALT = "00000000000000aa"
_XY = ("--x", "x", "--y", "y")
#: Each store's sweeps, in order: (the run's name, the sweep file, the rollout, more of the command).
SWEEPS: dict[str, list[tuple[str, str, str, tuple[str, ...]]]] = {
    "declared-runs": [
        ("base", "declared.toml", "calm", ("--salt", SALT)),
        ("short", "declared.toml", "split", ("--pair-with", "base", "--max-rollouts", "93")),
        ("some", "declared.toml", "some", ("--pair-with", "base")),
        ("broken", "declared.toml", "broken", ("--pair-with", "base")),
    ],
    "bare-runs": [
        ("base", "bare.toml", "calm", ("--salt", SALT)),
        ("split", "bare.toml", "split", ("--pair-with", "base")),
    ],
    "capture-runs": [
        ("on", "captured.toml", "calm", ()),
        ("off", "uncaptured.toml", "calm", ()),
    ],
}
#: Each comparison ``serve --json`` prints: (its store, the two runs, more of the command).
#:
#: - ``filled``: the second run stopped short, both declared outcomes are compared (each trial ends
#:   in one of the two), and two conditions got worse.
#: - ``empty``: two complete runs, one event, one free axis, nothing flagged.
#: - ``no-kind``: two runs that declare nothing, so the events have no kind.
#: - ``all-moved``: every compared condition moved, read by the test that does not pair.
#: - ``faint``: two conditions flagged at a level above the one the labels of "how sure" start at.
COMPARISONS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "filled": ("declared-runs", "base", "short", _XY),
    "empty": ("declared-runs", "base", "some", ("--x", "x", "--fix", "y=u", "--event", "bad")),
    "no-kind": ("bare-runs", "base", "split", (*_XY, "--event", "bad", "--event", "ok")),
    "all-moved": ("declared-runs", "base", "broken", (*_XY, "--event", "bad", "--method", "fisher_bh")),
    "faint": ("declared-runs", "base", "some", (*_XY, "--event", "bad", "--q", "0.5")),
}


def _build(staging: Path) -> None:
    work = staging / "work"
    work.mkdir()
    (work / "pages_target.py").write_text(TARGET, encoding="utf-8")
    for name, text in SWEEP_FILES.items():
        (work / name).write_text(text, encoding="utf-8")

    def chain(store: str) -> dict[str, str]:
        ids: dict[str, str] = {}
        for name, file, rollout, more in SWEEPS[store]:
            ran = prove(work, "--store", store, "sweep", file, "--target", f"pages_target:{rollout}", "--name", name,
                        "--max-mde", "1", "--yes", "--json", *more)
            assert ran.code == (3 if "--max-rollouts" in more else 0), (store, name, ran.code, ran.err[-600:])
            ids[name] = ran.doc["run_id"]
        for name, (where, a, b, more) in COMPARISONS.items():
            if where == store:
                ran = prove(work, "--store", store, "serve", a, b, *more, "--json")
                assert ran.code == 0, (name, ran.code, ran.err[-600:])
                (staging / f"{name}.json").write_bytes(ran.out)
        return ids

    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = dict(zip(SWEEPS, pool.map(chain, SWEEPS), strict=True))
    (staging / "runs.json").write_text(json.dumps(ids), encoding="utf-8")


@dataclass(frozen=True)
class Swept:
    root: Path

    def store(self, name: str) -> Path:
        return self.root / "work" / name

    def run(self, store: str, name: str) -> str:
        return str(json.loads((self.root / "runs.json").read_text(encoding="utf-8"))[store][name])

    def served(self, name: str) -> dict[str, Any]:
        return strict((self.root / f"{name}.json").read_bytes())


@pytest.fixture(scope="session")
def swept(tmp_path_factory: pytest.TempPathFactory) -> Swept:
    return Swept(_shared(tmp_path_factory, "stop-pages", _build))


# ---------- the options ----------

SERVE_OPTIONS = {"RUN", "--json", "--store", "--event", "--x", "--method"}
BACKENDS = {"local", "modal", "cloud"}


def under_the_options_table() -> list[str]:
    body = section(page(), "options").splitlines()
    last = max(at for at, line in enumerate(body) if line.lstrip().startswith("|"))
    return blocks("\n".join(body[last + 1 :]))


def test_sr41_the_page_lists_where_a_sweep_runs_how_it_resumes_and_what_serve_json_is_passed(tmp_path: Path) -> None:
    """Each option the page lists for ``sweep`` and for ``serve`` has a line of its own in that
    command's ``--help``. ``sweep`` lists ``--backend`` and ``--resume``; ``serve`` has a row with
    the two runs and five options. Under the table the page names the three places a sweep runs
    beside ``--backend``, and nowhere in the section the name the option no longer takes."""
    assert "burla" not in section(page(), "options").lower()
    listed = page_options()
    for command in ("sweep", "serve"):
        ran = prove(tmp_path, command, "--help")
        assert ran.code == 0, ran.err
        lines = [line for line in ran.out.decode("utf-8").splitlines() if re.match(r"  \S", line)]
        given = {word.rstrip(",") for line in lines for word in line.split()[:2] if word.startswith("-")} | {line.split()[0] for line in lines}
        assert not listed.get(command, set()) - given, (command, sorted(listed[command] - given))
    assert {"--backend", "--resume"} <= listed["sweep"], sorted(listed["sweep"])
    assert "serve" in listed, sorted(listed)
    assert SERVE_OPTIONS <= listed["serve"], sorted(SERVE_OPTIONS - listed["serve"])
    named = [set(TICK.findall(block)) for block in under_the_options_table()]
    assert any({"--backend"} | BACKENDS <= names for names in named), named


# ---------- the Python names ----------


def test_sr42_episode_and_the_unpaired_warning_are_promised_and_the_warning_can_be_made_an_error(swept: Swept) -> None:
    """``poisson_prove.Episode`` and ``poisson_prove.diff.UnpairedAnalysis`` import as written. The
    second is a warning category: a filter on it turns a comparison of two runs that share their
    seeds, read by a test that does not pair them, into an error. Both are rows of the promised
    names, each opening ``kept``, the warning's saying it is one."""
    import poisson_prove
    from poisson_prove.diff import UnpairedAnalysis, multi_diff
    from poisson_prove.store import Store

    assert isinstance(poisson_prove.Episode, type)
    assert issubclass(UnpairedAnalysis, Warning)
    store = Store(swept.store("declared-runs"))
    a, b = (swept.run("declared-runs", name) for name in ("base", "some"))
    read = {"manifest_a": store.manifest(a), "manifest_b": store.manifest(b), "events": ["bad"]}
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnpairedAnalysis)
        with pytest.raises(UnpairedAnalysis):
            multi_diff(store.read(a), store.read(b), method="fisher_bh", **read)
        assert multi_diff(store.read(a), store.read(b), method="mcnemar_bh", **read).unpaired_analysis is False
    rows = promised()
    for name in ("poisson_prove.Episode", "poisson_prove.diff.UnpairedAnalysis"):
        assert name in rows, f"{name} is not among the promised names"
        assert rows[name].lower().startswith("kept"), (name, rows[name])
    assert "warning" in rows["poisson_prove.diff.UnpairedAnalysis"].lower()


DECLARED = ("outcomes", "failures", "successes", "steps", "gates")


@pytest.mark.parametrize("name", ["stability.md", "python.md"])
def test_sr43_a_runs_declaration_is_five_tuples_of_strings_or_none_and_the_pages_name_the_five(name: str, swept: Swept) -> None:
    """A run swept from a file with ``[declare]`` gives ``outcomes``, ``failures``, ``successes``,
    ``steps`` and ``gates`` through ``Store.manifest(run).declared``, each a tuple of strings; a run
    swept from a file without gives ``None``. The manifest's item names ``declared``, the five and
    ``None``."""
    from poisson_prove.store import Store

    declared = Store(swept.store("declared-runs")).manifest(swept.run("declared-runs", "base")).declared
    for key in DECLARED:
        value = getattr(declared, key)
        assert type(value) is tuple and all(type(item) is str for item in value), (key, value)
        assert sorted(value) == sorted(DECLARE[key]), (key, value)
    assert Store(swept.store("bare-runs")).manifest(swept.run("bare-runs", "base")).declared is None
    named = set(TICK.findall(manifest_item(name)))
    assert {"declared", "None", *DECLARED} <= named, sorted({"declared", "None", *DECLARED} - named)


@pytest.mark.parametrize("name", ["stability.md", "python.md"])
def test_sr44_the_pages_send_a_reader_to_store_manifest_and_do_not_promise_the_files_keys(name: str) -> None:
    """The manifest's item names ``Store.manifest`` again as the way a manifest is read, and names
    the file ``manifest.json`` in a sentence that says "not promised"."""
    item = manifest_item(name)
    assert len([tick for tick in TICK.findall(item) if tick.startswith("Store.manifest")]) >= 2, flat(item)[:300]
    about_the_file = [s for s in sentences(item) if any("manifest.json" in tick for tick in TICK.findall(s))]
    assert about_the_file, f"docs/{name}: the item names no manifest.json"
    assert any("not promised" in s.lower() for s in about_the_file), about_the_file


def test_sr44_what_the_promise_does_not_cover_names_the_manifest_file() -> None:
    named = TICK.findall(section(page(), "not cover"))
    assert any("manifest.json" in tick for tick in named), named


@pytest.mark.parametrize("name", ["stability.md", "python.md"])
def test_sr62_a_captured_runs_manifest_says_whether_traces_were_recorded_and_why_not(name: str, swept: Swept) -> None:
    """A run swept with ``[capture]`` gives ``environment["capture"]`` through ``Store.manifest``:
    ``active`` true or false, ``reason`` a string or ``None``, a string when an instrumentor the
    file names is not installed and ``None`` when traces were recorded. The manifest's item names
    the two, as keys of ``capture``, and ``environment``."""
    from poisson_prove.store import Store

    store = Store(swept.store("capture-runs"))
    on, off = (store.manifest(swept.run("capture-runs", run)).environment["capture"] for run in ("on", "off"))
    for record in (on, off):
        assert type(record["active"]) is bool, record
        assert record["reason"] is None or type(record["reason"]) is str, record
        assert (record["reason"] is None) is record["active"], record
    assert off["active"] is False and off["reason"], off
    named = TICK.findall(manifest_item(name))
    assert "environment" in named, named
    for key in ("active", "reason"):
        assert any(re.search(rf'capture\["{key}"\]$', tick) for tick in named), (key, named)


# ---------- the pair document ----------

#: The keys another tool reads from ``serve A B --json``, with their types, in the page's layout.
PAIR_KEYS: list[tuple[str, str]] = [
    ("`schema`", f"the string `{VIEWPAIR}`"),
    ("`headline`", "string"),
    ("`heatmap_svg`", "string"),
    ("`fence`", "string"),
    ("`summary`", "object"),
    ("`summary.partial`", "object or null"),
    ("`summary.partial.line`", "string"),
    ("`summary.complement`", "object or null"),
    ("`summary.complement.line`", "string or null"),
    ("`summary.pairing`", "object"),
    ("`summary.pairing.line`", "string or null"),
    ("`summary.pointer`", "string"),
    ("`summary.events`", "list"),
    ("`summary.events[].event`", "string"),
    ("`summary.events[].line`", "string"),
    ("`summary.events[].worse`", "list"),
    ("`summary.events[].worse[].line`", "string"),
    ("`summary.events[].worse[].where`", "string"),
    ("`summary.events[].worse[].config_hash`", "string"),
    ("`summary.events[].worse[].confidence`", "string or null"),
    ("`summary.events[].limit`", "object"),
    ("`summary.events[].limit.label`", "string or null"),
    ("`summary.events[].limit.line`", "string"),
    ("`summary.events[].limit.mde`", "string or null"),
    ("`summary.events[].limit.where`", "string or null"),
    ("`panels`", "list"),
    ("`panels[].event`", "string"),
    ("`panels[].caption`", "string"),
    ("`panels[].honesty`", "string"),
    ("`panels[].worst_header`", "list of strings"),
    ("`panels[].worst_rows`", "list of lists of strings"),
    ("`panels[].n_present`", "whole number"),
    ("`panels[].n_worse`", "whole number or null"),
    ("`panels[].n_safer`", "whole number or null"),
    ("`panels[].n_higher`", "whole number"),
    ("`panels[].n_lower`", "whole number"),
    ("`panels[].cells`", "list"),
    ("`panels[].cells[].coords`", "string"),
    ("`panels[].cells[].verdict`", "one of " + ", ".join(f"`{word}`" for word in WORDS["cell"])),
    ("`panels[].cells[].config_hash`", "string"),
    ("`panels[].cells[].n_a`, `.n_b`", "whole number"),
    ("`panels[].cells[].events_a`, `.events_b`", "whole number"),
    ("`panels[].cells[].rate_a`, `.rate_b`", "number"),
    ("`panels[].cells[].delta`", "number"),
    ("`panels[].cells[].text`", "object"),
    ("`panels[].cells[].text.rate_a`, `.text.rate_b`, `.text.delta`", "string"),
    ("`diff`", "object"),
    ("`diff.n_tests`", "whole number"),
    ("`diff.method`", "string"),
    ("`diff.q`", "number"),
    ("`diff.seed_identity_match`", "true or false"),
    ("`pair`", "object"),
    ("`pair.<side>`", "object"),
    ("`pair.<side>.backend`", "string"),
    ("`pair.<side>.environment`", "object"),
    ("`pair.<side>.run_id`", "string"),
    ("`pair.<side>.tally`", "object"),
    ("`pair.<side>.tally.rows`, `.no_outcome`", "whole number"),
    ("`pair.<side>.environment.sweep`", "object"),
    ("`pair.<side>.environment.sweep.configs`", "list of objects"),
    ("`pair.<side>.environment.sweep.replicates`", "whole number"),
    ("`tree`", "object"),
    ("`tree.bound`", "object"),
    ("`tree.bound.bound`, `.q`, `.delta_star`", "number"),
    ("`tree.bound.depth`, `.depth_configured`", "whole number"),
    ("`tree.bound.text`", "object"),
    ("`tree.bound.text.bound`, `.text.q`, `.text.delta_star`", "string"),
    ("`tree.root`", "object"),
    ("`tree.root.headline`", "string"),
    ("`intervals`", "object"),
    ("`intervals.lines`", "list of strings"),
    ("`view`", "object"),
    ("`view.sign_convention`", "string"),
    ("`view.x_axis`", "string"),
    ("`view.y_axis`", "string or null"),
]

Path_ = tuple[str, ...]
SIDES = ("a", "b")
_MISSING: Any = object()


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


_HOLDS: dict[str, Callable[[Any], bool]] = {
    "true or false": lambda v: isinstance(v, bool),
    "whole number": _whole,
    "number": lambda v: isinstance(v, int | float) and not isinstance(v, bool),
    "list of lists of strings": lambda v: isinstance(v, list) and all(isinstance(r, list) and all(isinstance(i, str) for i in r) for r in v),
    "list of strings": lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v),
    "list of objects": lambda v: isinstance(v, list) and all(isinstance(i, dict) for i in v),
    "list": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "string": lambda v: isinstance(v, str),
}


@dataclass(frozen=True)
class Type:
    """A type cell of the pair document's table, read."""

    name: str
    words: frozenset[str] = frozenset()
    null: bool = False

    def holds(self, value: object) -> bool:
        if value is None:
            return self.null
        if self.name == "word":
            return isinstance(value, str) and value in self.words
        return _HOLDS[self.name](value)


def read_pair_type(cell: str) -> Type | None:
    head = re.split(r"[:;]", cell, maxsplit=1)[0].strip()
    null = re.search(r"\bor null\b", head) is not None
    if head.startswith(("one of", "the string")):
        words = frozenset(TICK.findall(head))
        return Type("word", words, null) if words else None
    return next((Type(name, null=null) for name in _HOLDS if head.startswith(name)), None)


def read_pair_keys(cell: str) -> list[Path_]:
    paths: list[Path_] = []
    for name in TICK.findall(cell):
        parts: list[str] = []
        for word in name.lstrip(".").split("."):
            parts.append("*" if word.startswith("<") else word.removesuffix("[]"))
            if word.endswith("[]"):
                parts.append("[]")
        if name.startswith("."):
            if not paths or len(parts) >= len(paths[-1]):
                return []
            parts = [*paths[-1][: -len(parts)], *parts]
        paths.append(tuple(parts))
    return paths


def read_pair_rows(lines: list[tuple[str, str]], where: str) -> dict[Path_, Type]:
    rows: dict[Path_, Type] = {}
    unreadable = []
    for key, kind in lines:
        read, paths = read_pair_type(kind), read_pair_keys(key)
        if read is None or not paths:
            unreadable.append(f"{where}: {key} | {kind}")
        for path in paths:
            assert path not in rows, f"{where}: {written(path)} is there twice"
            rows[path] = read  # type: ignore[assignment]
    assert not unreadable, unreadable
    return rows


def written(path: Path_) -> str:
    return ".".join("<side>" if part == "*" else part for part in path).replace(".[]", "[]")


def pair_section() -> str:
    return section(section(page(), "named keys"), f"`{VIEWPAIR}`", level=3)


def page_pair_rows() -> dict[Path_, Type]:
    found = [t for t in tables(pair_section()) if [cell.lower() for cell in t[0][:2]] == ["key", "type"]]
    assert found, f"no table headed Key | Type under the heading for {VIEWPAIR}"
    return read_pair_rows([(line[0], line[1]) for line in found[0][1:]], f"docs/stability.md, {VIEWPAIR}")


def mirror_pair_rows() -> dict[Path_, Type]:
    return read_pair_rows(PAIR_KEYS, "PAIR_KEYS")


def values_at(document: Any, path: Path_) -> list[Any]:
    """Every value ``document`` holds at ``path``. Nothing under a null; ``_MISSING`` where a key
    is not there or what should hold it is not an object or a list."""
    found = [document]
    for part in path:
        after: list[Any] = []
        for item in found:
            if item is None:
                continue
            if item is _MISSING:
                after.append(_MISSING)
            elif part == "[]":
                after += item if isinstance(item, list) else [_MISSING]
            elif not isinstance(item, dict):
                after.append(_MISSING)
            elif part == "*":
                after += [item.get(side, _MISSING) for side in SIDES]
            else:
                after.append(item.get(part, _MISSING))
        found = after
    return found


def pair_problems(document: Any, rows: dict[Path_, Type]) -> list[str]:
    out = []
    for path, kind in rows.items():
        for value in values_at(document, path):
            if value is _MISSING:
                out.append(f"{written(path)} is not there")
            elif not kind.holds(value):
                out.append(f"{written(path)} is {str(value)[:60]!r}, which is not {kind}")
    return sorted(set(out))


def test_sr45_the_page_names_every_key_of_the_pair_document_another_tool_reads_with_its_type() -> None:
    """Under its own heading the page says which command prints the document, and its table has
    every key of ``PAIR_KEYS`` with that type."""
    on_page, wanted = page_pair_rows(), mirror_pair_rows()
    missing = [written(path) for path in wanted if path not in on_page]
    assert not missing, missing
    moved = {written(path): (on_page[path], kind) for path, kind in wanted.items() if on_page[path] != kind}
    assert not moved, moved
    printed_by = [tick for tick in TICK.findall(pair_section()) if tick.startswith("poisson-prove serve") and tick.endswith("--json")]
    assert printed_by, "the section does not name the command that prints the document"


@pytest.mark.parametrize("name", list(COMPARISONS))
def test_sr45_serve_json_prints_every_key_the_page_names_with_its_type(name: str, swept: Swept) -> None:
    """Each comparison's document has the schema's id and every key of ``PAIR_KEYS`` with its
    type, and then every key of the page's table with the type the page gives it."""
    document = swept.served(name)
    assert document["schema"] == VIEWPAIR
    found = pair_problems(document, mirror_pair_rows())
    assert not found, found
    found = pair_problems(document, page_pair_rows())
    assert not found, found


def _seen(swept: Swept, path: Path_) -> dict[str, set[bool]]:
    """For each comparison, whether the values at ``path`` were null (``True``) or not."""
    return {name: {value is None for value in values_at(swept.served(name), path)} for name in COMPARISONS}


def test_sr45_each_key_that_may_be_null_is_printed_null_and_filled(swept: Swept) -> None:
    """The comparisons are what they are built to be, and between them every key whose type allows
    null is printed both as null and with a value, and the list of worse conditions both empty and
    filled. The keys the page's table lets be null, of those ``PAIR_KEYS`` names, are these."""
    filled, empty = swept.served("filled")["summary"], swept.served("empty")["summary"]
    assert filled["partial"] is not None and filled["complement"] is not None and all(e["worse"] for e in filled["events"])
    assert empty["partial"] is None and empty["complement"] is None and [e["worse"] for e in empty["events"]] == [[]]
    assert {(p["n_worse"], p["n_safer"]) for p in swept.served("no-kind")["panels"]} == {(None, None)}
    assert [(e["limit"]["mde"], e["limit"]["where"]) for e in swept.served("all-moved")["summary"]["events"]] == [(None, None)]
    assert {cell["verdict"] for p in swept.served("all-moved")["panels"] for cell in p["cells"]} == {"worse"}
    wanted = mirror_pair_rows()
    nullable = [path for path, kind in wanted.items() if kind.null]
    one_way = {written(path): seen for path in nullable if set().union(*(seen := _seen(swept, path)).values()) != {True, False}}
    assert not one_way, one_way
    on_page = page_pair_rows()
    assert sorted(written(path) for path in wanted if path in on_page and on_page[path].null) == sorted(map(written, nullable))


# ---------- the exit codes ----------

#: How a sweep stopped short, the verdict its document carries and the code it exits with.
STOPS = {
    (None, "done", 0),
    (None, "stopped", 3),
    ("max_rollouts", "stopped", 3),
    ("first_batch_errored", "stopped", 3),
    ("stop_cost", "stopped", 3),
    ("error", "failed", 3),
    ("interrupt", "stopped", 130),
}
SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP")


def exit_codes() -> str:
    return section(page(), "exit codes")


def test_sr46_the_sweeps_130_names_the_signals_a_kill_and_a_closed_terminal_send() -> None:
    (table,) = [t for t in tables(exit_codes()) if t[0][0].lower() == "command"]
    at = [TICK.findall(cell)[:1] for cell in table[0]].index(["130"])
    (row,) = [line for line in table[1:] if TICK.findall(line[0]) == ["sweep"]]
    assert "SIGTERM" in row[at] and "SIGHUP" in row[at], row[at]


def test_sr46_the_exit_codes_carry_the_table_of_how_a_sweep_stopped_with_each_verdict_and_code() -> None:
    """One table of the section is headed by ``stopped_by``: each of its rows gives the word (or
    null), the verdict and the exit code, they are the seven of ``STOPS``, and the table has no
    column about resuming."""
    found = [t for t in tables(exit_codes()) if TICK.findall(t[0][0]) == ["stopped_by"]]
    assert len(found) == 1, f"{len(found)} tables of the exit codes are headed by `stopped_by`"
    head = [cell.lower() for cell in found[0][0]]
    assert not [cell for cell in head if "resume" in cell], head
    (verdict,) = [at for at, cell in enumerate(head) if "verdict" in cell]
    (code,) = [at for at, cell in enumerate(head) if "exit" in cell]
    rows = set()
    for line in found[0][1:]:
        words = TICK.findall(line[0])
        assert len(words) == 1 or (not words and "null" in line[0].lower()), line[0]
        (said,) = TICK.findall(line[verdict])
        rows.add((words[0] if words else None, said, int(re.search(r"\d+", line[code]).group())))  # type: ignore[union-attr]
    assert rows == STOPS, sorted(rows ^ STOPS, key=str)
    assert {word for word, _, _ in rows if word} == set(page_rows(SWEEP)[("stopped_by",)][0].words)


def test_sr46_one_paragraph_says_what_a_stop_signal_keeps_and_what_a_kill_9_loses() -> None:
    """One paragraph of the section names the three signals, the ``interrupted`` line of
    ``events.jsonl``, 130, ``sweep --resume``, SIGKILL with the 63 conversations it can lose, and
    ``--episode-timeout`` with what each conversation then runs in, one of its own."""
    facts = (*SIGNALS, "interrupted", "events.jsonl", "130", "sweep --resume", "SIGKILL", "63", "--episode-timeout", "session")
    paragraphs = [plain(block) for block in blocks(exit_codes()) if not block.lstrip().startswith("|")]
    short = min(([fact for fact in facts if fact not in p] for p in paragraphs), key=len)
    assert not short, short


# ---------- the sweep's key table ----------

STOPPED_BY = ("max_rollouts", "first_batch_errored", "stop_cost", "error", "interrupt")
REASONS = ("underpowered", "store", "spec", "option", "run", "target", "setup", "cost")
RUN_KEYS = {
    "run_id": ("plan", "done"), "run_name": ("plan", "done"), "status": ("done",), "rows": ("done",),
    "with_outcome": ("done",), "no_outcome": ("done",), "timed_out": ("done",), "wall_time_s": ("done",),
    "outcomes": ("done",),
}
PLAN_KEYS = ("plan", "cost", "design_mde", "run_salt", "target_file")
GATE_KEYS = (
    "reading", "mde", "accepted", "replicates", "replicates_needed", "offered", "most_conditions", "earlier_run",
    "earlier_run_name", "earlier_replicates",
)
_WHEN = re.compile(r"when `verdict` is (?:`[^`]+`(?:, or |, | or )?)+")


def sweep_row(key: str) -> tuple[Kind, When, str, str]:
    """A top-level key's row of the sweep's table: its type and presence as read, and the two
    cells as written."""
    for line in key_table(SWEEP)[1:]:
        if (key,) in read_keys(line[0]):
            kind, when = page_rows(SWEEP)[(key,)]
            return kind, when, line[1], line[2]
    raise AssertionError(f"the sweep's table has no row for {key}")


def after_the_verdicts(present: str) -> str:
    return _WHEN.sub("", present, count=1)


def test_sr47_stopped_by_is_a_list_of_five_words_or_null_and_signal_names_the_signal() -> None:
    kind, when, type_cell, present = sweep_row("stopped_by")
    assert (kind.name, set(kind.words), kind.null) == ("word", set(STOPPED_BY), True), type_cell
    assert "/1" in TICK.findall(type_cell), type_cell
    assert when == When("verdict", ("done",)) and "failed" in present, present
    kind, when, type_cell, present = sweep_row("signal")
    assert (kind.name, set(kind.words), kind.null) == ("word", set(SIGNALS), False), type_cell
    assert when.name == "only" and {"stopped_by", "interrupt"} <= set(TICK.findall(present)), present


@pytest.mark.parametrize("key", list(RUN_KEYS))
def test_sr47_a_runs_keys_are_in_a_sweep_stopped_or_failed_after_its_run_was_written(key: str) -> None:
    _, when, _, present = sweep_row(key)
    assert when == When("verdict", RUN_KEYS[key]), present
    tail = after_the_verdicts(present)
    assert "failed" in tail and "run" in tail and "plan" not in tail, present


@pytest.mark.parametrize("key", [*PLAN_KEYS, "design_paired"])
def test_sr47_a_plans_keys_are_in_a_refusal_only_after_the_plan_was_built_and_in_a_failed_sweep(key: str) -> None:
    """The plan's keys are in every plan and every finished sweep; in a refusal they are named
    with the gate's (``reason`` ``underpowered``), not for every ``refused``; and a sweep that
    failed after its plan was made carries them as a stopped one does."""
    _, when, _, present = sweep_row(key)
    if key == "design_paired":
        assert when.name == "only", present
        assert "`refused`" not in present, present
    else:
        assert when == When("verdict", ("plan", "done")), present
        assert "plan" in after_the_verdicts(present), present
    assert {"reason", "underpowered"} <= set(TICK.findall(present)), present
    assert "failed" in present, present


def test_sr47_reason_is_one_of_eight_words_and_the_gates_keys_are_only_in_its_own_refusal() -> None:
    kind, when, type_cell, present = sweep_row("reason")
    assert (kind.name, set(kind.words), kind.null) == ("word", set(REASONS), False), type_cell
    assert "/1" in TICK.findall(type_cell), type_cell
    assert when == When("verdict", ("refused",)), present
    for key in GATE_KEYS:
        _, when, _, present = sweep_row(key)
        assert when.name == "only" and {"reason", "underpowered"} <= set(TICK.findall(present)), (key, present)


def test_sr47_call_is_in_a_failed_trial_and_not_in_every_failed_sweep() -> None:
    _, when, _, present = sweep_row("call")
    assert when == When("verdict", ("failed",)) and "--try" in TICK.findall(present), present


# ---------- the command's page, and the terminal app's ----------


def code_item(name: str, code: str) -> str:
    """The item of ``docs/commands/<name>``'s exit codes that opens with ``code``."""
    body = section((DOCS / "commands" / name).read_text(encoding="utf-8"), "Exit codes")
    found = [item for item in blocks(body) if TICK.findall(item)[:1] == [code] and item.lstrip().startswith("- `")]
    assert len(found) == 1, f"{len(found)} exit-code items of docs/commands/{name} open with `{code}`"
    return found[0]


def test_sr48_the_sweep_pages_130_is_for_the_three_signals_wherever_the_sweep_runs() -> None:
    """The item names SIGINT, SIGTERM and SIGHUP, and where it names SIGTERM beside a cloud sweep
    it names Modal there too: the signal is not a cloud sweep's alone."""
    item = code_item("sweep.md", "130")
    assert all(word in plain(item) for word in SIGNALS), plain(item)
    alone = [s for s in sentences(item) if "SIGTERM" in s and "cloud" in s.lower() and "modal" not in s.lower()]
    assert not alone, alone


def test_sr48_the_sweep_pages_3_says_a_document_is_printed_and_how_to_tell_its_cases() -> None:
    named = words_in_backticks(code_item("sweep.md", "3"))
    assert {"--json", "stopped", "failed", "stopped_by"} <= named, sorted(named)


def test_sr48_the_sweep_pages_1_says_a_refused_dry_run_prints_its_reason() -> None:
    named = words_in_backticks(code_item("sweep.md", "1"))
    assert {"--json", "--dry-run", "refused", "reason"} <= named, sorted(named)


def test_sr63_the_terminal_apps_page_says_a_kill_stops_a_sweep_here_or_on_modal_as_ctrl_c_does() -> None:
    """Where the page names SIGTERM and SIGHUP beside Modal it says the sweep stops when the
    conversation in flight ends, and nowhere beside those signals that they end the app."""
    text = (DOCS / "terminal-app.md").read_text(encoding="utf-8")
    about = [plain(block) for block in blocks(text) if "SIGTERM" in block and "SIGHUP" in block]
    assert about, "docs/terminal-app.md names no SIGTERM and SIGHUP"
    assert not [p for p in about if "end the app" in p], about
    assert [p for p in about if "Modal" in p and "conversation" in p], about


# ---------- what the page still does not list ----------


def test_sr49_the_page_lists_no_events_of_inspect_no_address_of_the_page_and_no_more_of_chaos() -> None:
    """``inspect/1`` has no table of its own and stays among what the promise does not cover, and
    the tables of "One conversation" name no ``events`` key; ``serve`` lists no option beside the
    six, and the page writes no loopback address; the one promised name and the one promised call
    under ``poisson_prove.chaos`` are ``position``."""
    text = page()
    headings = [line for line in text.splitlines() if line.startswith("#")]
    assert not [line for line in headings if "inspect/1" in line], headings
    assert "inspect/1" in TICK.findall(section(text, "not cover"))
    keys = [tick for t in tables(section(text, "one conversation")) for line in t[1:] for tick in TICK.findall(line[0])]
    assert not [key for key in keys if key.split(".")[0].removesuffix("[]") == "events"], keys
    assert page_options().get("serve", set()) <= SERVE_OPTIONS, sorted(page_options()["serve"])
    assert not [tick for tick in TICK.findall(text) if "127.0.0.1" in tick or "localhost" in tick]
    chaos = {tick.split("(")[0] for tick in TICK.findall(text) if tick.startswith("poisson_prove.chaos")}
    assert chaos == {"poisson_prove.chaos.position"}, sorted(chaos)
    assert [name for name in promised() if ".chaos." in name] == ["poisson_prove.chaos.position"]
    assert [name for name in calls() if ".chaos." in name] == ["poisson_prove.chaos.position"]
