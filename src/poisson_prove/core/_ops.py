"""The core's operations: everything a verb computes, reads and writes, with nothing printed,
asked, exited or opened. A face parses its input, calls these, and renders what comes back."""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import importlib
import importlib.util
import json
import math
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import traceback
import warnings
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from poisson_prove import (
    _answers,
    _cost,
    _facts,
    _fresh,
    _ladder,
    _look,
    _passed,
    _reason,
    _session,
    _signature,
    _stop,
    _trial,
    _where_checks,
    stats,
)
from poisson_prove import chaos as _chaos
from poisson_prove import executor_modal as _modal
from poisson_prove._compat import (
    RETIRED_STORE_VARIABLE,
    old_writer_line,
    retired_default_store,
    retired_default_store_refusal,
    retired_store_variable_note,
    version_as_recorded,
)
from poisson_prove._names import Index, Named, NamesError, note_unfit, reserved, started, unfit
from poisson_prove._names import index as names_index
from poisson_prove._resolve import resolve as _resolve_import
from poisson_prove._resolve import split_import_path
from poisson_prove.capture import _ENTRY_POINT_GROUP as INSTRUMENTOR_GROUP
from poisson_prove.chaos import fault_names
from poisson_prove.core import _artifacts
from poisson_prove.core._results import (
    CheckResult,
    Comparison,
    EpisodePage,
    Event,
    Failure,
    Fold,
    InspectResult,
    Interrupted,
    LazyPayload,
    PairedResult,
    Plan,
    Refusal,
    Result,
    RunDetail,
    RunInfo,
    RunList,
    RunResult,
    Spec,
    Stopped,
    Trial,
    WrittenFiles,
)
from poisson_prove.diff import (
    KINDS,
    DiffError,
    EventInferenceError,
    MixedCases,
    MultiDiffResult,
    UnknownEvent,
    _resolve_kinds,
    baseline_figure,
    declared_events,
    infer_events,
    multi_diff,
    one_salt,
    outcomes_left_out,
)
from poisson_prove.executor import (
    DEFAULT_MAX_MDE,
    ExecutorError,
    PairMismatch,
    RunSummary,
    UnderpoweredDesign,
    _plan_design,
    _plan_paired,
    _recorded_design,
    _recorded_replicates,
    _resume_replicates,
    check_local_options,
    check_power,
    derive_seed,
    held_replicates,
    other_seeds,
    preflight,
    run_local,
)
from poisson_prove.executor import plan as _executor_plan
from poisson_prove.executor_cloud import (
    CloudCostGuard,
    CloudOptions,
    _Ledger,
    agent_part,
    estimate_cloud_cost,
    plan_object,
    preflight_checks,
    rehearsal_of,
    rehearse_cloud,
    run_cloud,
)
from poisson_prove.paired import Declaration, PairedError, _artifact_text, _bundle, _cost_block
from poisson_prove.paired import cost as paired_cost
from poisson_prove.report import ReportError, _observation_cap, _provenance_lines
from poisson_prove.sampler import SamplerError, SweepSpec
from poisson_prove.steps import declaration_check
from poisson_prove.store import RunManifest, Store, StoreError, config_hash
from poisson_prove.survival import SurvivalError, cell_table, competing_set
from poisson_prove.trace import Trace, TraceValidationError
from poisson_prove.tree import (
    DEFAULT_DEPTH,
    DEFAULT_MAX_GROUP_MDE,
    DEFAULT_PERMUTATIONS,
    DEFAULT_SEED,
    TreeResult,
    tree,
)
from poisson_prove.viewer import ViewerError

if TYPE_CHECKING:
    import pandas as pd

COMMAND = "poisson-prove"
ENV_STORE = "POISSON_PROVE_STORE"
DEFAULT_STORE = "./prove-runs"
DEFAULT_SPEC = "prove.toml"
#: The most specs of a folder a refusal names, each with its command.
SPECS_NAMED = 3
DEFAULT_Q = stats.DEFAULT_Q
DEFAULT_BATCH_SIZE = 64
METHODS: tuple[str, ...] = ("fisher_bh", "mcnemar_bh", "logrank_bh")
MOCK_ROLLOUT = "poisson_prove.examples.mock_agent:rollout"
#: Why a plan needs no earlier run to size itself, said in the paired line of a first sweep's plan.
NO_PILOT = (
    "planned for the worst base rate and with no credit for pairing, so it needs no pilot run"
)
MOCK_PATCHED = "poisson_prove.examples.mock_agent:rollout_patched"
SWEEP_NEXT = "sweep SPEC.toml --target pkg.module:rollout"
#: The page a refusal sends its reader to. ``pip`` installs no docs, so it is the site's.
YOUR_AGENT_PAGE = f"{_look.DOCS}/your-own-agent/"
#: How a rollout's steps come to be stored, for a run whose episodes hold none.
RECORD_STEPS = (
    "to see what the agent did, record each step with poisson_prove.step, or with a [capture] "
    f"table for an agent on OpenTelemetry, and sweep again: {_look.DOCS}/concepts/traces/"
)
FAULT_PAGE = f"{_look.DOCS}/fault-injection/"
LATEST_PARTIAL = "\0latest-partial"
EXTRA_HINTS = {
    "modal": 'pip install "poisson-prove[modal]"',
    "cloud": 'pip install "poisson-prove[cloud]"',
    "agent": 'pip install "poisson-prove[agent]"',
}
NEVER_INFERS = {
    "check": "a gate whose meaning changes when a new outcome appears is not a gate",
    "serve": (
        "a picture whose meaning changes when a new outcome appears is worse than a table "
        "with the same defect"
    ),
}
THRESHOLD_SOURCES = {
    "recorded": "recorded at sweep time by the runs",
    "smaller": "the smaller of the two the runs recorded at sweep time",
    "default": "the default; neither run recorded one",
}
MODAL_ONLY_FLAGS = ("concurrency", "infra_retries", "max_cost", "est_seconds", "app_name")
CLOUD_REFUSED_FLAGS = ("concurrency", "app_name")
_REFUSABLE = (
    SamplerError,
    ExecutorError,
    DiffError,
    ReportError,
    StoreError,
    SurvivalError,
    ViewerError,
    PairedError,
)
_PACKAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------- the boundary: notes, refusals ----------


def _final(message: str) -> str:
    return _look.reprint(_look.one_line(_look.plain_words(message)))


def shown_backend(backend: str) -> str:
    """A backend as every face shows it: a run 0.2.1 stored on its cluster backend is ``cloud``."""
    return "cloud" if backend == "burla" else backend


def refusal(message: str, nexts: Sequence[str] = (), **kw: Any) -> Refusal:
    return Refusal(_final(message), nexts, **kw)


@contextmanager
def _collected(notes: list[str]) -> Iterator[None]:
    """Every warning Prove raises becomes a note; a library's warning is dropped."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            yield
        finally:
            for w in caught:
                module = getattr(w.category, "__module__", "") or ""
                here = os.path.abspath(w.filename).startswith(_PACKAGE) if w.filename else False
                if module.startswith("poisson_prove") or here:
                    notes.append(_final(str(w.message)))


class _Operation(Protocol):
    """An operation as a face calls it; ``__wrapped__`` is its own function, which another
    operation calls with its notes."""

    __wrapped__: Callable[..., Any]

    def __call__(self, *args: Any, **kwargs: Any) -> Any: ...


def _operation(fn: Callable[..., Any]) -> _Operation:
    """An operation: Prove's warnings become the result's notes, a library's refusal a
    ``Refusal``, and nothing is printed."""

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        notes: list[str] = []
        try:
            with _collected(notes):
                result = fn(*args, _notes=notes, **kwargs)
        except Refusal as exc:
            exc.notes = [*notes, *exc.notes]
            raise
        except NamesError as exc:
            raise refusal(str(exc), exc.nexts, notes=notes) from exc
        except _REFUSABLE as exc:
            if getattr(exc, "verbatim", False):
                raise Refusal(str(exc), getattr(exc, "nexts", ()), notes=notes) from exc
            raise refusal(str(exc), getattr(exc, "nexts", ()), notes=notes) from exc
        if isinstance(result, Result) and notes:
            result = dataclasses.replace(result, notes=(*result.notes, *notes))
        return result

    wrapped.__name__ = fn.__name__
    wrapped.__qualname__ = fn.__qualname__
    wrapped.__doc__ = fn.__doc__
    operation = cast("_Operation", wrapped)
    operation.__wrapped__ = fn
    return operation


# ---------- the store ----------


class OpenedStore(Store):
    """A store as an operation was given it: its root, how it is shown, and its notes."""

    def __init__(self, root: Path | str, shown: str | None = None) -> None:
        super().__init__(root)
        self.root = Path(root)
        self.shown = str(root) if shown is None else shown
        self.notes: list[str] = []


def _opened(store: Any) -> OpenedStore:
    if isinstance(store, OpenedStore):
        return store
    if isinstance(store, Store):
        return OpenedStore(store._root)  # noqa: SLF001
    return OpenedStore(Path(store))


def _all_errored(
    st: Store, idx: Index, runs_: Sequence[str], verb: str, typed: Sequence[str]
) -> Refusal | None:
    """The one answer when a run has rows and none of them has an outcome: every episode
    errored, so there is nothing to compare or report. Names each such run in plain words, and
    gives one ``next:`` line per run, ``inspect`` of its commonest error with ``--limit 3``, on
    the store that was typed. ``None`` when every run has an outcome to work with."""
    bad = [r for r in dict.fromkeys(runs_) if st.count(r) and st.tally(r).with_outcome == 0]
    if not bad:
        return None
    store = _look.typed_store(typed)
    named = " and ".join(f'"{idx.name_of(r)}"' for r in bad)
    runs_word = "run" if len(bad) == 1 else "runs"
    doing = "report" if verb == "report" and len(runs_) == 1 else "compare"
    nexts = []
    for r in bad:
        commonest = _commonest_error(st, r)
        if commonest is None:
            nexts.append(join([COMMAND, "runs", *store]))
            continue
        words = [COMMAND, "inspect", idx.word_for(r), *_look.option("--event", commonest)]
        nexts.append(join([*words, "--limit", "3", *store]))
    return refusal(
        f"every episode errored in {runs_word} {named}; there is nothing to {doing}", nexts
    )


def _store_source(given: bool) -> str:
    if given:
        return "it came from --store"
    if os.environ.get(ENV_STORE):
        return f"it came from ${ENV_STORE}"
    return f"it is the default, since neither --store nor ${ENV_STORE} is set"


def _first_sweep(root: Path) -> str:
    """The sweep that would put the first run into the store at ``root``: with a spec in this
    folder the plain one, which names the store only where it is not the default already, and
    else a form to fill in."""
    if Path(DEFAULT_SPEC).is_file():
        default = root == Path(os.environ.get(ENV_STORE) or DEFAULT_STORE)
        return join([COMMAND, *([] if default else _look.option("--store", str(root))), "sweep"])
    return f"{join([COMMAND, *_look.option('--store', str(root))])} {SWEEP_NEXT}"


def open_store(path: Path | str | None = None, *, verb: str | None = None) -> OpenedStore:
    """The store at ``path``; with none, ``$POISSON_PROVE_STORE`` when it is set, else
    ``./prove-runs``. With ``verb``, a store that verb cannot use is refused: a missing one, an
    empty one for a reading verb, a store the earlier name left beside a missing default."""
    given = path is not None and str(path) != ""
    env = os.environ.get(ENV_STORE)
    root = Path(path) if given else Path(env) if env else Path(DEFAULT_STORE)  # type: ignore[arg-type]
    store = OpenedStore(root)
    # The retired variable is read only to say it is no longer read.
    seen = {
        name: value
        for name, value in (
            (RETIRED_STORE_VARIABLE, os.environ.get(RETIRED_STORE_VARIABLE)),
            (ENV_STORE, env),
        )
        if value is not None
    }
    note = retired_store_variable_note(seen, ENV_STORE)
    if note is not None:
        store.notes.append(note)
    # ``init`` needs no store. A sweep's own check, made while it is planned, refuses the folder
    # with the command as it was typed.
    shut = None if verb == "init" else _not_entered(root)
    if verb != "init" and shut is None and root.is_dir():
        # A store written by a newer format than this Prove reads is refused by every verb
        # before anything is planned or written.
        try:
            _artifacts.check_store(root)
        except _artifacts.NewerFormat as exc:
            raise refusal(str(exc), [_artifacts.UPGRADE]) from exc
        except _artifacts.BadDescriptor as exc:
            raise refusal(str(exc)) from exc
    if verb is None and shut is None:
        return store
    if verb is not None and shut is None and not given and not env:
        old = retired_default_store(root)
        if old is not None:
            error, nexts = retired_default_store_refusal(root, old, COMMAND, verb)
            raise refusal(error, nexts)
    if verb in ("sweep", "init"):
        return store
    elsewhere = join([COMMAND, "--store", "PATH", *([] if verb is None else [verb])])
    unusable = _cannot_be_a_store(store)
    if unusable is not None:
        raise refusal(f"{unusable}; {_store_source(given)}", [elsewhere])
    if not root.is_dir():
        raise refusal(
            f"no store at {root}. No directory exists at that path; {_store_source(given)}.",
            [_first_sweep(root), elsewhere],
        )
    if verb not in ("runs", "ui") and not Store(root).runs():
        raise refusal(
            f"no runs in {root}. No directory under it holds a manifest.json; "
            f"{_store_source(given)}.",
            [_first_sweep(root), elsewhere],
        )
    return store


def _index(store: OpenedStore) -> Index:
    try:
        return names_index(Store(store.root), store.root, store.shown)
    except NamesError as exc:
        raise refusal(str(exc), exc.nexts) from exc


def _run_of(idx: Index, word: str, notes: list[str]) -> str:
    counting = word.strip() in ("latest", "previous") or word.strip().startswith(
        ("latest:", "previous:", "#")
    )
    if idx.unreadable and counting:
        notes.append(
            "latest, previous and the numbers leave out the runs whose manifest.json could not "
            f"be read: {', '.join(idx.unreadable)}"
        )
    try:
        found = idx.find(word)
    except NamesError as exc:
        raise refusal(str(exc), exc.nexts) from exc
    if found.status == "unreadable":
        raise refusal(
            f"the run {found.run_id} cannot be read: its manifest.json is damaged or carries no "
            "start time",
            [idx.listing()],
        )
    return found.run_id


def _pair_of(
    store: OpenedStore,
    idx: Index,
    verb: str,
    a: str | None,
    b: str | None,
    typed: Sequence[str],
    notes: list[str],
) -> tuple[str, str]:
    if a is None and b is None:
        if len(idx.complete) == 1:
            one = _one_run(Store(store.root), idx, idx.complete[0], verb, typed)
            if one is not None:
                raise one
        return _run_of(idx, "previous", notes), _run_of(idx, "latest", notes)
    if a is None or b is None:
        raise refusal(
            f"{verb} takes two runs or none, got 1", [f"{COMMAND} {verb} --help"], usage=True
        )
    return _run_of(idx, a, notes), _run_of(idx, b, notes)


def _one_run(st: Store, idx: Index, run: Named, verb: str, typed: Sequence[str]) -> Refusal | None:
    """The refusal of a comparison of the two newest complete runs in a store that holds one,
    ``run``, with the sweep that makes the second. None where that sweep would not run as printed:
    the run was imported, and so holds no seeds to share, or its spec is not in this folder."""
    errored = _all_errored(st, idx, [run.run_id], verb, typed)
    if errored is not None or run.imported:
        return errored
    nexts, then = _second_sweep(st, idx, run.run_id, typed)
    if not nexts:
        return None
    return refusal(
        f"{verb} with no run named compares the two newest complete runs, and the store holds "
        f'one, "{run.name}"' + (f"; {then}" if then is not None else ""),
        nexts,
    )


def _second_sweep(
    st: Store, idx: Index, run_id: str, typed: Sequence[str]
) -> tuple[list[str], str | None]:
    """The sweep to pair with the run ``run_id`` and what to do first, as that run's own sweep
    printed them (``_after_sweep``): its spec, and its target, size, accepted change and backend
    where the spec says something else. A run records no cap and no limit on an episode, so none is
    named here. Nothing when the spec it was swept from is not in this folder or no longer makes a
    run that can be paired with it."""
    manifest = st.manifest(run_id)
    name, target = _swept_spec_name(st, run_id), manifest.environment.get("import_path")
    if name is None or not isinstance(target, str):
        return [], None
    try:
        spec = SweepSpec.load(Path(name))
    except SamplerError:
        return [], None
    if spec.t_unit != manifest.t_unit:
        return [], None
    asked_for: dict[str, str] = {}
    replicates = held_replicates(st, manifest)
    if replicates is not None and replicates != spec.replicates:
        asked_for["--replicates"] = str(replicates)
    max_mde = _recorded_max_mde(st, run_id)
    if max_mde is not None and max_mde != DEFAULT_MAX_MDE:
        asked_for["--max-mde"] = f"{max_mde:g}"
    backend = shown_backend(manifest.backend)
    try:
        elsewhere = backend != _spec_backend(None, {"spec_typed": name})
    except Refusal:  # the spec holds a table for each of two places, and says neither
        elsewhere = True
    if elsewhere and backend in ("local", "modal", "cloud"):
        asked_for["--backend"] = backend
    options = {
        "spec_typed": None if name == DEFAULT_SPEC else name,
        "asked_for": asked_for,
        "typed_named": typed,
    }
    return _after_sweep(
        options, idx, run_id, target, typed_target=None if target == spec.target else target
    )


def join(words: Sequence[str]) -> str:
    return _look.command(*words)


def _sweep_command(spec: str | None, options: Sequence[str], *first: str) -> str:
    """A ``sweep`` to copy: ``first``, then the sweep file and its options (``_look.with_file``)."""
    return join([COMMAND, "sweep", *first, *_look.with_file(spec, options)])


def _named_argv(argv: Sequence[str], idx: Index) -> list[str]:
    return [idx.word_for(token) if idx.by_id(token) is not None else token for token in argv]


def _with_names(message: str, idx: Index) -> str:
    for run in idx.runs:
        if run.name == run.run_id or run.run_id not in message:
            continue
        shown = f'"{run.name}" ({run.run_id})'
        message = message.replace(f'"{run.run_id}"', shown).replace(f"'{run.run_id}'", shown)
        message = re.sub(rf"(?<![\w(\"-]){re.escape(run.run_id)}(?![\w-])", shown, message)
    return message


@_operation
def runs(store: Any, *, counted: bool = True, baseline: bool = False, _notes: list[str]) -> RunList:
    """Every run in the store, newest first, named, numbered, with its counts. With
    ``counted=False`` no run's rows are read: each entry has its manifest's facts and no
    ``rows``, ``no_outcome``, ``tally``, ``outcomes`` or ``cost``, for a face that needs only the
    names. With ``baseline=True`` (``runs --json --baseline``) each complete run that declares a
    failure or a success and holds a conversation with an outcome also has ``baseline``, the
    per-condition figure a paired comparison of the same size would catch; it is computed from
    the stored rows each time, so it is asked for and not given by default."""
    store = _opened(store)
    st = Store(store.root)
    idx = _index(store)
    entries: list[RunInfo] = []
    for named in idx.runs:
        m = st.manifest(named.run_id)
        shown_at = started(m.created_at)
        entries.append(
            RunInfo(
                created=m.created_at
                if shown_at is None
                else shown_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                entry={
                    "number": named.number,
                    "run_id": named.run_id,
                    "run_name": named.name,
                    "status": m.status,
                    **_stopped_by(st, named.run_id),
                    "backend": shown_backend(m.backend),
                    "target_id": m.target_id,
                    "t_unit": m.t_unit,
                    **_note_key(m),
                    **(
                        {
                            "rows": st.count(named.run_id),
                            "no_outcome": st.tally(named.run_id).no_outcome,
                        }
                        if counted
                        else {}
                    ),
                    "created_at": m.created_at,
                    "poisson_prove_version": (
                        version_as_recorded(m.poisson_prove_version)
                        if m.written_by
                        else m.poisson_prove_version
                    ),
                    "run_salt": m.run_salt,
                    "target": _recorded_target(m),
                    **(_run_facts(st, m, baseline=baseline) if counted else {}),
                },
            )
        )
    return RunList(entries, store=store.shown, unreadable=idx.unreadable)


def _recorded_target(m: RunManifest) -> str | None:
    """The rollout the run called, ``module:function``, as its manifest recorded it; None for a
    run that recorded none."""
    recorded = m.environment.get("import_path")
    return recorded if isinstance(recorded, str) else None


def _outcomes(m: RunManifest, ended: Sequence[Any]) -> dict[str, Any]:
    """How the stored conversations ended: a count for each outcome the run declares (0
    included) and each outcome its rows hold, the declared ones first (its outcomes, failures
    and successes as the manifest holds them, each once), then the others sorted; and the sums
    over the declared failures and successes, each None when the run declares none of that
    kind. ``ended`` is every stored row's outcome, None for a row without one."""
    declared = m.declared
    counts = Counter(str(outcome) for outcome in ended if outcome is not None)
    names: list[str] = []
    if declared is not None:
        names += [*declared.outcomes, *declared.failures, *declared.successes]
    order = list(dict.fromkeys(str(name) for name in names))
    order += sorted(set(counts) - set(order))
    by_name = {name: counts.get(name, 0) for name in order}

    def total(kind: Sequence[str]) -> int | None:
        return sum(by_name[str(name)] for name in kind) if kind else None

    return {
        "by_name": by_name,
        "successes": total(() if declared is None else declared.successes),
        "failures": total(() if declared is None else declared.failures),
    }


def _run_facts(st: Store, m: RunManifest, *, baseline: bool) -> dict[str, Any]:
    """``tally``, ``outcomes`` and, for a run that recorded its price, ``cost``, from the stored
    rows; with ``baseline``, the per-condition figure of a run that qualifies."""
    tally = st.tally(m.run_id)
    figure: dict[str, Any] | None = None
    if baseline and m.status == "complete" and tally.with_outcome:
        frame = st.read(m.run_id, meta=False)
        ended: Sequence[Any] = frame["outcome"].tolist()
        figure = baseline_figure(frame, m, q=DEFAULT_Q, power=stats.POWER)
    else:
        ended = st._read_columns(m.run_id, ["outcome"]).column("outcome").to_pylist()  # noqa: SLF001
    price = _price(m, tally.rows)
    return {
        "tally": tally.to_dict(),
        "outcomes": _outcomes(m, ended),
        **({} if price is None else {"cost": price}),
        **({} if figure is None else {"baseline": figure}),
    }


def _price(m: RunManifest, rollouts: int) -> dict[str, Any] | None:
    """What the run was priced at, from the rate its manifest recorded (``environment.cost``)
    and its stored rows: the object its ``runs --json`` entry carries as ``cost``. None for a
    run that recorded no price (every run made before 0.6.0)."""
    recorded = m.environment.get("cost")
    return _cost.priced(recorded, rollouts) if isinstance(recorded, Mapping) else None


def _target_file(origin: str | None) -> str | None:
    """The full path, symbolic links resolved, of the source file the target's module resolves
    to on this machine as the sweep is planned (``origin``, from ``_target_origin``); None when
    the module has no source file or is not found. Printed in the sweep's document and never
    stored: a full path names a person's folders."""
    if isinstance(origin, str) and origin.endswith(".py") and os.path.isfile(origin):
        return os.path.realpath(origin)
    return None


def _stopped_by(st: Store, run_id: str) -> dict[str, str]:
    """``stopped_by`` as the run's manifest holds it, for a run that stopped early; nothing for
    any other run."""
    why = st.manifest_extras(run_id).get("stopped_by")
    return {"stopped_by": str(why)} if isinstance(why, str) else {}


@_operation
def resolve(store: Any, text: str, *, _notes: list[str]) -> str:
    """The id of the one run ``text`` names, in any of the forms a verb takes: ``latest``,
    ``previous``, ``latest:TARGET``, ``#N``, a name, an id."""
    return _run_of(_index(_opened(store)), text, _notes)


@_operation
def two_newest(
    store: Any, verb: str, typed: Sequence[str] = (), *, _notes: list[str]
) -> tuple[str, str]:
    """The ids of the two runs ``verb`` compares when none is named, or its refusal: with one
    complete run in the store, the sweep that makes the second."""
    store = _opened(store)
    return _pair_of(store, _index(store), verb, None, None, typed, _notes)


# ---------- comparisons ----------


def condition_text(config: Any) -> str:
    """A condition's name (``_look.condition_words``), from its mapping or its JSON text."""
    cfg = json.loads(config) if isinstance(config, str) else config
    return _look.condition_words(cfg) if isinstance(cfg, Mapping) else str(config)


def method_line(method: str, chosen: str) -> str:
    if chosen == "named":
        how = "named with --method"
    elif method == "mcnemar_bh":
        how = "the default for runs paired at sweep time"
    else:
        how = "the default for runs not paired at sweep time"
    return f"{_facts.method_words(method)}, {how}"


def _with_method(sentence: str, method: str) -> str:
    return f"{sentence} ({_facts.METHOD_WORDS[method][0]})"


def _method_first(payload: Mapping[str, Any], method: str, chosen: str) -> dict[str, Any]:
    if "method" not in payload:
        return {"method": method, "method_chosen": chosen, **payload}
    out: dict[str, Any] = {}
    for key, value in payload.items():
        out[key] = value
        if key == "method":
            out["method_chosen"] = chosen
    return out


def _note_key(manifest: RunManifest) -> dict[str, str]:
    """A run's note under ``note``, for a document about one run: the key is there only for a run
    that has a note, so a run without one gives the document it always gave."""
    return {"note": manifest.note} if manifest.note else {}


def _pair_notes(manifests: Sequence[RunManifest]) -> dict[str, str]:
    """A pair's notes under ``note_a`` and ``note_b``, each only for a run that has one."""
    notes = zip(("note_a", "note_b"), (m.note for m in manifests), strict=False)
    return {key: note for key, note in notes if note}


def _pair_facts(
    st: Store, idx: Index, run_a: str, run_b: str, manifests: Sequence[RunManifest]
) -> dict[str, Any]:
    """What a comparison or a check says of its two runs: their ids (``runs``),
    their names (``run_names``) and what each was priced at (``cost``), each under ``a`` (the
    baseline) and ``b`` (the candidate). A side's ``cost`` is the run's ``runs --json`` entry's,
    or None for a run that recorded no price. Nothing here reaches the verdict."""
    ids = {"a": run_a, "b": run_b}
    return {
        "runs": ids,
        "run_names": {side: idx.name_of(run) for side, run in ids.items()},
        "cost": {
            side: _price(m, st.tally(m.run_id).rows) for side, m in zip(ids, manifests, strict=True)
        },
    }


_PAIR_KEY = ("config_hash", "replicate_index")


def _stored(value: Any) -> Any:
    """A stored cell as JSON holds it: None for a null (pandas reads one as NaN or NA)."""
    import pandas as pd

    return None if value is None or pd.isna(value) else value


def _side(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """One run's side of a conversation: its stored ``outcome`` (None when it errored) and ``t``
    (the decimal the store holds, None when it has none); None when the run holds no such
    conversation."""
    if row is None:
        return None
    outcome, t = _stored(row["outcome"]), _stored(row["t"])
    return {
        "outcome": None if outcome is None else str(outcome),
        "t": None if t is None else float(t),
    }


def _conversations(frames: Sequence[pd.DataFrame]) -> dict[str, Any]:
    """``diff --json --conversations``'s block: every conversation either run holds, one
    item per condition and replicate in the order of ``config_hash`` and then
    ``replicate_index``, with its stored seed and how it ended in each run, and the four
    counts. It reads the stored rows, every one, errored ones included; whether the test counted
    a conversation is for the reader to see from the document's ``horizon``."""
    held: list[dict[tuple[str, int], Mapping[str, Any]]] = []
    for frame in frames:
        rows = frame[[*_PAIR_KEY, "seed", "outcome", "t"]].to_dict("records")
        held.append({(str(r["config_hash"]), int(r["replicate_index"])): r for r in rows})
    in_a, in_b = held
    pairs: list[dict[str, Any]] = []
    for key in sorted(in_a.keys() | in_b.keys()):
        row_a, row_b = in_a.get(key), in_b.get(key)
        either = row_a if row_a is not None else row_b
        seed = None if either is None else _stored(either["seed"])
        pairs.append(
            {
                "config_hash": key[0],
                "replicate_index": key[1],
                "seed": None if seed is None else int(seed),
                "a": _side(row_a),
                "b": _side(row_b),
            }
        )
    both = [p for p in pairs if p["a"] is not None and p["b"] is not None]
    return {
        "n_pairs": len(both),
        "n_changed": sum(1 for p in both if p["a"]["outcome"] != p["b"]["outcome"]),
        "n_only_a": sum(1 for p in pairs if p["b"] is None),
        "n_only_b": sum(1 for p in pairs if p["a"] is None),
        "pairs": pairs,
    }


def _old_writer(manifests: tuple[RunManifest, RunManifest]) -> dict[str, str]:
    if sum(1 for m in manifests if m.written_by) != 1:
        return {}
    out = {}
    for role, m in zip(("before", "after"), manifests, strict=True):
        writer = old_writer_line(version_as_recorded(m.poisson_prove_version))
        if m.written_by and writer is not None:
            out[role] = writer
    return out


def _report_next(
    idx: Index, a: str, b: str, manifests: tuple[RunManifest, RunManifest], named: bool
) -> list[str]:
    axes = list(manifests[0].axis_types)[:2]
    if not axes:
        return []
    command = [COMMAND, "report", *([idx.word_for(a), idx.word_for(b)] if named else [])]
    for flag, axis in zip(("--x", "--y"), axes, strict=False):
        command += _look.option(flag, axis)
    return [join(command)]


def _parse_pairs(items: Sequence[str], flag: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in items:
        key, sep, value = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise refusal(f'{flag} expects KEY=VALUE, got "{item}"')
        try:
            out[key] = tomllib.loads(f"v = {value.strip()}")["v"]
        except tomllib.TOMLDecodeError as exc:
            raise refusal(
                f'{flag} "{item}": the value must be a TOML scalar (100, 0.5, "text", true): {exc}'
            ) from exc
    return out


def _typed_where(items: Sequence[str]) -> dict[str, tuple[Any, ...]]:
    """Each ``--where``'s value in every way it can be read: as the text typed, and as the TOML
    value that text is (``100``, ``0.5``, ``true``). Quotes around it change nothing, as with
    ``--fix``: a shell takes one pair off, and which one was meant is not to be guessed. Between
    quotes it is the characters as they stand, and also what TOML makes of them where the two
    differ: ``"C:\\new"`` is a path, and a line break to TOML."""
    out: dict[str, tuple[Any, ...]] = {}
    for item in items:
        key, sep, text = item.partition("=")
        key, text = key.strip(), text.strip()
        if not sep or not key:
            raise refusal(f'--where expects KEY=VALUE, got "{item}"')
        texts = [text]
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
            texts = [text[1:-1]]
            with contextlib.suppress(tomllib.TOMLDecodeError):
                texts.append(str(tomllib.loads(f"v = {text}")["v"]))
        readings: list[Any] = list(texts)
        for each in texts:
            with contextlib.suppress(tomllib.TOMLDecodeError):
                readings.append(tomllib.loads(f"v = {each}")["v"])
        out[key] = tuple(readings)
    return out


def _is_reading(value: Any, readings: Sequence[Any]) -> bool:
    """Whether a condition's value is one of the ways a typed one reads. ``true`` is no number."""
    return any(
        value == reading and isinstance(value, bool) == isinstance(reading, bool)
        for reading in readings
    )


def _specs_here() -> list[str]:
    """The files of this folder that are sweep specs by what they hold, by name."""
    found = []
    for path in sorted(Path().glob("*.toml")):
        try:
            held = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            continue
        if isinstance(held.get("axes"), Mapping) and "t_unit" in held:
            found.append(path.name)
    return found


def _no_spec(o: Mapping[str, Any]) -> Refusal:
    """The refusal of a sweep with no spec named in a folder without the default one: the specs
    of other names that are there, each with the command as typed on it, else how to begin."""
    here = _specs_here()
    said = f"no sweep spec here: no ./{DEFAULT_SPEC} in this folder, and none was given"
    if not here:
        return refusal(
            f"{said} (a spec of another name is given by its path: {COMMAND} sweep my.toml)",
            [f"{COMMAND} init", f"{COMMAND} init --example", f"{COMMAND} init --agent"],
        )
    typed = list(o.get("typed") or ["sweep"])
    if o.get("ladder"):
        typed = ["--ladder" if word == "--dry-run" else word for word in typed]
    at = _look.verb_at(typed) + 1
    nexts = [
        join([COMMAND, *typed[:at], *_look.with_file(name, typed[at:])])
        for name in here[:SPECS_NAMED]
    ]
    some = here if len(here) <= SPECS_NAMED else [*here[:SPECS_NAMED], "others"]
    words = some[0] if len(some) == 1 else f"{', '.join(some[:-1])} and {some[-1]}"
    is_are = "is a sweep spec" if len(some) == 1 else "are sweep specs"
    return refusal(
        f"no sweep spec was given, and there is no ./{DEFAULT_SPEC} in this folder; "
        f"{words} here {is_are}",
        nexts,
    )


def _typed_fix(items: Sequence[str], manifests: Sequence[RunManifest]) -> dict[str, Any]:
    types: dict[str, str] = {}
    held: dict[str, list[Any]] = {}
    for m in manifests:
        for key, kind in m.axis_types.items():
            types.setdefault(key, kind)
        for config in (m.environment.get("sweep") or {}).get("configs", []):
            for key, value in config.items():
                if value not in held.setdefault(key, []):
                    held[key].append(value)
    out: dict[str, Any] = {}
    for item in items:
        key, sep, text = item.partition("=")
        key, text = key.strip(), text.strip()
        if not sep or key not in types or not held.get(key):
            out.update(_parse_pairs([item], "--fix"))
            continue
        values = held[key]
        if types[key] == "continuous":
            try:
                number: float | None = float(text.strip("\"'"))
            except ValueError:
                number = None
            found = [
                v
                for v in values
                if number is not None
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
                and math.isclose(float(v), number, rel_tol=0.0, abs_tol=1e-12)
            ]
        else:
            bare = text
            if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
                bare = str(_parse_pairs([f"{key}={text}"], "--fix")[key])
            found = [v for v in values if str(v) == bare]
        if not found:
            shown = ", ".join(
                _look.axis_value(v) if isinstance(v, float) else str(v) for v in values
            )
            given = text.strip("\"'")
            raise refusal(f"--fix {key}={given}: {given} is not on the axis; {key} holds {shown}")
        out[key] = found[0]
    return out


def _outcome_counts(*frames: Any) -> str:
    counter: Counter[str] = Counter()
    for frame in frames:
        counter.update(str(o) for o in frame["outcome"].dropna().tolist())
    ordered = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{name}={_look.fmt_count(count)}" for name, count in ordered)


def _split_events(events: Sequence[str] | None) -> tuple[list[str] | None, dict[str, str]]:
    if events is None:
        return None, {}
    names: list[str] = []
    kinds: dict[str, str] = {}
    for typed in events:
        name, colon, kind = str(typed).rpartition(":")
        if colon and name and kind in KINDS:
            names.append(name)
            kinds[name] = kind
        else:
            names.append(str(typed))
    return names, kinds


def _multi(
    fa: Any,
    fb: Any,
    ma: RunManifest,
    mb: RunManifest,
    *,
    events: Sequence[str] | None,
    method: str | None,
    q: float,
    verb: str,
    kinds: Mapping[str, str] | None = None,
    again: Callable[[], list[str]] | None = None,
) -> MultiDiffResult:
    """The comparison, or the refusal it raises. ``again`` is the command as typed with an event
    named, for a comparison that needs one and was given none."""
    try:
        return multi_diff(
            fa,
            fb,
            events=events,
            method=cast("Any", method),
            q=q,
            power=stats.POWER,
            manifest_a=ma,
            manifest_b=mb,
            kinds=kinds,
        )
    except MixedCases as exc:
        raise refusal(
            str(exc),
            [
                "make each case its own sweep axis in the spec, an [axes.<name>] table whose "
                "values are the cases, then sweep again",
                f"see one case per condition: {YOUR_AGENT_PAGE}#one-case-per-condition",
            ],
        ) from exc
    except EventInferenceError as exc:
        raise refusal(
            f"cannot infer the event set: {exc}; outcome counts: {_outcome_counts(fa, fb)}",
            (None if again is None else again()) or [f"{COMMAND} {verb} A B --event NAME"],
        ) from exc


def _require_known_events(
    verb: str,
    events: Sequence[str] | None,
    manifests: Sequence[RunManifest],
    *frames: pd.DataFrame,
) -> None:
    """Refuse an event no episode ended in and no run declares. A declared outcome that no
    episode ended in is known: its rate is 0, which is a result and not a typo."""
    if events is None:
        return
    present = competing_set(*frames)
    # A [declare] table may name failures and successes without listing the outcomes.
    known = {*present, *declared_events(*manifests), *outcomes_left_out((), manifests, ())}
    missing = [str(e) for e in events if str(e) not in known]
    if missing:
        where = "either run" if len(frames) > 1 else "the run"
        raise UnknownEvent(
            f'{verb}: event "{_look.visible(missing[0])}" does not appear in {where}. '
            f"Present: {_look.listed(present)}."
        )


def _missing_flags_refusal(
    store: Store,
    verb: str,
    runs_: Sequence[str],
    argv: Sequence[str],
    idx: Index,
    *,
    x_missing: bool,
    event_missing: bool,
) -> Refusal:
    for run in runs_:
        store.manifest(run)
    frames = [store.read(run, meta=False) for run in runs_]
    axes = sorted({str(key) for frame in frames for config in frame["config"] for key in config})
    events = list(competing_set(*frames))
    if verb == "inspect" and store.tally(runs_[0]).timed_out:
        events = sorted({*events, EPISODE_TIMEOUT})
    flags = " and ".join(
        flag
        for flag, missing in (("--x AXIS", x_missing), ("--event NAME", event_missing))
        if missing
    )
    given = "and neither was given" if x_missing and event_missing else "which was not given"
    reason = f"; {NEVER_INFERS[verb]}" if event_missing and verb in NEVER_INFERS else ""
    shown = [f'"{idx.name_of(r)}"' for r in runs_]
    who = f"{shown[0]} and {shown[1]} carry" if len(runs_) == 2 else f"{shown[0]} carries"
    carried = []
    if verb in ("report", "serve"):
        carried.append(f"axes: {', '.join(axes) or 'none stored'}")
    carried.append(f"events: {', '.join(map(_look.visible, events)) or 'none stored'}")
    # ``inspect`` takes an error's name too. A timed-out episode's is among the events already.
    errors = _error_kinds(*frames) if verb == "inspect" else []
    named = [kind for kind, _ in errors if kind != EPISODE_TIMEOUT]
    if named:
        carried.append(f"errors: {', '.join(map(_look.visible, named))}")
    message = f"{verb} requires {flags}, {given}{reason}. {who} {'; '.join(carried)}."
    filled: list[str] = []
    # An axis is across, down or pinned, once: one the command as typed places is not offered again.
    free = [a for a in axes if a not in _typed_axes(argv)]
    across = x_missing and bool(free)
    if across:
        filled.extend(_look.option("--x", free.pop(0)))
        # Every other axis must be placed too, or the filled command is refused.
        if free and not _look.typed_values(argv, "--y"):
            filled.extend(_look.option("--y", free.pop(0)))
        for name in free:
            values = [c[name] for frame in frames for c in frame["config"] if name in c]
            value = min(values, key=lambda v: (str(type(v)), v))
            filled.extend(_look.option("--fix", f"{name}={value}"))
    if event_missing and events:
        filled.extend(_look.option("--event", _suggested_event(store, runs_, frames, events)))
    elif event_missing and named:
        filled.extend(_look.option("--event", named[0]))
    fillable = (not x_missing or across) and (not event_missing or events or named)
    words = _look.with_options(_named_argv(argv, idx), *filled)
    return refusal(message, [join([COMMAND, *words])] if fillable else [])


def _typed_axes(argv: Sequence[str]) -> set[str]:
    """The axes the command as typed already places, across, down or pinned, each option in one
    word or in two."""
    named = {v for flag in ("--x", "--y") for v in _look.typed_values(argv, flag)[-1:]}
    pinned = {v.split("=", 1)[0].strip() for v in _look.typed_values(argv, "--fix")}
    return named | pinned


def _suggested_event(
    store: Store, runs_: Sequence[str], frames: Sequence[pd.DataFrame], events: Sequence[str]
) -> str:
    """The event a refusal's filled command names: the first failure, else success, the runs
    declare, else an outcome other than the most frequent (the outcome most runs end in is rarely
    the event), else the first carried."""
    declared = declared_events(*(store.manifest(run) for run in runs_))
    named = [e for e in declared if e in events]
    if named:
        return named[0]
    try:
        found, _ = infer_events(frames[0], frames[-1] if len(frames) > 1 else frames[0].iloc[0:0])
    except (EventInferenceError, DiffError):
        return events[0]
    return next((e for e in found if e in events), events[0])


def _event_named(
    store: Store,
    runs_: Sequence[str],
    frames: Sequence[pd.DataFrame],
    typed: Sequence[str],
    idx: Index,
) -> list[str]:
    """The command as typed with ``--event``, for one that could not tell which outcomes are the
    events. Empty when nothing was typed (a call from Python) or no episode has an outcome."""
    events = list(competing_set(*frames))
    if not typed or not events:
        return []
    event = _look.option("--event", _suggested_event(store, runs_, frames, events))
    return [join([COMMAND, *_look.with_options(_named_argv(typed, idx), *event)])]


def _event_to_name(store: Store, a: str, b: str) -> str | None:
    """The event ``diff`` has to be given for two runs, or None when it finds its events itself:
    the runs declare one, or their outcomes leave no doubt which are the events."""
    try:
        if declared_events(store.manifest(a), store.manifest(b)):
            return None
        frames = [store.read(run, meta=False) for run in (a, b)]
        try:
            infer_events(frames[0], frames[1])
        except EventInferenceError:
            events = list(competing_set(*frames))
            return _suggested_event(store, (a, b), frames, events) if events else None
    except (StoreError, DiffError):
        pass
    return None


def _read_record() -> Path:
    return Path.home() / ".cache" / "poisson-prove" / "compared.jsonl"


def _record_read(
    store: Store, *runs_: tuple[str, int], extra: Mapping[str, Any] | None = None
) -> None:
    """One line per run read by a comparison, in the user's read record; ``extra`` is written on
    each line after the four keys every line has."""
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    try:
        path = _read_record()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for run_id, episodes_ in runs_:
                entry = {
                    "run_id": run_id,
                    "created_at": store.manifest(run_id).created_at,
                    "episodes": int(episodes_),
                    "at": at,
                    **(extra or {}),
                }
                fh.write(json.dumps(entry, allow_nan=False) + "\n")
    except OSError:
        pass


def _compared_before(manifest: RunManifest) -> bool:
    try:
        text = _read_record().read_text(encoding="utf-8")
    except OSError:
        return False
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if (entry.get("run_id"), entry.get("created_at")) == (manifest.run_id, manifest.created_at):
            return True
    return False


def _run_diffs(
    store: OpenedStore,
    idx: Index,
    a: str,
    b: str,
    *,
    verb: str,
    events: Sequence[str] | None,
    method: str | None,
    q: float,
    all_methods: bool,
    typed: Sequence[str] = (),
) -> tuple[
    MultiDiffResult,
    dict[str, Any],
    tuple[RunManifest, RunManifest],
    tuple[pd.DataFrame, pd.DataFrame],
]:
    st = Store(store.root)
    errored = _all_errored(st, idx, [a, b], verb, typed)
    if errored is not None:
        raise errored
    ma, mb = st.manifest(a), st.manifest(b)
    fa, fb = st.read(a, meta=False), st.read(b, meta=False)
    names, kinds = _split_events(events)
    _require_known_events(verb, names, (ma, mb), fa, fb)
    primary = _multi(
        fa,
        fb,
        ma,
        mb,
        events=names,
        method=method,
        q=q,
        verb=verb,
        kinds=kinds,
        again=lambda: _event_named(st, (a, b), (fa, fb), typed, idx),
    )
    if primary.n_tests == 0:
        raise refusal(
            f'no condition has an outcome in both "{a}" and "{b}" ({primary.dropped_a} only in '
            f"A, {primary.dropped_b} only in B); there is nothing to compare",
            [join([COMMAND, "runs", *_look.typed_store(typed)])],
        )
    if primary.peeking:
        named = tuple(
            {**entry, "run_name": idx.name_of(str(entry["run_id"]))} for entry in primary.peeking
        )
        primary = dataclasses.replace(primary, peeking=named)
    _record_read(st, (a, len(fa)), (b, len(fb)))
    others: dict[str, Any] = {}
    if all_methods:
        for other in METHODS:
            if other != primary.method:
                others[other] = _multi(
                    fa, fb, ma, mb, events=primary.events, method=other, q=q, verb=verb, kinds=kinds
                )
    return primary, others, (ma, mb), (fa, fb)


def _tree_of(
    multi: MultiDiffResult,
    frames: tuple[pd.DataFrame, pd.DataFrame],
    manifests: tuple[RunManifest, RunManifest],
    *,
    by: str | None,
    permutations: int,
    seed: int,
    max_group_mde: float | None,
    depth: int,
) -> TreeResult:
    try:
        return tree(
            frames[0],
            frames[1],
            multi,
            manifest_a=manifests[0],
            manifest_b=manifests[1],
            by=by,
            n_permutations=permutations,
            seed=seed,
            max_group_mde=max_group_mde,
            depth=depth,
        )
    except DiffError as exc:
        text = str(exc)
        if "n_permutations" in text:
            raise refusal(text.replace("n_permutations", "--permutations")) from exc
        raise


def _moved(multi: MultiDiffResult, event: str, slot: str) -> str:
    if multi.by_event[event].kind == "success":
        slot = "rose" if slot == "fell" else "fell"
    return f"{event} {slot}"


def _detail(
    word: str,
    multi: MultiDiffResult,
    a: str,
    b: str,
    idx: Index,
    manifests: tuple[RunManifest, RunManifest],
    chosen: str,
) -> tuple[tuple[str, str], ...]:
    lines: list[tuple[str, str]] = [("method", method_line(multi.method, chosen))]
    compared = multi.comparison_verdict()
    if word in ("passed", "failed"):
        clause = _facts.limit_clause(multi) if compared == "no significant change" else None
        lines.append(("comparison", compared if clause is None else f"{compared}: {clause}"))
    if _facts.is_nothing_moved(compared):
        source = THRESHOLD_SOURCES[multi.threshold_source]
        lines.append(("threshold", f"{_look.fmt_rate(multi.threshold)} ({source})"))
    writers = _old_writer(manifests)
    for (role, run_id), m in zip((("before", a), ("after", b)), manifests, strict=True):
        shown = idx.name_of(run_id)
        lines.append((role, f"{shown}, {writers[role]}" if role in writers else shown))
        if m.note:
            lines.append((f"{role} note", m.note))
    for record in multi.trades.to_dict(orient="records"):
        moved = [_moved(multi, event, "fell") for event in record.get("safer_events", ())]
        moved += [_moved(multi, event, "rose") for event in record.get("worse_events", ())]
        lines.append(("trade", f"{condition_text(record.get('config'))}: {', '.join(moved)}"))
    names = {run_id: idx.name_of(run_id) for run_id in (a, b)}
    lines.extend(_facts.lines(multi, names))
    return tuple(lines)


def _envelopes(store: Store, run: str) -> pd.DataFrame:
    return store.read(run, meta=False, trace="envelope")


def _declaration_check(store: Store, run: str) -> Any:
    return declaration_check(store.manifest(run), _envelopes(store, run))


def _observation_counts(store: Store, run: str) -> tuple[int, int]:
    frame = _envelopes(store, run)
    spans = [
        span
        for envelope in frame["trace"]
        if isinstance(envelope, Mapping)
        for span in envelope.get("spans", ())
        if isinstance(span, Mapping)
    ]
    return len(spans), sum(1 for span in spans if span.get("truncated") == "observation")


def _by_id(declaration: Declaration, idx: Index) -> Declaration:
    """The declaration with each arm a run id: an arm may be given by its run's name too (never
    by a word that moves, such as latest); a word no run answers to is left for the check that
    refuses an unknown run."""

    def run_id(word: str) -> str:
        if idx.by_id(word) is not None:
            return word
        hits = idx.words.get(word.strip(), set())
        named = [r.run_id for r in idx.runs if r.name == word.strip() and r.run_id in hits]
        return named[0] if len(hits) == 1 and named else word

    sweeps = tuple(
        dataclasses.replace(s, a=run_id(s.a), b=run_id(s.b), more=tuple(run_id(m) for m in s.more))
        for s in declaration.sweeps
    )
    return dataclasses.replace(declaration, sweeps=sweeps)


def _paired_declaration(path: str, a: str, b: str, idx: Index) -> Declaration:
    declaration = _by_id(Declaration.from_toml(path), idx)
    declared = {(sweep.a, sweep.b): sweep.name for sweep in declaration.sweeps}
    if (a, b) not in declared:
        pairs = ", ".join(f"{s.name}: ({s.a}, {s.b})" for s in declaration.sweeps)
        raise refusal(
            f"--paired: ({a}, {b}) is not the declared pair of any sweep in {path}; "
            f"the declaration pairs {pairs}"
        )
    return declaration


@_operation
def compare(
    store: Any,
    a: str | None = None,
    b: str | None = None,
    *,
    events: Sequence[str] | None = None,
    method: str | None = None,
    q: float = DEFAULT_Q,
    methods: str | None = None,
    by: str | None = None,
    permutations: int | None = DEFAULT_PERMUTATIONS,
    seed: int | None = DEFAULT_SEED,
    max_group_mde: float | None = None,
    depth: int | None = DEFAULT_DEPTH,
    with_tree: bool = True,
    verb: str = "diff",
    for_report: bool = False,
    fix: Sequence[str] = (),
    paired: str | None = None,
    require_events: bool = False,
    require_x: bool = False,
    typed: Sequence[str] = (),
    conversations: bool = False,
    _notes: list[str],
) -> Comparison:
    """Two runs compared, ``previous`` and ``latest`` when neither is given: every condition
    the two share, each event, by the test named or the default for the pair, with every fact
    the verdict rests on. With ``conversations`` (``diff --json --conversations``) the
    document also lists every conversation on both sides; the saved comparison never has it."""
    store = _opened(store)
    idx = _index(store)
    run_a, run_b = _pair_of(store, idx, verb, a, b, typed, _notes)
    st = Store(store.root)
    if require_events and verb == "serve":
        # A declared set does not change when a new outcome appears: serve shows it.
        require_events = not declared_events(st.manifest(run_a), st.manifest(run_b))
    if require_x or require_events:
        raise _missing_flags_refusal(
            st, verb, [run_a, run_b], typed, idx, x_missing=require_x, event_missing=require_events
        )
    fixed = _typed_fix(fix, (st.manifest(run_a), st.manifest(run_b))) if fix else {}
    declaration = None if paired is None else _paired_declaration(paired, run_a, run_b, idx)
    multi, others, manifests, frames = _run_diffs(
        store,
        idx,
        run_a,
        run_b,
        verb=verb,
        events=events,
        method=method,
        q=q,
        all_methods=methods == "all",
        typed=typed,
    )

    @functools.cache
    def grown() -> TreeResult | None:
        # Grown when first read, so a face that refuses on its own flags first (serve's axes)
        # spends no permutations; a refusal from the tree is still a Refusal.
        if not with_tree or multi.n_tests == 0:
            return None
        try:
            return _tree_of(
                multi,
                frames,
                manifests,
                by=by,
                permutations=DEFAULT_PERMUTATIONS if permutations is None else permutations,
                seed=DEFAULT_SEED if seed is None else seed,
                max_group_mde=max_group_mde,
                depth=DEFAULT_DEPTH if depth is None else depth,
            )
        except _REFUSABLE as exc:
            raise refusal(str(exc), getattr(exc, "nexts", ())) from exc

    chosen = "default" if method is None else "named"
    word = multi.comparison_verdict()
    counts = _with_method(multi.flag_counts(), multi.method)
    sentence = _facts.verdict_sentence(word, counts, multi)
    nexts = _report_next(idx, run_a, run_b, manifests, a is not None) if verb == "diff" else []
    tree_settings = {
        "by": by,
        "depth": DEFAULT_DEPTH if depth is None else depth,
        "permutations": DEFAULT_PERMUTATIONS if permutations is None else permutations,
        "seed": DEFAULT_SEED if seed is None else seed,
        "max_group_mde": DEFAULT_MAX_GROUP_MDE if max_group_mde is None else max_group_mde,
    }
    pair_facts = _pair_facts(st, idx, run_a, run_b, manifests)

    def document() -> dict[str, Any]:
        payload: dict[str, Any] = _method_first(multi.to_json(), multi.method, chosen)
        payload.update(_pair_notes(manifests))
        if others:
            payload = {multi.method: payload, **{m: d.to_json() for m, d in others.items()}}
            payload["threshold"] = multi.threshold
            payload["threshold_source"] = multi.threshold_source
        nested = grown() if verb == "diff" else None
        if nested is not None:
            payload = {**payload, "omnibus": nested.root.to_json(), "tree": nested.to_json()}
        # At the top level, once, under --methods all too (beside threshold).
        payload.update(pair_facts)
        if conversations:
            # No shared seeds, no pairs by seed: the key is there and null.
            payload["conversations"] = _conversations(frames) if multi.seed_identity_match else None
        return payload

    extra: dict[str, Any] = {}
    if for_report:
        extra = {
            "observations": (_observation_counts(st, run_a), _observation_counts(st, run_b)),
            "declarations": (_declaration_check(st, run_a), _declaration_check(st, run_b)),
            "rows_counts": (st.count(run_a), st.count(run_b)),
            "tallies": (st.tally(run_a), st.tally(run_b)),
            "bundle": None if declaration is None else Fold(_bundle(st, declaration)),
        }
    return Comparison(
        verdict=word,
        sentence=sentence,
        payload=LazyPayload(document),
        next=tuple(nexts),
        detail=_detail(word, multi, run_a, run_b, idx, manifests, chosen),
        method_chosen=chosen,
        run_a=run_a,
        run_b=run_b,
        names={r.run_id: r.name for r in idx.runs},
        multi=multi,
        grow=grown,
        others=others,
        manifests=manifests,
        writers=_old_writer(manifests),
        fixed=fixed,
        title=f"{idx.name_of(run_a)} vs {idx.name_of(run_b)}: {', '.join(multi.events)}",
        tree_settings=tree_settings,
        report_next=tuple(_report_next(idx, run_a, run_b, manifests, True)),
        frames=frames,
        pair_facts=pair_facts,
        **extra,
    )


def _with_kind(argv: Sequence[str], event: str, kind: str) -> list[str]:
    words = list(argv)
    for i, word in enumerate(words):
        if word == event and i > 0 and words[i - 1] == "--event":
            words[i] = f"{event}:{kind}"
        elif word == f"--event={event}":
            words[i] = f"--event={event}:{kind}"
    return words


def drop_option(typed: Sequence[str], option: str) -> list[str]:
    """The words as typed without ``option`` and its value, however it was written."""
    words: list[str] = []
    skip = False
    end = _look.options_end(typed)
    for at, word in enumerate(typed[:end]):
        if skip:
            skip = False
        elif word == option and at + 1 < end:
            skip = True
        elif not word.startswith(option + "="):
            words.append(word)
    return [*words, *typed[end:]]


def drop_flags(typed: Sequence[str], *flags: str) -> list[str]:
    """The words as typed without ``flags``, which take no value. A word after a bare ``--`` is a
    file's name and stays."""
    end = _look.options_end(typed)
    return [*(word for word in typed[:end] if word not in flags), *typed[end:]]


def set_option(typed: Sequence[str], option: str, value: str) -> list[str]:
    """The words as typed with ``option`` at ``value``: where it was typed (the last of them, which
    is the one the command read), else after the options there are."""
    words = list(typed)
    end = _look.options_end(words)
    for at in reversed(range(end)):
        if words[at] == option and at + 1 < end:
            return [*words[:at], *_look.option(option, value), *words[at + 2 :]]
        if words[at].startswith(option + "="):
            words[at] = f"{option}={value}"
            return words
    return _look.with_options(words, *_look.option(option, value))


def _check_sentence(multi: MultiDiffResult, fail_on: str) -> str:
    """The gate's line: a success neither run had, since a pass says nothing of it, then the counts
    it read, then why it failed, then what it did not count. The
    counts are the rows that count for the verdict, the ones ``failed_for`` reads; how many more
    were flagged only is said after them, never in their place."""
    parts, flagged = [], []
    for event in multi.events:
        ev = multi.by_event[event]
        (up, n_up), (down, n_down) = ev.counted()
        (_, all_up), (_, all_down) = ev.counts()
        if (all_up, all_down) != (n_up, n_down):
            more = [
                f"{_look.fmt_count(n)} {word}"
                for word, n in ((up, all_up - n_up), (down, all_down - n_down))
                if n
            ]
            flagged.append(f"{event} {' and '.join(more)}")
        parts.append(
            f"{event}: {_look.fmt_count(n_up)} {up}, {_look.fmt_count(n_down)} {down} in "
            f"{_look.counted(len(ev.cells), 'condition')}"
        )
    failing: list[str] = []
    for event in multi.events:
        ev = multi.by_event[event]
        for record in ev.records():
            direction = record["direction"]
            counted = record.get("holm_one_sided", record.get("holm", True))
            if direction == "unchanged" or not counted:
                continue
            worse = fail_on == "worse" and record["verdict"] == "worse"
            bad = worse or fail_on in ("any", direction)
            condition = condition_text(record.get("config"))
            if bad and condition not in failing:
                failing.append(condition)
    tail = f"; failed in {', '.join(failing)}" if failing else ""
    lost = [
        *_facts.lost_clauses(multi),
        *_facts.no_pairs_clauses(multi),
        *_facts.no_answers_clauses(multi),
    ]
    if lost:
        tail += f"; failed for {'; for '.join(lost)}"
    if flagged:
        tail += f"; flagged, but not surely enough to count: {', '.join(flagged)}"
    new = _facts.new_clauses(multi, answered=True)
    if new:
        tail += f"; not compared, which does not fail the gate: {'; '.join(new)}"
    parts = [
        *_facts.never_succeeded_clauses(multi),
        *_facts.ended_neither_clauses(multi),
        *parts,
    ]
    return f"{'; '.join(parts)}; fail on {fail_on}{tail}"


@_operation
def check(
    store: Any,
    a: str | None = None,
    b: str | None = None,
    *,
    events: Sequence[str] | None,
    fail_on: str = "worse",
    method: str | None = None,
    q: float = DEFAULT_Q,
    typed: Sequence[str] = (),
    _notes: list[str],
) -> CheckResult:
    """A gate over two runs: ``passed`` unless a condition counted as a change ``fail_on``
    names (``worse``, ``any``, ``higher``, ``lower``) in one of ``events``, or a condition is lost
    (``MultiDiffResult.lost_conditions``), has no matched pair under the paired test
    (``MultiDiffResult.conditions_without_pairs``) or has no answer in one of the runs
    (``MultiDiffResult.no_answers``), which fails whatever ``fail_on`` is."""
    store = _opened(store)
    idx = _index(store)
    run_a, run_b = _pair_of(store, idx, "check", a, b, typed, _notes)
    st = Store(store.root)
    if events is None:
        raise _missing_flags_refusal(
            st, "check", [run_a, run_b], typed, idx, x_missing=False, event_missing=True
        )
    multi, _, manifests, _ = _run_diffs(
        store,
        idx,
        run_a,
        run_b,
        verb="check",
        events=events,
        method=method,
        q=q,
        all_methods=False,
        typed=typed,
    )
    if fail_on == "worse":
        unknown = [e for e in multi.events if multi.by_event[e].kind is None]
        if unknown:
            event = unknown[0]
            raise refusal(
                f'check --fail-on worse needs to know whether "{event}" is a failure or a '
                "success, and neither the command line nor the runs say",
                [
                    join([COMMAND, *set_option(typed, "--fail-on", "higher")]),
                    join([COMMAND, *_with_kind(typed, event, "failure")]),
                ],
            )
    failed_for = multi.failed_for(fail_on)
    passed = not failed_for
    word = "passed" if passed else "failed"
    sentence = _with_method(_check_sentence(multi, fail_on), multi.method)
    chosen = "default" if method is None else "named"
    payload = {
        "passed": passed,
        "fail_on": fail_on,
        "failed_for": list(failed_for),
        **_method_first(multi.to_json(), multi.method, chosen),
        **_pair_notes(manifests),
        **_pair_facts(st, idx, run_a, run_b, manifests),
    }
    return CheckResult(
        verdict=word,
        sentence=sentence,
        payload=payload,
        next=(),
        detail=_detail(word, multi, run_a, run_b, idx, manifests, chosen),
        method_chosen=chosen,
        run_a=run_a,
        run_b=run_b,
        names={r.run_id: r.name for r in idx.runs},
        multi=multi,
        manifests=manifests,
        writers=_old_writer(manifests),
    )


# ---------- one run ----------


def _single_run_shares(
    df: pd.DataFrame, cells: pd.DataFrame, events: Sequence[str], horizon: float
) -> dict[str, list[dict[str, Any]]]:
    from poisson_prove.report import _cif_at

    valid = df.loc[df["outcome"].notna()]
    by_hash = {str(h): g for h, g in valid.groupby("config_hash", sort=True)}
    curves = {str(r["config_hash"]): r["curve"] for r in cells.to_dict(orient="records")}
    out: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        rows = []
        for h, group in by_hash.items():
            n = int(len(group))
            k = int(((group["outcome"] == event) & (group["t"].astype(float) <= horizon)).sum())
            incidence = float(_cif_at(curves[h], event, horizon))
            rows.append(
                {
                    "config_hash": h,
                    "config": group["config"].iloc[0],
                    "n": n,
                    "n_events": k,
                    "share": stats.share(k, n),
                    "incidence": incidence,
                    "share_differs": abs(incidence - k / n) > 1e-12,
                }
            )
        out[event] = rows
    return out


@_operation
def run(
    store: Any,
    ref: str = "latest",
    *,
    events: Sequence[str] | None = None,
    horizon: float | None = None,
    fix: Sequence[str] = (),
    require_x: bool = False,
    typed: Sequence[str] = (),
    _notes: list[str],
) -> RunDetail:
    """One run: its manifest's facts and, per event, each condition's share with its interval
    at the run's horizon (or ``horizon``), the cumulative incidence beside it, and the design's
    limit. An event may say what it is, ``NAME:failure`` or ``NAME:success``, as a comparison's
    may; one the run declares the other way is refused."""
    store = _opened(store)
    idx = _index(store)
    run_id = _run_of(idx, ref, _notes)
    st = Store(store.root)
    if require_x:
        raise _missing_flags_refusal(
            st, "report", [run_id], typed, idx, x_missing=True, event_missing=False
        )
    errored = _all_errored(st, idx, [run_id], "report", typed)
    if errored is not None:
        raise errored
    manifest = st.manifest(run_id)
    fixed = _typed_fix(fix, (manifest,)) if fix else {}
    df = st.read(run_id, meta=False)
    named, given = _split_events(events)
    _require_known_events("report", named, (manifest,), df)
    inferred = named is None
    left_out: tuple[str, ...] = ()
    if named is None and declared_events(manifest):
        found, non_event = declared_events(manifest), None
        left_out = outcomes_left_out(found, (manifest,), (df,))
    elif named is None:
        try:
            found, non_event = infer_events(df, df.iloc[0:0])
        except EventInferenceError as exc:
            raise refusal(
                f"cannot infer the event set: {exc}; outcome counts: {_outcome_counts(df)}",
                _event_named(st, [run_id], [df], typed, idx)
                or [f"{COMMAND} report RUN --x AXIS --event NAME"],
            ) from exc
    else:
        found, non_event = tuple(dict.fromkeys(named)), None
    kinds = _resolve_kinds(found, given, manifest, None)
    valid_t = df["t"].dropna()
    if valid_t.empty:
        raise refusal(f"run {run_id} has no rows with a time; nothing to report")
    at = float(valid_t.max()) if horizon is None else float(horizon)
    if at <= 0.0:
        shown = "the run's own" if horizon is None else str(horizon)
        raise refusal(f"--horizon must be above 0, got {shown}")
    # A declared outcome no episode ended in is reported at 0; it competes with nothing.
    competing = list(dict.fromkeys([*competing_set(df), found[0]]))
    cells = cell_table(df, found[0], horizon=at, method="aj", events=competing)
    shares = _single_run_shares(df, cells, found, at)
    design = _recorded_design(manifest)
    name = idx.name_of(run_id)
    payload: dict[str, Any] = {
        "run_id": run_id,
        "run_name": name,
        "status": manifest.status,
        "target_id": manifest.target_id,
        "events": list(found),
        "non_event": non_event,
        "horizon": at,
        "by_event": {e: {"cells": list(shares[e])} for e in found},
        "design_mde": design,
    }
    unanswered = _answers.without(df, manifest)
    if unanswered:
        payload["no_answers"] = unanswered
    return RunDetail(
        verdict="ok",
        sentence=_answers.run_sentence(name, manifest.status, st.count(run_id), unanswered),
        payload=payload,
        run_id=run_id,
        run_name=name,
        manifest=manifest,
        cells=cells,
        events=tuple(found),
        non_event=non_event,
        inferred=inferred,
        left_out=left_out,
        horizon=at,
        shares=shares,
        design=design,
        observations=_observation_counts(st, run_id),
        declarations=_declaration_check(st, run_id),
        fixed=fixed,
        no_answers=_answers.clause(unanswered) or None,
        kinds=kinds,
    )


#: The kind a face names an episode stopped at ``--episode-timeout`` by: the store marks it
#: ``timeout``, which an agent's own outcome is often called too.
EPISODE_TIMEOUT = "episode_timeout"


#: The kind of an episode with no outcome whose row says nothing of why. Prove writes none; another
#: program's row can be one.
UNKNOWN_ERROR = "unknown"

_TRACEBACK = "Traceback (most recent call last):"
#: How Python heads the traceback of an exception group, and the margin of that group's own lines.
_GROUP_TRACEBACK, _GROUP_MARGIN = f"  + Exception Group {_TRACEBACK}", "  | "
#: What Python writes between two tracebacks, each with a blank line on both sides.
_CHAINED = (
    "The above exception was the direct cause of the following exception:",
    "During handling of the above exception, another exception occurred:",
)
#: The first frame of what left a rollout: the executor's call of it. An error that led to it was
#: caught in the rollout, so its traceback starts there.
_CALLED_BY_PROVE = re.compile(r'File ".*[/\\]poisson_prove[/\\]executor\w*\.py", line \d')


def _raised_line(error: str) -> str | None:
    """The line of a stored traceback that names what left the rollout, ``ValueError: ...``; None
    when the text is no traceback. It is found from the start of its traceback, not from the end of
    the text, since a message can have any lines, another traceback's among them."""
    lines = error.split("\n")
    starts = [
        i
        for i, line in enumerate(lines)
        if line in (_TRACEBACK, _GROUP_TRACEBACK)
        and (
            i == 0 or (i > 2 and lines[i - 2] in _CHAINED and not lines[i - 1] and not lines[i - 3])
        )
    ]
    if not starts:
        return None
    called = (i for i in starts if _CALLED_BY_PROVE.search("".join(lines[i + 1 : i + 2])))
    start = next(called, starts[-1])
    margin = _GROUP_MARGIN if lines[start] == _GROUP_TRACEBACK else ""
    for line in lines[start + 1 :]:
        text = line.removeprefix(margin)
        # A frame and its source are indented; the exception is the first line that is not.
        if text.strip() and not text.startswith("  "):
            return text.strip()
    return None


def _error_line(error: str) -> str:
    """The one line of a stored error that says what it was: a traceback's exception, else the last
    line, or the first of a sentence of Prove's own, which may end in what the rollout returned."""
    raised = _raised_line(error)
    if raised is not None:
        return raised
    lines = [line.strip() for line in error.split("\n") if line.strip()] or [""]
    return lines[0] if lines[0].startswith("the rollout returned ") else lines[-1]


def _error_kind(error: Any) -> str:
    """The name of a stored error: the class of what left the rollout. Never empty, so that every
    episode with no outcome is counted under a name."""
    if not isinstance(error, str):
        return UNKNOWN_ERROR
    if error == "timeout":
        return EPISODE_TIMEOUT
    line = _error_line(error)
    head = line.partition(":")[0].strip()
    return head.rstrip(".").rsplit(".", 1)[-1] or line or UNKNOWN_ERROR


def _errored(frame: pd.DataFrame) -> pd.DataFrame:
    """The rows with no outcome, each with the ``kind`` of its error."""
    rows = frame[frame["outcome"].isna()]
    return rows.assign(kind=[_error_kind(error) for error in rows["error"]])


def _kept_meta(meta: Any) -> dict[str, Any]:
    """What a rollout kept in ``meta`` beside its trace, which is shown span by span."""
    return {k: v for k, v in meta.items() if k != "trace"} if isinstance(meta, Mapping) else {}


def _declared_of(checked: Any) -> dict[str, list[str]]:
    """What a run declared, against what its spans show, without the lines of a kind it declared
    nothing of: ``declared steps: none`` is no finding on a run that declares only its outcomes."""
    declared = checked.provenance()
    of_kind = {
        "declared_steps": ("declared_steps", "never_reached", "undeclared_steps"),
        "declared_outcomes": ("declared_outcomes", "undeclared_outcomes"),
        "declared_gates": ("declared_gates", "gates_never_reached", "emitted_gates_not_declared"),
    }
    silent = {key for kind, keys in of_kind.items() if not declared[kind] for key in keys}
    return {key: names for key, names in declared.items() if names or key not in silent}


def _stored_trace(meta: Any) -> Trace | None:
    if not isinstance(meta, Mapping):
        return None
    trace = meta.get("trace")
    if not isinstance(trace, Mapping):
        return None
    try:
        return Trace.from_dict(trace)
    except (TraceValidationError, TypeError):
        return None


def _selected(
    st: Store, run_id: str, event: str, where: Mapping[str, Sequence[Any]]
) -> pd.DataFrame:
    df = st.read(run_id, meta=False)
    errored = _errored(df)
    by_kind = df.index.isin(errored.index[errored["kind"] == event])
    # ``timeout`` is an outcome when the run has one by that name; otherwise it still reaches the
    # episodes stopped at --episode-timeout, as it did before they had a name of their own.
    by_error = df["error"] == event
    if event == "timeout" and (df["outcome"] == event).any():
        by_error = by_error & False
    rows = df[(df["outcome"] == event) | by_error | by_kind]
    for key, readings in where.items():
        keep = [
            label
            for label, cfg in zip(rows.index, rows["config"], strict=True)
            if isinstance(cfg, Mapping) and _is_reading(cfg.get(key), readings)
        ]
        rows = rows.loc[keep]
    return rows.sort_values(["config_hash", "replicate_index"], kind="stable")


def _episode_json(row: Any) -> dict[str, Any]:
    return {
        "config_hash": str(row.config_hash),
        "config": dict(row.config),
        "seed": int(row.seed),
        "replicate_index": int(row.replicate_index),
        "outcome": None if not isinstance(row.outcome, str) else row.outcome,
        "t": None if row.t != row.t else float(row.t),
        "error": row.error if isinstance(row.error, str) else None,
    }


@_operation
def episodes(
    store: Any,
    ref: str = "latest",
    *,
    event: str | None,
    condition: str | None = None,
    offset: int = 0,
    limit: int | None = None,
    _notes: list[str],
) -> EpisodePage:
    """The episodes behind ``event`` in a run (in one condition, by its hash, when given), in the
    store's order, ``limit`` of them from ``offset``. With ``event`` ``None``, those that errored,
    which ended in no outcome."""
    store = _opened(store)
    idx = _index(store)
    run_id = _run_of(idx, ref, _notes)
    st = Store(store.root)
    if event is None:
        rows = _errored(st.read(run_id, meta=False)).sort_values(
            ["config_hash", "replicate_index"], kind="stable"
        )
    else:
        rows = _selected(st, run_id, event, {})
    if condition is not None:
        rows = rows[rows["config_hash"].astype(str) == condition]
    total = len(rows)
    rows = rows.iloc[offset:] if limit is None else rows.iloc[offset : offset + max(limit, 0)]
    name = idx.name_of(run_id)
    payload = {
        "run_id": run_id,
        "run_name": name,
        "event": event,
        "condition": condition,
        "offset": offset,
        "total": total,
        "episodes": [_episode_json(row) for row in rows.itertuples(index=False)],
    }
    which = "that errored" if event is None else f'with outcome or error "{_look.visible(event)}"'
    sentence = (
        f'{_look.fmt_count(len(rows))} of {_look.counted(total, "episode")} {which} in run "{name}"'
    )
    return EpisodePage(verdict="ok", sentence=sentence, payload=payload)


@_operation
def inspect(
    store: Any,
    ref: str | None = "latest",
    *,
    event: str | None,
    condition: str | None = None,
    where: Sequence[str] = (),
    limit: int | None = None,
    typed: Sequence[str] = (),
    _notes: list[str],
) -> InspectResult:
    """The ``(config, seed)`` pairs behind an event in a run, with the line that reproduces the
    first one."""
    store = _opened(store)
    idx = _index(store)
    run_id = _run_of(idx, "latest" if ref is None else ref, _notes)
    name = idx.name_of(run_id)
    st = Store(store.root)
    manifest = st.manifest(run_id)
    if event is None:
        raise _missing_flags_refusal(
            st, "inspect", [run_id], typed, idx, x_missing=False, event_missing=True
        )
    if limit is not None and limit < 1:
        raise refusal(
            f"--limit must be 1 or more, got {limit}", [f"{COMMAND} inspect --help"], usage=True
        )
    checked = _declaration_check(st, run_id)
    provenance = () if checked is None else tuple(_provenance_lines(_declared_of(checked)))
    rows = _selected(st, run_id, event, _typed_where(where))
    if condition is not None:
        rows = rows[rows["config_hash"].astype(str) == condition]
    total = len(rows)
    # The narrow read holds every episode's error, so identical ones are counted over every
    # match without decoding the rows ``--limit`` leaves out.
    errors: dict[str, int] = {}
    for error in rows["error"]:
        if isinstance(error, str):
            errors[error] = errors.get(error, 0) + 1
    if limit is not None:
        rows = rows.head(max(limit, 0))
    if rows.empty:
        sentence = f'no rows with outcome or error "{_look.visible(event)}" in run "{name}"'
        empty = {
            "run_id": run_id,
            "run_name": name,
            **_note_key(manifest),
            "event": event,
            "episodes": [],
        }
        return InspectResult(verdict="ok", sentence=sentence, payload=empty, provenance=provenance)
    selected = [
        (str(h), int(i)) for h, i in zip(rows["config_hash"], rows["replicate_index"], strict=True)
    ]
    full = st.read(run_id, keys=selected).sort_values(
        ["config_hash", "replicate_index"], kind="stable"
    )
    first = full.iloc[0]
    try_line: str | None = None
    try_first: str | None = None
    import_path = manifest.environment.get("import_path")
    if isinstance(import_path, str) and ":" in import_path:
        module, fn = import_path.split(":", 1)
    else:
        module, fn = "your_module", "rollout"
    sentence = (
        f"{_look.fmt_count(len(full))} of {_look.counted(total, 'episode')} with outcome or "
        f'error "{_look.visible(event)}" in run "{name}"'
    )
    shown = []
    for row in full.itertuples(index=False):
        shown.append(
            {**_episode_json(row), "trace": _stored_trace(row.meta), "meta": _kept_meta(row.meta)}
        )
    payload = {
        "run_id": run_id,
        "run_name": name,
        **_note_key(manifest),
        "event": event,
        "episodes": [
            {**_episode_json(row), "meta": dict(row.meta) if isinstance(row.meta, Mapping) else {}}
            for row in full.itertuples(index=False)
        ],
        "reproduce": {
            "module": module,
            "function": fn,
            "config": dict(first["config"]),
            "seed": int(first["seed"]),
        },
    }
    if isinstance(import_path, str) and ":" in import_path:
        reproduce = cast("Mapping[str, Any]", payload["reproduce"])
        try_line, try_first = _inspect_try_line(store, run_id, module, fn, reproduce, typed)
        replay = None
    else:
        replay = _no_replay(st, run_id, first["meta"])
    return InspectResult(
        verdict="ok",
        sentence=sentence,
        payload=payload,
        next=() if try_line is None else (try_line,),
        rows=tuple(shown),
        provenance=provenance,
        reproduce=cast("Mapping[str, Any]", payload["reproduce"]),
        observation_cap=_observation_cap(manifest),
        errors=tuple(errors.items()),
        try_line=try_line,
        try_first=try_first,
        replay=replay,
    )


#: What stands where a run's replay would, when it records no rollout to import: one another tool
#: wrote from records of its own, or one swept from Python with a function that has no path.
NO_REPLAY = "none: this run records no rollout to import"


def _no_replay(st: Store, run_id: str, meta: Any) -> tuple[tuple[str, str], ...]:
    """The lines in place of a replay. An episode a tool made from a transcript of its own says
    where that is in ``meta``, and the run says in ``produced_by`` the folder it was read from."""
    lines = [("replay", NO_REPLAY)]
    transcript = meta.get("transcript") if isinstance(meta, Mapping) else None
    if isinstance(transcript, str) and transcript:
        made = st.manifest_extras(run_id).get("produced_by")
        made = made if isinstance(made, Mapping) else {}
        sources = made.get("from")
        folders = [
            source["folder"]
            for source in (sources if isinstance(sources, list) else [])
            if isinstance(source, Mapping) and isinstance(source.get("folder"), str)
        ]
        where = ""
        if len(folders) == 1:
            tool = made.get("tool") or "another tool"
            where = f" in {folders[0]}, the folder {tool} made this run from"
        lines.append(("opened at", _look.cut(f"{transcript}{where}")))
    return tuple(lines)


def _inspect_try_line(
    store: Any,
    run_id: str,
    module: str,
    function: str,
    reproduce: Mapping[str, Any],
    typed: Sequence[str],
) -> tuple[str, str | None]:
    """``sweep --try`` for the episode ``inspect`` shows: the spec the run was swept from by its
    path from this folder when it is not the default one here, the run's own target, the episode's
    config and seed, and the store when one was typed. No ``--yes``: a person at a terminal
    answers the question. With it, what has to be done first for the line to run from this folder,
    or None. A run that recorded no target gets no such line."""
    spec_path, first = _swept_spec_here(store.root, run_id)
    if first is None:
        first = _module_first(module, os.path.dirname(os.path.abspath(spec_path or DEFAULT_SPEC)))
    options = [
        *_look.option("--target", f"{module}:{function}"),
        "--config",
        case_json(reproduce["config"]),
        "--seed",
        str(reproduce["seed"]),
        *_look.typed_store(list(typed)),
    ]
    spec = None if spec_path == DEFAULT_SPEC else spec_path
    return _sweep_command(spec, options, "--try"), first


def _swept_spec_here(root: Path, run_id: str) -> tuple[str | None, str | None]:
    """The spec file a run was swept from by its path from this folder, and what to do first when
    it is not found. A run records the file's name and digest, not its folder: the file is looked
    for here and then beside the store, one with the recorded digest before one that has only the
    name, which was edited since."""
    name, digest = _swept_spec(Store(root), run_id)
    if name is None:
        return None, None
    places = (Path(name), Path(os.path.relpath(root.resolve().parent)) / name)
    same = [place for place in places if digest is not None and _sha256_of(place) == digest]
    found = same or [place for place in places if place.is_file()]
    if found:
        return found[0].as_posix(), None
    return name, (
        f"go to the folder that holds {name}: the spec this run was swept from is not here or "
        "beside the store"
    )


def _sha256_of(file: Path) -> str | None:
    """A file's SHA-256, or None when there is no such file to read."""
    import hashlib

    try:
        return hashlib.sha256(file.read_bytes()).hexdigest()
    except OSError:
        return None


def _module_first(module: str, folder: str) -> str | None:
    """What to do first when the target's module is not found with ``folder``, the spec's, first on
    Python's import path, as a sweep has it; None when it is found. Only its top package is looked
    for, since finding a module inside one would import it. A run records the module's name and
    digest, not its folder, so the folder is the reader's to name."""
    top = module.split(".", 1)[0]
    with _folder_first(folder):
        importlib.invalidate_caches()
        try:
            found = importlib.util.find_spec(top) is not None
        except (ImportError, ValueError):
            found = False
    if found:
        return None
    return f"put the folder that holds {top} on PYTHONPATH: Python does not find that module here"


def _swept_spec_name(st: Store, run_id: str) -> str | None:
    """The name of the spec file a run was swept from, without its folder, or None."""
    return _swept_spec(st, run_id)[0]


def _swept_spec(st: Store, run_id: str) -> tuple[str | None, str | None]:
    """The name of the spec file a run was swept from and its SHA-256, as its manifest's
    ``produced_by`` records them (the file name, without its folder), or None for what it does
    not record."""
    try:
        made = st.manifest_extras(run_id).get("produced_by")
    except StoreError:
        return None, None
    listed = made.get("from") if isinstance(made, Mapping) else None
    # ``from`` lists the spec file first and the target's module last; a run made from no spec
    # file lists the module alone.
    if not isinstance(listed, list) or len(listed) < 2 or not isinstance(listed[0], Mapping):
        return None, None
    name, digest = listed[0].get("name"), listed[0].get("sha256")
    if not isinstance(name, str) or not name:
        return None, None
    return name, digest if isinstance(digest, str) else None


# ---------- paired ----------


@_operation
def paired(
    store: Any, declaration: str | Path, *, cap_check: bool = False, _notes: list[str]
) -> PairedResult:
    """A declaration's paired replay: the assertion that its arms were the same request
    replayed, the analysis, the windows, the cost and the replicates, as files to write; with
    ``cap_check``, whether the recorded input tokens are under the declared cap."""
    store = _opened(store)
    decl = _by_id(Declaration.from_toml(str(declaration)), _index(store))
    st = Store(store.root)
    if cap_check:
        report = paired_cost(st, decl, phases={s.name: s.arms for s in decl.sweeps})
        n = _look.fmt_count
        tokens = _look.counted(report.input_tokens, "input token")
        if report.token_cap is None:
            verdict, sentence = "under cap", f"{tokens} recorded; no cap declared"
        elif report.cap_reached:
            verdict = "at cap"
            sentence = f"{tokens} recorded, at or above the cap of {n(report.token_cap)}"
        else:
            verdict = "under cap"
            sentence = f"{tokens} recorded, under the cap of {n(report.token_cap)}"
        details = [
            ("output tokens", n(report.output_tokens)),
            ("request spans with usage", n(report.recorded_spans)),
            ("request spans without", n(report.unrecorded_spans)),
        ]
        if report.dollars is not None:
            details.append(("dollars", _look.fmt_dollars(float(report.dollars))))
        return PairedResult(
            verdict=verdict,
            sentence=sentence,
            payload=_cost_block(decl, report),
            details=tuple(details),
            cap_reached=bool(report.cap_reached),
        )
    bundle = _bundle(st, decl)
    total = bundle.assertion.counts["total"]
    if total["eligible"] == 0:
        causes = ", ".join(f"{cause} {n}" for cause, n in total["by_cause"].items() if n)
        raise refusal(
            f"no eligible pairs: of {total['keys']} keys {total['matched']} matched and none was "
            f"eligible ({causes or 'nothing to pair'}); there is nothing to analyse, and nothing "
            "was written"
        )
    sentence = f"{_look.counted(len(bundle.artifacts), 'file')}, written nowhere"
    return PairedResult(
        verdict="ok",
        sentence=sentence,
        payload=bundle.payload,
        artifacts={name: _artifact_text(artifact) for name, artifact in bundle.artifacts.items()},
        default_out=f"./prove-paired-{decl.digest[:12]}",
    )


# ---------- setup ----------

_TEMPLATE = """\
# A sweep spec for poisson-prove: what to run, over which conditions, how many times each.
# Set the target to your rollout and the axes to what you vary, then sweep it with
# poisson-prove sweep (naming this file when it is not ./prove.toml).

# The rollout, a function (cfg, seed) -> Episode, as an import path; --target wins over it.
{target}
# The name the runs go by, and the unit their times are counted in.
target_id = "my-agent"
t_unit = "steps"
# Episodes per condition.
replicates = 194

# Every combination of the axes' values is one condition.
[axes.task_id]
type = "categorical"
values = ["search", "refund"]

[axes.temperature]
type = "continuous"
values = [0.0, 0.7]

# The outcomes your rollout returns that count against it (failures) and for it (successes).
# With them a comparison compares exactly these and says "worse" and "safer"; without them it
# says "higher" and "lower". Name your own outcomes and remove the comment marks.
# [declare]
# failures = ["error", "timeout"]
# successes = ["resolved"]
"""


@_operation
def init(
    path: str | Path | None = None,
    *,
    example: bool = False,
    target: str | None = None,
    force: bool = False,
    typed: Sequence[str] = (),
    _notes: list[str],
) -> WrittenFiles:
    """Write one sweep spec and nothing else: the keyless quickstart with ``example``, else the
    template, its target filled with ``target`` or left a commented line. Asks nothing."""
    from importlib import resources

    given = path is not None
    if example and target is not None:
        raise refusal(
            "--example writes the quickstart with its own target; --target fills the template",
            [
                f"{COMMAND} init --example",
                join([COMMAND, "init", *_look.option("--target", target)]),
            ],
            usage=True,
        )
    out = Path(DEFAULT_SPEC if path is None else path)
    if out.exists() and not out.is_file():
        raise refusal(f"{out} exists and is not a file; init writes a file")
    if out.exists() and not force:
        raise refusal(
            f"{out} exists; init replaces it only with --force",
            [join([COMMAND, *typed, "--force"])],
        )
    if not out.parent.is_dir():
        raise refusal(f"no folder {out.parent} to write {out.name} into")
    if example:
        data = (resources.files("poisson_prove.examples") / "quickstart.toml").read_bytes()
        doc = tomllib.loads(data.decode("utf-8"))
        cells = math.prod(len(axis["values"]) for axis in doc["axes"].values())
        about = (
            f"a sweep of the keyless mock agent, {_look.fmt_count(cells)} conditions x "
            f"{_look.fmt_count(doc['replicates'])} replicates"
        )
    else:
        line = (
            f"target = {json.dumps(target)}"
            if target is not None
            else '# target = "pkg.module:rollout"'
        )
        data = _TEMPLATE.format(target=line).encode("utf-8")
        about = (
            "a template; set its axes to what you vary"
            if target is not None
            else "a template; set its target to your rollout and its axes to what you vary"
        )
    out.write_bytes(data)
    nexts: list[str] = []
    if example or target is not None:
        default = not given or Path(str(path)) == Path(DEFAULT_SPEC)
        nexts.append(_sweep_command(None if default else str(out), []))
    return WrittenFiles(
        verdict="ok",
        sentence=f"wrote {out}: {about}",
        payload={"wrote": [str(out)]},
        next=tuple(nexts),
        paths=(str(out),),
    )


#: The setup a person's own coding agent follows: the skill's folder, the two places the
#: agents read skills from, and the prompt the person gives their agent.
AGENT_SKILL = "poisson-prove-setup"
AGENT_FOLDERS = (f".agents/skills/{AGENT_SKILL}", f".claude/skills/{AGENT_SKILL}")
AGENT_PROMPT = (
    f"Use the {AGENT_SKILL} skill in this repository: set Poisson Prove up for me to review, "
    "then stop."
)
_VERSION_LINE = "  poisson-tool-version: "


def _agent_skill() -> str:
    """The packaged skill with this version filled in: the only line that differs from the
    template."""
    from importlib import resources

    from poisson_prove import __version__

    template = (resources.files("poisson_prove") / "skills" / AGENT_SKILL / "SKILL.md").read_text(
        encoding="utf-8"
    )
    lines = template.split("\n")
    (at,) = [i for i, line in enumerate(lines) if line.startswith(_VERSION_LINE)]
    lines[at] = f"{_VERSION_LINE}{json.dumps(__version__)}"
    return "\n".join(lines)


@_operation
def init_agent(
    repo: str | Path | None = None,
    *,
    force: bool = False,
    write: bool = True,
    typed: Sequence[str] = (),
    _notes: list[str],
) -> WrittenFiles:
    """Write the setup a person's own coding agent follows: the skill and the prompt, in each of
    the two folders the agents read skills from, and nothing else. ``repo`` is the folder as
    given (the current one by default; no root is looked for). An existing file of the four is
    refused unless ``force``, which replaces those four only; with ``write`` false nothing is
    written and the skill is the result's ``text``."""
    skill = _agent_skill()
    folder = Path("." if repo is None else repo)
    if repo is not None and (str(repo) == "" or not folder.is_dir()):
        why = "is not a folder" if folder.exists() else "does not exist"
        raise refusal(f'--repo "{repo}" {why}; the setup is written into a folder')
    files = [
        (f"{where}/{name}", text)
        for where in AGENT_FOLDERS
        for name, text in (("SKILL.md", skill), ("prompt.txt", AGENT_PROMPT + "\n"))
    ]
    shown = [rel if repo is None else str(Path(str(repo)) / rel) for rel, _ in files]
    sentence = f"wrote the setup for your coding agent ({_look.fmt_count(len(files))} files)"
    nexts = ("give your coding agent the prompt above, then review what it wrote",)
    if not write:
        return WrittenFiles(
            verdict="ok",
            sentence="the setup for your coding agent, printed; nothing was written",
            payload={"wrote": [], "prompt": AGENT_PROMPT},
            next=nexts,
            text=skill,
        )
    # Every path is checked before anything is written: a file standing where a folder must be,
    # or a folder where a file must be, is refused, so a refusal leaves nothing half written.
    for rel, _ in files:
        parts = Path(rel).parts
        for depth in range(1, len(parts)):
            above = folder.joinpath(*parts[:depth])
            if above.exists() and not above.is_dir():
                raise refusal(f"{Path(*parts[:depth])} is a file; the setup needs a folder there")
        if (folder / rel).is_dir():
            raise refusal(f"{rel} is a folder; the setup writes a file there")
    existing = [rel for rel, _ in files if (folder / rel).exists() or (folder / rel).is_symlink()]
    if existing and not force:
        raise refusal(
            f"{_join_words(existing)} already {'exists' if len(existing) == 1 else 'exist'}; "
            "init --agent replaces them only with --force",
            [join([COMMAND, *typed, "--force"])],
        )
    for rel, text in files:
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written beside and moved into place: a link standing there is replaced, never written
        # through to the file it points at.
        staged = path.with_name(f".{path.name}.poisson-prove-new")
        staged.write_text(text, encoding="utf-8")
        os.replace(staged, path)
    return WrittenFiles(
        verdict="ok",
        sentence=sentence,
        payload={"wrote": shown, "prompt": AGENT_PROMPT},
        next=nexts,
        paths=tuple(shown),
    )


#: The demo agent ``init --demo`` writes, a support bot that needs no key, and the two files a
#: coding agent would write for it, which ``--with-setup`` adds. Each is written as the package
#: ships it, under ``poisson_prove/demo/``.
DEMO_FILES = ("support_bot.py", "prompts.py", "demo.md")
DEMO_SETUP_FILES = ("prove_rollout.py", "prove.toml")


@_operation
def init_demo(
    repo: str | Path | None = None,
    *,
    with_setup: bool = False,
    force: bool = False,
    typed: Sequence[str] = (),
    _notes: list[str],
) -> WrittenFiles:
    """Write the demo agent into ``repo`` (the current folder by default; made when missing):
    the bot, its prompt and ``demo.md``, and with ``with_setup`` the rollout and the sweep spec a
    coding agent would write for it. An existing file of those is refused unless ``force``, which
    replaces those files only; but where the demo's own files are all there as the package ships
    them, ``with_setup`` adds its two beside them. Each file is written whole or not at all."""
    from importlib import resources

    names = DEMO_FILES + (DEMO_SETUP_FILES if with_setup else ())
    folder = Path("." if repo is None else repo)
    if repo is not None:
        if str(repo) == "":
            raise refusal('--repo "" is not a folder; the demo is written into a folder')
        for at in (folder, *folder.parents):
            if at.exists() and not at.is_dir():
                raise refusal(f'--repo "{repo}" is not a folder; the demo is written into a folder')

    def shown_as(name: str) -> str:
        return name if repo is None else str(Path(str(repo)) / name)

    # Every name is checked before anything is written, so a refusal leaves nothing behind.
    folders = [n for n in names if (folder / n).is_dir() and not (folder / n).is_symlink()]
    if folders:
        raise refusal(
            f"{_join_words([shown_as(n) for n in folders])} "
            f"{'is a folder' if len(folders) == 1 else 'are folders'}; "
            "the demo writes a file there"
        )
    source = resources.files("poisson_prove") / "demo"
    files = [(name, (source / name).read_bytes()) for name in names]
    existing = [name for name in names if (folder / name).exists() or (folder / name).is_symlink()]
    beside = tuple(existing) == DEMO_FILES and with_setup and not force
    if beside and all(_holds(folder / name, data) for name, data in files if name in existing):
        # What ``init --demo`` wrote and nobody has changed since: only the setup is missing.
        existing, files = [], [(name, data) for name, data in files if name in DEMO_SETUP_FILES]
    if existing and not force:
        raise refusal(
            f"{_join_words([shown_as(n) for n in existing])} already "
            f"{'exists' if len(existing) == 1 else 'exist'}; "
            f"init --demo replaces {'it' if len(existing) == 1 else 'them'} only with --force",
            [join([COMMAND, *typed, "--force"])],
        )
    # The folders this call makes, deepest first, so that an interrupt before any file is in
    # place can take them away again and leave nothing behind.
    made = [at for at in (folder, *folder.parents) if not at.exists()]
    folder.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, data in files:
        path = folder / name
        # Written beside and moved into place: a file is there whole or not at all, and a link
        # standing at the name is replaced, never written through to the file it points at.
        staged = path.with_name(f".{name}.poisson-prove-new")
        try:
            staged.write_bytes(data)
            os.replace(staged, path)
        except KeyboardInterrupt as exc:
            if not written:
                staged.unlink(missing_ok=True)
                for at in made:
                    with contextlib.suppress(OSError):
                        at.rmdir()
                raise
            left = [shown_as(n) for n, _ in files if n not in written]
            raise Interrupted(
                f"interrupted: wrote {_join_words([shown_as(n) for n in written])}, "
                f"not {_join_words(left)}",
                [join([COMMAND, *typed, *(() if force else ("--force",))])],
            ) from exc
        finally:
            staged.unlink(missing_ok=True)
        written.append(name)
    shown = [shown_as(name) for name in written]
    into = [] if repo is None else _look.option("--repo", str(repo))
    if with_setup:
        spec = shown_as(DEFAULT_SPEC)
        nexts = [_sweep_command(None if repo is None else spec, [])]
    else:
        nexts = [join([COMMAND, "init", "--agent", *into])]
    return WrittenFiles(
        verdict="ok",
        sentence=(
            "wrote the demo agent, a support bot that needs no key "
            f"({_look.fmt_count(len(names))} files)"
            if len(written) == len(names)
            else "wrote the two files that set Prove up on the demo agent, whose own files are here"
        ),
        payload={"wrote": shown},
        next=tuple(nexts),
        paths=tuple(shown),
    )


def _holds(path: Path, data: bytes) -> bool:
    """Whether ``path`` is a file, not a link to one, that holds ``data`` and nothing else."""
    try:
        return not path.is_symlink() and path.read_bytes() == data
    except OSError:
        return False


def _join_words(items: Sequence[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


@_operation
def read_spec(path: str | Path, *, _notes: list[str]) -> Spec:
    """A sweep spec, read strictly: an unknown key or table is refused, naming the file, the
    line and the nearest known key."""
    return Spec(spec=SweepSpec.load(Path(path)), path=str(path))


# ---------- sweeps ----------


#: How long the check lets the target's import take.
IMPORT_LIMIT_S = 30
_ERRORS_LOG = Path("~") / ".cache" / "poisson-prove" / "errors.log"

#: The check's import, run in a process of its own with this interpreter, this environment and this
#: import path, the spec's folder first. Its first act is an audit hook that refuses every lookup,
#: connection or send to a host other than loopback (Prove imports no network module: the hook
#: reads the events Python raises before it touches the network); the hook stays on until the
#: process ends. The module is imported on the process's main thread, as a real sweep imports it,
#: with no byte code written; the target is looked up and its signature read, never called; the
#: answer goes to a file, and the process ends at once, so nothing the import left running reaches
#: the network after it. A Modal target is only found (``_find``): the packages its module sits in
#: are imported, as finding it imports them, and the module itself is not. Standard library only.
_CHECK_IMPORT = r"""
import ipaddress, json, os, sys

_ATTEMPTS = []


class NetworkBlocked(OSError):
    pass


def _text(value):
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("ascii", "replace")
    return value


def _loopback(host):
    if host is None:
        return True
    host = str(_text(host)).strip("[]")
    if host == "" or host.lower().rstrip(".") == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_unspecified


def _hook(event, args):
    if not event.startswith("socket."):
        return
    if event == "socket.getaddrinfo":
        host, port = args[0], args[1]
    elif event in ("socket.gethostbyname", "socket.gethostbyaddr"):
        host, port = args[0], None
    elif event == "socket.getnameinfo":
        host, port = args[0][0], args[0][1]
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if not isinstance(address, tuple) or not address:
            return
        host, port = address[0], address[1] if len(address) > 1 else None
    else:
        return
    if _loopback(host):
        return
    where = str(_text(host)) if port is None else str(_text(host)) + ":" + str(_text(port))
    _ATTEMPTS.append(where)
    raise NetworkBlocked("the check does not allow a connection to " + where)


sys.addaudithook(_hook)
sys.dont_write_bytecode = True
_out, _folder, _module, _attr, _path, _find = json.loads(sys.argv[1])
_others = [p for p in _path if p != _folder]
# Prove's own part first, with the spec's folder last on the path: a file in it named like a module
# of the standard library is not taken for one.
sys.path[:] = [*(p for p in _others if p), _folder]
from poisson_prove import _fresh

_fresh.run_from_source()
sys.path[:] = [_folder, *_others]
_result = {"attempts": _ATTEMPTS}


def _failed(exc):
    import traceback

    _result["error"] = [type(exc).__name__, str(exc), "".join(traceback.format_exception(exc))]


def _origin(spec):
    origin = getattr(spec, "origin", None)
    return origin if isinstance(origin, str) else None


def _found():
    # Only looked for: the packages the module sits in are imported, the module itself is not.
    # An ImportError is the module not being found here.
    try:
        import importlib.util

        _result["origin"] = _origin(importlib.util.find_spec(_module))
    except ImportError:
        pass
    except BaseException as exc:
        _failed(exc)


def _imported():
    try:
        import importlib

        module = importlib.import_module(_module)
    except BaseException as exc:
        _failed(exc)
        return
    _result["origin"] = _origin(getattr(module, "__spec__", None))
    try:
        target = getattr(module, _attr, None)
    except BaseException as exc:
        _failed(exc)
        return
    import inspect

    _result["callable"] = callable(target)
    _result["callables"] = sorted(
        name for name, value in vars(module).items()
        if not name.startswith("_")
        and callable(value)
        and getattr(value, "__module__", None) == module.__name__
    )
    # Of a decorated function, what it wraps and what is called: Prove's ``_signature`` picks.
    for name, follow in (("wrapped", True), ("called", False)):
        try:
            found = inspect.signature(target, follow_wrapped=follow).parameters.values()
            _result[name] = [[p.name, p.kind.name, p.default is not p.empty] for p in found]
        except (TypeError, ValueError):
            _result[name] = None
        except BaseException as exc:
            _failed(exc)
            return


_found() if _find else _imported()
with open(_out, "w", encoding="utf-8") as fh:
    json.dump({**_result, "attempts": list(_ATTEMPTS)}, fh)
os._exit(0)
"""


def _python_words(kind: str, words: str) -> str:
    """An exception as ``Type: its words``, its words starting lower case as Prove's do."""
    words = _look.one_line(words)
    if words[:1].isupper() and words[1:2].islower():
        words = words[0].lower() + words[1:]
    return f"{kind}: {words}" if words else kind


def _log_traceback(
    text: str, typed: Sequence[str], passed: _passed.Passed = _passed.NOTHING
) -> None:
    """A traceback the person is not shown, appended to the errors log, without the values a cloud
    sweep passes."""
    text = passed.mask(text)
    try:
        path = _ERRORS_LOG.expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            fh.write(f"{stamp}  {join([COMMAND, *typed])}\n{text.rstrip()}\n\n")
    except Exception:  # noqa: BLE001 - the log is best effort; the refusal is not
        pass


def _end(proc: subprocess.Popen[bytes]) -> None:
    """The check's process ended, with everything it started in its group."""
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        pass
    _session.reap(proc)


def _import_raised(
    target: str, kind: str, words: str, trace: str, typed: Sequence[str], passed: _passed.Passed
) -> Refusal:
    """The refusal of a target whose import raised, in the check's process or in the sweep's own;
    the traceback goes to the errors log."""
    _log_traceback(trace, typed, passed)
    said = _look.visible(_python_words(passed.mask(kind), passed.mask(words)))
    return refusal(
        f'the target "{target}" could not be imported ({said})',
        [f"the traceback is in {_ERRORS_LOG}"],
    )


def _run_check(
    target: str,
    module_name: str,
    attr: str,
    folder: str,
    typed: Sequence[str],
    *,
    find: bool,
    passed: _passed.Passed = _passed.NOTHING,
) -> dict[str, Any]:
    """The check (``_CHECK_IMPORT``) run in a process of its own, its answer read back: a refusal
    for an import that took too long, ended the process, tried to connect or raised. This
    process's import path and modules are untouched. The import has all of this machine's
    variables, so what it says is shown without the values of ``passed``."""
    with tempfile.TemporaryDirectory(prefix="poisson-prove-check-") as scratch:
        out, err = Path(scratch) / "result.json", Path(scratch) / "stderr.txt"
        request = json.dumps([str(out), folder, module_name, attr, list(sys.path), find])
        with err.open("wb") as stderr:
            proc = _session.start(
                [sys.executable, "-B", "-c", _CHECK_IMPORT, request],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr,
            )
            try:
                proc.wait(IMPORT_LIMIT_S)
            except subprocess.TimeoutExpired:
                _end(proc)
                raise refusal(
                    f"importing the target took over {IMPORT_LIMIT_S} s",
                    [f"move slow work out of what importing {module_name} runs, into the rollout"],
                ) from None
            finally:
                _end(proc)
        if not out.is_file():
            _log_traceback(err.read_text(encoding="utf-8", errors="replace"), typed, passed)
            raise refusal(
                f'the target "{target}" could not be imported: its import ended the process '
                f"(exit {proc.returncode})",
                [f"the details are in {_ERRORS_LOG}"],
            )
        answer: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    if answer["attempts"]:
        raise refusal(
            f"importing the target tried to connect to {passed.mask(answer['attempts'][0])}; the "
            "check does not allow it",
            [
                f"move the client's creation into the rollout, so importing {module_name} "
                "connects to nothing"
            ],
        )
    if "error" in answer:
        kind, words, trace = answer["error"]
        raise _import_raised(target, kind, words, trace, typed, passed)
    return answer


def _checked_import(
    target: str,
    module_name: str,
    attr: str,
    folder: str,
    typed: Sequence[str],
    passed: _passed.Passed,
) -> tuple[list[_signature.Param] | None, str | None]:
    """The check's import of the target, in a process of its own (``_run_check``): every way it
    fails is a refusal; when it passes, the target's parameters (None when they cannot be read)
    and the source its module was loaded from. The rollout is never called."""
    answer = _run_check(target, module_name, attr, folder, typed, find=False, passed=passed)
    if not answer["callable"]:
        has = passed.mask(", ".join(answer["callables"])) or "none"
        raise refusal(
            f'"{module_name}" has no callable "{attr}"; it has {has}',
            [f"set target to one of them, as {module_name}:NAME, in the sweep spec"],
        )
    origin = answer.get("origin")
    wrapped, called = (
        None if answer[name] is None else [_signature.Param(*param) for param in answer[name]]
        for name in ("wrapped", "called")
    )
    return _signature.seen(wrapped, called), origin


def _origin_here(module_name: str) -> str | None:
    """Where ``module_name`` is found in this process, for a module already imported here or a
    top-level one, which finding imports nothing of; None when it is not found."""
    try:
        found = importlib.util.find_spec(module_name)
    except (ImportError, ValueError):
        return None
    origin = None if found is None else found.origin
    return origin if isinstance(origin, str) else None


def _target_line(
    target: str,
    params: Sequence[_signature.Param] | None,
    backend: str,
    passed: _passed.Passed = _passed.NOTHING,
) -> str:
    """The plan's ``target`` line: the import path, and what was found where it was imported."""
    if backend == "modal":
        return f"target  {target}"
    if params is None:
        return f"target  {target} (imports)"
    if _signature.named_so(params):
        return f"target  {target} (imports, takes cfg and seed)"
    takes = passed.mask(_signature.shown(params))
    return f"target  {target} (imports; takes {takes}, given cfg and seed in that order)"


@contextmanager
def _folder_first(folder: str) -> Iterator[None]:
    """``folder`` first on Python's import path for the block, then taken off again."""
    if sys.path and sys.path[0] == folder:
        yield
        return
    sys.path.insert(0, folder)
    try:
        yield
    finally:
        if folder in sys.path:
            sys.path.remove(folder)


def _resolve_target(
    target: str,
    *,
    folder: str,
    checked: bool,
    typed: Sequence[str],
    passed: _passed.Passed = _passed.NOTHING,
) -> tuple[Any, list[_signature.Param] | None, str | None]:
    """The rollout at ``target``, its parameters and the source its module was loaded from. A
    sweep imports it here (the spec's folder is first on the path while it plans and runs); the
    check (``sweep --dry-run``) imports it in a process of its own instead (``_checked_import``)
    and returns no rollout: it is never called. Both refuse a target that a rollout's call does
    not fit. What either import says is shown and logged without the values of ``passed``, the
    variables a cloud sweep sends."""
    try:
        module_name, attr = split_import_path(target)
    except ValueError as exc:
        raise refusal(f'cannot resolve --target "{target}": {exc}') from exc
    if checked:
        params, origin = _checked_import(target, module_name, attr, folder, typed, passed)
        _fits_the_call(params, passed)
        return None, params, origin
    # A process that has swept before holds the modules that sweep imported: another folder's are
    # forgotten, and the ones loaded from the spec's folder are imported again when one of them
    # has changed on disk. Python's compiled copies of them are not asked.
    _fresh.run_from_source()
    _fresh.forget_others(folder)
    _fresh.forget_edited(folder)
    try:
        importlib.import_module(module_name)
        try:
            fn = _resolve_import(target)
        except AttributeError as exc:
            said = passed.mask(str(exc))
            raise refusal(f'cannot resolve --target "{target}": {said}') from exc
    except (Refusal, KeyboardInterrupt, SystemExit):
        # A person's stop, and a target that ends the process: neither is the import failing.
        raise
    except BaseException as exc:  # noqa: BLE001 - whatever else it raises, as in the check
        trace = "".join(traceback.format_exception(exc))
        raise _import_raised(target, type(exc).__name__, str(exc), trace, typed, passed) from exc
    finally:
        _fresh.remember(folder)
    params = _signature.seen(_signature.of(fn), _signature.of(fn, follow_wrapped=False))
    _fits_the_call(params, passed)
    return fn, params, _origin_here(module_name)


def _fits_the_call(
    params: Sequence[_signature.Param] | None, passed: _passed.Passed = _passed.NOTHING
) -> None:
    """Refuse a target that ``rollout(cfg, seed)`` cannot call: every rollout would fail alike."""
    if params is not None and not _signature.takes_cfg_and_seed(params):
        shown = passed.mask(_signature.shown(params))
        raise refusal(
            f"the target takes {shown}; a rollout takes (cfg, seed)",
            [
                "write it as def rollout(cfg, seed) -> Episode; the rollout contract: "
                f"{YOUR_AGENT_PAGE}#the-rollout-contract"
            ],
        )


def _find_modal_target(target: str, *, folder: str, typed: Sequence[str]) -> str | None:
    """Where a Modal target's module is found on this machine, for the plan's ``target_file`` and
    ``produced_by``; its module is imported only in the container. Finding a module in a package
    imports the package (for ``pkg.agent:rollout``, ``pkg/__init__.py``), so that is done by the
    check, in a process of its own, for a sweep and a dry run alike: what the package's import
    raises, prints, connects to or takes too long over is refused as a local target's import is,
    in the same words. An ``ImportError`` there is the package not being found here, which the
    container may still import. A top-level module is only looked for, which imports nothing."""
    try:
        module_name = split_import_path(target)[0]
    except ValueError:
        return None
    if "." not in module_name:
        # What an earlier sweep in this process imported is what would be found, and sent.
        _fresh.forget_others(folder)
        return _origin_here(module_name)
    return _run_check(target, module_name, "", folder, typed, find=True).get("origin")


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _missing_instrumentors(spec: SweepSpec) -> tuple[str, ...]:
    """The ``[capture].instrument`` names no installed package provides, in the spec's order."""
    if spec.capture is None or not spec.capture.instrument:
        return ()
    try:
        installed = {ep.name for ep in entry_points(group=INSTRUMENTOR_GROUP)}
    except Exception:  # noqa: BLE001 - an unreadable environment names nothing
        return ()
    return tuple(name for name in spec.capture.instrument if name not in installed)


def _capture_needs_extra(spec: SweepSpec, backend: str) -> bool:
    """Whether a sweep on this machine of a spec with ``[capture]`` records no span at all, the
    "agent" extra not being installed."""
    return backend == "local" and spec.capture is not None and not _has_module("opentelemetry.sdk")


def _missing_line(missing: Sequence[str], extra: bool) -> str:
    """The plan's ``capture`` line when an instrumentor the spec names is not installed, or, with
    ``extra``, when the "agent" extra is not."""
    names = ", ".join(f'"{name}"' for name in missing)
    if extra:
        named = f" and {names}" if names else ""
        return (
            f'capture  not installed here: the "agent" extra{named}, so the sweep records no '
            f"spans; the extra is {EXTRA_HINTS['agent']}"
        )
    return f"capture  not installed here: {names}, so the sweep records no spans from it"


def _outcomes_line(spec: SweepSpec) -> str:
    """The plan's ``outcomes`` line: each failure and each success, then the other outcomes."""
    declared = spec.declare
    outcomes = tuple(declared.outcomes) if declared is not None else ()
    failures = tuple(declared.failures) if declared is not None else ()
    successes = tuple(declared.successes) if declared is not None else ()
    if not failures and not successes:
        named = f"{_look.listed(outcomes)}; " if outcomes else ""
        return f"outcomes  {named}none declared a failure or a success"
    parts = [
        f"{label}: {_look.listed(names)}"
        for label, names in (
            ("failures", failures),
            ("successes", successes),
            ("neither", tuple(o for o in outcomes if o not in failures + successes)),
        )
        if names
    ]
    return "outcomes  " + "; ".join(parts)


def _setup_notes(spec: SweepSpec) -> list[str]:
    """The check's notes on a setup that passes: no kinds declared, and axes that vary nothing."""
    notes = []
    declared = spec.declare
    if declared is None or not (declared.failures or declared.successes):
        notes.append(
            'no outcome is declared a failure or a success, so comparisons will say "higher" '
            'and "lower", not "worse" and "safer"'
        )
    for name in spec.axis_types:
        values = {json.dumps(config.get(name), sort_keys=True) for config in spec.configs}
        if len(values) == 1:
            notes.append(f'the axis "{name}" has one value, so it varies nothing')
    if len(spec.configs) == 1:
        notes.append("no axis varies, so the sweep runs one condition")
    return notes


def _require_extra(name: str) -> None:
    try:
        found = importlib.util.find_spec("burla" if name == "cloud" else name) is not None
    except (ImportError, ValueError):
        found = False
    if not found and name == "cloud":
        raise refusal("the cloud extra is not installed", [EXTRA_HINTS[name]])
    if not found:
        raise refusal(
            f'the {name} backend needs the "{name}" extra, which is not installed',
            [EXTRA_HINTS[name]],
        )


def _modal_config(o: Mapping[str, Any], spec_path: Path, target_path: str) -> tuple[Any, Any]:
    with spec_path.open("rb") as fh:
        data = tomllib.load(fh)
    table = data.get("modal", {})
    if not isinstance(table, Mapping):
        raise refusal(f"[modal] in {spec_path} must be a table")
    sections = {k: v for k, v in table.items() if isinstance(v, Mapping)}
    scalars = {k: v for k, v in table.items() if not isinstance(v, Mapping)}
    image_name = o.get("image") or "image"
    image_table = sections.get(image_name)
    if image_table is None:
        if image_name != "image":
            raise refusal(f"no [modal.{image_name}] table in {spec_path}")
        image_table = {}
    try:
        image = _modal.ImageSpec(**image_table)
    except (TypeError, ValueError) as exc:
        raise refusal(f"[modal.{image_name}]: {exc}") from exc
    wrong = _modal.wrong_types(scalars)
    if wrong:
        raise refusal(f"[modal]: {wrong}")
    try:
        options = _modal.ModalOptions(**scalars)
        # A value out of range is refused here, while the sweep is planned, and not when it
        # starts: a dry run that passes means the sweep will start.
        _modal._validate_options(options)  # noqa: SLF001
    except (TypeError, ValueError, ExecutorError) as exc:
        raise refusal(f"[modal]: {exc}") from exc
    overrides = {
        name: o.get(key)
        for name, key in (
            ("concurrency", "concurrency"),
            ("infra_retries", "infra_retries"),
            ("max_cost", "max_cost"),
            ("est_seconds_per_episode", "est_seconds"),
            ("app_name", "app_name"),
            ("batch_size", "batch_size"),
            ("episode_timeout", "episode_timeout"),
            ("max_rollouts", "max_rollouts"),
        )
        if o.get(key) is not None
    }
    options = dataclasses.replace(options, **cast("dict[str, Any]", overrides))
    try:
        # The file's values passed above, so what is out of range now came from the command line.
        _modal._validate_options(options)  # noqa: SLF001
    except ExecutorError as exc:
        raise _reason.tagged(refusal(str(exc)), "option") from exc
    try:
        target = _modal.ModalTarget(import_path=target_path, image=image)
    except ValueError as exc:
        # The image was read above, so what is wrong here is the import path.
        raise _reason.tagged(refusal(str(exc)), "target") from exc
    return target, options


def _cloud_config(o: Mapping[str, Any], spec_path: Path) -> CloudOptions:
    try:
        options = CloudOptions.from_sweep_file(spec_path)
    except (TypeError, ValueError) as exc:
        raise refusal(f"[cloud] in {spec_path}: {exc}") from exc
    try:
        overrides = {
            name: o.get(key)
            for name, key in (
                ("max_cost", "max_cost"),
                ("est_seconds_per_episode", "est_seconds"),
                ("infra_retries", "infra_retries"),
                ("episode_timeout", "episode_timeout"),
                ("max_rollouts", "max_rollouts"),
                ("batch_size", "batch_size"),
            )
            if o.get(key) is not None
        }
        return dataclasses.replace(options, **cast("dict[str, Any]", overrides))
    except (TypeError, ValueError) as exc:
        # The file's own values passed above: this one came from the command line.
        raise _reason.tagged(refusal(f"[cloud] in {spec_path}: {exc}"), "option") from exc


def _recorded_replicates_of(store: Store, resume_id: str | None) -> int | None:
    if resume_id is None:
        return None
    try:
        return _resume_replicates(store, store.manifest(resume_id))
    except StoreError:
        return None


def _recorded_max_mde(store: Store, resume_id: str | None) -> float | None:
    if resume_id is None:
        return None
    try:
        recorded = store.manifest(resume_id).environment.get("max_mde_accepted")
    except StoreError:
        return None
    return float(recorded) if isinstance(recorded, (int, float)) else None


def _cost_phrase(block: str, as_is: str = "") -> str:
    for line in block.splitlines():
        if line.startswith("Cost: "):
            return _reprinted(line, as_is)[len("Cost: ") :]
    return "no estimate"


def _reprinted(line: str, as_is: str = "") -> str:
    """A plan line the look's way; an account number is given back as it is, and so is the
    agent's part of the ``Cost:`` line, ``as_is``, which ``_cost`` has already spelled: the
    declared rate and the basis are the person's, printed as the spec writes them. The
    ``Bundle:`` line is given back as built too: its commit ids and its digest are ids, and one
    made of digits only is not a count to group with commas."""
    if line.startswith(("Account: ", "Bundle: ")):
        return line
    if as_is and line.startswith("Cost: ") and line.endswith(as_is):
        return _look.reprint(line[: -len(as_is)]) + as_is
    return _look.reprint(line)


def _plan_sentence(p: Any, block: str, as_is: str = "", *, short: str | None = None) -> str:
    """The plan's first line. On this machine the cost is ``short``, the agent's part in a few
    words; on Modal and a cloud account it is the ``Cost:`` line whole."""
    spec = p.spec
    return (
        f"{_look.counted(spec.total_rollouts(), 'rollout')} of {spec.target_id}: "
        f"{_look.counted(len(spec.configs), 'cell')} x "
        f"{_look.counted(spec.replicates, 'replicate')} on {_where_words(p.backend, block)}, "
        f"{_cost_phrase(block, as_is) if short is None else short}"
    )


def _where_words(backend: str, block: str) -> str:
    """Where the sweep runs, as the plan's sentence says it: the cloud by its own name."""
    if backend == "cloud":
        for line in block.splitlines():
            if line.startswith("Backend: cloud · "):
                return f"your {line.split(' · ')[1]} account"
    return backend


def _planned_name(idx: Index, p: Any, given: str | None) -> str:
    if p.resumed:
        return idx.name_of(p.run_id)
    if given is not None:
        return given
    return idx.computed_for(p.spec.target_id, datetime.now(UTC)) or p.run_id


def _empty_index(store: OpenedStore) -> Index:
    return Index(store.shown, [], {})


def _not_entered(path: Path) -> Path | None:
    """The outermost folder on the way to ``path``, or ``path`` itself, that this user may not
    enter; None when there is none, or when the way ends before one. What is in such a folder
    cannot be looked at, so asking about ``path`` itself raises."""
    for folder in (*reversed(path.parents), path):
        try:
            if not stat.S_ISDIR(folder.stat().st_mode):
                return None
        except PermissionError:
            # Every folder before this one was entered, so it is a link into one that is not.
            real = Path(os.path.realpath(folder))
            return folder if real == folder else _not_entered(real)
        except (OSError, ValueError):
            return None
        if not os.access(folder, os.X_OK):
            return folder
    return None


def _cannot_be_a_store(store: OpenedStore) -> str | None:
    """Why the store path can be no store, for a command that reads one and a sweep that writes one
    alike: a folder this user may not enter is in the way, this user may not list the store's own
    files, or a file is there, or above it."""
    root, shown = store.root, store.shown
    shut = _not_entered(root)
    if shut == root:
        return f"the store {shown} cannot be opened: you may not enter that folder"
    if shut is not None:
        place = _whole_place(shut)
        return f"the store {shown} cannot be reached: you may not enter the folder {place}"
    if root.is_dir():
        if not os.access(root, os.R_OK):
            why = "you may not list the files in that folder"
            return f"the store {shown} cannot be read: {why}"
        return None
    if root.exists() or root.is_symlink():
        what = "is a file, not a folder" if root.is_file() else "is not a folder"
        return f"the store path {shown} {what}"
    above = _nearest_above(root)
    if above is None or above.is_dir():
        return None
    what = "is a file, not a folder" if above.is_file() else "is not a folder"
    return f"the store path {shown} is under {_whole_place(above)}, which {what}"


def _nearest_above(root: Path) -> Path | None:
    return next((p for p in root.parents if p.exists() or p.is_symlink()), None)


def _whole_place(folder: Path) -> str:
    """A folder as a line names it: as it was typed, and the working folder by its whole path."""
    return str(folder.resolve()) if str(folder) == "." else str(folder)


def _can_hold_a_run(store: OpenedStore, typed: Sequence[str]) -> None:
    """Refuse a store path no run could be written into: a folder this user may not enter, or a
    path under one, a folder whose files this user may not list, a file, a path under a file, a
    folder this user may not create files in, or a path that is not there under a folder this
    user may not create a folder in. A sweep makes its store when it is missing and writes its
    run there before the first rollout, so each of these would stop it at its start; checked
    while the sweep is planned, the dry run, the trial call and the sweep refuse alike. Nothing
    is written to find out. Where a folder's mode does not say what this process may do
    (Windows, root), the permission checks pass and the sweep meets the folder itself."""
    root, shown = store.root, store.shown
    # The sweep as typed, with a store to name.
    nexts = [join([COMMAND, *set_option(typed, "--store", "PATH")])]
    can_create = os.W_OK | os.X_OK
    unusable = _cannot_be_a_store(store)
    if unusable is not None:
        raise refusal(unusable, nexts)
    if root.is_dir():
        if not os.access(root, can_create):
            raise refusal(
                f"the store {shown} cannot be written: you may not create files in that folder",
                nexts,
            )
        return
    above = _nearest_above(root)
    if above is not None and not os.access(above, can_create):
        raise refusal(
            f"the store {shown} cannot be made: you may not create a folder in "
            f"{_whole_place(above)}",
            nexts,
        )


def _whole_design(o: Mapping[str, Any], table: str, max_rollouts: int | None, spec: Any) -> None:
    """Refuse ``--ladder`` where the sweep file's table stops the sweep part way through its design:
    each row of a ladder is a whole one, and its command would run a part."""
    if o.get("ladder") and max_rollouts is not None:
        raise refusal(
            f"[{table}] in {spec} sets max_rollouts, which runs part of a design; each row of "
            "--ladder is a whole one"
        )


#: What the command of a ladder's row leaves out of the words typed, so that pasted it runs the
#: sweep and asks before it spends: the asking for a plan, its form, and the skipped question.
ASKED_OF_A_PLAN = ("--ladder", "--dry-run", "--json", "--yes")


def _row_command(
    typed: Sequence[str], before: str | None, own: str | None, size: float, count: int, sweeps: int
) -> str:
    """The first sweep of a ladder's row: the words as typed, at the row's own size and replicates.
    A row of two sweeps starts with a new baseline, which is paired with nothing. It is the agent as
    the earlier run called it, where that run recorded its target (``before``; ``own`` is the sweep
    file's): the target, the name and the note that were typed are the change's. The size is written
    to its last digit, since a rounded one is another design's."""
    words, dropped, target = drop_flags(typed, *ASKED_OF_A_PLAN), ["--replicates", "--max-mde"], []
    if sweeps == 2:
        dropped.append("--pair-with")
        if before is not None:
            dropped += ["--target", "--name", "--note"]
            target = [] if before == own else _look.option("--target", before)
    for option in dropped:
        words = drop_option(words, option)
    row = [*target, "--replicates", str(count), "--max-mde", repr(size)]
    return join([COMMAND, *_look.with_options(words, *row)])


def _ladder_of(
    p: Any,
    o: Mapping[str, Any],
    *,
    st: Store,
    idx: Index,
    pair_with: str | None,
    local_cap: float | None,
    modal: tuple[Any, Any] | None,
    cloud: CloudOptions | None,
    needed: int | None = None,
) -> _ladder.Ladder | None:
    """Under ``--ladder``, the ladder of the plan ``p``; ``needed`` is the count its refusal found.
    None where no row's command would run or no row could be worked out: a cap on Modal with no
    estimate refuses every sweep, and an accepted change the gate does not take has no design that
    passes it, so the search for one would not end."""
    if not o.get("ladder"):
        return None
    if p.max_mde_accepted is not None and not 0.0 < p.max_mde_accepted <= 1.0:
        return None

    def compute(rollouts: int) -> float | None:
        # A backend's estimate reads how many rollouts a plan has left, and nothing else of them.
        if modal is not None:
            grown = dataclasses.replace(p, pairs=p.pairs[:1] * rollouts)
            return _modal.estimate_cost(grown, modal[1], modal[0].image)
        if cloud is not None:
            grown = dataclasses.replace(p, pairs=p.pairs[:1] * rollouts)
            return estimate_cloud_cost(grown, cloud)
        return 0.0  # this machine adds nothing

    cap = None if local_cap is None else _ladder.Cap(local_cap)
    if modal is not None and modal[1].max_cost is not None:
        if compute(len(p.pairs)) is None:
            return None
        cap = _ladder.Cap(modal[1].max_cost)
    elif cloud is not None:
        cap = _ladder.Cap(cloud.max_cost, spent=_Ledger(cloud.ledger).total())
    typed = list(o.get("typed") or ["sweep"])
    before = None if pair_with is None else _recorded_target(st.manifest(pair_with))
    earlier = None
    if pair_with is not None:
        kept = before is None and bool(_look.typed_option(typed, "--target"))
        earlier = _ladder.Earlier(idx.name_of(pair_with), keeps_typed_target=kept)
    return _ladder.build(
        p,
        needed=needed,
        compute=compute,
        command=functools.partial(_row_command, typed, before, p.spec.target),
        cap=cap,
        earlier=earlier,
        # A row is a new sweep of its own, so it is rehearsed as one.
        rehearsal=(
            _cost.NOT_REHEARSED if cloud is None else rehearsal_of(cloud, p.spec.total_rollouts())
        ),
    )


def _over_the_cap(message: str, nexts: Sequence[str] = (), **kw: Any) -> Refusal:
    """A refusal about the money: the estimate is over the cap, or a cap has no estimate to
    hold. It carries the plan it refuses."""
    return _reason.tagged(refusal(message, nexts, **kw), "cost")


@_operation
def plan(
    spec: Spec | SweepSpec | None,
    *,
    store: Any,
    overrides: Mapping[str, Any] | None = None,
    _notes: list[str],
) -> Plan:
    """What a sweep would run: the conditions and replicates, the backend and its cost, the
    design's detection limit and the power gate's answer. An underpowered design is refused
    with the plan attached, so a face can still show it. The target is imported with the spec
    file's folder first on the import path; with ``overrides["dry_run"]`` (the check) it
    is imported with the network blocked and a time limit, its name and signature are checked,
    and it is never called. With ``overrides["try"]`` (the trial call) the setup is checked the
    same way and the plan is held to this machine, whatever the spec says; ``try_once`` then
    makes the one call."""
    with contextlib.ExitStack() as on_path:
        return _planned(spec, store=store, overrides=overrides, on_path=on_path, _notes=_notes)


def _nothing_left(st: Store, run_id: str | None, spec: SweepSpec) -> bool:
    """Whether a run that is not marked complete holds every rollout ``spec`` asks of it."""
    if run_id is None:
        return False
    try:
        if st.manifest(run_id).status == "complete":
            return False
        return not st.missing(
            run_id, [(h, k) for h in spec.cells() for k in range(spec.replicates)]
        )
    except StoreError:
        return False


def _after_dry_run(o: Mapping[str, Any], idx: Index) -> tuple[str, ...]:
    """The sweep a dry run that passed was of, as it was typed. A ladder prints a command for each
    size it can be run at instead, and a trial's comes from the call it makes."""
    typed = list(o.get("typed") or ())
    if not typed or not o.get("dry_run") or o.get("ladder") or o.get("try"):
        return ()
    return (join([COMMAND, *_named_argv(drop_flags(typed, "--dry-run"), idx)]),)


def _spec_backend(spec: Any, o: Mapping[str, Any]) -> str:
    """Where the spec says it runs, when the command line does not: the table it holds. A spec
    that holds a cloud table and ``[modal]`` together does not say, and is refused."""
    from poisson_prove import _where

    path = getattr(spec, "path", None) if spec is not None else None
    if spec is None:
        path = o.get("spec_typed") or DEFAULT_SPEC
    if not path or not Path(str(path)).is_file():
        return "local"
    try:
        held = _where.tables(str(path))
    except _where.WhereError:
        return "local"  # a spec that does not parse is refused where it is read, with its line
    if "modal" in held and "cloud" in held:
        raise refusal(_where.both(path))
    return "cloud" if "cloud" in held else "modal" if "modal" in held else "local"


def _planned(
    spec: Spec | SweepSpec | None,
    *,
    store: Any,
    overrides: Mapping[str, Any] | None,
    on_path: contextlib.ExitStack,
    _notes: list[str],
) -> Plan:
    o = dict(overrides or {})
    trying = bool(o.get("try"))
    # A trial given its case (``--config``, ``--seed``) is one named call, not the first call of
    # the sweep the spec describes, so the power gate is not asked and the design is not read.
    named = trying and bool(o.get("named"))
    checked = bool(o.get("dry_run")) or trying
    store = _opened(store)
    typed = list(o.get("typed") or [])
    with _reason.about("spec"):
        backend = o.get("backend") or _spec_backend(spec, o)
    image = o.get("image") or "image"
    elsewhere = trying and backend != "local"
    if elsewhere:
        # The trial call runs on this machine whatever the spec says: nothing of Modal's or the
        # cluster's is imported, checked or called, and the options that go with them are unread.
        said = "Modal" if backend == "modal" else "your cloud account"
        _notes.append(
            f"sweeps of this spec run on {said}; the trial call runs on this machine, so your "
            "agent's keys must be set here for it"
        )
        backend = "local"
    if backend == "cloud":
        _where_checks.refuse_on_windows()
    if trying and o.get("max_cost") is not None:
        # The cap holds a sweep's estimate. The trial call is one call of the rollout, so it is
        # made whatever the cap is, and says so.
        _notes.append(
            "--max-cost holds a sweep's estimate; the trial call is one call and is not held to it"
        )
    if backend == "local" and not elsewhere:
        # --max-cost is every backend's flag, not Modal's alone: on this machine it holds the
        # agent's own calls as [cost] declares them, and is checked once the spec is read.
        stray = [
            name for name in MODAL_ONLY_FLAGS if name != "max_cost" and o.get(name) is not None
        ]
        if stray or image != "image":
            names = ", ".join("--" + n.replace("_", "-") for n in stray) or "--image"
            raise _reason.tagged(refusal(f"{names} only applies to --backend modal"), "option")
    if backend == "cloud":
        stray = [name for name in CLOUD_REFUSED_FLAGS if o.get(name) is not None]
        if stray or image != "image":
            names = ", ".join("--" + n.replace("_", "-") for n in stray) or "--image"
            raise _reason.tagged(refusal(f"{names} does not apply to --backend cloud"), "option")
    if backend in ("modal", "cloud"):
        with _reason.about("setup"):
            _require_extra(backend)
    with _reason.about("store"):
        _can_hold_a_run(store, typed or ["sweep"])
        idx = _index(store) if store.root.is_dir() else _empty_index(store)
    name = o.get("name")
    resume_ref = o.get("resume")
    note = o.get("note")
    with _reason.about("option"):
        if note is not None:
            if resume_ref is not None:
                raise refusal(
                    "--note says what changed for a new run; a resumed run keeps the note it has"
                )
            note = str(note).strip()
            why = note_unfit(note)
            if why is not None:
                raise refusal(f"--note cannot be recorded: {why}")
        if name is not None:
            if resume_ref is not None:
                raise refusal("--name names a new run; a resumed run keeps the name it has")
            typed_name, name = name, str(name).strip()
            why = unfit(name)
            if why is not None:
                shown = _look.one_line(typed_name) or typed_name
                raise refusal(f'--name "{shown}" cannot name a run: {why}')
            holders = idx.holders(name)
            if holders:
                run_id = sorted(holders)[0]
                raise refusal(
                    f'--name "{name}": the run "{idx.name_of(run_id)}" ({run_id}) already '
                    "answers to it; give the new run another name",
                    [idx.listing()],
                )
        if backend == "local" and not trying:
            # What the sweep's loop would refuse at its start is refused here, while the sweep
            # is planned: a dry run that passes means the sweep will start.
            try:
                check_local_options(
                    batch_size=o.get("batch_size"),
                    max_rollouts=o.get("max_rollouts"),
                    episode_timeout=o.get("episode_timeout"),
                )
            except ExecutorError as exc:
                raise refusal(str(exc)) from exc
    with _reason.about("run"):
        pair_with = o.get("pair_with")
        if pair_with is not None:
            try:
                pair_with = _run_of(idx, pair_with, _notes)
            except Refusal as exc:
                if not idx.runs and not idx.unreadable:
                    # The store has no run to list: the first sweep is the step that is missing.
                    alone = drop_option(typed, "--pair-with")
                    exc.next = [join([COMMAND, *alone]) if alone else _first_sweep(store.root)]
                raise
        if resume_ref == LATEST_PARTIAL:
            partial = idx.partial
            if not partial:
                anew = drop_flags(typed, "--resume")
                raise refusal(
                    f"no partial run to resume in {store.shown}",
                    [join([COMMAND, *anew]) if anew else _first_sweep(store.root)],
                )
            resume_id: str | None = partial[0].run_id
        elif resume_ref is not None:
            resume_id = _run_of(idx, resume_ref, _notes)
        else:
            resume_id = None
    if spec is None:
        typed_spec = o.get("spec_typed")
        with _reason.about("spec"):
            if typed_spec is None and not Path(DEFAULT_SPEC).is_file():
                raise _no_spec(o)
            spec = read_spec.__wrapped__(
                DEFAULT_SPEC if typed_spec is None else typed_spec, _notes=_notes
            )
    spec_path = spec.path if isinstance(spec, Spec) else None
    spec = spec.spec if isinstance(spec, Spec) else spec
    shown_spec = spec_path or DEFAULT_SPEC
    folder = os.path.dirname(os.path.abspath(shown_spec))
    target = o.get("target")
    typed_target = target
    st = Store(store.root)
    # What the run being resumed was asked for and the resume did not type: the sweep it is
    # followed by needs it said again, where the spec says something else.
    asked_for: dict[str, str] = {}
    if resume_id is not None and target is None:
        with _reason.about("run"):
            recorded = st.manifest(resume_id).environment.get("import_path")
        if isinstance(recorded, str):
            target = recorded
            if target != spec.target:
                asked_for["--target"] = target
    if target is None:
        if spec.target is None:
            raise refusal(
                "no target to run: give --target pkg.module:rollout, or set "
                f'target = "pkg.module:rollout" in {shown_spec}',
                [f"{COMMAND} sweep --help"],
                usage=True,
            )
        target = spec.target
    replicates = o.get("replicates")
    if replicates is not None and replicates < 1:
        raise refusal(
            f"--replicates must be 1 or more, got {replicates}",
            [f"{COMMAND} sweep --help"],
            usage=True,
        )
    # A resume runs no fewer replicates than its run was asked for: fewer would leave the
    # conditions it had already reached with more rows than the rest. More grows the run.
    recorded_replicates = _recorded_replicates_of(st, resume_id)
    if recorded_replicates is not None:
        if replicates is not None and replicates < recorded_replicates:
            assert resume_id is not None
            raise _reason.tagged(
                refusal(
                    f'--replicates {replicates}: the run "{idx.name_of(resume_id)}" has '
                    f"{recorded_replicates} {_look.noun(recorded_replicates, 'replicate')}, and a "
                    "resume runs no fewer",
                    [join([COMMAND, *drop_option(typed, "--replicates")])],
                ),
                "run",
            )
        if replicates is None:
            replicates = max(recorded_replicates, spec.replicates)
            if replicates > spec.replicates:
                asked_for["--replicates"] = str(replicates)
    if replicates is not None:
        spec = dataclasses.replace(spec, replicates=replicates)
    local_cap: float | None = None
    if backend == "local" and not trying and o.get("max_cost") is not None:
        local_cap = float(o["max_cost"])
        if not (math.isfinite(local_cap) and local_cap >= 0):
            raise refusal(
                f"--max-cost takes an amount in dollars, 0 or more, not {local_cap:g}",
                [f"{COMMAND} sweep --help"],
                usage=True,
            )
        if spec.cost is None:
            raise _reason.tagged(
                refusal(
                    f"--max-cost has nothing to hold on this machine: {_cost.spec_name(spec)} "
                    f"declares no [cost], so {_cost.CALLS} are not priced",
                    [
                        f"add two lines at the end of {_cost.spec_name(spec)}, with what one "
                        "rollout costs in dollars: [cost] and then usd_per_rollout = 0.01"
                    ],
                ),
                "option",
            )
    if trying and spec.capture is not None and not _has_module("opentelemetry.sdk"):
        raise _reason.tagged(
            refusal(
                '[capture] needs the "agent" extra, which is not installed',
                [EXTRA_HINTS["agent"]],
            ),
            "setup",
        )
    if spec.chaos is not None and spec.chaos.fault not in fault_names():
        raise _reason.tagged(
            refusal(
                f'[chaos].fault "{spec.chaos.fault}" is not a fault this build implements; the '
                f"names are {', '.join(fault_names())}"
            ),
            "spec",
        )
    # Only a local run's instrumentors are this machine's to look for.
    missing = _missing_instrumentors(spec) if backend == "local" else ()
    no_extra = _capture_needs_extra(spec, backend)
    # The spec's folder is first on the path while the sweep plans (Burla's bundle reads it) and,
    # in ``start``, while it runs, as the rollout may import more of the person's code.
    on_path.enter_context(_folder_first(folder))
    asked_backend = backend
    # A run that holds every rollout has nothing for Modal or a cloud account to do: this machine
    # marks it complete, and nothing of theirs is checked, imported, priced or started.
    finishing = backend != "local" and _nothing_left(st, resume_id, spec)
    if finishing:
        assert resume_id is not None
        _notes.append(
            f'every rollout of the run "{idx.name_of(resume_id)}" is stored, so nothing is left to '
            f"run on {'Modal' if backend == 'modal' else 'your cloud account'}; this machine marks "
            "the run complete"
        )
        backend = "local"
    rollout: Any = None
    params: list[_signature.Param] | None = None
    cloud_options: CloudOptions | None = None
    rehearsal = _cost.NOT_REHEARSED
    passed = _passed.NOTHING
    ready: _where_checks.CloudReady | None = None
    modal: tuple[Any, Any] | None = None
    if finishing:
        origin = None
    elif backend == "modal":
        with _reason.about("setup"):
            _where_checks.check_modal()
        with _reason.about("spec"):
            modal = _modal_config(o, Path(spec_path or DEFAULT_SPEC), target)
            _whole_design(o, "modal", modal[1].max_rollouts, shown_spec)
        with _reason.about("target"):
            origin = _find_modal_target(target, folder=folder, typed=typed)
    else:
        if backend == "cloud":
            passed = _passed.listed(Path(spec_path or DEFAULT_SPEC))
        with _reason.about("target"), _passed.around(passed):
            rollout, params, origin = _resolve_target(
                target, folder=folder, checked=checked, typed=typed, passed=passed
            )
    if backend == "cloud":
        with _reason.about("spec"):
            cloud_options = _cloud_config(o, Path(spec_path or DEFAULT_SPEC))
            _whole_design(o, "cloud", cloud_options.max_rollouts, shown_spec)
        with _reason.about("setup"):
            ready = _where_checks.check_cloud(cloud_options)
        _notes.extend(ready.notes)
    max_mde = o.get("max_mde")
    if max_mde is None:
        max_mde = _recorded_max_mde(st, resume_id)
        if max_mde is not None and max_mde != DEFAULT_MAX_MDE:
            asked_for["--max-mde"] = f"{max_mde:g}"
    try:
        p = _executor_plan(
            spec,
            st,
            backend=backend,
            run_salt=o.get("salt"),
            pair_with=pair_with,
            resume=resume_id,
            import_path=target,
            max_mde_accepted=max_mde,
        )
    except ExecutorError as exc:
        # What the executor's plan refuses is about the run named: one it cannot resume, or
        # cannot pair with.
        message, nexts = _with_names(_look.plain_words(str(exc)), idx), []
        partner = None if pair_with is None else idx.by_id(pair_with)
        if partner is not None and isinstance(exc, PairMismatch) and not _pairs(st, partner, spec):
            word = str(o["pair_with"]).strip()
            if reserved(word):
                message = f"--pair-with {word}: {message}"
            nexts = _pair_instead(st, idx, spec, typed, word)
        raise _reason.tagged(refusal(message, nexts), _reason.of(exc) or "run") from exc
    p = dataclasses.replace(
        p, name=name, note=note, produced_by=_produced_by(spec_path, target, backend, origin)
    )
    laddered = functools.partial(
        _ladder_of,
        p,
        o,
        st=st,
        idx=idx,
        pair_with=pair_with,
        local_cap=local_cap,
        modal=modal,
        cloud=cloud_options,
    )
    # What the plan prices: the backend's compute, and the agent's own calls as [cost] declares
    # them. ``as_is`` is the agent's part of the Cost: line, which is printed as it was worded
    # (the declared rate as the spec writes it), where the rest of the block is respelled.
    compute_usd: float | None
    cap_usd: float | None
    if backend == "modal":
        assert modal is not None
        agent = _cost.agent_of(spec, len(p.pairs), modal[1].max_rollouts)
        compute_usd = _modal.estimate_cost(p, modal[1], modal[0].image)
        cap_usd = modal[1].max_cost
        as_is = _cost.remote_tail(agent, compute_usd=compute_usd, cap=cap_usd, cap_shown=False)
        block = _modal.preflight_modal(p, modal[0], modal[1])
    elif backend == "cloud":
        assert cloud_options is not None and ready is not None
        answered = p.resumed and _worker_answered(st, p.run_id)
        rehearsal = rehearsal_of(cloud_options, len(p.pairs), answered=answered)
        agent = agent_part(p, cloud_options, rehearsal)
        compute_usd = estimate_cloud_cost(p, cloud_options)
        cap_usd = cloud_options.max_cost
        as_is = _cost.remote_tail(agent, compute_usd=compute_usd, cap=cap_usd, cap_shown=True)
        try:
            with _passed.around(passed):
                found = preflight_checks(
                    p, target, cloud_options, masked=ready.masked, rehearsal=rehearsal
                )
            block = found.block
        except ExecutorError as exc:
            kept = getattr(exc, "plan", None)
            shown_plan = None
            if isinstance(kept, str):
                # Over the cap is a refusal about the price, which another size may not have.
                ladder = laddered() if isinstance(exc, CloudCostGuard) else None
                shown_plan = Plan(
                    verdict="plan",
                    sentence=_plan_sentence(p, kept, as_is),
                    payload={} if ladder is None else {"ladder": ladder.document},
                    lines=tuple(_reprinted(line, as_is) for line in kept.splitlines()),
                    ladder=ladder,
                )
            # The cloud's plan says itself what each of its refusals is about.
            raise _reason.tagged(
                refusal(str(exc), getattr(exc, "nexts", ()), plan=shown_plan),
                _reason.of(exc) or "setup",
            ) from exc
    else:
        agent = _cost.agent_of(spec, len(p.pairs), o.get("max_rollouts"))
        compute_usd = 0.0  # this machine adds nothing
        cap_usd = local_cap
        as_is = _cost.local_line(agent, local_cap)
        block = preflight(p, max_rollouts=o.get("max_rollouts"), max_cost=local_cap)
    if p.resumed:
        block = block.replace(f"Resuming {p.run_id}:", f'Resuming "{idx.name_of(p.run_id)}":')
    sentence = _plan_sentence(
        p, block, as_is, short=_cost.local_short(agent) if backend == "local" else None
    )
    lines = (
        f"target  {target}" if finishing else _target_line(target, params, backend, passed),
        _outcomes_line(spec),
        *([_missing_line(missing, no_extra)] if missing or no_extra else []),
        *(_reprinted(line, as_is) for line in block.splitlines()),
    )
    payload: dict[str, Any] = {
        "run_id": p.run_id,
        "run_name": _planned_name(idx, p, name),
        "plan": {
            "rollouts": len(p.pairs),
            "cells": len(spec.configs),
            "replicates": spec.replicates,
            "backend": p.backend,
            "target": target,
            "cost": _cost_phrase(block, as_is),
            "lines": list(lines),
        },
        "cost": _cost.document(agent, compute_usd=compute_usd, cap=cap_usd),
        "run_salt": p.run_salt,
        "target_file": _target_file(origin),
    }
    # A new run's manifest records the price this plan gave (``environment.cost``); a resumed
    # run keeps the one it recorded when it was opened.
    p = dataclasses.replace(p, cost=_cost.recorded(agent, compute_usd=compute_usd))
    if cloud_options is not None and ready is not None:
        payload["plan"]["cloud"] = plan_object(
            cloud_options,
            found,
            masked=ready.masked,
            estimate=estimate_cloud_cost(p, cloud_options),
            rehearsal=rehearsal,
        )
    shown = Plan(verdict="plan", sentence=sentence, payload=payload, lines=lines)
    try:
        if not named:
            check_power(p, max_mde=p.max_mde_accepted)
    except UnderpoweredDesign as exc:
        ladder = laddered(needed=exc.replicates_needed)
        nexts = []
        message = str(exc)
        if exc.earlier_run is not None:
            # The earlier run is the short side: more replicates of this sweep would be refused
            # again, so the first command is a new baseline, typed without --pair-with. The step
            # after it is said in the sentence: only next: lines follow an error: line. It sweeps
            # the agent the earlier run called, under a name and a note of its own, where the run
            # recorded which: the target that was typed is the change.
            size = str(exc.replicates_needed)
            message = (
                f'underpowered design: run "{idx.name_of(exc.earlier_run)}" has '
                f"{_look.counted(exc.earlier_replicates, 'replicate')}, and a sweep paired with "
                f"it needs {size} on both sides; sweep a new baseline at {size}, then your "
                f"change with --pair-with latest --replicates {size}"
            )
            baseline = drop_option(typed, "--pair-with")
            before = st.manifest(exc.earlier_run).environment.get("import_path")
            if isinstance(before, str):
                baseline = drop_option(drop_option(baseline, "--name"), "--note")
                if before == spec.target:
                    baseline = drop_option(baseline, "--target")
                else:
                    baseline = set_option(baseline, "--target", before)
            nexts.append(join([COMMAND, *set_option(baseline, "--replicates", size)]))
        elif exc.replicates_needed is not None:
            nexts.append(
                join([COMMAND, *set_option(typed, "--replicates", str(exc.replicates_needed))])
            )
        if exc.offered is not None:
            nexts.append(join([COMMAND, *set_option(typed, "--max-mde", _look.ceil3(exc.offered))]))
        elif exc.most_conditions is not None and exc.earlier_run is None:
            # When the earlier run is the short side its count is in the document only: the
            # next: line is the new baseline, and fewer conditions of this sweep would not help.
            nexts.append(
                f"sweep fewer conditions: with {p.spec.replicates} "
                f"{_look.noun(p.spec.replicates, 'replicate')} a side at most "
                f"{_look.fmt_count(exc.most_conditions)} can each be flagged alone"
            )
        # Under --json the refusal is also one document: the plan's own keys, and the numbers
        # the refusal is about, so a tool sizes the next sweep from fields, not from the next:
        # lines' text. ``offered`` is the --max-mde the next: line carries, character for
        # character; an ``mde`` the gate could not compute (no lone condition flaggable) is null.
        paired = _plan_paired(p)
        document: dict[str, Any] = {
            "reason": "underpowered",
            "reading": exc.reading,
            "mde": None if exc.mde is None or math.isnan(exc.mde) else exc.mde,
            "accepted": exc.accepted,
            "replicates": exc.replicates,
            "replicates_needed": exc.replicates_needed,
            "offered": None if exc.offered is None else float(_look.ceil3(exc.offered)),
            "most_conditions": exc.most_conditions,
            "earlier_run": exc.earlier_run,
            "earlier_run_name": (None if exc.earlier_run is None else idx.name_of(exc.earlier_run)),
            "earlier_replicates": exc.earlier_replicates,
            "run_salt": payload["run_salt"],
            "target_file": payload["target_file"],
            "plan": payload["plan"],
            "cost": payload["cost"],
            "design_mde": _plan_design(p).record(),
        }
        if paired is not None:
            document["design_paired"] = paired.record()
        if ladder is not None:
            document["ladder"] = ladder.document
        shown = dataclasses.replace(shown, ladder=ladder)
        raise refusal(message, nexts, plan=shown, document=document) from exc
    ladder = laddered()
    design = _plan_design(p)
    paired = _plan_paired(p)
    design_line = None
    paired_line = None
    if named:
        pass  # one named call: nothing is said of a design that was not read
    elif design.mde is not None:
        accepted = DEFAULT_MAX_MDE if p.max_mde_accepted is None else p.max_mde_accepted
        most = (
            "the most accepted by default is" if p.max_mde_accepted is None else "you accept up to"
        )
        design_line = (
            f"  smallest {design.direction} one condition alone would be flagged for  "
            f"{_look.fmt_rate(design.mde)} at its worst base rate, "
            f"{_look.fmt_rate(design.base_rate)} "
            f"({_facts.test_name(design.test)}, q {design.q:g} over {design.family} "
            f"{_look.noun(design.family, 'test')}, "
            f"{_look.times_in(design.power)}; {most} {_look.fmt_rate(accepted)})"
        )
        if paired is not None and paired.mde is not None:
            paired_line = (
                f"  and in a sweep paired with this one  "
                f"{_look.fmt_rate(paired.mde)} at its worst base rate, "
                f"{_look.fmt_rate(paired.base_rate)} "
                f"(paired test on shared seeds, McNemar, q {paired.q:g} over {paired.family} "
                f"{_look.noun(paired.family, 'test')}, {_look.times_in(paired.power)}; {NO_PILOT})"
            )
        elif paired is not None:
            _notes.append(
                f"no single condition of this design can be flagged in a sweep paired with this "
                f"one: the smallest possible p of the paired test is {_look.fmt_p(paired.p_min)}, "
                f"and a flag needs less than {_look.fmt_p(paired.level)} (q {paired.q:g} over "
                f"{_look.counted(paired.family, 'test')}); you accepted that with --max-mde 1"
            )
    else:
        _notes.append(
            f"no single condition of this design can be flagged: the smallest possible p is "
            f"{_look.fmt_p(design.p_min)}, and a flag needs less than {_look.fmt_p(design.level)} "
            f"(q {design.q:g} over {_look.counted(design.family, 'test')}); you "
            "accepted that with --max-mde 1"
        )
    payload["design_mde"] = design.record()
    if paired is not None:
        payload["design_paired"] = paired.record()
    if ladder is not None:
        payload["ladder"] = ladder.document
        shown = dataclasses.replace(shown, ladder=ladder)
    if checked:
        _notes.extend(_setup_notes(spec))
    if local_cap is not None and _cost.over(agent, local_cap):
        # The cap holds everything the plan priced, which on this machine is the agent's own
        # calls as [cost] declares them. Refused before anything runs, the plan kept on screen;
        # replicates are the gate's, so the other way down is fewer conditions.
        each = dataclasses.replace(agent, rollouts=spec.replicates)
        raise _over_the_cap(
            f"this sweep's estimate, {agent.phrase(basis=False)}, is over --max-cost "
            f"{_look.fmt_dollars(local_cap)}",
            [
                join([COMMAND, *set_option(typed, "--max-cost", _cost.smallest_cap(agent))]),
                # No apostrophe here: a next: line is read as a command line by what copies it.
                f"sweep fewer conditions: each one is {each.count}, "
                f"~{_look.fmt_dollars(each.usd)} at the declared rate",
            ],
            plan=dataclasses.replace(shown, design_line=design_line, paired_line=paired_line),
        )
    if backend == "modal":
        assert modal is not None
        try:
            _modal._check_cost(p, modal[1], modal[0].image)  # noqa: SLF001
        except ExecutorError as exc:
            raise _over_the_cap(
                str(exc),
                getattr(exc, "nexts", ()),
                plan=dataclasses.replace(shown, design_line=design_line, paired_line=paired_line),
            ) from exc
    return Plan(
        verdict="plan",
        sentence=sentence,
        payload=payload,
        next=_after_dry_run(o, idx),
        lines=lines,
        order_line=ONE_AT_A_TIME if backend == "local" and len(p.pairs) > 1 else None,
        design_line=design_line,
        paired_line=paired_line,
        ladder=ladder,
        inner=p,
        store=store,
        target=target,
        typed_target=typed_target,
        spec_path=o.get("spec_typed"),
        rollout=rollout,
        modal=modal,
        cloud=cloud_options,
        cloud_account=None if ready is None else ready.account,
        rehearsal=rehearsal,
        missing_instrumentors=missing,
        options={
            **o,
            "pair_with": pair_with,
            "name": name,
            "backend": asked_backend,
            "image": image,
            "typed_named": _named_argv(typed, idx),
            "asked_for": asked_for,
            "spec_folder": folder,
        },
    )


#: How long the trial call may take when ``--episode-timeout`` gives no limit.
TRY_LIMIT_S = _trial.DEFAULT_LIMIT_S


def _try_command(
    o: Mapping[str, Any],
    typed_target: str | None,
    *,
    again: bool,
    priced: bool,
    case: tuple[dict[str, Any], int] | None = None,
) -> str:
    """The trial's ``next:``: the sweep itself after a good call, the trial again after a failed
    one, each with what a sweep's own next sweep carries (``_carried``). After a named case
    (``case``, the condition and seed it called), a good call is followed by the sweep's dry
    run, and a failed one by the same call: the condition as it was given and the seed it used.
    A trial takes a cap where a sweep has nothing for it to hold: on this machine, for a spec
    that prices no call (not ``priced``). The sweep's line leaves that one out."""
    spec, options = _carried(o, typed_target)
    if not again and not priced:
        typed = _look.typed_option(list(o.get("typed") or ()), "--backend")
        if (typed[1] if typed else _spec_backend(None, o)) == "local":
            options = drop_option(options, "--max-cost")
    if case is None:
        return _sweep_command(spec, options, *(["--try"] if again else []))
    if not again:
        return _sweep_command(spec, options, "--dry-run")
    config, seed = case
    named = ["--seed", str(seed)]
    if o.get("case_config") is not None:
        named = ["--config", case_json(config, sort_keys=False), *named]
    return _sweep_command(spec, [*options, *named], "--try")


def case_json(config: Mapping[str, Any], *, sort_keys: bool = True) -> str:
    """A condition as ``--config`` takes it on a ``next:`` line: compact JSON, every character
    outside ASCII written as a ``\\u`` escape, so the line is ASCII whatever the terminal."""
    return json.dumps(config, sort_keys=sort_keys, separators=(",", ":"), ensure_ascii=True)


def _shown_file(path: str, folder: str) -> str:
    """A file of a traceback as the person finds it: by its path from the spec's folder when it
    is under it, else whole."""
    try:
        real, base = os.path.realpath(path), os.path.realpath(folder)
        if os.path.commonpath([real, base]) == base:
            return Path(os.path.relpath(real, base)).as_posix()
    except (OSError, ValueError):
        pass
    return path


def _outcome_kind(spec: SweepSpec, outcome: str) -> str:
    """The kind the spec declares for an outcome, as the trial's ``outcome`` line says it."""
    declared = spec.declare
    if declared is None or not (declared.failures or declared.successes):
        return "no kind declared"
    if outcome in declared.failures:
        return "a failure"
    if outcome in declared.successes:
        return "a success"
    return "declared neither a failure nor a success"


def _limit_words(limit: float) -> str:
    return f"{_look.fmt_num(limit)} s"


def trial_of(plan: Plan) -> tuple[dict[str, Any], int]:
    """The one case a trial call runs. A plain trial: the plan's first condition, as the spec
    writes it, and the seed of its first replicate under the plan's salt. A named case: the
    condition ``--config`` gave (else the first condition) and the seed ``--seed`` gave (else
    the seed replicate 0 of that condition gets under the plan's salt)."""
    o = plan.options
    pair = plan.inner.pairs[0]
    if not o.get("named"):
        return dict(pair.config), int(pair.seed)
    given = o.get("case_config")
    config = dict(pair.config) if given is None else dict(given)
    seed = o.get("case_seed")
    if seed is None:
        seed = derive_seed(plan.inner.run_salt, config_hash(config), 0)
    return config, int(seed)


def in_spec(plan: Plan, config: Mapping[str, Any]) -> bool:
    """Whether a condition is one of the spec's: its cell key, ``config_hash``, is one of the
    spec's conditions' (numbers compared as floats, key order not counted)."""
    return config_hash(config) in {config_hash(c) for c in plan.inner.spec.configs}


def trial_sentence(plan: Plan) -> str:
    """What the trial call is, said before it is made: the target, the condition, the seed and
    where it runs."""
    config, seed = trial_of(plan)
    return (
        f"one call of {plan.target} on {_look.condition_words(config)}, seed {seed}, on this "
        "machine"
    )


#: A named case's ``case`` line, by whether the condition is one of the spec's.
_CASE_WORDS = {True: "one of the spec's conditions", False: "not one of the spec's conditions"}


#: The trial's cost line when the spec declares no [cost]: what it spends is the agent's own,
#: and nothing of Prove's is kept.
TRY_COST = "your agent's own calls for one case; Prove stores nothing"


def trial_cost(plan: Plan) -> str:
    """The trial's ``cost`` line, by what the spec declares under ``[cost]``: nothing declared,
    a figure for one rollout, or that a rollout costs nothing."""
    return _cost.trial_line(_cost.agent_of(plan.inner.spec, 1))


def _model_calls(
    meta: Mapping[str, Any], rollouts: int
) -> tuple[list[tuple[str, str]], int | None, dict[str, int] | None]:
    """What the trial can see of the call's model calls: the ``llm`` spans of the trace the
    rollout returned in ``meta["trace"]``, and the tokens those spans carry. Returns the
    result's lines, the count (None with no trace Prove can read) and the tokens (None when no
    ``llm`` span carries any). Nothing is priced here: Prove holds no price of a token."""
    raw = meta.get("trace")
    if raw is None:
        return [("model calls", "not counted: this call returned no trace")], None, None
    try:
        spans = Trace.from_dict(raw).spans
    except (TraceValidationError, TypeError, ValueError, KeyError, AttributeError):
        # Whatever sits in meta["trace"], the call itself was a good one.
        line = "not counted: this call returned a trace Prove cannot read"
        return [("model calls", line)], None, None
    calls = [span for span in spans if span.kind == "llm"]
    if not calls:
        return [("model calls", "none in the trace this call returned")], 0, None

    def count(tokens: Mapping[str, Any], *names: str) -> int | None:
        for name in names:
            value = tokens.get(name)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        return None

    told, tokens_in, tokens_out = 0, 0, 0
    for span in calls:
        held = span.tokens or {}
        # Prove's own converters write "in" and "out"; a rollout's own spans may say either.
        got_in, got_out = count(held, "input", "in"), count(held, "output", "out")
        if got_in is None and got_out is None:
            continue
        told += 1
        tokens_in += got_in or 0
        tokens_out += got_out or 0
    n = len(calls)
    plural = "model call" if n == 1 else "model calls"
    lines = [
        (
            "model calls",
            f"{_look.fmt_count(n)} in this call (the llm spans of the trace it returned)",
        )
    ]
    tokens: dict[str, int] | None = None
    if told:
        tokens = {"input": tokens_in, "output": tokens_out, "calls_with_tokens": told}
        lines.append(
            (
                "tokens",
                f"{_look.fmt_count(tokens_in)} in, {_look.fmt_count(tokens_out)} out "
                f"(recorded on {_look.fmt_count(told)} of {_look.fmt_count(n)} {plural})",
            )
        )
    lines.append(
        (
            "at a sweep's size",
            f"{_look.fmt_count(rollouts)} {'rollout' if rollouts == 1 else 'rollouts'} like "
            f"this one would make about {_look.counted(rollouts * n, 'model call')}; other "
            "conditions can differ",
        )
    )
    return lines, n, tokens


@_operation
def try_once(
    plan: Plan,
    *,
    on_output: Callable[[str, str], None] | None = None,
    _notes: list[str],
) -> Trial:
    """Call the plan's rollout once, for real, on this machine, and say how it ended. ``plan`` is
    one made with ``overrides["try"]``. The call runs in a process of its own with the network
    allowed, on the plan's first condition; it may take ``--episode-timeout`` seconds, 300 when
    none was given. ``on_output(stream, text)`` gets what the rollout writes to its ``stdout``
    and ``stderr`` as it arrives. Nothing is stored: no run, no store folder, no ledger line. A
    call that does not end in an Episode the spec's sweep could store is a ``Trial`` with
    ``failed`` set, its ``error`` sentence and its ``frames``; a raise's traceback is appended
    to the errors log."""
    o = plan.options
    spec = plan.inner.spec
    config, seed = trial_of(plan)
    named = bool(o.get("named"))
    case = (config, seed) if named else None
    held = in_spec(plan, config)
    folder = str(o.get("spec_folder") or os.getcwd())
    module, attr = split_import_path(plan.target)
    given = o.get("episode_timeout")
    limit = TRY_LIMIT_S if given is None else float(given)
    # A named case records the call as the spec's [capture] says, as a sweep records each of its
    # calls; a plain trial calls the rollout bare.
    recorder = dataclasses.asdict(spec.capture) if named and spec.capture is not None else None
    call = _trial.call_once(
        module,
        attr,
        folder=folder,
        config=config,
        seed=seed,
        limit=limit,
        on_output=on_output,
        capture=recorder,
    )
    priced = spec.cost is not None
    again = _try_command(o, plan.typed_target, again=True, priced=priced, case=case)
    condition = _look.condition_words(config)

    def failed(
        message: str,
        frames: Sequence[tuple[str, str]] = (),
        *,
        ended: str,
        during: str | None = None,
        outcome: str | None = None,
    ) -> Trial:
        # The document a call that was made and failed prints under --json: how it ended, on
        # which case and seed. The words of ``ended`` are fixed; ``during`` is said for a raise
        # and a timeout only.
        return Trial(
            verdict="failed",
            sentence=_final(message),
            payload={
                "call": {
                    "condition": config,
                    "seed": seed,
                    "in_spec": held,
                    "ended": ended,
                    "during": during,
                    "outcome": outcome,
                    "seconds": float(call.seconds),
                    "printed": int(call.printed),
                }
            },
            next=(again,),
            failed=True,
            error=_final(message),
            frames=tuple(frames),
            traceback=call.traceback,
        )

    if call.ended == "timeout":
        what = "importing the target" if call.during == "import" else "the rollout"
        return failed(
            f"{what} ran past {_limit_words(call.limit)} and was ended",
            ended="timeout",
            during="import" if call.during == "import" else "call",
        )
    if call.ended == "exited":
        code = "" if call.exit_code is None else f" (exit {call.exit_code})"
        return failed(f"the rollout ended its own process before it returned{code}", ended="exited")
    if call.ended == "raised":
        frames: list[tuple[str, str]] = []
        if call.raised is not None:
            frames.append(("raised in", f"{_shown_file(call.raised[0], folder)}:{call.raised[1]}"))
        if call.called is not None and call.called != call.raised:
            frames.append(
                ("called from", f"{_shown_file(call.called[0], folder)}:{call.called[1]}")
            )
        if call.traceback:
            _log_traceback(call.traceback, list(o.get("typed") or []))
            frames.append(("traceback", str(_ERRORS_LOG)))
        what = "importing the target" if call.during == "import" else "the rollout"
        return failed(
            f"{what} raised {_python_words(call.kind, call.message)}",
            frames,
            ended="raised",
            during="import" if call.during == "import" else "call",
        )
    if call.ended == "not an episode":
        return failed(
            f"the rollout returned a value of type {call.kind}, not an Episode",
            ended="not_an_episode",
        )
    if call.ended == "unstorable":
        return failed(call.message, ended="unstorable")
    episode = dict(call.episode or {})
    outcome = str(episode["outcome"])
    declared = spec.declare
    listed = tuple(declared.outcomes) if declared is not None else ()
    if listed and outcome not in listed:
        return failed(
            f'the rollout returned the outcome "{outcome}", which [declare] does not list; it '
            f"lists {_join_words(listed)}",
            ended="undeclared_outcome",
            outcome=outcome,
        )
    t, horizon = episode["t"], episode["horizon"]
    meta = dict(episode.get("meta") or {})
    details = [
        ("condition", condition),
        ("seed", str(seed)),
        *([("case", f"named on the command line; {_CASE_WORDS[held]}")] if named else []),
        ("outcome", f"{outcome} ({_outcome_kind(spec, outcome)})"),
        ("t", f"{_look.fmt_num(t)} of {_look.fmt_num(horizon)} {spec.t_unit}"),
    ]
    counted, model_calls, tokens = _model_calls(
        meta, _cost.priced_rollouts(len(plan.inner.pairs), o.get("max_rollouts"))
    )
    details += counted
    if "case_id" in meta:
        details.append(("case_id", _look.one_line(str(meta["case_id"]))))
    if call.printed:
        lines = "1 line" if call.printed == 1 else f"{_look.fmt_count(call.printed)} lines"
        details.append(("printed", f"{lines}, on stderr above"))
    return Trial(
        verdict="ok",
        sentence=(
            f'the rollout ran once and returned "{outcome}" in {_look.fmt_duration(call.seconds)}'
        ),
        payload={
            "try": {
                "condition": config,
                "seed": seed,
                "outcome": outcome,
                "t": t,
                "horizon": horizon,
                "meta": meta,
                "seconds": float(call.seconds),
                "printed": int(call.printed),
                "model_calls": model_calls,
                "tokens": tokens,
                "in_spec": held,
            }
        },
        next=(_try_command(o, plan.typed_target, again=False, priced=priced, case=case),),
        details=tuple(details),
    )


def _produced_by(
    spec_path: str | None, target: str, backend: str, origin: str | None
) -> dict[str, Any]:
    """What this segment of the run is made from, as the manifest's ``produced_by`` records it
    (the artifact format's 1.1): this version; ``from``, the sweep spec file by its name without
    its folder and then the target's module by its import path less the function, each a SHA-256
    over the bytes read; the tool; the backend. A segment that read no spec file (a resume from
    the record) lists the target alone. A module with no source file (a compiled module, a
    namespace) is listed with a null digest, never left out. ``origin`` is where the target's
    module was found as the sweep was planned (``_target_file``'s). Nothing here is a path
    outside the spec's folder, a host name or a key."""
    import hashlib

    from poisson_prove import __version__

    made_from: list[dict[str, Any]] = []
    if spec_path is not None:
        spec_file = Path(spec_path)
        made_from.append(
            {"name": spec_file.name, "sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest()}
        )
    module = split_import_path(target)[0]
    digest: str | None = None
    if isinstance(origin, str) and origin.endswith(".py"):
        try:
            digest = hashlib.sha256(Path(origin).read_bytes()).hexdigest()
        except OSError:
            digest = None
    made_from.append({"name": module, "sha256": digest})
    return {"version": __version__, "from": made_from, "tool": COMMAND, "backend": backend}


def _resume_command(o: Mapping[str, Any], typed_target: str | None) -> str:
    """The command that goes on with a sweep that stopped. It has what was typed of the target,
    the size, where the sweep ran, its cap and an episode's limit (``RUN_OPTIONS``), or the rest
    would run somewhere else, with no cap or no limit; the size accepted is the run's own. A place
    other than this machine is named typed or not. The cap is the one typed, held to the rollouts
    left: one that held only the first of them (``--max-rollouts``) refuses the rest, and that
    refusal names the cap that fits."""
    words = ["--resume"]
    resumed = o.get("resume")
    if resumed is not None and resumed != LATEST_PARTIAL:
        words.append(str(resumed))  # a run that was named, which need not be the latest partial
    if typed_target is not None:
        words += _look.option("--target", typed_target)
    if o.get("replicates") is not None:
        words += ["--replicates", str(o["replicates"])]
    ran: dict[str, str] = {}
    if o.get("backend", "local") != "local":
        ran["--backend"] = str(o["backend"])
    if (o.get("image") or "image") != "image":
        ran["--image"] = str(o["image"])
    typed = list(o.get("typed") or [])
    for option in RUN_OPTIONS:
        kept = _look.option(option, ran[option]) if option in ran else []
        words += _look.typed_option(typed, option) or kept
    return _sweep_command(o.get("spec_typed"), [*words, *_typed_store(o)])


def _typed_store(o: Mapping[str, Any]) -> list[str]:
    """``--store PATH`` when the sweep was typed with it, for its next lines, which act on the
    same store."""
    return _look.typed_store(list(o.get("typed_named") or ()))


def _where_on_spec(exc: Exception, spec: str) -> None:
    """Name ``spec`` wherever the error, or what it says to do, names ``where``."""
    from poisson_prove import _where

    said = _where.on_spec(str(exc), spec)
    if said != str(exc):
        exc.args = (said, *exc.args[1:])
    nexts = getattr(exc, "nexts", None)
    if nexts:
        exc.nexts = [_where.on_spec(command, spec) for command in nexts]  # type: ignore[attr-defined]


#: What a complete sweep of the person's own agent, paired with nothing, says before its
#: ``next:``, the sweep that pairs with it.
THEN_CHANGE = "change your agent; the next sweep runs it on the same seeds"


def _then_declare(o: Mapping[str, Any]) -> str:
    """What a paired sweep says before a ``diff`` that has to be given its event."""
    spec = "the sweep spec" if o.get("spec") is not None else o.get("spec_typed") or DEFAULT_SPEC
    return (
        f"{spec} declares no failure or success, so diff is given an outcome to compare; "
        "name them in a [declare] table and later sweeps need no --event"
    )


#: The options that say where a sweep runs, what it may cost there and how that place is used: the
#: next sweep is typed with the ones this one was, or it runs somewhere else, or with no cap.
WHERE_OPTIONS = (
    "--backend",
    "--concurrency",
    "--infra-retries",
    "--max-cost",
    "--est-seconds",
    "--app-name",
    "--image",
)
#: Those, and how long an episode may take. A run records neither its cap nor that limit, so a
#: command that leaves out the one that was typed runs the rest of a sweep, or the second of a pair,
#: under another. ``--batch-size`` changes no result, and ``--max-rollouts`` is a stop for one
#: command: neither is carried.
RUN_OPTIONS = (*WHERE_OPTIONS, "--episode-timeout")


def _carried(o: Mapping[str, Any], typed_target: str | None) -> tuple[str | None, list[str]]:
    """What a sweep's own ``next:`` sweep carries of what was typed, so that it reads the same
    spec, runs the same target at the same size in the same place under the same cap and the same
    limit on an episode, and acts on the same store: the spec path, and then ``--target``,
    ``--replicates``, ``--max-mde``, each of ``RUN_OPTIONS`` and ``--store``. What the spec sets and
    nobody typed is not repeated: the next sweep reads the same spec. A sweep finished by
    ``--resume`` carries what its run was asked for, typed again or not (``asked_for``)."""
    typed = list(o.get("typed") or [])
    asked_for: Mapping[str, str] = o.get("asked_for") or {}
    spec = None if o.get("spec_typed") is None else str(o["spec_typed"])
    if typed_target is None:
        typed_target = asked_for.get("--target")
    options = [] if typed_target is None else _look.option("--target", typed_target)
    for option in ("--replicates", "--max-mde", *RUN_OPTIONS):
        kept = [option, asked_for[option]] if option in asked_for else []
        options += _look.typed_option(typed, option) or kept
    return spec, [*options, *_typed_store(o)]


def _pairs(st: Store, run: Named, spec: SweepSpec) -> bool:
    """Whether a sweep of ``spec`` on the run's salt would give its rollouts the run's own seeds: an
    imported run holds none, and one another tool wrote may hold others."""
    return not run.imported and not other_seeds(st, st.manifest(run.run_id), spec)[0]


def _pair_instead(
    st: Store, idx: Index, spec: SweepSpec, typed: Sequence[str], word: str
) -> list[str]:
    """The sweeps to type in place of one paired with a run that holds none of its seeds. ``latest``
    and the other words that count may have been meant for the last sweep, so the newest complete
    run of the same target that can be paired comes first, where there is one; then the sweep
    paired with nothing."""
    alone = join([COMMAND, *drop_option(typed, "--pair-with")])
    if not reserved(word):
        return [alone]
    for run in idx.complete:
        if run.target_id != spec.target_id:
            continue
        if st.manifest(run.run_id).t_unit == spec.t_unit and _pairs(st, run, spec):
            pair = set_option(typed, "--pair-with", idx.word_for(run.run_id))
            return [join([COMMAND, *pair]), alone]
    return [alone]


def _earlier_pair(st: Store, idx: Index, run_id: str) -> str | None:
    """The run ``run_id`` shares its seeds with: the newest run made before it with its salt, and
    never an imported one, which holds no seeds."""
    try:
        mine = st.manifest(run_id)
        earlier = []
        for run in idx.runs:
            if run.run_id == run_id:
                continue
            other = st.manifest(run.run_id)
            if one_salt(other, mine) and str(other.created_at) < str(mine.created_at):
                earlier.append((str(other.created_at), run.run_id))
    except StoreError:
        return None
    return max(earlier)[1] if earlier else None


#: The plan's line for a sweep on this machine, whose rollouts ``run_local`` calls in turn.
ONE_AT_A_TIME = "order  one rollout at a time: each starts when the one before it has ended"


def _after_sweep(
    o: Mapping[str, Any],
    idx: Index,
    run_id: str,
    target: str,
    *,
    st: Store | None = None,
    typed_target: str | None = None,
) -> tuple[list[str], str | None]:
    """A complete sweep's ``next:`` lines and, before them, its ``then`` line or None. A paired
    sweep is followed by the comparison, with an event named when the comparison would refuse to
    choose one; the packaged mock by its patched twin; any other sweep paired with nothing by the
    sweep that pairs with it, naming the run."""
    pair_with = o.get("pair_with")
    store = _typed_store(o)
    if pair_with is None and o.get("resume") is not None and st is not None:
        # A paired sweep that was stopped and resumed is still the second of its pair.
        pair_with = _earlier_pair(st, idx, run_id)
    if pair_with is not None:
        words = [COMMAND, "diff"]
        if [r.run_id for r in idx.complete[:2]] != [run_id, pair_with]:
            words += [idx.word_for(pair_with), idx.word_for(run_id)]
        event = None if st is None else _event_to_name(st, pair_with, run_id)
        if event is None:
            return [join([*words, *store])], None
        return [join([*words, *_look.option("--event", event), *store])], _then_declare(o)
    if target == MOCK_ROLLOUT:
        spec, options = _carried(o, MOCK_PATCHED)
        target_words, size = options[:2], options[2:]
        twin = [*target_words, "--pair-with", "latest", *size]
        return [_sweep_command(spec, twin)], None
    spec, options = _carried(o, typed_target)
    paired = ["--pair-with", idx.word_for(run_id), *options]
    return [_sweep_command(spec, paired)], THEN_CHANGE


def _errors_kept(st: Store, run_id: str) -> tuple[str | None, str | None]:
    """The errors a run's episodes kept, counted by name, the commonest first, and the commonest's
    name to ``inspect``; both None when there is none. The counts add up to the episodes with no
    outcome. One error alone has its condition and replicate too, which is all there is to look
    for."""
    try:
        frame = st.read(run_id, meta=False)
    except StoreError:
        return None, None
    kinds = _error_kinds(frame)
    if not kinds:
        return None, None
    said = " · ".join(f"{_look.visible(kind)} {_look.fmt_count(k)}" for kind, k in kinds)
    if sum(k for _, k in kinds) == 1:
        (row,) = _errored(frame).to_dict(orient="records")
        said += (
            f" ({_look.condition_words(row['config'])}, "
            f"replicate {_look.fmt_count(row['replicate_index'])})"
        )
    return said, kinds[0][0]


def _error_kinds(*frames: pd.DataFrame) -> list[tuple[str, int]]:
    """The names of the errors of the rows with no outcome, each with how many have it, the
    commonest first and those as common by name."""
    kinds = Counter(kind for frame in frames for kind in _errored(frame)["kind"])
    return sorted(kinds.items(), key=lambda entry: (-entry[1], entry[0]))


def _commonest_error(store: Store, run_id: str) -> str | None:
    try:
        frame = store.read(run_id, meta=False)
    except StoreError:
        return None
    kinds: Counter[str] = Counter(_errored(frame)["kind"])
    if not kinds:
        return None
    top = max(kinds.values())
    if kinds.get(EPISODE_TIMEOUT) == top:
        return EPISODE_TIMEOUT
    return next(kind for kind, count in kinds.items() if count == top)


class _Events:
    """The run's event log and the face's callback, one event at a time: progress at most once
    a second, plus once just before the end. An event that comes before the run's folder exists
    (a remote backend writes the folder when its first results arrive) is written as soon as the
    folder is there, ahead of the next one."""

    def __init__(
        self, store_root: Path, run_id: str, on_event: Callable[[Event], None] | None
    ) -> None:
        self.path = store_root / run_id / "events.jsonl"
        self.on_event = on_event
        self.last_progress: float | None = None
        self.unwritten: list[Event] = []
        #: Off once the run is another sweep's: the face is still told, and the log is left.
        self.writes = True

    def emit(self, kind: str, detail: Mapping[str, Any]) -> None:
        event = Event(kind, detail)
        if self.writes:
            self.unwritten.append(event)
        if self.unwritten and self.path.parent.is_dir():
            with self.path.open("a", encoding="utf-8") as fh:
                for held in self.unwritten:
                    fh.write(json.dumps(held.to_json(), allow_nan=False) + "\n")
                fh.flush()
            self.unwritten.clear()
        if self.on_event is not None:
            self.on_event(event)

    def progress(self, done: int, kept: int, errored: int, total: int) -> None:
        detail = {"done": done, "kept": kept, "errored": errored, "total": total}
        now = time.monotonic()
        if self.last_progress is None or now - self.last_progress >= 1.0:
            self.last_progress = now
            self.emit("progress", detail)

    def flush_progress(self, detail: Mapping[str, Any]) -> None:
        self.emit("progress", detail)


def _kept(
    st: Store, idx_root: OpenedStore, run_id: str, planned: int, resume: str
) -> tuple[str, list[str]]:
    try:
        kept = st.count(run_id)
    except Exception:  # noqa: BLE001
        kept = 0
    try:
        name = _index(idx_root).name_of(run_id)
    except Exception:  # noqa: BLE001
        name = run_id
    sentence = (
        f"{_look.fmt_count(kept)} of {_look.counted(planned, 'rollout')} kept in run "
        f'"{name}" (partial)'
    )
    return sentence, [resume]


def _resume_before(store: Store, p: Any) -> dict[str, Any]:
    manifest = store.manifest(p.run_id)
    tally = store.tally(p.run_id)
    return {
        "episodes_before": int(tally.with_outcome + tally.no_outcome),
        "replicates_before": (manifest.environment.get("sweep") or {}).get("replicates"),
        "after_comparison": _compared_before(manifest),
    }


def _record_growth(store: Store, p: Any) -> None:
    """A resume asked for more replicates than its run records writes the number down before it
    runs anything: the plain ``--resume`` that follows a stop, an error or a refusal then runs
    that many. A run that records no replicates keeps recording none."""
    recorded = _recorded_replicates(store.manifest(p.run_id))
    if recorded is not None and int(p.spec.replicates) > recorded:
        store._record_replicates_asked(p.run_id, p.spec.replicates)  # noqa: SLF001


def _record_resume(store: Store, p: Any, before: Mapping[str, Any]) -> None:
    tally = store.tally(p.run_id)
    after = int(tally.with_outcome + tally.no_outcome)
    if after <= before["episodes_before"]:
        return
    store._record_resume(
        p.run_id,
        {  # noqa: SLF001
            "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "episodes_before": before["episodes_before"],
            "episodes_after": after,
            "replicates_before": before["replicates_before"],
            "replicates_after": int(p.spec.replicates),
            "after_comparison": bool(before["after_comparison"]),
        },
    )


def _worker_answered(store: Store, run_id: str) -> bool:
    """Whether a cloud worker made one of the run's outcomes, which shows what a rehearsal asks.

    A row a remote worker made is marked (``infra_attempt``), a Modal container's as a cloud
    node's, so the row alone does not say which. The run does, by where each of its parts ran: its
    manifest names the first, and a ``resumed`` line of its log each later one, written before
    that part stores a row. A run with no log, or a line that does not say, may have had a part on
    Modal, and is rehearsed."""
    try:
        made_on = [shown_backend(store.manifest(run_id).backend)]
        log = (store._root / run_id / "events.jsonl").read_text(encoding="utf-8")  # noqa: SLF001
        for event in map(json.loads, log.splitlines()):
            if event["kind"] == "resumed":
                made_on.append(shown_backend(event["detail"]["produced_by"]["backend"]))
        if "cloud" not in made_on or not set(made_on) <= {"cloud", "local"}:
            return False
        rows = store.read(run_id, trace="none")
    except (OSError, ValueError, LookupError, TypeError, StoreError):
        return False
    made = zip(rows["outcome"], rows["backend_meta"], strict=True)
    return any(isinstance(outcome, str) and "infra_attempt" in meta for outcome, meta in made)


class _Cancelled(Exception):
    pass


def as_run(plan: Plan) -> Plan:
    """``plan`` as its sweep's document carries it: priced by its rollouts alone. A plan's price
    counts the calls its rehearsal can make, which no run holds, so a sweep that ran would
    otherwise give another cost than its run does."""
    if plan.cloud is None or not plan.rehearsal.calls:
        return plan
    agent = agent_part(plan.inner, plan.cloud, _cost.NOT_REHEARSED)
    cost = plan.payload["cost"]
    ran = _cost.document(agent, compute_usd=cost["compute_usd"], cap=cost["cap_usd"])
    return dataclasses.replace(plan, payload={**plan.payload, "cost": ran})


@_operation
def start(
    plan: Plan,
    *,
    on_event: Callable[[Any], None] | None = None,
    cancel: threading.Event | None = None,
    _notes: list[str],
) -> RunResult:
    """Run a plan. ``on_event`` gets the sweep's events (``planned``, ``started`` or ``resumed``,
    ``progress``, ``note``, then ``finished`` or ``interrupted``), which the run's
    ``events.jsonl`` also holds; when ``cancel`` is set the run stops at the next rollout,
    ``partial`` and resumable."""
    plan = as_run(plan)
    p = plan.inner
    store = _opened(plan.store)
    st = Store(store.root)
    o = plan.options
    before: dict[str, Any] | None = None
    # A resumed run that has no log yet (one 0.0.1 wrote) starts its log at ``resumed``.
    events = _Events(store.root, p.run_id, on_event)
    total = len(p.pairs)
    #: What the run holds once it is complete: a resume's line counts against this, not against
    #: the rollouts the resume had left.
    whole = total + p.already_stored
    began = time.monotonic()

    added = {"rollouts": 0}

    def on_progress(done: int, total_: int) -> None:
        # Counted over the whole run, so a resumed run's progress ends where its last event does;
        # an errored rollout is told apart only once the run is read at the end.
        added["rollouts"] = done
        shown = p.already_stored + done
        events.progress(shown, shown, 0, p.already_stored + total_)
        if cancel is not None and cancel.is_set() and done < total_:
            raise _Cancelled

    def closing_progress() -> int:
        kept = st.count(p.run_id)
        events.flush_progress(
            {"done": kept, "kept": kept, "errored": 0, "total": total + p.already_stored}
        )
        return kept

    started_once = {"done": False}

    def refuse_if_complete() -> None:
        """Another process can complete the run once this resume is planned: refused in the plan's
        own words, with nothing asked, started or written."""
        if p.resumed and st.manifest(p.run_id).status == "complete":
            raise refusal(_with_names(f"run {p.run_id!r} is already complete", _index(store)))

    def completed_by_another() -> bool:
        """Whether another process completed the run while this resume still had rollouts to add. A
        finished run's manifest and log stay as they were: from here nothing is written to them."""
        if p.resumed and added["rollouts"] < total:
            with contextlib.suppress(StoreError):
                if st.manifest(p.run_id).status == "complete":
                    events.writes = False
        return not events.writes

    def completed_sentence() -> str:
        return (
            f'another sweep completed run "{_index(store).name_of(p.run_id)}" meanwhile; this one '
            "adds nothing more to it"
        )

    def begin() -> None:
        if started_once["done"] or completed_by_another():
            return
        started_once["done"] = True
        if p.resumed and p.backend != "local":
            _record_growth(st, p)
        try:
            _artifacts.ensure_descriptor(store.root)
        except (OSError, ValueError):
            pass  # the run is written; the descriptor follows on the next write that can
        if p.resumed:
            # The manifest keeps the first segment's ``produced_by``; this segment's own goes
            # here, since the spec or the target may have changed between the two.
            events.emit(
                "resumed",
                {
                    "run_id": p.run_id,
                    "already_stored": p.already_stored,
                    "rollouts": total,
                    **({} if p.produced_by is None else {"produced_by": dict(p.produced_by)}),
                },
            )
        else:
            events.emit(
                "planned",
                {
                    "run_id": p.run_id,
                    "rollouts": total,
                    "backend": p.backend,
                    "cost": plan.payload.get("plan", {}).get("cost"),
                },
            )
            events.emit("started", {"run_id": p.run_id})

    def written() -> bool:
        try:
            return p.run_id in st.runs()
        except Exception:  # noqa: BLE001 - a store that cannot be listed holds no run to name
            return False

    cluster: dict[str, Any] = {}
    nodes_asked, nodes_ready = threading.Event(), threading.Event()

    def refused_at_its_start(exc: BaseException, stopped_by: str) -> bool:
        """Whether a resume on Modal or a cloud account was refused before anything of it ran: no
        rollout was sent, no node of its own came up and nothing was added to the run. A new sweep
        is told apart by not being in the store; a resumed one always is there."""
        return (
            p.resumed
            and p.backend != "local"
            and stopped_by == "error"
            and not (started_once["done"] or nodes_ready.is_set() or getattr(exc, "spent", False))
        )

    def nothing_begun() -> bool:
        """Whether a resume on Modal or a cloud account has sent no rollout and asked for no
        machine: ended here, it leaves the run and its log as they were."""
        return (
            p.resumed
            and p.backend != "local"
            and not (started_once["done"] or nodes_asked.is_set())
        )

    def with_cluster(payload: dict[str, Any]) -> dict[str, Any]:
        return {**payload, "cluster": _cluster_shown(cluster)} if cluster else payload

    def cluster_details() -> tuple[tuple[str, str], ...]:
        return (("cluster", _cluster_line(cluster)),) if cluster else ()

    def stop_payload(stopped_by: str) -> dict[str, Any]:
        return with_cluster(_stop_payload(plan, store, st, p, stopped_by, time.monotonic() - began))

    summary: RunSummary
    stopped_by_cancel = False
    folder = o.get("spec_folder") or os.getcwd()
    with _folder_first(folder):
        # Another folder's sweep may have been planned or run since this one was planned. What it
        # imported is what the rollout's own imports, Modal's client and the cloud's bundle would
        # find.
        _fresh.forget_others(folder)

    def told(detail: dict[str, Any]) -> None:
        if on_event is not None:
            on_event(Event("cluster", detail))

    def rehearse() -> None:
        assert plan.cloud is not None and plan.cloud_account is not None
        with _passed.around(_passed.set_here(plan.cloud.pass_env)):
            rehearse_cloud(
                p,
                plan.target,
                plan.cloud,
                account=plan.cloud_account,
                rehearsal=plan.rehearsal,
                on_cluster=told,
            )

    refuse_if_complete()
    if p.backend == "cloud" and p.resumed:
        # A resumed run is already in the store, so a refusal below would be told as a run that
        # stopped. The rehearsal comes before anything of the resume is written: a job 0 that
        # is refused is refused as on a new run, with the run and its log as they were.
        with _folder_first(folder):
            rehearse()
    if p.backend == "modal" and p.resumed:
        _modal_can_start(p, plan)
    if p.backend == "local" and p.pairs:
        _fault_has_a_client(p)
    try:
        if p.resumed:
            before = _resume_before(st, p)
            if p.backend == "local":
                # Modal and a cloud account can still refuse the sweep: its run is told once the
                # first rollout is sent or the nodes are there, or once it is known to have
                # stopped (``begin``).
                _record_growth(st, p)
        if p.backend == "modal":
            assert plan.modal is not None
            # Modal's client asks this process's Python where each local package is.
            with _folder_first(folder):
                summary = _modal_run(p, plan, st, on_progress, begin)
        elif p.backend == "cloud":
            assert plan.cloud is not None and plan.cloud_account is not None

            def name_of(run_id: str) -> str:
                try:
                    return _index(store).name_of(run_id)
                except Exception:  # noqa: BLE001
                    return run_id

            def on_cluster(detail: dict[str, Any]) -> None:
                if detail.get("phase") == "starting":
                    nodes_asked.set()
                if detail.get("phase") == "ready":
                    nodes_ready.set()
                    if p.resumed and not completed_by_another():
                        _record_growth(st, p)
                if detail.get("phase") == "summary":
                    cluster.update(detail)
                if detail.get("phase") == "note":
                    from poisson_prove import _where

                    spec = str(o.get("spec_typed") or DEFAULT_SPEC)
                    detail = {**detail, "sentence": _where.on_spec(detail["sentence"], spec)}
                told(detail)

            with _folder_first(folder):
                if not p.resumed:
                    # The sweep is confirmed and nothing is started.
                    rehearse()
                with _passed.around(_passed.set_here(plan.cloud.pass_env)):
                    summary = run_cloud(
                        p,
                        plan.target,
                        st,
                        options=plan.cloud,
                        account=plan.cloud_account,
                        on_progress=_starting(begin, on_progress),
                        on_cluster=on_cluster,
                        name_of=name_of,
                        cancel=cancel,
                        rehearsal=plan.rehearsal,
                    )
        else:
            with _folder_first(folder):
                summary = _local_run(p, plan, st, o, on_progress, begin)
    except _Cancelled:
        # Set during a rollout: the run stops at the next boundary, partial and resumable.
        stopped_by_cancel = True
        summary = RunSummary(
            run_id=p.run_id,
            n_ok=st.count(p.run_id),
            n_errored=0,
            n_timeout=0,
            wall_time=time.monotonic() - began,
            stopped_by="cancel",
            complete=False,
        )
    except KeyboardInterrupt as exc:
        # The stop is under way: a further stop signal waits until it has been recorded and
        # said, and never ends the command before its rows and its line are written.
        _stop.settle()
        if written() and not nothing_begun():
            begin()
            sentence, nexts = (
                (completed_sentence(), [])
                if completed_by_another()
                else _kept(st, store, p.run_id, whole, _resume_command(o, plan.typed_target))
            )
            if p.backend == "cloud" and cluster:
                sentence += "; the cluster was stopped"
            try:
                kept = closing_progress()
            except BrokenPipeError:
                # The face's stream is gone (a reader that left with the interrupt); the log is
                # not, and the record comes before anything a face would say.
                kept = st.count(p.run_id)
            events.emit("interrupted", {"kept": kept, "status": "partial"})
            raise Interrupted(
                f"interrupted: {sentence}", nexts, stop_payload("interrupt"), cluster_details()
            ) from exc
        if cluster:
            # The cluster was started and stopped and no run was stored: what it cost is said.
            raise Interrupted(
                "interrupted; nothing was written",
                [],
                with_cluster({"stopped_by": "interrupt"}),
                cluster_details(),
            ) from exc
        raise
    except _REFUSABLE as exc:
        _stop.settle()
        _where_on_spec(exc, str(o.get("spec_typed") or DEFAULT_SPEC))
        # What ended the sweep: an error, or a limit the sweep file set that says so itself.
        stopped_by = str(getattr(exc, "stopped_by", "error"))
        if refused_at_its_start(exc, stopped_by):
            refuse_if_complete()
            raise
        if not written() and getattr(exc, "spent", False):
            # Nodes were started and nothing was stored: work started, money spent.
            raise Stopped(
                "no rollout was stored, and the cluster may not have stopped"
                if getattr(exc, "unstopped", False)
                else _NONE_STORED,
                list(getattr(exc, "nexts", ())),
                _final(str(exc)),
                stopped_by=stopped_by,
                payload=with_cluster({**_plan_keys(plan), "stopped_by": stopped_by}),
                details=cluster_details(),
            ) from exc
        if written() and completed_by_another():
            raise Stopped(
                completed_sentence(),
                [],
                _final(_with_names(str(exc), _index(store))),
                stopped_by=stopped_by,
                payload=stop_payload(stopped_by),
                details=cluster_details(),
            ) from exc
        if written():
            begin()
            sentence, nexts = _kept(
                st, store, p.run_id, whole, _resume_command(o, plan.typed_target)
            )
            # What the error says to do comes before the resume (an install line, say).
            nexts = [*getattr(exc, "nexts", ()), *nexts]
            if getattr(exc, "only_nexts", False):
                nexts = list(getattr(exc, "nexts", ()))
            error = _final(f'{exc} (run "{p.run_id}")')
            kept = closing_progress()
            events.emit("interrupted", {"kept": kept, "status": "partial", "error": error})
            raise Stopped(
                sentence,
                nexts,
                error,
                stopped_by=stopped_by,
                payload=stop_payload(stopped_by),
                details=cluster_details(),
            ) from exc
        raise
    except _Unexpected as exc:
        # Something nobody expected, or a target that ended the process. It is raised as it
        # came; what a face needs to report it goes with it. A run that was written gets the
        # closing line a failure Prove names gets, so its log says how it ended.
        _stop.settle()
        sentence_kept: str | None = _NONE_STORED if cluster else None
        nexts_kept: list[str] = []
        payload = with_cluster({**_plan_keys(plan), "stopped_by": "error"})
        with contextlib.suppress(Exception):
            if written() and not nothing_begun():
                begin()
                sentence_kept, nexts_kept = (
                    (completed_sentence(), [])
                    if completed_by_another()
                    else _kept(st, store, p.run_id, whole, _resume_command(o, plan.typed_target))
                )
                kept = closing_progress()
                said = _passed.carried(exc).mask(f"{type(exc).__name__}: {exc}")
                error = _final(f'{said} (run "{p.run_id}")')
                events.emit("interrupted", {"kept": kept, "status": "partial", "error": error})
                payload = stop_payload("error")
        with contextlib.suppress(AttributeError, TypeError):
            setattr(  # noqa: B010 - the exception's own type has no such field
                exc,
                "sweep_failure",
                Failure(sentence_kept, tuple(nexts_kept), payload, cluster_details()),
            )
        raise
    begin()
    if before is not None and not completed_by_another():
        _record_resume(st, p, before)
    result = _sweep_result(plan, store, st, p, summary)
    if result.verdict == "done":
        _notes.extend(_unanswered(st, p.run_id))
    if cluster:
        result = _with_cluster(result, cluster)
    for note in _notes:
        events.emit("note", {"sentence": note})
    # The closing progress reads the store: done is every stored rollout, errored those with no
    # outcome, kept the rest, so the three always add up.
    done_now = int(result.payload.get("rows", 0))
    errored_now = int(result.payload.get("no_outcome", 0))
    events.flush_progress(
        {
            "done": done_now,
            "kept": done_now - errored_now,
            "errored": errored_now,
            "total": len(p.pairs) + p.already_stored,
        }
    )
    # A run that stopped short (a cancel, a --max-rollouts stop) ends its segment with
    # ``interrupted`` and is resumable; only a complete run ends with ``finished``.
    end = "finished" if summary.complete and not stopped_by_cancel else "interrupted"
    why = {"why": summary.stopped_by} if summary.stopped_by == _modal.FIRST_BATCH_ERRORED else {}
    # A run a face cancelled counts its rows as an interrupted one does: every row in the store.
    kept_now = done_now if stopped_by_cancel else done_now - errored_now
    events.emit(end, {"status": result.payload.get("status"), "kept": kept_now, **why})
    from poisson_prove.core._views import refresh_ui

    unrefreshed = refresh_ui(store.root)
    if unrefreshed is not None:
        result = dataclasses.replace(
            result,
            notes=(*result.notes, _look.dashboard_note(unrefreshed, _typed_store(o))),
        )
    return result


#: What ``start`` lets through as it came, with what a face needs to report it: everything but
#: an interrupt and the refusals above, a target's ``sys.exit`` included.
_Unexpected = (Exception, SystemExit)
#: What a cloud sweep that ended with its nodes stopped and no run written says it kept.
_NONE_STORED = "the cluster was stopped and no rollout was stored"
#: The plan's keys of a sweep's document, as a plan's own document carries them.
_PLAN_KEYS = ("plan", "cost", "run_salt", "target_file", "design_mde", "design_paired")


def _plan_keys(plan: Plan) -> dict[str, Any]:
    return {key: plan.payload[key] for key in _PLAN_KEYS if key in plan.payload}


def _stop_payload(
    plan: Plan, store: OpenedStore, st: Store, p: Any, stopped_by: str, wall_time: float
) -> dict[str, Any]:
    """The keys of the document of a sweep that stopped or failed after its run was written:
    the plan's, the run's id and name, and what the store holds now, read after the last write.
    The keys and their order are those of a sweep that ran to its end, without ``baseline``."""
    try:
        name = _index(store).name_of(p.run_id)
    except Exception:  # noqa: BLE001 - the id names the run where its name cannot be read
        name = p.run_id
    payload: dict[str, Any] = {**plan.payload, "run_id": p.run_id, "run_name": name}
    try:
        status = st.manifest(p.run_id).status
        tally = st.tally(p.run_id)
        rows = st.count(p.run_id)
        with_outcome, no_outcome, timed_out = tally.with_outcome, tally.no_outcome, tally.timed_out
    except StoreError:
        status, rows, with_outcome, no_outcome, timed_out = "partial", 0, 0, 0, 0
    payload.update(
        {
            "status": status,
            "rows": rows,
            "with_outcome": with_outcome,
            "no_outcome": no_outcome,
            "timed_out": timed_out,
            "wall_time_s": wall_time,
            "stopped_by": stopped_by,
        }
    )
    try:
        facts = _run_facts(st, st.manifest(p.run_id), baseline=False)
    except Exception:  # noqa: BLE001 - the counts above stand without how the rows ended
        facts = {}
    if "outcomes" in facts:
        payload["outcomes"] = facts["outcomes"]
    return payload


def _cluster_line(cluster: Mapping[str, Any]) -> str:
    """The ``cluster`` line of a cloud sweep, however it ended."""
    stopped = str(cluster["stopped"])
    return (
        f"{cluster['nodes']} × {cluster['machine_type']} up "
        f"{_look.fmt_duration(cluster['up_seconds'])}, stopped {stopped[11:19]}Z · ledger "
        f"{_look.fmt_dollars(cluster['charge'])}"
    )


def _cluster_shown(cluster: Mapping[str, Any]) -> dict[str, Any]:
    """The ``cluster`` object of a cloud sweep's document, however it ended."""
    return {
        key: cluster[key]
        for key in (
            "provider",
            "region",
            "machine_type",
            "nodes",
            "started",
            "stopped",
            "up_seconds",
        )
    }


def _with_cluster(result: RunResult, cluster: Mapping[str, Any]) -> RunResult:
    """The result's cluster line and its ``cluster`` object."""
    return dataclasses.replace(
        result,
        details=(*result.details, ("cluster", _cluster_line(cluster))),
        payload={**result.payload, "cluster": _cluster_shown(cluster)},
    )


def _starting(
    begin: Callable[[], None], on_progress: Callable[..., None]
) -> Callable[[int, int], None]:
    def call(done: int, total: int) -> None:
        begin()
        on_progress(done, total)

    return call


def _fault_has_a_client(p: Any) -> None:
    """Refuse a faulted sweep on this machine whose target has loaded no client library the fault
    could reach, before anything of the sweep is written. The seam says so itself when it is armed;
    here it is armed for the asking and left as it was found."""
    declared = p.spec.chaos
    if declared is None or _chaos.installed():
        return
    try:
        _chaos.install(declared)
    except _chaos.ChaosError as exc:
        reason, _, _ = str(exc).partition(". Import ")
        raise refusal(
            reason,
            [
                "import the model client at the top of the module the target is in, not inside the "
                f"rollout: {FAULT_PAGE}"
            ],
        ) from exc
    _chaos._uninstall()  # noqa: SLF001


def _modal_can_start(p: Any, plan: Plan) -> None:
    """What ``run_modal`` checks before it starts anything, for a resumed run: asked before the
    resume writes to the run, so that one refused here leaves the run and its log as they were."""
    target, options = plan.modal
    try:
        importlib.import_module("modal")
    except ImportError as exc:
        raise _modal.ModalNotInstalled(
            f"the Modal backend needs the `modal` package: {_modal._INSTALL_HINT}"  # noqa: SLF001
        ) from exc
    _modal._check_cost(p, options, target.image)  # noqa: SLF001


def _modal_run(
    p: Any, plan: Plan, st: Store, on_progress: Callable[..., None], begin: Callable[[], None]
) -> RunSummary:
    target, options = plan.modal
    # A resume begins with its first rollout: until then Modal can still refuse it.
    waits = {"on_start": begin} if p.resumed else {}
    if not p.resumed:
        begin()
    try:
        return _modal.run_modal(p, target, st, options=options, on_progress=on_progress, **waits)
    finally:
        # Modal's client imports the package of a module it sends, from the spec's folder: noted,
        # so that the next folder's sweep in this process does not find it.
        _fresh.remember(plan.options.get("spec_folder") or os.getcwd())


def _local_run(
    p: Any,
    plan: Plan,
    st: Store,
    o: Mapping[str, Any],
    on_progress: Callable[..., None],
    begin: Callable[[], None],
) -> RunSummary:
    batch = o.get("batch_size")

    def progress(done: int, total: int) -> None:
        begin()
        on_progress(done, total)

    return run_local(
        p,
        plan.rollout,
        st,
        episode_timeout=o.get("episode_timeout"),
        max_rollouts=o.get("max_rollouts"),
        batch_size=DEFAULT_BATCH_SIZE if batch is None else batch,
        on_progress=progress,
    )


def _unanswered(st: Store, run_id: str) -> list[str]:
    """The notes of a sweep that ended with a condition in which no episode was an answer, what
    ``check`` would fail on, or with most episodes in an outcome declared neither a failure nor a
    success: said before a second run is swept to compare with it."""
    try:
        frame, manifest = st.read(run_id, meta=False), st.manifest(run_id)
    except StoreError:
        return []
    answers = _answers.answers_of(manifest)
    if not answers:
        return []
    rows = _answers.without(frame, manifest)
    ended = _answers.neither(frame, answers, [row["config_hash"] for row in rows])
    clause = _answers.neither_clause([ended])
    return [*([_answers.clause(rows)] if rows else []), *([] if clause is None else [clause])]


def _unanswered_end(st: Store, run_id: str) -> str | None:
    """What most episodes of the conditions with no answers ended in, an outcome or an error's name,
    for ``inspect --event``; of those as common, the first by name. None when every condition had an
    answer."""
    try:
        frame = st.read(run_id, meta=False)
        dead = {row["config_hash"] for row in _answers.without(frame, st.manifest(run_id))}
    except StoreError:
        return None
    rows = frame[frame["config_hash"].isin(dead)]
    ends = Counter(str(outcome) for outcome in rows["outcome"].dropna())
    ends.update(dict(_error_kinds(rows)))
    return min(ends, key=lambda name: (-ends[name], name), default=None)


def _sweep_result(
    plan: Plan, store: OpenedStore, st: Store, p: Any, summary: RunSummary
) -> RunResult:
    o = plan.options
    run_id = summary.run_id
    try:
        idx = _index(store)
    except Refusal:
        idx = _empty_index(store)
    name = idx.name_of(run_id)
    pair_with = o.get("pair_with")
    paired_clause = "" if pair_with is None else f', paired with "{idx.name_of(pair_with)}"'
    payload = {**plan.payload, "run_id": run_id, "run_name": name}
    try:
        status = st.manifest(run_id).status
        tally = st.tally(run_id)
        kept = st.count(run_id)
        with_outcome, no_outcome, timed_out = tally.with_outcome, tally.no_outcome, tally.timed_out
    except StoreError:
        status = "complete" if summary.complete else "partial"
        kept = summary.n_ok + summary.n_errored
        with_outcome, no_outcome, timed_out = summary.n_ok, summary.n_errored, summary.n_timeout
    planned = _look.fmt_count(len(p.pairs) + p.already_stored)
    n = _look.fmt_count
    nexts: list[str] = []
    stopped = False
    error: str | None = None
    then: str | None = None
    unanswered: str | None = None
    details: list[tuple[str, str]] = []

    def look(run: str, event: str) -> str:
        words = [COMMAND, "inspect", run, *_look.option("--event", event)]
        return join([*words, "--limit", "3", *_typed_store(o)])

    def newest_or_named() -> str:
        # A sweep resumed to its end can be older than ``latest``, the newest complete run.
        newest = [r.run_id for r in idx.complete[:1]] == [run_id]
        return "latest" if newest else str(idx.word_for(run_id))

    if summary.stopped_by == _modal.FIRST_BATCH_ERRORED:
        # No resume line: resuming would run the same broken target. The one next is a look at
        # three of the episodes that errored.
        verdict = "stopped"
        sentence = (
            "every rollout of the first batch had no outcome, so the sweep stopped after "
            f'{n(kept)} of {planned} (run "{name}")'
        )
        kind, line, count = _commonest_error_line(st, run_id)
        if line is not None:
            details.append(("the commonest error", f"{line} ({n(count)} of {n(kept)})"))
        inspect = [COMMAND, "inspect", idx.word_for(run_id)]
        if kind is not None:
            inspect += _look.option("--event", kind)
        nexts.append(join([*inspect, "--limit", "3", *_typed_store(o)]))
        error = "every rollout of the first batch had no outcome; the rest of the sweep was not run"
        stopped = True
    elif not summary.complete:
        verdict = "stopped"
        sentence = (
            f'{n(kept)} of {planned} rollouts kept in run "{name}" ({status}) in '
            f"{_look.fmt_duration(summary.wall_time)}"
        )
        nexts.append(_resume_command(o, plan.typed_target))
        stopped = True
    elif kept and with_outcome == 0:
        verdict = "stopped"
        commonest = _commonest_error(st, run_id)
        sentence = (
            f'every rollout errored in run "{name}": {n(no_outcome)} of {n(kept)}, '
            f"commonest {_look.visible(commonest or UNKNOWN_ERROR)}"
        )
        _, line, count = _commonest_error_line(st, run_id, kind=commonest)
        if line is not None:
            details.append(("the commonest error", f"{line} ({n(count)} of {n(kept)})"))
        if commonest is not None:
            nexts.append(look(newest_or_named(), commonest))
        stopped = True
    else:
        verdict = "done"
        unanswered = _unanswered_end(st, run_id)
        if unanswered is not None:
            # Before the sweep or the comparison that would read a run that was never answered.
            nexts.append(look(newest_or_named(), unanswered))
        after, then = _after_sweep(
            o, idx, run_id, plan.target, st=st, typed_target=plan.typed_target
        )
        nexts.extend(after)
        missing = ", ".join(f'"{m}"' for m in plan.missing_instrumentors)
        unrecorded = f"; no spans from {missing}, not installed" if missing else ""
        if p.pairs and _capture_needs_extra(p.spec, p.backend):
            unrecorded = f'; no spans, the "agent" extra is not installed: {EXTRA_HINTS["agent"]}'
        sentence = (
            f'{_look.counted(kept, "rollout")} in run "{name}" ({status}) in '
            f"{_look.fmt_duration(summary.wall_time)}{paired_clause}{unrecorded}"
        )
    # How the kept conversations ended, and, for a complete run that qualifies, the figure, as
    # ``runs --json --baseline`` gives them for this run.
    try:
        facts = _run_facts(st, st.manifest(run_id), baseline=True)
    except StoreError:
        facts = {}
    # A sweep that ended because every episode errored has said its commonest error, and names it in
    # ``next``. One stopped before its end says its errors even when it has nothing else.
    cut_short = not summary.complete and summary.stopped_by != _modal.FIRST_BATCH_ERRORED
    errors, look_at = _errors_kept(st, run_id) if with_outcome or cut_short else (None, None)
    if look_at is not None and look_at != unanswered:
        nexts.append(look(idx.word_for(run_id), look_at))
    if verdict == "done" and "outcomes" in facts:
        ended = facts["outcomes"]["by_name"]
        said = " · ".join(f"{_look.visible(name)} {n(k)}" for name, k in ended.items())
        details.append(("outcomes", said))
    details += [
        ("episodes with an outcome", n(with_outcome)),
        ("episodes with no outcome", n(no_outcome)),
        *([] if errors is None else [("errors", errors)]),
        ("episodes timed out", n(timed_out)),
        ("wall time", _look.fmt_duration(summary.wall_time)),
    ]
    if summary.n_infra_retried or summary.n_infra_failed:
        details.append(("infrastructure retries", n(summary.n_infra_retried)))
        details.append(("infrastructure failures", n(summary.n_infra_failed)))
    if then is not None:
        details.append(("then", then))
    payload = {
        **payload,
        "status": status,
        "rows": kept,
        "with_outcome": with_outcome,
        "no_outcome": no_outcome,
        "timed_out": timed_out,
        "wall_time_s": summary.wall_time,
        "stopped_by": summary.stopped_by,
    }
    payload.update({key: facts[key] for key in ("outcomes", "baseline") if key in facts})
    return RunResult(
        verdict=verdict,
        sentence=sentence,
        payload=payload,
        next=tuple(nexts),
        run_id=run_id,
        run_name=name,
        details=tuple(details),
        stopped=stopped,
        error=error,
    )


def _commonest_error_line(
    st: Store, run_id: str, *, kind: str | None = None
) -> tuple[str | None, str | None, int]:
    """The commonest error among the run's rows, or among those of ``kind``: its kind, the line of
    it that says what it was (a traceback's exception and its message), and how many rows have
    that line."""
    try:
        frame = st.read(run_id, meta=False)
    except StoreError:
        return None, None, 0
    rows = _errored(frame)
    lines = Counter(
        (name, _error_line(error))
        for name, error in zip(rows["kind"], rows["error"], strict=True)
        if isinstance(error, str) and kind in (None, name)
    )
    if not lines:
        return None, None, 0
    ((name, line), count) = lines.most_common(1)[0]
    return name, _look.cut(line) or None, count


@_operation
def resume(
    store: Any,
    ref: str | None = None,
    *,
    on_event: Callable[[Any], None] | None = None,
    cancel: threading.Event | None = None,
    _notes: list[str],
) -> RunResult:
    """Continue a partial run (the latest one when ``ref`` is None) from what its manifest
    recorded: its conditions, replicates and target, on this machine, asking nothing."""
    store = _opened(store)
    idx = _index(store)
    if ref is None:
        if not idx.partial:
            raise refusal(f"no partial run to resume in {store.shown}", [_first_sweep(store.root)])
        run_id = idx.partial[0].run_id
    else:
        run_id = _run_of(idx, ref, _notes)
    manifest = Store(store.root).manifest(run_id)
    if manifest.backend != "local":
        raise refusal(
            f'the run "{idx.name_of(run_id)}" ran on {shown_backend(manifest.backend)}; its image '
            "or bundle comes from its spec",
            [
                join(
                    [
                        COMMAND,
                        "sweep",
                        "SPEC.toml",
                        "--resume",
                        idx.word_for(run_id),
                        "--backend",
                        manifest.backend,
                    ]
                )
            ],
        )
    recorded = dict(manifest.environment.get("sweep") or {})
    spec = _spec_from_record(recorded, manifest)
    planned = plan.__wrapped__(spec, store=store, overrides={"resume": run_id}, _notes=_notes)
    finished: RunResult = start.__wrapped__(
        planned, on_event=on_event, cancel=cancel, _notes=_notes
    )
    return finished


def _spec_from_record(recorded: Mapping[str, Any], manifest: RunManifest) -> SweepSpec:
    retain = recorded.get("retain_traces_for")
    return SweepSpec(
        configs=tuple(dict(c) for c in recorded.get("configs", [])),
        axis_types=dict(recorded.get("axis_types", manifest.axis_types)),
        replicates=int(recorded.get("replicates", 1)),
        target_id=str(recorded.get("target_id", manifest.target_id)),
        t_unit=str(recorded.get("t_unit", manifest.t_unit)),
        retain_traces_for=None if retain is None else tuple(retain),
        duplicates_dropped=int(recorded.get("duplicates_dropped", 0)),
        declare=manifest.declared,
    )
