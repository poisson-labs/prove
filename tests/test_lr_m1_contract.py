"""The lab release, module M1: the /1 promise, written down and tested. The frozen contract tests
for invariants S1 to S11 (Lab Release Spec section 2; LR-3 to LR-12 as ruled 2026-11-28).

What M1 promises, in one line: ``docs/stability.md`` names the keys a tool reads in
``poisson-prove.diff/1``, ``check/1``, ``sweep/1`` and ``runs/1``, with the words, the exit codes,
the version line, the same bytes and the options, and these tests read the page's own tables and
hold the commands to them. No test here calls a model, a cloud account or any paid service:
everything runs on the packaged mock and on the corpus's own rollouts.

**The corpus.** ``tests/fixtures/stability-0.5.0`` holds the documents Poisson Prove 0.5.0 printed
(the wheel from PyPI, in a virtualenv of its own), the stores they were printed from, and
``corpus.json``: each command's words and exit code. ``print_corpus.py`` there printed it once;
no test runs it. The tests copy the stores, run the same words with this build and compare.

**Readings, named here** (each a point read one way and lettered).

- (a) *The page's layout* (S1, LR-4). Under the ``##`` heading that says "named keys" there is one
  ``###`` heading per document with its schema id in backticks, and the first table under it has
  the columns ``Key``, ``Type`` and ``Present`` first. A key cell names its keys in backticks: a
  dot goes into an object, ``<event>`` stands for each key of the object, a name that starts with
  a dot is a sibling of the name before it, ``cell`` before the names means each item of
  ``by_event.<event>.cells``, and ``entry`` means each item of ``runs``. A cell that starts
  ``every`` and names another document's schema id takes that document's rows, but the names
  listed after it and the keys its own table gives.
- (b) *A type cell* is read up to its first colon, semicolon or opening bracket: ``string``,
  ``the string `X```, ``one of `a`, `b```, ``true or false``, ``whole number``, ``number``,
  ``list of strings``, ``list`` or ``object``, each with ``or null`` when null is allowed.
- (c) *A present cell* starts ``always`` (in every document, and for a key inside an object,
  whenever that object is there), ``only`` (optional: absent, or there with its type), or
  ``when `verdict` is `a` or `b``` (there for those verdict words, optional for any other).
- (d) *The interrupted document.* A command interrupted under ``--json`` prints its schema with
  the verdict ``stopped`` and no key but ``schema``, ``verdict``, ``sentence`` and ``next``, and
  exits 130; that is so of all four commands in 0.5.0. "Always" does not reach that document, and
  the page's words table gives ``stopped`` a row of its own for it.
- (e) *``diff --methods all``* nests one comparison under each method's name; ``schema``,
  ``verdict``, ``sentence`` and ``next`` are read at the top and every other named key under each
  method's name, but ``runs``, ``run_names``, ``cost`` and ``conversations``, which are at the
  top once (moved by LR-29 to LR-31, section 5.1 step 5 of the spec; M3's T5).
  ``method_chosen`` is in the one comparison Prove would have run by default.
- (f) *S3 and S11 as one read.* This build's document, cut down to the key paths 0.5.0's document
  had, is 0.5.0's document: the same keys in the same order, the same values, and the same bytes
  when it is printed the way the command prints. A key 0.5.0 did not print is ignored, so a later
  module's optional key moves nothing here. The bytes are compared where numpy, scipy, pandas
  and the machine's kind are the ones the corpus was printed with (LR-8 promises no more);
  anywhere else the values are compared, numbers to nine significant digits. A ``sweep/1``
  cannot be printed twice alike, so it is held to the key paths and their JSON types.
- (g) *The words are closed* (S4, LR-5). No list of the words exists in the code to compare, so
  "the lists in the code and on the page are equal" is read on what the code prints: over the
  corpus, the words this build prints for each document are exactly the page's list.
- (h) *The exit codes* (S5, LR-6). The page's table has one row per command and one column per
  code; a cell that starts ``never`` means the command never ends in that code.
- (i) *The same bytes* (S7, LR-8, LR-9): two processes with different ``PYTHONHASHSEED`` values,
  into a UTF-8 stdout and into an ASCII one. Each encoding is compared with itself.
- (j) *The docs and the CHANGELOG* are pinned by facts, not sentences.

**Seams with other modules.** The keys M2 to M5 add are not here; each joins the page's tables in
its own build and is then read by ``test_s2_*`` with no change to this file. The gate's refusal
as a document, and its verdict word ``refused``, is M4's. The Python names are in
``test_lr_m1_names.py``.

Amended 2026-12-05 (LR-33, LR-35; the gate's refusal as a document): ``sweep/1``'s closed list
gains ``refused``, the eleven keys of the refusal are named rows there when ``verdict`` is
``refused``, ``plan``, ``cost`` and ``design_mde`` are there in a refusal as in a plan, and two
refusals this build prints (``REFUSALS``, which 0.5.0 printed no document for) are read by
``test_s2_*`` and ``test_s4_*`` beside the corpus.

Amended 2026-12-06 (M5L-4; a trial's call that was made and failed, as a document):
``sweep/1``'s closed list gains ``failed``, and one ``failed`` document this build prints
(``FAILED``: ``sweep --try --json`` on a rollout that raises, exit 1, which 0.5.0 printed nothing
on stdout for) is read by ``test_s4_*`` beside the corpus and the refusals. Its ``call`` keys are
held against the page by ``test_lr_m5_one_conversation.py`` (O14, O16).

Amended 2026-12-08 (ruling of 2026-12-04 19:26; HS-1; HSA-5; the comparison's verdict counts rows by Holm
over both directions): ``test_s11_this_builds_document_cut_to_0_5_0s_keys_is_0_5_0s_document``
holds three keys apart from the rest. ``verdict_rule`` read ``holm`` in 0.5.0 and reads
``holm-one-sided`` now, and that is held. ``fragility`` and ``fragility_flips`` count flips under
the rule the verdict reads, so their values are not 0.5.0's; their JSON types are held. Every other
key is held as before.

**Suite.** The code suite. Every command runs as a child process.

**Invariant-to-test map**

| invariant | tests |
|---|---|
| S1 the page is the list | ``test_s1_*`` |
| S2 every named key, on real documents | ``test_s2_*`` |
| S3 nothing a 0.5.0 reader had is gone | ``test_s3_*`` (``sweep/1``), ``test_s11_*`` (the rest) |
| S4 the words are closed | ``test_s4_*`` |
| S5 the exit codes | ``test_s5_*`` |
| S6 the version line | ``test_s6_*`` |
| S7 the same bytes | ``test_s7_*`` |
| S8 ``seed_identity_match`` on a subset | ``test_s8_*`` |
| S9 ``design_mde`` in every plan | ``test_s9_*`` |
| S10 the options exist | ``test_s10_*`` |
| S11 nothing moved | ``test_s11_*`` |
| section 2.1, 2.12: the page's parts, the links, the CHANGELOG | ``test_the_page_*``, ``test_the_pages_that_*``, ``test_the_0_6_0_*`` |
"""

from __future__ import annotations

import fcntl
import importlib.metadata
import json
import math
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
DOCS = ROOT / "docs"
PAGE = DOCS / "stability.md"
CORPUS = Path(__file__).resolve().parent / "fixtures" / "stability-0.5.0"
INDEX: dict[str, Any] = json.loads((CORPUS / "corpus.json").read_text(encoding="utf-8"))
COMMANDS: dict[str, dict[str, Any]] = {entry["name"]: entry for entry in INDEX["commands"]}
#: The documents kept, by the command that printed them.
KEPT = [name for name, entry in COMMANDS.items() if entry["document"]]
#: The gate's refusals as documents (LR-33): printed by this build from the corpus's folder, each
#: exit 1. 0.5.0 printed nothing on stdout for them, so they are not in the corpus.
REFUSALS: dict[str, list[str]] = {
    "sweep-refused-paired": ["sweep", "prove.toml", "--dry-run", "--json", "--store", "no-runs", "--replicates", "20"],
    "sweep-refused-one-conversation": ["sweep", "one.toml", "--dry-run", "--json", "--store", "no-runs"],
}
#: Amended 2026-12-06 (M5L-4): a trial whose call was made and failed, as a document, printed by
#: this build from the corpus's folder, exit 1. 0.5.0 printed nothing on stdout for it.
FAILED: dict[str, list[str]] = {
    "sweep-try-failed": [
        "sweep", "listing.toml", "--try", "--yes", "--json", "--store", "no-runs", "--max-mde", "1", "--target", "stability_targets:rollout_raises",
    ],
}
SWEEPS = [name for name in KEPT if COMMANDS[name]["argv"][0] == "sweep"]
READS = [name for name in KEPT if COMMANDS[name]["argv"][0] != "sweep"]

DIFF, CHECK, SWEEP, RUNS = (f"poisson-prove.{verb}/1" for verb in ("diff", "check", "sweep", "runs"))
SCHEMAS = {"diff": DIFF, "check": CHECK, "sweep": SWEEP, "runs": RUNS}
ENVELOPE = ("schema", "verdict", "sentence", "next")
METHODS = ("fisher_bh", "mcnemar_bh", "logrank_bh")
#: The keys ``diff --methods all`` holds once, at the top, beside the methods (reading (e)).
BESIDE_METHODS = ("runs", "run_names", "cost", "conversations")
TICK = re.compile(r"`([^`]+)`")


# ---------- the page, read ----------


def page() -> str:
    assert PAGE.is_file(), "docs/stability.md does not exist"
    return PAGE.read_text(encoding="utf-8")


def section(text: str, phrase: str, level: int = 2) -> str:
    """The body under the first heading of ``level`` whose text holds ``phrase``, up to the next
    heading of that level or above."""
    lines = text.splitlines()
    marks = "#" * level + " "
    for at, line in enumerate(lines):
        if line.startswith(marks) and phrase.lower() in line.lower():
            body: list[str] = []
            for later in lines[at + 1 :]:
                found = re.match(r"(#+) ", later)
                if found and len(found.group(1)) <= level:
                    break
                body.append(later)
            return "\n".join(body)
    raise AssertionError(f"docs/stability.md has no {marks.strip()} heading that says {phrase!r}")


def tables(text: str) -> list[list[list[str]]]:
    """Every Markdown table of ``text``: its rows as cells, the header first, the rule line left
    out."""
    out: list[list[list[str]]] = []
    current: list[list[str]] | None = None
    for line in [*text.splitlines(), ""]:
        if line.lstrip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if current is None:
                current = []
                out.append(current)
            if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                current.append(cells)
        else:
            current = None
    return out


@dataclass(frozen=True)
class Kind:
    """A type cell, read: its name, the words when it is a closed list, and whether null is
    allowed."""

    name: str
    words: tuple[str, ...] = ()
    null: bool = False

    def holds(self, value: object) -> bool:
        if value is None:
            return self.null
        if self.name == "word":
            return isinstance(value, str) and value in self.words
        if self.name == "bool":
            return isinstance(value, bool)
        if self.name == "int":
            return isinstance(value, int) and not isinstance(value, bool)
        if self.name == "number":
            return isinstance(value, int | float) and not isinstance(value, bool)
        if self.name == "strings":
            return isinstance(value, list) and all(isinstance(item, str) for item in value)
        if self.name == "list":
            return isinstance(value, list)
        if self.name == "object":
            return isinstance(value, dict)
        return isinstance(value, str)


_STARTS = (
    ("true or false", "bool"), ("whole number", "int"), ("number", "number"), ("list of strings", "strings"),
    ("list", "list"), ("object", "object"), ("string", "string"),
)


def read_type(cell: str) -> Kind | None:
    """Reading (b)."""
    phrase = re.split(r"[:;(]", cell, maxsplit=1)[0].strip()
    null = re.search(r"\bor null\b", phrase) is not None
    if phrase.startswith(("one of", "the string")):
        words = tuple(TICK.findall(phrase))
        return Kind("word", words, null) if words else None
    for start, name in _STARTS:
        if phrase.startswith(start):
            return Kind(name, (), null)
    return None


@dataclass(frozen=True)
class When:
    """A present cell, read: ``always``, ``only``, or ``verdict`` with its words."""

    name: str
    verdicts: tuple[str, ...] = ()

    def required(self, verdict: object) -> bool:
        return self.name == "always" or (self.name == "verdict" and verdict in self.verdicts)


def read_present(cell: str) -> When | None:
    """Reading (c)."""
    if cell.startswith("always"):
        return When("always")
    if cell.startswith("only"):
        return When("only")
    found = re.match(r"when `verdict` is ((?:`[^`]+`(?:, or |, | or )?)+)", cell)
    return When("verdict", tuple(TICK.findall(found.group(1)))) if found else None


Path_ = tuple[str, ...]
Rows = dict[Path_, tuple[Kind, When]]
_CELL: Path_ = ("by_event", "*", "cells", "[]")
_ENTRY: Path_ = ("runs", "[]")


def read_keys(cell: str) -> list[Path_]:
    """Reading (a): the key paths a key cell names. ``*`` is each key of an object, ``[]`` each
    item of a list."""
    prefix: Path_ = _CELL if cell.startswith("cell ") else _ENTRY if cell.startswith("entry ") else ()
    paths: list[Path_] = []
    for name in TICK.findall(cell):
        if name.startswith(".") and paths:
            paths.append((*paths[-1][:-1], name[1:]))
        else:
            paths.append((*prefix, *("*" if part.startswith("<") else part for part in name.split("."))))
    return paths


def shown(path: Path_) -> str:
    return ".".join("<event>" if part == "*" else part for part in path).replace(".[]", "[]")


def read_rows(lines: Sequence[Sequence[str]], other: Callable[[str], Rows], where: str) -> Rows:
    """The rows of one key table, as reading (a) reads them; a row that cannot be read fails by
    its key cell."""
    assert lines and [cell.lower() for cell in lines[0][:3]] == ["key", "type", "present"], (where, lines[:1])
    rows: Rows = {}
    taken: list[tuple[Rows, set[str]]] = []
    unreadable: list[str] = []
    for line in lines[1:]:
        key, kind, present = line[0], line[1], line[2]
        if key.startswith("every "):
            names = TICK.findall(key)
            assert names and names[0] in SCHEMAS.values(), (where, key)
            taken.append((other(names[0]), set(names[1:])))
            continue
        read, when, paths = read_type(kind), read_present(present), read_keys(key)
        if read is None or when is None or not paths:
            unreadable.append(f"{where}: {key} | {kind} | {present}")
            continue
        for path in paths:
            rows[path] = (read, when)
    assert not unreadable, unreadable
    for theirs, left_out in taken:
        for path, row in theirs.items():
            if path not in rows and shown(path) not in left_out:
                rows[path] = row
    return rows


def key_table(schema: str) -> list[list[str]]:
    under = section(section(page(), "named keys"), f"`{schema}`", level=3)
    found = tables(under)
    assert found, f"no table under the heading for {schema}"
    return found[0]


def page_rows(schema: str) -> Rows:
    return read_rows(key_table(schema), page_rows, f"docs/stability.md, {schema}")


# ---------- what the spec's tables say, as measured on 0.5.0 (section 2.2, 2.11) ----------

#: Section 2.2's rows in the page's own layout. A row here must be on the page with this type and
#: this presence; the page may name more.
NAMED: dict[str, list[tuple[str, str, str]]] = {
    DIFF: [
        ("`schema`", "the string `poisson-prove.diff/1`", "always"),
        ("`verdict`", "one of `safer`, `worse`, `trade`, `no significant change`, `too small to tell`, `higher`, `lower`, `mixed`", "always"),
        ("`sentence`", "string", "always"),
        ("`next`", "list of strings", "always"),
        ("`method`", "one of `fisher_bh`, `mcnemar_bh`, `logrank_bh`", "always"),
        ("`q`", "number", "always"),
        ("`seed_identity_match`", "true or false", "always"),
        ("`unpaired_analysis`", "true or false", "always"),
        ("`events`", "list of strings", "always"),
        ("`left_out`", "list of strings", "only when an outcome was left out"),
        ("`by_event`", "object", "always"),
        ("`by_event.<event>.kind`", "one of `failure`, `success`, or null", "always"),
        ("`by_event.<event>.n_safer`, `.n_worse`", "whole number, or null when `kind` is null", "always"),
        ("`by_event.<event>.n_unchanged`, `.n_higher`, `.n_lower`", "whole number", "always"),
        ("`by_event.<event>.max_mde_unchanged`", "number or null", "always"),
        ("`by_event.<event>.cells`", "list", "always"),
        ("cell `config`", "object", "always"),
        ("cell `config_hash`", "string", "always"),
        ("cell `verdict`", "one of `worse`, `safer`, `higher`, `lower`, `unchanged`", "always"),
        ("cell `n_a`, `n_b`, `events_a`, `events_b`", "whole number", "always"),
        ("cell `rate_a`, `rate_b`", "number", "always"),
        ("cell `q`, `p`", "number or null", "always"),
        ("cell `ci_lo`, `ci_hi`, `ci_level`", "number or null", "always"),
        ("cell `mde`, `mde_rise`, `mde_fall`", "number or null", "always"),
        ("cell `mde_rise_note`, `mde_fall_note`", "string or null", "always"),
    ],
    CHECK: [
        ("`schema`", "the string `poisson-prove.check/1`", "always"),
        ("`verdict`", "one of `passed`, `failed`", "always"),
        ("`sentence`", "string", "always"),
        ("`passed`", "true or false", "always"),
        ("`fail_on`", "one of `worse`, `any`, `higher`, `lower`", "always"),
        ("every `poisson-prove.diff/1` key above but `left_out`", "", ""),
    ],
    SWEEP: [
        ("`schema`", "the string `poisson-prove.sweep/1`", "always"),
        # Amended 2026-12-06 (M5A2-1): a failed call prints a document; its verdict is `failed`.
        ("`verdict`", "one of `plan`, `done`, `stopped`, `ok`, `refused`, `failed`", "always"),
        ("`sentence`", "string", "always"),
        ("`next`", "list of strings", "always"),
        # Amended 2026-12-14: a sweep that stops or fails after work started prints one document, and
        # every refused dry run prints `refused` with its `reason`. So the run's keys are there once
        # the run was written, the plan's keys once the plan was made and not in every refusal, and
        # the gate's own keys only in the refusal that is the gate's. The rows this moves: `run_id`,
        # `plan`, `cost`, `design_mde`, `stopped_by`, `reason` and the gate's nine; the rows it adds:
        # `signal`, `outcomes`, `call`, `run_salt` and `target_file`.
        ("`run_id`, `run_name`", "string", "when `verdict` is `plan` or `done`, and in a sweep stopped or failed after its run was written"),
        ("`plan`", "object", "when `verdict` is `plan`, `done` or a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made"),
        ("`plan.rollouts`, `.cells`, `.replicates`", "whole number", "always"),
        ("`plan.backend`", "one of `local`, `modal`, `cloud`", "always"),
        ("`plan.target`", "string", "always"),
        ("`plan.cost`", "string", "always"),
        ("`plan.lines`", "list of strings", "always"),
        ("`cost`", "object", "when `verdict` is `plan`, `done` or a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made"),
        ("`cost.compute_usd`, `.agent_usd_per_rollout`, `.agent_usd`, `.total_usd`, `.cap_usd`", "number or null", "always"),
        ("`cost.agent_basis`", "string or null", "always"),
        ("`design_mde`", "object", "when `verdict` is `plan`, `done` or a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made"),
        ("`design_mde.mde`", "number or null", "always"),
        ("`design_mde.base_rate`, `.level`, `.q`, `.power`", "number", "always"),
        ("`design_mde.direction`", "one of `rise`, `fall`", "always"),
        ("`design_mde.test`", "one of `fisher`, `mcnemar`", "always"),
        ("`design_mde.family`, `.conditions`, `.events`", "whole number", "always"),
        ("`design_mde.flaggable`", "true or false", "always"),
        ("`design_paired`", "object", "only in a sweep that is neither paired nor a resume"),
        ("`status`", "one of `partial`, `complete`", "when `verdict` is `done`"),
        ("`rows`, `with_outcome`, `no_outcome`, `timed_out`", "whole number", "when `verdict` is `done`"),
        ("`wall_time_s`", "number", "when `verdict` is `done`"),
        ("`stopped_by`", "one of `max_rollouts`, `first_batch_errored`, `stop_cost`, `error`, `interrupt`, or null; the list may gain a word within `/1`", "when `verdict` is `done`, and in a sweep stopped or failed after work started"),
        ("`signal`", "one of `SIGINT`, `SIGTERM`, `SIGHUP`", "only when `stopped_by` is `interrupt` and a signal caused it"),
        ("`outcomes`", "object", "when `verdict` is `done`, and in a sweep stopped or failed after its run was written"),
        ("`try`", "object", "when `verdict` is `ok`"),
        ("`call`", "object", "when `verdict` is `failed` with `--try`"),
        ("`run_salt`", "string", "when `verdict` is `plan`, `done` or a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made"),
        ("`target_file`", "string or null", "when `verdict` is `plan`, `done` or a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made"),
        ("`reason`", "one of `underpowered`, `store`, `spec`, `option`, `run`, `target`, `setup`, `cost`: which refusal this is; the list may gain a word within `/1`", "when `verdict` is `refused`"),
        ("`reading`", "one of `fisher`, `mcnemar`", "only when `reason` is `underpowered`"),
        ("`mde`", "number or null", "only when `reason` is `underpowered`"),
        ("`accepted`", "number", "only when `reason` is `underpowered`"),
        ("`replicates`", "whole number", "only when `reason` is `underpowered`"),
        ("`replicates_needed`", "whole number or null", "only when `reason` is `underpowered`"),
        ("`offered`", "number or null", "only when `reason` is `underpowered`"),
        ("`most_conditions`", "whole number or null", "only when `reason` is `underpowered`"),
        ("`earlier_run`, `earlier_run_name`", "string or null", "only when `reason` is `underpowered`"),
        ("`earlier_replicates`", "whole number or null", "only when `reason` is `underpowered`"),
    ],
    RUNS: [
        ("`schema`", "the string `poisson-prove.runs/1`", "always"),
        ("`verdict`", "one of `ok`", "always"),
        ("`sentence`, `store`", "string", "always"),
        ("`next`", "list of strings", "always"),
        ("`runs`", "list", "always"),
        ("entry `run_id`, `run_name`", "string", "always"),
        ("entry `number`", "whole number, or null for a partial run", "always"),
        ("entry `status`", "one of `partial`, `complete`", "always"),
        ("entry `stopped_by`", "string", "only for a run whose manifest records why it stopped"),
        ("entry `backend`", "one of `local`, `modal`, `cloud`", "always"),
        ("entry `target_id`, `t_unit`", "string", "always"),
        ("entry `note`", "string", "only for a run with a note"),
        ("entry `rows`, `no_outcome`", "whole number", "always"),
        ("entry `created_at`", "string", "always"),
        ("entry `poisson_prove_version`", "string", "always"),
    ],
}

#: Four keys the lab's dashboard reads from ``diff/1`` that section 2.2 does not name (found in
#: ``poisson-labs`` at main 9eaeea1: ``dashboard/pages.js`` lines 52 to 58 and 552), each printed
#: by 0.5.0 in every comparison of the corpus. Named on the page with the rest.
NAMED[DIFF] += [
    ("`method_chosen`", "string", "only in the comparison Prove would run by default"),
    ("`n_tests`", "whole number", "always"),
    ("`interval_level`", "number", "always"),
    ("`by_event.<event>.max_mde`", "number or null", "always"),
]


def named_rows(schema: str) -> Rows:
    return read_rows([["Key", "Type", "Present"], *map(list, NAMED[schema])], named_rows, f"NAMED, {schema}")


#: Section 2.3, with reading (d)'s row.
WORDS: dict[str, tuple[str, ...]] = {
    DIFF: ("safer", "worse", "trade", "no significant change", "too small to tell", "higher", "lower", "mixed"),
    CHECK: ("passed", "failed"),
    # Amended 2026-12-06 (M5L-4): ``failed``, a trial's call that was made and failed.
    SWEEP: ("plan", "done", "stopped", "ok", "refused", "failed"),
    RUNS: ("ok",),
    "cell": ("worse", "safer", "higher", "lower", "unchanged"),
    "interrupted": ("stopped",),
}

#: Section 2.4: the codes each command ends in.
CODES: dict[str, tuple[int, ...]] = {
    "sweep": (0, 1, 2, 3, 130),
    "diff": (0, 1, 2, 3, 130),
    "check": (0, 1, 2, 3, 4, 130),
    "runs": (0, 1, 2, 3, 130),
}
ALL_CODES = (0, 1, 2, 3, 4, 130)

_EVERY = ("--json", "--store", "--plain")
#: Section 2.7: the options a reader passes, as each command's help names them.
OPTIONS: dict[str, tuple[str, ...]] = {
    # Amended 2026-12-14: the page lists where a sweep runs and how a stopped one is continued,
    # `--backend` and `--resume`.
    "sweep": (
        *_EVERY, "SPEC.toml", "--target", "--replicates", "--dry-run", "--yes", "--name", "--note", "--pair-with",
        "--salt", "--max-mde", "--max-cost", "--max-rollouts", "--try", "--backend", "--resume",
    ),
    "diff": (*_EVERY, "RUN", "--event", "--method", "--q"),
    "check": (*_EVERY, "RUN", "--event", "--method", "--q", "--fail-on"),
    "runs": _EVERY,
    # Amended 2026-12-14: the page lists the options a reader of `serve --json` passes, in a row
    # of `serve`'s own.
    "serve": ("RUN", "--json", "--store", "--event", "--x", "--method"),
}

#: Section 2.9, S9: the keys of ``design_mde`` and of ``design_paired``.
DESIGN_KEYS = ("mde", "base_rate", "direction", "test", "level", "family", "conditions", "events", "q", "power", "flaggable")


# ---------- running the build ----------


@dataclass(frozen=True)
class Ran:
    code: int
    out: bytes
    err: str

    @property
    def doc(self) -> dict[str, Any]:
        return strict(self.out)


def strict(raw: bytes) -> dict[str, Any]:
    def refuse(word: str) -> Any:
        raise AssertionError(f"{word} in a strict JSON document")

    document = json.loads(raw.decode("utf-8"), parse_constant=refuse)
    assert isinstance(document, dict), raw[:200]
    return document


def child_env(home: Path, *paths: Path, **more: str) -> dict[str, str]:
    drop = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "PYTHONWARNINGS", "CI", "BROWSER", "PYTHONUNBUFFERED", "PYTHONHASHSEED")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    home.mkdir(parents=True, exist_ok=True)
    env.update(PYTHONPATH=os.pathsep.join([str(SRC), *map(str, paths)]), HOME=str(home), **INDEX["env"])
    env.update(more)
    return env


def prove(work: Path, *argv: str, prelude: str | None = None, **more: str) -> Ran:
    """One command in a process of its own, run in ``work`` the way the corpus was printed: its
    stdout as bytes. With ``prelude``, the command's own entry point after ``prelude`` ran."""
    if prelude is None:
        words = [sys.executable, "-m", "poisson_prove", *argv]
    else:
        script = prelude + "\nimport sys\nfrom poisson_prove.cli import main\nsys.exit(main(sys.argv[1:]))\n"
        words = [sys.executable, "-c", script, *argv]
    done = subprocess.run(
        words, cwd=work, env=child_env(work.parent / "home", work, **more), stdin=subprocess.DEVNULL,
        capture_output=True, timeout=600, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )
    return Ran(done.returncode, done.stdout, done.stderr.decode("utf-8", "replace"))


def work_copy(into: Path) -> Path:
    """The corpus's folder as the commands found it: the specs, the rollouts, the stores, and the
    empty folder ``runs`` listed."""
    work = shutil.copytree(CORPUS / "work", into / "work", ignore=shutil.ignore_patterns("__pycache__"))
    (work / "empty-runs").mkdir()
    return Path(work)


def _replay(staging: Path) -> None:
    """Every command of the corpus, run again by this build: the ones that only read side by side
    in one copy of the stores, the sweeps one after another in a second copy whose list store
    starts empty, as it did."""
    reads, sweeps = work_copy(staging / "reads"), work_copy(staging / "sweeps")
    shutil.rmtree(sweeps / "listing-runs")

    def keep(name: str, ran: Ran) -> None:
        (staging / f"{name}.out").write_bytes(ran.out)
        (staging / f"{name}.code").write_text(f"{ran.code}\n{ran.err}", encoding="utf-8")

    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, ran in zip(READS, pool.map(lambda name: prove(reads, *COMMANDS[name]["argv"]), READS), strict=True):
            keep(name, ran)
    for name, entry in COMMANDS.items():
        if entry["argv"][0] == "sweep":
            keep(name, prove(sweeps, *entry["argv"]))
    for name, argv in REFUSALS.items():
        keep(name, prove(reads, *argv))
    # Amended 2026-12-06 (M5L-4).
    for name, argv in FAILED.items():
        keep(name, prove(reads, *argv))


def _shared(factory: pytest.TempPathFactory, name: str, build: Callable[[Path], None]) -> Path:
    """A folder built once per test session and shared between xdist workers: the first worker
    to ask builds it, and the others wait for it and use it."""
    base = factory.getbasetemp()
    root = base.parent if base.name.startswith("popen-gw") else base
    final = root / f"lr-m1-{name}"
    with (root / f".lr-m1-{name}.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not final.is_dir():
            staging = Path(tempfile.mkdtemp(prefix=f".lr-m1-{name}-", dir=root))
            build(staging)
            os.rename(staging, final)
    return final


@pytest.fixture(scope="session")
def replayed(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], Ran]:
    folder = _shared(tmp_path_factory, "replay", _replay)

    def of(name: str) -> Ran:
        code, _, err = (folder / f"{name}.code").read_text(encoding="utf-8").partition("\n")
        return Ran(int(code), (folder / f"{name}.out").read_bytes(), err)

    return of


@pytest.fixture
def work(tmp_path: Path) -> Path:
    return work_copy(tmp_path)


def printed_by_050(name: str) -> bytes:
    return (CORPUS / COMMANDS[name]["document"]).read_bytes()


def as_printed(document: Mapping[str, Any]) -> bytes:
    """A document the way every command prints it into a UTF-8 stdout."""
    return (json.dumps(document, indent=2, allow_nan=False, ensure_ascii=False) + "\n").encode("utf-8")


# ---------- a document against the page ----------


def interrupted(document: Mapping[str, Any]) -> bool:
    """Reading (d)."""
    return document.get("verdict") == "stopped" and set(document) == set(ENVELOPE)


#: The keys a sweep stopped after its run was written carries beside the four.
STOPPED_SWEEP = (
    "run_id", "run_name", "plan", "cost", "run_salt", "target_file", "design_mde", "status", "rows", "with_outcome",
    "no_outcome", "timed_out", "wall_time_s", "stopped_by", "outcomes",
)


def interrupted_sweep(document: Mapping[str, Any]) -> bool:
    """A sweep interrupted after its run was written, by a rollout that raised ``KeyboardInterrupt``
    itself: the keys of a stopped sweep, ``stopped_by`` ``interrupt``, the run partial, and no
    ``signal``, since none was sent."""
    return (
        document.get("verdict") == "stopped"
        and set(ENVELOPE) | set(STOPPED_SWEEP) <= set(document)
        and (document["stopped_by"], document["status"]) == ("interrupt", "partial")
        and not {"signal", "call"} & set(document)
    )


def holders(document: Any, path: Path_) -> Iterator[Any]:
    """Each object the last part of ``path`` is a key of; none where an object on the way is not
    there."""
    found = [document]
    for part in path[:-1]:
        nxt: list[Any] = []
        for item in found:
            if part == "*" and isinstance(item, dict):
                nxt += list(item.values())
            elif part == "[]" and isinstance(item, list):
                nxt += item
            elif isinstance(item, dict) and part in item:
                nxt.append(item[part])
        found = nxt
    yield from (item for item in found if isinstance(item, dict))


def problems(document: Mapping[str, Any], rows: Rows) -> list[str]:
    """Where ``document`` is not what ``rows`` say: a key that must be there and is not, or a
    value that is not of its row's type. Readings (c), (d) and (e)."""
    out: list[str] = []
    nested = [document[m] for m in METHODS if isinstance(document.get(m), dict)] if "method" not in document else []
    for path, (kind, when) in rows.items():
        top = len(path) == 1 and path[0] in ENVELOPE
        if interrupted(document) and not top:
            continue
        # Moved by LR-29, LR-30 and LR-31 (section 5.1 step 5; M3's T5): the two runs, their
        # names, their price and the conversations are at the top beside the methods.
        for part in [document] if top or path[0] in BESIDE_METHODS or not nested else nested:
            for holder in holders(part, path):
                if path[-1] not in holder:
                    if when.required(document.get("verdict")):
                        out.append(f"{shown(path)} is not there")
                elif not kind.holds(holder[path[-1]]):
                    out.append(f"{shown(path)} is {holder[path[-1]]!r}, which is not {kind}")
    return out


def json_type(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    return {str: "string", list: "list", dict: "object"}[type(value)]


def gone(old: Any, new: Any, rows: Rows, at: Path_ = ()) -> list[str]:
    """S3: the key paths of ``old`` that ``new`` lacks or holds with another JSON type. A null on
    one side only passes where the page's row allows null."""
    kind_old, kind_new = json_type(old), json_type(new)
    if kind_old != kind_new:
        allowed = "null" in (kind_old, kind_new) and any(
            row[0].null for path, row in rows.items() if len(path) == len(at) and all(p in ("*", a) for p, a in zip(path, at, strict=True))
        )
        return [] if allowed else [f"{shown(at)} was {kind_old} and is {kind_new}"]
    if isinstance(old, dict):
        out = [f"{shown((*at, key))} is gone" for key in old if key not in new]
        for key in old:
            if key in new:
                out += gone(old[key], new[key], rows, (*at, key))
        return out
    if isinstance(old, list):
        return [line for a, b in zip(old, new, strict=False) for line in gone(a, b, rows, (*at, "[]"))]
    return []


def cut_to(new: Any, old: Any) -> Any:
    """Reading (f): ``new`` with every key ``old`` does not have taken out, in ``new``'s order."""
    if isinstance(old, dict) and isinstance(new, dict):
        return {key: cut_to(value, old[key]) for key, value in new.items() if key in old}
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [cut_to(b, a) for a, b in zip(old, new, strict=True)]
    return new


def differences(old: Any, new: Any, at: str = "") -> list[str]:
    """Where two documents differ as values: keys and their order, and every value, a number to
    nine significant digits."""
    if isinstance(old, dict) and isinstance(new, dict):
        if list(old) != list(new):
            return [f"{at or 'the document'}: keys {list(new)} for {list(old)}"]
        return [line for key in old for line in differences(old[key], new[key], f"{at}.{key}" if at else key)]
    if isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            return [f"{at}: {len(new)} items for {len(old)}"]
        return [line for i, (a, b) in enumerate(zip(old, new, strict=True)) for line in differences(a, b, f"{at}[{i}]")]
    if isinstance(old, float) and isinstance(new, float):
        return [] if math.isclose(old, new, rel_tol=1e-9, abs_tol=1e-12) else [f"{at}: {new!r} for {old!r}"]
    return [] if type(old) is type(new) and old == new else [f"{at}: {new!r} for {old!r}"]


VERDICT_RULE_0_5_0, VERDICT_RULE = "holm", "holm-one-sided"
FOLLOW_THE_VERDICTS_RULE = ("fragility", "fragility_flips")


def apart_from_the_verdicts_rule(document: Any, rule: str) -> Any:
    """``document`` without the keys the verdict's rule moves, at any depth: wherever it carries
    ``verdict_rule`` the value must be ``rule``, and ``fragility`` must be a whole number or null and
    ``fragility_flips`` a list; the three are then taken out."""
    if isinstance(document, list):
        return [apart_from_the_verdicts_rule(item, rule) for item in document]
    if not isinstance(document, dict):
        return document
    if "verdict_rule" in document:
        assert document["verdict_rule"] == rule, document["verdict_rule"]
        assert document["fragility"] is None or type(document["fragility"]) is int, document["fragility"]
        assert isinstance(document["fragility_flips"], list)
    held = ("verdict_rule", *FOLLOW_THE_VERDICTS_RULE)
    return {key: apart_from_the_verdicts_rule(value, rule) for key, value in document.items() if key not in held}


def apart_from_the_unchanged_limit(old: Any, cut: Any, printed: Any) -> tuple[Any, Any]:
    """From 0.7.2 an event's ``max_mde_unchanged`` reads every condition that did not move; 0.5.0
    read only those whose ``mde`` is a number. Wherever a ``by_event`` sits, for each event of
    ``printed`` with an unchanged condition whose ``mde`` is null: the new value must be null
    exactly when one of them has no limit in either direction (and ``n_unchanged_without_limit``
    counts those), else a number at or above 0.5.0's, on an unchanged condition; the two keys are
    then taken out of both documents. Every other event is held whole."""
    if not isinstance(printed, dict):
        return old, cut
    old, cut = dict(old), dict(cut)
    for key, value in printed.items():
        if key != "by_event":
            if isinstance(value, dict) and key in old and key in cut:
                old[key], cut[key] = apart_from_the_unchanged_limit(old[key], cut[key], value)
            continue
        old[key], cut[key] = dict(old[key]), dict(cut[key])
        for name, event in value.items():
            unchanged = [c for c in event["cells"] if c["verdict"] == "unchanged"]
            neither = [c["config_hash"] for c in unchanged if c["mde_rise"] is None and c["mde_fall"] is None]
            assert event["n_unchanged_without_limit"] == len(neither) and type(event["n_unchanged_without_limit"]) is int, name
            if all(c["mde"] is not None for c in unchanged):
                continue
            was, now = old[key][name]["max_mde_unchanged"], event["max_mde_unchanged"]
            if neither:
                assert now is None and event["max_mde_unchanged_cell"] == neither[0], name
            else:
                assert isinstance(now, float) and (was is None or now >= was), (name, was, now)
                assert event["max_mde_unchanged_cell"] in {c["config_hash"] for c in unchanged}, name
            held = ("max_mde_unchanged", "max_mde_unchanged_cell")
            for document in (old, cut):
                document[key][name] = {k: v for k, v in document[key][name].items() if k not in held}
    return old, cut


NOT_COUNTED = "; flagged, but not surely enough to count: "


def apart_from_the_gates_counts(cut: Any, printed: Any) -> Any:
    """From 0.7.5 a check's sentence counts the changes the gate read, those that hold at the
    family-wise level, and says after them how many more were flagged; 0.5.0's counted every flag.
    The sentence of ``cut`` with the counts put back as 0.5.0 gave them: each count printed must be
    the number of ``printed``'s rows that count, the clause must name exactly the rest, and every
    other word is held."""
    if not isinstance(printed, dict) or printed.get("schema") != CHECK:
        return cut
    sentence, apart = cut["sentence"], []
    for name, event in printed["by_event"].items():
        ways, key = (("worse", "safer"), "verdict") if event["kind"] else (("higher", "lower"), "direction")
        flagged = {way: [c for c in event["cells"] if c[key] == way] for way in ways}
        counted = {way: sum(bool(c["holm_one_sided"]) for c in rows) for way, rows in flagged.items()}
        now, was = (
            f"{name}: " + ", ".join(f"{n[way]} {way}" for way in ways) + f" in {len(event['cells'])} conditions"
            for n in (counted, {way: len(rows) for way, rows in flagged.items()})
        )
        assert sentence.count(now) == 1, (now, sentence)
        sentence = sentence.replace(now, was)
        rest = [f"{len(rows) - counted[way]} {way}" for way, rows in flagged.items() if len(rows) > counted[way]]
        apart += [f"{name} {' and '.join(rest)}"] if rest else []
    clause = NOT_COUNTED + ", ".join(apart) if apart else ""
    assert sentence.count(NOT_COUNTED) == bool(apart) and clause in sentence, sentence
    return {**cut, "sentence": sentence.replace(clause, "")}


def apart_from_the_marked_flags(cut: Any, printed: Any) -> Any:
    """From 0.7.5 ``headline`` says beside an event's flagged conditions how many of them count, where
    those are fewer. ``cut`` with that taken out of its headline, and out of the one under each
    method's name: the mark must be there exactly where the two differ, with the counts of
    ``printed``'s rows, and every other word is held."""
    if not isinstance(cut, dict) or not isinstance(printed, dict):
        return cut
    if "headline" not in cut or "by_event" not in printed:
        nested = {k: v for k, v in printed.items() if isinstance(v, dict) and "headline" in v and k in cut}
        return {**cut, **{k: apart_from_the_marked_flags(cut[k], v) for k, v in nested.items()}}
    line, marks = cut["headline"], 0
    for name, event in printed["by_event"].items():
        ways, key = (("safer", "worse"), "verdict") if event["kind"] else (("lower", "higher"), "direction")
        rows = {way: [c for c in event["cells"] if c[key] == way] for way in ways}
        flagged = ", ".join(f"{len(rows[way])} {way}" for way in ways)
        counted = ", ".join(f"{sum(bool(c['holm_one_sided']) for c in rows[way])} {way}" for way in ways)
        if flagged != counted:
            marked = f"{name}: {flagged} flagged ({counted} counted)"
            assert line.count(marked) == 1, (marked, line)
            line, marks = line.replace(marked, f"{name}: {flagged}"), marks + 1
    assert cut["headline"].count("flagged") == marks and "flagged" not in line, cut["headline"]
    return {**cut, "headline": line}


def apart_from_the_default_group_limit(cut: Any, name: str) -> Any:
    """Since 0.7.5 a grouping refused under the default ``--max-group-mde`` says that 0.2 is the most
    accepted by default, where it said "you accepted" to a person who typed no limit. ``cut`` with
    0.5.0's words put back: the new ones must be on every such refusal, once each, and nothing else moves."""
    tree = cut.get("tree") if isinstance(cut, dict) else None
    if tree is None:
        return cut
    assert not any(word.startswith("--max-group-mde") for word in COMMANDS[name]["argv"]), name
    now, was, refused = ", and the most accepted by default is ", ", and you accepted ", []
    for rung in tree["grouping"]["refused"]:
        assert rung["detail"].count(now) == (rung["reason"] == "underpowered") and was not in rung["detail"], rung
        refused.append({**rung, "detail": rung["detail"].replace(now, was)})
    return {**cut, "tree": {**tree, "grouping": {**tree["grouping"], "refused": refused}}}


def same_install() -> bool:
    """Whether the bytes can be held to 0.5.0's: the machine's kind and the numeric libraries
    are the ones the corpus was printed with (reading (f))."""
    by = INDEX["printed_by"]
    here = {dist: importlib.metadata.version(dist) for dist in ("numpy", "scipy", "pandas")}
    return (platform.system(), platform.machine()) == (by["system"], by["machine"]) and all(here[d] == by[d] for d in here)


# ---------- S1: the page is the list ----------


@pytest.mark.parametrize("schema", list(NAMED))
def test_s1_the_page_names_every_key_of_the_spec_with_its_type_and_when_it_is_present(schema: str) -> None:
    """S1, LR-4, reading (a): each document has its table on the page, every row of it can be
    read, and every key section 2.2 names is a row with that type and that presence."""
    on_page, wanted = page_rows(schema), named_rows(schema)
    missing = [shown(path) for path in wanted if path not in on_page]
    assert not missing, missing
    moved = {shown(path): (on_page[path], row) for path, row in wanted.items() if on_page[path] != row}
    assert not moved, moved


def test_s1_a_key_the_page_names_that_a_document_lacks_or_types_otherwise_fails_by_its_name() -> None:
    """S1: the tests read the page. One row, read from a table laid out as the page's is, is held
    against a real 0.5.0 document: right as written, wrong by name when its type or its presence
    is changed."""
    document = strict(printed_by_050("diff-quickstart"))

    def held(key: str, kind: str, present: str) -> list[str]:
        return problems(document, read_rows([["Key", "Type", "Present"], [key, kind, present]], page_rows, "a row"))

    assert held("cell `n_a`, `n_b`", "whole number", "always") == []
    assert held("`by_event.<event>.kind`", "one of `failure`, `success`, or null", "always") == []
    assert any(line.startswith("by_event.<event>.cells[].n_b ") for line in held("cell `n_a`, `.n_b`", "string", "always"))
    assert held("`by_event.<event>.kind`", "one of `success`, or null", "always") != []
    assert held("`note_a`", "string", "always") == ["note_a is not there"]
    assert held("`note_a`", "string", "only for a run with a note") == []
    assert held("`note_a`", "string", "when `verdict` is `safer`") == []
    assert held("`note_a`", "string", "when `verdict` is `safer` or `trade`") == ["note_a is not there"]
    assert held("`q`", "whole number", "always") != []
    assert held("`events`", "list of strings: in the order compared", "always") == []


# ---------- S2: every named key, on real documents ----------


@pytest.mark.parametrize("name", [*KEPT, *REFUSALS])
def test_s2_every_key_the_page_names_is_in_this_builds_document_with_its_type(name: str, replayed: Callable[[str], Ran]) -> None:
    """S2: over the corpus's commands, run by this build, every key the page calls always there
    is there with its type, and every optional key is absent or has its type. ``schema``,
    ``verdict`` and ``sentence`` come first and ``next`` last, and a comparison's ``by_event``
    has one key per name in ``events``, in that order."""
    ran = replayed(name)
    assert ran.code == (COMMANDS[name]["exit"] if name in COMMANDS else 1), (ran.code, ran.err[-600:])
    document = ran.doc
    assert list(document)[:3] == list(ENVELOPE[:3]) and list(document)[-1] == "next", list(document)
    found = problems(document, page_rows(document["schema"]))
    assert not found, found
    if document["schema"] in (DIFF, CHECK):
        for part in [document] if "method" in document else [document[m] for m in METHODS]:
            assert list(part["by_event"]) == part["events"], (list(part["by_event"]), part["events"])


# ---------- S3: nothing a 0.5.0 reader had is gone (the sweeps) ----------


@pytest.mark.parametrize("name", SWEEPS)
def test_s3_this_builds_sweep_document_has_every_key_path_0_5_0s_had_with_its_json_type(name: str, replayed: Callable[[str], Ran]) -> None:
    """S3 for ``sweep/1``, which cannot be printed twice alike: every key path of the document
    0.5.0 printed is in the one this build prints from the same folder, with a value of the same
    JSON type, or null where the page allows null."""
    ran = replayed(name)
    assert ran.code == COMMANDS[name]["exit"], (ran.code, ran.err[-600:])
    found = gone(strict(printed_by_050(name)), ran.doc, page_rows(SWEEP))
    assert not found, found


# ---------- S4: the words are closed ----------


def page_words() -> dict[str, tuple[str, ...]]:
    """The page's words table by document; the cell's row and the interrupted document's row by
    the word that marks each (reading (d))."""
    (table,) = [t for t in tables(section(page(), "words")) if len(t[0]) == 2]
    out: dict[str, tuple[str, ...]] = {}
    for where, words in table[1:]:
        ids = [name for name in TICK.findall(where) if name in SCHEMAS.values()]
        key = "interrupted" if "interrupted" in where else "cell" if "cell" in where else ids[0] if len(ids) == 1 else where
        assert key not in out, where
        out[key] = tuple(TICK.findall(words))
    return out


def test_s4_the_pages_closed_lists_are_the_specs_and_each_verdict_row_carries_its_list() -> None:
    """S4, LR-5: the words table gives each document's closed list, the cell's and the
    interrupted document's word; each list is section 2.3's, and the ``verdict`` row of each key
    table names the same words."""
    words = page_words()
    assert {key: set(value) for key, value in words.items()} == {key: set(value) for key, value in WORDS.items()}
    assert all(len(value) == len(set(value)) for value in words.values()), words
    for schema in SCHEMAS.values():
        assert set(page_rows(schema)[("verdict",)][0].words) == set(words[schema]), schema
    for schema in (DIFF, CHECK):
        assert set(page_rows(schema)[(*_CELL, "verdict")][0].words) == set(words["cell"]), schema


@pytest.mark.parametrize("schema", list(SCHEMAS.values()))
def test_s4_the_words_this_build_prints_over_the_corpus_are_exactly_the_pages_list(schema: str, replayed: Callable[[str], Ran]) -> None:
    """S4, reading (g): the page lists no word the commands never say and the commands say no
    word the page does not list. Over the corpus every word of each list is printed. Amended
    2026-12-06 (M5L-4): the corpus read here holds ``FAILED`` too, so ``failed`` is printed."""
    documents = [d for d in (replayed(name).doc for name in [*KEPT, *REFUSALS, *FAILED]) if d["schema"] == schema]
    words = page_words()
    assert {d["verdict"] for d in documents} == set(words[schema])
    if schema in (DIFF, CHECK):
        parts = [p for d in documents for p in ([d] if "method" in d else [d[m] for m in METHODS])]
        said = {cell["verdict"] for part in parts for panel in part["by_event"].values() for cell in panel["cells"]}
        assert said <= set(words["cell"]) and (schema == CHECK or said == set(words["cell"])), said


# ---------- S5: the exit codes ----------

#: Ctrl-C arriving while a command reads its first manifest, and a failure nobody expected
#: arriving when it reads or counts a run's rows.
RAISE_ON_READ = """\
import poisson_prove.store as _store


def _raised(self, *args, **kwargs):
    raise {error}


for _name in {methods!r}:
    setattr(_store.Store, _name, _raised)
"""
INTERRUPT_ON_READ = RAISE_ON_READ.format(error="KeyboardInterrupt", methods=("manifest",))
FAIL_ON_READ = RAISE_ON_READ.format(error='RuntimeError("a failure nobody expected")', methods=("read", "count", "tally"))
INTERRUPTED_TARGET = """\
def rollout(cfg, seed):
    raise KeyboardInterrupt
"""
_W, _K, _Q = ("--store", "words-runs"), ("--store", "kindless-runs"), ("--store", "quickstart-runs")


@dataclass(frozen=True)
class Ending:
    argv: tuple[str, ...]
    prelude: str | None = None


#: One invocation for each code a command ends in (section 2.4).
ENDINGS: dict[tuple[str, int], Ending] = {
    ("sweep", 0): Ending(("sweep", "kinds.toml", "--dry-run", "--json", "--store", "no-runs")),
    ("sweep", 1): Ending(("sweep", "one.toml", "--dry-run", "--json", "--store", "no-runs")),
    ("sweep", 2): Ending(("sweep", "kinds.toml", "--json", "--no-such-option")),
    ("sweep", 3): Ending(("sweep", "listing.toml", "--yes", "--json", "--max-mde", "1", "--max-rollouts", "3", "--store", "no-runs")),
    ("sweep", 130): Ending(("sweep", "listing.toml", "--yes", "--json", "--max-mde", "1", "--store", "no-runs", "--target", "interrupted:rollout")),
    ("diff", 0): Ending(("diff", "base", "safer", "--json", *_W)),
    ("diff", 1): Ending(("diff", "base", "no-such-run", "--json", *_W)),
    ("diff", 2): Ending(("diff", "base", "safer", "--json", "--method", "no-such-method", *_W)),
    ("diff", 3): Ending(("diff", "base", "safer", "--json", *_W), FAIL_ON_READ),
    ("diff", 130): Ending(("diff", "base", "safer", "--json", *_W), INTERRUPT_ON_READ),
    ("check", 0): Ending(("check", "base", "safer", "--event", "violated", "--json", *_W)),
    ("check", 1): Ending(("check", "base", "lower", "--event", "violated", "--fail-on", "worse", "--json", *_K)),
    ("check", 2): Ending(("check", "base", "safer", "--event", "violated", "--json", "--fail-on", "no-such-rule", *_W)),
    ("check", 3): Ending(("check", "base", "safer", "--event", "violated", "--json", *_W), FAIL_ON_READ),
    ("check", 4): Ending(("check", "base", "worse", "--event", "violated", "--json", *_W)),
    ("check", 130): Ending(("check", "base", "safer", "--event", "violated", "--json", *_W), INTERRUPT_ON_READ),
    ("runs", 0): Ending(("runs", "--json", *_Q)),
    ("runs", 1): Ending(("runs", "--json", "--store", "no-such-store")),
    ("runs", 2): Ending(("runs", "--json", "--no-such-option")),
    ("runs", 3): Ending(("runs", "--json", *_Q), FAIL_ON_READ),
    ("runs", 130): Ending(("runs", "--json", *_Q), INTERRUPT_ON_READ),
}


def page_codes() -> dict[str, tuple[int, ...]]:
    """Reading (h): the codes each command's row gives it."""
    (table,) = [t for t in tables(section(page(), "exit codes")) if t[0][0].lower() == "command"]
    codes = [int(TICK.findall(cell)[0]) for cell in table[0][1:]]
    out: dict[str, tuple[int, ...]] = {}
    for row in table[1:]:
        (command,) = TICK.findall(row[0])
        assert all(cell for cell in row[1:]), row
        out[command] = tuple(code for code, cell in zip(codes, row[1:], strict=True) if not cell.lower().startswith("never"))
    return out


def test_s5_the_pages_table_gives_each_command_the_specs_codes_and_no_other() -> None:
    """S5, LR-6: the exit-code table has the four commands and the six codes, and each command's
    row gives it section 2.4's codes; every other cell says never. No command of the corpus ended
    in a code outside its row (that this build ends each in the same code is held where each
    document is read), and each code of a row has its invocation below."""
    allowed = page_codes()
    assert allowed == CODES
    outside = {name: COMMANDS[name]["exit"] for name in KEPT if COMMANDS[name]["exit"] not in allowed[COMMANDS[name]["argv"][0]]}
    assert not outside, outside
    assert {command: {code for cmd, code in ENDINGS if cmd == command} for command in CODES} == {c: set(codes) for c, codes in allowed.items()}


@pytest.mark.parametrize(("command", "code"), list(ENDINGS), ids=[f"{command}-{code}" for command, code in ENDINGS])
def test_s5_each_command_ends_in_each_of_its_codes(command: str, code: int, work: Path) -> None:
    """S5: for each command and each code of its row, one invocation that ends in it. Without
    ``--json`` the code is the same; an interrupted command's document is reading (d)'s."""
    assert code in CODES[command]
    ending = ENDINGS[command, code]
    (work / "interrupted.py").write_text(INTERRUPTED_TARGET, encoding="utf-8")
    ran = prove(work, *ending.argv, prelude=ending.prelude)
    assert ran.code == code, (ran.code, ran.out[:300], ran.err[-600:])
    if code == 130:
        document = ran.doc
        assert document["schema"] == SCHEMAS[command] and document["verdict"] in WORDS["interrupted"], document
        # Amended 2026-12-14: a sweep interrupted after its run was written prints the keys of a
        # stopped sweep, each with the type the page gives it; `diff`, `check` and `runs` keep the
        # four keys.
        if command == "sweep":
            assert interrupted_sweep(document), document
            assert not problems(document, page_rows(SWEEP)), problems(document, page_rows(SWEEP))
        else:
            assert interrupted(document), document
        assert isinstance(document["sentence"], str) and isinstance(document["next"], list), document
    if code in (1, 2, 3) and command != "sweep":
        assert ran.out == b"", ran.out[:300]
    again = work_copy(work.parent / "plain")
    (again / "interrupted.py").write_text(INTERRUPTED_TARGET, encoding="utf-8")
    plain = prove(again, *[word for word in ending.argv if word != "--json"], prelude=ending.prelude)
    assert plain.code == code, (plain.code, plain.err[-600:])


# ---------- S6: the version line ----------


def test_s6_the_version_lines_first_two_words_are_the_command_and_the_installed_version(tmp_path: Path) -> None:
    """S6, LR-7: one line on stdout, exit 0, nothing on stderr; its first word is the command and
    its second the version the package's metadata and ``__version__`` give."""
    import poisson_prove

    ran = prove(tmp_path, "--version")
    assert (ran.code, ran.err) == (0, ""), ran
    text = ran.out.decode("utf-8")
    assert text.endswith("\n") and len(text.splitlines()) == 1, text
    words = text.split(" ")
    assert len(words) >= 2 and words[0] == "poisson-prove", text
    assert words[1].strip() == importlib.metadata.version("poisson-prove") == poisson_prove.__version__, text


# ---------- S7: the same bytes ----------

#: The quickstart's pair by default, with each of the three methods, with ``--event`` and with
#: ``--q 0.01``; a check; and the two lists.
SAME_BYTES = [
    "diff-quickstart", "diff-quickstart-fisher", "diff-quickstart-mcnemar", "diff-quickstart-logrank",
    "diff-quickstart-event", "diff-quickstart-q", "check-worse-passed", "check-any-failed", "runs-quickstart",
    "runs-listing",
]
HASH_SEEDS = ("11", "4093")


@pytest.mark.parametrize("name", SAME_BYTES)
def test_s7_two_processes_with_different_hash_seeds_print_the_same_bytes_in_each_encoding(name: str, work: Path) -> None:
    """S7, LR-8, LR-9, reading (i): the same store and command line give equal bytes from two
    processes whose ``PYTHONHASHSEED`` differs, into a UTF-8 stdout and into one that is not; the
    two encodings carry the same document."""
    argv = COMMANDS[name]["argv"]
    cases = [(seed, encoding) for encoding in ("utf-8", "ascii") for seed in HASH_SEEDS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        ran = list(pool.map(lambda case: prove(work, *argv, PYTHONHASHSEED=case[0], PYTHONIOENCODING=case[1]), cases))
    assert {r.code for r in ran} == {COMMANDS[name]["exit"]}, [(r.code, r.err[-300:]) for r in ran]
    utf8, utf8_again, ascii_, ascii_again = (r.out for r in ran)
    assert utf8 and utf8 == utf8_again
    assert ascii_ == ascii_again and ascii_.isascii()
    assert strict(utf8) == strict(ascii_)


# ---------- S8: seed_identity_match on a subset ----------

#: (the corpus's comparison, seed_identity_match, unpaired_analysis, dropped_a, dropped_b)
SEEDS = {
    "diff-fewer-conditions": (True, False, 2, 0),
    "diff-fewer-replicates": (True, False, 0, 0),
    "diff-different-salts": (False, False, 0, 0),
    "diff-quickstart-mcnemar": (True, False, 0, 0),
    "diff-quickstart-fisher": (True, True, 0, 0),
    "diff-quickstart-logrank": (True, True, 0, 0),
}


@pytest.mark.parametrize("name", list(SEEDS))
def test_s8_seed_identity_match_is_true_over_the_rows_that_matched_and_says_nothing_of_the_rest(name: str, replayed: Callable[[str], Ran]) -> None:
    """S8, LR-11: an arm paired with its baseline that ran fewer conditions, and one that ran
    fewer replicates, each read true, with the missing conditions in ``dropped_a``; two runs with
    different salts read false. ``unpaired_analysis`` is true exactly when the seeds match and
    the test that ran treated the runs as separate samples."""
    document = replayed(name).doc
    match, unpaired, dropped_a, dropped_b = SEEDS[name]
    assert (document["seed_identity_match"], document["unpaired_analysis"]) == (match, unpaired)
    assert (document["dropped_a"], document["dropped_b"]) == (dropped_a, dropped_b)
    cells = [cell for panel in document["by_event"].values() for cell in panel["cells"]]
    if name == "diff-fewer-conditions":
        assert {len(panel["cells"]) for panel in document["by_event"].values()} == {4}
        assert [row["cause"] for row in document["coverage"]].count("only_a") == 2
    if name == "diff-fewer-replicates":
        assert {(cell["n_a"], cell["n_b"], cell["pairs"]) for cell in cells} == {(200, 100, 100)}


@pytest.mark.parametrize("method", ["fisher_bh", "logrank_bh"])
def test_s8_a_pair_whose_matched_rows_store_different_seeds_reads_false_under_the_unpaired_tests(method: str, work: Path) -> None:
    """S8: two runs whose manifests carry one salt and whose matched rows store different seeds
    read false, never an error, under the two tests that do not pair."""
    listed = {run["run_name"]: run["run_id"] for run in prove(work, "runs", "--json", *_W).doc["runs"]}
    base, fresh = (work / "words-runs" / listed[name] / "manifest.json" for name in ("base", "fresh"))
    manifest = json.loads(fresh.read_text(encoding="utf-8"))
    manifest["run_salt"] = json.loads(base.read_text(encoding="utf-8"))["run_salt"]
    fresh.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    ran = prove(work, "diff", "base", "fresh", "--json", "--method", method, *_W)
    assert ran.code == 0, ran.err[-600:]
    assert (ran.doc["seed_identity_match"], ran.doc["unpaired_analysis"]) == (False, False)


# ---------- S9: design_mde in every plan ----------

#: The corpus's sweeps that print a plan: whether ``design_paired`` is there.
DESIGNS = {
    "sweep-plan-with-cost": True,
    "sweep-plan-no-cost": True,
    "sweep-plan-paired": False,
    "sweep-plan-one-conversation": True,
    "sweep-done": True,
    "sweep-done-paired": False,
    "sweep-done-resumed": False,
    "sweep-stopped-max-rollouts": True,
    "sweep-stopped-every-rollout-raised": True,
}


@pytest.mark.parametrize("name", list(DESIGNS))
def test_s9_every_plan_and_every_finished_sweep_carries_design_mde_and_design_paired_only_unpaired(name: str, replayed: Callable[[str], Ran]) -> None:
    """S9, LR-12: every plan and every finished or stopped sweep carries ``design_mde`` with its
    eleven keys; ``design_paired`` is there, with the same keys and types, exactly for a sweep
    that is neither paired with an earlier run nor a resume; a sweep of one condition and one
    replicate planned under ``--max-mde 1`` has ``mde`` null and ``flaggable`` false."""
    document = replayed(name).doc
    rows = {path[1:]: row for path, row in page_rows(SWEEP).items() if path[0] == "design_mde" and len(path) == 2}
    assert set(rows) == {(key,) for key in DESIGN_KEYS}, sorted(rows)
    assert ("design_paired" in document) is DESIGNS[name], list(document)
    for block in ["design_mde", *(["design_paired"] if DESIGNS[name] else [])]:
        assert set(DESIGN_KEYS) <= set(document[block]), (block, list(document[block]))
        assert not problems(document[block], rows), (block, problems(document[block], rows))
    assert document["design_mde"]["test"] == ("mcnemar" if name in ("sweep-plan-paired", "sweep-done-paired") else "fisher")
    if DESIGNS[name]:
        assert document["design_paired"]["test"] == "mcnemar"
    if name == "sweep-plan-one-conversation":
        assert (document["plan"]["cells"], document["plan"]["replicates"]) == (1, 1)
        assert (document["design_mde"]["mde"], document["design_mde"]["flaggable"]) == (None, False)


# ---------- S10: the options exist ----------


def page_options() -> dict[str, set[str]]:
    """The options table: a row's options belong to every command its first cell names."""
    (table,) = [t for t in tables(section(page(), "options")) if t[0][0].lower() == "command"]
    out: dict[str, set[str]] = {}
    for commands, options in table[1:]:
        for command in TICK.findall(commands):
            out.setdefault(command, set()).update(TICK.findall(options))
    return out


@pytest.mark.parametrize("command", list(OPTIONS))
def test_s10_each_option_the_page_lists_for_a_command_is_in_its_help(command: str, tmp_path: Path) -> None:
    """S10, LR-10: the page lists section 2.7's options for each command, and each option it
    lists is one that command's ``--help`` gives a line of its own to, not a word in a sentence
    of it."""
    listed = page_options()[command]
    assert set(OPTIONS[command]) <= listed, sorted(set(OPTIONS[command]) - listed)
    ran = prove(tmp_path, command, "--help")
    assert ran.code == 0, ran.err
    lines = [line for line in ran.out.decode("utf-8").splitlines() if re.match(r"  \S", line)]
    given = {word.rstrip(",") for line in lines for word in line.split()[:2] if word.startswith("-")} | {line.split()[0] for line in lines}
    assert not listed - given, sorted(listed - given)


# ---------- S11: nothing moved ----------


@pytest.mark.parametrize("name", READS)
def test_s11_this_builds_document_cut_to_0_5_0s_keys_is_0_5_0s_document(name: str, replayed: Callable[[str], Ran]) -> None:
    """S11 and S3, reading (f): each ``diff/1``, ``check/1`` and ``runs/1`` of the corpus,
    printed again by this build from the corpus's stores and cut to the keys 0.5.0 printed, is
    the document 0.5.0 printed: byte for byte on the install the corpus was printed with, value
    for value anywhere else. The build prints it the way 0.5.0 did."""
    ran, old = replayed(name), printed_by_050(name)
    assert ran.code == COMMANDS[name]["exit"], (ran.code, ran.err[-600:])
    assert ran.out == as_printed(ran.doc), "the document is not printed as 0.5.0 printed one"
    cut = cut_to(ran.doc, strict(old))
    # Amended 2026-12-08 (ruling of 2026-12-04 19:26; HS-1; HSA-5): the rule's name and the two keys that
    # count flips under it are held by ``apart_from_the_verdicts_rule``, the rest as before.
    was, now = apart_from_the_verdicts_rule(strict(old), VERDICT_RULE_0_5_0), apart_from_the_verdicts_rule(cut, VERDICT_RULE)
    # From 0.7.2 the limit of the unchanged conditions reads those with a limit one way only too.
    was, now = apart_from_the_unchanged_limit(was, now, ran.doc)
    # From 0.7.5 a check's sentence counts what the gate read, and the headline marks its flags.
    now = apart_from_the_marked_flags(apart_from_the_gates_counts(now, ran.doc), ran.doc)
    # Since 0.7.5 a grouping refused under the default limit says whose limit it is.
    now = apart_from_the_default_group_limit(now, name)
    found = differences(was, now)
    assert not found, found[:20]
    if same_install():
        assert as_printed(now) == as_printed(was)


def test_s11_a_key_0_5_0_did_not_print_moves_nothing_and_a_key_it_printed_cannot_move() -> None:
    """Reading (f), held on 0.5.0's own document: an added key is cut away and the bytes are
    0.5.0's; a key renamed, retyped, reordered or dropped is found."""
    old_bytes = printed_by_050("check-notes")
    old = strict(old_bytes)
    event = old["events"][0]

    def changed(change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        document = strict(old_bytes)
        change(document)
        return document

    added = changed(lambda d: (d.update(runs={"a": "x", "b": "y"}), d["by_event"][event]["cells"][0].update(conversations=[])))
    assert as_printed(cut_to(added, old)) == old_bytes
    renamed = changed(lambda d: d.update(notes_a=d.pop("note_a")))
    retyped = changed(lambda d: d.update(fail_on=[d["fail_on"]]))
    dropped = changed(lambda d: d["by_event"][event]["cells"][0].pop("ci_lo"))
    nudged = changed(lambda d: d["by_event"][event]["cells"][0].update(rate_a=d["by_event"][event]["cells"][0]["rate_a"] + 1e-6))
    reordered = dict(reversed(list(old.items())))
    for moved in (renamed, retyped, dropped, nudged, reordered):
        assert differences(old, cut_to(moved, old)), list(moved)[:6]
    assert gone(old, added, page_rows(CHECK)) == []
    assert gone(old, renamed, page_rows(CHECK)) == ["note_a is gone"]
    assert gone(old, retyped, page_rows(CHECK)) == ["fail_on was string and is list"]
    assert gone(old, dropped, page_rows(CHECK)) == [f"by_event.{event}.cells[].ci_lo is gone"]
    nulled = changed(lambda d: (d.update(q=None), d["by_event"][event].update(max_mde_unchanged=None)))
    assert gone(old, nulled, page_rows(CHECK)) == ["q was number and is null"]


# ---------- sections 2.1 and 2.12: the page's parts, the links, the CHANGELOG ----------

#: Section 2.1's order, each part by words its heading holds.
PARTS = ("rule", "named keys", "words", "exit codes", "version line", "same bytes", "options", "python names", "not cover")


def test_the_page_has_its_parts_in_the_specs_order() -> None:
    """Section 2.1, item 1: the rule, the named keys, the words, the exit codes, the version
    line, the same bytes, the options a reader passes, the Python names, and what the promise
    does not cover, each under a ``##`` heading, in that order."""
    headings = [line[3:].lower() for line in page().splitlines() if line.startswith("## ")]
    at = [next((i for i, heading in enumerate(headings) if part in heading), None) for part in PARTS]
    assert None not in at, dict(zip(PARTS, at, strict=True))
    assert at == sorted(at), dict(zip(PARTS, at, strict=True))


#: What each part says, as facts: the backticked names it must hold.
FACTS = {
    "rule": ("/2", DIFF, CHECK, SWEEP, RUNS, "poisson-prove.comparison/1"),
    "version line": ("poisson-prove --version", "poisson-prove", "poisson_prove.__version__"),
    "same bytes": ("poisson-prove diff --json", "poisson-prove check --json", "poisson-prove runs --json", "poisson-prove sweep --json", "--save", "saved"),
    "options": ("--pair-with RUN",),
    "not cover": ("--json", "sentence", "headline", "trade_line", "plan.cost", "plan.lines", "note:", "error:", "next", "serve --json", "inspect/1", "report/1", "where/1", "init/1"),
}


@pytest.mark.parametrize("part", list(FACTS))
def test_the_page_states_each_parts_facts(part: str) -> None:
    """Sections 2.1 and 2.5 to 2.7 (reading (j)): each part names what it is about."""
    body = section(page(), part)
    named = set(TICK.findall(body))
    assert set(FACTS[part]) <= named, sorted(set(FACTS[part]) - named)


def test_the_page_says_what_the_four_names_mean_and_marks_the_keys_that_arrived_in_0_5_0() -> None:
    """Sections 2.8 and 2.11: ``seed_identity_match`` is stated beside ``dropped_a``,
    ``dropped_b`` and ``n_not_comparable``, and ``design_mde`` beside ``--max-mde 1``,
    ``mde`` and ``flaggable``; the rows of the two keys 0.5.0 added say so."""
    text = page()
    for name, beside in (
        ("seed_identity_match", ("dropped_a", "dropped_b", "n_not_comparable")),
        ("unpaired_analysis", ("seed_identity_match",)),
        ("design_mde", ("mde", "flaggable", "--max-mde 1")),
    ):
        stated = [p for p in re.split(r"\n\s*\n|\n(?=- )", text) if p.lstrip("- \n").startswith(f"`{name}`")]
        assert stated and any(set(beside) <= set(TICK.findall(p)) for p in stated), (name, beside)
    for schema, key in ((DIFF, "left_out"), (SWEEP, "cost")):
        (row,) = [line for line in key_table(schema)[1:] if line[0] == f"`{key}`"]
        assert "0.5.0" in " ".join(row), row


LINKS = {
    "docs/artifact-format.md": ("Versioning", "stability.md"),
    "docs/commands/diff.md": (None, "../stability.md"),
    "docs/commands/check.md": (None, "../stability.md"),
    "docs/commands/sweep.md": (None, "../stability.md"),
    "docs/commands/runs.md": (None, "../stability.md"),
    "README.md Commands": ("Commands", "https://github.com/poisson-labs/prove/blob/main/docs/stability.md"),
    "README.md Python": ("Python", "https://github.com/poisson-labs/prove/blob/main/docs/stability.md"),
}


@pytest.mark.parametrize("where", list(LINKS))
def test_the_pages_that_send_a_reader_to_the_promise_link_it(where: str) -> None:
    """Sections 2.1 and 2.12, LR-3: the README's Commands and Python sections, the artifact
    format's Versioning section, and the page of each of the four commands link the promise; a
    command's page links it in the paragraph or item that says ``--json``."""
    heading, target = LINKS[where]
    text = (ROOT / where.split(" ")[0]).read_text(encoding="utf-8")
    if heading is not None:
        body = text.split(f"\n## {heading}\n", 1)
        assert len(body) == 2, heading
        text = body[1].split("\n## ", 1)[0]
        assert f"]({target})" in text, (where, target)
    else:
        blocks = [block for block in re.split(r"\n\s*\n|\n(?=- )", text) if f"]({target})" in block]
        assert any("`--json`" in block for block in blocks), (where, len(blocks))


def test_the_0_6_0_entry_says_the_page_exists_and_which_python_names_are_public() -> None:
    """Section 9 (reading (j)): the CHANGELOG has one entry for 0.6.0, unreleased or dated; an
    ``Added`` item names the page and the four documents, one names the store's reader and the
    three constants, and a ``Changed`` item says ``plain`` is no longer private and
    ``build_summary`` is."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entries = re.split(r"^## ", text, flags=re.MULTILINE)[1:]
    # Amended 2026-12-08 (ruling of 2026-12-08 12:04): the 0.6.0 entry is found by its heading, not
    # as the newest entry, so that a later release can add its own entry above it.
    found = [entry for entry in entries if re.match(r"0\.6\.0 — (Unreleased|\d{4}-\d{2}-\d{2})\n", entry)]
    assert len(found) == 1, [entry[:40] for entry in entries[:3]]
    groups = {part.split("\n", 1)[0].strip(): part for part in re.split(r"^### ", found[0], flags=re.MULTILINE)[1:]}

    def items(group: str) -> list[set[str]]:
        return [set(TICK.findall(item)) for item in re.split(r"^- ", groups.get(group, ""), flags=re.MULTILINE)[1:]]

    page_item = {"docs/stability.md", "diff --json", "check --json", "sweep --json", "runs --json", "/2", "--version"}
    names_item = {"Store.read", "Store.manifest", "poisson_prove.plain.CONFIDENCE_THRESHOLDS", "poisson_prove.plain.TOO_SMALL_TO_TELL", "poisson_prove.stats.DEFAULT_Q"}
    assert any(page_item <= item for item in items("Added")), items("Added")
    assert any(names_item <= item for item in items("Added")), items("Added")
    assert any({"poisson_prove.plain", "build_summary"} <= item for item in items("Changed")), items("Changed")
