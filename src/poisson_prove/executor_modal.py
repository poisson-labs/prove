"""The Modal backend.

Runs the plan the local executor runs, across parallel Modal containers, and lands the same
rows in the same store. The local backend is the reference; this module adds placement (an
image, N containers, an outer timeout), infra failure handling (retry, then record what could
not be retried, distinct from episode errors), and a cost guard.

The mapper is the seam. ``run_with_mapper`` owns every piece of orchestration (chunking,
retries, out-of-order flush, caps, manifest, completion) and is driven by any ``Mapper``, so it
is tested without a network. ``worker_batch`` is the code that runs inside a container: pure
Python, no modal import, unit-tested locally. ``run_modal`` is the only function that imports
``modal``; it builds the app, image and function, wraps ``.map`` in a real mapper, and hands
off to ``run_with_mapper``. Core ``poisson_prove`` imports and runs without ``modal`` installed.
"""

from __future__ import annotations

import copy
import importlib.metadata
import math
import os
import re
import time
import traceback
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import poisson_prove
from poisson_prove import _cost, _look, _stop
from poisson_prove._resolve import resolve, split_import_path
from poisson_prove.capture import CaptureSpec, CaptureStatus, install
from poisson_prove.chaos import ChaosError, ChaosSpec, ChaosStatus, _installed_hooks
from poisson_prove.chaos import install as chaos_install
from poisson_prove.chaos_catalog import ENGINE_VERSION as CATALOG_VERSION
from poisson_prove.episode import Episode
from poisson_prove.executor import (
    _TIMEOUT_ERROR,
    ExecutorError,
    Plan,
    RunSummary,
    _accepted_mde,
    _call_in_process,
    _call_with_timeout,
    _capture_line,
    _capture_probe,
    _capture_record,
    _CaptureCall,
    _chaos_record,
    _ChaosCall,
    _check_kinds,
    _declared_limit,
    _design_record,
    _environment,
    _episode_id,
    _mp_context,
    _spec_declared,
    _storable,
    _sweep_line,
    _with_capture_envelope,
    finish_stored,
    refuse_if_complete,
)
from poisson_prove.store import EpisodeRecord, RunManifest, Store, StoreError

__all__ = [
    "CostGuard",
    "ImageSpec",
    "Job",
    "Mapper",
    "ModalBackendError",
    "ModalNotInstalled",
    "ModalOptions",
    "ModalTarget",
    "Result",
    "estimate_cost",
    "preflight_modal",
    "run_modal",
    "run_with_mapper",
    "worker_batch",
]

_BACKEND = "modal"
_INFRA_PREFIX = "infra: "
_OUTER_TIMEOUT_GRACE_S = 60
_MAX_OUTER_TIMEOUT_S = 24 * 3600
_INSTALL_HINT = 'pip install "poisson-prove[modal]"'

# Published Modal per-second prices (USD), read from modal.com/pricing on the date below.
# Keys are Modal gpu strings, upper-cased; "CPU" is the no-gpu rate per physical core.
# A missing key means "no estimate", never a guess.
_PRICES_ASOF = "2026-09-03"
_PRICES_PER_SECOND: dict[str, float] = {
    "CPU": 0.0000131,
    "T4": 0.000164,
    "L4": 0.000222,
    "A10G": 0.000306,
    "A10": 0.000306,
    "L40S": 0.000542,
    "A100": 0.000583,
    "A100-40GB": 0.000583,
    "A100-80GB": 0.000694,
    "RTX-PRO-6000": 0.000842,
    "H100": 0.001097,
    "H200": 0.001261,
    "B200": 0.001736,
    "B300": 0.001972,
}


class ModalBackendError(ExecutorError):
    """The Modal backend cannot run as requested."""


class ModalNotInstalled(ModalBackendError):
    """``run_modal`` was called without the ``modal`` package (the ``[modal]`` extra)."""


class CostGuard(ModalBackendError):
    """``max_cost`` is set and the run is refused before any container starts."""


# ---------- specs ----------


def _split_import_path(import_path: str) -> tuple[str, str]:
    return split_import_path(import_path)


#: The image's lists, and what each one takes in the words of a refusal.
_IMAGE_LISTS = {
    "pip": "a list of requirements",
    "apt": "a list of packages",
    "local_packages": "a list of package names",
}


def _texts(name: str, takes: str, value: Any) -> tuple[str, ...]:
    """The entries of one of a table's lists. A lone string is refused and not read letter by
    letter: ``pip = "openai"`` is a list left out, not six packages."""
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Iterable):
        raise ValueError(f"{name} must be {takes}, got {type(value).__name__}")
    entries = tuple(value)
    for position, entry in enumerate(entries):
        if not isinstance(entry, str):
            raise ValueError(f"{name}[{position}] must be text, got {type(entry).__name__}")
    return entries


@dataclass(frozen=True)
class ImageSpec:
    """What the container image is built from. Nothing is inferred: the user lists it.

    A value of another kind than its key takes is refused by the key and never repeated: a
    requirement can be an address that holds a token.

    ``dockerfile`` replaces the ``python``/``pip``/``apt`` build and is exclusive with ``pip``
    and ``apt``. ``local_packages`` are importable local packages shipped into the image
    (``poisson_prove`` itself is always shipped). ``gpu`` is a Modal gpu string such as ``"A10G"``.
    """

    python: str = "3.11"
    pip: tuple[str, ...] = ()
    apt: tuple[str, ...] = ()
    dockerfile: Path | None = None
    local_packages: tuple[str, ...] = ()
    gpu: str | None = None

    def __post_init__(self) -> None:
        for name, takes in _IMAGE_LISTS.items():
            object.__setattr__(self, name, _texts(name, takes, getattr(self, name)))
        if self.gpu is not None and not isinstance(self.gpu, str):
            raise ValueError(
                f'gpu must be a GPU type such as "A10G", got {type(self.gpu).__name__}'
            )
        if self.dockerfile is not None:
            if not isinstance(self.dockerfile, (str, os.PathLike)):
                raise ValueError(f"dockerfile must be a path, got {type(self.dockerfile).__name__}")
            object.__setattr__(self, "dockerfile", Path(self.dockerfile))
            if self.pip or self.apt:
                raise ValueError("ImageSpec: dockerfile is mutually exclusive with pip and apt")
        if not isinstance(self.python, str) or not self.python:
            raise ValueError("ImageSpec: python must be a non-empty version string")

    def to_dict(self) -> dict[str, Any]:
        """JSON-native view (lists, ``dockerfile`` as a string); what the manifest stores."""
        return {
            "python": self.python,
            "pip": list(self.pip),
            "apt": list(self.apt),
            "dockerfile": None if self.dockerfile is None else str(self.dockerfile),
            "local_packages": list(self.local_packages),
            "gpu": self.gpu,
        }


@dataclass(frozen=True)
class ModalTarget:
    """The rollout as the container sees it: an import path resolved inside ``image``."""

    import_path: str
    image: ImageSpec

    def __post_init__(self) -> None:
        _split_import_path(self.import_path)
        if not isinstance(self.image, ImageSpec):
            raise ValueError("ModalTarget: image must be an ImageSpec")


# A Modal secret is named here and never read here: the value stays in the Modal workspace,
# so "no Prove output can carry it" is structural rather than a filter over strings.
# The bounds below are Prove's own and deliberately narrower than whatever
# Modal accepts; widening them is a one-constant change.
_SECRET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SECRET_NAME_MAX = 64
_SECRET_CREATE_FORM = "modal secret create <name> KEY=VALUE"


def _secret_names(value: object) -> tuple[str, ...]:
    """``[modal] secrets`` -> a tuple of names; ValueError on anything else.

    A bare ``str`` is refused rather than iterated: ``"openai-token"`` silently becoming
    twelve one-character names is the worst available reading of a typo. No message below
    repeats an entry, because the likeliest malformed entry is a pasted credential and a
    refusal that echoed one would put it in the terminal, the shell history and the CI log.
    """
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError(
            "ModalOptions: secrets must be a list of Modal secret names, "
            f"got {type(value).__name__}"
        )
    names: list[str] = []
    for position, entry in enumerate(value):
        where = f"secrets[{position}]"
        if not isinstance(entry, str):
            raise ValueError(f"ModalOptions: {where} must be a name, got {type(entry).__name__}")
        if "=" in entry:
            raise ValueError(
                f"ModalOptions: {where} looks like KEY=VALUE. secrets holds the names of "
                f"secrets that already exist in your Modal workspace; create one with "
                f"`{_SECRET_CREATE_FORM}` and list <name> here"
            )
        if not entry:
            raise ValueError(f"ModalOptions: {where} is empty")
        if len(entry) > _SECRET_NAME_MAX:
            raise ValueError(
                f"ModalOptions: {where} is {len(entry)} characters, over the "
                f"{_SECRET_NAME_MAX} a secret name may have"
            )
        if any(char.isspace() for char in entry):
            raise ValueError(f"ModalOptions: {where} contains whitespace")
        if _SECRET_NAME_RE.match(entry) is None:
            raise ValueError(
                f"ModalOptions: {where} is not a secret name: letters, digits, '.', '_' and "
                "'-' only, starting with a letter or a digit"
            )
        if entry in names:
            raise ValueError(f"ModalOptions: {where} repeats a name already listed")
        names.append(entry)
    return tuple(names)


@dataclass(frozen=True)
class ModalOptions:
    concurrency: int = 16
    batch_size: int = 64
    episode_timeout: float | None = 300.0
    infra_retries: int = 2
    max_rollouts: int | None = None
    max_cost: float | None = None
    est_seconds_per_episode: float | None = None
    app_name: str = "poisson-prove"
    # The names of Modal secrets mounted on the remote function, never their values. Last and
    # defaulted, so every existing keyword construction and comparison is untouched.
    secrets: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "secrets", _secret_names(self.secrets))


_DEFAULT_OPTIONS = ModalOptions()


#: What each ``[modal]`` value is read as: a whole number, a number, or text.
_OPTION_KINDS = {
    "concurrency": "a whole number",
    "batch_size": "a whole number",
    "infra_retries": "a whole number",
    "max_rollouts": "a whole number",
    "episode_timeout": "a number",
    "max_cost": "a number",
    "est_seconds_per_episode": "a number",
    "app_name": "text",
}


def wrong_types(table: Mapping[str, Any]) -> str | None:
    """The first value of a ``[modal]`` table that is not of the kind its key is read as, as a
    sentence for a refusal; None when each is. A key ``ModalOptions`` does not know, and
    ``secrets``, are left to their own checks."""
    for name, kind in _OPTION_KINDS.items():
        if name not in table:
            continue
        value = table[name]
        whole = isinstance(value, int) and not isinstance(value, bool)
        number = whole or isinstance(value, float)
        fits = {"a whole number": whole, "a number": number, "text": isinstance(value, str)}[kind]
        if not fits:
            return f"{name} must be {kind}, got {value!r}"
        if kind == "a number" and not math.isfinite(value):
            return f"{name} must be a finite number, got {value!r}"
    return None


#: The options read as whole numbers and as numbers, by ``ModalOptions`` field.
_WHOLE_OPTIONS = ("concurrency", "batch_size", "infra_retries", "max_rollouts")
_NUMBER_OPTIONS = ("episode_timeout", "max_cost", "est_seconds_per_episode")


def _validate_options(options: ModalOptions) -> None:
    _check_kinds(
        whole={name: getattr(options, name) for name in _WHOLE_OPTIONS},
        number={name: getattr(options, name) for name in _NUMBER_OPTIONS},
    )
    if options.concurrency < 1:
        raise ExecutorError(f"concurrency must be >= 1, got {options.concurrency}")
    if options.batch_size < 1:
        raise ExecutorError(f"batch_size must be >= 1, got {options.batch_size}")
    if options.infra_retries < 0:
        raise ExecutorError(f"infra_retries must be >= 0, got {options.infra_retries}")
    if options.max_rollouts is not None and options.max_rollouts < 1:
        raise ExecutorError(f"max_rollouts must be >= 1 when given, got {options.max_rollouts}")
    if options.episode_timeout is not None and options.episode_timeout <= 0:
        raise ExecutorError(
            f"episode_timeout must be > 0 when given, got {options.episode_timeout}"
        )
    if options.max_cost is not None and options.max_cost < 0:
        raise ExecutorError(f"max_cost must be >= 0 when given, got {options.max_cost}")
    if options.est_seconds_per_episode is not None and options.est_seconds_per_episode <= 0:
        raise ExecutorError(
            f"est_seconds_per_episode must be > 0 when given, got {options.est_seconds_per_episode}"
        )
    if not options.app_name:
        raise ExecutorError("app_name must be a non-empty string")


# ---------- the map boundary ----------

Job = tuple[dict[str, Any], int, int, str, int]
"""``(config, seed, i, config_hash, replicate_index)``; ``i`` is the position in ``p.pairs``."""

Result = dict[str, Any] | str
"""``episode.to_dict()`` merged with ``wall_time`` and ``backend_meta``, an error string, or --
for an errored job that kept its trace -- ``{"error": <text>, "meta": {"trace": ...}}``, exactly
those two keys, whatever the error was: ``"timeout"`` for a child that drained on SIGTERM, the
traceback text or ``"rollout returned <type>, expected Episode"`` for a rollout that crashed
under capture."""

Mapper = Callable[[Sequence[Sequence[Job]]], Iterator[tuple[int, list[Result] | BaseException]]]
"""Given batches, yields ``(batch_index, results-or-exception)`` in completion order. An
exception is an infra failure of the whole batch; ``batch_index`` refers to the call's input."""


def _resolve_rollout(import_path: str) -> Any:
    return resolve(import_path)


_CAPTURE_FIELDS = ("instrument", "content", "max_observation_bytes", "max_spans")


def _capture_payload(spec: CaptureSpec | None, run_id: str) -> dict[str, Any] | None:
    """The ``capture`` argument of ``worker_batch``: the four ``CaptureSpec`` fields as
    JSON-native values, plus the run id. The id rides ``_MapItem`` to the container and then
    travels inside this dict, because ``Job`` is not extended and there is no other route."""
    if spec is None:
        return None
    return {
        "run_id": run_id,
        "instrument": list(spec.instrument),
        "content": spec.content,
        "max_observation_bytes": spec.max_observation_bytes,
        "max_spans": spec.max_spans,
    }


def _capture_request(payload: Mapping[str, Any] | None) -> tuple[CaptureSpec | None, str]:
    """The inverse, inside the container: the run id off the front, the spec from the rest.

    **Strict about the field names, and the strictness is the point.** Reading by intersection
    would drop a key this side does not know -- a retired spelling, or a host one version
    ahead -- and run the whole batch at the default with no error on either side of the
    process boundary, while the manifest recorded what the sweep file asked for. That is a
    wrong measurement rather than a crash, and it is invisible from both ends. The sweep-file
    parser already refuses an unknown field loudly; this is the same rename one process
    boundary over, so it refuses one too.
    """
    if payload is None:
        return None, ""
    unknown = sorted(set(payload) - {"run_id", *_CAPTURE_FIELDS})
    if unknown:
        raise ValueError(
            f"capture payload has unknown field(s): {', '.join(unknown)}; "
            f"the fields are {', '.join(_CAPTURE_FIELDS)}"
        )
    missing = [name for name in _CAPTURE_FIELDS if name not in payload]
    if missing:
        raise ValueError(
            f"capture payload is missing field(s): {', '.join(missing)}; "
            f"the fields are {', '.join(_CAPTURE_FIELDS)}. There is no default: a "
            "payload without one of these is a host and a container at different versions."
        )
    fields = {name: payload[name] for name in _CAPTURE_FIELDS}
    return CaptureSpec(**fields), str(payload.get("run_id", ""))


_CHAOS_FIELDS: tuple[str, ...] = ("fault", "rate", "steps")


def _chaos_payload(spec: ChaosSpec | None) -> dict[str, Any] | None:
    """The ``chaos`` argument of ``worker_batch``: the three ``ChaosSpec`` fields as JSON-native
    values. It rides ``_MapItem`` to the container beside the capture request."""
    if spec is None:
        return None
    return {"fault": spec.fault, "rate": spec.rate, "steps": list(spec.steps)}


def _chaos_request(payload: Mapping[str, Any] | None) -> ChaosSpec | None:
    """The ``[chaos]`` table as it crosses into the container: three JSON-native fields."""
    if payload is None:
        return None
    fields = {name: payload[name] for name in _CHAOS_FIELDS if name in payload}
    if "steps" in fields:
        fields["steps"] = tuple(fields["steps"])
    return ChaosSpec(**fields)


def _capture_status(status: CaptureStatus) -> dict[str, Any]:
    return {
        "requested": status.requested,
        "active": status.active,
        "reason": status.reason,
        "instrumented": list(status.instrumented),
    }


def worker_batch(
    jobs: Sequence[Job],
    import_path: str,
    episode_timeout: float | None,
    *,
    capture: dict[str, Any] | None = None,
    chaos: dict[str, Any] | None = None,
) -> list[Result]:
    """Run one batch. This is the code inside the container: pure Python, no modal import.

    ``import_path`` is resolved once per call; the rollout is called once per job with a full
    copy of its config, so what it changes in place reaches no other job. One ``Result`` per
    job, in job order: the episode dict, the traceback text of a raising rollout,
    ``"rollout returned <type>, expected Episode"``, or ``"timeout"``
    (a fork-and-join per episode, the local backend's mechanics). An error rides as
    ``{"error": <text>, "meta": {"trace": ...}}`` when the episode kept a trace, which only an
    episode with capture does: the terminated child drained the snapshot of its spans, or the
    rollout raised (or returned the wrong thing) after emitting spans. Anything that fails
    outside a single episode (a resolve failure, a bad timeout) raises, so the whole batch is
    an infra failure rather than N identical episode errors.

    ``capture`` is the sweep's ``[capture]`` table plus the run id. It is keyword-only with a
    None default because nine existing call sites pass three positional arguments. What
    actually happened in the container comes back on every result at
    ``backend_meta["capture"]``: the host cannot know, and a manifest that claimed to would
    be lying.

    ``chaos`` rides beside it, the sweep's ``[chaos]`` table as three JSON-native fields, and
    comes back the same way at ``backend_meta["chaos"]``. Arming it is the batch's first act:
    a refused injection raises out of the whole batch rather than producing N episodes that
    quietly measure the control arm twice.
    """
    if episode_timeout is not None and not math.isfinite(episode_timeout):
        # ``nan <= 0`` is false: without this a timeout of ``nan`` would run with none.
        raise ValueError(f"episode_timeout must be a finite number, got {episode_timeout}")
    if episode_timeout is not None and episode_timeout <= 0:
        raise ValueError(f"episode_timeout must be > 0 when given, got {episode_timeout}")
    rollout = _resolve_rollout(import_path)
    ctx = _mp_context() if episode_timeout is not None else None
    capture_spec, run_id = _capture_request(capture)
    chaos_spec = _chaos_request(chaos)
    chaos_status: ChaosStatus | None = None
    if chaos_spec is not None:
        chaos_status = chaos_install(chaos_spec)
    status: CaptureStatus | None = None
    if capture_spec is not None:
        # With a timeout each episode is a forked child, so the provider goes in there
        # and one probe child measures what those children will get.
        status = _capture_probe(capture_spec) if ctx is not None else install(capture_spec)
    results: list[Result] = []
    for config, seed, i, config_hash, replicate_index in jobs:
        fresh = copy.deepcopy(config)
        call = (
            None
            if capture_spec is None
            else _CaptureCall(
                spec=capture_spec,
                run_id=run_id,
                episode_id=_episode_id(config_hash, replicate_index),
            )
        )
        chaos_call = None if chaos_spec is None else _ChaosCall(spec=chaos_spec)
        t0 = time.perf_counter()
        if ctx is None:
            outcome = _call_in_process(rollout, fresh, seed, call, chaos_call)
        else:
            assert episode_timeout is not None
            outcome = _call_with_timeout(
                rollout, fresh, seed, episode_timeout, ctx, call, chaos_call
            )
        wall_time = time.perf_counter() - t0
        kind, payload = outcome
        if kind == "ok":
            result: dict[str, Any] = dict(payload)
            result["wall_time"] = wall_time
            result["backend_meta"] = {"i": i}
            if status is not None:
                result["backend_meta"]["capture"] = _capture_status(status)
            if chaos_spec is not None and chaos_status is not None:
                result["backend_meta"]["chaos"] = _chaos_record(
                    chaos_spec, chaos_status, _installed_hooks()
                )
            results.append(result)
        elif kind == _TIMEOUT_ERROR:
            # The dict form, exactly two keys, only when the terminated child drained a trace;
            # the bare string otherwise, as the timeout tests see it without capture.
            results.append(
                {"error": _TIMEOUT_ERROR, "meta": {"trace": payload}}
                if isinstance(payload, dict)
                else _TIMEOUT_ERROR
            )
        elif kind == "error" and isinstance(payload, dict):
            # An error that kept its trace: the two-key dict is the Result it already is. The
            # kind was read first, so a timeout's bare trace dict never lands here.
            results.append(payload)
        else:
            results.append(str(payload))
    return results


# ---------- orchestration ----------


def _jobs(p: Plan) -> list[Job]:
    """The jobs of a condition share the lists and tables inside it, so a pickled batch carries them
    once; ``worker_batch`` copies them for each rollout."""
    return [
        (dict(pair.config), pair.seed, i, pair.config_hash, pair.replicate_index)
        for i, pair in enumerate(p.pairs)
    ]


_SHARED_FIELDS = (
    "python",
    "platform",
    "poisson_prove_version",
    "sweep",
    "infra_retries",
    "import_path",
    "max_mde_accepted",
    "design_mde",
    "capture",
    "chaos",
)
_MODAL_CAPTURE_REASON = (
    "the host installs nothing for a Modal run; the container may not even "
    "hold the packages. Each batch records what happened at "
    "backend_meta['capture']"
)
_WORKER_CAPTURE_REASON = (
    "the host installs nothing for a {name} run; each batch records what happened in its "
    "worker at backend_meta['capture']"
)


def _open_run(
    p: Plan,
    store: Store,
    options: ModalOptions,
    image: ImageSpec,
    import_path: str | None,
    *,
    backend: str = _BACKEND,
    placement: Mapping[str, Any] | None = None,
) -> None:
    """The local backend's run gating, with the modal manifest on fresh runs."""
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
        return
    if existing is not None:
        raise ExecutorError(f"run {p.run_id!r} already exists; plan with resume= to continue it")
    environment = _environment(p.spec)
    if placement is None:
        environment.update(
            image=image.to_dict(),
            modal_app=options.app_name,
            concurrency=options.concurrency,
            infra_retries=options.infra_retries,
            import_path=import_path,
            secrets=list(options.secrets),
            max_mde_accepted=_accepted_mde(p),
        )
        environment["design_mde"] = _design_record(p)
    else:
        environment.update(
            infra_retries=options.infra_retries,
            import_path=import_path,
            max_mde_accepted=_accepted_mde(p),
        )
        environment["design_mde"] = _design_record(p)
        environment.update(placement)
    if p.cost is not None:
        environment["cost"] = dict(p.cost)
    if p.spec.capture is not None:
        reason = (
            _MODAL_CAPTURE_REASON
            if backend == _BACKEND
            else _WORKER_CAPTURE_REASON.format(name=backend.capitalize())
        )
        environment["capture"] = _capture_record(
            p.spec.capture,
            CaptureStatus(requested=True, active=False, reason=reason, instrumented=()),
        )
    if p.spec.chaos is not None:
        # The host arms nothing: the hooks belong to the process that makes the calls, and
        # that is a container. The manifest carries the request, and every result carries
        # what the container actually armed at ``backend_meta["chaos"]``.
        environment["chaos"] = _chaos_record(
            p.spec.chaos,
            ChaosStatus(
                requested=True,
                fault=p.spec.chaos.fault,
                rate=p.spec.chaos.rate,
                steps=p.spec.chaos.steps,
                engine_version=None if p.spec.chaos.fault == "none" else CATALOG_VERSION,
            ),
            (),
        )
    store.create_run(
        RunManifest(
            run_id=p.run_id,
            target_id=p.spec.target_id,
            t_unit=p.spec.t_unit,
            run_salt=p.run_salt,
            axis_types=dict(p.spec.axis_types),
            backend=backend,
            environment=environment,
            retain_traces_for=p.spec.retain_traces_for,
            declared=_spec_declared(p.spec),
            name=p.name,
            note=p.note,
        ),
        produced_by=p.produced_by,
    )


#: ``stopped_by`` when a remote sweep stopped because no rollout of its first stored batch had an
#: outcome: the target raised, timed out, or its batch failed for infrastructure after its retries.
FIRST_BATCH_ERRORED = "first_batch_errored"
#: The stop waits for a first stored batch of at least ``min(batch_size, _JUDGED_FLOOR)`` rows, or
#: for that many rows stored in all, so a small tail batch that lands first cannot stop a sweep
#: that is otherwise fine. Every row stored until the floor is met is judged.
_JUDGED_FLOOR = 32


class _FirstBatch:
    """The early stop's judge: the rows stored in this segment until the floor is met, and whether
    any of them had an outcome. Once judged it is done for the segment; ``stop`` says whether
    the sweep stops, which it does only when something it was asked for is still unrun."""

    def __init__(self, batch_size: int, asked: int) -> None:
        self.floor = min(batch_size, _JUDGED_FLOOR)
        self.asked = asked
        self.judging = True
        self.rows = 0
        self.outcome = False
        self.stop = False

    def stored(self, records: Sequence[EpisodeRecord], executed: int) -> None:
        if not self.judging:
            return
        self.rows += len(records)
        self.outcome = self.outcome or any(r.error is None for r in records)
        if len(records) >= self.floor or self.rows >= _JUDGED_FLOOR:
            self.judging = False
            self.stop = not self.outcome and executed < self.asked


def _batch_capture_active(payload: Sequence[Result]) -> bool:
    """Whether capture was active in the container that ran this batch.

    The host cannot know: it is the container that installs, and what happened there comes back
    on ``backend_meta["capture"]``. A batch is one map item in one container, so the flag is the
    batch's and not the row's -- which is what makes it readable at all, since an errored result
    carries no ``backend_meta`` and the ok results beside it are what say so.
    """
    for result in payload:
        if isinstance(result, Mapping):
            capture = (result.get("backend_meta") or {}).get("capture")
            if isinstance(capture, Mapping):
                return bool(capture.get("active"))
    return False


def _require_chaos_records(p: Plan, records: Sequence[EpisodeRecord]) -> None:
    """A chaos run's ok rows each carry ``backend_meta["chaos"]``, or the batch is refused.

    The host arms nothing on a mapper run: the hooks belong to the process that makes the calls,
    and only that process can say what it armed. An ok row without the record ran in a worker
    that was never handed the table, so it measured the control arm while the manifest records
    the fault -- a wrong measurement that reads as a clean one. It is refused before it is
    stored, whichever mapper produced it. Errored rows carry no ``backend_meta`` from the worker
    and are not asked for one.
    """
    if p.spec.chaos is None:
        return
    missing = sum(1 for r in records if r.error is None and "chaos" not in r.backend_meta)
    if missing:
        raise ModalBackendError(
            f"run {p.run_id!r} requested [chaos] (fault {p.spec.chaos.fault!r}), but {missing} "
            'ok row(s) came back without backend_meta["chaos"], the per-row chaos record: '
            "the worker that ran them was never handed the chaos table, so they measured the "
            "control arm. Refused before storing them; a mapper passes chaos= to worker_batch"
        )


def _record(
    p: Plan, job: Job, result: Result, attempt: int, *, capture_active: bool = False
) -> EpisodeRecord:
    """A string is an error without meta, a dict with ``"error"`` is one with it, and any
    other dict is an episode. A dict with ``"error"`` whose meta is not a mapping is refused,
    as an invalid episode dict is."""
    config, seed, i, _config_hash, replicate_index = job
    if isinstance(result, str) or "error" in result:
        meta: Mapping[str, Any] | None = None
        if isinstance(result, str):
            error = result
        else:
            error = str(result["error"])
            carried = result.get("meta")
            if not isinstance(carried, Mapping):
                # The dict form is exactly {"error", "meta"} with a mapping meta. Anything else
                # is a malformed worker result, refused like an invalid episode dict: a row
                # stored without the meta it carried is the silent loss this check prevents.
                raise ModalBackendError(
                    f"worker returned an errored result with a non-mapping meta for job {i}: "
                    f"{type(carried).__name__}"
                )
            meta = carried
        return _with_capture_envelope(
            EpisodeRecord.errored(
                run_id=p.run_id,
                config=config,
                seed=seed,
                replicate_index=replicate_index,
                error=error,
                wall_time=0.0,
                backend_meta={"i": i, "infra_attempt": attempt},
                meta=meta,
            ),
            capture_active,
            _declared_limit(p.spec),
            _spec_declared(p.spec),
        )
    backend_meta = dict(result.get("backend_meta") or {})
    backend_meta.setdefault("i", i)
    backend_meta["infra_attempt"] = attempt
    try:
        episode = Episode.from_dict(result)
    except Exception as exc:
        raise ModalBackendError(f"worker returned an invalid episode for job {i}: {exc}") from exc
    return _with_capture_envelope(
        EpisodeRecord.from_episode(
            episode,
            run_id=p.run_id,
            config=config,
            seed=seed,
            replicate_index=replicate_index,
            wall_time=float(result.get("wall_time", 0.0)),
            backend_meta=backend_meta,
        ),
        capture_active,
        _declared_limit(p.spec),
        _spec_declared(p.spec),
    )


def _infra_record(p: Plan, job: Job, exc: BaseException, attempt: int) -> EpisodeRecord:
    config, seed, i, _config_hash, replicate_index = job
    return EpisodeRecord.errored(
        run_id=p.run_id,
        config=config,
        seed=seed,
        replicate_index=replicate_index,
        error=f"{_INFRA_PREFIX}{exc!r}",
        wall_time=0.0,
        backend_meta={"i": i, "infra_attempt": attempt},
    )


def _check_cost(p: Plan, options: ModalOptions, image: ImageSpec) -> None:
    if options.max_cost is None:
        return
    estimate = estimate_cost(p, options, image)
    if estimate is None:
        raise CostGuard(
            "max_cost is set but no estimate is possible: pass est_seconds_per_episode "
            "(and a gpu with a known price) or drop max_cost"
        )
    agent = _cost.agent_of(p.spec, len(p.pairs), options.max_rollouts)
    if agent.declared and not agent.free:
        # The cap holds everything the plan priced: compute and the agent's declared calls.
        if _cost.over(agent, options.max_cost, compute_usd=estimate):
            raise CostGuard(
                f"estimated cost ~{_look.fmt_dollars(estimate)} of compute (best-effort, "
                f"{_PRICES_ASOF} prices) plus {agent.phrase(basis=False)} exceeds max_cost "
                f"{_look.fmt_dollars(options.max_cost)}"
            )
        return
    if estimate > options.max_cost:
        raise CostGuard(
            f"estimated cost ~{_look.fmt_dollars(estimate)} exceeds max_cost "
            f"{_look.fmt_dollars(options.max_cost)} (best-effort, {_PRICES_ASOF} prices)"
        )


def run_with_mapper(
    p: Plan,
    mapper: Mapper,
    store: Store,
    *,
    options: ModalOptions,
    image: ImageSpec | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    backend: str = _BACKEND,
    placement: Mapping[str, Any] | None = None,
    cost_check: Callable[[Plan], None] | None = None,
) -> RunSummary:
    """Execute a plan through ``mapper``; never imports modal.

    Batches are ``batch_size`` jobs in plan order; each is one map item and one store part,
    flushed the moment it arrives, in completion order. A batch whose mapper result is an
    exception is re-submitted with the same jobs up to ``infra_retries`` times; exhausted
    batches are stored one row per job with ``error="infra: <repr>"``. ``max_rollouts`` limits
    the run to the first N jobs of the plan, the last batch cut short at the Nth, as a sweep on
    this machine stops at N: the plan and the cap price N rollouts, so no more than N are
    submitted. With fewer than the plan holds asked for, they are all drained and stored and
    the run is left partial with ``stopped_by="max_rollouts"``. Anything the
    mapper raises propagates after every batch that arrived has been stored. A batch of a
    ``[chaos]`` run whose ok rows lack ``backend_meta["chaos"]`` is refused before it is stored.

    The early stop: when the first batch stored in this segment (the first to land, not batch
    0; of at least ``min(batch_size, 32)`` rows, or 32 rows in all) has no row with an outcome
    and something asked for is still unrun, nothing more is taken from the mapper, its iterator
    is closed (the backend's cancel), every batch already returned stays stored, and the run is
    left partial with ``stopped_by="first_batch_errored"``.
    """
    _validate_options(options)
    if backend != _BACKEND and (placement is None or cost_check is None):
        raise ModalBackendError(
            f"backend {backend!r} must pass both placement= and cost_check=: without them its "
            "run would be labelled with Modal's placement fields and priced with Modal's table"
        )
    if placement is not None:
        clash = sorted(set(placement) & set(_SHARED_FIELDS))
        if clash:
            raise ModalBackendError(
                f"placement names shared manifest field(s) {', '.join(clash)}; the runner writes "
                "those itself, whatever the backend"
            )
    image_spec = ImageSpec() if image is None else image
    if cost_check is None:
        _check_cost(p, options, image_spec)
    else:
        cost_check(p)
    _open_run(
        p,
        store,
        options,
        image_spec,
        getattr(mapper, "import_path", None),
        backend=backend,
        placement=placement,
    )

    total = len(p.pairs)
    # What the plan priced is what is submitted: the rollouts left, at most ``max_rollouts``.
    asked = _cost.priced_rollouts(total, options.max_rollouts)
    jobs = _jobs(p)[:asked]
    size = options.batch_size
    batches = [jobs[k : k + size] for k in range(0, asked, size)]

    attempts = [0] * len(batches)
    pending = list(range(len(batches)))
    n_ok = n_errored = n_timeout = n_infra_retried = n_infra_failed = 0
    executed = 0
    t_run = time.perf_counter()
    first = _FirstBatch(size, asked)

    def store_batch(records: list[EpisodeRecord]) -> None:
        nonlocal executed
        # A batch that arrived is stored whole: a stop signal that comes while its part is
        # written waits for it. It then interrupts only if something asked for is still unrun;
        # after the last batch nothing is left to stop, and from there a signal changes nothing.
        before = _stop.count()
        with _stop.writing():
            store.append(p.run_id, list(records))
        executed += len(records)
        if executed >= asked:
            _stop.settle()
        elif _stop.count() > before:
            raise KeyboardInterrupt
        first.stored(records, executed)
        if on_progress is not None:
            on_progress(executed, total)

    def infra(k: int, exc: BaseException) -> None:
        nonlocal n_infra_failed, n_errored
        if attempts[k] <= options.infra_retries:
            pending.append(k)
            return
        records = [_infra_record(p, job, exc, attempts[k]) for job in batches[k]]
        n_infra_failed += len(records)
        n_errored += len(records)
        store_batch(records)

    while pending and not first.stop:
        submitted, pending = pending, []
        for k in submitted:
            attempts[k] += 1
        seen: set[int] = set()
        stream = iter(mapper([batches[k] for k in submitted]))
        try:
            for local_index, payload in stream:
                if not 0 <= local_index < len(submitted):
                    raise ModalBackendError(
                        f"mapper yielded batch index {local_index} for {len(submitted)} batches"
                    )
                k = submitted[local_index]
                if k in seen:
                    raise ModalBackendError(f"mapper yielded batch {local_index} twice")
                seen.add(k)
                if isinstance(payload, BaseException):
                    infra(k, payload)
                else:
                    batch = batches[k]
                    if len(payload) != len(batch):
                        raise ModalBackendError(
                            f"mapper returned {len(payload)} results for a batch of "
                            f"{len(batch)} jobs"
                        )
                    if attempts[k] > 1:
                        n_infra_retried += 1
                    records: list[EpisodeRecord] = []
                    batch_capture = _batch_capture_active(payload)
                    for job, result in zip(batch, payload, strict=True):
                        record = _storable(
                            _record(p, job, result, attempts[k], capture_active=batch_capture),
                            p.spec.retain_traces_for,
                        )
                        records.append(record)
                        if record.error is None:
                            n_ok += 1
                        else:
                            n_errored += 1
                            if record.error == _TIMEOUT_ERROR:
                                n_timeout += 1
                    _require_chaos_records(p, records)
                    store_batch(records)
                if first.stop:
                    # Nothing more is taken from the mapper, and closing its iterator is how a
                    # backend learns to cancel what is in flight, as a Ctrl-C does.
                    break
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                close()
        if first.stop:
            break
        for k in submitted:
            if k not in seen:
                infra(k, ModalBackendError("mapper returned no result for the batch"))
                if first.stop:
                    break

    if first.stop:
        store.mark_stopped(p.run_id, FIRST_BATCH_ERRORED)
    stopped_by = FIRST_BATCH_ERRORED if first.stop else "max_rollouts" if asked < total else None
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
        n_infra_retried=n_infra_retried,
        n_infra_failed=n_infra_failed,
    )


# ---------- cost and pre-flight ----------


def _rate_per_second(gpu: str | None) -> float | None:
    if gpu is None:
        return _PRICES_PER_SECOND["CPU"]
    name, _, count = gpu.partition(":")
    base = _PRICES_PER_SECOND.get(name.strip().upper())
    if base is None:
        return None
    if not count:
        return base
    return base * int(count) if count.isdigit() and int(count) > 0 else None


def estimate_cost(p: Plan, options: ModalOptions, image: ImageSpec) -> float | None:
    """USD, best effort: ``jobs × est_seconds_per_episode × rate(gpu)``, the jobs being those
    the run will submit: the rollouts left, at most ``max_rollouts``. ``None`` without an
    estimate or for a gpu that is not in the price table."""
    if options.est_seconds_per_episode is None:
        return None
    rate = _rate_per_second(image.gpu)
    if rate is None:
        return None
    jobs = _cost.priced_rollouts(len(p.pairs), options.max_rollouts)
    return jobs * options.est_seconds_per_episode * rate


def preflight_modal(p: Plan, target: ModalTarget, options: ModalOptions) -> str:
    """Text block describing the run. Non-interactive; the caller prints it and asks."""
    spec = p.spec
    image = target.image
    estimate = estimate_cost(p, options, image)
    gpu = "none" if image.gpu is None else image.gpu
    timeout = "none" if options.episode_timeout is None else f"{options.episode_timeout:g}s"
    mounts = (
        "Secrets: none"
        if not options.secrets
        else f"Secrets: {', '.join(options.secrets)} · mounted by name; "
        "Prove never reads the values"
    )
    covers = f"Modal's {_PRICES_ASOF} prices, which cover compute, not model tokens"
    if estimate is not None:
        cost = f"Cost: ~{_look.fmt_dollars(estimate)} (best-effort, {covers})"
    elif options.est_seconds_per_episode is None:
        cost = f"Cost: unknown (no estimate; {covers})"
    else:
        cost = f"Cost: unknown (no price for gpu {gpu} in the table; {covers})"
    # The agent's own calls follow the compute part, which is worded as it always was.
    cost += _cost.remote_tail(
        _cost.agent_of(spec, len(p.pairs), options.max_rollouts),
        compute_usd=estimate,
        cap=options.max_cost,
        cap_shown=False,
    )
    lines = [
        _sweep_line(spec),
        f"Backend: {_BACKEND} · target: {spec.target_id} · t_unit: {spec.t_unit}",
        f"Image: python {image.python} · {len(image.pip)} pip · gpu: {gpu} · "
        f"import: {target.import_path}",
        f"Target: {target.import_path} · resolved inside the container, not on this machine",
        f"Containers: up to {options.concurrency} · batch: {options.batch_size} · "
        f"episode timeout: {timeout}",
        mounts,
        cost,
    ]
    capture_line = _capture_line(spec.capture)
    if capture_line is not None:
        lines.append(capture_line)
    if p.resumed:
        lines.append(f"Resuming {p.run_id}: {p.already_stored} stored, {len(p.pairs)} to run")
    return "\n".join(lines) + "\n"


# ---------- the real mapper ----------

_CORE_REQUIREMENTS_FALLBACK = ("numpy", "pandas", "scipy", "pyarrow", "threadpoolctl")


def _core_requirements() -> tuple[str, ...]:
    """Prove's own runtime requirements, which the worker needs inside the container.
    These are Prove's, not the user's; the user's dependencies are never inferred."""
    try:
        requires = importlib.metadata.requires("poisson-prove") or []
    except importlib.metadata.PackageNotFoundError:
        return _CORE_REQUIREMENTS_FALLBACK
    core = tuple(req.strip() for req in requires if ";" not in req)
    return core or _CORE_REQUIREMENTS_FALLBACK


def _build_image(modal: Any, spec: ImageSpec) -> Any:
    if spec.dockerfile is not None:
        image = modal.Image.from_dockerfile(str(spec.dockerfile))
    else:
        image = modal.Image.debian_slim(python_version=spec.python)
        if spec.apt:
            image = image.apt_install(*spec.apt)
    image = image.pip_install(*_core_requirements())
    if spec.pip:
        image = image.pip_install(*spec.pip)
    return image.add_local_python_source("poisson_prove", *spec.local_packages)


def _outer_timeout(options: ModalOptions) -> int:
    """The Modal function's own timeout: a whole-batch hang is an infra failure, not silence."""
    if options.episode_timeout is None:
        return _MAX_OUTER_TIMEOUT_S
    seconds = options.episode_timeout * options.batch_size + _OUTER_TIMEOUT_GRACE_S
    return int(min(max(seconds, 1.0), _MAX_OUTER_TIMEOUT_S))


_MapItem = tuple[
    int, list[Job], str, float | None, dict[str, Any] | None, dict[str, Any] | None, str
]
"""One batch as it crosses to the container. The last value is this machine's version; a
machine from before the version check sends the six before it and no more."""
_MapOutput = tuple[int, list[Result] | None, str | None]

#: The first version whose container compares versions. An older one reads a batch as six
#: values and fails on the seventh.
_VERSION_CHECK_SINCE = "0.7.2"
#: How a container's answer starts when it refused the batch over its version. The sentence
#: after it is whole, so a machine from before the check prints it as the batch's failure.
_MISMATCH_MARK = "version mismatch: "
_UNPACK_OF_SIX = "too many values to unpack (expected 6"
#: How a worker's answer starts when the fault the sweep declared could not be applied there.
_FAULT_REFUSED_MARK = "fault refused: "


class _VersionMismatch(ModalBackendError):
    """This machine and the container run different versions: the sweep is refused, and no
    batch is retried or stored."""


def _refused_fault(failure: Any) -> None:
    """Raise the ``ChaosError`` a worker's failure carries, as this machine raises its own: a
    fault that cannot be applied fails the sweep, and running the batch again would only repeat
    the agent's calls. Any other failure is the caller's to report."""
    text = str(failure)
    if text.startswith(_FAULT_REFUSED_MARK):
        raise ChaosError(text[len(_FAULT_REFUSED_MARK) :])


def _mismatch_sentence(host: str, container: str | None) -> str:
    """The refusal, the same words whichever side found it. ``container`` is None for a
    container too old to say its version."""
    theirs = (
        f"runs {container}"
        if container is not None
        else f"runs an older one, from before {_VERSION_CHECK_SINCE}"
    )
    return (
        f"this machine runs Poisson Prove {host} and the Modal container {theirs}: a sweep "
        "needs the same version on both, because the container reads each batch as this "
        "machine wrote it. The container imported a poisson-prove its image installed, ahead "
        "of the copy this machine sends. Take poisson-prove out of the image (its Dockerfile, "
        f"or pip under [modal.image]) or pin it there as poisson-prove=={host}, then run the "
        "sweep again"
    )


def _from_before_the_check(exc: BaseException) -> bool:
    """Whether a batch failed the way a container from before the version check fails on a
    batch of seven values: unpacking it as six, before anything else runs."""
    return isinstance(exc, ValueError) and _UNPACK_OF_SIX in str(exc)


def _cap_blas_threads() -> None:
    """One BLAS thread in this process, unless its environment names a count. threadpoolctl sets
    ``KMP_DUPLICATE_LIB_OK`` when imported; it is taken out again, so the rollout's environment
    holds nothing Prove put there.

    The cap reaches the BLAS libraries the process has loaded, and SciPy ships one of its own, so
    SciPy's is loaded first: a rollout that imports scipy after the cap would otherwise start that
    pool on every core."""
    if (
        "OPENBLAS_NUM_THREADS" in os.environ
        or "OMP_NUM_THREADS" in os.environ
        or "MKL_NUM_THREADS" in os.environ
        or "BLIS_NUM_THREADS" in os.environ
    ):
        return
    had = "KMP_DUPLICATE_LIB_OK" in os.environ
    import scipy.linalg  # noqa: F401
    from threadpoolctl import threadpool_limits

    if not had and "KMP_DUPLICATE_LIB_OK" in os.environ:
        del os.environ["KMP_DUPLICATE_LIB_OK"]
    threadpool_limits(limits=1, user_api="blas")


def _container_batch(item: Sequence[Any]) -> _MapOutput:
    """The Modal function body. The batch index travels inside the item and comes back inside
    the output, because ``order_outputs=False`` loses position. A failure of the batch as a
    whole (a resolve error, for one) comes back as ``(k, None, traceback)`` so it keeps its
    index; only a container death loses it. The capture request rides the item too: it is the
    only way the run id reaches ``worker_batch`` without extending ``Job``. The chaos request
    rides beside it for the same reason: the hooks belong to the container, and nothing else
    crosses the boundary.

    The machine's version rides last, and a container at another version answers with the
    refusal instead of running the batch: read by another version's rules, the batch would fail
    on a field it does not know, or run with a table half read. A machine from before the check
    sends no version and is answered as before.

    A fault that could not be applied is not a failed batch either: it comes back marked, and
    ``_refused_fault`` raises it on the machine, where it ends the sweep.

    A run's workers share machines, and OpenBLAS (numpy and SciPy on Linux, and on macOS below
    numpy 2.0) starts a thread on every core in each process that names no thread count, so each
    worker caps its BLAS at one thread first, unless its environment names a count. The cap is
    the process's, so the forked child of a timed episode inherits it."""
    k, jobs, import_path, episode_timeout, capture, chaos = item[:6]
    host = item[6] if len(item) > 6 else None
    own = poisson_prove.__version__
    if host is not None and host != own:
        return k, None, _MISMATCH_MARK + _mismatch_sentence(str(host), own)
    try:
        _cap_blas_threads()
        results = worker_batch(jobs, import_path, episode_timeout, capture=capture, chaos=chaos)
        return k, results, None
    except ChaosError as exc:
        return k, None, _FAULT_REFUSED_MARK + str(exc)
    except Exception:
        return k, None, traceback.format_exc()


class _ModalMapper:
    """Wraps ``function.map(order_outputs=False, return_exceptions=True)`` as a ``Mapper``.

    Exceptions arrive as values without their batch index. Every input produces exactly one
    output, so once the map is drained the indices that never came back are the failed
    batches; the stray exceptions are paired with them in arrival order (only their repr
    matters, and only once retries are exhausted).

    A container at another version is not a failed batch: it raises ``_VersionMismatch`` out of
    the map, which ends the sweep with nothing retried and nothing stored for it. A fault that
    could not be applied in the container raises its ``ChaosError`` the same way.
    """

    def __init__(
        self,
        remote: Any,
        import_path: str,
        episode_timeout: float | None,
        capture: dict[str, Any] | None = None,
        chaos: dict[str, Any] | None = None,
    ) -> None:
        self.remote = remote
        self.import_path = import_path
        self.episode_timeout = episode_timeout
        self.capture = capture
        self.chaos = chaos

    def __call__(
        self, batches: Sequence[Sequence[Job]]
    ) -> Iterator[tuple[int, list[Result] | BaseException]]:
        items: list[_MapItem] = [
            (
                k,
                [tuple(job) for job in jobs],  # type: ignore[misc]
                self.import_path,
                self.episode_timeout,
                self.capture,
                self.chaos,
                poisson_prove.__version__,
            )
            for k, jobs in enumerate(batches)
        ]
        seen: set[int] = set()
        stray: list[BaseException] = []
        outputs = iter(self.remote.map(items, order_outputs=False, return_exceptions=True))
        try:
            for payload in outputs:
                if isinstance(payload, BaseException):
                    if _from_before_the_check(payload):
                        raise _VersionMismatch(
                            _mismatch_sentence(poisson_prove.__version__, None)
                        ) from payload
                    stray.append(payload)
                    continue
                k, results, failure = payload
                if k in seen:
                    continue
                seen.add(k)
                if results is None and str(failure).startswith(_MISMATCH_MARK):
                    raise _VersionMismatch(str(failure)[len(_MISMATCH_MARK) :])
                if results is None:
                    _refused_fault(failure)
                    yield k, ModalBackendError(f"worker failed: {failure}")
                else:
                    yield k, results
        finally:
            # Closed by the runner before the map is drained (an early stop): closing the map's
            # own iterator is Modal's cancel of the calls still in flight.
            close = getattr(outputs, "close", None)
            if close is not None:
                close()
        for k in range(len(batches)):
            if k not in seen:
                exc = stray.pop(0) if stray else ModalBackendError("no result returned")
                yield k, exc


def _telling(mapper: Mapper, on_start: Callable[[], None]) -> Mapper:
    """The mapper, with ``on_start`` called as each round of batches is about to be sent."""

    def call(
        batches: Sequence[Sequence[Job]],
    ) -> Iterator[tuple[int, list[Result] | BaseException]]:
        on_start()
        return mapper(batches)

    return call


def run_modal(
    p: Plan,
    target: ModalTarget,
    store: Store,
    *,
    options: ModalOptions = _DEFAULT_OPTIONS,
    on_progress: Callable[[int, int], None] | None = None,
    on_start: Callable[[], None] | None = None,
) -> RunSummary:
    """Run the plan on Modal. Imports ``modal`` here and nowhere else.

    Builds the app, the image from ``target.image``, and one function with the outer timeout
    (``episode_timeout × batch_size + 60``), ``retries=0`` (retries are ours, so attempts are
    counted and recorded), ``max_containers=concurrency`` and the named secrets of
    ``options.secrets`` mounted on that function; then ``run_with_mapper`` does the rest. The
    cost guard fires before the app starts. A secret is looked up by name in the caller's Modal
    workspace: no value is read on this machine, and none is attached to the image. A resume with
    nothing left to run marks the run complete and opens no app. ``on_start`` is called when the
    app is up, before each round of batches is sent.
    """
    stored = finish_stored(p, store)
    if stored is not None:
        return stored
    try:
        import modal
    except ImportError as exc:
        raise ModalNotInstalled(
            f"the Modal backend needs the `modal` package: {_INSTALL_HINT}"
        ) from exc
    _validate_options(options)
    _check_cost(p, options, target.image)
    image = _build_image(modal, target.image)
    app = modal.App(options.app_name)
    secrets = [modal.Secret.from_name(name) for name in options.secrets]
    remote = app.function(
        image=image,
        gpu=target.image.gpu,
        timeout=_outer_timeout(options),
        retries=0,
        max_containers=options.concurrency,
        serialized=True,
        secrets=secrets,
    )(_container_batch)
    mapper = _ModalMapper(
        remote,
        target.import_path,
        options.episode_timeout,
        _capture_payload(p.spec.capture, p.run_id),
        _chaos_payload(p.spec.chaos),
    )
    finished: list[RunSummary] = []
    refuse_if_complete(p, store)
    with app.run():
        finished.append(
            run_with_mapper(
                p,
                mapper if on_start is None else _telling(mapper, on_start),
                store,
                options=options,
                image=target.image,
                on_progress=on_progress,
            )
        )
    if not finished:
        # Modal's app.run() catches a Ctrl-C raised inside it, stops the app and returns
        # without raising it again; raised here, the sweep stops as an interrupted one.
        raise KeyboardInterrupt
    return finished[0]
