"""A refused dry run under ``--json`` prints one document.

``poisson-prove sweep --dry-run --json`` that is refused with exit 1 prints one
``poisson-prove.sweep/1`` document on stdout: the verdict ``refused`` and a ``reason`` word saying
which kind of refusal it is. The words are ``underpowered`` (the power gate), ``store``, ``spec``,
``option``, ``run``, ``target``, ``setup`` and ``cost``. ``sentence`` is the ``error:`` line of the
same command and ``next`` its ``next:`` lines; their wording is not held here, only that the
document and stderr say the same thing.

| What is held | Tests |
|---|---|
| one refusal of each word prints the document | ``test_sr32_*`` |
| every refusal a dry run can reach prints its word | ``test_sr33_*`` |
| what a refused document never carries | ``test_sr34_*`` |
| a refusal for cost carries the plan where the plan was made | ``test_sr35_*`` |
| the power gate's document is the same from every mode | ``test_sr36_*`` |
| the same refusals outside a dry run leave stdout empty | ``test_sr37_*`` |
| a wrong command line (exit 2) leaves stdout empty | ``test_sr38_*`` |
| stderr is the same with and without ``--json`` | ``test_sr39_*`` |
| a refused dry run writes nothing to the store | ``test_sr40_*`` |
| a wrong ``[modal]`` value or batch option is refused when the sweep is planned | ``test_sr61_*`` |
| a target whose import raises is refused by the sweep as by the dry run | ``test_sr64_*`` |

The refusals are reached three ways. On this machine the command line runs in this process, in a
folder copied for each test from one built once: a sweep file, and a store holding one complete
run, one partial run and one run whose manifest was damaged. Modal's plan is reached with a
stand-in ``modal`` package that is signed in or not and is never called. A cloud account's
refusals are reached with the stand-in cluster software and AWS command line of the cloud tests.
No test here makes a paid call or needs an account.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import cli
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_rb_cloud_readiness import hide_the_extra, install_modal, simulate_windows

SCHEMA = "poisson-prove.sweep/1"
MOCK = "poisson_prove.examples.mock_agent:rollout"
SALT = "0123456789abcdef0123456789abcdef"
WORDS = ("underpowered", "store", "spec", "option", "run", "target", "setup", "cost")
ENVELOPE = ("schema", "verdict", "sentence", "next")
#: The keys of the power gate's reading: there only when ``reason`` is ``underpowered``.
GATE_KEYS = ("reading", "mde", "accepted", "replicates", "replicates_needed", "offered", "most_conditions",
             "earlier_run", "earlier_run_name", "earlier_replicates")
#: The keys a plan's document carries: there only when the plan was made before the refusal.
PLAN_KEYS = ("plan", "cost", "run_salt", "target_file", "design_mde", "design_paired")
#: The keys of a run: a refused dry run made none.
RUN_KEYS = ("run_id", "run_name", "stopped_by", "signal", "status", "rows", "with_outcome", "no_outcome",
            "timed_out", "wall_time_s", "outcomes", "baseline", "try", "call")
IN_PLAN = {"rollouts", "cells", "replicates", "backend", "target", "cost", "lines"}
IN_COST = {"compute_usd", "agent_usd_per_rollout", "agent_usd", "agent_basis", "total_usd", "cap_usd"}
STORE_VARIABLES = ("PROOFLOAD_STORE", "POISSON_PROVE_STORE")


# ---------- the sweep file ----------

HEAD = f'target = "{MOCK}"\ntarget_id = "sized"\nt_unit = "tool_calls"\nreplicates = 2\n'
AXES = (
    '\n[axes.task_id]\ntype = "categorical"\nvalues = ["search"]\n'
    '\n[axes.tool_fail_rate]\ntype = "continuous"\nvalues = [0.3]\n'
)
DECLARE = '\n[declare]\nfailures = ["violated"]\n'
MODAL = '\n[modal]\nconcurrency = 1\nbatch_size = 8\n\n[modal.image]\npython = "3.11"\n'


def sweep_file(more: str = "", *, head: str = HEAD, axes: str = AXES, top: str = "") -> str:
    """A sweep file of one condition and two replicates of the keyless mock agent. ``top`` is put
    among the top-level keys, ``more`` after the last table."""
    return head + top + axes + DECLARE + more


def without(line: str, text: str = HEAD) -> str:
    """``text`` less the one line that starts with ``line``."""
    kept = [one for one in text.splitlines(keepends=True) if not one.startswith(line)]
    assert len(kept) == len(text.splitlines()) - 1, line
    return "".join(kept)


def modal_file(table: str = "", image: str = 'python = "3.11"\n') -> str:
    return sweep_file(f"\n[modal]\nconcurrency = 1\nbatch_size = 8\n{table}\n[modal.image]\n{image}")


# ---------- one command, run in this process ----------


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str


def error_line(r: Any) -> str:
    """The one ``error:`` line of stderr, less ``error: ``."""
    lines = [line for line in r.err.splitlines() if line.startswith("error: ")]
    assert len(lines) == 1, r
    return lines[0][len("error: "):]


def next_lines(r: Any) -> list[str]:
    return [line[len("  next: "):] for line in r.err.splitlines() if line.startswith("  next: ")]


def document(r: Any) -> dict[str, Any]:
    """Stdout as the one strict JSON document it must be."""
    assert r.out != "", f"stdout is empty; exit {r.code}; stderr: {r.err[-600:]}"
    assert r.out.endswith("}\n"), r.out

    def refuse(token: str) -> Any:
        raise AssertionError(f"not strict JSON: {token}")

    read = json.loads(r.out, parse_constant=refuse)
    assert isinstance(read, dict), r.out
    return read


def refused_document(r: Any, word: str) -> dict[str, Any]:
    """The checks every refused dry run's document passes: exit 1, the envelope, its word, and
    stderr's own ``error:`` and ``next:`` lines repeated."""
    assert r.code == 1, r
    read = document(r)
    keys = list(read)
    assert keys[0] == "schema" and keys[-1] == "next", keys
    assert (read["schema"], read["verdict"]) == (SCHEMA, "refused"), read
    assert read["reason"] == word, (read["reason"], word, read["sentence"])
    assert read["sentence"] == error_line(r), (read["sentence"], r.err)
    assert read["next"] == next_lines(r), (read["next"], r.err)
    return read


def never_carried(read: dict[str, Any], *, plan: bool) -> list[str]:
    """The keys of ``read`` a refused dry run's document must not hold, as keys at all."""
    wrong = [key for key in RUN_KEYS if key in read]
    if read["reason"] != "underpowered":
        wrong += [key for key in GATE_KEYS if key in read]
    if not plan:
        wrong += [key for key in PLAN_KEYS if key in read]
    return wrong


class Scene:
    """One test's folder: the sweep file, the store, a home of its own."""

    def __init__(self, root: Path, home: Path) -> None:
        self.root = root
        self.home = home
        self.store = root / "runs"

    def run(self, *argv: str) -> Result:
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())
        return Result(code, out.getvalue(), err.getvalue())

    def write(self, name: str, text: str | bytes) -> Path:
        path = self.root / name
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
        return path

    def run_id(self, name: str) -> str:
        return (self.root / f"{name}.id").read_text(encoding="utf-8").strip()

    def names(self, text: str | bytes) -> None:
        self.write("runs/trace-names.toml", text)

    def files(self) -> dict[str, bytes]:
        if not self.store.exists():
            return {}
        return {str(p.relative_to(self.store)): p.read_bytes() for p in sorted(self.store.rglob("*")) if p.is_file()}


def _build(root: Path) -> None:
    """The folder every test copies: ``ok.toml``, and a store with the complete run ``whole``, the
    partial run ``part`` and the run ``torn`` whose manifest is no longer JSON."""
    scene = Scene(root, root / "home")
    scene.write("ok.toml", sweep_file())
    before: set[str] = set()
    for name, more in (("whole", ()), ("part", ("--max-rollouts", "1")), ("torn", ())):
        r = scene.run("--store", str(scene.store), "sweep", str(root / "ok.toml"), "--yes", "--json", "--max-mde", "1",
                      "--name", name, *more)
        assert r.code in (0, 3), r
        (made,) = {p.name for p in scene.store.iterdir() if (p / "manifest.json").is_file()} - before
        before.add(made)
        scene.write(f"{name}.id", made)
    (scene.store / scene.run_id("torn") / "manifest.json").write_text("{ torn", encoding="utf-8")


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("refused-dry-run")
    home = root / "home"
    home.mkdir()
    saved = {name: os.environ.get(name) for name in ("HOME", *STORE_VARIABLES)}
    os.environ["HOME"] = str(home)
    for name in STORE_VARIABLES:
        os.environ.pop(name, None)
    try:
        _build(root)
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    return root


@pytest.fixture
def scene(built: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Scene:
    root = tmp_path / "work"
    shutil.copytree(built, root, ignore=shutil.ignore_patterns("home"))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in list(os.environ):
        if name in STORE_VARIABLES or name.startswith("MODAL_"):
            monkeypatch.delenv(name, raising=False)
    # A sweep imports ``agent.py`` in this process, where another file's may still be loaded under that name.
    monkeypatch.delitem(sys.modules, "agent", raising=False)
    monkeypatch.chdir(root)
    return Scene(root, home)


# ---------- the refusals reached on this machine and on Modal's plan ----------


@dataclass(frozen=True)
class Site:
    """One refusal: its word, the sweep file (``None`` for none written), the words after
    ``sweep`` (``FILE`` is the sweep file's place) and what to arrange first."""

    name: str
    word: str
    file: str | bytes | None = None
    argv: tuple[str, ...] = ("FILE",)
    before: Callable[[Scene, pytest.MonkeyPatch], None] | None = None
    store: bool = True
    #: ``--max-mde 1`` is added, so the power gate refuses nothing.
    open_gate: bool = True
    #: The package of the extra the sweep file's table asks for first: without it the refusal is
    #: ``setup``, before the table is read.
    needs: str = ""
    #: Modal's client: "" for the real one untouched, ``in`` for a stand-in that is signed in,
    #: ``out`` for one that is not.
    modal: str = ""
    #: Whether the plan was made before the refusal, so the document carries its keys.
    plan: bool = False
    #: Whether the same refusal is met without ``--dry-run`` and under ``--try``.
    started: bool = True
    tried: bool = True
    #: Whether the dry run is refused. Where it is not, the trial alone is.
    dry: bool = True
    #: A refusal the dry run did not make before: the value was checked only once the sweep
    #: started, or not at all.
    added: bool = False

    def words(self) -> list[str]:
        words = ["sweep", *("case.toml" if word == "FILE" else word for word in self.argv)]
        if self.open_gate:
            words += ["--max-mde", "1"]
        return (["--store", "runs"] if self.store else []) + words


def arrange(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    if site.file is not None or "FILE" in site.argv:
        scene.write("case.toml", sweep_file() if site.file is None else site.file)
    if site.modal:
        install_modal(monkeypatch, "ak-stand-in-token-id" if site.modal == "in" else None)
    if site.before is not None:
        site.before(scene, monkeypatch)


def _descriptor(text: str) -> Callable[[Scene, pytest.MonkeyPatch], None]:
    def before(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
        path = scene.store / ".poisson" / "store.json"
        if text == "newer":
            held = json.loads(path.read_text(encoding="utf-8"))
            kind, _, major = held["format"].rpartition("/")
            held["format"] = f"{kind}/{int(major) + 1}"
            path.write_text(json.dumps(held), encoding="utf-8")
        else:
            path.write_text(text, encoding="utf-8")
    return before


def _names(text: str | bytes) -> Callable[[Scene, pytest.MonkeyPatch], None]:
    def before(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
        scene.names(text.replace("WHOLE", scene.run_id("whole")) if isinstance(text, str) else text)
    return before


def _names_folder(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    (scene.store / "trace-names.toml").mkdir()


def _retired_default(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    (scene.root / "proofload-runs").mkdir()


def _folder_for_file(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    (scene.root / "case.toml").unlink()
    (scene.root / "case.toml").mkdir()


def _no_module(*names: str) -> Callable[[Scene, pytest.MonkeyPatch], None]:
    """The named packages not installed, as the import system reports a package that is not."""
    def before(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
        for name in names:
            monkeypatch.setitem(sys.modules, name, None)
    return before


def _target(text: str, limit: float | None = None) -> Callable[[Scene, pytest.MonkeyPatch], None]:
    """``agent.py`` beside the sweep file, which names ``agent:rollout``."""
    def before(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
        scene.write("agent.py", text)
        if limit is not None:
            from poisson_prove.core import _ops

            monkeypatch.setattr(_ops, "IMPORT_LIMIT_S", limit)
    return before


def _resumed(name: str, *more: str) -> tuple[str, ...]:
    return ("FILE", "--resume", name, *more)


OWN = sweep_file(head=HEAD.replace(MOCK, "agent:rollout"))
ROLLOUT = (
    "from poisson_prove.examples.mock_agent import rollout as _mock\n\n\n"
    "def rollout(cfg, seed):\n    return _mock(cfg, seed)\n"
)
PRICED = sweep_file("\n[cost]\nusd_per_rollout = 1\n")

SITES: tuple[Site, ...] = (
    # the store
    Site("store-newer-format", "store", before=_descriptor("newer")),
    Site("store-descriptor-not-json", "store", before=_descriptor("{ torn")),
    Site("store-descriptor-not-an-object", "store", before=_descriptor("[1]")),
    Site("store-retired-default", "store", before=_retired_default, store=False),
    Site("store-names-file-unreadable", "store", before=_names_folder),
    Site("store-names-not-utf8", "store", before=_names(b"\xff\xfe\x00")),
    Site("store-names-not-toml", "store", before=_names("version = = 1\n")),
    Site("store-names-nested-too-deep", "store", before=_names("x = " + "[" * 5000 + "]" * 5000 + "\n")),
    Site("store-names-unknown-key", "store", before=_names('version = 1\ncolour = "red"\n')),
    Site("store-names-no-version", "store", before=_names("[names]\n")),
    Site("store-names-version-not-a-number", "store", before=_names('version = "1"\n')),
    Site("store-names-another-version", "store", before=_names("version = 2\n")),
    Site("store-names-not-a-table", "store", before=_names('version = 1\nnames = "x"\n')),
    Site("store-names-value-not-an-id", "store", before=_names("version = 1\n[names]\nfirst = 1\n")),
    Site("store-names-two-spellings-of-one", "store",
         before=_names('version = 1\n[names]\n"first" = "WHOLE"\n" first" = "WHOLE"\n')),
    Site("store-names-a-run-not-held", "store", before=_names('version = 1\n[names]\nfirst = "20200101T000000Z-nosuch"\n')),
    Site("store-names-not-a-name", "store", before=_names('version = 1\n[names]\n"#1" = "WHOLE"\n')),
    Site("store-names-two-for-one-run", "store", before=_names('version = 1\n[names]\nfirst = "WHOLE"\nsecond = "WHOLE"\n')),
    # the sweep file
    Site("spec-no-sweep-file", "spec", argv=()),
    Site("spec-not-utf8", "spec", file=b"\xff\xfe\x00"),
    Site("spec-cannot-be-read", "spec", before=_folder_for_file),
    Site("spec-not-toml", "spec", file="replicates = = 2\n"),
    Site("spec-no-target-id", "spec", file=sweep_file(head=without("target_id"))),
    Site("spec-no-axes", "spec", file=sweep_file(axes="")),
    Site("spec-axis-no-type", "spec", file=sweep_file(axes='\n[axes.task_id]\nvalues = ["search"]\n')),
    Site("spec-axis-no-values", "spec", file=sweep_file(axes='\n[axes.task_id]\ntype = "categorical"\n')),
    Site("spec-capture-no-cap", "spec", file=sweep_file("\n[capture]\ninstrument = []\n")),
    Site("spec-cost-no-rate", "spec", file=sweep_file('\n[cost]\nbasis = "a guess"\n')),
    Site("spec-unknown-key", "spec", file=sweep_file(top="replicats = 2\n")),
    Site("spec-unknown-table", "spec", file=sweep_file("\n[extras]\ncolour = 1\n")),
    Site("spec-unknown-axis-key", "spec", file=sweep_file(axes=AXES + "colour = 1\n")),
    Site("spec-unknown-capture-key", "spec", file=sweep_file("\n[capture]\nmax_observation_bytes = 100\ncolour = 1\n")),
    Site("spec-unknown-chaos-key", "spec", file=sweep_file("\n[chaos]\ncolour = 1\n")),
    Site("spec-unknown-declare-key", "spec", file=sweep_file(axes=AXES).replace("[declare]\n", "[declare]\ncolour = 1\n")),
    Site("spec-unknown-cost-key", "spec", file=sweep_file("\n[cost]\nusd_per_rolout = 0\n")),
    Site("spec-unknown-cloud-key", "spec", file=sweep_file("\n[cloud]\ncolour = 1\n"), needs="burla"),
    Site("spec-unknown-modal-key", "spec", file=sweep_file("\n[modal]\ncolour = 1\n"), needs="modal"),
    Site("spec-name-in-the-file", "spec", file=sweep_file(top='name = "mine"\n')),
    Site("spec-retired-burla-table", "spec", file=sweep_file('\n[burla]\nhead_url = "http://127.0.0.1:1"\n')),
    Site("spec-retired-head-url", "spec", file=sweep_file('\n[cloud]\nhead_url = "http://127.0.0.1:1"\n'), needs="burla"),
    Site("spec-number-not-finite", "spec", file=sweep_file('\n[[scenarios]]\ntask_id = "search"\ntool_fail_rate = nan\n')),
    Site("spec-value-a-condition-cannot-hold", "spec",
         file=sweep_file(axes='\n[axes.task_id]\ntype = "categorical"\nvalues = [1979-05-27]\n')),
    Site("spec-scenario-not-a-table", "spec", file=sweep_file(top="scenarios = [1]\n")),
    Site("spec-capture-span-cap-not-a-count", "spec", file=sweep_file("\n[capture]\nmax_observation_bytes = 100\nmax_spans = 0\n")),
    Site("spec-capture-cap-not-a-count", "spec", file=sweep_file("\n[capture]\nmax_observation_bytes = 0\n")),
    Site("spec-capture-not-a-table", "spec", file=sweep_file(top="capture = 1\n")),
    Site("spec-capture-instrument-not-a-list", "spec", file=sweep_file('\n[capture]\nmax_observation_bytes = 100\ninstrument = "x"\n')),
    Site("spec-capture-content-not-true-or-false", "spec", file=sweep_file('\n[capture]\nmax_observation_bytes = 100\ncontent = "yes"\n')),
    Site("spec-chaos-not-a-table", "spec", file=sweep_file(top="chaos = 1\n")),
    Site("spec-chaos-fault-empty", "spec", file=sweep_file('\n[chaos]\nfault = ""\n')),
    Site("spec-chaos-rate-out-of-range", "spec", file=sweep_file("\n[chaos]\nrate = 2\n")),
    Site("spec-chaos-steps-not-a-list", "spec", file=sweep_file('\n[chaos]\nsteps = "x"\n')),
    Site("spec-chaos-fault-not-implemented", "spec", file=sweep_file('\n[chaos]\nfault = "no-such-fault"\n')),
    Site("spec-declare-not-a-table", "spec", file=(HEAD + "declare = 1\n" + AXES)),
    Site("spec-declare-invalid", "spec", file=(HEAD + AXES + "\n[declare]\nfailures = 1\n")),
    Site("spec-cost-not-a-table", "spec", file=sweep_file(top="cost = 1\n")),
    Site("spec-cost-rate-not-a-number", "spec", file=sweep_file('\n[cost]\nusd_per_rollout = "one"\n')),
    Site("spec-cost-rate-below-zero", "spec", file=sweep_file("\n[cost]\nusd_per_rollout = -1\n")),
    Site("spec-cost-basis-not-text", "spec", file=sweep_file("\n[cost]\nusd_per_rollout = 0\nbasis = 1\n")),
    Site("spec-cost-basis-not-one-line", "spec", file=sweep_file('\n[cost]\nusd_per_rollout = 0\nbasis = "one\\ntwo"\n')),
    Site("spec-replicates-zero", "spec", file=sweep_file(head=HEAD.replace("replicates = 2", "replicates = 0"))),
    Site("spec-target-id-empty", "spec", file=sweep_file(head=HEAD.replace('"sized"', '""'))),
    Site("spec-t-unit-empty", "spec", file=sweep_file(head=HEAD.replace('"tool_calls"', '""'))),
    Site("spec-target-empty", "spec", file=sweep_file(head=HEAD.replace(f'"{MOCK}"', '""'))),
    Site("spec-axis-not-a-table", "spec", file=(HEAD + DECLARE + "\n[axes]\ntask_id = 1\n")),
    Site("spec-axis-type-unknown", "spec", file=sweep_file(axes='\n[axes.task_id]\ntype = "ordinal"\nvalues = ["search"]\n')),
    Site("spec-axis-values-empty", "spec", file=sweep_file(axes='\n[axes.task_id]\ntype = "categorical"\nvalues = []\n')),
    Site("spec-scenarios-not-a-list", "spec", file=sweep_file(top="scenarios = 1\n")),
    Site("spec-retain-traces-for-not-a-list", "spec", file=sweep_file(top='retain_traces_for = "violated"\n')),
    Site("spec-cloud-and-modal-together", "spec",
         file=sweep_file(MODAL + '\n[cloud]\nprovider = "aws"\n')),
    Site("spec-modal-not-a-table", "spec", file=sweep_file(top="modal = 1\n"), argv=("FILE", "--backend", "modal"), modal="in", tried=False),
    Site("spec-modal-no-such-image-table", "spec", file=modal_file(), argv=("FILE", "--backend", "modal", "--image", "big"), modal="in", tried=False),
    Site("spec-modal-image-invalid", "spec", file=modal_file(image='python = ""\n'), modal="in", tried=False),
    Site("spec-modal-secrets-invalid", "spec", file=modal_file("secrets = [1]\n"), modal="in", tried=False),
    Site("spec-modal-value-of-the-wrong-type", "spec", file=modal_file('est_seconds_per_episode = "fast"\n'), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-concurrency-zero", "spec", file=modal_file().replace("concurrency = 1", "concurrency = 0"), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-batch-size-zero", "spec", file=modal_file().replace("batch_size = 8", "batch_size = 0"), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-max-rollouts-zero", "spec", file=modal_file("max_rollouts = 0\n"), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-infra-retries-below-zero", "spec", file=modal_file("infra_retries = -1\n"), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-max-cost-below-zero", "spec", file=modal_file("max_cost = -1\n"), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-episode-timeout-zero", "spec", file=modal_file("episode_timeout = 0\n"), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-est-seconds-zero", "spec", file=modal_file("est_seconds_per_episode = 0\n"), modal="in", started=False, tried=False, added=True),
    Site("spec-modal-app-name-empty", "spec", file=modal_file('app_name = ""\n'), modal="in", started=False, tried=False, added=True),
    # the options
    Site("option-modal-only-on-this-machine", "option", argv=("FILE", "--concurrency", "2")),
    Site("option-image-on-this-machine", "option", argv=("FILE", "--image", "big")),
    Site("option-not-for-a-cloud-account", "option", argv=("FILE", "--backend", "cloud", "--concurrency", "2"), tried=False),
    Site("option-note-with-resume", "option", argv=_resumed("part", "--note", "again"), tried=False),
    Site("option-name-with-resume", "option", argv=_resumed("part", "--name", "again"), tried=False),
    Site("option-note-not-recordable", "option", argv=("FILE", "--note", "one\ntwo")),
    Site("option-name-not-a-name", "option", argv=("FILE", "--name", "#1")),
    Site("option-name-already-held", "option", argv=("FILE", "--name", "whole")),
    Site("option-max-mde-out-of-range", "option", argv=("FILE", "--max-mde", "2"), open_gate=False),
    Site("option-max-cost-with-no-cost-table", "option", argv=("FILE", "--max-cost", "1"), tried=False),
    Site("option-batch-size-zero", "option", argv=("FILE", "--batch-size", "0"), started=False, tried=False, added=True),
    Site("option-max-rollouts-zero", "option", argv=("FILE", "--max-rollouts", "0"), started=False, tried=False, added=True),
    Site("option-episode-timeout-zero", "option", argv=("FILE", "--episode-timeout", "0"), started=False, tried=False, added=True),
    Site("option-batch-size-zero-on-modal", "option", file=modal_file(), argv=("FILE", "--batch-size", "0"), modal="in", started=False, tried=False, added=True),
    Site("option-max-rollouts-zero-on-modal", "option", file=modal_file(), argv=("FILE", "--max-rollouts", "0"), modal="in", started=False, tried=False, added=True),
    Site("option-episode-timeout-zero-on-modal", "option", file=modal_file(), argv=("FILE", "--episode-timeout", "0"), modal="in", started=False, tried=False, added=True),
    # the run named
    Site("run-two-answer-to-the-name", "run", argv=("FILE", "--pair-with", "part"), tried=False,
         before=_names('version = 1\n[names]\npart = "WHOLE"\n')),
    Site("run-unknown", "run", argv=("FILE", "--pair-with", "no-such-run"), tried=False),
    Site("run-target-written-wrong", "run", argv=("FILE", "--pair-with", "latest:sized/extra"), tried=False),
    Site("run-target-held-by-no-run", "run", argv=("FILE", "--pair-with", "latest:other"), tried=False),
    Site("run-no-second-newest", "run", argv=("FILE", "--pair-with", "previous"), tried=False),
    Site("run-not-a-row", "run", argv=("FILE", "--pair-with", "#x"), tried=False),
    Site("run-no-such-row", "run", argv=("FILE", "--pair-with", "#9"), tried=False),
    Site("run-manifest-damaged", "run", argv=("FILE", "--pair-with", "TORN"), tried=False),
    Site("run-resume-with-fewer-replicates", "run", argv=_resumed("part", "--replicates", "1"), tried=False),
    Site("run-no-partial-run", "run", argv=("FILE", "--resume"), tried=False,
         before=lambda scene, monkeypatch: shutil.rmtree(scene.store / scene.run_id("part"))),
    Site("run-already-complete", "run", argv=_resumed("whole"), tried=False),
    Site("run-other-target", "run", file=sweep_file(head=HEAD.replace('"sized"', '"resized"')), argv=_resumed("part"), tried=False),
    Site("run-other-t-unit", "run", file=sweep_file(head=HEAD.replace("tool_calls", "steps")), argv=_resumed("part"), tried=False),
    Site("run-other-axis-types", "run", file=sweep_file(axes=AXES.replace('"continuous"', '"categorical"')), argv=_resumed("part"), tried=False),
    Site("run-other-capture-cap", "run", file=sweep_file("\n[capture]\nmax_observation_bytes = 100\n"), argv=_resumed("part"), tried=False),
    Site("run-other-declaration", "run", file=(HEAD + AXES + '\n[declare]\nfailures = ["timeout"]\n'), argv=_resumed("part"), tried=False),
    Site("run-pair-with-other-t-unit", "run", file=sweep_file(head=HEAD.replace("tool_calls", "steps")),
         argv=("FILE", "--pair-with", "whole"), tried=False),
    # the target
    Site("target-not-a-path", "target", argv=("FILE", "--target", "no-colon")),
    Site("target-no-name-after-the-colon", "target", argv=("FILE", "--target", "agent:")),
    Site("target-import-too-slow", "target", file=OWN, before=_target("import time\ntime.sleep(60)\n" + ROLLOUT, limit=1), started=False),
    Site("target-import-ends-the-process", "target", file=OWN, before=_target("import os\nos._exit(7)\n"), started=False),
    Site("target-import-connects", "target", file=OWN,
         before=_target("import socket\ntry:\n    socket.create_connection(('192.0.2.1', 9), timeout=0.2)\nexcept OSError:\n    pass\n" + ROLLOUT), started=False),
    Site("target-import-raises", "target", file=OWN, before=_target("raise RuntimeError('at import')\n"), started=False),
    Site("target-import-raises-a-key-error", "target", file=OWN, before=_target("import os\nos.environ['PROVE_TEST_NOT_SET']\n")),
    Site("target-import-is-not-python", "target", file=OWN, before=_target("def rollout(cfg, seed)\n    return None\n")),
    Site("target-import-raises-outside-exception", "target", file=OWN, before=_target("class Odd(BaseException):\n    pass\nraise Odd('at import')\n")),
    Site("target-modal-not-a-path", "target", file=modal_file(), argv=("FILE", "--target", "no-colon"), modal="in"),
    Site("target-no-such-callable", "target", file=OWN, before=_target("def other(cfg, seed):\n    return None\n"), started=False),
    Site("target-not-a-rollout", "target", file=OWN, before=_target("def rollout(cfg):\n    return None\n"), started=False),
    # this machine and the account
    Site("setup-cloud-extra-not-installed", "setup", argv=("FILE", "--backend", "cloud"), before=_no_module("burla"), tried=False),
    Site("setup-modal-extra-not-installed", "setup", file=modal_file(), before=_no_module("modal"), tried=False),
    Site("setup-agent-extra-not-installed", "setup", file=sweep_file("\n[capture]\nmax_observation_bytes = 100\n"),
         before=_no_module("opentelemetry.sdk"), started=False, dry=False),
    Site("setup-modal-not-signed-in", "setup", file=modal_file(), modal="out", tried=False),
    # the cost
    Site("cost-over-the-cap", "cost", file=PRICED, argv=("FILE", "--max-cost", "1"), plan=True, tried=False),
    Site("cost-modal-cap-with-no-estimate", "cost", file=modal_file(), argv=("FILE", "--max-cost", "5"), modal="in", plan=True, tried=False),
    Site("cost-modal-over-the-cap", "cost", file=modal_file(), argv=("FILE", "--est-seconds", "100000", "--max-cost", "0.01"),
         modal="in", plan=True, tried=False),
    Site("cost-modal-over-the-cap-with-priced-calls", "cost", file=modal_file() + "\n[cost]\nusd_per_rollout = 1\n",
         argv=("FILE", "--est-seconds", "1", "--max-cost", "1"), modal="in", plan=True, tried=False),
    # the power gate
    Site("underpowered-no-condition-flaggable", "underpowered", file=sweep_file(head=HEAD.replace("replicates = 2", "replicates = 1")),
         open_gate=False, plan=True),
    Site("underpowered-design", "underpowered", file=sweep_file(head=HEAD.replace("replicates = 2", "replicates = 20")),
         open_gate=False, plan=True),
    Site("underpowered-earlier-run-short", "underpowered", file=sweep_file(head=HEAD.replace("replicates = 2", "replicates = 200")),
         argv=("FILE", "--pair-with", "whole"), open_gate=False, plan=True, tried=False),
)
BY_NAME = {site.name: site for site in SITES}
assert len(BY_NAME) == len(SITES)


def dry_run(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch, *more: str, json_: bool = True) -> Result:
    arrange(site, scene, monkeypatch)
    words = [scene.run_id("torn") if word == "TORN" else word for word in site.words()]
    return scene.run(*words, "--dry-run", *(["--json"] if json_ else []), *more)


# ---------- the refusals reached on a cloud account's stand-ins ----------


@dataclass(frozen=True)
class CloudSite:
    """One refusal of a cloud sweep: its word and how the stand-ins or the ``[cloud]`` table are
    changed to reach it."""

    name: str
    word: str
    table: dict[str, Any] | None = None
    target: str = "bu_targets.cloud:quick"
    before: Callable[[CloudWorld, pytest.MonkeyPatch], None] | None = None
    argv: tuple[str, ...] = ()
    #: Where the refusal is raised before the command line reads the cloud at all.
    early: bool = False


def _ledger(line: str) -> Callable[[CloudWorld, pytest.MonkeyPatch], None]:
    def before(w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
        (w.root / "ledger.jsonl").write_text(line + "\n", encoding="utf-8")
    return before


def _installs_left_behind(w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    from poisson_prove import executor_cloud

    monkeypatch.setattr(executor_cloud, "_local_installs", lambda: ["left-behind"])


CLOUD_SITES: tuple[CloudSite, ...] = (
    CloudSite("spec-cloud-required-key-missing", "spec", table={"ledger": None}),
    CloudSite("spec-cloud-no-cloud-table", "spec", before=lambda w, monkeypatch: w.write_spec()),
    CloudSite("spec-cloud-value-invalid", "spec", table={"nodes": 0}),
    CloudSite("spec-cloud-episode-timeout-zero", "spec", table={"episode_timeout": 0}),
    CloudSite("spec-cloud-max-rollouts-zero", "spec", table={"max_rollouts": 0}),
    CloudSite("spec-cloud-machine-type-without-a-price", "spec", table={"machine_type": "m7i.3xlarge"}),
    CloudSite("spec-cloud-region-without-a-price", "spec", table={"region": "ap-south-2"}),
    CloudSite("spec-cloud-own-price-for-an-unknown-machine", "spec",
              table={"machine_type": "z9.huge", "usd_per_node_hour": 1.0, "price_asof": "2026-11-06"}),
    CloudSite("spec-cloud-provider-not-supported", "spec", table={"provider": "gcp"}),
    CloudSite("spec-cloud-image-names-no-python", "spec", table={"image": "ubuntu:24.04"}),
    CloudSite("spec-cloud-image-runs-another-python", "spec", table={"image": "python:3.9"}),
    CloudSite("spec-cloud-over-max-vcpus", "spec", table={"nodes": 6, "max_vcpus": 32}),
    CloudSite("option-app-name-on-a-cloud-account", "option", argv=("--app-name", "mine"), early=True),
    CloudSite("target-cloud-job-does-not-run-there", "target", target="bu_targets.hostonly:rollout",
              before=lambda w, monkeypatch: monkeypatch.setenv("BU_HOST_ONLY", "1")),
    CloudSite("setup-cloud-extra-missing-where-it-runs", "setup",
              before=lambda w, monkeypatch: (setattr(w, "mode", "absent"), w.patch_seams())[1]),
    CloudSite("setup-cloud-extra-hidden-here", "setup", before=hide_the_extra, early=True),
    CloudSite("setup-cloud-software-at-another-version", "setup", before=lambda w, monkeypatch: w.script_job(version="1.9.0")),
    CloudSite("setup-cloud-extra-incomplete", "setup", before=lambda w, monkeypatch: w.sdk(credentials="crt")),
    CloudSite("setup-aws-cli-not-installed", "setup", before=lambda w, monkeypatch: w.remove_cli("aws")),
    CloudSite("setup-aws-not-signed-in", "setup", before=lambda w, monkeypatch: w.aws_state(signed_in=False)),
    CloudSite("setup-aws-quota-too-small", "setup", table={"nodes": 6}, before=lambda w, monkeypatch: w.aws_state(quota=40)),
    CloudSite("setup-cloud-package-not-found", "setup", table={"packages": ["bu_targets", "no_such_package_here.inner"]}),
    CloudSite("setup-cloud-package-not-a-folder", "setup", table={"packages": ["bu_targets", "json.decoder"]}),
    CloudSite("setup-cloud-bundle-lacks-an-import", "setup", target="bu_targets.uses_helper:rollout"),
    CloudSite("setup-cloud-installs-a-worker-would-lack", "setup", before=_installs_left_behind),
    CloudSite("setup-cloud-on-windows", "setup", before=lambda w, monkeypatch: simulate_windows(monkeypatch), early=True),
    CloudSite("cost-cloud-over-the-cap", "cost", table={"max_cost": 0.000001, "stop_cost": 0.000001, "est_seconds_per_episode": 3600.0}),
    CloudSite("cost-cloud-over-the-cap-with-priced-calls", "cost", table={"max_cost": 1.0, "stop_cost": 1.0}, argv=("COST",)),
    CloudSite("cost-cloud-ledger-line-not-json", "cost", before=_ledger("{ torn")),
    CloudSite("cost-cloud-ledger-line-not-an-object", "cost", before=_ledger("[1]")),
)
CLOUD_BY_NAME = {site.name: site for site in CLOUD_SITES}
assert len(CLOUD_BY_NAME) == len(CLOUD_SITES) and not set(CLOUD_BY_NAME) & set(BY_NAME)


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    shared = Pool(2)
    yield shared
    shared.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


def cloud_dry_run(site: CloudSite, w: CloudWorld, monkeypatch: pytest.MonkeyPatch, *more: str, json_: bool = True) -> Any:
    extra = "\n[cost]\nusd_per_rollout = 1\n" if "COST" in site.argv else ""
    w.write_spec(table=cloud_table(**(site.table or {})), extra=extra)
    if site.before is not None:
        site.before(w, monkeypatch)
    argv = [word for word in site.argv if word != "COST"]
    return w.sweep("--dry-run", *(["--json"] if json_ else []), *argv, *more, target=site.target, yes=False)


def cases(sites: Any, keep: Callable[[Any], bool] = lambda site: True) -> list[Any]:
    return [pytest.param(site, id=site.name) for site in sites if keep(site)]


def skip_without_its_extra(site: Site) -> None:
    """Skip, with the reason, a case whose word is reached only with an extra that is not installed.
    Never in CI, which installs every extra: there a missing one fails the case."""
    if site.needs and not os.environ.get("CI") and importlib.util.find_spec(site.needs) is None:
        pytest.skip(f'needs {site.needs}, which pip install -e ".[all,dev]" installs')


# ---------- one refusal of each word ----------

ONE_OF_EACH = ("store-descriptor-not-json", "spec-unknown-key", "option-modal-only-on-this-machine", "run-unknown",
               "target-import-raises", "setup-modal-not-signed-in", "cost-over-the-cap")
assert [BY_NAME[name].word for name in ONE_OF_EACH] == [word for word in WORDS if word != "underpowered"]


@pytest.mark.parametrize("site", [pytest.param(BY_NAME[name], id=BY_NAME[name].word) for name in ONE_OF_EACH])
def test_sr32_a_refused_dry_run_prints_one_document_with_its_reason(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exit 1, and stdout is one document: ``refused``, the word, and stderr's own lines."""
    r = dry_run(site, scene, monkeypatch)
    read = refused_document(r, site.word)
    assert isinstance(read["sentence"], str) and read["sentence"], read
    assert isinstance(read["next"], list) and all(isinstance(line, str) for line in read["next"]), read
    assert read["reason"] in WORDS, read


# ---------- every refusal a dry run can reach ----------


@pytest.mark.parametrize("site", cases(SITES, lambda site: site.dry))
def test_sr33_each_refusal_on_this_machine_prints_its_word(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    skip_without_its_extra(site)
    r = dry_run(site, scene, monkeypatch)
    refused_document(r, site.word)


@pytest.mark.parametrize("site", cases(CLOUD_SITES))
def test_sr33_each_refusal_of_a_cloud_sweep_prints_its_word(site: CloudSite, w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    r = cloud_dry_run(site, w, monkeypatch)
    refused_document(r, site.word)


# ---------- what a refused document never carries ----------


@pytest.mark.parametrize("site", cases(SITES, lambda site: site.dry))
def test_sr34_a_refused_document_names_no_run_and_carries_the_gates_keys_only_for_the_gate(
    site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No ``run_id``, no ``run_name``, no key of a run; the gate's ten keys are keys at all only
    when ``reason`` is ``underpowered``; the plan's keys only where the plan was made."""
    r = dry_run(site, scene, monkeypatch)
    assert r.code == 1, r
    read = document(r)
    assert read["verdict"] == "refused", read
    assert never_carried(read, plan=site.plan) == [], sorted(read)
    if site.word == "underpowered":
        assert [key for key in GATE_KEYS if key not in read] == [], sorted(read)


@pytest.mark.parametrize("site", cases(CLOUD_SITES))
def test_sr34_a_refused_cloud_document_carries_no_key_of_a_run_a_plan_or_the_gate(
    site: CloudSite, w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = cloud_dry_run(site, w, monkeypatch)
    assert r.code == 1, r
    read = document(r)
    assert read["verdict"] == "refused", read
    assert never_carried(read, plan=False) == [], sorted(read)


# ---------- a refusal for cost ----------


def _as_the_plan_carries_them(refused: dict[str, Any], planned: dict[str, Any], cap: float) -> None:
    """``plan`` and ``cost`` as the plan's document of the same sweep under a larger cap carries
    them: the same keys, and the same values wherever the cap is not what the value says."""
    assert planned["verdict"] == "plan", planned
    assert set(refused["plan"]) == set(planned["plan"]) == IN_PLAN, (refused["plan"], planned["plan"])
    for key in ("rollouts", "cells", "replicates", "backend", "target"):
        assert refused["plan"][key] == planned["plan"][key], key
    assert isinstance(refused["plan"]["cost"], str) and isinstance(refused["plan"]["lines"], list), refused["plan"]
    assert set(refused["cost"]) == set(planned["cost"]) == IN_COST, (refused["cost"], planned["cost"])
    for key in sorted(IN_COST - {"cap_usd"}):
        assert refused["cost"][key] == planned["cost"][key], key
    assert refused["cost"]["cap_usd"] == cap, refused["cost"]
    for key in ("run_salt", "target_file", "design_mde", "design_paired"):
        assert (key in refused) == (key in planned), key
        if key in planned:
            assert refused[key] == planned[key], key


def test_sr35_a_cost_refusal_on_this_machine_carries_the_plan_and_the_cost(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    site = BY_NAME["cost-over-the-cap"]
    r = dry_run(site, scene, monkeypatch, "--salt", SALT)
    read = refused_document(r, "cost")
    larger = scene.run("--store", "runs", "sweep", "case.toml", "--max-mde", "1", "--max-cost", "1000", "--dry-run", "--json",
                       "--salt", SALT)
    assert larger.code == 0, larger
    _as_the_plan_carries_them(read, document(larger), 1.0)
    assert read["plan"]["backend"] == "local" and read["cost"]["compute_usd"] == 0, read


@pytest.mark.parametrize("name", ["cost-modal-over-the-cap", "cost-modal-over-the-cap-with-priced-calls"])
def test_sr35_a_cost_refusal_on_modal_carries_the_plan_and_the_cost(name: str, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    site = BY_NAME[name]
    r = dry_run(site, scene, monkeypatch, "--salt", SALT)
    read = refused_document(r, "cost")
    words = [word if word not in ("0.01", "1") or site.words()[at - 1] != "--max-cost" else "100000"
             for at, word in enumerate(site.words())]
    larger = scene.run(*words, "--dry-run", "--json", "--salt", SALT)
    assert larger.code == 0, larger
    _as_the_plan_carries_them(read, document(larger), float(site.words()[site.words().index("--max-cost") + 1]))
    assert read["plan"]["backend"] == "modal" and read["cost"]["compute_usd"] is not None, read


def test_sr35_a_modal_cap_with_no_estimate_carries_the_plan_and_a_null_compute_cost(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cap, and nothing to estimate from: the plan's keys are there and ``cost.compute_usd``
    is null. No larger cap admits this sweep, so the plan beside it is the one with no cap."""
    site = BY_NAME["cost-modal-cap-with-no-estimate"]
    r = dry_run(site, scene, monkeypatch, "--salt", SALT)
    read = refused_document(r, "cost")
    assert set(read["plan"]) == IN_PLAN and set(read["cost"]) == IN_COST, read
    assert read["plan"]["backend"] == "modal", read["plan"]
    assert read["cost"]["compute_usd"] is None and read["cost"]["cap_usd"] == 5, read["cost"]
    uncapped = scene.run("--store", "runs", "sweep", "case.toml", "--max-mde", "1", "--dry-run", "--json", "--salt", SALT)
    assert uncapped.code == 0, uncapped
    planned = document(uncapped)
    for key in ("rollouts", "cells", "replicates", "backend", "target"):
        assert read["plan"][key] == planned["plan"][key], key
    for key in ("run_salt", "target_file", "design_mde", "design_paired"):
        assert (key in read) == (key in planned), key


@pytest.mark.parametrize("site", cases(CLOUD_SITES, lambda site: site.word == "cost"))
def test_sr35_a_cost_refusal_on_a_cloud_account_carries_none_of_the_plans_keys(
    site: CloudSite, w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = cloud_dry_run(site, w, monkeypatch)
    read = refused_document(r, "cost")
    assert [key for key in PLAN_KEYS if key in read] == [], sorted(read)


# ---------- the power gate's document ----------


@pytest.mark.parametrize("name", ["underpowered-no-condition-flaggable", "underpowered-design"])
def test_sr36_the_gates_document_is_the_same_from_a_sweep_a_dry_run_and_a_trial(name: str, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate's refusal prints its document in all three modes, key for key the same: the
    envelope, ``reason``, the ten keys of its reading and the plan's keys, and nothing else."""
    site = BY_NAME[name]
    arrange(site, scene, monkeypatch)
    read = {}
    for mode in ("--yes", "--dry-run", "--try"):
        r = scene.run(*site.words(), mode, "--json", "--salt", SALT)
        assert r.code == 1, (mode, r)
        read[mode] = document(r)
        assert read[mode]["sentence"] == error_line(r) and read[mode]["next"] == next_lines(r), (mode, r)
    first = read["--dry-run"]
    assert (first["verdict"], first["reason"]) == ("refused", "underpowered"), first
    always = {*ENVELOPE, "reason", *GATE_KEYS, "plan", "cost", "run_salt", "target_file", "design_mde"}
    assert always <= set(first) <= always | {"design_paired"}, sorted(first)
    assert set(first["plan"]) == IN_PLAN and set(first["cost"]) == IN_COST, first
    for mode in ("--yes", "--try"):
        assert list(read[mode]) == list(first), (mode, list(read[mode]), list(first))
        for key in ("reason", *GATE_KEYS):
            assert read[mode][key] == first[key], (mode, key)
    assert not any((p / "manifest.json").is_file() and p.name not in {scene.run_id(n) for n in ("whole", "part", "torn")}
                   for p in scene.store.iterdir())


# ---------- outside a dry run ----------


@pytest.mark.parametrize("site", cases(SITES, lambda site: site.word != "underpowered" and site.started))
def test_sr37_the_same_refusal_of_a_sweep_that_is_not_a_dry_run_leaves_stdout_empty(
    site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    arrange(site, scene, monkeypatch)
    words = [scene.run_id("torn") if word == "TORN" else word for word in site.words()]
    r = scene.run(*words, "--yes", "--json")
    assert (r.code, r.out) == (1, ""), r
    error_line(r)


@pytest.mark.parametrize("site", cases(SITES, lambda site: site.word != "underpowered" and site.tried))
def test_sr37_the_same_refusal_of_a_trial_leaves_stdout_empty(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    arrange(site, scene, monkeypatch)
    r = scene.run(*site.words(), "--try", "--json")
    assert (r.code, r.out) == (1, ""), r
    error_line(r)


@pytest.mark.parametrize("site", cases(SITES, lambda site: not site.dry))
def test_what_a_trial_alone_is_refused_for_is_said_on_the_dry_runs_plan(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sweep goes on without the "agent" extra and says that it records no spans, so its dry
    run prints the plan with the same line and the install, and leaves the store as it was."""
    arrange(site, scene, monkeypatch)
    before = scene.files()
    r = scene.run(*site.words(), "--dry-run", "--json")
    assert r.code == 0, r
    document = json.loads(r.out)
    (line,) = [line for line in document["plan"]["lines"] if line.startswith("capture  ")]
    assert document["verdict"] == "plan" and 'pip install "poisson-prove[agent]"' in line, document
    assert scene.files() == before
    swept = scene.run(*site.words(), "--yes")
    assert swept.code == 0 and f"  {line}" in swept.out.splitlines(), swept


@pytest.mark.parametrize("site", cases(CLOUD_SITES, lambda site: site.name in (
    "spec-cloud-required-key-missing", "setup-aws-not-signed-in", "cost-cloud-over-the-cap", "setup-cloud-bundle-lacks-an-import")))
def test_sr37_the_same_refusal_of_a_cloud_sweep_that_is_not_a_dry_run_leaves_stdout_empty(
    site: CloudSite, w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w.write_spec(table=cloud_table(**(site.table or {})))
    if site.before is not None:
        site.before(w, monkeypatch)
    r = w.sweep("--json", target=site.target)
    assert (r.code, r.out) == (1, ""), r
    assert not w.ledger() and not w.routes(), (w.ledger(), w.routes())


IMPORT_RAISES = ("target-import-raises-a-key-error", "target-import-is-not-python",
                 "target-import-raises-outside-exception")


@pytest.mark.parametrize("site", [pytest.param(BY_NAME[name], id=name) for name in IMPORT_RAISES])
def test_sr64_a_sweep_whose_targets_import_raises_is_refused_in_the_dry_runs_words(
    site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever the import raises: exit 1, the sentence the dry run gives, nothing stored, and the
    traceback in the errors log."""
    arrange(site, scene, monkeypatch)
    before = scene.files()
    checked = scene.run(*site.words(), "--dry-run", "--json")
    refused_document(checked, "target")
    for mode in ((), ("--json",)):
        r = scene.run(*site.words(), "--yes", *mode)
        assert (r.code, r.out) == (1, ""), r
        assert error_line(r) == error_line(checked) and next_lines(r) == next_lines(checked), (r.err, checked.err)
    assert scene.files() == before
    assert "Traceback" in (scene.home / ".cache" / "poisson-prove" / "errors.log").read_text(encoding="utf-8")


def test_sr64_a_target_that_exits_at_import_is_refused_by_the_dry_run_and_fails_the_sweep(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``sys.exit`` at module level: the dry run refuses it, exit 1; the sweep fails, exit 3, with
    ``stopped_by`` ``error`` and no run."""
    scene.write("case.toml", OWN)
    scene.write("agent.py", "import sys\nsys.exit(0)\n")
    before = scene.files()
    words = ("--store", "runs", "sweep", "case.toml", "--max-mde", "1")
    refused_document(scene.run(*words, "--dry-run", "--json"), "target")
    r = scene.run(*words, "--yes", "--json")
    assert r.code == 3, r
    read = document(r)
    assert (read["verdict"], read["stopped_by"]) == ("failed", "error") and "run_id" not in read, read
    assert scene.files() == before


#: What a Modal target's package runs when it is imported, each one way that import raises.
PACKAGE_RAISES = {
    "a-key-error": "import os\nos.environ['PROVE_TEST_NOT_SET']\n",
    "not-python": "def broken(\n",
    "a-runtime-error": "raise RuntimeError('at import')\n",
    "outside-exception": "class Odd(BaseException):\n    pass\nraise Odd('at import')\n",
    "a-value-error": "int('x')\n",
    "a-json-decode-error": "import json\njson.loads('')\n",
}


def modal_package(scene: Scene, monkeypatch: pytest.MonkeyPatch, name: str, init: str) -> tuple[str, ...]:
    """A Modal sweep of ``<name>.agent:rollout``, the package ``<name>`` beside the sweep file
    running ``init`` when it is imported; Modal's stand-in signed in. The command's words."""
    scene.write("case.toml", modal_file())
    (scene.root / name).mkdir()
    scene.write(f"{name}/__init__.py", init)
    scene.write(f"{name}/agent.py", ROLLOUT)
    install_modal(monkeypatch, "ak-stand-in-token-id")
    return ("--store", "runs", "sweep", "case.toml", "--target", f"{name}.agent:rollout", "--max-mde", "1")


def refused_alike(scene: Scene, words: tuple[str, ...]) -> dict[str, Any]:
    """The dry run refuses with reason ``target``; the sweep, with ``--json`` and without, exits 1
    with stdout empty and the dry run's lines; nothing stored. The dry run's document."""
    before = scene.files()
    checked = scene.run(*words, "--dry-run", "--json")
    read = refused_document(checked, "target")
    for mode in ((), ("--json",)):
        r = scene.run(*words, "--yes", *mode)
        assert (r.code, r.out) == (1, ""), r
        assert error_line(r) == error_line(checked) and next_lines(r) == next_lines(checked), (r.err, checked.err)
    assert scene.files() == before
    return read


@pytest.mark.parametrize("how", list(PACKAGE_RAISES))
def test_sr64_on_modal_a_targets_package_that_raises_is_refused_in_the_dry_runs_words(
    how: str, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding a Modal target here imports its package: whatever that raises, a ``ValueError``
    among them, the dry run and the sweep refuse it, exit 1, reason ``target``, in the words a
    local target's import gets, with nothing stored and the traceback in the errors log. The
    package is imported in the check's process, never in the sweep's own."""
    name = f"modal_pkg_{how.replace('-', '_')}"
    read = refused_alike(scene, modal_package(scene, monkeypatch, name, PACKAGE_RAISES[how]))
    assert read["sentence"].startswith(f'the target "{name}.agent:rollout" could not be imported ('), read
    assert "Traceback" in (scene.home / ".cache" / "poisson-prove" / "errors.log").read_text(encoding="utf-8")
    assert name not in sys.modules


#: A package that ends the process at import, each way, and the same module as a local target.
PACKAGE_ENDS = {"sys-exit": "import sys\nsys.exit(0)\n", "os-exit": "import os\nos._exit(3)\n"}


@pytest.mark.parametrize("how", list(PACKAGE_ENDS))
def test_sr64_on_modal_a_targets_package_that_ends_the_process_is_refused_as_a_local_check_refuses_it(
    how: str, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``sys.exit`` or ``os._exit`` in a Modal target's package: the dry run and the sweep refuse
    it, exit 1, reason ``target``, in the words the dry run gives a local target that does the
    same; the sweep's own process goes on."""
    name = f"modal_pkg_ends_{how.replace('-', '_')}"
    read = refused_alike(scene, modal_package(scene, monkeypatch, name, PACKAGE_ENDS[how]))
    scene.write("local.toml", OWN)
    scene.write("agent.py", PACKAGE_ENDS[how])
    local = refused_document(
        scene.run("--store", "runs", "sweep", "local.toml", "--max-mde", "1", "--dry-run", "--json"), "target"
    )
    assert read["sentence"] == local["sentence"].replace('"agent:rollout"', f'"{name}.agent:rollout"'), (read, local)
    assert name not in sys.modules


@pytest.mark.parametrize("json_", [False, True])
def test_sr64_on_modal_what_a_targets_package_prints_is_not_shown(
    json_: bool, scene: Scene, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A ``print`` in a Modal target's package is not shown by the dry run, with ``--json`` or
    without: the package is imported in the check's process, whose output goes nowhere."""
    words = modal_package(scene, monkeypatch, "modal_pkg_prints", "print('from the package')\n")
    r = scene.run(*words, "--dry-run", *(("--json",) if json_ else ()))
    assert r.code == 0, r
    seen = capfd.readouterr()
    assert "from the package" not in r.out + r.err + seen.out + seen.err, (r, seen)
    assert "modal_pkg_prints" not in sys.modules


def test_sr64_on_modal_a_targets_package_that_takes_too_long_is_refused_at_the_limit(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Modal target's package whose import runs past the check's limit is refused at the limit,
    as a local target's is."""
    from poisson_prove.core import _ops

    monkeypatch.setattr(_ops, "IMPORT_LIMIT_S", 1)
    words = modal_package(scene, monkeypatch, "modal_pkg_slow", "import time\ntime.sleep(8)\n")
    started = time.monotonic()
    read = refused_document(scene.run(*words, "--dry-run", "--json"), "target")
    assert time.monotonic() - started < 6, read
    assert read["sentence"] == "importing the target took over 1 s", read


def test_sr64_on_modal_a_targets_package_that_connects_is_refused(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Modal target's package that looks up a host other than this machine is refused, as a
    local target's import is: the check blocks it before it reaches the network."""
    init = "import socket\nsocket.getaddrinfo('203.0.113.7', 443)\n"
    read = refused_alike(scene, modal_package(scene, monkeypatch, "modal_pkg_connects", init))
    assert read["sentence"].startswith("importing the target tried to connect to 203.0.113.7:443"), read


def test_sr64_on_modal_a_package_not_found_here_is_left_to_the_container(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An ``ImportError`` in a Modal target's package is the package not being found here, which
    the container's image may still hold: the dry run plans it, exit 0."""
    words = modal_package(scene, monkeypatch, "modal_pkg_needs", "import prove_test_not_installed_here\n")
    r = scene.run(*words, "--dry-run", "--json")
    assert r.code == 0, r
    assert document(r)["verdict"] == "plan", r.out


def test_sr64_on_modal_a_top_level_target_is_not_imported_here(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Modal target that is a top-level module is imported only in the container: one that
    raises at import is planned here, exit 0, as before."""
    scene.write("case.toml", modal_file())
    scene.write("modal_top_raises.py", "raise RuntimeError('at import')\n" + ROLLOUT)
    install_modal(monkeypatch, "ak-stand-in-token-id")
    r = scene.run("--store", "runs", "sweep", "case.toml", "--target", "modal_top_raises:rollout", "--max-mde", "1",
                  "--dry-run", "--json")
    assert r.code == 0, r
    assert document(r)["verdict"] == "plan", r.out
    assert "modal_top_raises" not in sys.modules


# ---------- a wrong command line ----------

NO_TARGET = sweep_file(head=without("target ="))
WRONG_COMMAND_LINES: tuple[tuple[str, tuple[str, ...], str | None], ...] = (
    ("a-value-the-parser-refuses", ("--store", "runs", "sweep", "case.toml", "--replicates", "many"), None),
    ("an-unknown-option", ("--store", "runs", "sweep", "case.toml", "--no-such-option"), None),
    ("an-unknown-backend", ("--store", "runs", "sweep", "case.toml", "--backend", "elsewhere"), None),
    ("salt-pair-with-and-resume-together", ("--store", "runs", "sweep", "case.toml", "--salt", SALT, "--pair-with", "whole",
                                            "--resume", "part"), None),
    ("an-unknown-option-before-the-verb", ("--no-such-option", "sweep", "case.toml"), None),
    ("the-retired-backend-name", ("--store", "runs", "sweep", "case.toml", "--backend", "burla"), None),
    ("try-with-dry-run", ("--store", "runs", "sweep", "case.toml", "--try"), None),
    ("config-without-try", ("--store", "runs", "sweep", "case.toml", "--config", '{"task_id": "search"}'), None),
    ("seed-without-try", ("--store", "runs", "sweep", "case.toml", "--seed", "1"), None),
    ("no-target", ("--store", "runs", "sweep", "case.toml"), NO_TARGET),
    ("replicates-zero", ("--store", "runs", "sweep", "case.toml", "--replicates", "0"), None),
    ("max-cost-below-zero", ("--store", "runs", "sweep", "case.toml", "--max-cost", "-1"), PRICED),
)


@pytest.mark.parametrize(("argv", "file"), [pytest.param(argv, file, id=name) for name, argv, file in WRONG_COMMAND_LINES])
def test_sr38_a_wrong_command_line_exits_2_and_leaves_stdout_empty(argv: tuple[str, ...], file: str | None, scene: Scene) -> None:
    scene.write("case.toml", sweep_file() if file is None else file)
    before = scene.files()
    r = scene.run(*argv, "--dry-run", "--json", "--max-mde", "1")
    assert (r.code, r.out) == (2, ""), r
    error_line(r)
    assert scene.files() == before


# ---------- stderr ----------


@pytest.mark.parametrize("site", cases(SITES, lambda site: site.dry and not site.added))
def test_sr39_stderr_says_the_same_with_json_and_without_and_stdout_holds_no_document_without(
    site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without ``--json`` a refusal is exit 1, one ``error:`` line and its ``next:`` lines on
    stderr, and no document on stdout; ``--json`` changes neither the ``error:`` line nor how many
    ``next:`` lines follow it (a ``next:`` command repeats the options typed, ``--json`` among
    them, so the lines themselves are not compared)."""
    arrange(site, scene, monkeypatch)
    words = [scene.run_id("torn") if word == "TORN" else word for word in site.words()]
    plain = scene.run(*words, "--dry-run")
    assert plain.code == 1, plain
    assert SCHEMA not in plain.out and not plain.out.lstrip().startswith("{"), plain.out
    under_json = scene.run(*words, "--dry-run", "--json")
    assert under_json.code == 1, under_json
    assert error_line(under_json) == error_line(plain), (under_json.err, plain.err)
    assert len(next_lines(under_json)) == len(next_lines(plain)), (under_json.err, plain.err)


@pytest.mark.parametrize("site", cases(CLOUD_SITES))
def test_sr39_stderr_of_a_refused_cloud_dry_run_says_the_same_with_json_and_without(
    site: CloudSite, w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = cloud_dry_run(site, w, monkeypatch, json_=False)
    assert plain.code == 1, plain
    assert SCHEMA not in plain.out and not plain.out.lstrip().startswith("{"), plain.out
    under_json = w.sweep("--dry-run", "--json", *[word for word in site.argv if word != "COST"], target=site.target, yes=False)
    assert under_json.code == 1, under_json
    assert error_line(under_json) == error_line(plain), (under_json.err, plain.err)
    assert len(next_lines(under_json)) == len(next_lines(plain)), (under_json.err, plain.err)


# ---------- nothing is written ----------


@pytest.mark.parametrize("site", cases(SITES, lambda site: site.dry and not site.added))
def test_sr40_a_refused_dry_run_leaves_the_stores_files_as_they_were(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    arrange(site, scene, monkeypatch)
    before = scene.files()
    listed = sorted(str(p.relative_to(scene.root)) for p in scene.root.rglob("*") if "__pycache__" not in p.parts)
    words = [scene.run_id("torn") if word == "TORN" else word for word in site.words()]
    r = scene.run(*words, "--dry-run", "--json")
    assert r.code == 1, r
    assert scene.files() == before
    assert sorted(str(p.relative_to(scene.root)) for p in scene.root.rglob("*") if "__pycache__" not in p.parts) == listed


@pytest.mark.parametrize("site", cases(CLOUD_SITES, lambda site: site.word in ("cost", "target")))
def test_sr40_a_refused_cloud_dry_run_stores_no_run_and_writes_no_ledger_line(
    site: CloudSite, w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = cloud_dry_run(site, w, monkeypatch)
    assert r.code == 1, r
    ledger = w.root / "ledger.jsonl"
    assert not w.store.exists() or not any(p.is_dir() and not p.name.startswith(".") for p in w.store.iterdir())
    assert not ledger.exists() or ledger.read_text(encoding="utf-8") in ("{ torn\n", "[1]\n"), ledger.read_text(encoding="utf-8")
    assert not w.records() and not w.routes(), (w.records(), w.routes())


# ---------- a wrong [modal] value or batch option ----------

PLANNED_LATE = (
    "spec-modal-value-of-the-wrong-type", "spec-modal-concurrency-zero",
    "option-batch-size-zero", "option-max-rollouts-zero", "option-episode-timeout-zero",
)


@pytest.mark.parametrize("site", [pytest.param(BY_NAME[name], id=name) for name in PLANNED_LATE])
def test_sr61_a_wrong_modal_value_or_batch_option_is_refused_by_the_dry_run(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    arrange(site, scene, monkeypatch)
    before = scene.files()
    r = scene.run(*site.words(), "--dry-run", "--json")
    read = refused_document(r, site.word)
    assert never_carried(read, plan=False) == [], sorted(read)
    assert scene.files() == before


@pytest.mark.parametrize("site", [pytest.param(BY_NAME[name], id=name) for name in PLANNED_LATE])
def test_sr61_the_same_sweep_is_refused_before_its_question(site: Site, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without ``--dry-run`` the sweep is refused, exit 1, before it asks whether to start: with
    no ``--yes`` and nobody to ask, the refusal is the one ``--yes`` gets, not the question's, and
    no run is stored either way."""
    arrange(site, scene, monkeypatch)
    before = scene.files()
    asked = scene.run(*site.words(), "--json")
    assert (asked.code, asked.out) == (1, ""), asked
    answered = scene.run(*site.words(), "--yes", "--json")
    assert (answered.code, answered.out) == (1, ""), answered
    assert error_line(asked) == error_line(answered), (asked.err, answered.err)
    assert scene.files() == before
