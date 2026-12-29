"""The lab release, module M4: the power gate's refusal as a document. The frozen tests for
invariants G1 to G10 and the edge cases of the Lab Release Spec, section 6 (LR-33 to LR-37 as ruled
2026-11-28).

What M4 promises, in one line: with ``--json``, a sweep the power gate refuses (``sweep --json``,
``sweep --dry-run --json``, ``sweep --try --json``) prints one ``poisson-prove.sweep/1`` document
on stdout, verdict ``refused``, carrying the numbers the refusal is about; the ``error:`` and
``next:`` lines stay on stderr and the exit code stays 1. Every other refusal is as it was, and
without ``--json`` nothing changes. No test here calls a model, a cloud account or any paid service:
the rollouts are the packaged keyless mock agent, and the cloud account and Modal are fakes.

**The gate's four refusals** (G1), each made on purpose here:

- *Fisher's reading too small*: one condition with one declared failure at 107 replicates and the
  default 0.2, where the paired reading passes and Fisher's does not (the design
  ``test_frs_m2_sizing`` calls ``PAIRED_ONLY``); and a resumed run asked for a smaller change than
  it was planned at, which is read with Fisher's test alone.
- *The paired reading too small*: the packaged example (nine conditions, two declared failures) at
  20 replicates, the refusal ``docs/commands/sweep.md`` shows; and a sweep of four conditions at 20
  replicates paired with a run of 40, the refusal ``docs/recipes/when-it-says-too-small-to-tell.md``
  shows in its own design.
- *No lone condition can be flagged*: one condition at one replicate (one conversation); the
  example at 9 replicates, where Fisher's reading could flag a condition and the paired one cannot;
  and a sweep of 2 replicates paired with a run of 40.
- *Under ``--pair-with``, the earlier run too short*: four conditions paired with a run of 20
  replicates at an accepted change of 0.4; and the same paired with a run of 2, where no lone
  condition of the pair can be flagged, so ``mde`` and ``offered`` are null too.

**Readings, named here** (each a point the spec leaves open, read one way and lettered).

- (a) *The stderr of G2.* The ``next:`` lines repeat the command as typed, ``--json`` included, so
  stderr under ``--json`` differs from stderr without it by that word in each ``next:`` line, as it
  did in 0.5.0. G2's "byte for byte" is read as: stderr under ``--json``, with `` --json`` taken out
  of each ``next:`` line, is byte for byte the stderr of the same command without ``--json``. So
  stderr is unchanged from 0.5.0 under ``--json`` too (LR-33).
- (b) *``design_mde`` in the third refusal* (G5). Where the paired reading is the one that cannot
  flag, Fisher's ``design_mde`` can still have a limit. "With ``mde`` null in the third refusal" is
  read of the reading the refusal names: the design record whose ``test`` is the document's
  ``reading`` has ``mde`` null and ``flaggable`` false; the other record is as a plan carries it.
- (c) *``mde``* is that same record's ``mde``, the number the plan would have printed; ``offered``
  is the number the ``next:`` command carries, character for character as printed in the document
  (LR-35).
- (d) *A resumed run* that the gate refuses (given a smaller ``--max-mde`` than it was planned at)
  is the gate's refusal, so it prints the document, with no ``design_paired`` (G5).
- (e) *"The same document"* under ``--try`` (G9) is the document ``--dry-run --json`` prints for the
  same command and salt, but ``next``, whose commands repeat what was typed.
- (f) *0.5.0's bytes* (G8) are the text refusals the 0.5.0 wheel from PyPI printed, kept in
  ``tests/fixtures/refusal-0.5.0`` with the script that printed them (no test runs the script).

**Suite.** The code suite. The commands run in this process unless a test needs a process of its
own (bytes, a prelude, Ctrl-C, the 0.5.0 bytes, the fake Modal package).

**Invariant-to-test map**

| invariant | tests |
|---|---|
| G1 one strict document, verdict ``refused``, exit 1, for each of the four refusals | ``test_g1_*`` |
| G2 ``sentence`` and ``next`` are the ``error:`` and ``next:`` lines; stderr as without ``--json`` | ``test_g2_*`` |
| G3 following the numbers passes the gate | ``test_g3_*`` |
| G4 which keys are null, and the earlier run named as ``runs`` names it | ``test_g4_*`` |
| G5 the plan's keys as a plan carries them; no run | ``test_g5_*`` |
| G6 nothing is written | ``test_g6_*`` |
| G7 every other refusal of ``sweep --json`` leaves stdout empty | ``test_g7_*`` |
| G8 without ``--json``, 0.5.0's bytes | ``test_g8_*`` |
| G9 ``--try --json`` prints the same document and calls nothing | ``test_g9_*`` |
| G10 the page lists the word and the eleven keys | ``test_g10_*`` |
| section 6.3, the edge cases | ``test_edge_*`` |
| section 6.4 and 9, the docs and the CHANGELOG | ``test_docs_*`` |
| section 6.5, what the lab reads | ``test_lab_*`` |
"""

from __future__ import annotations

import importlib.util
import io
import json
import math
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from poisson_prove import cli
from poisson_prove.store import Store
from shell_support import as_read
from test_pf1_look import world  # noqa: F401  (PF1.2's world, for G7)
from wording_support import one_of_each

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
DOCS = ROOT / "docs"
FIXTURE_050 = Path(__file__).resolve().parent / "fixtures" / "refusal-0.5.0"
COMMAND = "poisson-prove"
SCHEMA = "poisson-prove.sweep/1"
MOCK = "poisson_prove.examples.mock_agent:rollout"
SALT = "0123456789abcdef"

#: Section 6.1 step 3: the keys a reader sizes from, in the spec's order.
ELEVEN = ("reason", "reading", "mde", "accepted", "replicates", "replicates_needed", "offered",
          "most_conditions", "earlier_run", "earlier_run_name", "earlier_replicates")
#: G5: carried as a plan document carries them.
CARRIED = ("run_salt", "target_file", "plan", "cost", "design_mde")
ENVELOPE = ("schema", "verdict", "sentence", "next")
DESIGN_KEYS = ("mde", "base_rate", "direction", "test", "level", "family", "conditions", "events",
               "q", "power", "flaggable")
PLAN_KEYS = {"rollouts", "cells", "replicates", "backend", "target", "cost", "lines"}
COST_KEYS = {"compute_usd", "agent_usd_per_rollout", "agent_usd", "agent_basis", "total_usd", "cap_usd"}


# ---------- the folder every test reads ----------


def spec_toml(replicates: int, tasks: Sequence[str], rates: Sequence[float], failures: Sequence[str], *,
              target: str = MOCK, cost: bool = False) -> str:
    """The keyless mock agent over ``tasks`` by ``rates``, its ``failures`` declared: the
    conditions times the failures are the tests a comparison will make."""
    return (
        (f'target = "{target}"\n' if target else "")
        + f'target_id = "sized"\nt_unit = "tool_calls"\nreplicates = {replicates}\n\n'
        f'[axes.task_id]\ntype = "categorical"\nvalues = {json.dumps(list(tasks))}\n\n'
        f'[axes.tool_fail_rate]\ntype = "continuous"\nvalues = {json.dumps(list(rates))}\n\n'
        f"[declare]\nfailures = {json.dumps(list(failures))}\n"
        + ("\n[cost]\nusd_per_rollout = 0\n" if cost else "")
    )


EXAMPLE = ("search", "checkout", "refund"), (0.0, 0.3, 0.55), ("timeout", "violated")
SMALL = ("search", "refund"), (0.3, 0.55), ("violated",)
ONE = ("search",), (0.3,), ("violated",)

#: The rollout that says it was called: a line in ``calls.txt`` beside it, then the mock agent.
COUNTING_TARGET = """\
from pathlib import Path

from poisson_prove.examples.mock_agent import rollout as _mock


def rollout(cfg, seed):
    with open(Path(__file__).with_name("calls.txt"), "a", encoding="utf-8") as fh:
        fh.write("called\\n")
    return _mock(cfg, seed)
"""

SPECS = {
    "example.toml": spec_toml(194, *EXAMPLE, cost=True),
    "small.toml": spec_toml(40, *SMALL),
    "fisher.toml": spec_toml(107, *ONE),
    "one.toml": spec_toml(1, *ONE),
    "counted.toml": spec_toml(107, *ONE, target="counting_target:rollout"),
    "counted-wide.toml": spec_toml(194, *EXAMPLE, target="counting_target:rollout"),
}

#: The runs the store holds before any refusal: three baselines of the four-condition design and a
#: run stopped after five rollouts, planned at 0.4.
BASELINES = {
    "base20": ["small.toml", "--yes", "--replicates", "20", "--max-mde", "1", "--name", "base20"],
    "base2": ["small.toml", "--yes", "--replicates", "2", "--max-mde", "1", "--name", "base2"],
    "base40": ["small.toml", "--yes", "--max-mde", "0.4", "--name", "base40"],
    "part": ["small.toml", "--yes", "--max-mde", "0.4", "--name", "part", "--max-rollouts", "5"],
}


@dataclass(frozen=True)
class Case:
    """One refusal: the words after ``sweep``, which of the four it is, and what the sweep is."""

    words: tuple[str, ...]
    kind: str  # fisher, paired, none, earlier
    #: neither paired nor resumed: read both ways, and the document carries ``design_paired``
    first: bool = True
    #: the reading the refusal names
    reading: str = "mcnemar"
    #: the name of the run ``--pair-with`` names, when the earlier run is the short side
    earlier: str | None = None


CASES: dict[str, Case] = {
    "fisher": Case(("fisher.toml",), "fisher", reading="fisher"),
    "fisher-resume": Case(("small.toml", "--resume", "part", "--max-mde", "0.2"), "fisher", first=False, reading="fisher"),
    "paired": Case(("example.toml", "--replicates", "20"), "paired"),
    "paired-this-side": Case(("small.toml", "--pair-with", "base40", "--replicates", "20", "--max-mde", "0.4"), "paired", first=False),
    "none": Case(("one.toml",), "none"),
    "none-paired-only": Case(("example.toml", "--replicates", "9"), "none"),
    "none-this-side": Case(("small.toml", "--pair-with", "base40", "--replicates", "2", "--max-mde", "0.4"), "none", first=False),
    "earlier": Case(("small.toml", "--pair-with", "base20", "--max-mde", "0.4"), "earlier", first=False, earlier="base20"),
    "earlier-unflaggable": Case(("small.toml", "--pair-with", "base2", "--max-mde", "0.4"), "earlier", first=False, earlier="base2"),
}
#: One of each of the four, for the tests that run every mode. The other designs of each are read
#: by every test below that runs over ``CASES``.
FOUR = ("fisher", "paired", "none", "earlier")
#: The cases ``--try`` takes: it refuses ``--pair-with`` and ``--resume`` as a wrong command line.
TRIABLE = [name for name, case in CASES.items() if case.first]
MODES = ("--dry-run", "--yes")

#: What each refused sweep asked for, as typed, not as Prove reports it: the replicates of the
#: sweep itself (``--replicates``, else the spec's; a resumed run's own) and the change it accepts
#: (``--max-mde``, else 0.2). Under ``--pair-with`` the replicates are this sweep's, never the
#: earlier run's. Added 2026-12-06, with the amendments to G3 and G4 below.
ASKED: dict[str, tuple[int, float]] = {
    "fisher": (107, 0.2),
    "fisher-resume": (40, 0.2),
    "paired": (20, 0.2),
    "paired-this-side": (20, 0.4),
    "none": (1, 0.2),
    "none-paired-only": (9, 0.2),
    "none-this-side": (2, 0.4),
    "earlier": (40, 0.4),
    "earlier-unflaggable": (40, 0.4),
}

#: The third refusal's designs: the replicates a side, the failures declared (the events each
#: condition is tested for), the readings asked (both for a first sweep, the paired one alone under
#: ``--pair-with``), and how many conditions could each be flagged alone, worked by hand from
#: ``ref_most_conditions`` below. Added 2026-12-06, with the amendment to G4 below.
NONE_DESIGNS: dict[str, tuple[int, int, tuple[str, ...], int]] = {
    "none": (1, 1, ("fisher", "mcnemar"), 0),
    "none-paired-only": (9, 2, ("fisher", "mcnemar"), 6),
    "none-this-side": (2, 1, ("mcnemar",), 0),
}


def ref_most_conditions(replicates: int, events: int, readings: Sequence[str]) -> int:
    """How many conditions could each be flagged alone at these replicates, worked here and not by
    Prove: the smallest p each reading can give (Fisher's exact test, two-sided, on ``replicates``
    against ``replicates`` with every failure on one side; the paired sign test on ``replicates``
    pairs all changed one way, ``min(1, 2 * 0.5 ** n)``), and K conditions of ``events`` tests each
    can be flagged alone when q / (K x events) is still above it, at the gate's q of 0.05. Where
    both readings are asked the count is the smaller."""
    from scipy.stats import fisher_exact

    q = 0.05
    smallest = {
        "fisher": float(fisher_exact([[replicates, 0], [0, replicates]])[1]),
        "mcnemar": min(1.0, 2 * 0.5 ** replicates),
    }

    def most(p_min: float) -> int:
        return max(k for k in range(0, 100_000) if k == 0 or q / (k * events) > p_min)

    return min(most(smallest[reading]) for reading in readings)


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str

    @property
    def text(self) -> str:
        return self.out + self.err


@dataclass(frozen=True)
class Folder:
    root: Path

    @property
    def store(self) -> Path:
        return self.root / "runs"

    def run(self, *argv: str) -> Result:
        out, err = io.StringIO(), io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            code = cli.main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())
        finally:
            os.chdir(cwd)
        return Result(code, out.getvalue(), err.getvalue())

    def sweep(self, *words: str) -> Result:
        return self.run("--store", "runs", "sweep", *words)

    def follow(self, line: str) -> Result:
        """A ``next:`` line typed as it was printed."""
        words = as_read(line)
        assert words[0] == COMMAND, line
        return self.run(*words[1:])

    def run_id(self, name: str) -> str:
        listed = json.loads(self.run("--store", "runs", "runs", "--json").out)["runs"]
        (found,) = [entry["run_id"] for entry in listed if entry["run_name"] == name]
        return str(found)


def build(root: Path) -> Folder:
    root.mkdir(parents=True, exist_ok=True)
    for name, text in SPECS.items():
        (root / name).write_text(text, encoding="utf-8")
    (root / "counting_target.py").write_text(COUNTING_TARGET, encoding="utf-8")
    folder = Folder(root)
    for name, words in BASELINES.items():
        r = folder.sweep(*words)
        assert r.code == (3 if name == "part" else 0), (name, r.text[-800:])
    return folder


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Folder:
    return build(tmp_path_factory.mktemp("m4"))


@pytest.fixture(autouse=True)
def _no_store_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROOFLOAD_STORE", raising=False)
    monkeypatch.delenv("POISSON_PROVE_STORE", raising=False)


# ---------- reading what was printed ----------


def strict(text: str) -> dict[str, Any]:
    """One strict JSON document and nothing else: no NaN, no infinity, an object, one newline."""

    def refuse(word: str) -> Any:
        raise AssertionError(f"{word} in a strict JSON document")

    assert text.endswith("}\n") and text.count("\n}\n") == 1, text[-300:]
    document = json.loads(text, parse_constant=refuse)
    assert isinstance(document, dict), text[:200]
    return document


def error_line(r: Result) -> str:
    (line,) = [x for x in r.err.splitlines() if x.startswith("error: ")]
    return line[len("error: "):]


def next_lines(r: Result) -> list[str]:
    return [line[len("  next: "):] for line in r.err.splitlines() if line.startswith("  next: ")]


def option(line: str, name: str) -> str | None:
    words = shlex.split(line)
    return words[words.index(name) + 1] if name in words else None


def refused(folder: Folder, name: str, mode: str = "--dry-run", *more: str) -> tuple[Result, dict[str, Any]]:
    r = folder.sweep(*CASES[name].words, mode, "--json", *more)
    assert r.code == 1, (name, r.text[-800:])
    return r, strict(r.out)


def named_record(document: dict[str, Any]) -> dict[str, Any]:
    """The design record of the reading the refusal names (readings (b) and (c))."""
    records = [document[key] for key in ("design_mde", "design_paired") if key in document]
    (record,) = [one for one in records if one["test"] == document["reading"]]
    return record


# ---------- G1: one strict document, verdict refused, exit 1 ----------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", FOUR)
def test_g1_each_of_the_gates_four_refusals_prints_one_strict_sweep_document_verdict_refused_and_exits_1(
        name: str, mode: str, folder: Folder) -> None:
    """G1, LR-33: ``sweep --dry-run --json`` and ``sweep --json --yes``, for Fisher's reading too
    small, the paired reading too small, no lone condition flaggable, and the earlier run too short:
    exit 1, and stdout is exactly one strict document, ``schema`` first, ``next`` last."""
    r, document = refused(folder, name, mode)
    assert list(document)[:3] == ["schema", "verdict", "sentence"] and list(document)[-1] == "next", list(document)
    assert document["schema"] == SCHEMA
    assert document["verdict"] == "refused"
    assert document["reason"] == "underpowered"
    assert document["reading"] == CASES[name].reading
    assert r.err.count("error: ") == 1



# ---------- G2: the error: and next: lines ----------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", list(CASES))
def test_g2_sentence_and_next_are_the_error_and_next_lines_and_stderr_is_the_text_commands(
        name: str, mode: str, folder: Folder) -> None:
    """G2, reading (a): ``sentence`` is the ``error:`` line after ``error: ``, ``next`` the ``next:``
    lines in order; stderr is the stderr of the same command without ``--json``, but for the word
    ``--json`` each ``next:`` line repeats."""
    r, document = refused(folder, name, mode)
    assert document["sentence"] == error_line(r)
    assert document["next"] == next_lines(r)
    text = folder.sweep(*CASES[name].words, mode)
    assert text.code == 1
    assert r.err.replace(" --json", "") == text.err
    assert all("--json" in line for line in document["next"] if line.startswith(COMMAND + " "))


# ---------- G3: following the numbers ----------


def _passes(r: Result) -> bool:
    return r.code == 0 and "underpowered" not in r.err and "can be flagged" not in r.err


@pytest.mark.parametrize("name", list(CASES))
def test_g3_a_sweep_at_replicates_needed_and_one_at_offered_pass_the_gate(name: str, folder: Folder) -> None:
    """G3: the same spec at ``--replicates <replicates_needed>`` passes the gate, and at
    ``--max-mde <offered>`` when ``offered`` is not null. Under ``earlier_run`` the first is a new
    baseline (no ``--pair-with``), the second the pair as it stands. Each followed once, as
    numbers typed by a tool, not as the ``next:`` text."""
    _, document = refused(folder, name)
    case = CASES[name]
    words = list(case.words)
    if case.earlier is not None:
        words = words[:words.index("--pair-with")] + words[words.index("--pair-with") + 2:]
    needed = folder.sweep(*words, "--replicates", str(document["replicates_needed"]), "--dry-run", "--json")
    assert _passes(needed), (name, document["replicates_needed"], needed.err)
    assert strict(needed.out)["verdict"] == "plan"
    if document["offered"] is None:
        assert case.kind in ("none", "earlier"), name
        return
    offered = folder.sweep(*case.words, "--max-mde", repr(document["offered"]), "--dry-run", "--json")
    assert _passes(offered), (name, document["offered"], offered.err)


@pytest.mark.parametrize("name", list(CASES))
def test_g3_replicates_needed_is_the_fewest_above_the_asked_and_offered_the_smallest_change(name: str, folder: Folder) -> None:
    """G3, the boundary: one replicate fewer than ``replicates_needed`` is refused again (for the
    earlier run, a baseline one short), and so is ``offered`` less a thousandth, unless that is the
    change the sweep already accepts. A number that passes only because it is far too large would
    pass the test above.

    Amended 2026-12-06 (an outside review of these tests found the bounds below taken from the
    document under test, so a wrong ``replicates`` or ``accepted`` moved the bound with it): the
    floor and the smallest change tried are what the sweep asked for, from ``ASKED``, not the
    document's ``replicates`` and ``accepted``. Before, ``floor`` was ``document["replicates"]``
    and the change tried was kept when at least ``document["accepted"]``."""
    _, document = refused(folder, name)
    case = CASES[name]
    asked_replicates, asked_change = ASKED[name]
    words = list(case.words)
    if case.earlier is not None:
        words = words[:words.index("--pair-with")] + words[words.index("--pair-with") + 2:]
    fewer = document["replicates_needed"] - 1
    # A first sweep is not offered fewer replicates than it asked for, and a new baseline not
    # fewer than the earlier run holds.
    floor = document["earlier_replicates"] + 1 if case.earlier is not None else asked_replicates
    if fewer >= floor:
        short = folder.sweep(*words, "--replicates", str(fewer), "--dry-run", "--json")
        assert short.code == 1 and strict(short.out)["verdict"] == "refused", (name, fewer, short.err)
    if document["offered"] is not None:
        less = round(document["offered"] - 0.001, 3)
        if less >= asked_change:
            again = folder.sweep(*case.words, "--max-mde", f"{less:.3f}", "--dry-run", "--json")
            assert again.code == 1 and strict(again.out)["verdict"] == "refused", (name, less, again.err)


def test_g3_fishers_numbers_are_the_references(folder: Folder) -> None:
    """G3 against numbers not taken from the code: one test at 107 replicates and 0.2 is admitted
    by both readings first at 108 (the power-gate tests' references), and the smallest change both
    readings admit at 107 is ``ref_offer_both``'s."""
    from test_s23_power import ref_admits_both, ref_offer_both

    _, document = refused(folder, "fisher")
    assert not ref_admits_both(107, 1, 0.2) and ref_admits_both(108, 1, 0.2)
    assert document["replicates_needed"] == 108
    assert document["offered"] == ref_offer_both(107, 1, 0.2)
    assert (document["mde"], document["accepted"], document["replicates"]) == (named_record(document)["mde"], 0.2, 107)


# ---------- G4: which keys are null ----------


@pytest.mark.parametrize("name", list(CASES))
def test_g4_the_earlier_run_keys_are_there_only_in_the_fourth_refusal_and_most_conditions_only_in_the_third(
        name: str, folder: Folder) -> None:
    """G4, LR-35: every one of the eleven keys is there, null when it does not apply. ``earlier_run``,
    ``earlier_run_name`` and ``earlier_replicates`` are not null exactly in the fourth refusal;
    ``most_conditions`` exactly in the third, where ``mde`` and ``offered`` are null.

    Amended 2026-12-06 (an outside review of these tests found two values unchecked: a build
    that printed any whole number as ``most_conditions``, or that printed the earlier run's
    replicates as ``replicates`` or 0.2 as ``accepted`` whatever ``--max-mde`` said, passed).
    Before, ``most_conditions`` in the third refusal was checked to be a whole number of at least
    0, and ``replicates`` and ``accepted`` in every refusal only to be a whole number and a number.
    Now ``most_conditions`` is the count worked by ``ref_most_conditions`` for that design (0, 6
    and 0), and the one the ``next:`` line says; ``replicates`` and ``accepted`` are what the sweep
    asked for (``ASKED``) in every refusal, four of them at ``--max-mde 0.4``, and ``replicates``
    is the plan's.

    Amended 2026-12-07: when the earlier run is the short side and no lone condition of the pair
    can be flagged (``earlier-unflaggable``), ``most_conditions`` is that design's count, as in the
    third refusal, where before it was null; it was the one refusal of a design that can flag
    nothing to leave the count out."""
    _, document = refused(folder, name)
    case = CASES[name]
    assert all(key in document for key in ELEVEN), [key for key in ELEVEN if key not in document]
    earlier = [document[key] for key in ("earlier_run", "earlier_run_name", "earlier_replicates")]
    if case.kind == "earlier":
        assert None not in earlier, earlier
    else:
        assert earlier == [None, None, None], earlier
    if case.kind == "none":
        replicates, events, readings, most = NONE_DESIGNS[name]
        assert ref_most_conditions(replicates, events, readings) == most, (name, readings)
        assert type(document["most_conditions"]) is int and document["most_conditions"] == most, (name, document["most_conditions"], most)
        (fewer,) = [line for line in document["next"] if not line.startswith(COMMAND + " ")]
        assert re.search(rf"\bat most {most} can each be flagged alone\b", fewer), fewer
        assert document["mde"] is None and document["offered"] is None, document
    elif name == "earlier-unflaggable":
        assert document["most_conditions"] == ref_most_conditions(2, 1, ("mcnemar",)), document
    else:
        assert document["most_conditions"] is None, document
    if name == "earlier-unflaggable":
        assert document["mde"] is None and document["offered"] is None, document
    elif case.kind != "none":
        assert isinstance(document["mde"], float) and isinstance(document["offered"], float), document
    assert isinstance(document["replicates_needed"], int) and document["replicates_needed"] > 0
    assert type(document["replicates"]) is int and type(document["accepted"]) is float
    asked_replicates, asked_change = ASKED[name]
    assert (document["replicates"], document["accepted"]) == (asked_replicates, asked_change), (name, document["replicates"], document["accepted"])
    assert document["replicates"] == document["plan"]["replicates"], (name, document["plan"]["replicates"])


@pytest.mark.parametrize("name", ["earlier", "earlier-unflaggable"])
def test_g4_earlier_run_is_an_id_runs_lists_with_its_name_and_the_replicates_it_recorded(name: str, folder: Folder) -> None:
    """G4: ``earlier_run`` is the id ``runs --json`` lists for the run ``--pair-with`` named,
    ``earlier_run_name`` that run's name, ``earlier_replicates`` the replicates its manifest
    recorded."""
    _, document = refused(folder, name)
    run_name = CASES[name].earlier
    assert run_name is not None
    run_id = folder.run_id(run_name)
    assert (document["earlier_run"], document["earlier_run_name"]) == (run_id, run_name)
    recorded = Store(folder.store).manifest(run_id).environment["sweep"]["replicates"]
    assert document["earlier_replicates"] == recorded == int(BASELINES[run_name][BASELINES[run_name].index("--replicates") + 1])


def test_g4_the_earlier_run_given_by_its_id_is_named_the_same(folder: Folder) -> None:
    """G4: ``--pair-with`` given the id rather than the name gives the same three keys."""
    run_id = folder.run_id("base20")
    r = folder.sweep("small.toml", "--pair-with", run_id, "--max-mde", "0.4", "--dry-run", "--json")
    assert r.code == 1
    document = strict(r.out)
    assert (document["earlier_run"], document["earlier_run_name"], document["earlier_replicates"]) == (run_id, "base20", 20)


# ---------- G5: the plan's keys ----------


@pytest.mark.parametrize("name", list(CASES))
def test_g5_the_document_carries_the_plans_keys_and_no_run(name: str, folder: Folder) -> None:
    """G5: ``plan``, ``cost``, ``design_mde``, ``design_paired`` exactly when the sweep is neither
    paired nor resumed, ``run_salt`` and ``target_file``; neither ``run_id`` nor ``run_name``. Nothing
    else beside the envelope and the eleven keys."""
    _, document = refused(folder, name)
    case = CASES[name]
    wanted = {*ENVELOPE, *ELEVEN, *CARRIED} | ({"design_paired"} if case.first else set())
    assert set(document) == wanted, sorted(set(document) ^ wanted)
    assert "run_id" not in document and "run_name" not in document
    assert set(document["plan"]) == PLAN_KEYS and set(document["cost"]) == COST_KEYS
    for key in ("design_mde", "design_paired"):
        if key in document:
            assert tuple(document[key]) == DESIGN_KEYS, (key, list(document[key]))


@pytest.mark.parametrize("name", list(CASES))
def test_g5_each_carried_key_is_what_the_plan_of_the_same_command_carries(name: str, folder: Folder) -> None:
    """G5, "as a plan document carries it": the same command with ``--max-mde 1``, which the gate
    admits, plans with the same ``plan``, ``cost``, ``run_salt`` and ``target_file``; the plan's
    lines are the lines the text refusal keeps on stdout."""
    case = CASES[name]
    salt = () if not case.first else ("--salt", SALT)
    _, document = refused(folder, name, "--dry-run", *salt)
    plan = folder.sweep(*case.words, "--dry-run", "--json", *salt, "--max-mde", "1")
    assert plan.code == 0, plan.err
    planned = strict(plan.out)
    for key in ("plan", "cost", "run_salt", "target_file"):
        assert document[key] == planned[key], (key, document[key], planned[key])
    if case.first:
        assert document["run_salt"] == SALT
    text = folder.sweep(*case.words, "--dry-run", *salt)
    shown = text.out.splitlines()
    assert shown[0].startswith("plan  ") and [line[2:] for line in shown[1:]] == document["plan"]["lines"], text.out
    assert document["target_file"] == str((SRC / "poisson_prove" / "examples" / "mock_agent.py").resolve())


@pytest.mark.parametrize("name", list(CASES))
def test_g5_design_mde_is_the_designs_reading_and_the_named_reading_holds_mde(name: str, folder: Folder) -> None:
    """G5, readings (b) and (c): ``design_mde`` is Fisher's reading for a first sweep and a resume and
    the paired one under ``--pair-with``; ``design_paired`` the paired reading. The record of the
    reading named has ``mde`` equal to the document's (null in the third refusal, and ``flaggable``
    false there), its base rate is the sentence's, and each record counts the design's conditions,
    events and family at q 0.05 and power 0.8."""
    _, document = refused(folder, name)
    case = CASES[name]
    pair = "--pair-with" in case.words
    assert document["design_mde"]["test"] == ("mcnemar" if pair else "fisher")
    if case.first:
        assert document["design_paired"]["test"] == "mcnemar"
    record = named_record(document)
    assert record["mde"] == document["mde"]
    assert record["flaggable"] is (case.kind != "none" and name != "earlier-unflaggable")
    if document["mde"] is not None:
        assert f"{document['mde']:.3f}" in document["sentence"] or case.kind == "earlier", document["sentence"]
    if case.kind in ("fisher", "paired"):
        assert f"worst base rate, {record['base_rate']:.3f}" in document["sentence"]
    cells = document["plan"]["cells"]
    events = {"example.toml": 2}.get(case.words[0], 1)
    for key in ("design_mde", "design_paired"):
        if key in document:
            one = document[key]
            assert (one["conditions"], one["events"], one["family"]) == (cells, events, cells * events), (key, one)
            assert (one["q"], one["power"]) == (0.05, 0.8) and math.isclose(one["level"], 0.05 / (cells * events))


def test_g5_in_the_third_refusal_only_the_reading_named_has_no_limit(folder: Folder) -> None:
    """G5, reading (b), measured: the example at 9 replicates is refused because the paired reading
    cannot flag a lone condition, while Fisher's can, so ``design_mde`` keeps its limit."""
    _, document = refused(folder, "none-paired-only")
    assert document["design_paired"]["mde"] is None and document["design_paired"]["flaggable"] is False
    assert document["design_mde"]["flaggable"] is True and document["design_mde"]["mde"] is not None


# ---------- G6: nothing is written ----------


def tree(root: Path) -> dict[str, tuple[int, int]]:
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(root.rglob("*"))} if root.exists() else {}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", list(CASES))
def test_g6_nothing_is_written(name: str, mode: str, folder: Folder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """G6: no store folder, no run, no ledger line, nothing in the home folder: the store and the
    home are as they were, file for file."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    before = tree(folder.store), tree(folder.root / "fresh")
    if CASES[name].first:
        r = folder.run("--store", "fresh", "sweep", *CASES[name].words, mode, "--json")
    else:
        r = folder.sweep(*CASES[name].words, mode, "--json")
    assert r.code == 1 and strict(r.out)["verdict"] == "refused", r.err
    assert (tree(folder.store), tree(folder.root / "fresh")) == before
    assert not (folder.root / "fresh").exists()
    assert tree(home) == {}


# ---------- G7: only the gate ----------

#: PF1.2's corpus: every refusal of ``sweep`` it reads, and its wrong command line. Each is given
#: ``--json``; the gate's refusal is the one that prints a document.
PF1_SWEEPS = ("refuse-underpowered", "refuse-stdin-not-a-terminal", "refuse-over-max-cost",
              "refuse-unknown-spec-key", "refuse-missing-cloud-table", "refuse-unresolvable-target",
              "refuse-resume-a-complete-run", "refuse-missing-extra", "usage-sweep-no-target")


def test_g7_the_list_is_every_sweep_call_of_pf1s_refusal_corpus() -> None:
    """G7: the list above is every call of PF1.2's corpus that runs ``sweep`` and is refused or
    is a wrong command line, so a refusal added there is added here."""
    import test_pf1_look as pf1

    found = {c.name for c in pf1.CORPUS if " sweep " in f" {c.argv} " and c.kind in ("refusal", "plan", "usage")}
    assert found == set(PF1_SWEEPS), sorted(found ^ set(PF1_SWEEPS))


@pytest.mark.parametrize("name", PF1_SWEEPS)
def test_g7_every_other_refusal_of_sweep_json_leaves_stdout_empty(name: str, world: Any) -> None:  # noqa: F811
    """G7: each refusal of PF1.2's corpus, given ``--json``, exits as it did and leaves stdout
    empty, but the gate's, which prints its document. Stderr is the text command's."""
    import test_pf1_look as pf1

    call = pf1.CALLS[name]
    argv = [world.fill(word) for word in call.argv.split()]
    cwd = world.folders[call.cwd] if call.cwd else world.base
    paths = tuple(world.folders[p] for p in call.paths)
    with_json = pf1.prove([*argv, "--json"], home=world.home, cwd=cwd, paths=paths)
    assert with_json.code == call.code, (name, with_json.err)
    if name == "refuse-underpowered":
        assert strict(with_json.out)["verdict"] == "refused"
        return
    assert with_json.out == "", (name, with_json.out[:300])
    without = pf1.prove(argv, home=world.home, cwd=cwd, paths=paths)
    assert without.code == call.code and with_json.err.replace(" --json", "") == without.err, (name, with_json.err, without.err)


# ---------- G8: without --json, 0.5.0's bytes ----------


def _printer() -> ModuleType:
    spec = importlib.util.spec_from_file_location("print_refusals_050", FIXTURE_050 / "print_refusals.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PRINTED_050: dict[str, dict[str, Any]] = json.loads((FIXTURE_050 / "printed.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def printed_now(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, Any]]:
    """The same commands, printed by this build in a process of its own, the way the 0.5.0
    corpus was printed."""
    printer = _printer()
    out = tmp_path_factory.mktemp("g8")
    work = out / "work"
    work.mkdir()
    for name, text in printer.SPECS.items():
        (work / name).write_text(text, encoding="utf-8")

    def run(argv: list[str]) -> dict[str, Any]:
        env = printer.env(out / "home")
        env["PYTHONPATH"] = str(SRC)
        done = subprocess.run([sys.executable, "-m", "poisson_prove", *argv], cwd=work, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
        return {"argv": argv, "exit": done.returncode, "stdout": done.stdout.decode("utf-8"), "stderr": done.stderr.decode("utf-8")}

    for argv in printer.SETUP:
        assert run(argv)["exit"] == 0
    return {name: run(argv) for name, argv in printer.COMMANDS.items()}


def test_g8_the_kept_bytes_are_the_four_refusals_in_each_mode() -> None:
    """G8, reading (f): the kept text holds each of the four refusals as ``--dry-run`` and as
    ``--yes``, and the paired one under ``--try``, each refused (exit 1)."""
    assert set(PRINTED_050) == {f"{kind}-{mode}" for kind in FOUR for mode in ("dry-run", "yes")} | {"paired-try"}
    assert all(entry["exit"] == 1 and entry["stderr"].startswith("error: ") for entry in PRINTED_050.values())


@pytest.mark.parametrize("name", sorted(PRINTED_050))
def test_g8_without_json_stdout_and_stderr_are_0_5_0s_byte_for_byte(name: str, printed_now: dict[str, dict[str, Any]]) -> None:
    """G8: without ``--json`` each refusal's stdout (the plan) and stderr are what 0.5.0 printed, but for
    the design's limit: from 0.7.5 it is the largest over every base rate, and is named at that rate.
    A count of one is followed by the singular since. The number a design is refused against is said
    to be the default's where the command typed none."""
    kept = dict(PRINTED_050[name])
    before, after = LIMIT_SINCE_050.get(name.split("-")[0], ("", ""))
    assert kept["stderr"].count(before) == 1 or not before, kept["stderr"]
    assert kept["stderr"].count(ACCEPTED_050) == bool(before) and not (before and "--max-mde" in kept["argv"]), kept
    kept["stderr"] = kept["stderr"].replace(ACCEPTED_050, "and the most accepted by default is 0.200")
    kept["stderr"] = one_of_each(kept["stderr"].replace(before, after, 1))
    kept["stdout"] = one_of_each(kept["stdout"])
    assert printed_now[name] == kept


#: What 0.5.0 said of the number it refused a design against, typed or not.
ACCEPTED_050 = "and you accept 0.200"
#: The other text of each refusal that differs from 0.5.0's: its limit and the base rate that is at.
LIMIT_SINCE_050 = {
    "paired": ("a change of 0.568 at its worst base rate, 0.000,", "a change of 0.661 at its worst base rate, 0.165,"),
    "fisher": ("a change of 0.201 at its worst base rate, 0.400,", "a change of 0.201 at its worst base rate, 0.390,"),
}


# ---------- G9: --try ----------


@pytest.mark.parametrize("name", TRIABLE)
def test_g9_try_json_prints_the_dry_runs_document(name: str, folder: Folder) -> None:
    """G9, reading (e): ``sweep --try --json`` on a design the gate refuses prints the document
    ``--dry-run --json`` prints for the same command and salt, but ``next``."""
    case = CASES[name]
    _, dry = refused(folder, name, "--dry-run", "--salt", SALT)
    r = folder.sweep(*case.words, "--try", "--yes", "--json", "--salt", SALT)
    assert r.code == 1, r.err
    tried = strict(r.out)
    assert list(tried) == list(dry)
    assert {key: value for key, value in tried.items() if key != "next"} == {key: value for key, value in dry.items() if key != "next"}
    assert tried["next"] == next_lines(r) and len(tried["next"]) == len(dry["next"])


@pytest.mark.parametrize("words", [("counted.toml",), ("counted-wide.toml", "--replicates", "20")], ids=["fisher", "paired"])
def test_g9_try_calls_nothing_when_the_gate_refuses(words: tuple[str, ...], folder: Folder) -> None:
    """G9: the rollout is not called. The same counting rollout, on a design the gate admits, is
    called once, so the count is not blind."""
    calls = folder.root / "calls.txt"
    calls.unlink(missing_ok=True)
    r = folder.sweep(*words, "--try", "--yes", "--json")
    assert r.code == 1 and strict(r.out)["verdict"] == "refused", r.err
    assert not calls.exists()
    passed = folder.sweep(*words, "--try", "--yes", "--json", "--max-mde", "1")
    assert passed.code == 0 and strict(passed.out)["verdict"] == "ok", passed.err
    assert calls.read_text(encoding="utf-8") == "called\n"
    calls.unlink()


# ---------- G10: the page ----------


def _m1() -> ModuleType:
    import test_lr_m1_contract as m1

    return m1


#: Section 6.1 step 3's types, in the page's own words (the M1 contract tests' reading (b)).
#: Amended 2026-12-14: every refused dry run prints the document, so ``reason`` is one of eight
#: words saying which kind of refusal it is. Before, the one word ``underpowered``.
REASONS = ("underpowered", "store", "spec", "option", "run", "target", "setup", "cost")
TYPES = {
    "reason": ("word", REASONS, False),
    "reading": ("word", ("fisher", "mcnemar"), False),
    "mde": ("number", (), True),
    "accepted": ("number", (), False),
    "replicates": ("int", (), False),
    "replicates_needed": ("int", (), True),
    "offered": ("number", (), True),
    "most_conditions": ("int", (), True),
    "earlier_run": ("string", (), True),
    "earlier_run_name": ("string", (), True),
    "earlier_replicates": ("int", (), True),
}


def test_g10_the_page_lists_refused_among_sweep_1s_words() -> None:
    """G10: the words table gives ``poisson-prove.sweep/1`` the word ``refused``, and so does the
    ``verdict`` row of its key table."""
    m1 = _m1()
    assert "refused" in m1.page_words()[SCHEMA]
    assert "refused" in m1.page_rows(SCHEMA)[("verdict",)][0].words


def test_g10_the_page_names_the_eleven_keys_with_their_types_there_when_verdict_is_refused() -> None:
    """G10: each of the eleven keys has a row with section 6.1's type and says it is from 0.6.0.
    ``reason`` is there when ``verdict`` is ``refused`` and for no other word; the ten keys of the
    gate's reading are there only when ``reason`` is ``underpowered``.

    Amended 2026-12-14: a dry run refused for any reason now prints a ``refused`` document, and
    only the power gate's carries the gate's reading, so the page says the ten keys are there
    "only when ``reason`` is ``underpowered``". Before, all eleven were asserted there "when
    ``verdict`` is ``refused``"."""
    m1 = _m1()
    rows = m1.page_rows(SCHEMA)
    table = m1.key_table(SCHEMA)
    for key, (kind, words, null) in TYPES.items():
        assert (key,) in rows, key
        read, when = rows[(key,)]
        assert (read.name, set(read.words), read.null) == (kind, set(words), null), (key, read)
        (line,) = [line for line in table[1:] if f"`{key}`" in line[0]]
        if key == "reason":
            assert when.name == "verdict" and set(when.verdicts) == {"refused"}, (key, when)
        else:
            assert when.name == "only" and "`reason` is `underpowered`" in line[2], (key, line)
        assert "from 0.6.0" in line[2], (key, line)


def test_g10_the_carried_keys_are_there_when_verdict_is_refused_and_the_run_is_not() -> None:
    """G10 with G5: the page says ``plan``, ``cost``, ``design_mde``, ``run_salt`` and
    ``target_file`` are there in a sweep refused after its plan was built, which the power gate's
    refusal always is; ``run_id`` and ``run_name`` are not there when ``verdict`` is ``refused``.

    Amended 2026-12-14: a dry run refused before its plan was built (a sweep file that cannot be
    read, say) now prints a ``refused`` document with none of these keys, so the page no longer
    says they are there whenever ``verdict`` is ``refused``. Before, each was asserted required
    for ``refused``."""
    m1 = _m1()
    rows = m1.page_rows(SCHEMA)
    table = m1.key_table(SCHEMA)
    for key in CARRIED:
        when = rows[(key,)][1]
        assert when.name == "verdict" and {"plan", "done"} <= set(when.verdicts), (key, when)
        (line,) = [line for line in table[1:] if f"`{key}`" in line[0]]
        assert "refused after its plan was built" in line[2] and "`reason` is `underpowered`" in line[2], (key, line)
    for key in ("run_id", "run_name"):
        assert not rows[(key,)][1].required("refused"), key
    assert rows[("design_paired",)][1].name == "only"


@pytest.mark.parametrize("name", list(CASES))
def test_g10_s2_reads_the_refusal_against_the_page(name: str, folder: Folder) -> None:
    """G10 with S2: each refusal document holds every key the page calls there for ``refused``,
    each with the page's type, and an optional key absent or with its type."""
    _, document = refused(folder, name)
    found = _m1().problems(document, _m1().page_rows(SCHEMA))
    assert not found, found


# ---------- section 6.3: the edge cases ----------


def test_edge_max_mde_1_admits_one_conversation_and_prints_a_plan_not_a_refusal(folder: Folder) -> None:
    """``--max-mde 1`` admits every design: one conversation plans, exit 0, and its ``design_mde``
    has ``mde`` null and ``flaggable`` false (section 2.8)."""
    r = folder.sweep("one.toml", "--dry-run", "--json", "--max-mde", "1")
    assert r.code == 0, r.err
    document = strict(r.out)
    assert document["verdict"] == "plan"
    assert (document["design_mde"]["mde"], document["design_mde"]["flaggable"]) == (None, False)
    assert not set(ELEVEN) & set(document)


@pytest.mark.parametrize("spec, code, said", [
    (spec_toml(2, *SMALL, target=""), 2, "no target to run"),
    (spec_toml(2, *SMALL) + "\n[cost]\nusd_per_rolout = 0\n", 1, "is not a key of [cost]"),
], ids=["missing-target", "unknown-cost-key"])
def test_edge_a_refusal_for_another_reason_wins_and_prints_no_document(spec: str, code: int, said: str, folder: Folder) -> None:
    """A design the gate would refuse that is first refused for another reason (no target, an
    unknown ``[cost]`` key): that refusal, as before, and never the gate's document.

    Amended 2026-12-14: a refused dry run now prints a ``refused`` document whatever the reason,
    so the unknown ``[cost]`` key (exit 1) prints one with ``reason`` ``spec``, its sentence the
    ``error:`` line, and none of the gate's keys. Before, stdout was asserted empty for both
    cases. The missing target is a wrong command line (exit 2) and still prints nothing."""
    path = folder.root / "first.toml"
    path.write_text(spec, encoding="utf-8")
    r = folder.sweep(path.name, "--dry-run", "--json")
    assert r.code == code, r.text
    if code == 2:
        assert r.out == "", r.text
    else:
        document = strict(r.out)
        assert (document["verdict"], document["reason"]) == ("refused", "spec"), document
        assert document["sentence"] == error_line(r) and document["next"] == next_lines(r), (document, r.err)
        assert not [key for key in ELEVEN[1:] if key in document], sorted(document)
    assert said in error_line(r)
    assert "underpowered" not in r.err
    fixed = folder.sweep(path.name, "--dry-run", "--json", "--target", MOCK) if code == 2 else None
    if fixed is not None:
        assert fixed.code == 1 and strict(fixed.out)["verdict"] == "refused", fixed.err


def test_edge_a_resume_at_its_own_change_plans_as_before(folder: Folder) -> None:
    """``--resume`` reads the run's own design: at the change it was planned at it plans, with
    Fisher's reading alone and no ``design_paired``; refused only by a smaller change asked for."""
    r = folder.sweep("small.toml", "--resume", "part", "--dry-run", "--json")
    assert r.code == 0, r.err
    document = strict(r.out)
    assert document["verdict"] == "plan" and "design_paired" not in document
    assert document["design_mde"]["test"] == "fisher"


@pytest.mark.parametrize("mode", MODES)
def test_edge_your_cloud_account_refuses_with_the_same_document_and_starts_nothing(
        mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate runs before anything is started: on the cloud backend (the fakes) the refusal is
    the same document as on this machine but for the plan, which names the backend and carries
    ``plan.cloud`` as a plan does; no node, no job, no ledger line, and nothing started but the
    readiness check's probe, which runs before the gate as it did in 0.5.0.

    Amended 2026-12-06 (an outside review of these tests found this edge run with ``--dry-run``
    alone, where the cloud backend starts nothing even when the gate passes, so a build that
    started the cluster or a job on a ``--yes`` sweep before the gate, passed): run with
    ``--dry-run`` and with ``--yes``. Before, ``--dry-run`` only, asserting no node left running,
    no ledger line, no job and only the probe started. Now also, in each mode: no call to the
    coordinator or the cluster, no instance ever launched, no run in the store, and the fakes
    record under ``--yes`` exactly what they record under ``--dry-run``."""
    from rb_cloud_support import Pool, cloud_table
    from rb_cloud_support import world as cloud_world

    pool = Pool(2)
    try:
        with cloud_world(tmp_path, monkeypatch, pool) as w:
            w.aws_state(quota=40)
            w.write_spec(table=cloud_table(), replicates=32)

            def touched() -> dict[str, Any]:
                return {
                    "software": [start["argv"] for start in w.software_starts()],
                    "aws": [call["argv"] for call in w.aws_calls()],
                    "management": w.routes(),
                    "jobs": w.jobs(),
                    "instances": w.instances(),
                    "ledger": w.ledger(),
                    "runs": [entry["run_id"] for entry in w.runs()],
                }

            typed = ("sweep", w.spec.name, "--target", "bu_targets.cloud:quick", mode, "--json", "--max-mde", "0.4",
                     "--salt", SALT)
            local = w.run(*typed, "--backend", "local")
            before = touched()
            cloud = w.run(*typed, "--backend", "cloud")
            assert local.code == cloud.code == 1, (local, cloud)
            # The readiness check's probe runs before the gate, as it always has; nothing else does.
            seen = touched()
            assert all("probe" in argv for argv in seen["software"]), seen["software"]
            assert w.not_terminated() == [] and w.ledger() == [] and w.jobs() == []
            assert (seen["management"], seen["instances"], seen["runs"]) == ([], [], []), seen
            if mode == "--yes":
                # The same refusal under --dry-run, run next in the same fakes, adds what the --yes
                # refusal added to what was called (the readiness check's own calls) and nothing else.
                dry = w.run(*[("--dry-run" if word == "--yes" else word) for word in typed], "--backend", "cloud")
                assert dry.code == 1 and strict(dry.out)["verdict"] == "refused", dry
                after = touched()
                for key in ("software", "aws"):
                    assert after[key][len(seen[key]):] == seen[key][len(before[key]):], (key, before[key], seen[key], after[key])
                for key in ("management", "jobs", "instances", "ledger", "runs"):
                    assert after[key] == seen[key] == [], (key, after[key])
            here, there = strict(local.out), strict(cloud.out)
            assert there["verdict"] == "refused" and there["plan"]["backend"] == "cloud"
            assert isinstance(there["plan"].get("cloud"), dict) and "cloud" not in here["plan"]
            same = [*ELEVEN, "sentence", "design_mde", "design_paired", "run_salt"]
            assert {key: there[key] for key in same} == {key: here[key] for key in same}
            planned = w.run(*typed[:4], "--dry-run", "--json", "--max-mde", "1", "--salt", SALT, "--backend", "cloud")
            assert planned.code == 0, planned
            assert set(strict(planned.out)["plan"]["cloud"]) == set(there["plan"]["cloud"])
    finally:
        pool.stop()


#: A stand-in Modal package that writes down every name of it reached, then fails loudly, so a
#: test can tell nothing of it was used even where the failure is caught.
RECORDING_MODAL = '''\
from pathlib import Path

__version__ = "99.0.0"


class StandInUsed(AttributeError):
    pass


def __getattr__(name):
    if not name.startswith("__"):
        with open(Path(__file__).resolve().parents[1] / "modal-reached.txt", "a", encoding="utf-8") as fh:
            fh.write(name + "\\n")
    raise StandInUsed(f"the stand-in modal package was used: modal.{name}")
'''


@pytest.mark.parametrize("mode", MODES)
def test_edge_modal_refuses_with_the_same_document_and_reaches_into_nothing(mode: str, folder: Folder, tmp_path: Path) -> None:
    """On Modal (a stand-in package that fails loudly if used) the gate's refusal is the document,
    its plan on ``modal``; nothing of the package is reached.

    Amended 2026-12-06 (an outside review of these tests found this edge run with ``--dry-run``
    alone, where Modal is called for nothing even when the gate passes, so a build that called
    Modal on a ``--yes`` sweep before the gate, passed): run with ``--dry-run`` and with ``--yes``,
    the stand-in writing down each name of it reached. Before, ``--dry-run`` only, asserting the
    stand-in's failure was not in stderr and no store was written. Now also, in each mode: no name
    of the package was reached, even one whose failure was caught, and stdout is the same document
    in both modes."""
    import test_pf1_look as pf1

    fake = tmp_path / "fake-modal"
    (fake / "modal").mkdir(parents=True)
    (fake / "modal" / "__init__.py").write_text(RECORDING_MODAL, encoding="utf-8")
    reached = fake / "modal-reached.txt"
    home = tmp_path / "home"
    home.mkdir()
    argv = ["--store", str(tmp_path / "runs"), "sweep", str(folder.root / "fisher.toml"), "--backend", "modal",
            "--est-seconds", "10", "--json", "--salt", SALT]
    r = pf1.prove([*argv, mode], home=home, cwd=folder.root, paths=(fake,))
    assert r.code == 1, r.err
    document = strict(r.out)
    assert document["verdict"] == "refused" and document["plan"]["backend"] == "modal"
    assert document["reading"] == "fisher" and document["replicates_needed"] == 108
    assert "stand-in" not in r.err and not (tmp_path / "runs").exists()
    assert not reached.exists(), reached.read_text(encoding="utf-8")
    if mode == "--yes":
        dry = pf1.prove([*argv, "--dry-run"], home=home, cwd=folder.root, paths=(fake,))
        assert dry.code == 1 and {k: v for k, v in strict(dry.out).items() if k != "next"} == \
            {k: v for k, v in document.items() if k != "next"}, dry.err


#: A Ctrl-C while the gate reads the design.
INTERRUPT_IN_THE_GATE = """\
import poisson_prove.core._ops as _ops


def _interrupted(*args, **kwargs):
    raise KeyboardInterrupt


_ops.check_power = _interrupted
"""

#: No network: any connection or name lookup raises.
NO_NETWORK = """\
import socket


def _refused(*args, **kwargs):
    raise OSError("the network is not reachable in this test")


socket.socket.connect = _refused
socket.create_connection = _refused
socket.getaddrinfo = _refused
"""


def _child(folder: Folder, tmp_path: Path, prelude: str, *words: str, **env: str) -> Result:
    import test_pf1_look as pf1

    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    r = pf1.prove_with(prelude, ["--store", str(tmp_path / "runs"), "sweep", *words], home=home, cwd=folder.root, **env)
    return Result(r.code, r.out, r.err)


@pytest.mark.parametrize("mode", MODES)
def test_edge_ctrl_c_before_the_gates_answer_exits_130_with_nothing_written(mode: str, folder: Folder, tmp_path: Path) -> None:
    """Ctrl-C before the gate answers: exit 130, the interrupted document (verdict ``stopped``,
    the envelope and ``stopped_by``), no refusal and no store.

    Amended 2026-12-14: a sweep interrupted before anything was written now says what stopped it:
    ``stopped_by`` is ``interrupt``, and ``signal`` names the signal when one caused it. Here the
    interrupt is raised inside the process in both modes and no signal is sent, so there is no
    ``signal`` key. Before, the document was asserted to hold the envelope's four keys alone."""
    r = _child(folder, tmp_path, INTERRUPT_IN_THE_GATE, "fisher.toml", mode, "--json")
    assert r.code == 130, r.text
    document = strict(r.out)
    assert document["verdict"] == "stopped" and set(document) == {*ENVELOPE, "stopped_by"}, document
    assert document["stopped_by"] == "interrupt", document
    assert "error:" not in r.err
    assert not (tmp_path / "runs").exists()


def test_edge_the_gate_needs_no_network_and_no_key(folder: Folder, tmp_path: Path) -> None:
    """No network, no key: with every connection refused and no key in the environment the gate's
    refusal is the document."""
    keys = {name: "" for name in os.environ if name.endswith(("_API_KEY", "_TOKEN", "_SECRET_ACCESS_KEY"))}
    r = _child(folder, tmp_path, NO_NETWORK, "fisher.toml", "--dry-run", "--json", **keys)
    assert r.code == 1, r.text
    assert strict(r.out)["verdict"] == "refused"


def test_edge_the_bytes_of_the_document_are_the_ones_a_process_prints(folder: Folder, tmp_path: Path) -> None:
    """The document in a process of its own, as a tool reads it: one strict document on stdout,
    exit 1, the ``error:`` line on stderr; and into a stdout that is not UTF-8, the same document."""
    r = _child(folder, tmp_path, "", "example.toml", "--replicates", "20", "--dry-run", "--json", "--salt", SALT)
    assert r.code == 1
    document = strict(r.out)
    assert r.err.startswith("error: ") and document["sentence"] == error_line(r)
    ascii_out = _child(folder, tmp_path, "", "example.toml", "--replicates", "20", "--dry-run", "--json", "--salt", SALT,
                       PYTHONIOENCODING="ascii")
    assert ascii_out.code == 1 and strict(ascii_out.out) == document


def test_edge_the_look_rule_9_has_its_dated_note() -> None:
    """The look (LR-36): ``docs/cli-look.md``'s rule 9 keeps errors on stderr, and Prove's notes on
    it, ``docs/cli-look-notes.md``, have a dated item naming rule 9 that says the power gate's
    refusal prints its document on stdout, verdict ``refused``, on exit 1. From 0.7.0 the look file
    is the shared page, byte for byte, and Prove's dated notes are in the notes file."""
    text = (DOCS / "cli-look.md").read_text(encoding="utf-8")
    start = text.index("9. **`--json` makes stdout exactly one strict JSON document.**")
    end = text.find("\n10. ", start)
    rule = text[start:end if end != -1 else None]
    assert "errors stay on stderr, in text." in rule, rule
    notes = (DOCS / "cli-look-notes.md").read_text(encoding="utf-8")
    items = [" ".join(item.split()) for item in re.split(r"^- ", notes, flags=re.M)[1:]]
    found = [item for item in items if re.match(r"20\d\d-\d\d-\d\d: rule 9\b", item) and "`refused`" in item]
    assert len(found) == 1, items
    (note,) = found
    assert "stdout" in note and "exit 1" in note, note


# ---------- section 6.4 and 9: the docs and the CHANGELOG ----------


def test_docs_the_sweep_page_shows_the_refusals_document_and_says_exit_1_is_unchanged() -> None:
    """Section 6.4: ``docs/commands/sweep.md`` shows the refusal's document (verdict ``refused``,
    ``replicates_needed``, ``offered``, ``earlier_run``) under its refusal examples and in its
    ``--json`` section, and its line for exit 1 says a refusal of the gate prints it with ``--json``."""
    text = (DOCS / "commands" / "sweep.md").read_text(encoding="utf-8")
    assert '"verdict": "refused"' in text
    for key in ("replicates_needed", "offered", "earlier_run", "earlier_replicates"):
        assert f"`{key}`" in text or f'"{key}"' in text, key
    examples = text.index("too few to catch a change of 0.20")
    json_section = text.index("## What the target prints, with `--json`")
    shown = text.index('"verdict": "refused"')
    assert examples < shown, "the document is shown under the refusal examples"
    (exit_1,) = [block for block in text.split("\n- ") if block.startswith("`1`")]
    assert "refused" in exit_1 and "--json" in exit_1, exit_1
    (json_item,) = [block for block in text.split("\n- ") if block.startswith("`--json` prints")]
    assert "`refused`" in json_item, json_item
    assert examples < json_section


def test_docs_the_recipe_gives_tools_the_number_in_one_sentence() -> None:
    """Section 6.4: the too-small-to-tell recipe says, for tools, that ``--json`` gives the
    replicates as ``replicates_needed``."""
    text = (DOCS / "recipes" / "when-it-says-too-small-to-tell.md").read_text(encoding="utf-8")
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if "replicates_needed" in s]
    assert len(sentences) >= 1 and all("--json" in s for s in sentences), sentences


def test_docs_the_changelog_says_the_refusal_prints_a_document_and_to_read_the_exit_code() -> None:
    """Section 9: the 0.6.0 entry's Changed list says a refused sweep with ``--json`` now prints a
    document with verdict ``refused`` and its numbers, and that a tool reads the exit code."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = text[text.index("## 0.6.0"):text.index("## 0.5.0")]
    changed = entry[entry.index("### Changed"):]
    changed = changed[:changed.find("\n### ", 4)] if "\n### " in changed[4:] else changed
    (item,) = [block for block in changed.split("\n- ") if "`refused`" in block]
    for word in ("--json", "replicates_needed", "offered", "earlier_run", "exit code", "stdout"):
        assert word in item, (word, item)


# ---------- section 6.5: what the lab reads ----------


def _raw(text: str, key: str) -> str:
    """A top-level key's value as the document's own characters (the lab's exact reader)."""
    found = re.search(rf'^  "{key}": (.*?),?$', text, flags=re.MULTILINE)
    assert found, key
    return found.group(1)


@pytest.mark.parametrize("name", list(CASES))
def test_lab_the_numbers_are_written_as_the_lab_reads_them(name: str, folder: Folder) -> None:
    """Section 6.5: the lab reads ``replicates_needed`` and ``earlier_replicates`` as whole numbers
    written in digits alone, above nothing; ``earlier_run`` as any non-null value; and LR-35's
    ``offered`` is the ``next:`` command's ``--max-mde``, the same characters."""
    r, document = refused(folder, name)
    assert re.fullmatch(r"[1-9][0-9]*", _raw(r.out, "replicates_needed")), _raw(r.out, "replicates_needed")
    replicates = _raw(r.out, "earlier_replicates")
    assert replicates == "null" if CASES[name].earlier is None else re.fullmatch(r"[1-9][0-9]*", replicates), replicates
    if document["offered"] is not None:
        typed = [option(line, "--max-mde") for line in document["next"] if line.startswith(COMMAND + " ")]
        assert _raw(r.out, "offered") in typed, (_raw(r.out, "offered"), typed)
    else:
        assert all(option(line, "--max-mde") in (None, "0.4", "0.2") for line in document["next"] if line.startswith(COMMAND + " "))
    first = [line for line in document["next"] if line.startswith(COMMAND + " ")][0]
    if CASES[name].earlier is None:
        assert option(first, "--replicates") == str(document["replicates_needed"])
    else:
        assert "--pair-with" not in shlex.split(first) and option(first, "--replicates") == str(document["replicates_needed"])


# ---------- a reading with no limit at some base rates; a short earlier run's count ----------


TWO = ("search",), (0.3, 0.55), ("violated",)


def test_edge_a_reading_with_no_limit_at_the_middle_base_rates_names_the_one_it_has_and_prints_no_nan(tmp_path: Path) -> None:
    """Two conditions at seven replicates and ``--max-mde 0.5``: Fisher's reading can flag a lone
    condition (``flaggable`` true), but from the base rates in the middle no change they leave room for
    reaches the power. Its ``mde`` is the largest limit of the rates that have one, 0.845 at 0.075, and
    not null. The first sweep's plan carries that record; a resume, read with Fisher's test alone, is
    refused on it. Neither prints "nan" anywhere: the refusal's sentence names the limit, and
    ``offered``, ``replicates_needed`` and the ``next:`` commands are numbers and commands that pass
    the gate."""
    from test_worst_base_rate_limit import largest, rises

    want = largest("fisher", 7, 2)
    assert (want.base, round(want.limit, 4)) == (0.075, 0.8454)
    assert any(r.limit is None for r in rises("fisher", 7, 2) if 0.2 < r.base < 0.5)
    root = tmp_path / "two"
    root.mkdir()
    (root / "two.toml").write_text(spec_toml(7, *TWO), encoding="utf-8")
    here = Folder(root)
    first = here.sweep("two.toml", "--max-mde", "0.5", "--dry-run", "--json")
    assert "nan" not in first.text.lower(), first.text[-800:]
    fisher = strict(first.out)["design_mde"]
    assert fisher["test"] == "fisher" and fisher["flaggable"] is True, fisher
    assert (fisher["mde"], fisher["base_rate"]) == pytest.approx((want.limit, want.base), abs=1e-9), fisher
    assert here.sweep("two.toml", "--max-mde", "1", "--max-rollouts", "3", "--yes", "--name", "part").code == 3
    r = here.sweep("two.toml", "--resume", "part", "--max-mde", "0.5", "--dry-run", "--json")
    assert r.code == 1, r.text[-800:]
    assert "nan" not in r.text.lower(), r.text
    document = strict(r.out)
    assert document["verdict"] == "refused" and document["reading"] == "fisher", document
    assert document["mde"] == fisher["mde"], document
    assert document["design_mde"] == fisher, document
    assert error_line(r) == document["sentence"]
    assert "would be flagged for a change of 0.845 at its worst base rate, 0.075" in document["sentence"]
    assert isinstance(document["offered"], float) and type(document["replicates_needed"]) is int
    assert document["offered"] >= document["mde"], document
    nexts = next_lines(r)
    assert nexts == document["next"] and len(nexts) == 2, nexts
    for line in nexts:
        assert _passes(here.follow(line)), line


def test_edge_a_short_earlier_run_that_can_flag_nothing_gives_most_conditions(folder: Folder) -> None:
    """Paired with a run of two replicates, no lone condition of the pair can be flagged:
    ``most_conditions`` is the count at the earlier run's size, as the third refusal gives it, while
    ``mde`` and ``offered`` stay null. The ``next:`` lines are the new baseline's, and none says to
    sweep fewer conditions."""
    r, document = refused(folder, "earlier-unflaggable")
    assert document["mde"] is None and document["offered"] is None, document
    expected = ref_most_conditions(2, 1, ("mcnemar",))
    assert type(document["most_conditions"]) is int and document["most_conditions"] == expected, (document["most_conditions"], expected)
    assert not any("fewer conditions" in line for line in document["next"]), document["next"]
