"""The lab release, module M5: one conversation, by config and seed. The frozen tests for
invariants O1 to O14 and the edge cases of the Lab Release Spec, section 7 (LR-38 to LR-42 as
ruled 2026-11-28; ``--config @PATH`` as ruled 2026-12-05).

Amended 2026-12-06 by the spec's lab amendment (M5L-1, M5L-4, M5L-8, ruled 2026-12-06 10:26;
M5 Session A2): O15, O16, O17 and O14's added sentence, in the section at the end. A named case
installs the spec's ``[capture]`` and a plain trial does not (M5L-1, so the ``[capture]`` edge test
moved); a trial's call that was made and failed prints a ``failed`` document under ``--json``,
exit 1 unchanged (M5L-4, so O10's failed-call test moved); ``poisson_prove.store.config_hash`` is
among the page's Python names (M5L-8).

What M5 promises, in one line: ``poisson-prove sweep --try --config JSON --seed N`` calls the
rollout once, in a process of its own, on the case and seed given, as a stored conversation was
called, stores nothing and is not sized by the power gate; ``sweep --try --json``'s ``try`` object
gains ``in_spec``; ``inspect`` prints that command for the episode it shows, and its second Python
line runs as Python; ``docs/stability.md`` states what holds. No test here calls a model, a cloud
account or any paid service: the rollouts are written by the tests, or are the packaged example's
and the demo's keyless agents.

**Words used below.** A *named case* is a ``--try`` given ``--config``, ``--seed`` or both; a
*plain trial* is a ``--try`` given neither. *The counting rollout* writes each ``(cfg, seed)`` it is
called with to the file ``M5_CALLS`` names, outside the folder the command runs in, with each
value's Python type, the keys in the order the rollout got them, its process id, its working
directory and the file it was imported from; it returns an Episode whose ``t`` is ``seed % 10``.

**Readings, named here** (each a point the spec leaves open, read one way and lettered).

- (a) *Off a terminal.* Every command runs with a stdin that is not a terminal unless it tests the
  question, and with ``--yes`` unless it tests the question or the order of the checks. Most run
  in this process through ``cli.main``; the call itself is always in a process of its own, as
  ``--try`` makes it. Those that need a real interrupt, a POSIX shell or a terminal's width run
  the installed command.
- (a2) *A printed command's words* are read as ``/bin/sh`` reads them (``sh_words``), since a
  ``next:`` line is written for a POSIX shell and Python's ``shlex`` reads an escaped ``$`` or
  backquote inside double quotes otherwise than a shell does.
- (b) *An ``error:`` line that names the option and what it takes* (O8): the line holds the
  option's name as typed (``--config``, ``--seed``, and for the combinations every option named
  in the spec's table row); for ``--config`` it also holds the word ``JSON`` (any case), or the
  path for ``@PATH``; for ``--seed`` it holds the range's top, written ``9223372036854775807``,
  ``2^63``, ``2**63`` or ``2⁶³``. The rest of the wording is the build's.
- (c) *``in_spec``'s place.* §7.3 prints it last, but key order is not promised (§2.1), so the
  tests read the key, not its place.
- (d) *The named case's text line* (§7.3, "the text"): a detail line labelled ``case`` directly
  under the ``seed`` line, on a named case only; its words differ between a case that is one of
  the spec's conditions and one that is not. The words themselves are the build's.
- (e) *O10's "that line, run with ``--yes``"*: the ``next:`` line is split as a POSIX shell splits
  it, ``--yes`` appended, and run; the call it makes is read from the counting rollout. A timeout's
  line is read for its words only (it does not carry ``--episode-timeout``, so run again it would
  wait out the 300 s limit).
- (f) *O11's baseline* is what main 35606d3 printed, kept in ``tests/fixtures/try-main-35606d3``
  (printed by ``print_main`` below from main's own code; its README says how). The duration is set
  aside in the ``ok`` line and in ``sentence``, which carries the same words, and ``seconds`` in
  the ``try`` object; the folder the commands ran in is written ``{root}`` in the kept text.
- (g) *O12's "one line on an 80-column terminal"*: ``inspect`` is run on a terminal 80 columns
  wide, and the ``next:`` line it prints piped appears whole on one line of what the terminal
  shows.
- (h) *O13's two lines* are run as ``python -c`` of the import line, then the call line assigned
  to a name, then a print of the Episode's ``outcome`` and ``t``: that adds nothing to either
  line. The config holds a string with the words ``true`` and ``null`` in it, so a line written
  by replacing those words in JSON text does not pass.
- (i) *O14's page tables* are read with the contract tests' own readers
  (``test_lr_m1_contract``): a table with ``Key``, ``Type`` and ``Present`` columns. Under the
  ``## One conversation`` heading, the ``reproduce`` table names ``reproduce`` and its keys as
  ``reproduce.module`` (with ``.function`` and so on after it, as the other tables write a key
  path); the ``episodes[]`` table names each item's keys as ``episodes[].config_hash`` (the same
  way). A table is told by the key path its rows start with.
- (j) *"A named case prints no ``note:`` about the design"* (O7): no ``note:`` line on a named
  case mentions flagging or ``--max-mde``.
- (k) *The help says a named case is not sized* (§7.3): the help paragraph of ``--config`` and the
  one of ``--seed`` each hold ``sized``, ``power`` or ``gate``.
- (l) *``[chaos]`` and ``[capture]`` reach no trial* (§7.5), observed from inside the rollout: a
  probe reads whether an injection block is open (``poisson_prove.chaos._BLOCK``, the block
  ``injecting`` opens around a sweep's call) and opens an OpenTelemetry span of its own. A sweep of
  the same spec is the control, showing the probe sees both when they are applied.
- (m) The docs and the CHANGELOG are pinned by facts (backticked names, a command's words), not
  sentences.
- (n) *A provider was installed* (O15): the probe rollout writes into its Episode's ``meta`` under
  ``provider`` whether ``opentelemetry.trace.get_tracer_provider()`` is an SDK ``TracerProvider``
  when it is called, and opens two spans of its own, a step and inside it a ``chat`` model call
  with 3 tokens in and 5 out. "The span with the name the stored row's trace holds" is read as
  every span name the stored row's trace holds being in the named case's trace. The two Python
  lines are run as O13 runs them, by a caller that installs nothing.
- (o) *K3's endings* (O16) are made by rollouts that end that way. "A raise while the call's own
  process imports the target" is a module whose second import raises: the check imports it first,
  in a process of its own, and the call's own process second (measured at d4f16b0); the count is
  reset before each command.
- (p) *O16's "stderr is d4f16b0's"* is read as: under ``--json`` stderr is byte for byte what the
  same command prints there without ``--json`` (equal at d4f16b0, measured), and that text is
  held by K3. ``next`` is the list of stderr's ``next:`` lines.
- (q) *The ``failed`` document*: ``schema``, ``verdict`` and ``sentence`` first and ``next`` last;
  no ``try``; ``call`` holds at least section 7.3's eight keys (a key may be added within ``/1``).
  The page's ``call.ended`` and ``call.during`` rows are compared with section 2.2's as sets of
  words.

**Placement.** The code suite (no mark): every case runs on this machine, keyless. O4 makes up to
24 trial calls.

**Invariant-to-test map**

| invariant | tests |
|---|---|
| O1 both named | ``test_o1_*`` |
| O2 ``--config`` alone | ``test_o2_*`` |
| O3 ``--seed`` alone | ``test_o3_*`` |
| O4 it is the stored conversation's call | ``test_o4_*`` |
| O5 ``in_spec`` | ``test_o5_*`` |
| O6 nothing is stored | ``test_o6_*`` |
| O7 a named case is not sized | ``test_o7_*`` |
| O8 wrong command lines | ``test_o8_*`` |
| O9 the order of the checks | ``test_o9_*`` |
| O10 ``--try``'s endings with a named case | ``test_o10_*`` |
| O11 a plain trial is unchanged but for ``in_spec`` | ``test_o11_*`` |
| O12 ``inspect``'s ``next:`` line | ``test_o12_*`` |
| O13 the two Python lines | ``test_o13_*`` |
| O14 the page | ``test_o14_*`` |
| section 7.3, options beside ``--try``, the text, the help | ``test_options_*``, ``test_text_*``, ``test_help_*`` |
| section 7.5 edge cases | ``test_edge_*`` |
| sections 7.6 and 9, docs and CHANGELOG | ``test_docs_*`` |
| O14's added sentence (M5L-4): the ``call`` rows, ``failed`` among the words | ``test_o14_*call*``, ``test_o14_a_printed_failed_*``; the words: ``test_lr_m1_contract`` S4 |
| O15 a named case installs ``[capture]`` (M5L-1); no trial applies ``[chaos]`` | ``test_o15_*``; ``test_edge_chaos_*`` |
| O16 a failed call is a document under ``--json`` (M5L-4) | ``test_o16_*``; ``test_o10_a_failed_named_call_*``; before the call: ``test_o8_*``, ``test_o9_*``, ``test_o7_a_plain_*``, ``test_o15_a_capture_spec_without_*`` |
| O17 ``config_hash`` on the page (M5L-8) | ``test_o17_*`` |
| section 7.3's options table, ``--max-cost`` without ``[cost]`` | ``test_options_max_cost_on_a_named_case_of_a_spec_with_no_cost_*`` |
"""

from __future__ import annotations

import ast
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from poisson_prove import cli
from poisson_prove.executor import derive_seed
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from wording_support import one_of_each

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
DOCS = ROOT / "docs"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "try-main-35606d3"
COMMAND = "poisson-prove"
SCHEMA = "poisson-prove.sweep/1"
SALT = "0123456789abcdef"
TOP = 2**63 - 1
MARKER = "# reproduce one episode"
PATCHED = "poisson_prove.examples.mock_agent:rollout_patched"


# ---------- the rollouts ----------

#: Every rollout here starts by saying it was called (reading of "the counting rollout" above).
HEAD = """\
import json, os, sys, time
from pathlib import Path

from poisson_prove import Episode


def _kinds(value):
    if isinstance(value, dict):
        return {key: _kinds(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_kinds(item) for item in value]
    return type(value).__name__


def _said(cfg, seed, **more):
    with open(os.environ["M5_CALLS"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"cfg": cfg, "keys": list(cfg), "kinds": _kinds(cfg), "seed": seed,
                             "seed_kind": type(seed).__name__, "pid": os.getpid(), "cwd": os.getcwd(),
                             "file": os.path.realpath(__file__), **more}) + "\\n")
        fh.flush()
"""

#: Each rollout's body after it said it was called.
BODIES = {
    "counting": 'return Episode(outcome=os.environ.get("M5_OUTCOME", "resolved"), t=seed % 10, horizon=20, meta={})',
    "raising": 'raise ValueError("no such ticket")',
    "sleeping": 'time.sleep(120)\n    return Episode(outcome="resolved", t=1, horizon=20)',
    "not_an_episode": "return 7",
    "undeclared": 'return Episode(outcome="mystery", t=1, horizon=20)',
    # Errors on one condition only, so a run holds errored rows beside good ones.
    "picky": 'if cfg.get("task_id") == "refund":\n        raise ValueError("refunds are closed")\n'
    '    return Episode(outcome="violated", t=seed % 10, horizon=20, meta={})',
}


def rollout_module(body: str) -> str:
    return HEAD + "\n\ndef rollout(cfg, seed):\n    _said(cfg, seed)\n    " + body + "\n"


#: A target whose import raises.
BROKEN = 'raise RuntimeError("this module cannot be imported")\n'

#: O13's rollout: the outcome says whether every value came with its JSON type.
TYPED = (
    HEAD
    + """

WANTED = {"flag": True, "none": None, "nested": {"deep": {"k": False}, "inner": [1.5, 2.5, "x"]},
          "name": "caf\\u00e9: it's true, null and false", "rate": 1.0}


def rollout(cfg, seed):
    _said(cfg, seed)
    right = cfg == WANTED and _kinds(cfg) == _kinds(WANTED)
    return Episode(outcome="typed" if right else "mistyped", t=seed % 10, horizon=20, meta={})
"""
)

#: Section 7.5's probe: whether an injection block is open, and an OpenTelemetry span of its own.
PROBE = (
    HEAD
    + """

def rollout(cfg, seed):
    from poisson_prove import chaos
    from opentelemetry import trace

    block = getattr(chaos, "_BLOCK", None) is not None
    with trace.get_tracer("m5-probe").start_as_current_span("llm call") as span:
        span.set_attribute("gen_ai.system", "probe")
    _said(cfg, seed, block=block)
    return Episode(outcome="resolved", t=1, horizon=20, meta={"block": block})
"""
)


# ---------- the specs ----------

FIRST = {"task_id": "search", "tool_fail_rate": 0.5}
LAST = {"task_id": "refund", "tool_fail_rate": 1.0}
CONDITIONS = [
    FIRST,
    {"task_id": "search", "tool_fail_rate": 1.0},
    {"task_id": "refund", "tool_fail_rate": 0.5},
    LAST,
]


def spec_toml(
    *,
    target: str = "counting:rollout",
    replicates: int = 200,
    tasks: Sequence[str] = ("search", "refund"),
    rates: Sequence[float] | None = (0.5, 1.0),
    outcomes: Sequence[str] = ("resolved", "unresolved", "violated"),
    failures: Sequence[str] = ("unresolved",),
    extra: str = "",
) -> str:
    """Four conditions at 200 replicates by default: the gate admits a plain trial of it."""
    axes = f'[axes.task_id]\ntype = "categorical"\nvalues = {json.dumps(list(tasks))}\n\n'
    if rates is not None:
        axes += (
            f'[axes.tool_fail_rate]\ntype = "continuous"\nvalues = {json.dumps(list(rates))}\n\n'
        )
    if not tasks:
        axes = ""
    return (
        f'target = "{target}"\ntarget_id = "m5"\nt_unit = "steps"\nreplicates = {replicates}\n\n{axes}'
        f"[declare]\noutcomes = {json.dumps(list(outcomes))}\nfailures = {json.dumps(list(failures))}\n"
        + extra
    )


#: The three gate refusals a trial can meet, each with the spec's first condition (section 6.1;
#: the designs ``test_lr_m4_refusal`` names fisher, paired and none). The fourth needs
#: ``--pair-with``, which ``--try`` refuses.
GATED = {
    "fisher": (
        spec_toml(replicates=107, tasks=("search",), rates=(0.3,), failures=("violated",)),
        {"task_id": "search", "tool_fail_rate": 0.3},
    ),
    "paired": (
        spec_toml(
            replicates=20,
            tasks=("search", "checkout", "refund"),
            rates=(0.0, 0.3, 0.55),
            failures=("timeout", "violated"),
            outcomes=("resolved", "timeout", "violated"),
        ),
        {"task_id": "search", "tool_fail_rate": 0.0},
    ),
    "none": (
        spec_toml(replicates=1, tasks=("search",), rates=(0.3,), failures=("violated",)),
        {"task_id": "search", "tool_fail_rate": 0.3},
    ),
}


# ---------- running Prove ----------


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str

    @property
    def text(self) -> str:
        return self.out + self.err

    @property
    def errors(self) -> list[str]:
        return [
            line[len("error: ") :] for line in self.err.splitlines() if line.startswith("error: ")
        ]

    @property
    def notes(self) -> list[str]:
        return [
            line.split("note: ", 1)[1]
            for line in self.err.splitlines()
            if line.lstrip().startswith("note: ")
        ]

    @property
    def nexts(self) -> list[str]:
        return [
            line.split("next: ", 1)[1]
            for line in self.text.splitlines()
            if line.lstrip().startswith("next: ")
        ]


class Terminal(io.StringIO):
    """A stdin that says it is a terminal, holding what is typed at the question."""

    def isatty(self) -> bool:
        return True


class CtrlC(Terminal):
    """A terminal at which Ctrl-C is pressed at the question."""

    def readline(self, *args: Any) -> str:
        raise KeyboardInterrupt


@dataclass(frozen=True)
class Here:
    """A folder with the rollouts and the specs, and the file the rollouts write their calls to,
    outside it."""

    root: Path
    log: Path
    home: Path

    def run(self, *argv: str, stdin: io.StringIO | None = None) -> Result:
        out, err = io.StringIO(), io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            code = cli.main(
                list(argv),
                stdout=out,
                stderr=err,
                stdin=stdin if stdin is not None else io.StringIO(),
            )
        finally:
            os.chdir(cwd)
        return Result(code, out.getvalue(), err.getvalue())

    def tried(self, *words: str, json_: bool = True) -> Result:
        """``sweep --try WORDS --yes`` (and ``--json``)."""
        return self.run("sweep", "--try", *words, "--yes", *(["--json"] if json_ else []))

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def forget(self) -> None:
        self.log.unlink(missing_ok=True)

    def follow(self, line: str, *more: str) -> Result:
        """A ``next:`` line run as a POSIX shell splits it."""
        words = sh_words(line)
        assert words[0] == COMMAND, line
        return self.run(*words[1:], *more)

    def child_env(self, **more: str) -> dict[str, str]:
        bin_ = Path(sys.executable).parent
        env = {
            "PATH": f"{bin_}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "HOME": str(self.home),
            "PYTHONPATH": str(SRC),
            "M5_CALLS": str(self.log),
            "LANG": "C.UTF-8",
            "PYTHONIOENCODING": "utf-8",
            "OPENBLAS_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
        }
        if "M5_OUTCOME" in os.environ:
            env["M5_OUTCOME"] = os.environ["M5_OUTCOME"]
        env.update(more)
        return env


def make(base: Path, monkeypatch: pytest.MonkeyPatch, *, spec: str | None = None) -> Here:
    root, home = base / "work", base / "home"
    root.mkdir(parents=True)
    home.mkdir(parents=True, exist_ok=True)
    for name, body in BODIES.items():
        (root / f"{name}.py").write_text(rollout_module(body), encoding="utf-8")
    (root / "broken_import.py").write_text(BROKEN, encoding="utf-8")
    (root / "typed_target.py").write_text(TYPED, encoding="utf-8")
    (root / "probe.py").write_text(PROBE, encoding="utf-8")
    (root / "prove.toml").write_text(spec if spec is not None else spec_toml(), encoding="utf-8")
    for name, (text, _) in GATED.items():
        (root / f"{name}.toml").write_text(text, encoding="utf-8")
    log = base / "calls.jsonl"
    monkeypatch.setenv("M5_CALLS", str(log))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("M5_OUTCOME", raising=False)
    return Here(root, log, home)


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Here:
    return make(tmp_path, monkeypatch)


#: The modules the tests' folders hold. A sweep run in this process imports its target here, so
#: each is forgotten around every test: the next test's folder has its own file of that name.
OWN_MODULES = (
    *BODIES,
    "broken_import",
    "typed_target",
    "probe",
    "deep",
    "prove_rollout",
    "support_bot",
    "prompts",
)


@pytest.fixture(autouse=True)
def _no_store_variables(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
        monkeypatch.delenv(name, raising=False)
    for name in OWN_MODULES:
        sys.modules.pop(name, None)
    yield
    for name in OWN_MODULES:
        sys.modules.pop(name, None)


def strict(text: str) -> dict[str, Any]:
    """One strict JSON document and nothing else: no NaN, no infinity, an object, one newline."""

    def refuse(word: str) -> Any:
        raise AssertionError(f"{word} in a strict JSON document")

    assert text.endswith("}\n") and text.count("\n}\n") <= 1, text[-300:]
    document = json.loads(text, parse_constant=refuse)
    assert isinstance(document, dict), text[:200]
    return document


def kinds(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: kinds(item) for key, item in value.items()}
    if isinstance(value, list):
        return [kinds(item) for item in value]
    return type(value).__name__


def as_json(cfg: Any) -> str:
    return json.dumps(cfg)


def sh_words(line: str) -> list[str]:
    """A command line split into words by a POSIX shell itself (``/bin/sh``), as a person who
    copies it runs it: Python's ``shlex`` does not read ``\\$`` or a backquote escaped inside
    double quotes."""
    done = subprocess.run(
        ["/bin/sh", "-c", f"printf '%s\\0' {line}"], capture_output=True, timeout=30
    )
    assert done.returncode == 0, (line, done.stderr)
    return done.stdout.decode("utf-8").split("\0")[:-1]


def option(words: Sequence[str], name: str) -> str | None:
    return words[list(words).index(name) + 1] if name in words else None


def details(out: str) -> list[tuple[str, str]]:
    """The ``  label  value`` lines of a result, in order."""
    found = []
    for line in out.splitlines():
        m = re.match(r"^  ([a-z_][a-z_' ]*?) {2,}(\S.*)$", line)
        if m:
            found.append((m.group(1), m.group(2)))
    return found


def tree(root: Path) -> dict[str, tuple[int, int]]:
    """Every file and folder under ``root``, with each file's size and mtime."""
    out = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        out[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns) if p.is_file() else (-1, 0)
    return out


def stored_rows(store: Path) -> list[dict[str, Any]]:
    """The one run of ``store``, as rows sorted by ``(config_hash, replicate_index)``."""
    st = Store(store)
    (run_id,) = [path.name for path in store.iterdir() if (path / "manifest.json").is_file()]
    frame = st.read(run_id).sort_values(["config_hash", "replicate_index"], kind="stable")
    return [dict(row._asdict()) for row in frame.itertuples(index=False)]


# ---------- O1: both named ----------

NESTED = {
    "task_id": "refund",
    "tool_fail_rate": 0.25,
    "policy": {"tier": "gold", "limits": [1, 2.5, "x"]},
    "tags": ["a", "b"],
    "note": None,
}
O1_CASES = {
    "the spec's last condition": (LAST, 7),
    "outside the grid with a nested object, an array and a null": (NESTED, 11),
    "an int on a float axis": ({"task_id": "search", "tool_fail_rate": 1}, 3),
    "seed 0": (LAST, 0),
    "seed 1": (LAST, 1),
    "seed 2**63 - 1": (LAST, TOP),
}


@pytest.mark.parametrize("case", list(O1_CASES))
def test_o1_both_named_call_the_rollout_once_on_that_case_and_seed_with_the_types_json_gives(
    case: str, here: Here
) -> None:
    """O1 (and PT.57 at ``--seed 0``): one call, ``cfg`` equal to the given object with every
    value of the type ``json.loads`` gives and its keys in the order given, ``seed`` the given
    ``int``; the ``try`` object's ``condition`` and ``seed`` are the ones given; exit 0."""
    cfg, seed = O1_CASES[case]
    r = here.tried("--config", as_json(cfg), "--seed", str(seed))
    assert r.code == 0, r.text[-1500:]
    (call,) = here.calls()
    given = json.loads(as_json(cfg))
    assert call["cfg"] == given and call["kinds"] == kinds(given) and call["keys"] == list(given), (
        call
    )
    assert call["seed"] == seed and call["seed_kind"] == "int", call
    trial = strict(r.out)["try"]
    assert trial["condition"] == given and trial["seed"] == seed, trial
    assert re.search(rf'"seed": {seed}\b', r.out), r.out  # printed exactly, not as a float


# ---------- O2: --config alone ----------


def test_o2_config_alone_gets_the_seed_replicate_0_of_that_case_got_under_the_salt(
    here: Here,
) -> None:
    """O2: swept with ``--salt S``, the spec's last condition called by ``--config`` and
    ``--salt S`` gets the seed the stored run holds for it at replicate 0; a case outside the grid
    gets ``derive_seed(S, config_hash(C), 0)``."""
    swept = here.run(
        "--store", "runs", "sweep", "--yes", "--replicates", "2", "--max-mde", "1", "--salt", SALT
    )
    assert swept.code == 0, swept.text[-1500:]
    here.forget()
    (row,) = [
        row
        for row in stored_rows(here.root / "runs")
        if row["config"] == LAST and row["replicate_index"] == 0
    ]
    r = here.tried("--config", as_json(LAST), "--salt", SALT)
    assert r.code == 0, r.text[-1500:]
    (call,) = here.calls()
    assert call["cfg"] == LAST and call["seed"] == int(row["seed"]), (call, row["seed"])
    here.forget()
    outside = {"task_id": "lost-luggage", "tool_fail_rate": 0.9}
    r = here.tried("--config", as_json(outside), "--salt", SALT)
    assert r.code == 0, r.text[-1500:]
    (call,) = here.calls()
    assert call["cfg"] == outside and call["seed"] == derive_seed(SALT, config_hash(outside), 0), (
        call
    )


# ---------- O3: --seed alone ----------


def test_o3_seed_alone_calls_the_specs_first_condition_with_that_seed(here: Here) -> None:
    r = here.tried("--seed", "42")
    assert r.code == 0, r.text[-1500:]
    (call,) = here.calls()
    assert call["cfg"] == FIRST and call["seed"] == 42, call
    assert strict(r.out)["try"]["condition"] == FIRST


# ---------- O4: it is the stored conversation's call ----------

WORLDS = {
    "the packaged example": ("init", "--example"),
    "the demo": ("init", "--demo", "--with-setup"),
}


@pytest.mark.parametrize("world", list(WORLDS))
def test_o4_each_stored_row_called_again_by_its_config_and_seed_ends_as_it_was_stored(
    world: str, here: Here
) -> None:
    """O4: swept twice with one salt, the rows are the same (each rollout depends only on
    ``(cfg, seed)``); then each of the first twelve rows with an outcome and no error, called by
    ``--config`` and ``--seed``, prints that row's ``outcome`` and ``t``."""
    for name in ("prove.toml", "counting.py"):
        (here.root / name).unlink()
    made = here.run(*WORLDS[world])
    assert made.code == 0, made.text[-1500:]
    keys = ("config_hash", "replicate_index", "seed", "outcome", "t", "error")
    sides = []
    for store in ("a", "b"):
        swept = here.run(
            "--store",
            store,
            "sweep",
            "--yes",
            "--replicates",
            "2",
            "--max-mde",
            "1",
            "--salt",
            SALT,
        )
        assert swept.code == 0, swept.text[-1500:]
        sides.append(stored_rows(here.root / store))
    assert [[row[k] for k in keys] for row in sides[0]] == [
        [row[k] for k in keys] for row in sides[1]
    ], (
        f"{world}: two sweeps with one salt stored different rows, so its rollout does not depend only on (cfg, seed)"
    )
    good = [row for row in sides[0] if row["outcome"] is not None and row["error"] is None][:12]
    assert good, sides[0][:3]
    for row in good:
        r = here.tried("--config", as_json(row["config"]), "--seed", str(int(row["seed"])))
        assert r.code == 0, (row["config"], r.text[-1500:])
        trial = strict(r.out)["try"]
        assert (trial["outcome"], trial["t"]) == (row["outcome"], row["t"]), (
            row["config"],
            row["seed"],
            trial,
        )


# ---------- O5: in_spec ----------

O5_CASES = {
    "one of the spec's conditions as stored": (LAST, True),
    "its keys in another order": ({"tool_fail_rate": 1.0, "task_id": "refund"}, True),
    "1 for 1.0": ({"task_id": "refund", "tool_fail_rate": 1}, True),
    "an extra key": ({**LAST, "region": "eu"}, False),
    "a key missing": ({"task_id": "refund"}, False),
    "true for 1": ({"task_id": "refund", "tool_fail_rate": True}, False),
    "outside the grid": ({"task_id": "refund", "tool_fail_rate": 0.75}, False),
}


@pytest.mark.parametrize("case", list(O5_CASES))
def test_o5_in_spec_is_whether_the_case_hashes_as_one_of_the_specs_conditions_and_the_case_is_called_either_way(
    case: str, here: Here
) -> None:
    cfg, wanted = O5_CASES[case]
    r = here.tried("--config", as_json(cfg), "--seed", "5")
    assert r.code == 0, r.text[-1500:]
    trial = strict(r.out)["try"]
    assert trial["in_spec"] is wanted, trial
    (call,) = here.calls()
    assert call["cfg"] == cfg, call


def test_o5_an_empty_config_is_called_and_is_not_in_a_spec_with_axes(here: Here) -> None:
    """O5's ``{}`` case. A spec with no axes is refused by every verb at main 35606d3 ("has no
    [axes.*] tables"), so ``{}`` is held where it can be given: on a spec with axes it is called
    once and is not one of its conditions."""
    r = here.tried("--config", "{}", "--seed", "5")
    assert r.code == 0, r.text[-1500:]
    assert strict(r.out)["try"]["in_spec"] is False
    (call,) = here.calls()
    assert call["cfg"] == {}, call


def test_o5_every_plain_trial_is_in_the_spec(here: Here) -> None:
    r = here.tried()
    assert r.code == 0, r.text[-1500:]
    assert strict(r.out)["try"]["in_spec"] is True


# ---------- O6: nothing is stored ----------


@pytest.mark.parametrize("where", ["the default store", "a store named elsewhere"])
def test_o6_a_named_call_that_was_made_stores_nothing(
    where: str, here: Here, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere" / "kept"
    before = tree(here.root)
    words = ["--config", as_json(LAST), "--seed", "9"]
    r = here.run(
        *(["--store", str(elsewhere)] if where != "the default store" else []),
        "sweep",
        "--try",
        *words,
        "--yes",
    )
    assert r.code == 0, r.text[-1500:]
    assert len(here.calls()) == 1
    after = tree(here.root)
    assert after == before, sorted(set(after) ^ set(before))
    assert not elsewhere.exists() and not elsewhere.parent.exists()
    assert sorted(p.name for p in here.home.rglob("*")) == [], "the trial left a file under HOME"


# ---------- O7: a named case is not sized ----------


@pytest.mark.parametrize("refusal", list(GATED))
def test_o7_a_plain_trial_of_each_refused_design_is_refused_and_calls_nothing(
    refusal: str, here: Here
) -> None:
    r = here.tried(f"{refusal}.toml")
    assert r.code == 1, r.text[-1500:]
    document = strict(r.out)
    assert document["verdict"] == "refused" and document["schema"] == SCHEMA, document
    assert here.calls() == []


NAMED_WORDS = {"--config": ("config",), "--seed 0": ("seed",), "both": ("config", "seed")}


@pytest.mark.parametrize("named", list(NAMED_WORDS))
@pytest.mark.parametrize("refusal", list(GATED))
def test_o7_a_named_case_on_a_refused_design_is_called_once_and_says_nothing_of_the_design(
    refusal: str, named: str, here: Here
) -> None:
    """O7, reading (j): each of ``--config C``, ``--seed 0`` and both, on a design the gate
    refuses, calls the rollout once and exits 0, with no ``note:`` about the design."""
    first = GATED[refusal][1]
    words: list[str] = []
    if "config" in NAMED_WORDS[named]:
        words += ["--config", as_json(first)]
    if "seed" in NAMED_WORDS[named]:
        words += ["--seed", "0"]
    r = here.tried(f"{refusal}.toml", *words)
    assert r.code == 0, r.text[-1500:]
    assert strict(r.out)["verdict"] == "ok"
    (call,) = here.calls()
    assert call["cfg"] == first, call
    about_design = [note for note in r.notes if "flag" in note.lower() or "--max-mde" in note]
    assert about_design == [], about_design


# ---------- O8: wrong command lines ----------

SEED_TOP = ("9223372036854775807", "2^63", "2**63", "2⁶³")

#: The words after ``sweep``, and what the one ``error:`` line must hold (reading (b)).
O8_CASES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "--config not JSON": (("--try", "--config", "{task_id: refund}"), ("--config", "JSON")),
    "--config not an object": (("--try", "--config", "[1, 2]"), ("--config", "JSON")),
    "--config a string": (("--try", "--config", '"refund"'), ("--config", "JSON")),
    "--config with NaN": (("--try", "--config", '{"rate": NaN}'), ("--config", "JSON")),
    "--config with Infinity": (("--try", "--config", '{"rate": Infinity}'), ("--config", "JSON")),
    "--config with -Infinity": (("--try", "--config", '{"rate": -Infinity}'), ("--config", "JSON")),
    "--config with 1e400": (("--try", "--config", '{"rate": 1e400}'), ("--config", "JSON")),
    "--config with a key twice": (
        ("--try", "--config", '{"rate": 1, "rate": 2}'),
        ("--config", "JSON"),
    ),
    "--config with an integer beyond a float": (
        ("--try", "--config", '{"rate": 1' + "0" * 400 + "}"),
        ("--config", "JSON"),
    ),
    "--config @PATH on a missing file": (
        ("--try", "--config", "@missing-case.json"),
        ("--config", "missing-case.json"),
    ),
    "--seed -1": (("--try", "--seed", "-1"), ("--seed",)),
    "--seed=-1": (("--try", "--seed=-1"), ("--seed",)),
    "--seed 1.0": (("--try", "--seed", "1.0"), ("--seed",)),
    "--seed 1e2": (("--try", "--seed", "1e2"), ("--seed",)),
    "--seed +1": (("--try", "--seed", "+1"), ("--seed",)),
    "--seed 01": (("--try", "--seed", "01"), ("--seed",)),
    "--seed with a space": (("--try", "--seed", " 1"), ("--seed",)),
    "--seed 1_0": (("--try", "--seed", "1_0"), ("--seed",)),
    "--seed a non-ASCII digit": (("--try", "--seed", "١"), ("--seed",)),
    "--seed 2**63": (("--try", "--seed", str(2**63)), ("--seed",)),
    "--seed with --salt": (("--try", "--seed", "1", "--salt", SALT), ("--seed", "--salt")),
    "--config without --try": (("--config", "{}"), ("--config", "--try")),
    "--seed without --try": (("--seed", "1"), ("--seed", "--try")),
    "--replicates with a named case": (
        ("--try", "--seed", "1", "--replicates", "5"),
        ("--replicates",),
    ),
    "--max-mde with a named case": (
        ("--try", "--config", "{}", "--max-mde", "0.5"),
        ("--max-mde",),
    ),
}


@pytest.mark.parametrize("case", list(O8_CASES))
def test_o8_each_wrong_command_line_exits_2_with_one_error_line_naming_the_option_and_calls_nothing(
    case: str, here: Here
) -> None:
    words, named = O8_CASES[case]
    r = here.run("sweep", *words, "--yes", "--json")
    assert r.code == 2, r.text[-1500:]
    assert r.out == "", r.out
    (error,) = r.errors
    for name in named:
        if name == "JSON":
            assert "json" in error.lower(), error
        else:
            assert name in error, (name, error)
    if case.startswith("--seed") and "--salt" not in case and "--try" not in case:
        assert any(top in error for top in SEED_TOP), error
    assert here.calls() == []


def test_o8_a_repeated_config_or_seed_uses_the_last(here: Here) -> None:
    r = here.tried("--config", as_json(FIRST), "--config", as_json(LAST), "--seed", "1")
    assert r.code == 0, r.text[-1500:]
    r = here.tried("--seed", "1", "--seed", "2", "--config", as_json(LAST))
    assert r.code == 0, r.text[-1500:]
    assert [(c["cfg"], c["seed"]) for c in here.calls()] == [(LAST, 1), (LAST, 2)]


# ---------- O9: the order of the checks ----------


def test_o9_a_wrong_config_is_refused_before_the_gate(here: Here) -> None:
    r = here.run("sweep", "none.toml", "--try", "--config", "not-json", "--json")
    assert r.code == 2 and r.out == "", r.text[-1500:]
    (error,) = r.errors
    assert "--config" in error and "--yes" not in error, error
    assert here.calls() == []


def test_o9_a_named_case_off_a_terminal_without_yes_meets_no_gate_and_is_refused_naming_yes(
    here: Here,
) -> None:
    r = here.run("sweep", "none.toml", "--try", "--seed", "0", "--json")
    assert r.code == 2 and r.out == "", r.text[-1500:]
    (error,) = r.errors
    assert "--yes" in error, error
    assert here.calls() == []


@pytest.mark.parametrize("named", [True, False], ids=["named", "plain"])
def test_o9_a_target_whose_import_raises_is_refused_with_exit_1_before_the_question(
    named: bool, here: Here
) -> None:
    (here.root / "broken.toml").write_text(
        spec_toml(target="broken_import:rollout"), encoding="utf-8"
    )
    r = here.run(
        "sweep",
        "broken.toml",
        "--try",
        *(["--config", as_json(LAST), "--seed", "1"] if named else []),
        "--json",
    )
    assert r.code == 1 and r.out == "", r.text[-1500:]
    (error,) = r.errors
    assert "--yes" not in error, error
    assert "[y/N]" not in r.err


# ---------- O10: --try's endings, with a named case ----------

O10_CASE = {"task_id": "refund", "tool_fail_rate": 0.25}
O10_SEED = 4242


def test_o10_the_line_before_the_question_names_the_case_and_the_seed_and_a_no_calls_nothing(
    here: Here,
) -> None:
    words = ("sweep", "--try", "--config", as_json(O10_CASE), "--seed", str(O10_SEED))
    r = here.run(*words, stdin=Terminal("n\n"))
    assert r.code == 0, r.text[-1500:]
    assert r.err.count("[y/N]") == 1, r.err
    first = r.out.splitlines()[0]
    assert first.startswith("try  ") and "refund" in first and "0.25" in first, first
    assert re.search(rf"(?<!\d){O10_SEED}(?!\d)", first), first
    assert here.calls() == []


def test_o10_ctrl_c_at_the_question_exits_130_writes_nothing_and_prints_the_stopped_document(
    here: Here,
) -> None:
    before = tree(here.root)
    r = here.run(
        "sweep",
        "--try",
        "--config",
        as_json(O10_CASE),
        "--seed",
        str(O10_SEED),
        "--json",
        stdin=CtrlC(""),
    )
    assert r.code == 130, r.text[-1500:]
    assert strict(r.out)["verdict"] == "stopped"
    assert here.calls() == [] and tree(here.root) == before


def test_o10_ctrl_c_during_the_call_ends_it_exits_130_writes_nothing_and_prints_the_stopped_document(
    here: Here,
) -> None:
    before = tree(here.root)
    command = Path(sys.executable).parent / COMMAND
    proc = subprocess.Popen(
        [
            str(command),
            "sweep",
            "--try",
            "--target",
            "sleeping:rollout",
            "--config",
            as_json(O10_CASE),
            "--seed",
            str(O10_SEED),
            "--yes",
            "--json",
        ],
        cwd=here.root,
        env=here.child_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 60
        while not here.calls() and time.monotonic() < deadline and proc.poll() is None:
            time.sleep(0.05)
        (call,) = here.calls()
        assert (call["cfg"], call["seed"]) == (O10_CASE, O10_SEED), call
        proc.send_signal(signal.SIGINT)
        out, err = proc.communicate(timeout=60)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 130, err[-1500:]
    assert strict(out)["verdict"] == "stopped"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(call["pid"], 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the rollout's process outlived the trial")
    assert tree(here.root) == before


#: Each failed ending: the target, more words, and whether its line is run again (reading (e)).
O10_ENDINGS = {
    "a raise": ("raising:rollout", (), True),
    "a timeout": ("sleeping:rollout", ("--episode-timeout", "1"), False),
    "a value that is not an Episode": ("not_an_episode:rollout", (), True),
    "an outcome [declare] does not list": ("undeclared:rollout", (), True),
}


@pytest.mark.parametrize("ending", list(O10_ENDINGS))
def test_o10_a_failed_named_call_exits_1_and_its_next_line_makes_the_same_call(
    ending: str, here: Here
) -> None:
    target, more, again = O10_ENDINGS[ending]
    r = here.tried(
        "--target", target, "--config", as_json(O10_CASE), "--seed", str(O10_SEED), *more
    )
    assert r.code == 1, r.text[-1500:]
    # Amended 2026-12-06 (M5L-4): stdout is the failed document, whose next is stderr's next:
    # line; it was empty.
    document = strict(r.out)
    assert document["verdict"] == "failed", document
    assert len(r.errors) == 1, r.err
    if ending == "a raise":
        assert "raised in" in [label for label, _ in details(r.err)], r.err
    (line,) = r.nexts
    assert document["next"] == [line], (document["next"], line)
    words = sh_words(line)
    assert words[:3] == [COMMAND, "sweep", "--try"], line
    assert json.loads(option(words, "--config") or "null") == O10_CASE and option(
        words, "--seed"
    ) == str(O10_SEED), line
    assert "--yes" not in words and "--json" not in words, line
    if again:
        here.forget()
        rerun = here.follow(line, "--yes")
        assert rerun.code == 1, rerun.text[-1500:]
        assert [(c["cfg"], c["seed"]) for c in here.calls()] == [(O10_CASE, O10_SEED)]


def test_o10_a_failed_call_with_config_alone_carries_the_seed_the_call_used(here: Here) -> None:
    r = here.tried("--target", "raising:rollout", "--config", as_json(O10_CASE))
    assert r.code == 1, r.text[-1500:]
    (call,) = here.calls()
    (line,) = r.nexts
    assert option(sh_words(line), "--seed") == str(call["seed"]), (line, call)
    here.forget()
    here.follow(line, "--yes")
    assert [(c["cfg"], c["seed"]) for c in here.calls()] == [(O10_CASE, call["seed"])]


@pytest.mark.parametrize("json_", [False, True], ids=["text", "json"])
def test_o10_a_good_named_call_ends_with_the_dry_run_on_the_spec_target_and_store_as_typed(
    json_: bool, here: Here
) -> None:
    (here.root / "other.toml").write_text(spec_toml(target="raising:rollout"), encoding="utf-8")
    r = here.run(
        "--store",
        "kept",
        "sweep",
        "other.toml",
        "--target",
        "counting:rollout",
        "--try",
        "--config",
        as_json(LAST),
        "--seed",
        "3",
        "--yes",
        *(["--json"] if json_ else []),
    )
    assert r.code == 0, r.text[-1500:]
    nexts = strict(r.out)["next"] if json_ else r.nexts
    (line,) = nexts
    words = sh_words(line)
    assert words[:3] == [COMMAND, "sweep", "--dry-run"], line
    assert (
        "other.toml" in words
        and option(words, "--target") == "counting:rollout"
        and option(words, "--store") == "kept"
    ), line
    assert not {"--try", "--config", "--seed", "--yes", "--json"} & set(words), line


# ---------- O11: a plain trial is unchanged but for in_spec ----------

#: O11's commands, run in a folder ``make`` builds: a fixed salt and a rollout whose result is
#: fixed by the seed.
O11_COMMANDS: dict[str, tuple[str, ...]] = {
    "json": ("sweep", "--try", "--yes", "--json", "--salt", SALT),
    "text": ("sweep", "--try", "--yes", "--salt", SALT),
    "refused": ("sweep", "none.toml", "--try", "--yes", "--json", "--salt", SALT),
}
DURATION = re.compile(r" in (?:\d+\.\d s|\d+ min \d+ s|\d+ h \d+ min)\b")


def print_main(here: Here) -> dict[str, dict[str, Any]]:
    """What O11's commands print, the folder written ``{root}``: run once with main 35606d3's
    code to keep the baseline (the fixture's README), and by every test with this build's."""
    printed = {}
    for name, argv in O11_COMMANDS.items():
        r = here.run(*argv)
        printed[name] = {
            "argv": list(argv),
            "code": r.code,
            "out": r.out.replace(str(here.root.resolve()), "{root}").replace(
                str(here.root), "{root}"
            ),
        }
    return printed


def kept() -> dict[str, dict[str, Any]]:
    return json.loads((FIXTURE / "printed.json").read_text(encoding="utf-8"))


def without_time(document: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(document))
    out["sentence"] = DURATION.sub(" in …", out["sentence"])
    out.get("try", {}).pop("seconds", None)
    return out


def test_o11_the_kept_baseline_is_the_three_commands() -> None:
    assert {name: entry["argv"] for name, entry in kept().items()} == {
        name: list(argv) for name, argv in O11_COMMANDS.items()
    }


def test_o11_a_plain_trial_prints_mains_document_with_in_spec_true_added_and_nothing_else(
    here: Here,
) -> None:
    now, then = print_main(here), kept()
    assert now["json"]["code"] == then["json"]["code"] == 0, now["json"]
    new, old = without_time(strict(now["json"]["out"])), without_time(strict(then["json"]["out"]))
    assert new["try"].pop("in_spec") is True, new["try"]
    assert new == old


def test_o11_a_plain_trial_in_text_prints_mains_bytes_but_for_the_duration(here: Here) -> None:
    now, then = print_main(here), kept()
    assert now["text"]["code"] == then["text"]["code"] == 0
    assert DURATION.sub(" in …", now["text"]["out"]) == DURATION.sub(" in …", then["text"]["out"])


def test_o11_a_plain_trial_of_a_refused_design_prints_mains_document(here: Here) -> None:
    now, then = print_main(here), kept()
    assert now["refused"]["code"] == then["refused"]["code"] == 1
    assert strict(now["refused"]["out"]) == strict(one_of_each(then["refused"]["out"]))


# ---------- O12: inspect's next: line ----------


def next_try(r: Result) -> str:
    (line,) = [line for line in r.nexts if " sweep --try" in line]
    return line


def shell_run(here: Here, line: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", "-c", f"{line} --yes"],
        cwd=here.root,
        env=here.child_env(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
    )


def first_episode(here: Here, *argv: str) -> dict[str, Any]:
    r = here.run(*argv, "--json")
    assert r.code == 0, r.text[-1500:]
    document = strict(r.out)
    return {"reproduce": document["reproduce"], "episode": document["episodes"][0]}


def check_line(
    here: Here, line: str, target: str, row: dict[str, Any], *, spec: str | None, store: str | None
) -> list[str]:
    """The line's words: the target, the config, the seed, the spec and the store as section 7.3
    step 3 lists them; ASCII only."""
    assert line.isascii(), line
    words = sh_words(line)
    assert words[:3] == [COMMAND, "sweep", "--try"], line
    assert option(words, "--target") == target, line
    assert json.loads(option(words, "--config") or "null") == row["reproduce"]["config"], line
    assert option(words, "--seed") == str(row["reproduce"]["seed"]), line
    assert (spec in words) if spec else not any(w.endswith(".toml") for w in words), line
    assert option(words, "--store") == store, line
    assert not {"--yes", "--json"} & set(words), line
    return words


def test_o12_on_the_quickstarts_patched_run_the_line_names_the_patched_target_and_runs_in_a_shell(
    here: Here,
) -> None:
    for name in ("prove.toml", "counting.py"):
        (here.root / name).unlink()
    assert here.run("init", "--example").code == 0
    assert here.run("sweep", "--yes", "--salt", SALT).code == 0
    assert here.run("sweep", "--yes", "--target", PATCHED, "--pair-with", "latest").code == 0
    argv = ("inspect", "latest", "--event", "violated", "--limit", "1")
    r = here.run(*argv)
    assert r.code == 0, r.text[-1500:]
    row = first_episode(here, *argv)
    line = next_try(r)
    check_line(here, line, PATCHED, row, spec=None, store=None)
    done = shell_run(here, line)
    assert done.returncode == 0, done.stderr[-1500:]
    shown = dict(details(done.stdout))
    assert shown["seed"] == str(row["reproduce"]["seed"]), done.stdout
    assert shown["outcome"].split()[0] == row["episode"]["outcome"], done.stdout
    assert float(shown["t"].split()[0]) == row["episode"]["t"], done.stdout


ODD = "a$b'c\"d!e `f` \\g café"


def odd_world(here: Here) -> None:
    (here.root / "odd.toml").write_text(
        spec_toml(tasks=(ODD,), rates=None, outcomes=("violated",), failures=("violated",)),
        encoding="utf-8",
    )
    r = here.run(
        "--store",
        "kept",
        "sweep",
        "odd.toml",
        "--target",
        "counting:rollout",
        "--yes",
        "--replicates",
        "2",
        "--max-mde",
        "1",
        "--salt",
        SALT,
    )
    assert r.code == 0, r.text[-1500:]
    here.forget()


def test_o12_on_a_config_with_shell_characters_and_a_typed_store_the_line_runs_in_a_posix_shell(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("M5_OUTCOME", "violated")
    odd_world(here)
    argv = ("--store", "kept", "inspect", "latest", "--event", "violated")
    r = here.run(*argv)
    assert r.code == 0, r.text[-1500:]
    row = first_episode(here, *argv)
    assert row["reproduce"]["config"] == {"task_id": ODD}, row
    line = next_try(r)
    check_line(here, line, "counting:rollout", row, spec="odd.toml", store="kept")
    done = shell_run(here, line)
    assert done.returncode == 0, done.stderr[-1500:]
    (call,) = here.calls()
    assert (call["cfg"], call["seed"]) == (row["reproduce"]["config"], row["reproduce"]["seed"]), (
        call
    )
    shown = dict(details(done.stdout))
    assert (
        shown["outcome"].split()[0] == "violated"
        and float(shown["t"].split()[0]) == row["episode"]["t"]
    ), done.stdout


def test_o12_the_line_is_one_line_on_an_80_column_terminal(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pf6_support import run_pty, strip_escapes

    monkeypatch.setenv("M5_OUTCOME", "violated")
    odd_world(here)
    argv = ["--store", "kept", "inspect", "latest", "--event", "violated"]
    line = next_try(here.run(*argv))
    assert len(line) > 80, line  # long enough that a broken line would show
    shown = run_pty(
        argv, home=here.home, cwd=here.root, cols=80, rows=50, timeout=120, M5_CALLS=str(here.log)
    )
    assert shown.code == 0, shown.out[-1500:]
    lines = strip_escapes(shown.out).splitlines()
    assert any(line in text for text in lines), lines[-12:]


def test_o12_an_inspect_that_lists_no_episode_prints_no_next_line_and_no_python_lines(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("M5_OUTCOME", "violated")
    odd_world(here)
    r = here.run("--store", "kept", "inspect", "latest", "--event", "resolved")
    assert r.code == 0, r.text[-1500:]
    assert MARKER not in r.out and not [line for line in r.nexts if "--try" in line], r.out


def test_o12_when_the_first_listed_episode_errored_both_the_python_lines_and_the_next_line_are_printed(
    here: Here,
) -> None:
    r = here.run(
        "--store",
        "kept",
        "sweep",
        "--target",
        "picky:rollout",
        "--yes",
        "--replicates",
        "2",
        "--max-mde",
        "1",
        "--salt",
        SALT,
    )
    assert r.code in (0, 3), r.text[-1500:]
    r = here.run("--store", "kept", "inspect", "latest", "--event", "ValueError", "--limit", "1")
    assert r.code == 0, r.text[-1500:]
    assert MARKER in r.out, r.out
    line = next_try(r)
    assert json.loads(option(sh_words(line), "--config") or "null")["task_id"] == "refund", line


# ---------- O13: the two Python lines ----------

O13_CONFIG = {
    "flag": True,
    "none": None,
    "nested": {"deep": {"k": False}, "inner": [1.5, 2.5, "x"]},
    "name": "café: it's true, null and false",
    "rate": 1.0,
}
O13_SEED = 12345


def written(here: Here) -> None:
    """A run holding one conversation of ``typed_target:rollout`` on O13's config, written
    through the store's own writer (a spec cannot hold a null)."""
    st = Store(here.root / "runs")
    run_id = "20261205T120000Z-0001"
    st.create_run(
        RunManifest(
            run_id=run_id,
            target_id="typed",
            t_unit="steps",
            run_salt=SALT,
            axis_types={key: "categorical" for key in O13_CONFIG},
            backend="local",
            environment={"import_path": "typed_target:rollout", "sweep": {"replicates": 1}},
            created_at="2026-12-05T12:00:00Z",
            declared=None,
            name="typed",
        )
    )
    st.append(
        run_id,
        [
            EpisodeRecord(
                run_id=run_id,
                config_hash=config_hash(O13_CONFIG),
                config=dict(O13_CONFIG),
                seed=O13_SEED,
                replicate_index=0,
                outcome="typed",
                t=float(O13_SEED % 10),
                horizon=20.0,
                confidence=None,
                meta={},
                error=None,
                wall_time=0.001,
                backend_meta={},
            )
        ],
    )
    st.mark_complete(run_id)


def python_lines(out: str) -> tuple[str, str]:
    after = out.split(MARKER, 1)[1].splitlines()[1:]
    lines = [line.strip() for line in after if line.strip()]
    return lines[0], lines[1]


def test_o13_the_two_python_lines_run_and_return_the_stored_conversations_episode(
    here: Here,
) -> None:
    """O13, reading (h): main's line writes ``true`` and ``null`` and raises ``NameError``."""
    written(here)
    r = here.run("--store", "runs", "inspect", "latest", "--event", "typed")
    assert r.code == 0, r.text[-1500:]
    imported, called = python_lines(r.out)
    assert imported == "from typed_target import rollout", imported
    code = f"{imported}\n_episode = {called}\nimport json\nprint(json.dumps([_episode.outcome, _episode.t]))\n"
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=here.root,
        env=here.child_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-1500:]
    outcome, t = json.loads(done.stdout.strip().splitlines()[-1])
    (here.root / "typed.toml").write_text(
        spec_toml(
            target="typed_target:rollout", outcomes=("typed", "mistyped"), failures=("mistyped",)
        ),
        encoding="utf-8",
    )
    trial = here.tried("typed.toml", "--config", as_json(O13_CONFIG), "--seed", str(O13_SEED))
    assert trial.code == 0, trial.text[-1500:]
    tried = strict(trial.out)["try"]
    assert (outcome, t) == (tried["outcome"], tried["t"]) == ("typed", O13_SEED % 10), (
        outcome,
        t,
        tried,
    )


def test_o13_the_call_line_is_a_python_literal_equal_to_the_stored_config(here: Here) -> None:
    written(here)
    r = here.run("--store", "runs", "inspect", "latest", "--event", "typed")
    _, called = python_lines(r.out)
    call = ast.parse(called, mode="eval").body
    assert isinstance(call, ast.Call) and len(call.args) == 1, called
    assert ast.literal_eval(call.args[0]) == O13_CONFIG
    literal = call.args[0]
    assert isinstance(literal, ast.Dict), called
    keys = [ast.literal_eval(k) for k in literal.keys if k is not None]
    assert keys == sorted(keys), keys  # keys sorted, as before
    assert [(k.arg, ast.literal_eval(k.value)) for k in call.keywords] == [("seed", O13_SEED)], (
        called
    )


# ---------- O14: the page ----------


def _m1() -> ModuleType:
    import test_lr_m1_contract as m1

    return m1


#: Section 2.2's ``try`` rows, in the page's layout (reading (i)).
TRY_ROWS = [
    ("`try.condition`", "object", "always"),
    ("`try.seed`", "whole number", "always"),
    ("`try.outcome`", "string", "always"),
    ("`try.t`, `.horizon`, `.seconds`", "number", "always"),
    ("`try.meta`", "object", "always"),
    ("`try.printed`", "whole number", "always"),
    ("`try.model_calls`", "whole number or null", "always"),
    ("`try.tokens`", "object or null", "always"),
    ("`try.in_spec`", "true or false", "always"),
]
#: Section 7.3 step 2's keys, with their types.
REPRODUCE_ROWS = [
    ("`reproduce`", "object", "always"),
    ("`reproduce.module`, `.function`", "string", "always"),
    ("`reproduce.config`", "object", "always"),
    ("`reproduce.seed`", "whole number", "always"),
]
EPISODE_ROWS = [
    ("`episodes[].config_hash`", "string", "always"),
    ("`episodes[].config`", "object", "always"),
    ("`episodes[].seed`, `.replicate_index`", "whole number", "always"),
    ("`episodes[].outcome`", "string or null", "always"),
    ("`episodes[].t`", "number or null", "always"),
    ("`episodes[].error`", "string or null", "always"),
]


def one_conversation() -> str:
    return _m1().section(_m1().page(), "one conversation")


def episode_paths(cell: str) -> list[tuple[str, ...]]:
    paths: list[tuple[str, ...]] = []
    for name in _m1().TICK.findall(cell):
        if name.startswith(".") and paths:
            paths.append((*paths[-1][:-1], name[1:]))
        else:
            paths.append(
                tuple(
                    part
                    for piece in name.split(".")
                    for part in (("episodes", "[]") if piece == "episodes[]" else (piece,))
                )
            )
    return paths


def inspect_rows(lines: Sequence[Sequence[str]], where: str) -> dict[tuple[str, ...], Any]:
    m1 = _m1()
    assert lines and [cell.lower() for cell in lines[0][:3]] == ["key", "type", "present"], (
        where,
        lines[:1],
    )
    rows: dict[tuple[str, ...], Any] = {}
    for key, kind, present in (line[:3] for line in lines[1:]):
        read, when, paths = m1.read_type(kind), m1.read_present(present), episode_paths(key)
        assert read is not None and when is not None and paths, (where, key, kind, present)
        for path in paths:
            rows[path] = (read, when)
    return rows


def page_inspect_rows() -> dict[tuple[str, ...], Any]:
    found: dict[tuple[str, ...], Any] = {}
    for table in _m1().tables(one_conversation()):
        found.update(inspect_rows(table, "docs/stability.md, One conversation"))
    return found


def wanted(rows: Sequence[tuple[str, str, str]]) -> dict[tuple[str, ...], Any]:
    return inspect_rows([["Key", "Type", "Present"], *map(list, rows)], "the spec")


def test_o14_one_conversation_lists_reproduces_and_episodes_keys_with_their_types() -> None:
    on_page, spec = page_inspect_rows(), wanted([*REPRODUCE_ROWS, *EPISODE_ROWS])
    missing = [path for path in spec if path not in on_page]
    assert not missing, missing
    moved = {path: (on_page[path], row) for path, row in spec.items() if on_page[path] != row}
    assert not moved, moved


def test_o14_the_sweep_table_lists_the_try_keys_with_in_spec() -> None:
    m1 = _m1()
    on_page = m1.page_rows(m1.SWEEP)
    spec = m1.read_rows(
        [["Key", "Type", "Present"], *map(list, TRY_ROWS)], m1.page_rows, "the spec"
    )
    missing = [m1.shown(path) for path in spec if path not in on_page]
    assert not missing, missing
    moved = {
        m1.shown(path): (on_page[path], row) for path, row in spec.items() if on_page[path] != row
    }
    assert not moved, moved
    (row,) = [line for line in m1.key_table(m1.SWEEP) if "`try.in_spec`" in line[0]]
    assert "0.6.0" in row[2], row


def test_o14_the_options_table_lists_config_and_seed_for_sweep() -> None:
    assert {"--config", "--seed"} <= _m1().page_options()["sweep"]


@pytest.mark.parametrize("which", ["named", "plain"])
def test_o14_printed_try_documents_hold_every_key_the_page_names(which: str, here: Here) -> None:
    r = here.tried(*(["--config", as_json(NESTED), "--seed", str(TOP)] if which == "named" else []))
    assert r.code == 0, r.text[-1500:]
    m1 = _m1()
    found = m1.problems(strict(r.out), m1.page_rows(m1.SWEEP))
    assert not found, found


def test_o14_a_printed_inspect_document_holds_every_key_the_page_names(here: Here) -> None:
    written(here)
    r = here.run("--store", "runs", "inspect", "latest", "--event", "typed", "--json")
    assert r.code == 0, r.text[-1500:]
    found = _m1().problems(strict(r.out), page_inspect_rows())
    assert not found, found


def test_o14_a_removed_reproduce_or_in_spec_or_outcome_fails_by_name() -> None:
    """The page's rows held against documents with one key taken out each."""
    m1 = _m1()
    inspect_doc = {
        "schema": "poisson-prove.inspect/1",
        "verdict": "ok",
        "sentence": "s",
        "episodes": [],
        "next": [],
    }
    assert "reproduce is not there" in m1.problems(inspect_doc, wanted(REPRODUCE_ROWS))
    good = {
        "condition": {},
        "seed": 1,
        "outcome": "x",
        "t": 1,
        "horizon": 2,
        "seconds": 0.1,
        "meta": {},
        "printed": 0,
        "model_calls": None,
        "tokens": None,
        "in_spec": True,
    }
    rows = m1.read_rows(
        [["Key", "Type", "Present"], *map(list, TRY_ROWS)], m1.page_rows, "the spec"
    )
    for key in ("in_spec", "outcome"):
        doc = {
            "schema": SCHEMA,
            "verdict": "ok",
            "sentence": "s",
            "try": {k: v for k, v in good.items() if k != key},
            "next": [],
        }
        assert f"try.{key} is not there" in m1.problems(doc, rows), key


# ---------- section 7.3: the options beside --try, the text, the help ----------


@pytest.mark.parametrize(
    "flag", [("--dry-run",), ("--resume", "latest"), ("--pair-with", "latest")], ids=lambda f: f[0]
)
def test_options_dry_run_resume_and_pair_with_are_wrong_with_a_named_case_as_with_a_plain_trial(
    flag: tuple[str, ...], here: Here
) -> None:
    r = here.run("sweep", "--try", "--seed", "1", *flag, "--yes", "--json")
    assert r.code == 2 and r.out == "" and len(r.errors) == 1, r.text[-1500:]
    assert here.calls() == []


def test_options_max_cost_is_not_held_on_a_named_case_and_says_so(here: Here) -> None:
    (here.root / "priced.toml").write_text(
        spec_toml(extra="\n[cost]\nusd_per_rollout = 1\n"), encoding="utf-8"
    )
    r = here.tried("priced.toml", "--config", as_json(LAST), "--seed", "1", "--max-cost", "0")
    assert r.code == 0, r.text[-1500:]
    assert len(here.calls()) == 1
    assert any("--max-cost" in note for note in r.notes), r.notes


def test_options_max_rollouts_and_a_good_name_and_note_are_taken_and_not_used(here: Here) -> None:
    r = here.tried(
        "--config",
        as_json(LAST),
        "--seed",
        "1",
        "--max-rollouts",
        "3",
        "--name",
        "one case",
        "--note",
        "a pin",
    )
    assert r.code == 0, r.text[-1500:]
    assert len(here.calls()) == 1
    assert not (here.root / "runs").exists() and not (here.root / ".poisson").exists()


def test_options_a_name_a_sweep_refuses_is_refused_on_a_named_case_too(here: Here) -> None:
    r = here.tried("--config", as_json(LAST), "--seed", "1", "--note", "x" * 300)
    assert r.code == 1 and r.out == "" and len(r.errors) == 1, r.text[-1500:]
    assert here.calls() == []


@pytest.mark.parametrize("table", ["[modal]", "[cloud]"])
def test_options_a_named_case_on_a_spec_that_runs_elsewhere_is_called_on_this_machine_and_says_so(
    table: str, here: Here
) -> None:
    import test_frs_m4_try as m4

    (here.root / "far.toml").write_text(spec_toml() + m4.K5_TABLES[table], encoding="utf-8")
    r = here.tried("far.toml", "--config", as_json(LAST), "--seed", "1")
    assert r.code == 0, r.text[-1500:]
    assert len(here.calls()) == 1
    assert any("this machine" in note for note in r.notes), r.notes


def test_text_a_named_case_has_a_case_line_under_seed_and_a_plain_trial_none(here: Here) -> None:
    """Reading (d)."""
    plain = here.tried(json_=False)
    assert plain.code == 0, plain.text[-1500:]
    assert "case" not in [label for label, _ in details(plain.out)], plain.out
    lines = {}
    for name, cfg in (("in", LAST), ("out", {"task_id": "refund", "tool_fail_rate": 0.75})):
        r = here.tried("--config", as_json(cfg), "--seed", "1", json_=False)
        assert r.code == 0, r.text[-1500:]
        labels = [label for label, _ in details(r.out)]
        assert labels.count("case") == 1 and labels[labels.index("seed") + 1] == "case", r.out
        lines[name] = dict(details(r.out))["case"]
    assert lines["in"] != lines["out"], lines


def help_paragraph(text: str, flag: str) -> str:
    lines = text.splitlines()
    (at,) = [i for i, line in enumerate(lines) if re.match(rf"^  {re.escape(flag)}\b", line)]
    body = [lines[at]]
    for line in lines[at + 1 :]:
        if re.match(r"^  \S", line) or not line.strip():
            break
        body.append(line)
    return " ".join(body)


@pytest.mark.parametrize("flag", ["--config", "--seed"])
def test_help_config_and_seed_each_have_a_line_saying_a_named_case_is_not_sized(
    flag: str, here: Here
) -> None:
    """Section 7.3 and reading (k); PF1.7 holds the default each option line gives."""
    r = here.run("sweep", "--help")
    assert r.code == 0, r.err
    paragraph = help_paragraph(r.out, flag).lower()
    assert any(word in paragraph for word in ("sized", "power", "gate")), paragraph


# ---------- section 7.5: edge cases ----------


def test_edge_chaos_is_applied_by_a_sweep_and_by_no_trial(here: Here) -> None:
    """Section 7.5, reading (l): a sweep's call runs inside the injection block; a named case's
    and a plain trial's run outside it."""
    (here.root / "chaos.toml").write_text(
        spec_toml(
            target="probe:rollout",
            replicates=1,
            tasks=("search",),
            rates=(0.3,),
            outcomes=("resolved",),
            failures=(),
        )
        + '\n[chaos]\nfault = "none"\n',
        encoding="utf-8",
    )
    swept = here.run(
        "--store", "runs", "sweep", "chaos.toml", "--yes", "--max-mde", "1", "--salt", SALT
    )
    assert swept.code == 0, swept.text[-1500:]
    (row,) = stored_rows(here.root / "runs")
    assert row["meta"].get("block") is True, row["meta"]
    named = here.tried(
        "chaos.toml", "--config", as_json(row["config"]), "--seed", str(int(row["seed"]))
    )
    plain = here.tried("chaos.toml", "--max-mde", "1", "--salt", SALT)
    for r in (named, plain):
        assert r.code == 0, r.text[-1500:]
        assert strict(r.out)["try"]["meta"] == {"block": False}


def test_o15_capture_is_applied_by_a_sweep_and_by_a_named_case_and_not_by_the_two_lines(
    here: Here,
) -> None:
    """O15, section 7.5, readings (l) and (n). Amended 2026-12-06 (M5L-1; was
    ``test_edge_capture_is_applied_by_a_sweep_and_by_no_trial``, which held that a named case
    returns no trace): a sweep and a named case both call the probe with a tracer provider
    installed, the named case's ``try.meta["trace"]`` holds the spans the stored row's trace holds,
    and its ``model_calls`` counts its ``llm`` spans; the named case stores nothing; inspect's two
    Python lines, run by a caller that installed nothing, call it with none."""
    pytest.importorskip("opentelemetry.sdk", reason="capture lives behind the [agent] extra")
    amend(here)
    # Amended 2026-12-06 (M5B-8): the sweep installs Prove's recorder, which stays installed in
    # the process that ran it, so it runs as the installed command in a process of its own, as
    # the suite's capture tests run theirs; this process never installs one.
    swept = subprocess.run(
        [
            str(Path(sys.executable).parent / COMMAND),
            "--store",
            "runs",
            "sweep",
            "captured.toml",
            "--yes",
            "--max-mde",
            "1",
            "--salt",
            SALT,
        ],
        cwd=here.root,
        env=here.child_env(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert swept.returncode == 0, swept.stderr[-1500:]
    (row,) = stored_rows(here.root / "runs")
    assert row["meta"].get("provider") is True, row["meta"]
    stored = span_names(row["meta"].get("trace"))
    assert {"a2 step", "a2 model call"} <= stored, row["meta"]
    before = tree(here.root)
    r = here.tried(
        "captured.toml", "--config", as_json(row["config"]), "--seed", str(int(row["seed"]))
    )
    assert r.code == 0, r.text[-1500:]
    trial = strict(r.out)["try"]
    assert trial["meta"].get("provider") is True, trial["meta"]
    assert stored <= span_names(trial["meta"].get("trace")), (stored, trial["meta"])
    llm = [s for s in trial["meta"]["trace"]["spans"] if s.get("kind") == "llm"]
    assert llm and trial["model_calls"] == len(llm), (trial["model_calls"], llm)
    assert trial["tokens"] == {"input": 3, "output": 5, "calls_with_tokens": 1}, trial["tokens"]
    after = tree(here.root)
    assert after == before, sorted(set(after) ^ set(before))
    assert len(stored_runs(here.root / "runs")) == 1
    # The two Python lines are a function call in the caller's own process: nothing installed.
    shown = here.run("--store", "runs", "inspect", "latest", "--event", "resolved")
    assert shown.code == 0, shown.text[-1500:]
    imported, called = python_lines(shown.out)
    code = f"{imported}\n_episode = {called}\nimport json\nprint(json.dumps(dict(_episode.meta)))\n"
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=here.root,
        env=here.child_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-1500:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == {"provider": False}, done.stdout


def test_edge_the_target_is_imported_from_the_specs_folder_and_the_call_keeps_the_working_directory(
    here: Here,
) -> None:
    sub = here.root / "sub"
    sub.mkdir()
    (sub / "deep.py").write_text(rollout_module(BODIES["counting"]), encoding="utf-8")
    (sub / "prove.toml").write_text(spec_toml(target="deep:rollout"), encoding="utf-8")
    r = here.tried("sub/prove.toml", "--config", as_json(LAST), "--seed", "1")
    assert r.code == 0, r.text[-1500:]
    (call,) = here.calls()
    assert Path(call["cwd"]).resolve() == here.root.resolve(), call["cwd"]
    assert Path(call["file"]) == (sub / "deep.py").resolve(), call["file"]


def test_edge_config_at_path_reads_a_config_longer_than_a_command_line_from_a_utf8_file(
    here: Here,
) -> None:
    big = {"task_id": "refund", "transcript": "é" + "x" * 200_000, "rate": 1}
    (here.root / "case.json").write_text(as_json(big), encoding="utf-8")
    r = here.tried("--config", "@case.json", "--seed", "1")
    assert r.code == 0, r.text[-1500:]
    (call,) = here.calls()
    assert call["cfg"] == big and call["kinds"] == kinds(big), {
        k: str(v)[:40] for k, v in call["cfg"].items()
    }


def test_edge_a_seed_above_2_53_is_printed_exactly(here: Here) -> None:
    seed = 2**53 + 1
    r = here.tried("--seed", str(seed))
    assert r.code == 0, r.text[-1500:]
    assert f'"seed": {seed}' in r.out, r.out
    assert here.calls()[0]["seed"] == seed


# ---------- sections 7.6 and 9: the docs and the CHANGELOG ----------


#: One inline code span: a single backquote on each side, no backquote or newline inside.
INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")


def ticked(text: str) -> set[str]:
    return set(INLINE.findall(text))


def page_text(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def commands_in(text: str) -> list[list[str]]:
    found = []
    for name in sorted(ticked(text)) + re.findall(r"^\$ (poisson-prove .*)$", text, flags=re.M):
        if name.startswith(COMMAND):
            try:
                found.append(shlex.split(name))
            except ValueError:
                continue
    return found


def names_the_command(text: str) -> bool:
    return any(
        words[1:3] == ["sweep", "--try"] and "--config" in words and "--seed" in words
        for words in commands_in(text)
    )


def test_docs_stability_has_one_conversation_between_the_python_names_and_what_is_not_covered() -> (
    None
):
    headings = [line[3:].lower() for line in _m1().page().splitlines() if line.startswith("## ")]
    at = {
        part: next((i for i, h in enumerate(headings) if part in h), None)
        for part in ("python names", "one conversation", "not cover")
    }
    assert (
        None not in at.values() and at["python names"] < at["one conversation"] < at["not cover"]
    ), at
    body = one_conversation()
    named = ticked(body)
    assert {"reproduce", "[chaos]", "[capture]"} <= named, sorted(named)
    assert names_the_command(body), body[:400]
    not_covered = ticked(_m1().section(_m1().page(), "not cover"))
    assert {"inspect/1", "reproduce"} <= not_covered, sorted(not_covered)


def test_docs_sweep_page_says_the_named_case() -> None:
    text = page_text("commands/sweep.md")
    named = ticked(text)
    assert {"--config", "--seed", "in_spec"} <= named, sorted(
        {"--config", "--seed", "in_spec"} - named
    )
    assert any(name.startswith("--config @") or name == "@PATH" for name in named), "no @PATH form"
    assert names_the_command(text)


def test_docs_inspect_page_shows_the_next_line_and_the_python_literal() -> None:
    text = page_text("commands/inspect.md")
    assert {"True", "False", "None"} <= ticked(text)
    shown = [
        line.split("next: ", 1)[1]
        for line in text.splitlines()
        if "next: poisson-prove sweep --try" in line
    ]
    assert any({"--target", "--config", "--seed"} <= set(sh_words(line)) for line in shown), shown


def test_docs_your_own_agent_says_how_to_run_one_stored_conversation_again() -> None:
    assert names_the_command(page_text("your-own-agent.md"))


def test_docs_the_0_6_0_entry_adds_the_named_case_and_changes_the_python_line() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    (entry,) = re.findall(r"^## 0\.6\.0.*?(?=^## )", text, flags=re.M | re.S)
    items = [item for item in re.split(r"\n(?=- )", entry) if item.startswith("- ")]
    added = [
        i
        for i in items
        if "--config" in i and "--seed" in i and "in_spec" in i and "@PATH" in i and "inspect" in i
    ]
    assert len(added) == 1, items
    changed = [i for i in items if all(f"`{w}`" in i for w in ("True", "False", "None"))]
    assert len(changed) == 1, items


# ---------- the lab amendment (2026-12-06): O14's added sentence, O15, O16, O17 ----------

#: The amendment's rollouts, written by ``amend`` beside ``make``'s. Each says it was called, as
#: the counting rollout does, but for the one whose import raises in the call's own process.
AMENDED = {
    # Reading (n): whether an OpenTelemetry SDK tracer provider is installed when it is called,
    # and spans of its own: one step, and inside it one model call with tokens.
    "captured_probe": HEAD
    + """

def rollout(cfg, seed):
    _said(cfg, seed)
    from opentelemetry import trace
    try:
        from opentelemetry.sdk.trace import TracerProvider
        installed = isinstance(trace.get_tracer_provider(), TracerProvider)
    except ImportError:
        installed = False
    tracer = trace.get_tracer("m5-a2-probe")
    with tracer.start_as_current_span("a2 step"):
        with tracer.start_as_current_span("a2 model call") as span:
            span.set_attribute("gen_ai.operation.name", "chat")
            span.set_attribute("gen_ai.usage.input_tokens", 3)
            span.set_attribute("gen_ai.usage.output_tokens", 5)
    return Episode(outcome="resolved", t=1, horizon=20, meta={"provider": installed})
""",
    "exiting": rollout_module("os._exit(3)"),
    "unstorable": rollout_module(
        'return Episode(outcome="resolved", t=1, horizon=20, meta={"kept": object()})'
    ),
    # Reading (o): imported once by the check, in a process of its own, and raising when the
    # call's own process imports it, the second import. ``import_count`` resets it.
    "imported_twice": """\
import os
from pathlib import Path

_COUNT = Path(os.environ["M5_CALLS"]).with_name("imports.count")
_SEEN = int(_COUNT.read_text()) + 1 if _COUNT.exists() else 1
_COUNT.write_text(str(_SEEN))
if _SEEN >= 2:
    raise RuntimeError("imported a second time")
"""
    + rollout_module(BODIES["counting"]),
}

#: A spec of one condition at one replicate, with ``[capture]``: a sweep of it is given
#: ``--max-mde 1``, and a plain trial of it too.
CAPTURED_SPEC = (
    spec_toml(
        target="captured_probe:rollout",
        replicates=1,
        tasks=("search",),
        rates=(0.3,),
        outcomes=("resolved",),
        failures=(),
    )
    + "\n[capture]\ninstrument = []\ncontent = false\nmax_observation_bytes = 16384\n"
)


@pytest.fixture(autouse=True)
def _no_amended_modules() -> Iterator[None]:
    for name in AMENDED:
        sys.modules.pop(name, None)
    yield
    for name in AMENDED:
        sys.modules.pop(name, None)


def amend(here: Here) -> None:
    for name, body in AMENDED.items():
        (here.root / f"{name}.py").write_text(body, encoding="utf-8")
    (here.root / "captured.toml").write_text(CAPTURED_SPEC, encoding="utf-8")


def import_count(here: Here) -> None:
    here.log.with_name("imports.count").unlink(missing_ok=True)


def span_names(trace: Any) -> set[str]:
    if not isinstance(trace, dict):
        return set()
    return {str(span.get("name")) for span in trace.get("spans") or []}


def stored_runs(store: Path) -> list[str]:
    return sorted(p.name for p in store.iterdir() if (p / "manifest.json").is_file())


# ---------- O15: a named case installs [capture]; no trial applies [chaos] ----------
#
# The sweep and the named case: ``test_o15_capture_is_applied_by_a_sweep_and_by_a_named_case_*``
# in section 7.5 above (moved by M5L-1). [chaos]: ``test_edge_chaos_is_applied_by_a_sweep_and_by_no_trial``,
# which stays.


def test_o15_a_plain_trial_of_a_capture_spec_installs_nothing_and_returns_no_trace(
    here: Here,
) -> None:
    """O15 (M5L-1, M5L-2): a plain trial calls the probe with no tracer provider installed and
    returns no trace, as d4f16b0 does."""
    pytest.importorskip("opentelemetry.sdk", reason="capture lives behind the [agent] extra")
    amend(here)
    r = here.tried("captured.toml", "--max-mde", "1", "--salt", SALT)
    assert r.code == 0, r.text[-1500:]
    trial = strict(r.out)["try"]
    assert trial["meta"] == {"provider": False}, trial["meta"]
    assert trial["model_calls"] is None and trial["tokens"] is None, trial


@pytest.mark.parametrize("named", [True, False], ids=["named", "plain"])
def test_o15_a_capture_spec_without_the_agent_extra_is_refused_before_the_call_with_an_empty_stdout(
    named: bool, here: Here
) -> None:
    """Section 7.5 (Carbon's finding 2.5) and section 7.3's "what still prints an empty stdout":
    with OpenTelemetry hidden, the check refuses the spec, naming ``[capture]`` and the extra;
    exit 1, stdout empty under ``--json``, nothing called."""
    import test_pf11_setup_agent as pf11

    amend(here)
    child = pf11.run_child(
        here.root,
        here.root.parent / "hidden",
        "sweep",
        "captured.toml",
        "--try",
        *(
            ["--config", as_json({"task_id": "search", "tool_fail_rate": 0.3}), "--seed", "1"]
            if named
            else []
        ),
        "--yes",
        "--json",
        hide=("opentelemetry",),
        extra={"M5_CALLS": str(here.log)},
    )
    assert child.code == 1, (child.out[-500:], child.err[-1500:])
    assert child.out == "", child.out
    (error,) = [line for line in child.err.splitlines() if line.startswith("error: ")]
    assert "[capture]" in error and "agent" in child.err, child.err
    assert here.calls() == []


# ---------- O16: a failed call is a document under --json ----------

#: K3's endings: the target, more words, and ``call.ended``, ``call.during`` and ``call.outcome``.
O16_ENDINGS: dict[str, tuple[str, tuple[str, ...], str, str | None, str | None]] = {
    "a raise in the rollout": ("raising:rollout", (), "raised", "call", None),
    "a raise while the call's own process imports the target": (
        "imported_twice:rollout",
        (),
        "raised",
        "import",
        None,
    ),
    "a timeout": ("sleeping:rollout", ("--episode-timeout", "1"), "timeout", "call", None),
    "a process that ends itself": ("exiting:rollout", (), "exited", None, None),
    "a value that is not an Episode": ("not_an_episode:rollout", (), "not_an_episode", None, None),
    "an Episode whose meta cannot be stored": ("unstorable:rollout", (), "unstorable", None, None),
    "an outcome [declare] does not list": (
        "undeclared:rollout",
        (),
        "undeclared_outcome",
        None,
        "mystery",
    ),
}
#: Section 7.3 step 1's ``call`` keys. A build may add keys within ``/1``.
CALL_KEYS = {"condition", "seed", "in_spec", "ended", "during", "outcome", "seconds", "printed"}


@pytest.mark.parametrize("which", ["named", "plain"])
@pytest.mark.parametrize("ending", list(O16_ENDINGS))
def test_o16_a_failed_call_under_json_prints_one_failed_document_and_stderr_as_without_json(
    ending: str, which: str, here: Here
) -> None:
    """O16, readings (o), (p) and (q): exit 1; stdout one ``sweep/1`` document, verdict
    ``failed``, no ``try``, a ``call`` object saying how the call ended, on which case and seed,
    and whether the case is the spec's, its ``next`` the ``next:`` lines of stderr; stderr the
    one without ``--json`` prints."""
    amend(here)
    target, more, ended, during, outcome = O16_ENDINGS[ending]
    if which == "named":
        words = ["--config", as_json(O10_CASE), "--seed", str(O10_SEED)]
        condition, seed, held = O10_CASE, O10_SEED, False
    else:
        words = ["--salt", SALT]
        condition, seed, held = FIRST, derive_seed(SALT, config_hash(FIRST), 0), True
    ran = {}
    for json_ in (True, False):
        import_count(here)
        ran[json_] = here.tried("--target", target, *words, *more, json_=json_)
        assert ran[json_].code == 1, ran[json_].text[-1500:]
    r = ran[True]
    document = strict(r.out)
    assert document["schema"] == SCHEMA and document["verdict"] == "failed", document
    assert list(document)[:3] == ["schema", "verdict", "sentence"] and list(document)[-1] == "next"
    assert isinstance(document["sentence"], str) and document["sentence"], document
    assert "try" not in document, document
    call = document["call"]
    assert CALL_KEYS <= set(call), sorted(call)
    assert (call["ended"], call["during"], call["outcome"]) == (ended, during, outcome), call
    assert (call["condition"], call["seed"], call["in_spec"]) == (condition, seed, held), call
    assert type(call["seed"]) is int and type(call["in_spec"]) is bool, call
    seconds = call["seconds"]
    assert isinstance(seconds, int | float) and not isinstance(seconds, bool) and seconds >= 0, call
    assert type(call["printed"]) is int and call["printed"] == 0, call
    assert len(r.errors) == 1 and r.nexts and document["next"] == r.nexts, (document, r.err)
    assert r.err == ran[False].err, (r.err, ran[False].err)
    text = ran[False].out.splitlines()
    assert (
        text
        and text[0].startswith("try  ")
        and not [line for line in text if line.lstrip().startswith(("{", "ok  "))]
    ), text
    called = here.calls()
    if during != "import" and called:
        assert {(json.dumps(c["cfg"], sort_keys=True), c["seed"]) for c in called} == {
            (json.dumps(condition, sort_keys=True), seed)
        }, called


def test_o16_with_config_alone_the_failed_documents_seed_is_the_one_the_call_used(
    here: Here,
) -> None:
    r = here.tried("--target", "raising:rollout", "--config", as_json(O10_CASE))
    assert r.code == 1, r.text[-1500:]
    (made,) = here.calls()
    call = strict(r.out)["call"]
    assert (call["condition"], call["seed"]) == (O10_CASE, made["seed"]), (call, made)


def test_o16_a_no_at_the_question_under_json_prints_the_stopped_document_and_calls_nothing(
    here: Here,
) -> None:
    """O16: an ending decided before the call's process starts prints no ``failed`` document.
    A wrong command line (O8), a target the check refuses (O9) and the gate's refusal of a plain
    trial (O7) are held above, and ``[capture]`` without its extra by O15's refusal test."""
    r = here.run(
        "sweep",
        "--try",
        "--target",
        "raising:rollout",
        "--config",
        as_json(O10_CASE),
        "--seed",
        str(O10_SEED),
        "--json",
        stdin=Terminal("n\n"),
    )
    assert r.code == 0, r.text[-1500:]
    assert strict(r.out)["verdict"] == "stopped"
    assert here.calls() == []


# ---------- O14's added sentence: the call rows, failed among the words ----------

#: Section 2.2's ``call`` rows, in the page's layout (reading (i)); every ``call.*`` row reads
#: ``always`` on the page, as the ``try.*`` rows do.
CALL_ROWS = [
    ("`call`", "object", "when `verdict` is `failed`"),
    ("`call.condition`", "object", "always"),
    ("`call.seed`", "whole number", "always"),
    ("`call.in_spec`", "true or false", "always"),
    (
        "`call.ended`",
        "one of `raised`, `timeout`, `exited`, `not_an_episode`, `unstorable`, `undeclared_outcome`",
        "always",
    ),
    ("`call.during`", "one of `import`, `call`, or null", "always"),
    ("`call.outcome`", "string or null", "always"),
    ("`call.seconds`", "number", "always"),
    ("`call.printed`", "whole number", "always"),
]


def call_rows() -> Any:
    m1 = _m1()
    return m1.read_rows(
        [["Key", "Type", "Present"], *map(list, CALL_ROWS)], m1.page_rows, "the spec"
    )


def as_read(row: Any) -> Any:
    """A row as read, with a closed list's words as a set: the order a page writes them in is not
    the spec's to fix."""
    kind, when = row
    return (kind.name, frozenset(kind.words), kind.null, when)


def test_o14_the_sweep_table_lists_the_call_keys_from_0_6_0() -> None:
    m1 = _m1()
    on_page, spec = m1.page_rows(m1.SWEEP), call_rows()
    missing = [m1.shown(path) for path in spec if path not in on_page]
    assert not missing, missing
    moved = {
        m1.shown(path): (on_page[path], row)
        for path, row in spec.items()
        if as_read(on_page[path]) != as_read(row)
    }
    assert not moved, moved
    (row,) = [line for line in m1.key_table(m1.SWEEP) if line[0] == "`call`"]
    assert "0.6.0" in row[2], row


@pytest.mark.parametrize("which", ["named", "plain"])
def test_o14_a_printed_failed_document_holds_every_key_the_page_names(
    which: str, here: Here
) -> None:
    r = here.tried(
        "--target",
        "raising:rollout",
        *(["--config", as_json(NESTED), "--seed", str(TOP)] if which == "named" else []),
    )
    assert r.code == 1, r.text[-1500:]
    m1 = _m1()
    document = strict(r.out)
    found = m1.problems(document, m1.page_rows(m1.SWEEP))
    assert not found, found
    assert not m1.problems(document, call_rows()), document


def test_o14_a_removed_call_ended_or_call_seed_fails_by_name() -> None:
    """The ``call`` rows held against ``failed`` documents with one key taken out each."""
    m1 = _m1()
    good = {
        "condition": {},
        "seed": 1,
        "in_spec": False,
        "ended": "raised",
        "during": "call",
        "outcome": None,
        "seconds": 0.1,
        "printed": 0,
    }
    for key in ("ended", "seed"):
        doc = {
            "schema": SCHEMA,
            "verdict": "failed",
            "sentence": "s",
            "call": {k: v for k, v in good.items() if k != key},
            "next": [],
        }
        assert f"call.{key} is not there" in m1.problems(doc, call_rows()), key
    whole = {"schema": SCHEMA, "verdict": "failed", "sentence": "s", "call": good, "next": []}
    assert m1.problems(whole, call_rows()) == []
    gone = {k: v for k, v in whole.items() if k != "call"}
    assert m1.problems(gone, call_rows()) == ["call is not there"]


# ---------- O17: config_hash is on the page ----------


def test_o17_the_python_names_list_config_hash_and_it_imports() -> None:
    """O17 (M5L-8): the page's Python names name ``poisson_prove.store.config_hash``, and the
    name, imported as written, is the function a stored row's ``config_hash`` comes from."""
    import importlib

    m1 = _m1()
    named = set(m1.TICK.findall(m1.section(m1.page(), "python names")))
    assert "poisson_prove.store.config_hash" in named, sorted(named)
    module, _, attr = "poisson_prove.store.config_hash".rpartition(".")
    function = getattr(importlib.import_module(module), attr)
    assert function is config_hash and function(LAST) == config_hash(dict(reversed(LAST.items())))


def test_o17_every_stored_row_of_the_packaged_example_carries_config_hash_of_its_config(
    here: Here,
) -> None:
    """O17: green at d4f16b0, pinned so it keeps."""
    for name in ("prove.toml", "counting.py"):
        (here.root / name).unlink()
    made = here.run("init", "--example")
    assert made.code == 0, made.text[-1500:]
    swept = here.run(
        "--store", "runs", "sweep", "--yes", "--replicates", "2", "--max-mde", "1", "--salt", SALT
    )
    assert swept.code == 0, swept.text[-1500:]
    rows = stored_rows(here.root / "runs")
    assert rows
    wrong = [row["config"] for row in rows if config_hash(row["config"]) != row["config_hash"]]
    assert not wrong, wrong


O17_CASES = {
    "as stored": LAST,
    "its keys in another order": {"tool_fail_rate": 1.0, "task_id": "refund"},
    "1 for 1.0": {"task_id": "refund", "tool_fail_rate": 1},
}


def test_o17_a_named_cases_condition_hashes_to_the_stored_rows_config_hash(here: Here) -> None:
    """O17: a named case of a stored row's config, as stored, with its keys in another order and
    with ``1`` for ``1.0``: ``config_hash(try.condition)`` is the row's ``config_hash``. Green at
    d4f16b0, pinned so it keeps."""
    swept = here.run(
        "--store", "runs", "sweep", "--yes", "--replicates", "2", "--max-mde", "1", "--salt", SALT
    )
    assert swept.code == 0, swept.text[-1500:]
    (row, *_) = [row for row in stored_rows(here.root / "runs") if row["config"] == LAST]
    for name, cfg in O17_CASES.items():
        r = here.tried("--config", as_json(cfg), "--seed", str(int(row["seed"])))
        assert r.code == 0, (name, r.text[-1500:])
        condition = strict(r.out)["try"]["condition"]
        assert condition == cfg and config_hash(condition) == row["config_hash"], (name, condition)


# ---------- section 7.3's options table: --max-cost on a spec with no [cost] ----------


def test_options_max_cost_on_a_named_case_of_a_spec_with_no_cost_exits_0_with_its_note(
    here: Here,
) -> None:
    """Section 7.3's options table (M5L-5): taken and not held whether or not the spec declares
    ``[cost]``. Green at d4f16b0, and it says so: finding 3.2's exit 1 is a sweep's."""
    r = here.tried("--config", as_json(LAST), "--seed", "1", "--max-cost", "0")
    assert r.code == 0, r.text[-1500:]
    assert len(here.calls()) == 1
    assert any("--max-cost" in note for note in r.notes), r.notes


# ---------- sections 7.6 and 9 as amended: the docs and the CHANGELOG ----------


def test_docs_the_sweep_page_names_the_failed_document_and_its_call_object() -> None:
    """Section 7.6 as amended (M5L-4), by facts (reading (m))."""
    named = ticked(page_text("commands/sweep.md"))
    assert {"failed", "call"} <= named, sorted({"failed", "call"} - named)


def test_docs_the_0_6_0_entry_has_the_amendments_three_lines() -> None:
    """Section 9 as amended: ``[capture]`` on a named case (M5L-1), the ``failed`` document
    (M5L-4), ``config_hash`` among the Python names (M5L-8), one item each."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    (entry,) = re.findall(r"^## 0\.6\.0.*?(?=^## )", text, flags=re.M | re.S)
    items = [item for item in re.split(r"\n(?=- )", entry) if item.startswith("- ")]
    wanted = {
        "capture": ("`[capture]`", "--config", "--seed"),
        "failed": ("`failed`", "`call`", "--json"),
        "config_hash": ("`poisson_prove.store.config_hash`",),
    }
    found = {
        name: [i for i in items if all(w in i for w in words)] for name, words in wanted.items()
    }
    assert all(len(hits) == 1 for hits in found.values()), found
