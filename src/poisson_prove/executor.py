"""The local executor.

Turns a ``SweepSpec`` into a completed run in the store: one seed per (config, replicate),
one call of the user's ``rollout`` per pair, every misbehavior caught and recorded as an
errored row, episodes written in resumable batches, and the run marked complete. Serial
and in-process by design; it is the reference behavior the Modal backend must match.

This module mints the four manifest fields no other module owns: ``run_id``, ``run_salt``,
``backend``, ``environment``.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
import math
import multiprocessing
import numbers
import os
import platform
import signal
import sys
import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from multiprocessing.connection import Connection
from types import FrameType
from typing import Any, cast

from poisson_prove import __version__, _cost, _look, _reason, _stop, stats
from poisson_prove import capture as capture_module
from poisson_prove._limits import Design, design
from poisson_prove._names import imported
from poisson_prove.capture import CaptureSpec, CaptureStatus, Recorder, capture, install
from poisson_prove.chaos import (
    ChaosError,
    ChaosSpec,
    ChaosStatus,
    FaultRecord,
    _ends_the_sweep,
    _installed_hooks,
    _tell_refusals,
    injecting,
)
from poisson_prove.chaos import _uninstall as chaos_uninstall
from poisson_prove.chaos import install as chaos_install
from poisson_prove.chaos import installed as chaos_installed
from poisson_prove.episode import Episode
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import (
    EpisodeRecord,
    MetaNotSerializable,
    RunManifest,
    Store,
    StoreError,
    _case_id,
    _encode_json,
    config_hash,
)
from poisson_prove.trace import (
    ALIAS_MAP_VERSION,
    OTEL_SEMCONV_VERSION,
    Declaration,
    Trace,
    TraceValidationError,
    finalize,
    merge,
)

Rollout = Callable[[Mapping[str, Any], int], Episode]

_LOG = logging.getLogger(__name__)

_TIMEOUT_ERROR = "timeout"
#: What a timed rollout's process reports when the fault the sweep declared could not be applied.
_FAULT_REFUSED = "fault refused"
_POLL_STEP_S = 0.05
_JOIN_GRACE_S = 5.0
#: How long the parent waits, after SIGTERM, for the child's handler to drain its snapshot.
_DRAIN_GRACE_S = 2.0
_PROBE_TIMEOUT_S = 60.0


class ExecutorError(Exception):
    """A run cannot be planned or executed as requested."""


class NotResumable(ExecutorError):
    """The run named by ``resume=`` cannot be continued."""


class PairMismatch(ExecutorError):
    """The run named by ``pair_with=`` cannot be paired with this spec."""


class UnderpoweredDesign(ExecutorError):
    """The design cannot resolve an effect as small as the caller accepts.

    Carries the numbers the refusal is about, so a caller can name the override it offers
    without computing anything: ``mde`` (the design's), ``accepted``, ``replicates`` (the
    design's N), ``replicates_needed`` (the smallest N reaching ``accepted``) and ``offered``
    (the ``--max-mde`` that admits this design, rounded up). ``reading`` is the test of the
    reading that failed, ``fisher`` or ``mcnemar``: a sweep paired with nothing is read both
    ways, and when both fail the refusal is the paired one's.

    When the run named by ``pair_with=`` is too small for any sweep to be paired with it at the
    accepted change, ``earlier_run`` is that run and ``earlier_replicates`` what it recorded;
    ``replicates_needed`` is then the size of a new baseline, to be swept with no ``pair_with``,
    and ``offered`` the ``--max-mde`` that admits the pair as it stands.
    """

    def __init__(
        self,
        message: str,
        *,
        mde: float | None = None,
        accepted: float | None = None,
        replicates: int | None = None,
        replicates_needed: int | None = None,
        offered: float | None = None,
        most_conditions: int | None = None,
        reading: str | None = None,
        earlier_run: str | None = None,
        earlier_replicates: int | None = None,
    ) -> None:
        super().__init__(message)
        self.most_conditions = most_conditions
        self.reading = reading
        self.earlier_run = earlier_run
        self.earlier_replicates = earlier_replicates
        self.mde = mde
        self.accepted = accepted
        self.replicates = replicates
        self.replicates_needed = replicates_needed
        self.offered = offered


# ---------- identity ----------


def derive_seed(run_salt: str, config_hash: str, replicate_index: int) -> int:
    """Deterministic 32-bit seed: SHA-256 of ``salt:hash:replicate``, first 4 bytes big-endian."""
    digest = hashlib.sha256(f"{run_salt}:{config_hash}:{replicate_index}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def new_run_salt() -> str:
    return os.urandom(8).hex()


def new_run_id(target_id: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{os.urandom(2).hex()}"


# ---------- plan ----------


@dataclass(frozen=True)
class Pair:
    config: dict[str, Any]
    config_hash: str
    replicate_index: int
    seed: int


@dataclass(frozen=True)
class Plan:
    spec: SweepSpec
    run_id: str
    run_salt: str
    backend: str
    pairs: tuple[Pair, ...]
    resumed: bool
    already_stored: int
    import_path: str | None = None
    #: What the launcher said it accepts as a minimum detectable effect, or None for "nothing
    #: was said". Set at plan time and read by the runners, exactly as ``import_path`` is: a
    #: value the CLI supplies purely so the manifest can record it. ``check_power`` reads it
    #: and never writes it.
    max_mde_accepted: float | None = None
    #: The name given at sweep time, recorded in the new run's manifest.
    name: str | None = None
    #: The note given at sweep time, recorded in the new run's manifest.
    note: str | None = None
    #: Under ``pair_with=``, the earlier run's replicates: the gate then asks the paired test, its
    #: pairs the smaller of the two runs'. None for a run paired with nothing.
    paired_replicates: int | None = None
    #: Under ``pair_with=``, the earlier run, when it recorded its replicates: the gate can then
    #: say that run, and not this sweep, is too small to pair.
    paired_with: str | None = None
    #: What this segment of the run was made from (the manifest's ``produced_by``: the version,
    #: the spec and the target with their digests, the tool, the backend). A new run's manifest
    #: records it; a resumed run keeps its manifest's and records this one in its ``resumed``
    #: event. Set by the launcher, like ``import_path``; None when nothing was given.
    produced_by: Mapping[str, Any] | None = None
    #: What the opening plan priced, recorded as a new run's ``environment.cost`` (the artifact
    #: format's 1.3): ``agent_usd_per_rollout`` and ``agent_basis`` as the spec's ``[cost]``
    #: declared them (None when it declared nothing), and ``compute_usd``, the plan's compute
    #: estimate. A resumed run keeps what its manifest recorded. Set by the launcher; None when
    #: nothing was given, and then nothing is recorded.
    cost: Mapping[str, Any] | None = None


def _all_keys(spec: SweepSpec) -> list[tuple[str, int]]:
    return [(h, k) for h in spec.cells() for k in range(spec.replicates)]


def _recorded_replicates(manifest: RunManifest) -> int | None:
    """The most replicates a run was asked for: the number it was started with
    (``environment["sweep"]["replicates"]``) or, when a resume grew it, the number that resume
    recorded before it ran anything (``environment["replicates_asked"]``) or the largest a resume
    recorded at its end (``environment["resumes"][*]["replicates_after"]``). None for a run that
    recorded none of them."""
    found: list[int] = []
    sweep = manifest.environment.get("sweep")
    if isinstance(sweep, Mapping) and sweep.get("replicates") is not None:
        found.append(int(sweep["replicates"]))
    if manifest.environment.get("replicates_asked") is not None:
        found.append(int(manifest.environment["replicates_asked"]))
    for entry in manifest.environment.get("resumes") or ():
        if isinstance(entry, Mapping) and entry.get("replicates_after") is not None:
            found.append(int(entry["replicates_after"]))
    return max(found) if found else None


def _resume_replicates(store: Store, manifest: RunManifest) -> int | None:
    """The fewest replicates a resume of this run may run: the most the run was asked for, or,
    where rows of a higher replicate are stored (a run an earlier Prove grew, stopped before that
    was recorded), the highest stored replicate plus one. None for a run that recorded
    no replicates."""
    recorded = _recorded_replicates(manifest)
    if recorded is None:
        return None
    stored, _ = store._keys_on_disk(manifest.run_id)  # noqa: SLF001
    return max([recorded, *(k + 1 for _, k in stored)])


def held_replicates(store: Store, manifest: RunManifest) -> int | None:
    """The replicates a run has for another to be paired with, the ones a resume added among them:
    the size it was started with, or more where every condition it was swept over holds more. So a
    run a resume was growing when it stopped counts what it holds, and not what it was asked for.
    None for a run that recorded no replicates."""
    sweep = manifest.environment.get("sweep")
    if not isinstance(sweep, Mapping) or sweep.get("replicates") is None:
        return _recorded_replicates(manifest)
    held = Counter(h for h, _ in store._keys_on_disk(manifest.run_id)[0])  # noqa: SLF001
    conditions = {config_hash(config) for config in sweep.get("configs") or ()} | set(held)
    return max(int(sweep["replicates"]), min((held[h] for h in conditions), default=0))


def other_seeds(store: Store, manifest: RunManifest, spec: SweepSpec) -> tuple[int, int]:
    """How many of the rows a run shares with a sweep of ``spec`` on its salt hold another seed than
    that sweep would give the same condition and replicate, and how many it shares. A tool that
    writes its own runs may store the seeds of its own jobs."""
    names = ["config_hash", "replicate_index", "seed"]
    rows = store._read_columns(manifest.run_id, names)  # noqa: SLF001
    cells = set(spec.cells())
    shared = [
        (h, k, seed)
        for h, k, seed in zip(*(rows[name].to_pylist() for name in names), strict=True)
        if h in cells and k < spec.replicates
    ]
    others = sum(seed != derive_seed(manifest.run_salt, h, k) for h, k, seed in shared)
    return others, len(shared)


def _manifest_or_raise(store: Store, run_id: str, error: type[ExecutorError]) -> RunManifest:
    try:
        return store.manifest(run_id)
    except StoreError as exc:
        raise error(f"run {run_id!r} is not in the store: {exc}") from exc


def plan(
    spec: SweepSpec,
    store: Store,
    *,
    backend: str = "local",
    run_salt: str | None = None,
    pair_with: str | None = None,
    resume: str | None = None,
    import_path: str | None = None,
    max_mde_accepted: float | None = None,
) -> Plan:
    """Build the ordered list of (config, replicate, seed) pairs for a run.

    pair_with=<run_id>: inherit that run's salt; t_unit must match, and the run cannot be one read
    in from another tool's results: it holds no seeds, so no comparison would pair the two. Nor can
    it be one that stored other seeds than its salt gives, as a tool that writes its own runs may.
    resume=<run_id>: reuse that run's id + salt; pairs = store.missing(...). The spec may give
    more replicates than the run was asked for (the resume grows it) but not fewer.
    run_salt, pair_with, resume are mutually exclusive; none -> new salt.
    import_path, when given, is recorded at manifest.environment["import_path"] by
    run_local, matching the Modal backend; the executor still receives the callable.
    max_mde_accepted rides the plan the same way, for manifest.environment["max_mde_accepted"];
    None means the launcher said nothing and the runners record DEFAULT_MAX_MDE.
    """
    options = (("run_salt", run_salt), ("pair_with", pair_with), ("resume", resume))
    given = [name for name, value in options if value is not None]
    if len(given) > 1:
        raise ExecutorError(f"{' and '.join(given)} are mutually exclusive")

    resumed = False
    already_stored = 0
    paired_replicates: int | None = None
    paired_with: str | None = None
    wanted: list[tuple[str, int]] | None = None

    if resume is not None:
        manifest = _manifest_or_raise(store, resume, NotResumable)
        if manifest.status == "complete":
            raise NotResumable(f"run {resume!r} is already complete")
        if manifest.target_id != spec.target_id:
            raise NotResumable(
                f"run {resume!r} targets {manifest.target_id!r}, spec targets {spec.target_id!r}"
            )
        if manifest.t_unit != spec.t_unit:
            raise NotResumable(
                f"run {resume!r} uses t_unit {manifest.t_unit!r}, spec uses {spec.t_unit!r}"
            )
        if dict(manifest.axis_types) != dict(spec.axis_types):
            raise NotResumable(f"run {resume!r} has different axis_types than the spec")
        recorded, declared = _recorded_cap(manifest), _spec_declaration(spec)
        if (None if recorded is None else recorded[1]) != declared:
            raise NotResumable(f"run {resume!r} {_reads(recorded)}, spec {_declares(declared)}")
        if manifest.declared != _spec_declared(spec):
            raise NotResumable(
                f"run {resume!r} {_recorded_declaration(manifest.declared)}, "
                f"spec {_declares_declaration(_spec_declared(spec))}"
            )
        recorded_replicates = _resume_replicates(store, manifest)
        if recorded_replicates is not None and spec.replicates < recorded_replicates:
            raise NotResumable(
                f"run {resume!r} has {recorded_replicates} "
                f"{_look.noun(recorded_replicates, 'replicate')}, spec gives "
                f"{spec.replicates}; a resume runs no fewer"
            )
        run_id = resume
        salt = manifest.run_salt
        wanted = store.missing(resume, _all_keys(spec))
        already_stored = len(spec.configs) * spec.replicates - len(wanted)
        resumed = True
    elif pair_with is not None:
        manifest = _manifest_or_raise(store, pair_with, PairMismatch)
        if imported(manifest.backend):
            raise PairMismatch(
                f"run {pair_with!r} was imported ({manifest.backend}) and holds no seeds, so no "
                "sweep can be paired with it; a comparison with it takes two separate samples"
            )
        if manifest.t_unit != spec.t_unit:
            raise PairMismatch(
                f"run {pair_with!r} uses t_unit {manifest.t_unit!r}, spec uses {spec.t_unit!r}"
            )
        run_id = new_run_id(spec.target_id)
        salt = manifest.run_salt
        others, shared = other_seeds(store, manifest, spec)
        if others:
            raise PairMismatch(
                f"run {pair_with!r} holds seeds of its own: {others} of the {shared} "
                f"{_look.noun(shared, 'rollout')} it shares with this sweep "
                f"{'has' if others == 1 else 'have'} another seed than this sweep would give, so "
                "no comparison could pair the two; a comparison with it takes two separate samples"
            )
        held = held_replicates(store, manifest)
        paired_replicates = held if held is not None else spec.replicates
        paired_with = pair_with if held is not None else None
    else:
        run_id = new_run_id(spec.target_id)
        salt = run_salt if run_salt is not None else new_run_salt()

    # The pairs share the lists and tables inside a condition; whatever calls a rollout copies
    # them in full first, one call at a time, so a plan does not hold a copy per rollout.
    by_hash = dict(zip(spec.cells(), spec.configs, strict=True))
    keys = wanted if wanted is not None else _all_keys(spec)
    pairs = tuple(
        Pair(
            config=dict(by_hash[h]),
            config_hash=h,
            replicate_index=k,
            seed=derive_seed(salt, h, k),
        )
        for h, k in keys
    )
    return Plan(
        spec=spec,
        run_id=run_id,
        run_salt=salt,
        backend=backend,
        pairs=pairs,
        resumed=resumed,
        already_stored=already_stored,
        import_path=import_path,
        max_mde_accepted=max_mde_accepted,
        paired_replicates=paired_replicates,
        paired_with=paired_with,
    )


# ---------- power ----------

#: The largest minimum detectable effect a sweep may carry without saying so on the command
#: line. A policy choice, stated rather than derived: the MDE at base rate 0.5 is roughly
#: ``1.98 / sqrt(N)``, so 0.20 is about a hundred replicates per cell, and below that a cell
#: cannot see a twenty-point move. It refuses **both** designs of two earlier sweeps this
#: default was checked against, both N=32, both 0.3251 -- and a default that let those through
#: would be calibrated to let everything through. One of them still produced a real finding,
#: because its effects were enormous, and that is the case ``--max-mde`` exists for: it
#: proceeds under ``--max-mde 0.35``, which states on the command line that it was only ever
#: looking for effects bigger than thirty-five points.
#:
#: Deliberately not readable from the environment: a threshold set once in a shell profile is a
#: threshold nobody ever sees again, which is the defect this gate exists to fix.
DEFAULT_MAX_MDE: float = 0.20

#: The bisection for the suggested replicate count never needs to look past this.
_N_SEARCH_LIMIT = 1 << 62


def _offered_override(mde: float) -> float:
    """The ``--max-mde`` value the refusal tells the reader to paste, and it has to work.

    Rounded **up** at four decimals, which is the precision the pre-flight prints. Rounding to
    nearest is the trap: the true MDE at N=32 is 0.32510999..., the pre-flight shows 0.3251,
    and ``--max-mde 0.3251`` refuses the same design again. A message whose one instruction
    does not work is the whole interaction failing.
    """
    offered = math.ceil(mde * 1e4) / 1e4
    # ``mde * 1e4`` can round down across a four-decimal boundary; the offer has to clear the
    # gate, so it is checked rather than argued.
    return offered if offered >= mde else offered + 1e-4


#: The comparison's default ``q``: the gate asks each lone condition's flag at ``q / M``.
_GATE_Q = 0.05


def _design_events(declared: Declaration | None) -> int:
    """The count of the events a comparison of a sweep will test: the outcomes it
    declares failures or successes; with no kinds, its declared outcomes but one; with no
    outcomes, one."""
    if declared is None:
        return 1
    kinds = len(declared.failures) + len(declared.successes)
    if kinds:
        return kinds
    return max(1, len(declared.outcomes) - 1)


def _design(spec: SweepSpec, *, threshold: float, paired_replicates: int | None) -> Design:
    """The gate's reading of a design: Fisher's test, or the paired test with
    independent arms when the run is paired with an earlier one, over the conditions times the
    events, with its limit at its worst base rate and whether the accepted change passes."""
    test = "fisher" if paired_replicates is None else "mcnemar"
    n_a = spec.replicates if paired_replicates is None else paired_replicates
    return design(
        conditions=len(spec.configs),
        events=_design_events(_spec_declared(spec)),
        n_a=n_a,
        n_b=spec.replicates,
        threshold=threshold,
        q=_GATE_Q,
        power=stats.POWER,
        test=test,
    )


def _plan_design(p: Plan) -> Design:
    """The gate's reading of the plan's design at the change the launcher accepts: the one the
    run records. For a run paired with nothing that is Fisher's."""
    return _design(p.spec, threshold=_accepted_mde(p), paired_replicates=p.paired_replicates)


def _sized_for_a_pair(p: Plan) -> bool:
    """Whether the gate also reads the plan as the first half of a pair: a sweep that is neither
    paired with an earlier run nor a resume. The sweep paired with it afterwards is read with the
    paired test, which can need more replicates than Fisher's, so a first sweep passes only when
    both readings do and the pair is never refused for its size."""
    return p.paired_replicates is None and not p.resumed


def _paired_reading(spec: SweepSpec, *, threshold: float) -> Design:
    """The reading of a sweep paired with this one on the same spec: the paired test, both arms and
    the pairs the spec's replicates."""
    return _design(spec, threshold=threshold, paired_replicates=spec.replicates)


def _plan_paired(p: Plan) -> Design | None:
    """The second reading of a first sweep at the change the launcher accepts; None for a paired
    sweep and for a resume, which have one reading."""
    if not _sized_for_a_pair(p):
        return None
    return _paired_reading(p.spec, threshold=_accepted_mde(p))


def _design_record(p: Plan) -> dict[str, Any]:
    """What a new run's manifest records as ``design_mde`` on every backend."""
    return _plan_design(p).record()


def _recorded_design(manifest: RunManifest) -> dict[str, Any] | None:
    """The design limit a run recorded at sweep time; for a run that recorded none (every
    0.0.1 run), the gate's reading of its recorded replicates, conditions and declaration,
    computed now and labelled so. None when the run recorded no replicates."""
    recorded = manifest.environment.get("design_mde")
    if isinstance(recorded, Mapping) and "test" in recorded:
        return {**dict(recorded), "computed_at_read_time": False}
    sweep = manifest.environment.get("sweep")
    if not isinstance(sweep, Mapping) or sweep.get("replicates") is None:
        return None
    replicates = int(sweep["replicates"])
    accepted = manifest.environment.get("max_mde_accepted")
    found = design(
        conditions=max(1, len(sweep.get("configs") or ())),
        events=_design_events(manifest.declared),
        n_a=replicates,
        n_b=replicates,
        threshold=DEFAULT_MAX_MDE if accepted is None else float(accepted),
        q=_GATE_Q,
        power=stats.POWER,
        test="fisher",
    )
    return {**found.record(), "computed_at_read_time": True}


def _fewest(start: int, passes: Callable[[int], bool]) -> int:
    """The fewest replicates above ``start`` at which ``passes`` holds, by doubling then bisection:
    an N that passes whose N - 1 does not. A count passes the gate only when every larger count
    does, so there is one such N and the bisection finds it."""
    lo, hi = start, max(start + 1, 2)
    while not passes(hi) and hi < _N_SEARCH_LIMIT:
        lo, hi = hi, hi * 2
    while lo + 1 < hi:
        middle = (lo + hi) // 2
        if passes(middle):
            hi = middle
        else:
            lo = middle
    return hi


def _passes_both(spec: SweepSpec, accepted: float) -> Callable[[int], bool]:
    """Whether a first sweep of ``n`` replicates passes Fisher's reading and the paired one."""

    def passes(n: int) -> bool:
        resized = replace(spec, replicates=n)
        return (
            _design(resized, threshold=accepted, paired_replicates=None).passes
            and _paired_reading(resized, threshold=accepted).passes
        )

    return passes


def _smallest_passing(
    spec: SweepSpec,
    accepted: float,
    paired_replicates: int | None,
    *,
    both: bool = False,
    earlier_recorded: bool = True,
) -> int:
    """The fewest replicates of this sweep at which the gate passes ``accepted``. For a first
    sweep (``both``) each N is read both ways. Under ``--pair-with`` the earlier run stays at the
    replicates it recorded, as the gate itself holds it: more replicates of this sweep never make
    a pair longer than its earlier run. An earlier run that recorded no replicates is read at
    this sweep's, so there it moves with N."""
    if both:
        return _fewest(spec.replicates, _passes_both(spec, accepted))

    def passes(n: int) -> bool:
        resized = replace(spec, replicates=n)
        earlier = paired_replicates
        if earlier is not None and not earlier_recorded:
            earlier = n
        return _design(resized, threshold=accepted, paired_replicates=earlier).passes

    return _fewest(spec.replicates, passes)


def _smallest_accepted(
    spec: SweepSpec, accepted: float, paired_replicates: int | None, *, both: bool = False
) -> float | None:
    """The smallest ``--max-mde`` at three decimals, at or above ``accepted``, that admits the
    design as it stands (for a first sweep, ``both``, under both readings); None when only 1, which
    accepts any design, would. A larger accepted change only makes the gate easier to pass (more
    power at it, fewer base rates with room), so a bisection over thousandths finds it."""

    def passes(thousandths: int) -> bool:
        threshold = thousandths / 1000
        if not _design(spec, threshold=threshold, paired_replicates=paired_replicates).passes:
            return False
        return not both or _paired_reading(spec, threshold=threshold).passes

    lo, hi = max(1, math.ceil(accepted * 1000 - 1e-9)), 999
    if not passes(hi):
        return None
    while lo < hi:
        middle = (lo + hi) // 2
        if passes(middle):
            hi = middle
        else:
            lo = middle + 1
    return lo / 1000


def _most_conditions(found: Design) -> int:
    """How many conditions could each be flagged alone at these replicates under a reading: the
    family whose level q / (K E) is still above the smallest p."""
    return max(0, math.ceil(_GATE_Q / (found.p_min * found.events)) - 1)


def check_power(p: Plan, *, max_mde: float | None = None) -> None:
    """Refuse a design that cannot resolve an effect as small as the caller accepts.

    The gate: a design passes when a change of the accepted size, from every
    base rate with room for it, would be flagged in one condition alone at the stated power.
    ``max_mde=None`` means ``DEFAULT_MAX_MDE``; any value above 0 and up to 1 is accepted, and 1
    admits every design. On the passing path it returns None and does nothing at all --
    it never prints, never touches the store, and never mutates the plan.

    Which test reads the design: a sweep paired with an earlier run, the paired test, its pairs
    the smaller of the two runs' replicates; a resume, Fisher's test, as the run was planned; a
    sweep that is neither, both, Fisher's and the paired test with both arms the spec's
    replicates, and it passes only when both do. So the sweep paired with it afterwards, on the
    same spec and replicates, is never refused for its size. Nothing is estimated from data.

    Raises ``UnderpoweredDesign`` carrying the reading that failed (the paired one when both do),
    the replicates that pass and, unless only 1 does, the ``--max-mde`` that admits the design;
    a design in which no lone condition can be flagged is refused with the smallest possible p,
    the level a flag needs, and no ``--max-mde`` offer. Under ``pair_with=``, when the earlier
    run is too small for any sweep paired with it to pass, the refusal names that run, and its
    replicates are those of a new baseline.

    The range check on ``max_mde`` lives here rather than in the CLI, by exact analogy with
    the comparison's ``0 < q < 1`` in ``diff.py``: the CLI parses a float and decides nothing
    statistical.
    """
    accepted = DEFAULT_MAX_MDE if max_mde is None else float(max_mde)
    if not 0.0 < accepted <= 1.0:
        raise _reason.tagged(
            ExecutorError(f"--max-mde must be above 0 and at most 1, got {accepted!r}"), "option"
        )
    both = _sized_for_a_pair(p)
    found = _design(p.spec, threshold=accepted, paired_replicates=p.paired_replicates)
    paired = _paired_reading(p.spec, threshold=accepted) if both else None
    if paired is not None and not paired.passes:
        named = paired
    elif not found.passes:
        named = found
    else:
        return
    n = p.spec.replicates
    if p.paired_with is not None and p.paired_replicates is not None:
        _refuse_a_short_earlier_run(p, accepted)
    needed = _smallest_passing(
        p.spec,
        accepted,
        p.paired_replicates,
        both=both,
        earlier_recorded=p.paired_with is not None,
    )
    if named.mde is None:
        # Fisher's smallest p is never above the paired test's, so where both readings are asked
        # the paired one is the one that cannot flag; the count offered is the smaller of the two.
        most = min(_most_conditions(d) for d in (found, paired) if d is not None)
        where = " in a sweep paired with this one" if named is paired else ""
        test = " of the paired test" if named is paired else ""
        raise UnderpoweredDesign(
            f"no single condition of this design can be flagged{where}: with {n} "
            f"{_look.noun(n, 'replicate')} a side the smallest possible p{test} is "
            f"{_look.fmt_p(named.p_min)}, and a flag needs less than "
            f"{_look.fmt_p(named.level)} (q {_GATE_Q:g} over {named.family} "
            f"{_look.noun(named.family, 'test')})",
            mde=math.nan,
            accepted=accepted,
            replicates=n,
            replicates_needed=needed,
            offered=None,
            most_conditions=most,
            reading=named.test,
        )
    if named.passes_alone and named.refused_above is not None:
        # The count reaches the power and a larger one does not: its own limit is under the
        # accepted change, so the sentence names the count that falls short and not the limit.
        sentence = (
            f"with {n} {_look.noun(n, 'replicate')} a side one condition alone would be flagged "
            f"{_look.times_in(named.power)} for a change of {accepted:.3f}, but with "
            f"{named.refused_above} it would not, and a design passes only when every larger "
            "count passes too"
        )
    elif named is paired:
        sentence = (
            f"a sweep paired with this one would flag a change of {named.mde:.3f} at its worst "
            f"base rate, {named.base_rate:.3f}"
        )
    else:
        sentence = (
            f"one condition alone would be flagged for a change of {named.mde:.3f} at its worst "
            f"base rate, {named.base_rate:.3f}"
        )
    lone = named.passes_alone and named.refused_above is not None
    # A person who set no --max-mde accepted nothing: the number is the default.
    accepts = "the most accepted by default is" if max_mde is None else "you accept"
    raise UnderpoweredDesign(
        f"underpowered design: {sentence}" + ("" if lone else f", and {accepts} {accepted:.3f}"),
        mde=named.mde,
        accepted=accepted,
        replicates=n,
        replicates_needed=needed,
        offered=_smallest_accepted(p.spec, accepted, p.paired_replicates, both=both),
        reading=named.test,
    )


def _refuse_a_short_earlier_run(p: Plan, accepted: float) -> None:
    """Under ``pair_with=``, raise when the earlier run is the short side: when a sweep of this
    spec with as many replicates as that run recorded still could not be paired with it at
    ``accepted``. More replicates of this sweep would be refused again, so what the refusal
    carries is a new baseline's size, the fewest replicates above the earlier run's at which a
    first sweep passes both readings, and the accepted change that admits the pair as it stands.
    Returns when the earlier run is long enough, and this sweep is the short side."""
    earlier = p.paired_replicates
    assert earlier is not None and p.paired_with is not None
    at_its_size = replace(p.spec, replicates=earlier)
    if _paired_reading(at_its_size, threshold=accepted).passes:
        return
    needed = _fewest(earlier, _passes_both(p.spec, accepted))
    stands = _design(p.spec, threshold=accepted, paired_replicates=earlier)
    raise UnderpoweredDesign(
        f"underpowered design: run {p.paired_with!r} has {earlier} "
        f"{_look.noun(earlier, 'replicate')}, and a sweep paired with it needs {needed} on both "
        "sides",
        mde=math.nan if stands.mde is None else stands.mde,
        accepted=accepted,
        replicates=p.spec.replicates,
        replicates_needed=needed,
        offered=_smallest_accepted(p.spec, accepted, earlier) if stands.flaggable else None,
        most_conditions=None if stands.flaggable else _most_conditions(stands),
        reading=stands.test,
        earlier_run=p.paired_with,
        earlier_replicates=earlier,
    )


def _capture_line(spec: CaptureSpec | None) -> str | None:
    """The one ``Capture:`` line of the pre-flight, or None when nothing was requested.

    Capture turns on only what the user named, so the pre-flight names it back to them before
    the prompt. Building this line activates nothing.
    """
    if spec is None:
        return None
    named = ", ".join(spec.instrument) if spec.instrument else "none (OTel API only)"
    return f"Capture: on · instrument: {named} · content: {'on' if spec.content else 'off'} · " + (
        "no span cap" if spec.max_spans is None else f"max {spec.max_spans} spans/episode"
    )


def _sweep_line(spec: SweepSpec) -> str:
    """A plan's ``Sweep:`` line: the axes, the cells they make, the replicates and the rollouts."""
    axes, cells, total = len(spec.axis_types), len(spec.configs), spec.total_rollouts()
    return (
        f"Sweep: {axes} {'axis' if axes == 1 else 'axes'} · {cells} {_look.noun(cells, 'cell')} · "
        f"N={spec.replicates} → {total} {_look.noun(total, 'rollout')}"
    )


def preflight(
    p: Plan,
    *,
    cost_estimate: str | None = None,
    max_rollouts: int | None = None,
    max_cost: float | None = None,
) -> str:
    """Text block describing the run. Non-interactive; the CLI prints it and asks.

    The ``Cost:`` line is the agent's own calls as the spec's ``[cost]`` table declares them,
    times the rollouts left (at most ``max_rollouts``), or the words that they are not priced;
    this machine adds nothing. ``max_cost`` is the cap the line names, when one was given."""
    spec = p.spec
    if cost_estimate is None:
        cost_estimate = _cost.local_line(_cost.agent_of(spec, len(p.pairs), max_rollouts), max_cost)
    lines = [
        _sweep_line(spec),
        f"Backend: {p.backend} · target: {spec.target_id} · t_unit: {spec.t_unit}",
        f"Cost: {cost_estimate}",
    ]
    capture_line = _capture_line(spec.capture)
    if capture_line is not None:
        lines.append(capture_line)
    if p.resumed:
        lines.append(f"Resuming {p.run_id}: {p.already_stored} stored, {len(p.pairs)} to run")
    return "\n".join(lines) + "\n"


# ---------- per-episode execution ----------

# Outcome of one rollout call: ("ok", episode_dict) | ("error", payload) | ("timeout", payload).
# Two payload shapes for the two errored kinds, read kind first: the timeout payload is the
# trace dict the terminated child drained, or None; the error payload is the traceback text
# (or "rollout returned <type>, expected Episode"), or -- with a capture call and a trace --
# {"error": text, "meta": {"trace": trace_dict}}, exactly those two keys.
_Outcome = tuple[str, Any]


def _episode_id(config_hash: str, replicate_index: int) -> str:
    """The value stamped as ``poisson_prove.episode``. One spelling, both backends."""
    return f"{config_hash}:{replicate_index}"


@dataclass(frozen=True)
class _CaptureCall:
    """What one episode needs to capture: the request and the two routing keys."""

    spec: CaptureSpec
    run_id: str
    episode_id: str


@dataclass(frozen=True)
class _ChaosCall:
    """What one episode needs to inject: the declared fault, which is a run constant."""

    spec: ChaosSpec


def _merge_capture(meta: dict[str, Any], captured: dict[str, Any]) -> None:
    """Land the captured trace in ``meta["trace"]``, never at the cost of the episode.

    Absent: attach. A valid ``poisson-prove.trace/1`` dict: merge. A ``span_id`` collision: keep
    the rollout's trace, drop the capture, warn once — rewriting span ids to dodge the
    collision would violate the trace schema's "``parent_id`` is never rewritten", and an
    errored row is far worse than a missing trace. Anything else in ``meta["trace"]``: leave it
    exactly as the rollout wrote it.
    """
    existing = meta.get("trace")
    if existing is None:
        meta["trace"] = captured
        return
    try:
        own = Trace.from_dict(existing)
    except TraceValidationError as exc:
        _LOG.warning("capture: meta['trace'] is not a trace dict, keeping it as written: %s", exc)
        return
    try:
        merged = merge(own, Trace.from_dict(captured))
    except TraceValidationError as exc:
        _LOG.warning("capture: keeping the rollout's own trace, dropping the capture: %s", exc)
        return
    meta["trace"] = merged.to_dict()


def _errored(text: str, recorder: Recorder | None) -> str | dict[str, Any]:
    """The error payload: the two-key dict when the recorder holds a trace, the text otherwise.

    ``text`` is already in hand -- ``format_exc()`` runs before this is called -- so a
    ``to_meta()`` that raises can neither replace it nor turn one error into another; it is
    guarded exactly as ``_classify`` guards the ok row. Rule zero (``to_meta()`` is None: no
    span, no drops) is the text too, never a dict with an empty meta.
    """
    if recorder is None:
        return text
    try:
        captured = recorder.to_meta()
    except Exception as exc:  # noqa: BLE001 - a capture never turns one error into another
        _LOG.warning("capture: dropping the capture for this errored episode: %r", exc)
        return text
    if captured is None:
        return text
    return {"error": text, "meta": {"trace": captured}}


def _written_out(text: str) -> str:
    """``text`` as a store can hold it: a character that is not valid Unicode (half of a pair, or
    a byte of a file name that was not UTF-8) is written out, as ``\\udcff``."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def _unstorable(meta: Mapping[str, Any]) -> str | None:
    """Why the store cannot write ``meta``, in one line that names the key; None when it can. The
    store's own encoder is asked, so what is judged here is what a write would do. JSON takes any
    text; the case id has a column of its own, which takes only valid Unicode."""
    try:
        _encode_json(meta, "meta")
        case = _case_id(meta)
        if case is None or _written_out(case) == case:
            return None
        why = f"meta.case_id is not valid Unicode: {case}"
    except MetaNotSerializable as exc:
        why = str(exc)
    except Exception as exc:  # noqa: BLE001 - a value the encoder fails on without naming it
        why = f"{type(exc).__name__}: {exc}"
        for key, value in meta.items():
            try:
                _encode_json({key: value}, "meta")
            except Exception as inner:  # noqa: BLE001
                why = f"meta.{key}: {type(inner).__name__}: {inner}"
                break
    # The reason is stored as the row's error, so it is text a store can hold.
    return _written_out(" ".join(why.split()))


def _plain(meta: Mapping[str, Any]) -> dict[str, Any]:
    """``meta``, which the store can write, as the store writes it: JSON's own types alone."""
    return cast("dict[str, Any]", json.loads(_encode_json(meta, "meta")))


def _unstorable_error(why: str) -> str:
    """The error of a row whose ``meta`` cannot be stored, in the words of ``sweep --try``. It
    starts with a kind, as the text of anything a rollout raised ends with one."""
    return (
        f"{MetaNotSerializable.__name__}: the rollout returned an Episode whose meta cannot be "
        f"stored: {why}"
    )


def _not_unicode(outcome: str | None) -> str | None:
    """Why the store cannot write ``outcome``, in the words of ``sweep --try``; None when it can."""
    if outcome is None or _written_out(outcome) == outcome:
        return None
    return (
        "the rollout returned an Episode whose outcome is not valid Unicode: "
        f"{_written_out(outcome)}"
    )


def _judged(outcome: _Outcome) -> _Outcome:
    """A finished rollout's outcome, or an errored one when its ``meta`` cannot be stored.

    Judged where the rollout ran, because a value the store refuses may not cross to the process
    that stores either: a function in ``meta`` ended a timed rollout's process, and a value of the
    agent's own class cannot be read where the agent is not installed. For the same reasons a
    ``meta`` the store takes leaves as the plain JSON it is stored as, and an outcome as plain
    text: a dict that counts from a function, or a string of the agent's own class, is one the
    store takes and a process may not be able to send. The trace is left to ``_storable``, which
    knows whether the run keeps it; an errored row keeps it here as one that raised does."""
    kind, payload = outcome
    if kind != "ok":
        return outcome
    meta = dict(payload["meta"])
    trace = meta.pop("trace", None)
    why = _unstorable(meta)
    if why is None:
        plain = _plain(meta)
        # ``str.__str__``, since the agent's own class may print itself in other words.
        return kind, {
            **payload,
            "outcome": str.__str__(payload["outcome"]),
            "meta": plain if trace is None else {**plain, "trace": trace},
        }
    text = _unstorable_error(why)
    return ("error", text if trace is None else {"error": text, "meta": {"trace": trace}})


def _classify(result: Any, recorder: Recorder | None = None) -> _Outcome:
    if not isinstance(result, Episode):
        # The capture block completed normally and the recorder is full: the same payload a
        # raise takes, around the existing text.
        text = f"rollout returned {type(result).__name__}, expected Episode"
        return ("error", _errored(text, recorder))
    episode_dict = result.to_dict()
    if recorder is not None:
        try:
            captured = recorder.to_meta()
            if captured is not None:
                _merge_capture(episode_dict["meta"], captured)
        except Exception as exc:  # noqa: BLE001 - a capture never errors an ok episode
            _LOG.warning("capture: dropping the capture for this episode: %r", exc)
    return ("ok", episode_dict)


def _refused(exc: Exception, chaos_call: _ChaosCall | None) -> bool:
    """Whether what a rollout raised is the declared fault's refusal and not its own error."""
    return (
        chaos_call is not None
        and isinstance(exc, ChaosError)
        and _ends_the_sweep(chaos_call.spec, exc)
    )


def _call_in_process(
    rollout: Rollout,
    config: dict[str, Any],
    seed: int,
    capture_call: _CaptureCall | None = None,
    chaos_call: _ChaosCall | None = None,
) -> _Outcome:
    """The one funnel every execution path goes through.

    Local-no-timeout calls this in the caller's process, local-with-timeout inside the forked
    child, and both ``worker_batch`` branches the same two ways. Capture is installed here, so
    on the forking paths it is installed in the child and never in the forking parent,
    and the trace is merged before the outcome tuple is built and therefore before anything
    is pickled.

    Injection is scoped here too, *inside* the capture block, so a span the recorder opened is
    already current when a call is intercepted and the fault can be stamped on it. A
    ``ChaosError`` is the one exception that is not turned into an errored episode: a run that
    could not apply the fault it declared is not a measurement of anything, so it propagates
    and the run fails as a run, whether the seam raised it on the way out or the rollout let it
    through. Where the fault is not meant (see ``_ends_the_sweep``) it is the rollout's own error,
    like any other.
    """
    if chaos_call is not None:
        # Memoized, so this is inert in a forked child, which inherited the parent's patched
        # client along with its memo. It is not inert under ``spawn``, where the child has
        # its own interpreter: without it the block would open over an unpatched client and
        # the faulted arm would run as a second control arm.
        chaos_install(chaos_call.spec)

    chaos_scope: contextlib.AbstractContextManager[list[FaultRecord]] = (
        contextlib.nullcontext([]) if chaos_call is None else injecting(chaos_call.spec, seed)
    )
    if capture_call is None:
        with chaos_scope:
            try:
                return _judged(_classify(rollout(config, seed)))
            except Exception as exc:
                if _refused(exc, chaos_call):
                    raise
                return ("error", traceback.format_exc())
    install(capture_call.spec)  # once per process; inert and memoized after the first call
    try:
        with capture(capture_call.run_id, capture_call.episode_id) as recorder, chaos_scope:
            try:
                return _judged(_classify(rollout(config, seed), recorder))
            except Exception as exc:
                if _refused(exc, chaos_call):
                    raise
                # Caught inside the block: the rollout's own spans have already ended (their
                # ``with`` blocks ran before the exception reached here), the recorder is in
                # scope and its bucket is still open. The traceback first -- nothing that runs
                # after it may replace what the user needs -- then the trace, if there is one.
                text = traceback.format_exc()
                return ("error", _errored(text, recorder))
    except ChaosError:
        raise
    except Exception:  # capture() itself failed to open or close: the text, as today
        return ("error", traceback.format_exc())


def _arm_drain(drain: Connection) -> None:
    """Install the child's SIGTERM handler: snapshot, send on the drain pipe, ``os._exit``.

    Only a child with a capture call gets one (a run that did not ask keeps the default
    disposition, and this is the only place the child's signal state is touched). The handler
    runs between two bytecodes of whatever the rollout was doing, so it never returns into it
    -- no ``finally`` blocks, no ``atexit``; the rollout is the thing that hung -- and never
    raises: whatever fails inside it, the parent sees the pipe close and records
    ``("timeout", None)``, exactly as it did before the drain existed.
    """

    def handler(signum: int, frame: FrameType | None) -> None:
        payload: Any = None
        try:
            payload = capture_module._snapshot(_TIMEOUT_ERROR)
        except BaseException:  # noqa: BLE001 - the drain is best effort
            payload = None
        try:
            drain.send((_TIMEOUT_ERROR, payload))
        except BaseException:  # noqa: BLE001 - nothing arriving is today's outcome
            pass
        finally:
            os._exit(1)

    signal.signal(signal.SIGTERM, handler)


def _start_held(proc: Any) -> None:
    """Start ``proc`` with every stop signal held, and deliver one that came once the child
    exists. Called inside the ``try`` whose ``finally`` ends the child.

    Python runs its after-fork callbacks inside ``os.fork()`` and never raises what they raise:
    an interrupt taken in logging's callback is printed and dropped, and one taken in the
    warning 3.12 and later give about a fork with threads is dropped without a word. The sweep
    then runs on as if no one had asked it to stop. One taken just after the fork, before the
    caller's ``try``, leaves the child running with nothing to end it. So while the child starts
    a signal is only noted, and it is delivered here, as itself, from inside the caller's ``try``.
    """
    held = _stop.Held()
    try:
        proc.start()
    finally:
        held.release()


def _signal_child(proc: Any, *, kill: bool, group: bool) -> None:
    """Ask the child to end (SIGTERM), or with ``kill`` end it (SIGKILL); with ``group``, every
    process of the session it leads as well. A child that has not made its session yet has no
    group, and where there are no process groups there is none to signal: the child alone is."""
    if group and hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, signal.SIGKILL if kill else signal.SIGTERM)
            return
        except (ProcessLookupError, PermissionError):
            pass
    if kill:
        proc.kill()
    else:
        proc.terminate()


def _end_child(proc: Any, *, group: bool, after_term: Callable[[], None] | None = None) -> None:
    """End a rollout's or a capture check's process and reap it: SIGTERM, ``_JOIN_GRACE_S`` to
    go, then SIGKILL. With ``group`` the signals go to everything in the child's own session,
    so what the child started ends with it, also when the child itself went at once.
    ``after_term`` runs between the SIGTERM and the wait (the drain of a child that sends its
    trace from its SIGTERM handler)."""
    if proc.pid is None:
        return  # the start itself failed: there is no child to end
    if proc.is_alive():
        _signal_child(proc, kill=False, group=group)
        if after_term is not None:
            after_term()
        proc.join(_JOIN_GRACE_S)
        if proc.is_alive():
            _signal_child(proc, kill=True, group=group)
            proc.join()
    else:
        proc.join(_JOIN_GRACE_S)
    if group and hasattr(os, "killpg"):
        # What the child started and SIGTERM did not end. The group's id is not given to
        # another process while one of its members is alive.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)


def _await_report(proc: Any, conn: Connection, deadline: float) -> tuple[str, Any]:
    """Wait for what the child sends on ``conn``: ``("reported", value)``; ``("died", code)``
    for a child that ended without sending (killed, ``os._exit``, a crash in native code);
    ``("late", None)`` once ``deadline`` has passed with the child still running."""
    while True:
        remaining = deadline - time.perf_counter()
        try:
            if conn.poll(min(_POLL_STEP_S, max(remaining, 0.0))):
                return "reported", conn.recv()
        except (EOFError, OSError):
            # The child's end of the pipe closed with nothing sent: it is gone, or going.
            proc.join(_JOIN_GRACE_S)
            return "died", proc.exitcode
        if not proc.is_alive():
            try:
                if conn.poll():
                    return "reported", conn.recv()
            except (EOFError, OSError):
                pass
            return "died", proc.exitcode
        if remaining <= 0.0:
            return "late", None


def _flush_output() -> None:
    """Send on what the interpreter still holds of this process's output: ``sys.stdout`` and
    ``sys.stderr``, and the streams it started with, where a script has replaced those."""
    for stream in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
        with contextlib.suppress(Exception):
            stream.flush()  # type: ignore[union-attr]


def _child_main(
    conn: Connection,
    drain: Connection,
    rollout: Rollout,
    config: dict[str, Any],
    seed: int,
    capture_call: _CaptureCall | None = None,
    chaos_call: _ChaosCall | None = None,
    own_session: bool = False,
) -> None:
    # A session of its own, and the stop signals back at their defaults: a signal sent to the
    # sweep's process group does not reach the rollout, and the sweep ends this process, with
    # everything the rollout started, by signalling its group.
    _stop.in_child(own_session=own_session)
    # The drain pipe always arrives; only a child with a capture call arms the handler
    # that writes to it, so a run that did not ask keeps the default SIGTERM disposition.
    if capture_call is not None:
        _arm_drain(drain)
    one_report = threading.Lock()
    reported = False

    def report(outcome: _Outcome) -> None:
        # The parent ends this process the moment it has the outcome, so what the rollout wrote
        # and the interpreter still holds in a buffer goes out first, or it is lost.
        nonlocal reported
        with one_report:
            if reported:
                return
            _flush_output()
            conn.send(outcome)
            reported = True

    def refused(error: ChaosError) -> None:
        # Told as it is made, from inside the rollout: one that keeps asking would run into its
        # limit, and be stored as an episode that took too long.
        with contextlib.suppress(OSError):
            report((_FAULT_REFUSED, str(error)))

    if chaos_call is not None:
        _tell_refusals(refused)
    try:
        outcome = _call_in_process(rollout, config, seed, capture_call, chaos_call)
    except ChaosError as exc:
        # Not this episode's error: the parent raises it, and the sweep ends as it does when the
        # rollout runs in the sweep's own process.
        outcome = (_FAULT_REFUSED, str(exc))
    except BaseException:  # noqa: BLE001 - the child must always report
        outcome = ("error", traceback.format_exc())
    try:
        try:
            report(outcome)
        except Exception:
            # An outcome is packed whole before any of it is sent, so nothing was. A value in the
            # trace cannot leave this process: a trace that can be stored is sent as it is stored.
            # One that cannot is the reason the row gives, unless the row is an error already: that
            # one keeps its own reason and goes without the trace.
            kind, payload = outcome
            if not isinstance(payload, dict):
                raise
            why = _unstorable(payload["meta"])
            if why is None:
                report((kind, {**payload, "meta": _plain(payload["meta"])}))
            else:
                report(("error", _unstorable_error(why) if kind == "ok" else payload["error"]))
    finally:
        conn.close()


def _probe_main(conn: Connection, spec: CaptureSpec, own_session: bool = False) -> None:
    _stop.in_child(own_session=own_session)
    try:
        status = install(spec)
    except BaseException:  # noqa: BLE001 - the child must always report
        status = CaptureStatus(
            requested=True, active=False, reason=traceback.format_exc(), instrumented=()
        )
    try:
        conn.send(status)
    finally:
        conn.close()


def _forks(ctx: Any) -> bool:
    """Whether ``ctx`` starts a child by forking. Only a forked child is given a session of
    its own; where a child is spawned it stays in the sweep's."""
    return bool(ctx.get_start_method() == "fork")


def _capture_probe(spec: CaptureSpec, *, own_session: bool = False) -> CaptureStatus:
    """What ``install()`` will do in the episode children, measured by doing it in one.

    A forking path must not install in the parent, so the host cannot learn the status by
    installing. It learns it by forking one throwaway child that installs exactly as every
    episode child will, from the same inherited state. Reporting the request alone would leave
    the manifest saying ``active=False`` for a run whose rows all carry traces.

    The child is ended as a rollout's is, with SIGKILL when it outlives SIGTERM: one that
    reported and then stayed, or never reported and ignores SIGTERM, is gone before this returns.
    ``own_session`` is ``_call_with_timeout``'s.
    """
    ctx = _mp_context()
    own_session = own_session and _forks(ctx)
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_probe_main, args=(child_conn, spec, own_session))
    reported: Any = None
    try:
        _start_held(proc)
        child_conn.close()
        how, value = _await_report(proc, parent_conn, time.perf_counter() + _PROBE_TIMEOUT_S)
        if how == "reported":
            reported = value
    finally:
        parent_conn.close()
        child_conn.close()
        _end_child(proc, group=own_session)
        if proc.pid is not None:
            proc.close()
    if isinstance(reported, CaptureStatus):
        return reported
    return CaptureStatus(
        requested=True,
        active=False,
        reason="the capture probe child reported nothing",
        instrumented=(),
    )


def _drain(conn: Connection) -> dict[str, Any] | None:
    """The trace the terminated child sent on the drain pipe inside ``_DRAIN_GRACE_S``, or None.

    ``poll`` returns on data or on EOF -- the handler's ``os._exit`` closes the child's end --
    so only a child that ignores the signal, or hangs inside its own snapshot, costs the grace;
    both then end at the parent's ``kill()`` as today.
    """
    try:
        if not conn.poll(_DRAIN_GRACE_S):
            return None
        kind, payload = conn.recv()
    except Exception:  # noqa: BLE001 - EOF or a half-written pickle: no trace, as today
        return None
    return payload if kind == _TIMEOUT_ERROR and isinstance(payload, dict) else None


def _call_with_timeout(
    rollout: Rollout,
    config: dict[str, Any],
    seed: int,
    timeout: float,
    ctx: Any,
    capture_call: _CaptureCall | None = None,
    chaos_call: _ChaosCall | None = None,
    *,
    own_session: bool = False,
) -> _Outcome:
    """One rollout in a process of its own, ended if it runs past ``timeout``.

    With ``own_session``, which a sweep on this machine asks for, a forked process leads a
    session of its own. A signal sent to the sweep's process group (a terminal's Ctrl-C) does
    not reach it, and when the sweep ends it early, at a timeout or because the sweep itself is
    interrupted, everything it started goes with it. A worker's batch does not ask: there the
    process stays in the worker's group, which whatever ends the worker ends whole. A process
    that ends without reporting (killed, ``os._exit``, a crash in native code) is one errored
    outcome that gives its exit code; the sweep goes on. A fault that could not be applied there
    is raised here as its ``ChaosError``, once the process has ended.
    """
    own_session = own_session and _forks(ctx)
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    # The drain: a second pipe, because the outcome pipe may be mid-send when SIGTERM lands and
    # two writers on one pipe interleave. Created beside the outcome pipe on every call, capture
    # call or not: the handler that writes to it exists only with a capture call, and a
    # handler whose channel might not exist is a state that costs an afternoon the first time
    # the two conditions are computed slightly differently. The pipe is cheap; only the handler
    # and the parent's poll below are gated on the capture call.
    drain_parent, drain_child = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_child_main,
        args=(
            child_conn,
            drain_child,
            rollout,
            config,
            seed,
            capture_call,
            chaos_call,
            own_session,
        ),
    )
    outcome: _Outcome | None = None
    # A forked process has a copy of whatever output waits here, and sends it on as its own when
    # it reports.
    _flush_output()
    try:
        _start_held(proc)
        child_conn.close()
        drain_child.close()  # or poll() never sees EOF and the grace is always paid in full
        how, value = _await_report(proc, parent_conn, time.perf_counter() + timeout)
        if how == "reported":
            outcome = value
        elif how == "died":
            outcome = ("error", f"rollout worker exited with code {value} before returning")
        else:
            outcome = (_TIMEOUT_ERROR, None)
    finally:
        parent_conn.close()
        child_conn.close()
        drain_child.close()
        timed_out = outcome is not None and outcome[0] == _TIMEOUT_ERROR
        drained: list[dict[str, Any] | None] = []

        def drain() -> None:
            # SIGTERM is in flight: the child's handler snapshots, sends and exits, so the
            # join right after is immediate. Nothing inside the grace is today's outcome.
            # Polled only when a handler exists to write: a run without [capture] still
            # returns within timeout + _JOIN_GRACE_S even for a child that ignores SIGTERM.
            drained.append(_drain(drain_parent))

        # A child that reported is done and is ended alone, as before. One that ran past its
        # time, that an interrupt found still running, or that told of a refused fault from inside
        # its rollout goes with everything it started.
        refused = outcome is not None and outcome[0] == _FAULT_REFUSED
        _end_child(
            proc,
            group=own_session and (outcome is None or timed_out or refused),
            after_term=drain if capture_call is not None and timed_out else None,
        )
        if drained:
            outcome = (_TIMEOUT_ERROR, drained[0])
        drain_parent.close()
        if proc.pid is not None:
            proc.close()
    assert outcome is not None
    if refused:
        raise ChaosError(outcome[1])
    return outcome


def _mp_context() -> Any:
    methods = multiprocessing.get_all_start_methods()
    return multiprocessing.get_context("fork" if "fork" in methods else "spawn")


# ---------- run ----------


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    n_ok: int
    n_errored: int
    n_timeout: int
    wall_time: float
    stopped_by: str | None
    complete: bool
    n_infra_retried: int = 0
    n_infra_failed: int = 0


def _accepted_mde(p: Plan) -> float:
    """What ``manifest.environment["max_mde_accepted"]`` records, on either backend.

    Every launched run carries one, because the claim is about the run and not about whether a
    flag was typed: no flag means the default was in force, and that is what is recorded. Both
    backends build ``environment`` separately, which is why this is a function and not two
    literals -- the modal path is the one likely to be missed.
    """
    return DEFAULT_MAX_MDE if p.max_mde_accepted is None else p.max_mde_accepted


def _environment(spec: SweepSpec) -> dict[str, Any]:
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "poisson_prove_version": __version__,
        "sweep": spec.to_dict(),
    }


def _declaration(spec: CaptureSpec) -> int | str:
    """What a ``[capture]`` table declared, in the words it declared it in.

    The manifest is a record of the *request*, so a cap of ``None`` -- which is the string the
    sweep file carried -- goes back to that string rather than to JSON ``null``: the report's
    provenance echo then prints ``none`` without being touched, where a ``null`` would
    be dropped by its ``*_bytes`` filter or printed in Python's spelling.
    """
    return "none" if spec.max_observation_bytes is None else spec.max_observation_bytes


def _spec_declaration(spec: SweepSpec) -> int | str | None:
    """The cap a sweep declared, or ``None`` when it carries no ``[capture]`` table at all.

    Deliberately not ``_declared_limit``: the cut sites are right not to tell the two nothings
    apart, and the resume gate is right to. A run that recorded *keep every value whole* and a
    sweep that asked for no capture are two different requests, and continuing one run
    directory under the other is a row cut at a limit its sweep did not declare, reached by a
    flag.
    """
    return None if spec.capture is None else _declaration(spec.capture)


def _recorded_cap(manifest: RunManifest) -> tuple[str, int | str] | None:
    """The observation cap a stored run recorded -- the name it used and the value it wrote.

    Read by the ``_bytes`` suffix, the idiom ``report._observation_cap`` already uses one file
    over and for the same reason: a run written by an earlier version recorded this same field
    under a spelling this package has retired, and comparing it as the same field must not put that
    spelling back. A third spelling reads the same way, and the name travels into the refusal
    as data rather than as a literal.
    """
    capture = manifest.environment.get("capture")
    if not isinstance(capture, Mapping):
        return None
    for key, value in sorted(capture.items(), key=lambda entry: str(entry[0])):
        if not str(key).endswith("_bytes") or isinstance(value, bool):
            continue
        if isinstance(value, (int, str)):
            return str(key), value
    return None


def _reads(entry: tuple[str, int | str] | None) -> str:
    """The resume gate's recorded half. A run with no capture record recorded no cap, which is a
    different fact from a run that recorded one, and is said in different words."""
    return "recorded no observation cap" if entry is None else f"recorded {entry[0]} {entry[1]!r}"


def _declares(value: int | str | None) -> str:
    """The resume gate's declared half, in the same two shapes."""
    return "has no [capture] table" if value is None else f"declares {value!r}"


def _spec_declared(spec: SweepSpec) -> Declaration | None:
    """The ``[declare]`` table a sweep carries, or ``None``.

    Deliberately not ``_declaration``, which is the cap's. Imported by ``executor_modal`` for
    one reason: the mapping from a spec to what the manifest and the funnel take exists once.
    """
    return spec.declare


def _declaration_text(d: Declaration) -> str:
    """A declaration as data for a refusal: its three lists, ``-`` for an empty one, and the
    failures and successes when it names any."""
    kinds = tuple(name for name in ("failures", "successes") if getattr(d, name))
    return "; ".join(
        f"{name} {', '.join(getattr(d, name)) or '-'}"
        for name in ("steps", "outcomes", "gates", *kinds)
    )


def _recorded_declaration(d: Declaration | None) -> str:
    """The resume gate's recorded half, in ``_reads``'s two shapes: a run that recorded no
    declaration is a different fact from a run that recorded one."""
    return "recorded no declaration" if d is None else f"recorded {_declaration_text(d)}"


def _declares_declaration(d: Declaration | None) -> str:
    """The resume gate's declared half, in ``_declares``'s two shapes."""
    return "has no [declare] table" if d is None else f"declares {_declaration_text(d)}"


def _capture_record(spec: CaptureSpec, status: CaptureStatus) -> dict[str, Any]:
    """``manifest.environment["capture"]``: the request and what became of it, once per run.

    This is also where the trace schema's semconv pin lands in the run manifest, which until now was
    owned by nobody. The ``[capture]`` table itself is deliberately not part of
    ``SweepSpec.to_dict()``: a capture request is not what makes two sweeps the same sweep.
    """
    return {
        "requested": status.requested,
        "active": status.active,
        "reason": status.reason,
        "instrumented": list(status.instrumented),
        "semconv": OTEL_SEMCONV_VERSION,
        "alias_map_version": ALIAS_MAP_VERSION,
        "content": spec.content,
        "max_observation_bytes": _declaration(spec),
        "max_spans": spec.max_spans,
    }


def _chaos_record(spec: ChaosSpec, status: ChaosStatus, hooks: Sequence[str]) -> dict[str, Any]:
    """``manifest.environment["chaos"]`` and ``backend_meta["chaos"]``: the request, and what
    the process that made the calls actually armed.

    ``hooks`` is what distinguishes the two: the ``none`` arm asks for injection, installs
    nothing and runs under an unpatched client, and a record that did not say so would make
    the control arm indistinguishable from a faulted arm that failed to arm.
    """
    return {
        "requested": status.requested,
        "fault": status.fault,
        "rate": status.rate,
        "steps": list(spec.steps),
        "engine_version": status.engine_version,
        "hooks": list(hooks),
    }


def _empty_envelope() -> dict[str, Any]:
    """The zero-span envelope: *capture ran and this episode emitted nothing*, which is a
    different fact from *capture never ran* and has to be stored as one.

    Constructed and never spelled as a literal. ``Trace.to_dict()``'s key set is exact in both
    directions and ``Store.append`` validates what arrives with ``from_dict``, so a hand-written
    dict would be rejected outright the moment ``Trace`` gains a field -- landing the row in
    exactly the both-columns-null state it has to be distinguishable from.

    Stamped exactly as ``from_otel([])`` stamps its trace -- both pins -- because it stands in
    for a capture that normalised zero spans, and a captured row should not read as unstamped
    only because the episode emitted nothing.
    """
    return Trace(
        spans=(),
        source="otel",
        source_version=OTEL_SEMCONV_VERSION,
        alias_map_version=ALIAS_MAP_VERSION,
    ).to_dict()


def _declared_limit(spec: SweepSpec) -> int | None:
    """What the sweep declared, as the cut sites take it: ``None`` when nothing was declared and
    when ``"none"`` was, an int otherwise. The one place the two are the same thing.

    The mapping exists once and ``executor_modal`` imports it. A field list copied into the
    Modal transport is how a rename went silently wrong across a process boundary once already,
    and two copies of a two-case mapping is that shape one size down.
    """
    return None if spec.capture is None else spec.capture.max_observation_bytes


def _finalized(
    record: EpisodeRecord, limit: int | None, declaration: Declaration | None
) -> EpisodeRecord:
    """``finalize`` over a row's own trace, on its way to the store.

    **It never raises.** ``record.meta["trace"]`` is a plain dict that nothing has validated,
    and the store's contract is that one which is not a valid trace dict is stored exactly as
    written, both trace columns null, with ``Store.append`` not raising. ``Trace.from_dict``
    here runs one frame before the guard written for it, so the guard has to be here too.

    The record comes back untouched when nothing was stamped and nothing was cut --
    ``finalize`` returns the trace itself in that case -- so a trace that needed neither is
    stored byte for byte as it arrived, and no existing run's stored bytes move.

    ``declaration`` is the run's own too: its gates are stamped on the parsed trace inside
    ``finalize``, after the guard above, so a declaration adds no raise one frame earlier.

    ``limit`` is the run's own. An earlier version wired this site with none, so every stored row
    of both backends was cut at a module constant whatever its sweep file declared, while the
    manifest, the receipt and the viewer all reported the declaration. ``None`` is *cut
    nothing*, which is what a sweep declaring ``"none"`` and a sweep with no ``[capture]`` table
    both asked for.
    """
    try:
        parsed = Trace.from_dict(record.meta["trace"])
    except Exception:  # noqa: BLE001 - an unreadable trace is stored exactly as written
        return record
    final = finalize(parsed, declaration=declaration, limit=limit)
    if final is parsed:
        return record
    return replace(record, meta={**record.meta, "trace": final.to_dict()})


def _with_capture_envelope(
    record: EpisodeRecord,
    active: bool,
    limit: int | None,
    declaration: Declaration | None = None,
) -> EpisodeRecord:
    """The one funnel every stored row passes through: ``finalize`` over a trace it carries,
    the empty envelope for a row that ran under active capture and carries none.

    ``declaration`` reaches ``finalize`` through ``_finalized`` the way ``limit`` does.
    Both backends' call sites pass ``_spec_declared(p.spec)``; it defaults to ``None`` so a
    caller with three arguments keeps the meaning it had, and the stamp is host-side on Modal
    because this funnel is.

    The shipped shape returned early on ``"trace" in record.meta`` -- exactly the branch that
    needs the cut -- so the two branches are separated rather than collapsed. The rule that a
    rollout's own trace wins is untouched either way: this runs on the built row, after
    ``_merge_capture`` has already declined to write an empty capture over a rollout's own
    trace. Inside ``_classify`` it would break that; here it cannot.
    """
    if "trace" in record.meta:
        return _finalized(record, limit, declaration)
    if not active:
        return record
    return replace(record, meta={**record.meta, "trace": _empty_envelope()})


def _storable(record: EpisodeRecord, retain: Sequence[str] | None) -> EpisodeRecord:
    """The row as a store can write it: one whose outcome or ``meta`` it cannot write is an errored
    row that says why, so that the row costs itself and not the batch it is written with. An
    error's text is stored with what is not valid Unicode written out.

    The trace is judged as the store will treat it: a run that keeps traces only for some
    outcomes (``retain``) drops the others unread, and such a row is as good as any. An errored
    row keeps its own error, and a trace that can be stored."""
    if record.error is not None:
        record = replace(record, error=_written_out(record.error))
    wrong = _not_unicode(record.outcome)
    if wrong is not None:
        record = replace(
            record,
            outcome=None,
            t=None,
            horizon=None,
            confidence=None,
            error=f"{UnicodeEncodeError.__name__}: {wrong}",
            meta={key: value for key, value in record.meta.items() if key == "trace"},
        )
    trace = {key: value for key, value in record.meta.items() if key == "trace"}
    why = _unstorable({key: value for key, value in record.meta.items() if key != "trace"})
    if why is None and record.error is None and retain is not None and record.outcome not in retain:
        return record
    of_the_trace = _unstorable(trace)
    why = why or of_the_trace
    if why is None:
        return record
    return replace(
        record,
        outcome=None,
        t=None,
        horizon=None,
        confidence=None,
        error=_unstorable_error(why) if record.error is None else record.error,
        meta=trace if of_the_trace is None else {},
    )


def _record(
    p: Plan,
    pair: Pair,
    index: int,
    outcome: _Outcome,
    wall_time: float,
    *,
    capture_active: bool = False,
) -> EpisodeRecord:
    kind, payload = outcome
    backend_meta = {"i": index}
    if kind == "ok":
        return _with_capture_envelope(
            EpisodeRecord.from_episode(
                Episode.from_dict(payload),
                run_id=p.run_id,
                config=pair.config,
                seed=pair.seed,
                replicate_index=pair.replicate_index,
                wall_time=wall_time,
                backend_meta=backend_meta,
            ),
            capture_active,
            _declared_limit(p.spec),
            _spec_declared(p.spec),
        )
    meta: dict[str, Any] | None
    if kind == _TIMEOUT_ERROR:
        # A terminated child that drained its snapshot: the payload is the trace dict, and it
        # rides the errored row's meta exactly where an ok row's trace rides.
        error = _TIMEOUT_ERROR
        meta = {"trace": payload} if isinstance(payload, dict) else None
    elif kind == "error" and isinstance(payload, dict):
        # A rollout that raised, or returned the wrong thing, under capture: the two-key dict,
        # its trace complete up to the failure. The kind was read first, so a timeout's bare
        # trace dict never reaches this branch.
        error = str(payload["error"])
        meta = payload["meta"]
    else:
        error = str(payload)
        meta = None
    return _with_capture_envelope(
        EpisodeRecord.errored(
            run_id=p.run_id,
            config=pair.config,
            seed=pair.seed,
            replicate_index=pair.replicate_index,
            error=error,
            wall_time=wall_time,
            backend_meta=backend_meta,
            meta=meta,
        ),
        capture_active,
        _declared_limit(p.spec),
        _spec_declared(p.spec),
    )


def _check_kinds(*, whole: Mapping[str, Any], number: Mapping[str, Any]) -> None:
    """Refuse an option that is not the kind of number its name takes, or is not finite; None is
    "not given". ``nan`` compares false with everything, so a check of the least value lets it
    through: an estimate of ``nan`` is over no cap and a cap of ``nan`` holds nothing. ``inf`` is a
    cap that holds nothing and a timeout that never ends. A boolean is an ``int`` to Python and
    is refused with them."""
    for name, value in whole.items():
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, numbers.Integral):
            raise ExecutorError(f"{name} must be a whole number, got {value!r}")
    for name, value in number.items():
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise ExecutorError(f"{name} must be a number, got {value!r}")
        if not math.isfinite(value):
            raise ExecutorError(f"{name} must be a finite number, got {value!r}")


def check_local_options(
    *,
    batch_size: int | None = None,
    max_rollouts: int | None = None,
    episode_timeout: float | None = None,
) -> None:
    """Refuse a batch size, a rollout limit or a per-rollout timeout that is not a number of its
    kind, is not finite or is under its least value. ``run_local`` asks when a sweep starts; the
    plan asks first, so a sweep that would be refused at its start is refused while it is
    planned. None is "not given"."""
    _check_kinds(
        whole={"batch_size": batch_size, "max_rollouts": max_rollouts},
        number={"episode_timeout": episode_timeout},
    )
    if batch_size is not None and batch_size < 1:
        raise ExecutorError(f"batch_size must be >= 1, got {batch_size}")
    if max_rollouts is not None and max_rollouts < 1:
        raise ExecutorError(f"max_rollouts must be >= 1 when given, got {max_rollouts}")
    if episode_timeout is not None and episode_timeout <= 0:
        raise ExecutorError(f"episode_timeout must be > 0 when given, got {episode_timeout}")


def refuse_if_complete(p: Plan, store: Store) -> None:
    """Refuse a resume of a run that another process has completed since it was planned: asked
    again by a remote backend just before it starts what costs money."""
    if p.resumed and _manifest_or_raise(store, p.run_id, ExecutorError).status == "complete":
        raise ExecutorError(f"run {p.run_id!r} is already complete")


def finish_stored(p: Plan, store: Store) -> RunSummary | None:
    """A resume with nothing left to run: the run holds every rollout and was only not marked
    complete, as when that write failed. It is marked so here, whatever backend ran it, and the
    runner starts nothing. None when a rollout is left, or the plan is not a resume."""
    if not p.resumed or p.pairs:
        return None
    refuse_if_complete(p, store)
    store.mark_complete(p.run_id)
    return RunSummary(
        run_id=p.run_id,
        n_ok=0,
        n_errored=0,
        n_timeout=0,
        wall_time=0.0,
        stopped_by=None,
        complete=True,
    )


def run_local(
    p: Plan,
    rollout: Rollout,
    store: Store,
    *,
    episode_timeout: float | None = None,
    max_rollouts: int | None = None,
    batch_size: int = 64,
    on_progress: Callable[[int, int], None] | None = None,
) -> RunSummary:
    """Execute a plan serially, in-process, writing episodes in batches of ``batch_size``.

    The rollout receives a fresh shallow copy of the pair's config on every call.
    """
    check_local_options(
        batch_size=batch_size, max_rollouts=max_rollouts, episode_timeout=episode_timeout
    )

    existing: RunManifest | None
    try:
        existing = store.manifest(p.run_id)
    except StoreError:
        existing = None
    if existing is not None and existing.status == "complete":
        raise ExecutorError(f"run {p.run_id!r} is already complete")
    if p.resumed:
        if existing is None:
            raise ExecutorError(f"resumed run {p.run_id!r} is not in the store")
    elif existing is not None:
        raise ExecutorError(f"run {p.run_id!r} already exists; plan with resume= to continue it")
    finished = finish_stored(p, store)
    if finished is not None:
        return finished

    # Capture, before the manifest is written and after the run is known to be startable. With
    # a timeout every episode runs in a forked child, so the provider must be installed there:
    # a provider set here would make the child's set_tracer_provider a refused no-op.
    ctx = _mp_context() if episode_timeout is not None else None
    capture_spec = p.spec.capture
    capture_status: CaptureStatus | None = None
    if capture_spec is not None:
        capture_status = (
            _capture_probe(capture_spec, own_session=True)
            if ctx is not None
            else install(capture_spec)
        )

    # Injection is armed here, before the manifest exists, because its two front refusals --
    # an unknown fault name, and a faulted arm in a process with no client loaded -- are
    # reasons the run must not start at all. Unlike capture, the hooks go in *this* process
    # even with a timeout: a forked child inherits the patched client, and the target is
    # resolved before this point on both paths.
    chaos_spec = p.spec.chaos
    chaos_status: ChaosStatus | None = None
    # The seam is this run's to disarm when this run armed it: once the sweep ends, however it
    # ends, the process is left as the sweep found it.
    armed_here = chaos_spec is not None and not chaos_installed()
    if chaos_spec is not None:
        chaos_status = chaos_install(chaos_spec)
    try:
        return _run_local_armed(
            p,
            rollout,
            store,
            episode_timeout=episode_timeout,
            max_rollouts=max_rollouts,
            batch_size=batch_size,
            on_progress=on_progress,
            ctx=ctx,
            capture_spec=capture_spec,
            capture_status=capture_status,
            chaos_spec=chaos_spec,
            chaos_status=chaos_status,
        )
    finally:
        if armed_here:
            chaos_uninstall()


def _run_local_armed(
    p: Plan,
    rollout: Rollout,
    store: Store,
    *,
    episode_timeout: float | None,
    max_rollouts: int | None,
    batch_size: int,
    on_progress: Callable[[int, int], None] | None,
    ctx: Any,
    capture_spec: CaptureSpec | None,
    capture_status: CaptureStatus | None,
    chaos_spec: ChaosSpec | None,
    chaos_status: ChaosStatus | None,
) -> RunSummary:
    """``run_local`` once capture and injection are armed: the manifest, the calls, the batches."""
    if not p.resumed:
        environment = _environment(p.spec)
        environment["max_mde_accepted"] = _accepted_mde(p)
        environment["design_mde"] = _design_record(p)
        if p.import_path is not None:
            environment["import_path"] = p.import_path
        if p.cost is not None:
            environment["cost"] = dict(p.cost)
        if capture_spec is not None and capture_status is not None:
            environment["capture"] = _capture_record(capture_spec, capture_status)
        if chaos_spec is not None and chaos_status is not None:
            environment["chaos"] = _chaos_record(chaos_spec, chaos_status, _installed_hooks())
        store.create_run(
            RunManifest(
                run_id=p.run_id,
                target_id=p.spec.target_id,
                t_unit=p.spec.t_unit,
                run_salt=p.run_salt,
                axis_types=dict(p.spec.axis_types),
                backend=p.backend,
                environment=environment,
                retain_traces_for=p.spec.retain_traces_for,
                declared=_spec_declared(p.spec),
                name=p.name,
                note=p.note,
            ),
            produced_by=p.produced_by,
        )

    total = len(p.pairs)
    batch: list[EpisodeRecord] = []
    n_ok = n_errored = n_timeout = 0
    executed = 0
    stopped_by: str | None = None
    t_run = time.perf_counter()

    def flush() -> None:
        # The rows leave the batch before they are written, so a write that raises, or that an
        # interrupt follows, is never tried a second time with the same rows.
        nonlocal batch
        if batch:
            rows, batch = batch, []
            store.append(p.run_id, rows)

    def flush_on_the_way_out(*, keep_first_error: bool) -> None:
        # What finished before the loop was left is written once. A further stop signal waits
        # for the part to be whole.
        held = _stop.Held()
        try:
            flush()
        except Exception:
            if not keep_first_error:
                raise
        finally:
            held.release(deliver=False)

    # From here a stop signal interrupts a rollout's call and nothing else: one that comes
    # between two rollouts, or while rows are written, is acted on at the next boundary, and
    # one that comes when no rollout is left to call changes nothing.
    _stop.settle()
    try:
        for index, pair in enumerate(p.pairs):
            if _stop.pending():
                raise KeyboardInterrupt
            # A full copy: a rollout may change the lists and tables in its config in place, and the
            # pairs of a condition share them with each other, the spec and the stored rows.
            config = copy.deepcopy(pair.config)
            call = (
                None
                if capture_spec is None
                else _CaptureCall(
                    spec=capture_spec,
                    run_id=p.run_id,
                    episode_id=_episode_id(pair.config_hash, pair.replicate_index),
                )
            )
            chaos_call = None if chaos_spec is None else _ChaosCall(spec=chaos_spec)
            t0 = time.perf_counter()
            _stop.arm()
            try:
                if ctx is None:
                    outcome = _call_in_process(rollout, config, pair.seed, call, chaos_call)
                else:
                    assert episode_timeout is not None
                    outcome = _call_with_timeout(
                        rollout,
                        config,
                        pair.seed,
                        episode_timeout,
                        ctx,
                        call,
                        chaos_call,
                        own_session=True,
                    )
            finally:
                _stop.disarm()
            if _stop.pending():
                # The signal came during this call, and the rollout caught it and returned, or
                # turned it into an error of its own. The stop may have shaped how the
                # conversation ended, so it is not stored: a resume runs it again.
                raise KeyboardInterrupt
            wall_time = time.perf_counter() - t0
            record = _storable(
                _record(
                    p,
                    pair,
                    index,
                    outcome,
                    wall_time,
                    capture_active=capture_status is not None and capture_status.active,
                ),
                p.spec.retain_traces_for,
            )
            batch.append(record)
            executed += 1
            if record.error is None:
                n_ok += 1
            else:
                n_errored += 1
                if outcome[0] == _TIMEOUT_ERROR:
                    n_timeout += 1
            if on_progress is not None:
                on_progress(executed, total)
            if len(batch) >= batch_size:
                flush()
            if max_rollouts is not None and executed >= max_rollouts and executed < total:
                stopped_by = "max_rollouts"
                break
    except KeyboardInterrupt:
        flush_on_the_way_out(keep_first_error=False)
        raise
    except BaseException:
        # The error that left the loop is the one reported, whatever the write then does.
        flush_on_the_way_out(keep_first_error=True)
        raise
    flush()

    complete = executed == total and stopped_by is None
    if complete:
        store.mark_complete(p.run_id)
    return RunSummary(
        run_id=p.run_id,
        n_ok=n_ok,
        n_errored=n_errored,
        n_timeout=n_timeout,
        wall_time=time.perf_counter() - t_run,
        stopped_by=stopped_by,
        complete=complete,
    )
