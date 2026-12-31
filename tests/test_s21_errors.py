"""S21 frozen tests: error visibility downstream.

Invariants E1-E27 except E22 map one test function each (several map more). ``RunTally``,
``Store.tally``, ``COVERAGE_COLUMNS``, ``Cell.hole_cause`` and ``proofload.viewpair/3`` are
reached through module attributes inside the tests, so collection never touches them.

What is asserted where:

- **The public surface first.** ``RunTally`` values, coverage frames, ``Cell`` fields, the
  structure, the page, and the CLI's exit code and streams. One clause reaches a private name
  because the name itself is what is pinned and nothing rendered carries it: E3 (the store's
  infra marker against the Modal backend's own ``infra: `` prefix, so they cannot drift).
- **The lattice pair is the zero case** (E4, E14, E15, E21, E23, E24): the generated pair
  (``tests/lattice.py``) has no errored rows, no holes, both tallies ``(2304, 2304, 0, 0, 0, 0)``.
  E14 checks the facts of
  ``report lattice-a lattice-b --event tripped --x gain --y load``, not file digests.
- **The synthetic pair** (E6-E13, E17, E20, E24-E26) is built in ``tmp_path`` the way
  ``test_m13_viewer.py``'s ``write_run`` builds one, restated here. Over a categorical
  ``task`` and a numeric ``level`` it holds every hole cause, plus a ``variant`` key
  that is constant on every comparable cell so that two non-comparable cells can share a grid
  coordinate, a ``ghost`` task no comparable cell carries (an off-grid hole without a
  ``--fix``, given errored rows so that E26 counts it), a bool and a list in every config (``config_text``'s scalar and non-scalar
  cases), and errors cycling through ``timeout`` / ``infra: RuntimeError('x')`` / ``boom`` so
  all four tally buckets are non-zero in both arms.

Literals left to the frozen tests, pinned here rather than buried in a test:

- ``HOLES_HEADING``: the section's ``<h2>`` text is ``Holes``.
- ``ZERO_HOLES_TEXT``: the zero-holes paragraph reads ``0 holes``.
- ``HOLE_OPTION_LABEL``: a hole's ``<option>`` is labelled by ``coords``, else ``config_hash``.
- ``DRILL_LABELS``: the drill-down rows are ``rows (a/b)`` and ``no outcome (a/b)`` and follow
  ``n (a/b)``; the script's ``order`` list, which carries keys and not labels, carries the four
  cell keys ``rows_a, rows_b, no_outcome_a, no_outcome_b`` right after ``n_a, n_b``.
- ``coverage_block``: ``MultiDiffResult.to_markdown()`` is UNCHANGED (A20 in the M6 frozen tests
  requires a diff with errored rows to render identically to one without); the ``diff``
  verb's text output appends the block instead, after the markdown and after the
  ``--methods all`` table, as that table is appended: the exact ``coverage:``
  line, a ``## coverage`` heading and the table over ``COVERAGE_COLUMNS`` in the verb's own table-cell
  style, a comparable row's cause printed ``None``.
- ``NONE_TEXT``: the Holes table prints ``none`` for a null coords or hash.
- R8's fixture-pair row literal is ``"0"``: the lattice pair has no errored rows.

Named non-observables, as in S20's tests: the page's JavaScript is not executed; the
picker's holes optgroup and the holes block are pinned as markup; what selecting a hole shows
is not asserted.
"""

from __future__ import annotations

import dataclasses
import hashlib
import inspect
import itertools
import json
import re
import shutil
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from html import escape as html_escape
from html import unescape as html_unescape
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import poisson_prove.cli as cli
import poisson_prove.diff as diff_module
import poisson_prove.executor_modal as executor_modal
import poisson_prove.store as store_module
from poisson_prove._facts import lost_clauses
from poisson_prove.diff import DiffResult, MultiDiffResult, multi_diff
from poisson_prove.episode import Episode
from poisson_prove.executor import plan, run_local
from poisson_prove.report import MultiReport, ReportSpec, build_multi_report, build_report
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import EpisodeRecord, RunManifest, SchemaMismatch, Store, StoreError, config_hash
from poisson_prove.tree import TreeResult
from poisson_prove.tree import tree as grow_tree

import lattice

ROOT = Path(__file__).resolve().parents[1]
LATTICE_ROOT = lattice.root()
LATTICE_A, LATTICE_B = lattice.RUN_A, lattice.RUN_B
LATTICE_EVENTS = (lattice.EVENT, lattice.OTHER)
LATTICE_X, LATTICE_Y = lattice.Y, lattice.X
LATTICE_TITLE = "Lattice pair"
LATTICE_ROWS = 2_304
LATTICE_TALLY = (2_304, 2_304, 0, 0, 0, 0)
assert LATTICE_ROWS == lattice.ROWS

# E14 reads its facts off the lattice pair.
# PF3: the lattice's runs share a salt, so the default is the
# paired test; the E14 facts and the heatmap are the unpaired test's, named.
E14_ARGV = ("report", LATTICE_A, LATTICE_B, "--event", lattice.EVENT, "--x", lattice.X, "--y", lattice.Y, "--method", "fisher_bh")
# PF4.3, PF4.15, PF4.20: E14 checks facts, not digests, of report.md, heatmap.svg and receipt.html,
# which carry the share table, the detection-limit notes and the direction words.
# An event of unknown kind prints in direction words, so the
# library's own ``safer`` (the rate fell) and ``worse`` (it rose) read ``lower`` and ``higher``.
E14_DIRECTION = {"safer": "lower", "worse": "higher", "unchanged": "unchanged"}
# The library's cells hold the direction
# words themselves for an event of unknown kind, so they map to themselves.
E14_DIRECTION.update({"lower": "lower", "higher": "higher"})
#: The flat Fisher family's interval level and alpha* on the E14 argv, ``1 - q x R / M`` and
#: ``q x R / M`` with the reference's R = 22 over M = 72, as the alpha* line prints them (``:.4%``
#: and ``:g``) and as the interval-on-the-change line prints the level (three decimals at most).
E14_INTERVAL_LEVEL_TEXT, E14_ALPHA_STAR_TEXT, E14_ON_CHANGE_LEVEL_TEXT = "98.4722", "0.0152778", "98.472"

# The page's schema, and a retired one.
SCHEMA = "poisson-prove.viewpair/7"
RETIRED_SCHEMA = "proofload.viewpair/3"

TALLY_FIELDS = ("rows", "with_outcome", "no_outcome", "timed_out", "infra", "other")
TIMEOUT_MARK = "timeout"
INFRA_MARK = "infra: "
COVERAGE_COLUMNS = (
    "config_hash", "config", "rows_a", "rows_b", "no_outcome_a", "no_outcome_b", "comparable",
    "cause",
)
CAUSES = ("only_a", "only_b", "no_outcome_both", "no_outcome_a", "no_outcome_b")
GRID_CAUSES = ("unsampled", "multiple")
ALL_CAUSES = CAUSES + GRID_CAUSES
MULTI_FIELDS = (
    "events", "by_event", "method", "seed_identity_match", "unpaired_analysis", "q", "t_unit", "horizon", "n_tests",
    "n_not_comparable", "dropped_a", "dropped_b", "truncated", "trades", "inferred", "non_event",
)
#: The horizon count is
#: ``episodes_censored_at_horizon``, and a report built with manifests and the counts the CLI hands
#: the builders (this file's ``built()`` does) carries each run's recorded byte limit, its span count and its count
#: of spans stamped as cut after ``run_salt``.
PROVENANCE_KEYS = (
    "events", "inferred", "non_event", "n_tests", "method", "seed_identity_match", "unpaired_analysis", "q", "t_unit", "horizon",
    "n_not_comparable", "dropped_a", "dropped_b", "episodes_censored_at_horizon", "n_absent", "poisson_prove_version",
    "run_id_a", "run_id_b", "run_salt", "observation_cap_a", "observation_cap_b", "trace_spans_a", "trace_spans_b",
    "observation_cut_spans_a", "observation_cut_spans_b",
)

# ``summary`` eighth.
TOP_LEVEL_KEYS = (
    "schema", "pair", "diff", "holes", "view", "headline", "trade_line", "summary", "fence", "panels",
    "intervals", "tree", "unverified", "heatmap_svg",
)
ARM_KEYS = (
    "role", "run_id", "target_id", "backend", "status", "created_at", "run_salt", "t_unit",
    "poisson_prove_version", "schema_version", "retain_traces_for", "axis_types", "environment",
    "rows_stored", "tally",
)
CELL_KEYS = (
    "coords", "config_hash", "n_a", "n_b", "rows_a", "rows_b", "no_outcome_a", "no_outcome_b",
    "events_a", "events_b", "rate_a", "rate_b", "delta", "stat", "p", "q", "mde", "verdict",
    "config", "config_text", "text",
)
# PF4 (PF4.3, PF4.13 to PF4.15): every page cell also carries its direction, the direction and
# detection-limit notes, its matched pairs and both arms' shares.
PF4_CELL_KEYS = (
    "direction", "direction_note", "pairs", "n01", "n10", "mde_note", "share_a", "share_b", "share_a_differs",
    "share_b_differs",
) + (
    # PF4.34, PF4.27, PF4.32, PF4.41, PF4.42, PF4.47: each page cell also carries
    # Holm's adjusted p and whether the row counts, the limit keys, the competing outcomes and the
    # interval on the change; the names are the code's (E16 does not pin their order).
    # Amended 2026-12-08 (ruling of 2026-12-04 19:26; HS-1): three keys added after ``holm``, what the verdict reads.
    "q_holm", "holm", "q_holm_one_sided", "holm_one_sided", "holm_one_sided_direction",
    # Amended 2026-12-21: one key added after ``holm_one_sided_direction``, the caveat on the level a
    # log-rank row was counted at when its two runs differ much in size, null on every other row.
    "holm_one_sided_note",
    "mde_rise", "mde_fall", "mde_rise_note", "mde_fall_note", "mde_test",
    "mde_basis", "mde_level", "mde_family", "mde_power", "mde_anchor", "mde_hr", "p_min",
    "flaggable", "mde_moves_with", "mde_rise_verdict", "mde_fall_verdict", "competing_shift",
    "ci_lo", "ci_hi", "ci_level", "ci_method",
)
# ``where`` after ``coords``; ``coords`` keeps its meaning.
HOLE_KEYS = (
    "coords", "where", "config_hash", "cause", "rows_a", "rows_b", "no_outcome_a", "no_outcome_b",
    "config", "config_text",
)
COVERAGE_CELL_KEYS = ("rows_a", "rows_b", "no_outcome_a", "no_outcome_b")
FLOAT_KINDS = {
    "rate_a": "pp1", "rate_b": "pp1", "delta": "pp1", "stat": "sig3", "p": "sig3", "q": "sig3",
    "mde": "pp0",
}
FORBIDDEN_KEYS = {"episode", "seed", "replicate_index", "trace", "meta"}
#: E16's one carve-out, by path: the permutation seed M14's
#: ``RootResult.to_json()`` names ``seed``, carried verbatim under ``tree``.
SEED_CARVE_OUT = "tree.root.seed"
UNVERIFIED: tuple[tuple[str, str, str | None], ...] = (
    (
        "outcome_labels",
        "with_outcome and no_outcome count rows by whether the executor stored an outcome. A "
        "row whose outcome is a label such as crashed is a row with an outcome: nothing on "
        "this page reads what an outcome means, and a run every one of whose episodes ended "
        "in the same label shows no_outcome 0.",
        "B.1",
    ),
    (
        "status_basis",
        "status is what the writing process recorded when it finished. This page does not "
        "re-derive it from the sweep's expected cell count, and for a run imported from "
        "elsewhere it could not.",
        None,
    ),
    (
        "created_at_meaning",
        "created_at is when the run's manifest was opened in this store. For a run imported "
        "from elsewhere that is the import time, not when the experiment ran.",
        None,
    ),
    (
        "seed_identity_basis",
        "seed_identity_match is true when both manifests carry the same run_salt and every row "
        "this comparison matched stores the same seed in both arms at the same (config_hash, "
        "replicate_index). It compares the seeds that were stored, not what the target did with "
        "them. It is false when either run was imported from another tool: an imported run holds "
        "no seeds.",
        None,
    ),
)
DELETED_UNVERIFIED: tuple[tuple[str, str], ...] = (
    (
        "errored_rows_per_cell",
        "n_a and n_b count rows with a non-null outcome. A cell that ran 32 replicates and "
        "errored 20 is indistinguishable here from one that ran 12. The MDE reflects the "
        "smaller n; nothing on this page says why it is small.",
    ),
    (
        "hole_cause",
        "A hole is a cell with no comparable data. Whether it was never sampled, was sampled "
        "and wholly errored, or exists in one run only is not recoverable from this diff.",
    ),
    (
        "run_error_totals",
        "rows_stored is every row in the store, errored rows included. How many errored is "
        "counted at run time and not persisted, so this page cannot separate them.",
    ),
)

IDENTITY_HEADER = ["field", "A (baseline)", "B (candidate)"]
IDENTITY_ROWS = ("with_outcome", "no_outcome", "timed_out", "infra", "other")
DRILL_LABELS = ("n (a/b)", "rows (a/b)", "no outcome (a/b)")
ORDER_KEYS_AFTER_N = ("rows_a", "rows_b", "no_outcome_a", "no_outcome_b")
HOLES_HEADING = "Holes"
# The header says ``where`` and the column prints the hole's ``where``.
HOLES_HEADER = ["where", "cause", "config_hash", "rows (a/b)", "no outcome (a/b)"]
ZERO_HOLES_TEXT = "0 holes"
HOLES_OPTGROUP = "holes"
HOLES_ID = "prove-holes"
INDEX_ID = "prove-cells"
HOLE_MESSAGE = "No comparable data for this cell."
NONE_TEXT = "none"
# PF2: runs prints these nine columns, newest first.
RUNS_HEADER = ("#", "name", "id", "status", "backend", "target", "rows", "rows without an outcome", "created")

POISON = "not json"
TMP_PART = "part-99999.parquet.tmp"

# The E1 store: k_ok outcome rows, k_t timeouts, k_i infra, k_o other.
K_OK, K_T, K_I, K_O = 5, 3, 2, 4
COUNTED, EMPTY, SCHEMA_TWO = "counted", "empty", "schema-two"
ERRORS = ("timeout", "infra: RuntimeError('x')", "boom")

# The synthetic pair. (task, level, variant) -> (rows with an outcome, errored rows).
SYN_A, SYN_B = "syn-a", "syn-b"
SYN_SALT = "s21-test"
SYN_EVENTS = ("fail", "ok")
SYN_X, SYN_Y = "task", "level"
HORIZON = 10.0
N = 8
P, Q = "p", "q"
A_CELLS: dict[tuple[str, float, str], tuple[int, int]] = {
    ("base", 1.0, P): (N, 0), ("base", 2.0, P): (N, 0),
    ("only-a", 1.0, P): (N, 0), ("only-a", 2.0, P): (N, 0),
    ("only-b", 1.0, P): (N, 0),
    ("err-a", 1.0, P): (N, 0), ("err-a", 2.0, P): (0, N),
    ("err-b", 1.0, P): (N, 0), ("err-b", 2.0, P): (N, 0),
    ("err-both", 1.0, P): (N, 0), ("err-both", 2.0, P): (0, N),
    ("err-a-only", 1.0, P): (N, 0), ("err-a-only", 2.0, P): (0, N),
    ("err-b-only", 1.0, P): (N, 0),
    ("mixed", 1.0, P): (6, 2), ("mixed", 2.0, P): (7, 1),
    ("unsampled", 1.0, P): (N, 0),
    ("multi", 1.0, P): (N, 0), ("multi", 2.0, P): (N, 0),
    ("ghost", 1.0, P): (6, 2),
}
B_CELLS: dict[tuple[str, float, str], tuple[int, int]] = {
    ("base", 1.0, P): (N, 0), ("base", 2.0, P): (N, 0),
    ("only-a", 1.0, P): (N, 0),
    ("only-b", 1.0, P): (N, 0), ("only-b", 2.0, P): (N, 0),
    ("err-a", 1.0, P): (N, 0), ("err-a", 2.0, P): (N, 0),
    ("err-b", 1.0, P): (N, 0), ("err-b", 2.0, P): (0, N),
    ("err-both", 1.0, P): (N, 0), ("err-both", 2.0, P): (0, N),
    ("err-a-only", 1.0, P): (N, 0),
    ("err-b-only", 1.0, P): (N, 0), ("err-b-only", 2.0, P): (0, N),
    ("mixed", 1.0, P): (5, 3), ("mixed", 2.0, P): (6, 2),
    ("unsampled", 1.0, P): (N, 0),
    ("multi", 1.0, P): (N, 0), ("multi", 2.0, Q): (N, 0),
}
# The expected cause for every non-comparable coverage row of the pair, by (task, level, variant).
EXPECTED_CAUSES: dict[tuple[str, float, str], str] = {
    ("only-a", 2.0, P): "only_a",
    ("only-b", 2.0, P): "only_b",
    ("err-a", 2.0, P): "no_outcome_a",
    ("err-b", 2.0, P): "no_outcome_b",
    ("err-both", 2.0, P): "no_outcome_both",
    ("err-a-only", 2.0, P): "only_a",
    ("err-b-only", 2.0, P): "only_b",
    ("multi", 2.0, P): "only_a",
    ("multi", 2.0, Q): "only_b",
    ("ghost", 1.0, P): "only_a",
}
# The grid holes of the pair's report by coordinates, with the expected (config_hash, cause).
EXPECTED_GRID_HOLES: dict[tuple[str, float], tuple[tuple[str, float, str] | None, str]] = {
    ("only-a", 2.0): (("only-a", 2.0, P), "only_a"),
    ("only-b", 2.0): (("only-b", 2.0, P), "only_b"),
    ("err-a", 2.0): (("err-a", 2.0, P), "no_outcome_a"),
    ("err-b", 2.0): (("err-b", 2.0, P), "no_outcome_b"),
    ("err-both", 2.0): (("err-both", 2.0, P), "no_outcome_both"),
    ("err-a-only", 2.0): (("err-a-only", 2.0, P), "only_a"),
    ("err-b-only", 2.0): (("err-b-only", 2.0, P), "only_b"),
    ("unsampled", 2.0): (None, "unsampled"),
    ("multi", 2.0): (None, "multiple"),
}
OFF_GRID = (("ghost", 1.0, P), ("multi", 2.0, P), ("multi", 2.0, Q))
COMPARABLE_WITH_ERRORS = ("mixed", 1.0, P)

FLOAT_TOKEN_RE = re.compile(r"(?<![\w.])-?\d+\.\d+(?:[eE][-+]?\d+)?|(?<![\w.])-?\d+[eE][-+]?\d+")
SVG_RE = re.compile(r"<svg\b.*?</svg>", re.S)
SCRIPT_RE = re.compile(r"<script\b.*?</script>", re.S)
STYLE_RE = re.compile(r"<style\b.*?</style>", re.S)
DETAILS_RE = re.compile(r"<details\b.*?</details>", re.S)
TAG_RE = re.compile(r"<[^>]+>")
ORDER_RE = re.compile(r"var order = \[(.*?)\];", re.S)
VOID_TAGS = {"br", "meta", "img", "hr", "input", "link", "col", "area", "base", "wbr"}


# ---------- harness ----------


def viewer() -> Any:
    import poisson_prove.viewer as module

    return module


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str

    @property
    def text(self) -> str:
        return self.out + self.err

    @property
    def lines(self) -> list[str]:
        return [line for line in self.out.splitlines() if line.strip()]


def run_cli(argv: Sequence[str]) -> Result:
    out, err = StringIO(), StringIO()
    code = cli.main(list(argv), stdout=out, stderr=err, stdin=StringIO())
    return Result(code, out.getvalue(), err.getvalue())


DIFF_VERDICT_WORDS = frozenset({
    "worse", "safer", "trade", "no significant change", "too small to tell", "mixed", "higher", "lower",
})
#: PF4.34, PF4.39, PF4.40, PF4.41, PF4.44, PF4.46, PF4.50: the verdict block's
#: detail lines, found by their label (``  <label>  ``).
NOTHING_MOVED_WORDS = frozenset({"no significant change", "too small to tell"})
DETAIL_LABELS = frozenset({
    "method", "threshold", "before", "after", "trade", "verdict rule", "flagged only", "limits",
    "intervals", "fragility", "peeking", "errors", "competing",
})


def run_names(root: Path) -> dict[str, str]:
    """PF2: every run has a name; ``runs --json`` maps each id to it."""
    r = run_cli(["--store", str(root), "runs", "--json"])
    assert r.code == 0, r.text
    return {entry["run_id"]: entry["run_name"] for entry in json.loads(r.out)["runs"]}


def after_verdict_block(out: str, name_a: str, name_b: str) -> str:
    """PF2: ``diff`` prints a verdict block first -- the verdict line, then
    ``  method``, ``  before <name A>``, ``  after <name B>`` (and any ``  trade`` lines) -- then one
    blank line, then the text as before. Check the block's shape and return what follows it."""
    block, sep, rest = out.partition("\n\n")
    assert sep, out
    lines = block.split("\n")
    word = lines[0].split("  ")[0]
    assert word in DIFF_VERDICT_WORDS, out
    # PF4.34, PF4.50: the block's detail lines are found by their label; the facts
    # asserted are the word, the method line first, the threshold line right after it exactly under the
    # two nothing-moved words, then the two runs by name.
    assert all(line.startswith("  ") for line in lines[1:]), out
    labels = [line.split("  ")[1] for line in lines[1:]]
    assert set(labels) <= DETAIL_LABELS, out
    assert labels[0] == "method", out
    threshold = word in NOTHING_MOVED_WORDS
    assert labels.count("threshold") == (1 if threshold else 0), out
    if threshold:
        assert labels[1] == "threshold", out
    at = 2 if threshold else 1
    assert labels[at : at + 2] == ["before", "after"], out
    assert lines[at + 1] == f"  before  {name_a}" and lines[at + 2] == f"  after  {name_b}", out
    return rest


def tripwire_serve(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def trip(*args: Any, **kwargs: Any) -> None:
        calls.append("serve_page")
        raise AssertionError("serve_page was called; something was about to bind")

    monkeypatch.setattr(viewer(), "serve_page", trip)
    monkeypatch.setattr(cli, "serve_page", trip, raising=False)
    return calls


def strict_loads(text: str) -> Any:
    def fail(token: str) -> Any:
        raise ValueError(f"non-JSON constant {token!r}")

    return json.loads(text, parse_constant=fail)


def walk_keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from walk_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_keys(v)


def walk_key_paths(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every dict key at every depth as ``(dotted path, key)``; a list index is not part of the path."""
    if isinstance(value, dict):
        for k, v in value.items():
            here = f"{path}.{k}" if path else str(k)
            yield here, str(k)
            yield from walk_key_paths(v, here)
    elif isinstance(value, list):
        for v in value:
            yield from walk_key_paths(v, path)


def walk_strings(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for v in value.values():
            yield from walk_strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_strings(v)
    elif isinstance(value, str):
        yield value


def excised(page: str, *patterns: re.Pattern[str]) -> str:
    for pattern in patterns:
        page = pattern.sub("", page)
    return page


def visible_text(page: str) -> str:
    return html_unescape(TAG_RE.sub(" ", excised(page, SVG_RE, SCRIPT_RE, STYLE_RE, DETAILS_RE)))


def key_of(event: str, config_hash: str) -> str:
    return f"{event} {config_hash}"


def coord_literal(value: Any) -> str:
    """The text the page prints for a scalar config value of the synthetic pair, written out: a
    string as itself, a bool as Python spells it, and the two ``level`` values without a decimal."""
    if isinstance(value, bool):
        return {True: "True", False: "False"}[value]
    if isinstance(value, str):
        return value
    return {1.0: "1", 2.0: "2"}[value]


def is_scalar(value: Any) -> bool:
    return isinstance(value, (bool, int, float, str))


# ---------- a small DOM ----------


@dataclass
class Node:
    tag: str
    attrs: dict[str, str]
    parent: Node | None
    index: int
    children: list[Node] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(self.texts)

    def deep_text(self) -> str:
        return self.text + "".join(c.deep_text() for c in self.children)

    def ancestors(self) -> list[Node]:
        out, node = [], self.parent
        while node is not None:
            out.append(node)
            node = node.parent
        return out

    def inside(self, tag: str) -> bool:
        return any(a.tag == tag for a in self.ancestors())


class Dom(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#document", {}, None, -1)
        self.current = self.root
        self.nodes: list[Node] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: v or "" for k, v in attrs}, self.current, len(self.nodes))
        self.current.children.append(node)
        self.nodes.append(node)
        if tag not in VOID_TAGS:
            self.current = node

    def handle_endtag(self, tag: str) -> None:
        node: Node | None = self.current
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.current = node.parent

    def handle_data(self, data: str) -> None:
        self.current.texts.append(data)

    def find(self, tag: str, **attrs: str) -> list[Node]:
        return [
            n for n in self.nodes
            if n.tag == tag and all(n.attrs.get(k) == v for k, v in attrs.items())
        ]

    def script_json(self, block_id: str) -> str:
        scripts = self.find("script", id=block_id)
        assert len(scripts) == 1, (block_id, len(scripts))
        return scripts[0].text


def parse_html(text: str) -> Dom:
    dom = Dom()
    dom.feed(text)
    dom.close()
    return dom


def descendants(node: Node, tag: str) -> list[Node]:
    out = []
    for child in node.children:
        if child.tag == tag:
            out.append(child)
        out.extend(descendants(child, tag))
    return out


def table_header(table: Node) -> list[str]:
    return [th.deep_text() for th in descendants(table, "th")]


def table_rows(table: Node) -> list[list[str]]:
    rows = [[td.deep_text() for td in descendants(tr, "td")] for tr in descendants(table, "tr")]
    return [r for r in rows if r]


def table_with_header(dom: Dom, header: Sequence[str]) -> Node:
    tables = [t for t in dom.find("table") if table_header(t) == list(header)]
    assert len(tables) == 1, (list(header), len(tables))
    return tables[0]


def h2_named(dom: Dom, text: str) -> Node:
    found = [n for n in dom.find("h2") if n.deep_text() == text]
    assert len(found) == 1, (text, len(found))
    return found[0]


def nodes_between(dom: Dom, start: int, stop: int) -> list[Node]:
    return [n for n in dom.nodes if start < n.index < stop]


# ---------- store builders ----------


def syn_config(task: str, level: float, variant: str) -> dict[str, Any]:
    return {"task": task, "level": level, "variant": variant, "flag": True, "tags": ["t1"]}


def hash_of(key: tuple[str, float, str]) -> str:
    return config_hash(syn_config(*key))


def syn_manifest(run_id: str, note: str = "built by test_s21_errors") -> RunManifest:
    return RunManifest(
        run_id=run_id,
        target_id="synthetic@v0",
        t_unit="steps",
        run_salt=SYN_SALT,
        axis_types={"task": "categorical", "level": "continuous"},
        backend="synthetic",
        environment={"note": note},
    )


def seed_of(config: Mapping[str, Any], replicate_index: int) -> int:
    """A stored seed that is a function of ``(config, replicate_index)`` and never of the cell's
    position in its dict. A seed of ``1000 * index + k`` by
    dict position would break the pair: its two arms enumerate different cell sets (``only_a`` and
    ``only_b`` holes are the point of the pair), so the same ``(config_hash, replicate_index)``
    would carry a different seed in the two arms -- 16 of 99 matched rows disagreed, measured,
    and ``diff --methods all`` (E12) refused under ``mcnemar_bh``."""
    return 1000 * (int(config_hash(config)[:6], 16) % 100_000) + replicate_index


def write_run(
    store: Store,
    run_id: str,
    cells: dict[tuple[str, float, str], tuple[int, int]],
    *,
    fail_share: int,
) -> None:
    """A complete synthetic run: per cell ``n_ok`` rows with an outcome (``n_ok // fail_share``
    end in ``fail`` at t=3, the rest in ``ok`` at the horizon) then ``n_err`` errored rows whose
    errors cycle through ``ERRORS``. Replicate indices run 0.. over both kinds."""
    store.create_run(syn_manifest(run_id))
    records = []
    for (task, level, variant), (n_ok, n_err) in cells.items():
        config = syn_config(task, level, variant)
        fails = n_ok // fail_share
        for k in range(n_ok):
            episode = (
                Episode(outcome="fail", t=3.0, horizon=HORIZON)
                if k < fails
                else Episode(outcome="ok", t=HORIZON, horizon=HORIZON)
            )
            records.append(
                EpisodeRecord.from_episode(
                    episode, run_id=run_id, config=config, seed=seed_of(config, k),
                    replicate_index=k, wall_time=0.0,
                )
            )
        for j in range(n_err):
            records.append(
                EpisodeRecord.errored(
                    run_id=run_id, config=config, seed=seed_of(config, n_ok + j),
                    replicate_index=n_ok + j, error=ERRORS[j % len(ERRORS)], wall_time=0.0,
                )
            )
    store.append(run_id, records)
    store.mark_complete(run_id)


def errored_run(store: Store, run_id: str, errors: Sequence[str], outcomes: int) -> None:
    """One run of ``outcomes`` rows with an outcome and one errored row per entry of ``errors``,
    every row in its own cell."""
    store.create_run(syn_manifest(run_id))
    records = []
    for k in range(outcomes):
        records.append(
            EpisodeRecord.from_episode(
                Episode(outcome="ok", t=HORIZON, horizon=HORIZON), run_id=run_id,
                config={"cell": float(k)}, seed=k, replicate_index=0, wall_time=0.0,
            )
        )
    for k, error in enumerate(errors):
        records.append(
            EpisodeRecord.errored(
                run_id=run_id, config={"cell": float(outcomes + k)}, seed=outcomes + k,
                replicate_index=0, error=error, wall_time=0.0,
            )
        )
    store.append(run_id, records)
    store.mark_complete(run_id)


def poison_parts(run_dir: Path) -> int:
    """The R5 pattern restated and widened: every ``meta`` AND every ``config`` cell of every
    part becomes a string that is not JSON, each part keeping its own schema."""
    poisoned = 0
    for part in sorted((run_dir / "episodes").glob("part-*.parquet")):
        table = pq.read_table(part)
        for column in ("meta", "config"):
            index = table.schema.get_field_index(column)
            table = table.set_column(
                index, table.schema.field(index), pa.array([POISON] * table.num_rows, pa.string())
            )
        pq.write_table(table, part)
        poisoned += table.num_rows
    return poisoned


def write_foreign_row(root: Path, run_id: str) -> None:
    """A row with a null outcome AND a null error, which ``EpisodeRecord`` refuses, written into
    a new part directly with pyarrow under the existing part's own schema."""
    parts = sorted((root / run_id / "episodes").glob("part-*.parquet"))
    schema = pq.read_table(parts[0]).schema
    row = {
        "run_id": run_id, "config_hash": "f" * 16, "config": "{}", "seed": 0,
        "replicate_index": 1, "outcome": None, "t": None, "horizon": None, "confidence": None,
        "meta": "{}", "error": None, "wall_time": 0.0, "backend_meta": "{}",
    }
    pq.write_table(
        pa.Table.from_pylist([row], schema=schema), parts[0].parent / "part-00001.parquet"
    )


@dataclass(frozen=True)
class Built:
    root: Path
    store: Store
    a: str
    b: str
    spec: ReportSpec
    events: tuple[str, ...]
    multi: MultiDiffResult
    report: MultiReport
    tree: TreeResult
    structure: dict[str, Any]
    page: str


def counts_of(store: Store, run: str) -> tuple[int, int]:
    """``(spans, spans stamped as cut)`` over a run's stored envelopes: the count the CLI hands the builders.
    Added with truncation surfacing; restated here and never imported from another test module."""
    spans = [s for e in store.read(run, meta=False, trace="envelope")["trace"] if isinstance(e, dict) for s in e.get("spans", [])]
    return len(spans), sum(1 for s in spans if s.get("truncated") == "observation")


def built(root: Path, a: str, b: str, spec: ReportSpec, events: Sequence[str]) -> Built:
    """S29 (``proofload.viewpair/3``) makes M14's tree a required input to assembly, so the
    fixture grows it on the frames it already reads, at M14's defaults, and passes ``tree=``."""
    store = Store(root)
    ma, mb = store.manifest(a), store.manifest(b)
    fa, fb = store.read(a), store.read(b)
    multi = multi_diff(fa, fb, events=list(events), manifest_a=ma, manifest_b=mb)
    nested = grow_tree(fa, fb, multi, manifest_a=ma, manifest_b=mb)
    report = build_multi_report(multi, spec, manifests=(ma, mb), observations=(counts_of(store, a), counts_of(store, b)))
    structure = viewer().build_structure(
        report, multi, tree=nested, manifest_a=ma, manifest_b=mb,
        rows_a=store.count(a), rows_b=store.count(b),
        tally_a=store.tally(a), tally_b=store.tally(b), store_root=str(root),
    )
    return Built(root, store, a, b, spec, tuple(events), multi, report, nested, structure, viewer().render_html(structure))


def coverage_of(b: Built) -> pd.DataFrame:
    frame = b.multi.coverage
    assert frame is not None
    return frame


def coverage_row(b: Built, key: tuple[str, float, str]) -> dict[str, Any]:
    frame = coverage_of(b)
    hits = frame[frame["config_hash"] == hash_of(key)]
    assert len(hits) == 1, (key, len(hits))
    return dict(hits.iloc[0])


def grid_holes(b: Built, event: str | None = None) -> list[Any]:
    panel = b.report.panels[event if event is not None else b.report.events[0]]
    return [c for c in panel.cells if not c.present]


def grid_hashes(b: Built) -> set[str]:
    return {
        str(c.config_hash)
        for panel in b.report.panels.values()
        for c in panel.cells
        if c.config_hash is not None
    }


def off_grid_hashes(b: Built) -> list[str]:
    frame = coverage_of(b)
    on_grid = grid_hashes(b)
    return sorted(str(h) for h in frame.loc[~frame["comparable"], "config_hash"] if str(h) not in on_grid)


def valid_hashes(frame: pd.DataFrame) -> set[str]:
    return set(frame.loc[frame["outcome"].notna(), "config_hash"].astype(str))


def direct_counts(frame: pd.DataFrame, h: str) -> tuple[int, int]:
    mine = frame["config_hash"].astype(str) == h
    return int(mine.sum()), int((mine & frame["outcome"].isna()).sum())


def hand_built_multi(multi: MultiDiffResult) -> MultiDiffResult:
    """The M7 frozen tests' ``make_multi`` shape: every existing field by keyword, ``coverage`` never
    named."""
    return MultiDiffResult(**{name: getattr(multi, name) for name in MULTI_FIELDS})


def hand_built_diff(multi: MultiDiffResult, event: str) -> DiffResult:
    ev = multi.by_event[event]
    return DiffResult(
        cells=ev.cells, method=multi.method, seed_identity_match=multi.seed_identity_match,
        unpaired_analysis=multi.unpaired_analysis, q=multi.q, event=event,
        t_unit=multi.t_unit, horizon=multi.horizon, n_safer=ev.n_safer, n_worse=ev.n_worse,
        n_unchanged=ev.n_unchanged, n_not_comparable=multi.n_not_comparable, max_mde=ev.max_mde,
        dropped_a=multi.dropped_a, dropped_b=multi.dropped_b, truncated=multi.truncated,
        max_mde_unchanged=ev.max_mde_unchanged, max_mde_unchanged_cell=ev.max_mde_unchanged_cell,
    )


def coverage_line(frame: pd.DataFrame) -> str:
    holes = frame[~frame["comparable"]]
    counts = {c: int((holes["cause"] == c).sum()) for c in CAUSES}
    return (
        f"coverage: holes={len(holes)} (only_a={counts['only_a']}, only_b={counts['only_b']}, "
        f"no_outcome_a={counts['no_outcome_a']}, no_outcome_b={counts['no_outcome_b']}, "
        f"no_outcome_both={counts['no_outcome_both']}), "
        f"no_outcome a={int(frame['no_outcome_a'].sum())} b={int(frame['no_outcome_b'].sum())}"
    )


def md_cell(value: Any) -> str:
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return str(value)


def coverage_block(frame: pd.DataFrame) -> str:
    """What ``diff``'s text output appends after the markdown: the summary line, one blank
    line, ``## coverage``, one blank line, the table over ``COVERAGE_COLUMNS``."""
    header = "| " + " | ".join(COVERAGE_COLUMNS) + " |"
    rule = "|" + "|".join("---" for _ in COVERAGE_COLUMNS) + "|"
    rows = [
        "| " + " | ".join(md_cell(row[c]) for c in COVERAGE_COLUMNS) + " |"
        for row in frame.to_dict(orient="records")
    ]
    return "\n".join([coverage_line(frame), "", "## coverage", "", header, rule, *rows]) + "\n"


# The command line prints its text, report.md, receipt.html and the heatmap's labels under rule 10;
# the library renderers it calls do not. So what the command line printed or wrote is checked in
# two steps: the library's rendering gives the expected text, and the printed text
# carries the same numbers, verdicts and cells as that rendering, each number equal to the
# library's or to its percentage points read as a fraction, within the coarser of the two printed
# precisions, and every config hash cut to 12 hex characters (a 12-hex token is a hash, not a
# number).
RENDERED_NUMBER = re.compile(r"(?<![\w.])(?![0-9a-f]{12}\b)[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?(?:pp|%)?(?![\w]|\.\d)")


def rendered_value(token: str) -> tuple[float, float]:
    """A printed number and half a unit of its last printed digit."""
    text = token.replace(",", "").removesuffix("pp").removesuffix("%")
    m = re.fullmatch(r"[-+]?\d+(?:\.(\d+))?(?:[eE]([-+]?\d+))?", text)
    assert m, token
    return float(text), 0.5 * 10.0 ** (int(m.group(2) or 0) - len(m.group(1) or ""))


def same_number(library: str, written: str) -> bool:
    a, half_a = rendered_value(library)
    w, half_w = rendered_value(written)
    return abs(w - a) <= max(half_a, half_w) + 1e-12 or abs(w - a / 100) <= max(half_a / 100, half_w) + 1e-12


class RenderedUnits(HTMLParser):
    """The text nodes of an HTML or SVG file in order, each marked when it is a table cell, and
    every start tag with its attributes (the geometry)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.units: list[tuple[bool, str]] = []
        self.tags: list[tuple[str, list[tuple[str, str | None]]]] = []
        self.open: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, attrs))
        self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        while self.open and self.open.pop() != tag:
            pass

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.units.append((bool(self.open) and self.open[-1] == "td", data))


def rendered_units(text: str, name: str) -> tuple[list[tuple[bool, str]], list[Any]]:
    if not name.endswith(".md"):
        parser = RenderedUnits()
        parser.feed(text)
        return parser.units, parser.tags
    lines = text.splitlines()
    units: list[tuple[bool, str]] = []
    for i, line in enumerate(lines):
        header = i + 1 < len(lines) and lines[i + 1].startswith("|---")
        if line.startswith("|") and not header and not line.startswith("|---"):
            units += [(True, cell) for cell in line.strip("|").split(" | ")]
        else:
            units.append((False, line))
    return units, []


def rendered_problems(library: str, written: str, name: str) -> list[Any]:
    """Where ``written`` does not carry ``library``'s facts: the same tags and attributes, the same
    lines or text nodes, the same numbers in each, and the same words in each table cell that
    holds no number (the verdicts, events and labels)."""
    lib_units, lib_tags = rendered_units(library, name)
    out_units, out_tags = rendered_units(written, name)
    problems: list[Any] = [] if lib_tags == out_tags else ["the tags or their attributes differ"]
    if len(lib_units) != len(out_units):
        return [*problems, f"{len(lib_units)} lines or text nodes, not {len(out_units)}"]
    for (cell, a), (_, w) in zip(lib_units, out_units, strict=True):
        na, nw = RENDERED_NUMBER.findall(a), RENDERED_NUMBER.findall(w)
        numbers_agree = len(na) == len(nw) and all(same_number(x, y) for x, y in zip(na, nw, strict=True))
        if not numbers_agree or (cell and not na and a.strip() != w.strip()):
            problems.append((a, w))
    return problems


def shortened(text: str) -> str:
    """``text`` with every 16-hex config hash cut to its first 12 characters, as the command line
    prints a hash in text (rule 10)."""
    return re.sub(r"\b([0-9a-f]{12})[0-9a-f]{4}\b", r"\1", text)


def diff_argv(root: Path, *extra: str) -> list[str]:
    argv = ["--store", str(root), "diff", SYN_A, SYN_B]
    for e in SYN_EVENTS:
        argv += ["--event", e]
    return argv + list(extra)


def selected_cell(b: Built) -> dict[str, Any]:
    dom = parse_html(b.page)
    chosen = [o.attrs["value"] for o in dom.find("option") if "selected" in o.attrs]
    assert len(chosen) == 1, chosen
    cells = {
        key_of(p["event"], c["config_hash"]): c for p in b.structure["panels"] for c in p["cells"]
    }
    return cells[chosen[0]]


def serve_argv(b: Built, *extra: str) -> list[str]:
    argv = ["--store", str(b.root), "serve", b.a, b.b]
    for e in b.events:
        argv += ["--event", e]
    argv += ["--x", b.spec.x_axis]
    if b.spec.y_axis is not None:
        argv += ["--y", b.spec.y_axis]
    for k, v in b.spec.fixed.items():
        argv += ["--fix", f"{k}={json.dumps(v)}"]
    return argv + list(extra)


# ---------- fixtures ----------


@pytest.fixture(scope="module")
def syn_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("syn-store")
    store = Store(root)
    write_run(store, SYN_A, A_CELLS, fail_share=2)
    write_run(store, SYN_B, B_CELLS, fail_share=4)
    return root


@pytest.fixture(scope="module")
def syn_multi(syn_root: Path) -> MultiDiffResult:
    """M6's result alone, for the M6/M10 clauses that need no report or structure."""
    store = Store(syn_root)
    ma, mb = store.manifest(SYN_A), store.manifest(SYN_B)
    return multi_diff(store.read(SYN_A), store.read(SYN_B), events=list(SYN_EVENTS), manifest_a=ma, manifest_b=mb)


@pytest.fixture(scope="module")
def syn(syn_root: Path) -> Built:
    return built(syn_root, SYN_A, SYN_B, ReportSpec(title="syn", x_axis=SYN_X, y_axis=SYN_Y), SYN_EVENTS)


@pytest.fixture(scope="module")
def syn_fixed(syn_root: Path) -> Built:
    spec = ReportSpec(title="syn fixed", x_axis=SYN_X, y_axis=SYN_Y, fixed={"variant": P})
    return built(syn_root, SYN_A, SYN_B, spec, SYN_EVENTS)


@pytest.fixture(scope="module")
def lattice_pair(lattice_store: Store) -> Built:
    return built(LATTICE_ROOT, LATTICE_A, LATTICE_B, ReportSpec(title=LATTICE_TITLE, x_axis=LATTICE_X, y_axis=LATTICE_Y), LATTICE_EVENTS)


@pytest.fixture(scope="module")
def builts(lattice_pair: Built, syn: Built) -> tuple[Built, Built]:
    return lattice_pair, syn


@pytest.fixture(scope="module")
def tally_store(tmp_path_factory: pytest.TempPathFactory) -> Store:
    store = Store(tmp_path_factory.mktemp("tally-store"))
    errored_run(store, COUNTED, [TIMEOUT_MARK] * K_T + [ERRORS[1]] * K_I + ["boom"] * K_O, K_OK)
    store.create_run(syn_manifest(EMPTY))
    store.create_run(replace(syn_manifest(SCHEMA_TWO), schema_version=2))
    return store


@pytest.fixture(scope="module")
def poisoned_root(tmp_path_factory: pytest.TempPathFactory, syn_root: Path) -> Path:
    root = tmp_path_factory.mktemp("poisoned-store")
    shutil.copytree(syn_root / SYN_A, root / SYN_A)
    assert poison_parts(root / SYN_A) == Store(syn_root).count(SYN_A)
    return root


@pytest.fixture(scope="module")
def foreign_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("foreign-store")
    errored_run(Store(root), "foreign", [], 1)
    write_foreign_row(root, "foreign")
    return root


@pytest.fixture(scope="module")
def three_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("three-store")
    errored_run(Store(root), "three", list(ERRORS), 2)
    return root


@pytest.fixture(scope="module")
def every_store(
    lattice_store: Store, syn_root: Path, tally_store: Store, poisoned_root: Path,
    foreign_root: Path, three_root: Path,
) -> list[tuple[Store, str]]:
    return [
        (lattice_store, LATTICE_A), (lattice_store, LATTICE_B),
        (Store(syn_root), SYN_A), (Store(syn_root), SYN_B),
        (tally_store, COUNTED), (tally_store, EMPTY),
        (Store(poisoned_root), SYN_A),
        (Store(foreign_root), "foreign"), (Store(three_root), "three"),
    ]


@dataclass(frozen=True)
class Served:
    result: Result
    calls: list[str]


def serve_json(argv: Sequence[str]) -> Served:
    with pytest.MonkeyPatch.context() as mp:
        calls = tripwire_serve(mp)
        return Served(run_cli(argv), calls)


@pytest.fixture(scope="module")
def lattice_serve_json(lattice_pair: Built) -> Served:
    return serve_json(serve_argv(lattice_pair, "--title", LATTICE_TITLE, "--json"))


@pytest.fixture(scope="module")
def syn_serve_json(syn: Built) -> Served:
    # PF3: the synthetic pair's manifests carry one salt, so the
    # default is the paired test; the structure E24 compares with is the unpaired test's, named.
    return serve_json(serve_argv(syn, "--title", "syn", "--json", "--method", "fisher_bh"))


# ---------- E1-E5: RunTally and Store.tally ----------


def test_e1_tally_counts_the_four_buckets_and_the_two_sums_hold(tally_store: Store) -> None:
    t = tally_store.tally(COUNTED)
    assert t.rows == t.with_outcome + t.no_outcome
    assert t.no_outcome == t.timed_out + t.infra + t.other
    assert (t.with_outcome, t.timed_out, t.infra, t.other) == (K_OK, K_T, K_I, K_O)
    assert t.rows == K_OK + K_T + K_I + K_O


def test_e1_the_empty_run_is_six_zeros(tally_store: Store) -> None:
    assert tally_store.tally(EMPTY).to_dict() == dict.fromkeys(TALLY_FIELDS, 0)


def test_e1_an_unknown_run_raises_store_error(tally_store: Store) -> None:
    with pytest.raises(StoreError):
        tally_store.tally("no-such-run")


def test_e1_schema_version_two_raises_schema_mismatch_from_tally_and_nothing_from_count(tally_store: Store) -> None:
    with pytest.raises(SchemaMismatch):
        tally_store.tally(SCHEMA_TWO)
    assert tally_store.count(SCHEMA_TWO) == 0


def test_e2_tally_is_identical_on_the_config_and_meta_poisoned_copy(syn_root: Path, poisoned_root: Path) -> None:
    clean = Store(syn_root).tally(SYN_A)
    assert clean.no_outcome > 0
    assert Store(poisoned_root).tally(SYN_A) == clean


def test_e2_the_poisoned_copy_raises_on_both_reads(poisoned_root: Path) -> None:
    store = Store(poisoned_root)
    with pytest.raises(ValueError):
        store.read(SYN_A)
    with pytest.raises(ValueError):
        store.read(SYN_A, meta=False)


def test_e2_a_tmp_part_changes_neither_tally_nor_count(syn_root: Path, tmp_path: Path) -> None:
    shutil.copytree(syn_root / SYN_A, tmp_path / SYN_A)
    store = Store(tmp_path)
    before = (store.tally(SYN_A), store.count(SYN_A))
    (tmp_path / SYN_A / "episodes" / TMP_PART).write_bytes(b"half written")
    assert (store.tally(SYN_A), store.count(SYN_A)) == before


def e3_rollout(cfg: dict[str, Any], seed: int) -> Episode:
    """A rollout whose ``slow`` condition outlives any episode timeout; the other ends at once."""
    if cfg["task"] == "slow":
        time.sleep(30.0)
    return Episode(outcome="ok", t=1.0, horizon=1.0)


def test_e3_a_row_the_local_executor_times_out_is_counted_timed_out(tmp_path: Path) -> None:
    store = Store(tmp_path)
    spec = SweepSpec.build([{"task": "slow"}, {"task": "quick"}], replicates=1, target_id="synthetic@v0", t_unit="steps")
    p = plan(spec, store)
    summary = run_local(p, e3_rollout, store, episode_timeout=0.5)
    assert summary.n_timeout == 1 and summary.n_ok == 1, summary
    t = store.tally(p.run_id)
    assert (t.rows, t.with_outcome, t.no_outcome, t.timed_out, t.infra, t.other) == (2, 1, 1, 1, 0, 0)


def _never_runs(batches: Any) -> Iterator[tuple[int, BaseException]]:
    """A mapper whose every batch fails as infrastructure: yielded, never raised."""
    for index in range(len(batches)):
        yield index, ConnectionError("worker lost")


def test_e3_rows_the_modal_executor_stores_after_exhausting_its_infra_retries_are_counted_infra(tmp_path: Path) -> None:
    store = Store(tmp_path)
    spec = SweepSpec.build([{"task": "a"}, {"task": "b"}], replicates=2, target_id="synthetic@v0", t_unit="steps")
    p = plan(spec, store, backend="modal")
    summary = executor_modal.run_with_mapper(p, _never_runs, store, options=executor_modal.ModalOptions(batch_size=4, infra_retries=0))
    assert summary.n_infra_failed == 4, summary
    errors = store.read(p.run_id, meta=False)["error"]
    assert all(str(e).startswith(INFRA_MARK) for e in errors), list(errors)
    t = store.tally(p.run_id)
    assert (t.rows, t.with_outcome, t.no_outcome, t.timed_out, t.infra, t.other) == (4, 0, 4, 0, 4, 0)


def test_e3_a_timeout_prefixed_error_is_other_not_timed_out(tmp_path: Path) -> None:
    store = Store(tmp_path)
    errored_run(store, "prefixed", ["timeout: slow"], 0)
    t = store.tally("prefixed")
    assert (t.timed_out, t.other, t.no_outcome) == (0, 1, 1)


def test_e3_a_null_outcome_null_error_row_is_no_outcome_and_other(foreign_root: Path) -> None:
    t = Store(foreign_root).tally("foreign")
    assert t.to_dict() == {
        "rows": 2, "with_outcome": 1, "no_outcome": 1, "timed_out": 0, "infra": 0, "other": 1,
    }


def test_e4_lattice_both_arms_tally_2304_with_outcome_and_no_errored_rows(lattice_store: Store) -> None:
    for run_id in (LATTICE_A, LATTICE_B):
        assert dataclasses.astuple(lattice_store.tally(run_id)) == LATTICE_TALLY, run_id


def test_e4_tally_rows_equals_count_in_every_store_this_file_builds(every_store: list[tuple[Store, str]]) -> None:
    assert len(every_store) == 9
    for store, run_id in every_store:
        assert store.tally(run_id).rows == store.count(run_id), run_id


def test_e5_to_dict_has_exactly_the_six_keys_in_order(tally_store: Store) -> None:
    t = tally_store.tally(COUNTED)
    assert tuple(t.to_dict()) == TALLY_FIELDS
    assert t.to_dict() == {name: getattr(t, name) for name in TALLY_FIELDS}
    assert all(type(v) is int for v in t.to_dict().values())


def test_e5_run_tally_is_a_frozen_dataclass_of_the_six_fields() -> None:
    run_tally = store_module.RunTally
    assert tuple(f.name for f in dataclasses.fields(run_tally)) == TALLY_FIELDS
    assert run_tally.__dataclass_params__.frozen


def test_e5_tally_takes_a_run_id_and_nothing_else() -> None:
    assert list(inspect.signature(Store.tally).parameters) == ["self", "run_id"]


# ---------- E6-E12, E27: the coverage frame ----------


def test_e6_coverage_has_the_columns_and_one_row_per_hash_in_the_union_sorted(syn: Built) -> None:
    frame = coverage_of(syn)
    assert list(frame.columns) == list(COVERAGE_COLUMNS) == list(diff_module.COVERAGE_COLUMNS)
    a, b = syn.store.read(SYN_A), syn.store.read(SYN_B)
    union = set(a["config_hash"].astype(str)) | set(b["config_hash"].astype(str))
    assert list(frame["config_hash"]) == sorted(union)


def test_e6_the_seven_cases_carry_the_named_causes(syn: Built) -> None:
    cases = {
        ("only-a", 2.0, P): "only_a",
        ("only-b", 2.0, P): "only_b",
        ("err-a", 2.0, P): "no_outcome_a",
        ("err-b", 2.0, P): "no_outcome_b",
        ("err-both", 2.0, P): "no_outcome_both",
        ("err-a-only", 2.0, P): "only_a",
    }
    for key, cause in cases.items():
        assert coverage_row(syn, key)["cause"] == cause, key
    mixed = coverage_row(syn, COMPARABLE_WITH_ERRORS)
    assert mixed["cause"] is None and bool(mixed["comparable"])
    assert mixed["no_outcome_a"] > 0 and mixed["no_outcome_b"] > 0


def test_e6_every_count_equals_a_direct_count_on_the_raw_frame(syn: Built) -> None:
    frame = coverage_of(syn)
    a, b = syn.store.read(SYN_A), syn.store.read(SYN_B)
    for row in frame.to_dict(orient="records"):
        h = str(row["config_hash"])
        assert (row["rows_a"], row["no_outcome_a"]) == direct_counts(a, h), h
        assert (row["rows_b"], row["no_outcome_b"]) == direct_counts(b, h), h
        source = a if row["rows_a"] > 0 else b
        assert row["config"] == source.loc[source["config_hash"] == h, "config"].iloc[0], h


def test_e7_comparable_rows_are_every_events_cells_and_carry_no_cause(syn: Built) -> None:
    frame = coverage_of(syn)
    comparable = frame[frame["comparable"]]
    for event in syn.multi.events:
        assert comparable["config_hash"].tolist() == syn.multi.by_event[event].cells["config_hash"].tolist(), event
    assert all(c is None for c in comparable["cause"])
    holes = frame[~frame["comparable"]]
    assert len(holes) == len(EXPECTED_CAUSES)
    assert all(c in CAUSES for c in holes["cause"])


def test_e8_coverage_is_built_from_the_raw_frames_so_errored_both_is_visible(syn: Built) -> None:
    both = hash_of(("err-both", 2.0, P))
    a, b = syn.store.read(SYN_A), syn.store.read(SYN_B)
    assert both not in valid_hashes(a) and both not in valid_hashes(b)
    row = coverage_row(syn, ("err-both", 2.0, P))
    assert row["cause"] == "no_outcome_both"
    assert (row["rows_a"], row["no_outcome_a"], row["rows_b"], row["no_outcome_b"]) == (N, N, N, N)


def test_e9_n_equals_rows_minus_no_outcome_for_every_comparable_hash(syn: Built) -> None:
    frame = coverage_of(syn).set_index("config_hash")
    for event in syn.multi.events:
        cells = syn.multi.by_event[event].cells
        assert len(cells)
        for row in cells.to_dict(orient="records"):
            cov = frame.loc[str(row["config_hash"])]
            assert row["n_a"] == cov["rows_a"] - cov["no_outcome_a"], (event, row["config_hash"])
            assert row["n_b"] == cov["rows_b"] - cov["no_outcome_b"], (event, row["config_hash"])


def test_e9_truncation_re_censors_rows_and_changes_no_coverage_count(syn: Built) -> None:
    a, b = syn.store.read(SYN_A), syn.store.read(SYN_B)
    shorter = b.copy()
    shorter.loc[shorter["horizon"].notna(), "horizon"] = HORIZON / 2
    ma, mb = syn.store.manifest(SYN_A), syn.store.manifest(SYN_B)
    result = multi_diff(a, shorter, events=list(SYN_EVENTS), manifest_a=ma, manifest_b=mb)
    assert result.truncated > 0
    frame = result.coverage
    assert frame is not None
    pd.testing.assert_frame_equal(
        frame[list(COVERAGE_CELL_KEYS)], coverage_of(syn)[list(COVERAGE_CELL_KEYS)]
    )
    indexed = frame.set_index("config_hash")
    for event in result.events:
        for row in result.by_event[event].cells.to_dict(orient="records"):
            cov = indexed.loc[str(row["config_hash"])]
            assert row["n_a"] == cov["rows_a"] - cov["no_outcome_a"], (event, row["config_hash"])
            assert row["n_b"] == cov["rows_b"] - cov["no_outcome_b"], (event, row["config_hash"])


def test_e10_the_column_sums_are_the_frame_totals(syn: Built) -> None:
    frame = coverage_of(syn)
    a, b = syn.store.read(SYN_A), syn.store.read(SYN_B)
    assert int(frame["rows_a"].sum()) == len(a)
    assert int(frame["rows_b"].sum()) == len(b)
    assert int(frame["no_outcome_a"].sum()) == int(a["outcome"].isna().sum())
    assert int(frame["no_outcome_b"].sum()) == int(b["outcome"].isna().sum())


def test_e10_through_the_cli_the_sums_are_the_store_tallies(syn: Built) -> None:
    # --json replaces --format json on diff.
    r = run_cli(diff_argv(syn.root, "--method", "fisher_bh", "--json"))
    assert r.code == 0, r.text
    records = json.loads(r.out)["coverage"]
    assert records
    ta, tb = syn.store.tally(SYN_A), syn.store.tally(SYN_B)
    assert sum(rec["rows_a"] for rec in records) == ta.rows
    assert sum(rec["no_outcome_a"] for rec in records) == ta.no_outcome
    assert sum(rec["rows_b"] for rec in records) == tb.rows
    assert sum(rec["no_outcome_b"] for rec in records) == tb.no_outcome


def test_e11_dropped_counts_are_the_cause_algebra_exactly(syn: Built) -> None:
    frame = coverage_of(syn)
    cause = frame["cause"]
    with_a = frame["no_outcome_a"] < frame["rows_a"]
    with_b = frame["no_outcome_b"] < frame["rows_b"]
    assert syn.multi.dropped_a == int((cause == "no_outcome_b").sum()) + int(((cause == "only_a") & with_a).sum())
    assert syn.multi.dropped_b == int((cause == "no_outcome_a").sum()) + int(((cause == "only_b") & with_b).sum())
    assert syn.multi.n_not_comparable == syn.multi.dropped_a + syn.multi.dropped_b
    unseen_today = int((cause == "no_outcome_both").sum()) + int(((cause == "only_a") & ~with_a).sum()) + int(((cause == "only_b") & ~with_b).sum())
    assert int((~frame["comparable"]).sum()) - syn.multi.n_not_comparable == unseen_today
    assert unseen_today == 3


def test_e12_every_cause_anywhere_is_drawn_from_the_seven(syn: Built, syn_fixed: Built, lattice_pair: Built) -> None:
    for b in (syn, syn_fixed, lattice_pair):
        assert all(c is None or c in CAUSES for c in coverage_of(b)["cause"])
        assert all(
            c.hole_cause is None or c.hole_cause in ALL_CAUSES
            for panel in b.report.panels.values()
            for c in panel.cells
        )
        assert all(h["cause"] in ALL_CAUSES for h in b.structure["holes"])


def test_e12_a_hand_built_result_has_no_coverage_and_to_json_carries_null_or_records(syn: Built) -> None:
    bare = hand_built_multi(syn.multi)
    assert bare.coverage is None
    assert bare.to_json()["coverage"] is None
    records = syn.multi.to_json()["coverage"]
    frame = coverage_of(syn)
    assert len(records) == len(frame)
    for rec, row in zip(records, frame.to_dict(orient="records")):
        assert tuple(rec) == COVERAGE_COLUMNS
        if rec["comparable"]:
            assert rec["cause"] is None
        else:
            assert rec["cause"] == row["cause"]
        assert rec["config_hash"] == row["config_hash"]
        assert all(type(rec[k]) is int for k in COVERAGE_CELL_KEYS)
        assert type(rec["comparable"]) is bool
    json.dumps(syn.multi.to_json(), allow_nan=False)


def test_e12_to_markdown_is_unchanged_and_diff_text_appends_the_coverage_block(syn_root: Path, syn_multi: MultiDiffResult) -> None:
    """S21's property: ``to_markdown()`` carries no coverage, and ``diff``'s text output appends
    the coverage block after the markdown and after the ``--methods all`` table.

    **A prefix and an ordering, not whole-stream equality.** Equality over the whole stream
    (``r.out == md + "\n" + block``) would pin *everything that follows the block* too, and
    refuse every later block appended to the same stream, such as S24's interval block after
    coverage.

    What S21 owns is the block's exact content and its position relative to what precedes it:
    immediately after the markdown with the single-method invocation, and after the method table
    under ``--methods all``. Both are asserted exactly. What follows the block is not
    S21's to say.
    """
    frame = syn_multi.coverage
    assert frame is not None
    md = syn_multi.to_markdown()
    # PF4.42: the cell table prints the interval on the change at its level, which a
    # result hand-built from the M7 fields alone does not carry; S21's property is that attaching
    # the coverage moves no byte, so the markdown is compared with the same result without it.
    assert md == replace(syn_multi, coverage=None).to_markdown()
    assert "coverage" not in md
    block = coverage_block(frame)
    # The command line prints the markdown and the block under rule 10: each
    # printed line carries the library line's numbers and table cells, hashes at 12 hex.
    md_n, block_n = len(md.splitlines()), len(block.splitlines())
    r = run_cli(diff_argv(syn_root, "--full", "--method", "fisher_bh"))
    assert r.code == 0, r.text
    # PF2: diff's stdout opens with the verdict block naming both runs; the
    # rest of the text follows the first blank line, and the prefix and ordering are read there.
    names = run_names(syn_root)
    body = after_verdict_block(r.out, names[SYN_A], names[SYN_B])
    head = "".join(body.splitlines(keepends=True)[: md_n + 1 + block_n])
    assert rendered_problems(shortened(md + "\n" + block), head, "diff.md") == [], r.out
    # PF3: the synthetic pair's manifests carry one salt, so the
    # default is the paired test; the markdown --methods all prints first is the unpaired test's, named.
    every = run_cli(diff_argv(syn_root, "--full", "--methods", "all", "--method", "fisher_bh"))
    assert every.code == 0, every.text
    lines = after_verdict_block(every.out, names[SYN_A], names[SYN_B]).splitlines(keepends=True)
    assert rendered_problems(shortened(md), "".join(lines[:md_n]), "diff.md") == [], every.out
    # > and not >=: the method table sits between the markdown and the block, so the block
    # cannot begin where the markdown ends.
    at = next(i for i, line in enumerate(lines) if line.startswith("coverage: "))
    # PF4.50: ``lines`` start after the verdict block, so the markdown starts at 0.
    assert at > md_n, every.out
    assert rendered_problems(shortened(block), "".join(lines[at : at + block_n]), "diff.md") == [], every.out
    assert every.out.count("## coverage") == 1
    mixed = frame[frame["config_hash"] == hash_of(COMPARABLE_WITH_ERRORS)].iloc[0]
    assert "| " + " | ".join(md_cell(mixed[c]) if c != "cause" else "None" for c in COVERAGE_COLUMNS) + " |" in block
    assert "no_outcome_both |" in block


def test_e27_a_only_and_wholly_errored_is_only_a(syn: Built) -> None:
    row = coverage_row(syn, ("err-a-only", 2.0, P))
    assert (row["rows_a"], row["no_outcome_a"], row["rows_b"]) == (N, N, 0)
    assert row["cause"] == "only_a"


def test_e27_b_only_and_wholly_errored_is_only_b(syn: Built) -> None:
    row = coverage_row(syn, ("err-b-only", 2.0, P))
    assert (row["rows_a"], row["rows_b"], row["no_outcome_b"]) == (0, N, N)
    assert row["cause"] == "only_b"


# ---------- E13-E14: M7 attaches the cause and changes no byte ----------


def test_e13_grid_holes_carry_the_cause_and_the_hash_of_their_one_row(syn: Built) -> None:
    holes = {c.coords: c for c in grid_holes(syn)}
    assert set(holes) == set(EXPECTED_GRID_HOLES)
    for coords, (key, cause) in EXPECTED_GRID_HOLES.items():
        cell = holes[coords]
        assert cell.hole_cause == cause, coords
        assert cell.config_hash == (None if key is None else hash_of(key)), coords
        assert not cell.present


def test_e13_present_cells_have_no_hole_cause_and_every_panel_shares_the_grid(syn: Built, lattice_pair: Built) -> None:
    for b in (syn, lattice_pair):
        first = {c.coords: (c.config_hash, c.hole_cause) for c in grid_holes(b)}
        for event, panel in b.report.panels.items():
            assert all(c.hole_cause is None for c in panel.cells if c.present), event
            assert {c.coords: (c.config_hash, c.hole_cause) for c in panel.cells if not c.present} == first, event


def test_e13_a_result_without_coverage_and_a_single_event_report_leave_hole_cause_none(syn: Built) -> None:
    ma, mb = syn.store.manifest(SYN_A), syn.store.manifest(SYN_B)
    bare = build_multi_report(replace(syn.multi, coverage=None), syn.spec, manifests=(ma, mb))
    for panel in bare.panels.values():
        assert panel.n_absent == len(EXPECTED_GRID_HOLES)
        assert all(c.hole_cause is None and c.config_hash is None for c in panel.cells if not c.present)
    single = build_report(hand_built_diff(syn.multi, SYN_EVENTS[0]), syn.spec, manifests=(ma, mb))
    assert single.n_absent == len(EXPECTED_GRID_HOLES)
    assert all(c.hole_cause is None and c.config_hash is None for c in single.cells if not c.present)


def assert_one_prove_version_entry(text: str) -> None:
    """A rendered report or receipt carries one ``Prove version:`` entry in its provenance list
    and no ``proofload version:``."""
    found = re.findall(r"(?m)^- Prove version: [^\n]*$", text) + re.findall(r"<li>Prove version: [^<]*</li>", text)
    assert len(found) == 1 and "proofload version:" not in text, found


def e14_multi() -> MultiDiffResult:
    """The E14 argv's ``multi``."""
    store = Store(LATTICE_ROOT)
    return multi_diff(
        store.read(LATTICE_A, meta=False), store.read(LATTICE_B, meta=False), events=[lattice.EVENT],
        manifest_a=store.manifest(LATTICE_A), manifest_b=store.manifest(LATTICE_B),
    )


def e14_builder_texts(multi: MultiDiffResult) -> dict[str, str]:
    """The E14 argv's ``multi`` and spec, rendered by the M7 builder with no tree, the way
    ``report`` on a pair builds them: the dark-theme report's markdown and the light-theme receipt."""
    store = Store(LATTICE_ROOT)
    ma, mb = store.manifest(LATTICE_A), store.manifest(LATTICE_B)
    spec = ReportSpec(title=f"{LATTICE_A} vs {LATTICE_B}: {lattice.EVENT}", x_axis=lattice.X, y_axis=lattice.Y)
    report = build_multi_report(multi, spec, manifests=(ma, mb))
    receipt = build_multi_report(multi, replace(spec, theme="light"), manifests=(ma, mb))
    return {"report.md": report.to_markdown(), "receipt.html": receipt.to_html(), "heatmap.svg": report.to_svg()}


def ref_worst_unchanged(ev: Any, level: float) -> tuple[float, str]:
    """The largest limit over an event's unchanged conditions (each the larger of its two Fisher
    limits at ``level``, or the one way with room; PF4.27), from the stats file's references, and
    the way that limit goes on the condition the result names as worst."""
    from test_pf4_stats import ref_fisher_limits

    def limit(row: Any) -> tuple[float | None, float | None, float | None]:
        rise, fall = ref_fisher_limits(int(row.events_a), int(row.n_a), int(row.n_b), level)
        no_rise, no_fall = row.events_a == row.n_a, row.events_a == 0
        if rise is not None and fall is not None:
            return max(rise, fall), rise, fall
        if rise is not None and no_fall:
            return rise, rise, fall
        if fall is not None and no_rise:
            return fall, rise, fall
        # From 0.7.2: a limit one way only is read at the larger of that limit and the room of the
        # way the condition cannot catch.
        base = row.events_a / row.n_a
        if rise is not None:
            return max(rise, base), rise, fall
        if fall is not None:
            return max(fall, 1.0 - base), rise, fall
        return None, rise, fall

    unchanged = [row for row in ev.cells.itertuples(index=False) if row.direction == "unchanged"]
    limits = {row.config_hash: limit(row) for row in unchanged}
    value = max(v for v, _, _ in limits.values() if v is not None)
    top, rise, _ = limits[ev.max_mde_unchanged_cell]
    assert top is not None and abs(top - value) <= 1e-12, (ev.max_mde_unchanged_cell, top, value)
    return value, "rise" if rise is not None and abs(rise - value) <= 1e-12 else "fall"


def assert_cli_heatmap_is_the_builders_under_rule_10(cli_svg: str, builder_svg: str, cells: pd.DataFrame) -> None:
    """The command line's ``heatmap.svg`` against the builder's.

    Rule 10 reformats only the text in the file, so every element and attribute
    is the builder's. Each cell's label is its delta to three decimals, read from ``cells``; a text
    the builder prints as a percentage-point number is that number as a fraction; every other text
    that changed keeps its ``key=value`` facts and its counts; and the notes the builder writes in
    percentage points carry the worst-powered MDEs to three decimals.
    """
    def bare(svg: str) -> str:
        return re.sub(r">[^<]*<", "><", svg)

    assert bare(cli_svg) == bare(builder_svg)
    ids = re.findall(r'data-cell="([0-9a-f]+)"', cli_svg)
    label_group = cli_svg.split('<g fill="#E6E6E6" font-size="9" text-anchor="middle">', 1)[1].split("</g>", 1)[0]
    labels = re.findall(r">([^<]*)</text>", label_group)
    delta = dict(zip(cells["config_hash"], cells["delta"]))
    assert len(ids) == len(labels) == len(delta), (len(ids), len(labels), len(delta))
    for short, label in zip(ids, labels):
        (full,) = [h for h in delta if h.startswith(short)]
        assert label == f"{delta[full]:.3f}", (short, label, delta[full])
    number = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
    texts = list(zip(re.findall(r">([^<]*)</text>", builder_svg), re.findall(r">([^<]*)</text>", cli_svg)))
    for old, new in texts:
        if old == new:
            continue
        if number.fullmatch(old):
            assert number.fullmatch(new) and abs(float(new) - float(old) / 100) <= 1e-3, (old, new)
            continue
        for fact in re.findall(r"\w+=[^\s,;)]+", old):
            assert fact in new, (fact, new)
        for count in re.findall(r"(?<![\d.])\d+(?![\d.%]|pp)", old):
            assert f"{int(count):,}" in new, (count, new)
    notes = [new for old, new in texts if re.search(r"\d+pp", old)]
    assert notes, texts
    for mde in (cells["mde"].max(), cells.loc[cells["verdict"] == "unchanged", "mde"].max()):
        assert any(f"{mde:.3f}" in note for note in notes), (mde, notes)


def test_e14_the_lattice_report_carries_the_librarys_facts(tmp_path: Path) -> None:
    """``report`` on a pair renders the layered report into ``report.md`` and ``receipt.html``,
    and those two files through the CLI are S28's to pin. The surface S21 owns is the tree-less
    M7 builder: the markdown and HTML facts are read off
    ``build_multi_report(multi, spec, manifests=...)`` with no tree, and ``heatmap.svg`` is
    checked through the CLI against the builder's."""
    out = tmp_path / "report"
    r = run_cli(["--store", str(LATTICE_ROOT), *E14_ARGV, "--out", str(out)])
    assert r.code == 0, r.text
    multi = e14_multi()
    texts = e14_builder_texts(multi)
    # The heatmap's labels are printed under rule 10 by the command line: the
    # builder's own SVG is the reference, and the written file carries its cells,
    # geometry and numbers.
    # PF2: the default title names the two runs by name, not by id;
    # the builder's SVG with only its title moved to the names is what the command writes.
    names = run_names(LATTICE_ROOT)
    old_title = f"{LATTICE_A} vs {LATTICE_B}: {lattice.EVENT}"
    new_title = f"{names[LATTICE_A]} vs {names[LATTICE_B]}: {lattice.EVENT}"
    written = (out / "heatmap.svg").read_text(encoding="utf-8")
    assert new_title in written and old_title not in written
    assert texts["heatmap.svg"].count(old_title) >= 1
    assert rendered_problems(texts["heatmap.svg"].replace(old_title, new_title), written, "heatmap.svg") == []
    assert_cli_heatmap_is_the_builders_under_rule_10(written, texts["heatmap.svg"], multi.by_event[lattice.EVENT].cells)
    for name in ("report.md", "receipt.html"):
        assert_one_prove_version_entry(texts[name])
    # PF4.3, PF4.15, PF4.20: the facts the three files carry. First
    # S21's own: attaching the coverage moves no byte of any of the three files.
    assert e14_builder_texts(replace(multi, coverage=None)) == texts
    # The headline counts, from the library's cells, against scipy's Fisher with one BH family over
    # every condition (``lattice.fisher``), in the report, the receipt and the heatmap.
    tripped = multi.by_event[lattice.EVENT]
    cells = tripped.cells
    # The cells' verdict holds the direction words.
    n_lower, n_higher = int((cells["verdict"] == "lower").sum()), int((cells["verdict"] == "higher").sum())
    assert (n_lower, n_higher) == lattice.directions(lattice.fisher(lattice.EVENT, 0.05)) == (22, 0)
    reference = lattice.fisher(lattice.EVENT, 0.05)
    headline = lattice.caption(lattice.EVENT, reference, *lattice.counted(reference))
    assert headline in texts["report.md"].splitlines() and f"## {headline}" in texts["report.md"].splitlines()
    assert f"<h2>{headline}</h2>" in texts["receipt.html"]
    assert f">{headline}</text>" in texts["heatmap.svg"]
    # The worst-powered unchanged condition and its limit, on its line in all three files.
    worst = cells.set_index("config_hash").loc[tripped.max_mde_unchanged_cell]
    # PF4.22, PF4.27: the limit is Fisher's exact limit at q / M, the larger of the two
    # directions; recomputed from the stats file's references, and the line names the direction that
    # limit is for.
    value, way = ref_worst_unchanged(tripped, multi.q / multi.n_tests)
    assert abs(tripped.max_mde_unchanged - value) <= 1e-4 + 1e-12, (tripped.max_mde_unchanged, value)
    points = round(100 * tripped.max_mde_unchanged)
    config = ", ".join(f"{k}={v:g}" for k, v in sorted(worst["config"].items()))
    worst_line = (f"Worst-powered unchanged cell ({config}, n={worst['n_a']}/{worst['n_b']}) would detect a "
                  f"{points}pp {way} 4 times in 5, and a smaller one less often.")
    for name, text in texts.items():
        if name == "heatmap.svg":
            # The figure is narrower than the line, so it draws the line wrapped.
            from test_pr3_paired_output import drawn_sentence_problems

            assert drawn_sentence_problems(text, "Worst-powered unchanged cell (", worst_line) == []
        else:
            assert worst_line in text, name
        assert "safer" not in text and "worse" not in text, name
    # The interval line: alpha* is q x R / M over the Fisher reference's flagged count and the level
    # 1 - alpha*, as the report prints them; the line names this family's R and M, in the markdown
    # and the receipt. The interval-on-the-change line prints the same level and its method.
    rejected = sum(lattice.directions(lattice.fisher(lattice.EVENT, 0.05)))
    alpha_star = multi.q * rejected / multi.n_tests
    assert (f"{1.0 - alpha_star:.4%}", f"{alpha_star:g}") == (f"{E14_INTERVAL_LEVEL_TEXT}%", E14_ALPHA_STAR_TEXT)
    assert f"{(1.0 - alpha_star) * 100:.3f}".rstrip("0").rstrip(".") == E14_ON_CHANGE_LEVEL_TEXT
    report_lines = texts["report.md"].splitlines()
    (intervals,) = [line for line in report_lines if line.startswith("intervals: ") and "alpha*" in line]
    assert f"{E14_INTERVAL_LEVEL_TEXT}%" in intervals and f"alpha* = {E14_ALPHA_STAR_TEXT}" in intervals, intervals
    (on_change,) = [line for line in report_lines if line.startswith("intervals: ") and "alpha*" not in line]
    assert f"{E14_ON_CHANGE_LEVEL_TEXT}%" in on_change and "miettinen-nurminen" in on_change.lower().replace("–", "-"), on_change
    family = f"q x {multi.n_rejected} / {multi.n_tests} over the flat BH family"
    assert family in texts["report.md"] and family in texts["receipt.html"]
    # The tree-less builder prints no layered block.
    for name in ("report.md", "receipt.html"):
        assert "omnibus" not in texts[name].lower() and "fault lines" not in texts[name].lower(), name
    # The builder's heatmap labels every one of the 72 cells with its delta in percentage points.
    svg = texts["heatmap.svg"]
    ids = re.findall(r'data-cell="([0-9a-f]+)"', svg)
    label_group = svg.split('<g fill="#E6E6E6" font-size="9" text-anchor="middle">', 1)[1].split("</g>", 1)[0]
    labels = re.findall(r">([^<]*)</text>", label_group)
    delta = dict(zip(cells["config_hash"], cells["delta"], strict=True))
    assert len(ids) == len(labels) == len(delta) == lattice.CELLS, (len(ids), len(labels), len(delta))
    for short, label in zip(ids, labels, strict=True):
        (full,) = [h for h in delta if h.startswith(short)]
        assert label == f"{delta[full] * 100:.1f}", (short, label, delta[full])
    # Every row of the report's cell table is a cell of the diff, with its counts, rates in points,
    # p, q and verdict.
    md_lines = texts["report.md"].splitlines()
    first = next(i for i, line in enumerate(md_lines) if line.startswith("| "))
    rows = list(itertools.takewhile(lambda line: line.startswith("|"), md_lines[first:]))
    header = [c.strip() for c in rows[0].strip("|").split("|")]
    assert header[:9] == [lattice.X, lattice.Y, "n (a/b)", "rate_a (pp)", "rate_b (pp)", "delta (pp)", "p", "q", "verdict"], header
    table = [dict(zip(header, (c.strip() for c in row.strip("|").split("|")), strict=True)) for row in rows[1:]]
    table = [row for row in table if set(row[lattice.X]) - set("-:")]
    assert table
    for row in table:
        (cell,) = [c for c in cells.to_dict(orient="records") if c["config"] == {lattice.X: float(row[lattice.X]), lattice.Y: float(row[lattice.Y])}]
        assert row["n (a/b)"] == f"{cell['n_a']}/{cell['n_b']}", row
        for column, key in (("rate_a (pp)", "rate_a"), ("rate_b (pp)", "rate_b"), ("delta (pp)", "delta")):
            assert abs(float(row[column]) - 100 * cell[key]) <= 0.05 + 1e-9, (row, column, cell[key])
        for column in ("p", "q"):
            decimals = len(row[column].partition(".")[2])
            assert abs(float(row[column]) - cell[column]) <= 0.5 * 10.0**-decimals + 1e-12, (row, column, cell[column])
        assert row["verdict"] == E14_DIRECTION[cell["verdict"]] == cell["direction"], (row, cell["verdict"], cell["direction"])


def test_e14_the_synthetic_report_is_byte_identical_with_coverage_replaced_by_none(syn: Built) -> None:
    ma, mb = syn.store.manifest(SYN_A), syn.store.manifest(SYN_B)
    counts = (counts_of(syn.store, SYN_A), counts_of(syn.store, SYN_B))  # the fixture's own build is handed them
    bare = build_multi_report(replace(syn.multi, coverage=None), syn.spec, manifests=(ma, mb), observations=counts)
    assert syn.report.to_svg() == bare.to_svg()
    # From 0.7.5 the markdown names the conditions left out, which only the coverage holds: one line
    # and the blank line before it. From 0.8.0 the verdict's line opens on those with no outcome in a
    # run, in the page too. Nothing else is what the coverage adds.
    clauses = lost_clauses(syn.multi, errored=True)
    assert [int(clause.split(" ", 1)[0]) for clause in clauses] == [1, 2, 1], clauses
    opens = f"{'; '.join(clauses)}; "
    text = syn.report.to_markdown()
    assert text.splitlines()[2].partition("  ")[2].startswith(opens) and "with no outcome in" not in bare.to_markdown()
    lines = text.replace(opens, "", 1).splitlines(keepends=True)
    (at,) = [i for i, line in enumerate(lines) if line.startswith("not compared: ")]
    assert lines[at - 1] == "\n" and "not compared: " not in bare.to_markdown()
    assert "".join(lines[: at - 1] + lines[at + 1 :]) == bare.to_markdown()
    causes = [c["cause"] for c in syn.multi.coverage.to_dict(orient="records") if not c["comparable"]]
    said = [int(n) for n in re.findall(r"(?:: |; )(\d+) conditions? ", lines[at])]
    assert sum(said) == len(causes) and len(said) == len(set(causes)), (lines[at], causes)
    # The receipt gains the same two and nothing else.
    page, line = syn.report.to_html(), f"<p>{html_escape(lines[at].strip())}</p>\n"
    page_opens = html_escape(opens)
    assert page.count(line) == 1 and page.replace(line, "").count(page_opens) == 1
    assert page.replace(line, "").replace(page_opens, "") == bare.to_html()


def test_e14_every_absent_rect_still_says_absent_and_provenance_gains_no_key(syn: Built) -> None:
    svg = syn.report.to_svg()
    absent = sum(panel.n_absent for panel in syn.report.panels.values())
    assert absent == len(EXPECTED_GRID_HOLES) * len(syn.report.events)
    assert svg.count('data-cell="absent"') == absent
    frame = coverage_of(syn)
    for h in frame.loc[~frame["comparable"], "config_hash"]:
        assert f'data-cell="{h}"' not in svg, h
    assert tuple(syn.report.provenance) == PROVENANCE_KEYS


# ---------- E15-E18: the structure ----------


def test_e15_schema_is_viewpair_7_and_the_top_level_keys_are_the_fourteen_in_order(builts: tuple[Built, Built]) -> None:
    for b in builts:
        assert b.structure["schema"] == SCHEMA == viewer().SCHEMA
        assert tuple(b.structure) == TOP_LEVEL_KEYS


def test_e15_each_arm_has_fifteen_keys_and_its_tally_from_the_store(builts: tuple[Built, Built]) -> None:
    for b in builts:
        for key, run_id in (("a", b.a), ("b", b.b)):
            arm = b.structure["pair"][key]
            assert tuple(arm) == ARM_KEYS, (run_id, tuple(arm))
            assert arm["tally"] == b.store.tally(run_id).to_dict()
            assert arm["tally"]["rows"] == arm["rows_stored"] == b.store.count(run_id)


def test_e15_render_html_refuses_the_retired_schema_naming_both_values(lattice_pair: Built) -> None:
    structure = json.loads(json.dumps(lattice_pair.structure, allow_nan=False))
    structure["schema"] = RETIRED_SCHEMA
    with pytest.raises(viewer().ViewerError) as info:
        viewer().render_html(structure)
    assert RETIRED_SCHEMA in str(info.value) and SCHEMA in str(info.value)


def test_e16_each_cell_has_exactly_the_named_keys_and_the_twenty_one_core_keys_in_order(builts: tuple[Built, Built]) -> None:
    for b in builts:
        for panel in b.structure["panels"]:
            assert panel["cells"]
            for cell in panel["cells"]:
                # PF4 (PF4.3, PF4.13 to PF4.15): the twenty-one keep their order, and the cell gains
                # the PF4 keys; where the new keys sit among them is not pinned.
                assert tuple(k for k in cell if k in CELL_KEYS) == CELL_KEYS, tuple(cell)
                assert set(cell) == set(CELL_KEYS) | set(PF4_CELL_KEYS), set(cell) ^ (set(CELL_KEYS) | set(PF4_CELL_KEYS))


def test_e16_rows_and_no_outcome_are_ints_equal_to_the_coverage_row(builts: tuple[Built, Built]) -> None:
    for b in builts:
        frame = coverage_of(b).set_index("config_hash")
        for panel in b.structure["panels"]:
            for cell in panel["cells"]:
                cov = frame.loc[cell["config_hash"]]
                for name in COVERAGE_CELL_KEYS:
                    assert type(cell[name]) is int and cell[name] == int(cov[name]), (cell["config_hash"], name)
                assert not set(COVERAGE_CELL_KEYS) & set(cell["text"])


def test_e16_config_text_is_the_written_text_of_each_scalar_and_null_for_the_rest(syn: Built) -> None:
    seen_non_scalar = seen_bool = False
    for panel in syn.structure["panels"]:
        for cell in panel["cells"]:
            config, text = cell["config"], cell["config_text"]
            assert list(text) == list(config)
            for k, v in config.items():
                if is_scalar(v):
                    assert text[k] == coord_literal(v), (k, v)
                    seen_bool = seen_bool or isinstance(v, bool)
                else:
                    assert text[k] is None, (k, v)
                    seen_non_scalar = True
    assert seen_non_scalar and seen_bool


def test_e16_text_keys_are_still_the_seven_floats_and_forbidden_keys_appear_nowhere(builts: tuple[Built, Built]) -> None:
    for b in builts:
        for panel in b.structure["panels"]:
            for cell in panel["cells"]:
                assert set(cell["text"]) == set(FLOAT_KINDS)
        # As in M13's V24: the structure
        # walk carves out the one path ``tree.root.seed``, M14's name for the permutation seed; the
        # page-index walk carves out nothing, because the tree's regions add nothing to the index.
        hits = {path for path, key in walk_key_paths(b.structure) if key in FORBIDDEN_KEYS}
        assert hits <= {SEED_CARVE_OUT}, hits
        assert not FORBIDDEN_KEYS & set(walk_keys(strict_loads(parse_html(b.page).script_json(INDEX_ID))))


def test_e17_holes_are_the_grid_holes_in_grid_order_then_off_grid_rows_by_hash(syn: Built) -> None:
    holes = syn.structure["holes"]
    grid = grid_holes(syn)
    n_absent = syn.structure["panels"][0]["n_absent"]
    assert len(grid) == n_absent == len(EXPECTED_GRID_HOLES)
    assert [h["coords"] for h in holes[:n_absent]] == [
        f"{SYN_X}={task}, {SYN_Y}={coord_literal(level)}" for task, level in (c.coords for c in grid)
    ]
    assert [h["config_hash"] for h in holes[:n_absent]] == [c.config_hash for c in grid]
    off_grid = off_grid_hashes(syn)
    assert off_grid == sorted(hash_of(k) for k in OFF_GRID)
    assert [h["config_hash"] for h in holes[n_absent:]] == off_grid
    assert all(h["coords"] is None for h in holes[n_absent:])
    assert len(holes) == n_absent + len(off_grid)


def test_e17_each_hole_has_the_ten_keys_in_order_and_no_text(syn: Built) -> None:
    for hole in syn.structure["holes"]:
        assert tuple(hole) == HOLE_KEYS, tuple(hole)


def test_e17_unsampled_and_multiple_holes_are_blank_with_four_zero_counts(syn: Built) -> None:
    blank = [h for h in syn.structure["holes"] if h["cause"] in GRID_CAUSES]
    assert sorted(h["cause"] for h in blank) == sorted(GRID_CAUSES)
    for hole in blank:
        assert hole["config_hash"] is None and hole["config"] is None and hole["config_text"] is None
        assert [hole[k] for k in COVERAGE_CELL_KEYS] == [0, 0, 0, 0]
        assert hole["coords"] is not None


def test_e17_every_other_hole_carries_its_coverage_row(syn: Built) -> None:
    frame = coverage_of(syn).set_index("config_hash")
    others = [h for h in syn.structure["holes"] if h["cause"] not in GRID_CAUSES]
    assert len(others) == len(EXPECTED_CAUSES)
    for hole in others:
        cov = frame.loc[hole["config_hash"]]
        assert hole["cause"] == cov["cause"]
        assert [hole[k] for k in COVERAGE_CELL_KEYS] == [int(cov[k]) for k in COVERAGE_CELL_KEYS]
        assert hole["config"] == cov["config"]
        assert hole["config_text"] == {k: coord_literal(v) if is_scalar(v) else None for k, v in cov["config"].items()}


def test_e17_a_fix_that_excludes_a_row_puts_it_off_grid_with_null_coords(syn_fixed: Built) -> None:
    holes = syn_fixed.structure["holes"]
    excluded = hash_of(("multi", 2.0, Q))
    off = [h for h in holes if h["config_hash"] == excluded]
    assert len(off) == 1 and off[0]["coords"] is None and off[0]["cause"] == "only_b"
    multi = [h for h in holes if h["coords"] is not None and h["coords"].startswith("task=multi,")]
    assert len(multi) == 1
    assert (multi[0]["cause"], multi[0]["config_hash"]) == ("only_a", hash_of(("multi", 2.0, P)))
    assert len(holes) == syn_fixed.structure["panels"][0]["n_absent"] + len(off_grid_hashes(syn_fixed))


def test_e17_holes_is_carried_once_and_the_lattice_has_none(lattice_pair: Built) -> None:
    assert lattice_pair.structure["holes"] == []
    assert all(panel["n_absent"] == 0 for panel in lattice_pair.structure["panels"])
    assert "holes" not in set(walk_keys(lattice_pair.structure["panels"]))


def test_e18_unverified_is_exactly_the_four_entries_in_order(builts: tuple[Built, Built]) -> None:
    for b in builts:
        entries = b.structure["unverified"]
        assert [(e["id"], e["statement"], e["blocked_by"]) for e in entries] == list(UNVERIFIED)
        assert all(tuple(e) == ("id", "statement", "blocked_by") for e in entries)


def test_e18_the_three_deleted_entries_appear_nowhere(builts: tuple[Built, Built]) -> None:
    for b in builts:
        ids = {e["id"] for e in b.structure["unverified"]}
        strings = list(walk_strings(b.structure))
        page = html_unescape(b.page)
        for name, statement in DELETED_UNVERIFIED:
            assert name not in ids, name
            assert not any(statement in s for s in strings), name
            assert statement not in page, name


# ---------- E19-E21: the page ----------


def test_e19_the_identity_table_carries_the_five_tally_rows_after_rows_stored_outside_details(builts: tuple[Built, Built]) -> None:
    for b in builts:
        dom = parse_html(b.page)
        table = table_with_header(dom, IDENTITY_HEADER)
        assert not table.inside("details")
        rows = table_rows(table)
        labels = [r[0] for r in rows]
        at = labels.index("rows_stored")
        assert tuple(labels[at + 1 : at + 6]) == IDENTITY_ROWS
        pair = b.structure["pair"]
        for name in IDENTITY_ROWS:
            row = rows[labels.index(name)]
            assert row == [name, str(pair["a"]["tally"][name]), str(pair["b"]["tally"][name])], name


def test_e19_the_drill_down_and_the_script_order_carry_rows_and_no_outcome_after_n(syn: Built) -> None:
    dom = parse_html(syn.page)
    drill = dom.find("div", id="pl-cell")
    assert len(drill) == 1
    rows = table_rows(descendants(drill[0], "table")[0])
    labels = [r[0] for r in rows]
    at = labels.index(DRILL_LABELS[0])
    assert tuple(labels[at : at + 3]) == DRILL_LABELS
    cell = selected_cell(syn)
    assert rows[at + 1][1] == f"{cell['rows_a']}/{cell['rows_b']}"
    assert rows[at + 2][1] == f"{cell['no_outcome_a']}/{cell['no_outcome_b']}"
    m = ORDER_RE.search(syn.page)
    assert m, "no order list in the script"
    order = json.loads("[" + m.group(1) + "]")
    n_at = order.index("n_b")
    assert order[n_at - 1] == "n_a"
    assert tuple(order[n_at + 1 : n_at + 5]) == ORDER_KEYS_AFTER_N


def test_e19_the_initial_drill_down_prints_every_config_text_string_of_the_selected_cell(builts: tuple[Built, Built]) -> None:
    for b in builts:
        dom = parse_html(b.page)
        drill = dom.find("div", id="pl-cell")[0]
        values = [r[1] for r in table_rows(descendants(drill, "table")[0])]
        cell = selected_cell(b)
        printed = [v for v in cell["config_text"].values() if isinstance(v, str)]
        assert printed
        for text in printed:
            assert text in values, text


def test_e20_the_picker_ends_with_a_holes_optgroup_of_one_option_per_hole(builts: tuple[Built, Built]) -> None:
    for b in builts:
        dom = parse_html(b.page)
        selects = dom.find("select")
        assert len(selects) == 1
        groups = [g for g in selects[0].children if g.tag == "optgroup"]
        assert [g.attrs.get("label") for g in groups[:-1]] == [p["event"] for p in b.structure["panels"]]
        assert groups[-1].attrs.get("label") == HOLES_OPTGROUP
        options = [o for o in groups[-1].children if o.tag == "option"]
        holes = b.structure["holes"]
        assert [o.attrs.get("value") for o in options] == [f"hole:{i}" for i in range(len(holes))]
        assert [o.deep_text() for o in options] == [
            h["coords"] if h["coords"] is not None else h["config_hash"] for h in holes
        ]


def test_e20_the_holes_block_parses_strictly_and_equals_the_structure(builts: tuple[Built, Built]) -> None:
    for b in builts:
        block = parse_html(b.page).script_json(HOLES_ID)
        for ch in "<>&":
            assert ch not in block, ch
        assert strict_loads(block) == b.structure["holes"]
        assert b.page.count(f'id="{HOLES_ID}"') == 1


def test_e20_the_cell_index_has_no_hole_entry_and_the_hole_message_appears_once(syn: Built) -> None:
    index = strict_loads(parse_html(syn.page).script_json(INDEX_ID))
    present = {key_of(p["event"], c["config_hash"]) for p in syn.structure["panels"] for c in p["cells"]}
    assert set(index) == present
    assert not any(k.endswith("absent") or k.startswith("hole:") for k in index)
    assert syn.structure["holes"]
    assert 'data-cell="absent"' in syn.page
    assert html_unescape(syn.page).count(HOLE_MESSAGE) == 1


def test_e21_the_holes_section_sits_between_the_drill_down_and_the_worst_tables(builts: tuple[Built, Built]) -> None:
    for b in builts:
        dom = parse_html(b.page)
        heading = h2_named(dom, HOLES_HEADING)
        drill = dom.find("div", id="pl-cell")[0]
        header = b.structure["panels"][0]["worst_header"]
        worst = min(t.index for t in dom.find("table") if table_header(t) == header)
        assert drill.index < heading.index < worst


def test_e21_with_holes_the_section_is_a_table_of_the_five_headers_and_one_row_per_hole(syn: Built) -> None:
    dom = parse_html(syn.page)
    heading = h2_named(dom, HOLES_HEADING)
    following = [n for n in dom.nodes if n.index > heading.index and n.tag in ("table", "h2")]
    assert following[0].tag == "table"
    assert table_header(following[0]) == HOLES_HEADER
    expected = [
        [
            h["where"],
            h["cause"],
            h["config_hash"] if h["config_hash"] is not None else NONE_TEXT,
            f"{h['rows_a']}/{h['rows_b']}",
            f"{h['no_outcome_a']}/{h['no_outcome_b']}",
        ]
        for h in syn.structure["holes"]
    ]
    assert table_rows(following[0]) == expected
    # An off-grid hole is in the fixture (``coords`` None) and its row does not
    # print ``none`` -- ``where`` names its config on the report's axes.
    assert any(h["coords"] is None for h in syn.structure["holes"]) and any(r[2] == NONE_TEXT for r in expected)
    assert not any(r[0] == NONE_TEXT for r in expected)
    assert HOLE_MESSAGE not in following[0].deep_text()


def test_e21_with_no_holes_the_section_is_a_paragraph_saying_zero_and_no_table(lattice_pair: Built) -> None:
    dom = parse_html(lattice_pair.page)
    heading = h2_named(dom, HOLES_HEADING)
    next_h2 = min(n.index for n in dom.find("h2") if n.index > heading.index)
    between = nodes_between(dom, heading.index, next_h2)
    assert [n.tag for n in between if n.tag in ("table", "p")] == ["p"]
    paragraph = next(n for n in between if n.tag == "p")
    assert paragraph.deep_text() == ZERO_HOLES_TEXT


# ---------- E23: it renders, it does not compute ----------


def test_e23_the_page_prints_no_float_except_through_the_structures_strings(builts: tuple[Built, Built]) -> None:
    for b in builts:
        allowed = list(walk_strings(b.structure))
        allowed.append(str(b.structure["pair"]["created_at_gap_s"]))
        stray = [
            tok for tok in FLOAT_TOKEN_RE.findall(visible_text(b.page))
            if not any(tok in s for s in allowed)
        ]
        assert stray == [], stray


def test_e23_two_builds_are_equal_and_the_structure_and_holes_are_json_strict(builts: tuple[Built, Built]) -> None:
    for b in builts:
        again = built(b.root, b.a, b.b, b.spec, b.events)
        assert again.structure == b.structure
        assert again.page == b.page
        json.dumps(b.structure["holes"], allow_nan=False)
        json.dumps(b.structure, allow_nan=False)


# ---------- E24-E26: the CLI ----------


def test_e24_serve_json_on_the_lattice_prints_the_structures_keys_both_tallies_and_no_holes_binding_nothing(lattice_serve_json: Served, lattice_store: Store) -> None:
    r = lattice_serve_json.result
    assert r.code == 0, r.err
    assert lattice_serve_json.calls == []
    parsed = strict_loads(r.out)
    # serve --json adds verdict and sentence after schema.
    assert tuple(parsed)[:3] == ("schema", "verdict", "sentence"), tuple(parsed)
    # PF3: serve --json also adds method and method_chosen right after sentence.
    assert tuple(k for k in parsed if k not in ("verdict", "sentence")) == ("schema", "method", "method_chosen") + TOP_LEVEL_KEYS[1:]
    assert parsed["schema"] == SCHEMA
    assert parsed["pair"]["a"]["tally"] == lattice_store.tally(LATTICE_A).to_dict() == dict(zip(TALLY_FIELDS, LATTICE_TALLY))
    assert parsed["pair"]["b"]["tally"] == lattice_store.tally(LATTICE_B).to_dict() == dict(zip(TALLY_FIELDS, LATTICE_TALLY))
    assert parsed["holes"] == []


def test_e24_serve_json_on_the_synthetic_pair_has_holes_with_the_seven_causes(syn_serve_json: Served, syn: Built) -> None:
    r = syn_serve_json.result
    assert r.code == 0, r.err
    assert syn_serve_json.calls == []
    parsed = strict_loads(r.out)
    assert parsed["holes"]
    assert all(h["cause"] in ALL_CAUSES for h in parsed["holes"])
    assert {h["cause"] for h in parsed["holes"]} == set(ALL_CAUSES)
    # serve --json adds verdict and sentence after schema.
    assert tuple(parsed)[:3] == ("schema", "verdict", "sentence"), tuple(parsed)
    # PF3: serve --json also adds method and method_chosen right after sentence;
    # the library's structure has neither, so they are dropped here as verdict and sentence are.
    assert tuple(parsed)[3:5] == ("method", "method_chosen"), tuple(parsed)
    parsed = {k: v for k, v in parsed.items() if k not in ("verdict", "sentence", "method", "method_chosen")}
    # PF2: serve --json carries run_name beside every run_id; each is the
    # run's name, and with them taken out the structure is the library's.
    seen: list[tuple[str, str]] = []
    parsed = without_run_names(parsed, seen)
    names = run_names(syn.root)
    assert sorted(seen) == sorted((rid, names[rid]) for rid in (SYN_A, SYN_B)), seen
    assert parsed == json.loads(json.dumps(syn.structure, allow_nan=False))


def without_run_names(node: Any, seen: list[tuple[str, str]]) -> Any:
    """Drop every ``run_name`` that sits beside a ``run_id``, recording the (id, name) pairs; a
    ``run_name`` without a ``run_id`` beside it is left in place, so the comparison still sees it."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "run_name" and "run_id" in node:
                seen.append((node["run_id"], v))
                continue
            out[k] = without_run_names(v, seen)
        return out
    if isinstance(node, list):
        return [without_run_names(v, seen) for v in node]
    return node


def runs_table(r: Result) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    """PF2: ``runs`` prints ``ok  N runs in <store>``, a blank line, then a
    table whose cells are padded to their column and joined by two spaces; names and the header
    ``rows without an outcome`` hold single spaces, so a row is cut at the header's column starts."""
    assert r.lines[0].startswith("ok  "), r.out
    header_line = r.lines[1]
    starts = [m.start() for m in re.finditer(r"\S+(?: \S+)*", header_line)]
    header = tuple(header_line[a:b].strip() for a, b in zip(starts, [*starts[1:], None], strict=True))
    rows = [
        dict(zip(header, (line[a:b].strip() for a, b in zip(starts, [*starts[1:], None], strict=True)), strict=True))
        for line in r.lines[2:]
    ]
    return header, rows


def test_e25_runs_prints_nine_columns_and_the_eighth_is_the_stores_no_outcome(syn_root: Path, three_root: Path) -> None:
    for root in (syn_root, three_root, LATTICE_ROOT):
        store = Store(root)
        r = run_cli(["--store", str(root), "runs"])
        assert r.code == 0, r.text
        # PF2: the table's columns are #, name, id, status, backend,
        # target, rows, rows without an outcome, created, newest first; the store's no_outcome
        # count is the "rows without an outcome" column and the row count the "rows" column.
        header, rows = runs_table(r)
        assert header == RUNS_HEADER
        assert header[7] == "rows without an outcome"
        names = run_names(root)
        assert sorted(row["id"] for row in rows) == sorted(store.runs())
        newest_first = sorted(store.runs(), key=lambda rid: store.manifest(rid).created_at, reverse=True)
        assert [row["id"] for row in rows] == newest_first
        for row in rows:
            assert row["name"] == names[row["id"]], row
            assert row["status"] == store.manifest(row["id"]).status, row
            # Counts carry thousands separators in text (rule 10).
            assert row["rows without an outcome"] == f"{store.tally(row['id']).no_outcome:,}", row
            assert row["rows"] == f"{store.count(row['id']):,}", row
            if root == LATTICE_ROOT:
                assert (row["rows"], row["rows without an outcome"]) == (f"{LATTICE_ROWS:,}", "0") == ("2,304", "0"), row


def test_e25_a_run_of_three_errored_rows_prints_three(three_root: Path) -> None:
    r = run_cli(["--store", str(three_root), "runs"])
    assert r.code == 0, r.text
    # PF2: the run is found by its id column in the table.
    _, rows = runs_table(r)
    assert len(rows) == 1
    fields = rows[0]
    assert fields["id"] == "three"
    assert fields["rows without an outcome"] == "3"
    assert fields["rows"] == "5"


def test_e26_every_errored_row_is_on_the_page_exactly_once(syn_serve_json: Served, syn_root: Path) -> None:
    parsed = strict_loads(syn_serve_json.result.out)
    store = Store(syn_root)
    cells = parsed["panels"][0]["cells"]
    holes = parsed["holes"]
    for arm, run_id in (("a", SYN_A), ("b", SYN_B)):
        in_cells = sum(c[f"no_outcome_{arm}"] for c in cells)
        in_holes = sum(h[f"no_outcome_{arm}"] for h in holes)
        assert in_cells > 0 and in_holes > 0, arm
        assert store.tally(run_id).no_outcome == in_cells + in_holes, arm
