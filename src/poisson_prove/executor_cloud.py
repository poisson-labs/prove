"""The cloud backend: a sweep on a cluster Prove starts in the reader's own cloud account and stops
when the sweep ends, through the cluster software Burla (1.8.4, pinned exactly).

Burla 1.8.4 ships only the ``.py`` files of the local modules a caller has imported, and refuses
a call whose shipped code imports a local package inside a function. Prove as it stands trips
that rule, and a target package may read data files beside its own source. So this backend ships its
own bundle -- a deterministic tarball of the real package folders, data files included -- from a
small launcher (``_cloud_submit.py``) that imports none of them. The launcher calls
``remote_parallel_map`` on its own main thread and forwards every result over a pipe; each
worker unpacks the bundle into a real folder and runs Prove's ``_container_batch``, the function
Modal's containers run.

The cluster's life is Prove's: the coordinator (Burla's head) is started on this machine through
``_cloud_head.py`` (Burla's private start function, in a process of its own), the cluster's
settings, start, status and stop go through Burla's CLI and its JSON envelope, and every ending
of the sweep stops the nodes and the coordinator Prove started. An ownership record per account
(``_cloud_record.py``) says what Prove owns, so a sweep that died is found and stopped by the
next one.

Spend is capped by the tool, not only stated: every run declares its nodes, price, stop, cap
and ledger; a per-step JSON-lines ledger is checked before anything starts; the launcher stops
the job itself when the ledger total plus the run's accrued charge reaches the stop; and a
backstop kills the launcher's process group if it ever stops reporting.
"""

from __future__ import annotations

import contextlib
import dataclasses
import gzip
import hashlib
import importlib.machinery
import importlib.metadata
import importlib.util
import io
import json
import math
import os
import pickle
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import threading
import time
import tomllib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import MISSING, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from poisson_prove import (
    _agent_code,
    _cloud_instances,
    _cost,
    _look,
    _passed,
    _prices_cloud,
    _reason,
    _session,
    _signature,
    _stop,
    _where_checks,
)
from poisson_prove._cloud_record import Record, alive, alive_now, held_by
from poisson_prove._resolve import split_import_path
from poisson_prove.executor import (
    ExecutorError,
    Plan,
    RunSummary,
    _capture_line,
    _sweep_line,
    finish_stored,
    refuse_if_complete,
)
from poisson_prove.executor_modal import (
    FIRST_BATCH_ERRORED,
    Job,
    Mapper,
    ModalOptions,
    Result,
    _capture_payload,
    _chaos_payload,
    _jobs,
    _refused_fault,
    _texts,
    run_with_mapper,
)
from poisson_prove.store import Store
from poisson_prove.trace import Trace

__all__ = [
    "CloudBackendError",
    "CloudCostGuard",
    "CloudNotInstalled",
    "CloudOptions",
    "CloudSpendStop",
    "estimate_cloud_cost",
    "preflight_cloud",
    "run_cloud",
]

_BACKEND = "cloud"
_PIN = "1.8.4"
_ENGINE = {"name": "burla", "version": _PIN}
_INSTALL_HINT = 'pip install "poisson-prove[cloud]"'
#: After the stop's deadline, how long the launcher has to report before the parent sends it
#: SIGINT, and how long after that before its whole process group is killed.
_BACKSTOP_S = 60.0
_KILL_GRACE_S = 30.0
#: How long a forwarded Ctrl-C waits for the launcher's cancel report.
_CANCEL_WAIT_S = 30.0
_POLL_S = 0.2
#: The record's heartbeat while the job runs, and how long the stop polls the cluster's status.
_ALIVE_S = 30.0
_STOP_POLL_S = 120.0
#: How long the stop waits for the cloud to end the sweep's instances, and how often it reads the
#: cloud meanwhile.
_CLOUD_WAIT_S = 120.0
_CLOUD_POLL_S = 5.0
#: How often the progress line asks the cluster's status while it starts.
_STATUS_S = 10.0
#: The software's orphan rule: a node that cannot reach the coordinator stops itself after this.
_ORPHAN_MINUTES = 3.0


class CloudBackendError(ExecutorError):
    """The cloud backend cannot run as requested."""


class CloudRefusal(CloudBackendError):
    """Refused before anything is spent, in words given back exactly (no number respelled)."""

    verbatim = True

    def __init__(self, message: str, nexts: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.nexts = list(nexts)


class CloudNotInstalled(CloudBackendError):
    """``burla==1.8.4`` is not importable by the launcher. ``nexts`` holds the install line."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.nexts = [_INSTALL_HINT]


class CloudCostGuard(CloudBackendError):
    """Refused before anything starts: the ledger total plus the estimate is over the cap."""


class CloudSpendStop(CloudBackendError):
    """The stop fired mid-run; the run is partial and resumable."""

    #: What the sweep's document says stopped it: a limit the sweep file set, not an error.
    stopped_by = "stop_cost"


class CloudLedgerError(CloudBackendError):
    """The spend ledger cannot be read, or written to: ``what`` is which of the two."""

    def __init__(self, message: str, *, what: str = "read") -> None:
        super().__init__(message)
        self.what = what


class CloudStartError(CloudBackendError):
    """The cluster could not start; ``started`` says whether any node did (exit 3) or not (1)."""

    def __init__(self, message: str, nexts: Sequence[str] = (), *, started: bool = False) -> None:
        super().__init__(message)
        self.nexts = list(nexts)
        self.started = started


class CloudStopUnconfirmed(CloudBackendError):
    """The stop could not be confirmed; the record stays ``stopping``. Its one next is ``where``,
    which shows what was left and stops it, so no resume line follows it. ``spent`` says the
    nodes were this sweep's own (work started, money spent) and not an earlier sweep's."""

    unstopped = True
    only_nexts = True

    def __init__(self, message: str, *, spent: bool) -> None:
        super().__init__(message)
        self.nexts = ["poisson-prove where"]
        self.spent = spent


class _LeftDuringStop(KeyboardInterrupt):
    """The third Ctrl-C: Prove leaves the stop to the next cloud sweep."""


# ---------- options ----------


@dataclass(frozen=True)
class CloudOptions:
    provider: str
    region: str
    machine_type: str
    nodes: int
    ledger: Path
    stop_cost: float
    max_cost: float
    est_seconds_per_episode: float
    max_vcpus: int | None = None
    slots_per_node: int | None = None
    image: str | None = None
    idle_minutes: float = 5.0
    boot_minutes: float = 5.0
    usd_per_node_hour: float | None = None
    price_asof: str | None = None
    disk_gb: int | None = None
    packages: tuple[str, ...] = ()
    func_cpu: int = 1
    func_ram: int = 4
    batch_size: int = 256
    episode_timeout: float | None = None
    infra_retries: int = 2
    max_rollouts: int | None = None
    pass_env: tuple[str, ...] = ()
    rehearsal: str = "run"

    def __post_init__(self) -> None:
        object.__setattr__(self, "ledger", Path(self.ledger))
        object.__setattr__(self, "pass_env", _listed_names(self.pass_env))
        packages = _texts("packages", "a list of package names", self.packages)
        object.__setattr__(self, "packages", packages)
        checks: list[tuple[bool, str]] = [
            (
                self.provider in _prices_cloud.PROVIDERS,
                f"provider must be one of {', '.join(_prices_cloud.PROVIDERS)}",
            ),
            (isinstance(self.region, str) and bool(self.region), "region must be named"),
            (
                isinstance(self.machine_type, str) and bool(self.machine_type),
                "machine_type must be named",
            ),
            (_int(self.nodes) and self.nodes >= 1, "nodes must be an integer >= 1"),
            (bool(str(self.ledger)) and str(self.ledger) != ".", "ledger must name a file"),
            (_num(self.stop_cost) and self.stop_cost > 0, "stop_cost must be > 0"),
            (
                _num(self.max_cost) and _num(self.stop_cost) and self.max_cost >= self.stop_cost,
                "max_cost must be at least stop_cost",
            ),
            (
                _num(self.est_seconds_per_episode) and self.est_seconds_per_episode > 0,
                "est_seconds_per_episode must be > 0",
            ),
            (
                self.max_vcpus is None or (_int(self.max_vcpus) and self.max_vcpus >= 1),
                "max_vcpus must be an integer >= 1",
            ),
            (
                self.slots_per_node is None
                or (_int(self.slots_per_node) and self.slots_per_node >= 1),
                "slots_per_node must be an integer >= 1",
            ),
            (
                self.image is None or (isinstance(self.image, str) and bool(self.image)),
                "image must name a container image",
            ),
            (
                _num(self.idle_minutes) and 2 <= self.idle_minutes <= 60,
                "idle_minutes must be 2 to 60",
            ),
            (_num(self.boot_minutes) and self.boot_minutes >= 0, "boot_minutes must be >= 0"),
            (
                (self.usd_per_node_hour is None) == (self.price_asof is None),
                "usd_per_node_hour and price_asof are given together or not at all",
            ),
            (
                self.usd_per_node_hour is None
                or (_num(self.usd_per_node_hour) and self.usd_per_node_hour > 0),
                "usd_per_node_hour must be > 0",
            ),
            (
                self.price_asof is None
                or (isinstance(self.price_asof, str) and bool(self.price_asof)),
                "price_asof must say where and when the price was read",
            ),
            (
                self.disk_gb is None or (_int(self.disk_gb) and 10 <= self.disk_gb <= 2000),
                "disk_gb must be 10 to 2,000",
            ),
            (_int(self.func_cpu) and self.func_cpu >= 1, "func_cpu must be an integer >= 1"),
            (_int(self.func_ram) and self.func_ram >= 1, "func_ram must be an integer >= 1"),
            (_int(self.batch_size) and self.batch_size >= 1, "batch_size must be >= 1"),
            (_int(self.infra_retries) and self.infra_retries >= 0, "infra_retries must be >= 0"),
            (
                isinstance(self.rehearsal, str) and self.rehearsal in ("run", "compare", "off"),
                'rehearsal must be "run", "compare" or "off"',
            ),
        ]
        for ok, message in checks:
            if not ok:
                raise ValueError(message)
        if self.episode_timeout is not None and not (
            _num(self.episode_timeout) and self.episode_timeout > 0
        ):
            raise ValueError("episode_timeout must be > 0 when given")
        if self.max_rollouts is not None and not (
            _int(self.max_rollouts) and self.max_rollouts >= 1
        ):
            raise ValueError("max_rollouts must be >= 1 when given")

    @classmethod
    def from_sweep_file(cls, path: Path) -> CloudOptions:
        """The sweep file's ``[cloud]`` table. A missing field is refused by name, and a relative
        ``ledger`` resolves against the sweep file's folder; an unknown one the strict spec
        refused already."""
        path = Path(path)
        with path.open("rb") as fh:
            table = tomllib.load(fh).get("cloud")
        if not isinstance(table, Mapping):
            raise ValueError(f"{path} has no [cloud] table")
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(table) - known)
        if unknown:
            raise ValueError(f"[cloud] has unknown field(s): {', '.join(unknown)}")
        required = [
            f.name for f in fields(cls) if f.default is MISSING and f.default_factory is MISSING
        ]
        missing = [name for name in required if name not in table]
        if missing:
            raise ValueError(f"[cloud] is missing required field(s): {', '.join(missing)}")
        values = dict(table)
        shown = str(values["ledger"])
        ledger = Path(shown)
        if not ledger.is_absolute():
            ledger = Path(os.path.abspath(path.parent / ledger))
        values["ledger"] = ledger
        made = cls(**values)
        _SHOWN_LEDGER[made.ledger] = shown
        return made


_PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
#: The variables Prove does not send: they change how the worker itself runs (where it finds
#: programs, unpacks the bundle and looks for certificates, which proxy it goes through) rather
#: than what the agent is told.
_RESERVED = frozenset(
    (
        *("PATH", "HOME", "VIRTUAL_ENV", "TMPDIR", "TEMP", "TMP"),
        *("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"),
        *_PROXIES,
        *(name.lower() for name in _PROXIES),
    )
)
#: The same, by how they start: Python's own, the loader's and the cluster software's.
_RESERVED_STARTS = ("PYTHON", "LD_", "DYLD_", "BURLA_", "DISABLE_BURLA_", "UV_")
#: The reserved variables a worker has one of its own of, from its image or the cluster software.
_WORKERS_OWN = frozenset(
    (
        *("PATH", "HOME", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"),
        *("BURLA_IN_WORKER", "BURLA_PRIVATE", "DISABLE_BURLA_TELEMETRY"),
        *("UV_CACHE_DIR", "UV_LINK_MODE"),
    )
)


def _listed_names(listed: object) -> tuple[str, ...]:
    """``pass_env`` as names. An entry that is not a variable set here may be a pasted key, and
    many keys are made of a name's own characters, so a refusal tells it by its place alone."""
    if not isinstance(listed, (list, tuple)):
        raise ValueError('pass_env must be a list of variable names, such as ["OPENAI_API_KEY"]')
    names: list[str] = []
    for place, entry in enumerate(listed, 1):
        if not isinstance(entry, str) or not _agent_code.VARIABLE.fullmatch(entry):
            raise ValueError(
                f"pass_env, entry {place}, is not a variable's name: letters, digits and _, not "
                "starting with a digit"
            )
        if entry in names:
            raise ValueError(f"pass_env, entry {place}, repeats entry {names.index(entry) + 1}")
        if entry in _RESERVED or entry.startswith(_RESERVED_STARTS):
            why = "it changes how the worker itself runs"
            if _passed.set_here([entry]).values:
                raise ValueError(f"pass_env names {entry}, which Prove does not send: {why}")
            raise ValueError(f"pass_env, entry {place}, is a name Prove does not send: {why}")
        names.append(entry)
    return tuple(names)


def _passed_here(options: CloudOptions) -> _passed.Passed:
    """The variables the sweep passes, read from this process's environment by the plan, by the
    rehearsal and, once more, before the sweep starts anything. One that is not set here, or is
    set to nothing, is refused."""
    passed = _passed.set_here(options.pass_env)
    for place, name in enumerate(options.pass_env, 1):
        if name not in passed.values:
            refused = (
                f"[cloud] pass_env, entry {place}, is not the name of a variable set on this "
                "machine; set it, or take the entry out of the list"
            )
        elif not passed.values[name]:
            refused = (
                f"[cloud] pass_env names {name}, which is set to nothing on this machine; set it, "
                "or take the name out of the list"
            )
        else:
            continue
        raise _reason.tagged(CloudRefusal(refused), "setup")
    return passed


#: The ledger as the spec names it, for the plan's lines (the path stays absolute in the options).
_SHOWN_LEDGER: dict[Path, str] = {}


def _shown_ledger(options: CloudOptions) -> str:
    return _SHOWN_LEDGER.get(options.ledger, str(options.ledger))


@dataclass(frozen=True)
class Resolved:
    """The options with Prove's table applied: the price, its source, the disk it prices and the
    machine's size."""

    usd_per_node_hour: float
    price_source: str
    vcpus: int
    slots_per_node: int
    max_vcpus: int
    image: str
    #: Each node's disk in GB as Prove's price counts it (the size the cluster software boots);
    #: None when the reader gives the price.
    disk_gb_priced: int | None = None


def resolve(options: CloudOptions) -> Resolved:
    """Prove's price for the region and machine type, or the override; the defaults that follow
    from the machine's vCPUs. Refuses a pair the table does not hold without the override."""
    provider = options.provider
    name = _prices_cloud.NAMES.get(provider, provider)
    row = _prices_cloud.price(provider, options.region, options.machine_type, options.disk_gb)
    vcpus = _prices_cloud.vcpus(provider, options.machine_type)
    if options.usd_per_node_hour is not None:
        if vcpus is None and (options.slots_per_node is None or options.max_vcpus is None):
            raise CloudRefusal(
                f"{options.machine_type} is not a machine type Prove knows the vCPUs of; give "
                "slots_per_node and max_vcpus in [cloud] with the price"
            )
        price = float(options.usd_per_node_hour)
        source = str(options.price_asof)
        disk = None
    elif row is None:
        types = _prices_cloud.machine_types(provider, options.region)
        if not types:
            raise CloudRefusal(
                f"{options.region} is not in Prove's {name} prices; the regions are "
                f"{', '.join(_prices_cloud.regions(provider))} (or give usd_per_node_hour and "
                "price_asof in [cloud])"
            )
        raise CloudRefusal(
            f"{options.machine_type} is not in Prove's {name} prices for {options.region}; "
            f"the machine types are {', '.join(types)}"
        )
    else:
        price = row.usd_per_node_hour
        source = f"Prove's {name} prices for {options.region} of {row.asof}"
        disk = row.disk_gb
    size = vcpus if vcpus is not None else int(options.max_vcpus or 1) // options.nodes
    slots = options.slots_per_node or max(1, size // options.func_cpu)
    ceiling = options.max_vcpus if options.max_vcpus is not None else options.nodes * size
    image = options.image or f"python:3.{sys.version_info.minor}"
    return Resolved(price, source, size, slots, ceiling, image, disk)


def _int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _num(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _bound_minutes(idle_minutes: float) -> float:
    """The larger of the nodes' own idle stop and the software's orphan rule."""
    return max(float(idle_minutes), _ORPHAN_MINUTES)


# ---------- cost ----------


def _batches(p: Plan, options: CloudOptions) -> int:
    """The batches the run will submit: those of the rollouts left, at most ``max_rollouts``."""
    rollouts = _cost.priced_rollouts(len(p.pairs), options.max_rollouts)
    return math.ceil(rollouts / options.batch_size)


def estimate_cloud_cost(p: Plan, options: CloudOptions) -> float:
    """USD: the nodes, for as long as they are up, at Prove's price (or the override).

    ``nodes × usd_per_node_hour × (boot + waves × batch_size × est_seconds / 60 + idle) / 60``,
    with ``waves = ceil(batches / (nodes × slots_per_node))`` and every duration in minutes.
    """
    r = resolve(options)
    waves = math.ceil(_batches(p, options) / (options.nodes * r.slots_per_node))
    minutes = (
        options.boot_minutes
        + waves * options.batch_size * options.est_seconds_per_episode / 60
        + options.idle_minutes
    )
    return options.nodes * r.usd_per_node_hour * minutes / 60


def _charge(options: CloudOptions, elapsed_s: float, *, asked: bool) -> float:
    """A run's charge: its window plus both allowances in full, so the ledger reads high. Nothing
    where no machine was ``asked`` for, since none can be billed."""
    if not asked:
        return 0.0
    minutes = elapsed_s / 60 + options.boot_minutes + options.idle_minutes
    return options.nodes * resolve(options).usd_per_node_hour * minutes / 60


# ---------- the ledger ----------


class _Ledger:
    """One JSON-lines file per step. ``open`` and ``close`` lines are appended and fsynced, and
    never rewritten. A run whose ``open`` has no ``close`` counts as having spent its stop until
    it is closed; Prove closes one it finds left (``lost``)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def entries(self) -> list[dict[str, Any]]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except (FileNotFoundError, NotADirectoryError):
            return []
        except UnicodeDecodeError as exc:
            raise CloudLedgerError(
                f"ledger {self.path} cannot be read: it is not UTF-8 text"
            ) from exc
        except OSError as exc:
            raise CloudLedgerError(
                f"ledger {self.path} cannot be read: {exc.strerror or exc}"
            ) from exc
        out = []
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError as exc:
                raise CloudLedgerError(
                    f"ledger {self.path} line {number} is not JSON: {exc}"
                ) from exc
            if not isinstance(entry, dict):
                raise CloudLedgerError(f"ledger {self.path} line {number} is not an object")
            out.append(entry)
        return out

    def unclosed(self, *, exclude: str | None = None) -> list[str]:
        opened: dict[str, dict[str, Any]] = {}
        closed: set[str] = set()
        for entry in self.entries():
            if entry.get("event") == "open":
                opened[str(entry.get("run_id"))] = entry
            elif entry.get("event") == "close":
                closed.add(str(entry.get("run_id")))
        return [run for run in opened if run not in closed and run != exclude]

    def opened(self, run_id: str) -> dict[str, Any] | None:
        for entry in self.entries():
            if entry.get("event") == "open" and str(entry.get("run_id")) == run_id:
                return entry
        return None

    def total(self, *, exclude: str | None = None) -> float:
        entries = self.entries()
        total = sum(float(e.get("charge", 0.0)) for e in entries if e.get("event") == "close")
        open_lines = {str(e.get("run_id")): e for e in entries if e.get("event") == "open"}
        for run in self.unclosed(exclude=exclude):
            total += float(open_lines[run].get("stop_cost", 0.0))
        return total

    def _append(self, entry: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(entry), sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def open(self, **entry: Any) -> None:
        self._append({"event": "open", **entry})

    def close(self, **entry: Any) -> None:
        self._append({"event": "close", **entry})


def _check_cap(
    ledger: _Ledger,
    estimate: float,
    options: CloudOptions,
    *,
    exclude: str | None = None,
    agent: _cost.Agent | None = None,
) -> float:
    """Refuse a sweep whose compute estimate, with the ledger so far, is over the cap; with the
    agent's calls declared under ``[cost]``, the cap holds them too. Returns the ledger's total,
    which stays compute only, as the stop does."""
    total = ledger.total(exclude=exclude)
    priced = f"refused before anything starts: estimate {_look.fmt_dollars(estimate)}"
    over = (
        f"ledger total {_look.fmt_dollars(total)} is over the cap "
        f"{_look.fmt_dollars(options.max_cost)} (ledger {ledger.path})"
    )
    if agent is not None and agent.declared and not agent.free:
        if _cost.over(agent, options.max_cost, compute_usd=total + estimate):
            raise CloudCostGuard(f"{priced} plus {agent.phrase(basis=False)} plus {over}")
        return total
    if total + estimate > options.max_cost:
        raise CloudCostGuard(f"{priced} plus {over}")
    return total


# ---------- the bundle ----------


@dataclass(frozen=True)
class _Bundle:
    """The gzip'd tar the workers unpack, and what the manifest records about it."""

    data: bytes
    sha256: str
    packages: Mapping[str, Mapping[str, Any]]
    #: The listed packages' ``.env`` files, which are not in it, and their files that are and are
    #: not Python: either may hold a key, so the plan names both. Sorted, as the bundle names them;
    #: a folder left out whole ends in a slash.
    left_out: tuple[str, ...] = ()
    other_files: tuple[str, ...] = ()

    @property
    def size(self) -> int:
        return len(self.data)

    def record(self) -> dict[str, Any]:
        return {
            "sha256": self.sha256,
            "size": self.size,
            "packages": {name: dict(info) for name, info in self.packages.items()},
        }


def _single_file(spec: importlib.machinery.ModuleSpec) -> bool:
    """Whether the module is one ``.py`` file, not a package folder."""
    return not spec.submodule_search_locations and str(spec.origin).endswith(".py")


def _single_files(names: Sequence[str]) -> str:
    """The refusal of modules kept in single files, and how to make them something the bundle
    carries."""
    return (
        f"the bundle carries package folders, not single files: "
        f"{', '.join(f'{name}.py' for name in names)}; put them, and any file they import, in one "
        "folder with an __init__.py, import them by the folder's name, and list the folder in "
        "[cloud] packages"
    )


def _package_folder(name: str) -> Path:
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError) as exc:
        raise CloudBackendError(f"cannot find package {name!r} to bundle: {exc}") from exc
    if spec is not None and _single_file(spec):
        raise CloudBackendError(_single_files([name]))
    if spec is None or not spec.submodule_search_locations:
        raise CloudBackendError(
            f"{name!r} is not an installed package folder, so it cannot be bundled"
        )
    return Path(next(iter(spec.submodule_search_locations))).resolve()


def _git(folder: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        pass
    for dist in importlib.metadata.packages_distributions().get(name, []):
        try:
            return importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            continue
    return None


def _is_env(name: str) -> bool:
    return name == ".env" or name.startswith(".env.")


def _leads_to_env(path: Path, folder: Path) -> bool:
    """Whether a file of the package in ``folder`` is a ``.env`` file: by its own name, or by that
    of any file or folder it leads to, through any number of links. The folders that ``folder`` is
    itself in do not count: an environment is often kept in one named ``.env``."""
    if _is_env(path.name):
        return True
    seen: set[Path] = set()
    while path.is_symlink() and path not in seen:
        seen.add(path)
        written = path.parent / os.readlink(path)
        # As the link has it, whose folders may be links too, and where that is.
        path = written.parent.resolve() / written.name
        for at in (Path(os.path.normpath(written)), path):
            if any(map(_is_env, at.relative_to(os.path.commonpath([at, folder])).parts)):
                return True
    return False


def _build_bundle(packages: Sequence[str]) -> _Bundle:
    """``poisson_prove`` and each named package, as a deterministic gzip'd tar: sorted entries,
    mtimes and owners zeroed, modes 0644 and 0755, gzip mtime zero, no caches. A named package's
    ``.env`` files are left out, and so are a link that leads to one and a folder of that name:
    they hold keys, and a key is passed by its variable's name.

    Each named package is recorded with its version, commit and whether it has uncommitted
    changes; ``poisson_prove`` with its version only, since a commit of the tool says nothing
    about the user's code."""
    names = ["poisson_prove", *[name for name in packages if name != "poisson_prove"]]
    raw = io.BytesIO()
    info: dict[str, dict[str, Any]] = {}
    members: list[tuple[str, Path]] = []
    left_out: list[str] = []
    other_files: list[str] = []
    for name in names:
        own = name == "poisson_prove"
        folder = _package_folder(name)
        if own:
            info[name] = {"version": _version(name)}
        else:
            commit = _git(folder, "rev-parse", "HEAD")
            status = _git(folder, "status", "--porcelain", "--", ".") if commit else None
            info[name] = {
                "version": _version(name),
                "commit": commit,
                "dirty": None if status is None else bool(status),
            }
        for root, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            rel_root = Path(root).relative_to(folder)
            if not own:
                held = [d for d in dirs if _is_env(d)]
                left_out += [f"{os.path.normpath(Path(name) / rel_root / d)}/" for d in held]
                dirs[:] = [d for d in dirs if d not in held]
            members.append((os.path.normpath(str(Path(name) / rel_root)), Path(root)))
            for file in sorted(files):
                if file.endswith((".pyc", ".pyo")):
                    continue
                arcname = os.path.normpath(str(Path(name) / rel_root / file))
                if not own:
                    if _leads_to_env(Path(root) / file, folder):
                        left_out.append(arcname)
                        continue
                    # A link is sent as the file it leads to, so it is that file's name that says.
                    leads_to = os.path.realpath(Path(root) / file)
                    if not (file.endswith(".py") and leads_to.endswith(".py")):
                        other_files.append(arcname)
                members.append((arcname, Path(root) / file))
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for arcname, source in sorted(members):
            arcname = os.path.normpath(arcname)
            member = tarfile.TarInfo(arcname)
            member.mtime = 0
            member.uid = member.gid = 0
            member.uname = member.gname = ""
            if source.is_dir():
                member.type = tarfile.DIRTYPE
                member.mode = 0o755
                tar.addfile(member)
            else:
                data = source.read_bytes()
                member.size = len(data)
                member.mode = 0o755 if os.access(source, os.X_OK) else 0o644
                tar.addfile(member, io.BytesIO(data))
    compressed = io.BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode="wb", mtime=0, filename="") as gz:
        gz.write(raw.getvalue())
    data = compressed.getvalue()
    return _Bundle(
        data=data,
        sha256=hashlib.sha256(data).hexdigest(),
        packages=info,
        left_out=tuple(sorted(left_out)),
        other_files=tuple(sorted(other_files)),
    )


# ---------- the pre-flight's checks ----------


def _uncovered(names: Sequence[str]) -> str:
    """The refusal of local modules the target needs and the bundle lacks: a package folder is
    added to ``packages``, a single file is moved into one first."""
    specs = {name: importlib.util.find_spec(name) for name in names}
    files = [name for name, spec in specs.items() if spec is not None and _single_file(spec)]
    folders = [name for name in names if name not in files]
    said = []
    if folders:
        said.append(
            f"the bundle does not carry {', '.join(folders)}, which the target needs; add "
            f"{'it' if len(folders) == 1 else 'them'} to [cloud] packages"
        )
    if files:
        said.append(_single_files(files))
    return ". Also, ".join(said)


def _local_installs() -> list[str]:
    """Distributions a worker would lack: a non-editable local-folder or local-wheel install is
    importable here but never reaches a node."""
    found = []
    for dist in importlib.metadata.distributions():
        text = dist.read_text("direct_url.json")
        if not text:
            continue
        try:
            direct = json.loads(text)
        except ValueError:
            continue
        url = str(direct.get("url", ""))
        if not url.startswith("file:"):
            continue
        dir_info = direct.get("dir_info")
        if isinstance(dir_info, Mapping) and dir_info.get("editable"):
            continue
        if dir_info is not None or direct.get("archive_info") is not None:
            found.append(str(dist.metadata["Name"]))
    return sorted(set(found))


#: The reply is a pickle on the child's stdout, so the child keeps a copy of that pipe for the
#: reply alone and points file descriptor 1 at its stderr before anything of the target's runs:
#: what a rollout writes to stdout, at any level, cannot land in the reply.
#:
#: A batch gives back an error as a traceback's text, in which a message of several lines can look
#: like a class. So the rollout is called through ``watched``, which reads the class from the
#: exception as it leaves. An episode timeout runs the rollout in a process forked from this one,
#: so what was read crosses back in memory the two share: never in a file, since a message can
#: hold a key. One that does not fit there is left out, not cut.
_REHEARSAL = r"""
import io, mmap, os, pickle, struct, sys, tarfile
reply = os.fdopen(os.dup(1), "wb")
os.dup2(2, 1)
request = pickle.load(sys.stdin.buffer)
root = request["root"]
if root is None:
    sys.path[:] = request["paths"]
    # The bundle's files are new; this machine's may lie beside an old compiled copy.
    __import__("poisson_prove._fresh", fromlist=["run_from_source"]).run_from_source()
else:
    with tarfile.open(fileobj=io.BytesIO(request["bundle"]), mode="r:gz") as tar:
        tar.extractall(root, filter="data")
    sys.path[:] = [root, *request["stdlib"], *request["site"]]
module = __import__("poisson_prove.executor_modal", fromlist=["worker_batch"])
job, import_path, timeout, capture, chaos = request["args"]
told = mmap.mmap(-1, 1 << 20)
resolve = module._resolve_rollout


def class_of(exc):
    kind = type(exc)
    name = kind.__qualname__
    if kind.__module__ != "builtins":
        name = f"{kind.__module__}.{name}"
    if isinstance(exc, BaseExceptionGroup):
        name += " of " + ", ".join(sorted(set(classes_in(exc))))
    return name


def classes_in(group):
    for one in group.exceptions:
        if isinstance(one, BaseExceptionGroup):
            yield from classes_in(one)
        else:
            yield class_of(one)


def tell(exc):
    try:
        message = str(exc)
    except Exception:
        message = ""
    for said in (message, ""):
        data = pickle.dumps((class_of(exc), said))
        if len(data) + 8 <= len(told):
            told[: len(data) + 8] = struct.pack(">Q", len(data)) + data
            return


def watched_from(path):
    rollout = resolve(path)

    def watched(cfg, seed):
        try:
            return rollout(cfg, seed)
        except BaseException as exc:
            tell(exc)
            raise

    return watched


module._resolve_rollout = watched_from
try:
    result = module.worker_batch([job], import_path, timeout, capture=capture, chaos=chaos)[0]
    (size,) = struct.unpack(">Q", told[:8])
    out = ("ok", result, pickle.loads(told[8 : 8 + size]) if size else None)
except BaseException as exc:
    name = exc.name if isinstance(exc, ModuleNotFoundError) else None
    out = ("raised", f"{type(exc).__name__}: {exc}", name)
reply.write(pickle.dumps(out))
reply.flush()
"""


#: The worker's view of the target without a call of it: the bundle is unpacked, the target's
#: module imported from it and the rollout's parameters read. A connection that would leave
#: this machine is refused and named. The reply is a pickle on a copy of the child's stdout, as
#: the rehearsal's is.
_WORKER_IMPORT = r"""
import importlib, inspect, io, ipaddress, os, pickle, sys, tarfile
reply = os.fdopen(os.dup(1), "wb")
os.dup2(2, 1)
request = pickle.load(sys.stdin.buffer)
attempts = []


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
    attempts.append(where)
    raise NetworkBlocked("the plan does not allow a connection to " + where)


sys.addaudithook(_hook)
root = request["root"]
with tarfile.open(fileobj=io.BytesIO(request["bundle"]), mode="r:gz") as tar:
    tar.extractall(root, filter="data")
sys.path[:] = [root, *request["stdlib"], *request["site"]]
try:
    module = importlib.import_module(request["module"])
    found = getattr(module, request["attr"], None)
    if not callable(found):
        out = ("no-callable",)
    else:
        # Of a decorated function, what it wraps and what is called: ``_signature`` picks.
        read = []
        for follow in (True, False):
            try:
                params = inspect.signature(found, follow_wrapped=follow).parameters.values()
                read.append([(p.name, p.kind.name, p.default is not p.empty) for p in params])
            except (TypeError, ValueError):
                read.append(None)
        out = ("ok", *read)
except BaseException as exc:
    name = exc.name if isinstance(exc, ModuleNotFoundError) else None
    out = ("raised", f"{type(exc).__name__}: {exc}", name)
reply.write(pickle.dumps((out, attempts)))
reply.flush()
"""

#: How long the worker's view has to import the target.
_WORKER_IMPORT_LIMIT_S = 600


def _shown_lines(text: str) -> str:
    """Lines an agent wrote, as they are printed: a character a terminal acts on is written as its
    escape, and a line stays a line."""
    return "\n".join(map(_look.visible, text.splitlines()))


def _last_words(stderr: bytes, passed: _passed.Passed) -> str:
    """The end of what a process that gave no reply wrote on its stderr."""
    return _shown_lines(passed.mask(stderr.decode("utf-8", "replace"))[-4000:])


def _raised(raised: Sequence[str | None], passed: _passed.Passed) -> str:
    """What the target's code raised in a process of the plan's: the error, and the module it
    lacked where it was that."""
    error, missing = raised
    said = _shown_lines(passed.mask(str(error)))
    return f"{said}; the bundle does not carry {passed.mask(missing)!r}" if missing else said


def _worker_paths() -> dict[str, list[str]]:
    """What a worker's interpreter has on its path beside the bundle: the standard library and
    the venv's ``site-packages`` (no ``.pth``). The standard library is the base interpreter's:
    in a venv, ``platstdlib`` is the venv's own ``lib/pythonX.Y``, which holds ``site-packages``
    and no ``lib-dynload``."""
    base = sysconfig.get_paths(vars={"base": sys.base_prefix, "platbase": sys.base_exec_prefix})
    paths = sysconfig.get_paths()
    return {
        "stdlib": [
            base["stdlib"],
            base["platstdlib"],
            os.path.join(base["platstdlib"], "lib-dynload"),
        ],
        "site": sorted({paths["purelib"], paths["platlib"]}),
    }


def _worker_view_import(
    import_path: str, bundle: _Bundle, passed: _passed.Passed = _passed.NOTHING
) -> None:
    """Import the target in the worker's view and check a rollout's call fits it, without
    calling it. The view is the rehearsal's: an interpreter started ``-I -S`` with the unpacked
    bundle, the standard library and the venv's ``site-packages`` on its path, the variables
    ``passed`` alone and a fresh working directory. A connection off this machine is refused."""
    module_name, attr = split_import_path(import_path)
    with tempfile.TemporaryDirectory(prefix="poisson-prove-worker-view-") as scratch:
        request = {
            "root": os.path.join(scratch, "bundle"),
            "bundle": bundle.data,
            "module": module_name,
            "attr": attr,
            **_worker_paths(),
        }
        try:
            done = _session.run(
                [sys.executable, "-I", "-S", "-c", _WORKER_IMPORT],
                input=pickle.dumps(request),
                capture_output=True,
                env=dict(passed.values),
                cwd=scratch,
                timeout=_WORKER_IMPORT_LIMIT_S,
            )
        except subprocess.TimeoutExpired:
            raise CloudBackendError(
                f"importing the target in the worker's view took over {_WORKER_IMPORT_LIMIT_S} s"
            ) from None
    if done.returncode != 0 or not done.stdout:
        raise CloudBackendError(
            "the import of the target in the worker's view failed to run:\n"
            + _last_words(done.stderr, passed)
        )
    (kind, *rest), attempts = pickle.loads(done.stdout)
    if attempts:
        raise CloudBackendError(
            f"importing the target in the worker's view tried to connect to "
            f"{passed.mask(attempts[0])}; the plan does not allow it. Move the client's creation "
            f"into the rollout, so importing {module_name} connects to nothing"
        )
    if kind == "raised":
        raise CloudBackendError(
            f"the target does not import in the worker's view: {_raised(rest, passed)}"
        )
    if kind == "no-callable":
        raise CloudBackendError(f'"{module_name}" has no callable "{attr}" in the worker\'s view')
    wrapped, called = (
        None if read is None else [_signature.Param(*param) for param in read] for read in rest
    )
    params = _signature.seen(wrapped, called)
    if params is not None and not _signature.takes_cfg_and_seed(params):
        raise CloudBackendError(
            f"the target takes {passed.mask(_signature.shown(params))} in the worker's view; a "
            "rollout takes (cfg, seed)"
        )


#: What two calls of one rollout never share in a span: its ids, its clock readings and, between
#: this machine and the unpacked bundle, the file its code was loaded from.
_SPAN_VARIES = frozenset({"span_id", "parent_id", "start_ns", "end_ns"})
_ATTRS_VARY = frozenset({"otel.trace_id"})


def _steady_trace(trace: Any) -> Any:
    """A trace without what differs between any two calls. Each span keeps which span is its
    parent, by position, and everything it recorded. Anything that is not a trace is returned
    as it is."""
    doc = trace.to_dict() if isinstance(trace, Trace) else trace
    if not isinstance(doc, Mapping) or not isinstance(doc.get("spans"), list):
        return trace
    spans = [span for span in doc["spans"] if isinstance(span, Mapping)]
    if len(spans) != len(doc["spans"]):
        return trace
    position = {span.get("span_id"): i for i, span in enumerate(spans)}
    steady = []
    for span in spans:
        kept = {key: value for key, value in span.items() if key not in _SPAN_VARIES}
        kept["parent"] = position.get(span.get("parent_id"))
        if isinstance(span.get("code"), Mapping):
            kept["code"] = {k: v for k, v in span["code"].items() if k != "filepath"}
        if isinstance(span.get("attrs"), Mapping):
            kept["attrs"] = {k: v for k, v in span["attrs"].items() if k not in _ATTRS_VARY}
        steady.append(kept)
    return {**doc, "spans": steady}


def _comparable(result: Result) -> Any:
    """What the two views of job 0 are compared by. An error is its last line, in either shape
    it comes back in (bare text, or the dict that kept a trace). A result is everything but its
    wall time and what no two calls share in a trace it kept."""
    if isinstance(result, str) or "error" in result:
        text = result if isinstance(result, str) else str(result["error"])
        return ("error", text.strip().splitlines()[-1] if text.strip() else "")
    kept = {key: value for key, value in result.items() if key != "wall_time"}
    meta = kept.get("meta")
    if isinstance(meta, Mapping) and "trace" in meta:
        kept["meta"] = {**meta, "trace": _steady_trace(meta["trace"])}
    return kept


#: How many files that are not Python the ``Bundle:`` line names; ``--json`` holds them all.
_FILES_SHOWN = 10
#: How long one view's call of job 0 may take before the rehearsal is refused.
_REHEARSAL_LIMIT_S = 600
_THERE, _HERE = "the worker's view", "this machine's view"


@dataclass(frozen=True)
class _Gave:
    """What one call of job 0 gave: an ``episode``, an ``error`` or a ``timeout`` (its episode's).

    ``known`` is what an error is told from another by: the class of the exception that left the
    rollout, read from the exception and not from its text, or Prove's own words where nothing was
    raised. ``compared`` is what ``rehearsal = "compare"`` compares. ``words`` and ``shown`` are
    the two as they are printed: the passed values masked, and a character a terminal acts on
    written as its escape."""

    kind: str
    known: str
    words: str
    compared: Any
    shown: str


def _gave(
    result: Result,
    raised: tuple[str, str] | None,
    timeout: float | None,
    passed: _passed.Passed,
) -> _Gave:
    """``result`` as the rehearsal reads it. ``raised`` is the class and the message of what left
    the rollout, None where nothing did."""
    compared = _comparable(result)
    if not isinstance(result, str) and "error" not in result:
        outcome = _look.visible(passed.mask(str(result["outcome"])))
        shown = passed.mask(repr(passed.mask_strings(compared)))
        return _Gave("episode", outcome, f"an Episode, outcome {outcome}", compared, shown)
    # Masked whole, then taken by its last line: a value may hold a line end.
    text = passed.mask(result if isinstance(result, str) else str(result["error"]))
    shown = repr(_comparable(text))
    if text == "timeout":
        words = f"no result within the episode timeout ({timeout:g} s)"
        return _Gave("timeout", text, words, compared, shown)
    if raised is not None:
        known, message = raised
        first = _look.visible(_first_line(passed.mask(message)))
        words = _look.visible(passed.mask(known)) + (f": {first}" if first else "")
        return _Gave("error", known, words, compared, shown)
    # Nothing left the rollout, so the text is Prove's own.
    known = words = _look.visible(_first_line(text))
    if found := re.fullmatch(r"rollout returned (.+), expected Episode", known):
        known = words = f"returned {found[1]}, not an Episode"
    elif found := re.search(r"exited with code (-?\d+) before", known):
        known = words = f"its process ended with exit code {found[1]}"
    elif known.startswith("MetaNotSerializable: "):
        known = "MetaNotSerializable"
    return _Gave("error", known, words, compared, shown)


def _first_line(text: str) -> str:
    return next(iter(text.splitlines()), "").strip()


def _rehearse(
    p: Plan,
    import_path: str,
    bundle: _Bundle,
    options: CloudOptions,
    passed: _passed.Passed,
    view: str,
    after: _Gave | None = None,
) -> _Gave:
    """Job 0 called once in ``view``, in an interpreter started for it, so nothing is armed in
    this process. This machine's view is a plain interpreter with this process's ``sys.path``,
    environment and working directory. The worker's is started ``-I -S`` with the unpacked
    bundle, the standard library and the venv's ``site-packages`` (no ``.pth``) on its path, the
    passed variables alone and a fresh working directory.

    A call that gives no result is refused. ``after`` is what the worker's view gave before this
    one, which such a refusal then says: it is why this call was made."""
    args = (
        _jobs(p)[0],
        import_path,
        options.episode_timeout,
        _capture_payload(p.spec.capture, p.run_id),
        _chaos_payload(p.spec.chaos),
    )
    before = "" if after is None else f"\n  worker: {after.words}"
    request: dict[str, Any]
    with tempfile.TemporaryDirectory(prefix="poisson-prove-rehearsal-") as scratch:
        if view == _HERE:
            request = {"root": None, "paths": list(sys.path), "args": args}
            flags, env, cwd = [], dict(os.environ), os.getcwd()
        else:
            root = os.path.join(scratch, "bundle")
            request = {"root": root, "bundle": bundle.data, **_worker_paths(), "args": args}
            flags, env, cwd = ["-I", "-S"], dict(passed.values), scratch
        # In a session of its own, as every other process the plan starts: a stop of the sweep
        # ends the rehearsal together with whatever the rollout started.
        try:
            done = _session.run(
                [sys.executable, *flags, "-c", _REHEARSAL],
                input=pickle.dumps(request),
                capture_output=True,
                env=env,
                cwd=cwd,
                timeout=_REHEARSAL_LIMIT_S,
            )
        except subprocess.TimeoutExpired:
            raise CloudBackendError(
                f"the rehearsal of job 0 in {view} took over {_REHEARSAL_LIMIT_S} s{before}"
            ) from None
    if done.returncode != 0 or not done.stdout:
        raise CloudBackendError(
            f"the rehearsal of job 0 in {view} failed to run:{before}\n"
            + _last_words(done.stderr, passed)
        )
    kind, *rest = pickle.loads(done.stdout)
    if kind != "ok":
        raise CloudBackendError(f"job 0 does not run in {view}: {_raised(rest, passed)}{before}")
    result, raised = rest
    return _gave(result, raised, options.episode_timeout, passed)


def _head_line(options: CloudOptions, bundle: _Bundle) -> str:
    parts = []
    for name, info in bundle.packages.items():
        version = info.get("version") or "unversioned"
        if "commit" not in info:
            parts.append(f"{name} {version}")
            continue
        commit = info.get("commit")
        tag = "no git" if commit is None else str(commit)[:7]
        if info.get("dirty"):
            tag += ", uncommitted changes"
        parts.append(f"{name} {version} ({tag})")
    size_mb = bundle.size / 1e6
    line = f"Bundle: {', '.join(parts)} · {size_mb:.1f} MB · sha256 {bundle.sha256[:12]}…"
    if bundle.other_files:
        shown = map(_look.visible, bundle.other_files[:_FILES_SHOWN])
        line += f" · also sent, not .py: {', '.join(shown)}"
        more = len(bundle.other_files) - _FILES_SHOWN
        if more > 0:
            line += f" and {_look.fmt_count(more)} more, all named under --json"
    if bundle.left_out:
        shown = map(_look.visible, bundle.left_out)
        line += f" · left out: {', '.join(shown)} (name its variables in [cloud] pass_env)"
    return line


def _worker_view_line(options: CloudOptions, rehearsal: _cost.Rehearsal) -> str:
    if options.rehearsal == "off":
        then = (
            'no rehearsal ([cloud] rehearsal is "off"): what the import does not show, the first '
            "batch meets on the nodes"
        )
    elif not rehearsal.calls:
        then = "no rehearsal: a worker has already run a rollout of this run to an outcome"
    elif options.rehearsal == "compare":
        then = (
            "job 0 runs here in both views once the sweep is confirmed, before a node starts, and "
            "the two results must be equal"
        )
    else:
        then = (
            "once the sweep is confirmed, before a node starts, job 0 runs here as a worker would "
            "run it, and a second time as this machine would only if it gives no Episode"
        )
    return f"Worker view: the target imports from the bundle · {then}"


def _environment_line(options: CloudOptions, not_passed: Sequence[str]) -> str:
    """The variables a worker gets, and those the agent's code reads and it does not."""
    if options.pass_env:
        line = (
            f"Environment: {', '.join(options.pass_env)} · sent to each worker; Prove records the "
            "names, not the values"
        )
        reads = "also reads"
    else:
        line = (
            "Environment: none · a worker gets none of this machine's variables; name the ones "
            "your agent needs in [cloud] pass_env"
        )
        reads = "reads"
    if not_passed:
        names = ", ".join(not_passed)
        line += f" · your agent's code {reads} {names}, which Prove will not send"
    return line


@dataclass(frozen=True)
class Preflight:
    """What the checks before a cloud sweep found: the block the plan prints, and what only
    ``--json`` holds whole."""

    block: str
    env_not_passed: tuple[str, ...]
    bundle_other_files: tuple[str, ...]


def rehearsal_of(options: CloudOptions, left: int, *, answered: bool = False) -> _cost.Rehearsal:
    """The calls the sweep's rehearsal can make, with ``left`` rollouts to run: the one place they
    are counted, for the plan, its price, its ladder and the cap. ``answered`` says a cloud worker
    has already run a rollout of the run to an outcome, which shows what a rehearsal asks."""
    if options.rehearsal == "off" or answered or not left:
        return _cost.NOT_REHEARSED
    return _cost.Rehearsal(2, fewer=options.rehearsal == "run")


def agent_part(p: Plan, options: CloudOptions, rehearsal: _cost.Rehearsal) -> _cost.Agent:
    """The agent's part of the sweep's price: its rollouts, and the rehearsal's calls."""
    return _cost.agent_of(p.spec, len(p.pairs), options.max_rollouts, rehearsal)


def preflight_cloud(p: Plan, import_path: str, options: CloudOptions, *, masked: str) -> str:
    """The block a new sweep's plan prints, once every check before it has passed
    (``preflight_checks``)."""
    rehearsal = rehearsal_of(options, len(p.pairs))
    return preflight_checks(p, import_path, options, masked=masked, rehearsal=rehearsal).block


def preflight_checks(
    p: Plan,
    import_path: str,
    options: CloudOptions,
    *,
    masked: str,
    rehearsal: _cost.Rehearsal,
) -> Preflight:
    """Build the bundle, check it covers the target, import the target in the worker's view,
    read the ledger and estimate. The rollout is not called: job 0 is rehearsed once the sweep
    is confirmed (``rehearse_cloud``), in ``rehearsal``'s calls. The cap refusal is raised last
    and carries the block as its ``plan`` attribute, so the command line can keep the plan on
    screen when it refuses."""
    spec = p.spec
    # Each refusal says what it is about: the sweep file's machine or region (``spec``), what
    # this machine can bundle (``setup``), the rollout itself (``target``), the money (``cost``).
    with _reason.about("spec"):
        resolved = resolve(options)
    name = _prices_cloud.NAMES.get(options.provider, options.provider)
    with _reason.about("setup"):
        passed = _passed_here(options)
        bundle = _build_bundle(options.packages)
        needs = _agent_code.read(import_path)
        uncovered = sorted(needs.packages - set(bundle.packages))
        if uncovered:
            raise CloudBackendError(_uncovered(uncovered))
        installs = _local_installs()
        if installs:
            raise CloudBackendError(
                "this venv holds non-editable local installs a worker would lack: "
                f"{', '.join(installs)}; install them editable and add them to [cloud] packages, "
                "or install them from an index"
            )
    with _reason.about("target"):
        _worker_view_import(import_path, bundle, passed)
    not_passed = tuple(sorted(needs.variables - set(options.pass_env) - _WORKERS_OWN))
    ledger = _Ledger(options.ledger)
    estimate = estimate_cloud_cost(p, options)
    agent = agent_part(p, options, rehearsal)
    with _reason.about("cost"):
        total = ledger.total()
    n = options.nodes
    chaos = spec.chaos
    chaos_line = (
        "Chaos: none"
        if chaos is None
        else f"Chaos: fault {chaos.fault} · rate {chaos.rate:g} · "
        f"steps {', '.join(chaos.steps) or '-'} · armed in each worker; "
        "every ok row carries what it armed"
    )
    source = (
        f"{n} × {options.machine_type} at ${resolved.usd_per_node_hour:g}/node-hour, "
        f"{resolved.price_source}"
    )
    sent = ", the variables it is passed" if options.pass_env else ""
    if resolved.disk_gb_priced is not None:
        source += f", each node's disk priced at {resolved.disk_gb_priced} GB"
    lines = [
        _sweep_line(spec),
        f"Backend: {_BACKEND} · {name} · target: {spec.target_id} · t_unit: {spec.t_unit}",
        f"Account: {name} {masked}, signed in with the {name} CLI",
        f"Cluster: Prove starts {n} × {options.machine_type} in {options.region} "
        f"({resolved.vcpus} vCPU each, {n * resolved.vcpus} in all, ceiling {resolved.max_vcpus}) "
        f"running {resolved.image}, and stops them when the sweep ends · "
        f"{resolved.slots_per_node} {_look.noun(resolved.slots_per_node, 'slot')} each · "
        f"{n * resolved.slots_per_node} at once · "
        f"if this machine stops first, the nodes stop themselves within "
        f"{_bound_minutes(options.idle_minutes):g} min · this machine is kept from idle sleep "
        "while they run",
        _head_line(options, bundle),
        _worker_view_line(options, rehearsal),
        _environment_line(options, not_passed),
        f"Traffic: your code, its inputs{sent} and its results go between this machine and the "
        "nodes through Burla's relay (the cluster software Prove uses); the store stays on this "
        "machine",
        f"Cost: ~{_look.fmt_dollars(estimate)} this run ({source}) · "
        f"ledger {_shown_ledger(options)} {_look.fmt_dollars(total)} so far · "
        f"stop {_look.fmt_dollars(options.stop_cost)} · cap {_look.fmt_dollars(options.max_cost)}"
        + _cost.remote_tail(agent, compute_usd=estimate, cap=options.max_cost, cap_shown=True),
        chaos_line,
    ]
    capture_line = _capture_line(spec.capture)
    if capture_line is not None:
        lines.append(capture_line)
    if p.resumed:
        lines.append(f"Resuming {p.run_id}: {p.already_stored} stored, {len(p.pairs)} to run")
    text = "\n".join(lines) + "\n"
    try:
        _check_cap(ledger, estimate, options, agent=agent)
    except CloudCostGuard as exc:
        exc.plan = text  # type: ignore[attr-defined]
        raise _reason.tagged(exc, "cost") from None
    return Preflight(text, not_passed, bundle.other_files)


def rehearse_cloud(
    p: Plan,
    import_path: str,
    options: CloudOptions,
    *,
    account: str,
    rehearsal: _cost.Rehearsal,
    on_cluster: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """Job 0 on this machine before anything is started, recorded or stored, for a confirmed
    sweep: a rollout a worker could not run is refused with no node paid for. The calls are real
    calls of the rollout, and none is stored. ``on_cluster`` is told what a rehearsal that passes
    found (``rehearsed``).

    Under ``"run"`` job 0 runs as a worker would run it, and an Episode passes, whatever it says:
    a live model's reply never comes twice, so there is nothing to compare it with. Only an error
    or an episode timeout is run again, as this machine would: the agent that fails the same way
    here goes on, since a condition may well fail, and one that does not is refused. Under
    ``"compare"`` both views always run and any difference is refused.

    The plan was asked for some time ago, so the account and the cap are asked for again first: a
    sweep that would now be refused makes no paid call."""
    if not rehearsal.calls:
        return
    with _reason.about("setup"):
        _refuse_a_second(Record(options.provider, account).read(), options.provider)
        ledger, estimate = _Ledger(options.ledger), estimate_cloud_cost(p, options)
        _check_cap(ledger, estimate, options, agent=agent_part(p, options, rehearsal))
        passed = _passed_here(options)
        bundle = _build_bundle(options.packages)
    differs = "job 0 differs between this machine and the worker's view:"
    with _reason.about("target"):
        if options.rehearsal == "compare":
            here = _rehearse(p, import_path, bundle, options, passed, _HERE)
            there = _rehearse(p, import_path, bundle, options, passed, _THERE)
            if here.compared != there.compared:
                raise CloudBackendError(
                    f"{differs}\n  here:   {here.shown}\n  worker: {there.shown}"
                )
            same = f"gave equal results in both views: outcome {there.known}"
        else:
            there = _rehearse(p, import_path, bundle, options, passed, _THERE)
            if there.kind == "episode":
                said = f"job 0 ran as a worker would run it: outcome {there.known}"
                _tell_rehearsed(on_cluster, f"{said} · 1 call, not stored")
                return
            here = _rehearse(p, import_path, bundle, options, passed, _HERE, there)
            if (here.kind, here.known) != (there.kind, there.known):
                raise CloudBackendError(
                    f"{differs}\n  here:   {here.words}\n  worker: {there.words}\n  a worker gets "
                    "none of this machine's variables but those named in [cloud] pass_env"
                )
    if there.kind == "error":
        same = f"gave the same error in both views: {_look.visible(passed.mask(there.known))}"
    elif there.kind == "timeout":
        same = "ran past its episode timeout in both views"
    _tell_rehearsed(on_cluster, f"job 0 {same} · 2 calls, not stored")


def _tell_rehearsed(on_cluster: Callable[[dict[str, Any]], None] | None, sentence: str) -> None:
    _tell(on_cluster, {"phase": "rehearsed", "sentence": sentence})


def plan_object(
    options: CloudOptions,
    found: Preflight,
    *,
    masked: str,
    estimate: float,
    rehearsal: _cost.Rehearsal,
) -> dict[str, Any]:
    """The plan's ``cloud`` object under ``--json``."""
    resolved = resolve(options)
    return {
        "provider": options.provider,
        "region": options.region,
        "machine_type": options.machine_type,
        "nodes": options.nodes,
        "max_vcpus": resolved.max_vcpus,
        "slots_per_node": resolved.slots_per_node,
        "image": resolved.image,
        "account": masked,
        "usd_per_node_hour": resolved.usd_per_node_hour,
        "price_asof": resolved.price_source,
        "disk_gb_priced": resolved.disk_gb_priced,
        "estimate": estimate,
        "idle_minutes": options.idle_minutes,
        "stop_cost": options.stop_cost,
        "max_cost": options.max_cost,
        "pass_env": list(options.pass_env),
        "env_not_passed": list(found.env_not_passed),
        "rehearsal": options.rehearsal,
        "rehearsal_calls": rehearsal.calls,
        "bundle_other_files": list(found.bundle_other_files),
    }


# ---------- the launcher and the mapper ----------


def _launcher_argv() -> list[str]:
    """The command that starts the launcher. Tests point it at a fake."""
    return [sys.executable, "-I", str(Path(__file__).with_name("_cloud_submit.py"))]


def _send(fh: Any, message: Any) -> None:
    data = pickle.dumps(message)
    fh.write(struct.pack(">Q", len(data)) + data)
    fh.flush()


class _Pipe:
    """Length-prefixed pickles from the launcher, read without blocking the caller."""

    def __init__(self, fd: int) -> None:
        self.fd = fd
        self.buffer = b""
        self.eof = False

    def poll(self, timeout: float) -> list[Any]:
        messages: list[Any] = []
        if self.eof:
            return messages
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if ready:
            chunk = os.read(self.fd, 1 << 20)
            if not chunk:
                self.eof = True
            self.buffer += chunk
        while len(self.buffer) >= 8:
            (size,) = struct.unpack(">Q", self.buffer[:8])
            if len(self.buffer) < 8 + size:
                break
            messages.append(pickle.loads(self.buffer[8 : 8 + size]))
            self.buffer = self.buffer[8 + size :]
        return messages


_JOB_LEVEL = ("NodeDisconnected",)
_ENDED = ("ClusterShutdown", "ClusterRestarted")
_FIXES = {
    "JobStalled": "the job ended short; a Python mismatch shows up this way (the image must run "
    "this machine's 3.<minor>)",
    "NodesFailedToBoot": "the nodes failed to boot; the details are in the cluster software's log",
    "NoNodes": "no node of the cluster was ready when the job started",
    "NoCompatibleNodes": "no node fits func_cpu and func_ram; lower them in [cloud] or choose a "
    "larger machine_type",
    "UnsupportedLocalImport": "the cluster software refused the shipped code; the launcher must "
    "import nothing local",
    "FunctionTooBig": "the bundle is over the cluster software's 0.1 GB function limit",
}


class _CloudMapper:
    """A ``Mapper`` over the launcher: one launcher process, and one job call, per round."""

    def __init__(
        self,
        p: Plan,
        import_path: str,
        options: CloudOptions,
        resolved: Resolved,
        bundle: _Bundle,
        passed: _passed.Passed,
        deadline: float,
        head_url: str,
        log: Path,
        cancel: threading.Event | None = None,
    ) -> None:
        self.p = p
        self.import_path = import_path
        self.options = options
        self.resolved = resolved
        self.bundle = bundle
        self.passed = passed
        self.deadline = deadline
        self.head_url = head_url
        self.cancel = cancel
        self.software_log = log
        self.capture = _capture_payload(p.spec.capture, p.run_id)
        self.chaos = _chaos_payload(p.spec.chaos)
        self.log = options.ledger.with_suffix(".launcher.log")

    def _agree(self, rows: Sequence[Result]) -> None:
        if self.chaos is None:
            return
        for row in rows:
            if not isinstance(row, Mapping) or "error" in row:
                continue
            record = (row.get("backend_meta") or {}).get("chaos")
            if not isinstance(record, Mapping):
                continue  # presence is the shared runner's refusal
            wanted = (self.chaos["fault"], float(self.chaos["rate"]), list(self.chaos["steps"]))
            got = (
                record.get("fault"),
                float(record.get("rate", -1)),
                list(record.get("steps") or []),
            )
            empty_hooks = self.chaos["fault"] != "none" and not record.get("hooks")
            if got != wanted or empty_hooks:
                raise CloudBackendError(
                    f"run {self.p.run_id!r}: a worker armed {got} (hooks {record.get('hooks')}) "
                    f"where the run asked for {wanted}; refused before storing the batch"
                )

    def __call__(
        self, batches: Sequence[Sequence[Job]]
    ) -> Iterator[tuple[int, list[Result] | BaseException]]:
        items = [
            (
                k,
                [tuple(job) for job in jobs],
                self.import_path,
                self.options.episode_timeout,
                self.capture,
                self.chaos,
            )
            for k, jobs in enumerate(batches)
        ]
        request = {
            "items": items,
            "bundle": self.bundle.data,
            "bundle_sha256": self.bundle.sha256,
            "environment": dict(self.passed.values),
            "deadline": self.deadline,
            "pin": _PIN,
            "call": {
                "func_cpu": self.options.func_cpu,
                "func_ram": self.options.func_ram,
                "max_parallelism": self.options.nodes * self.resolved.slots_per_node,
            },
        }
        env = dict(os.environ)
        env["DISABLE_BURLA_TELEMETRY"] = "True"
        env["BURLA_CLUSTER_DASHBOARD_URL"] = self.head_url
        ends: list[int] = []
        try:
            msg_r, msg_w = os.pipe()
            ends += [msg_r, msg_w]
            watch_r, watch_w = os.pipe()
            ends += [watch_r, watch_w]
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with self.log.open("ab") as log:
                proc = _session.start(
                    [*_launcher_argv(), str(msg_w), str(watch_r)],
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=log,
                    pass_fds=(msg_w, watch_r),
                    env=env,
                )
        except BaseException:
            # No launcher was started, so nothing else holds or closes the two pipes.
            for end in ends:
                os.close(end)
            raise
        os.close(msg_w)
        os.close(watch_r)

        def feed() -> None:
            try:
                assert proc.stdin is not None
                proc.stdin.write(pickle.dumps(request))
                proc.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

        threading.Thread(target=feed, daemon=True).start()
        pipe = _Pipe(msg_r)
        seen: set[int] = set()
        stray: list[BaseException] = []
        done: tuple[Any, ...] | None = None
        forwarded = False
        sigint_at: float | None = None
        try:
            while done is None:
                try:
                    messages = pipe.poll(_POLL_S)
                    if self.cancel is not None and self.cancel.is_set():
                        # A face with no terminal signal (the app) asked to stop: the job in
                        # flight is cancelled now, as a Ctrl-C cancels it, not waited for.
                        raise KeyboardInterrupt
                except KeyboardInterrupt:
                    forwarded = True
                    self._forward_ctrl_c(proc, pipe)
                    raise
                for message in messages:
                    kind = message[0]
                    if kind == "result":
                        value = message[1]
                        k, results, failure = value
                        if k in seen or not 0 <= k < len(items):
                            continue
                        seen.add(k)
                        if results is None:
                            _refused_fault(failure)
                            yield k, CloudBackendError(f"worker failed: {failure}")
                        else:
                            self._agree(results)
                            yield k, results
                    elif kind == "exception":
                        _, name, text, index = message
                        exc = CloudBackendError(f"{name}: {text}")
                        if isinstance(index, int) and 0 <= index < len(items) and index not in seen:
                            seen.add(index)
                            yield index, exc
                        else:
                            stray.append(exc)
                    elif kind in ("done", "missing"):
                        done = message
                if done is None and pipe.eof:
                    done = (
                        "done",
                        "error",
                        "LauncherExited",
                        f"the launcher exited ({proc.poll()}) without reporting",
                    )
                now = time.time()
                if done is None and sigint_at is None and now > self.deadline + _BACKSTOP_S:
                    sigint_at = now
                    _signal(proc, signal.SIGINT)
                if done is None and sigint_at is not None and now > sigint_at + _KILL_GRACE_S:
                    _killpg(proc)
                    raise CloudSpendStop(
                        f"run {self.p.run_id!r}: the launcher did not report after the stop and "
                        "was killed with its process group; the cluster is stopped next "
                        f"(ledger {self.options.ledger})"
                    )
        finally:
            if done is None and not forwarded and proc.poll() is None:
                # Leaving early (the runner raised, or this generator was closed): cancel the job
                # the way a Ctrl-C would, then make sure nothing is left running.
                self._forward_ctrl_c(proc, pipe)
            os.close(msg_r)
            os.close(watch_w)
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                _killpg(proc)
        assert done is not None
        if done[0] == "missing":
            raise CloudNotInstalled(
                "the launcher cannot import the cluster software in this environment"
            )
        how = done[1]
        if how in ("complete", "interrupted"):
            for k in range(len(items)):
                if k not in seen:
                    yield k, stray.pop(0) if stray else CloudBackendError("no result returned")
            return
        if how == "stopped":
            raise CloudSpendStop(
                f"run {self.p.run_id!r}: the stop fired at "
                f"{_look.fmt_dollars(self.options.stop_cost)}"
            )
        if how == "canceled":
            if forwarded:
                raise KeyboardInterrupt
            raise _ExternalCancel(f"JobCanceled: {done[2]} (the job was cancelled outside Prove)")
        name, text = done[2], done[3]
        if how == "ended":
            raise _ExternalCancel(f"{name}: {text}")
        fix = _FIXES.get(name, "")
        if name == "version":
            raise CloudBackendError(
                f"the launcher found the cluster software at {text}, and this backend is pinned "
                f"to {_PIN}: {_INSTALL_HINT}"
            )
        self._log(f"{name}: {text}")
        raise CloudBackendError(
            f"the cluster refused the run ({name}): "
            + (fix or f"the details are in {self.software_log}")
        )

    def _log(self, text: str) -> None:
        with contextlib.suppress(OSError):
            self.software_log.parent.mkdir(parents=True, exist_ok=True)
            with self.software_log.open("a", encoding="utf-8") as fh:
                fh.write(text.rstrip() + "\n")

    def _forward_ctrl_c(self, proc: subprocess.Popen[bytes], pipe: _Pipe) -> None:
        _signal(proc, signal.SIGINT)
        until = time.time() + _CANCEL_WAIT_S
        while time.time() < until:
            if any(m[0] == "done" for m in pipe.poll(_POLL_S)) or pipe.eof:
                return


class _ExternalCancel(CloudBackendError):
    """Someone ended the job outside Prove; the ledger closes the run as cancelled."""


def _signal(proc: subprocess.Popen[bytes], sig: int) -> None:
    try:
        os.kill(proc.pid, sig)
    except ProcessLookupError:
        pass


def _killpg(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


# ---------- the cluster software: the coordinator launcher and the CLI ----------


def _head_argv() -> list[str]:
    """The command that starts Prove's coordinator launcher (and the readiness probe). Tests
    point it at a fake."""
    return [sys.executable, "-I", str(Path(__file__).with_name("_cloud_head.py"))]


def _cli_argv() -> list[str]:
    """The cluster software's management CLI. Tests point it at a fake."""
    return [sys.executable, "-I", "-m", "burla"]


class _SoftwareError(Exception):
    """The cluster software answered an error: its code and its own text (for the log only)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _last_json(text: str) -> dict[str, Any] | None:
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                loaded = json.loads(line)
            except ValueError:
                continue
            return loaded if isinstance(loaded, dict) else None
    return None


class _Software:
    """The cluster software for one account. Every process is started in a session of its own,
    so a terminal's Ctrl-C reaches Prove alone; the software's own text goes to ``log``."""

    def __init__(self, provider: str, account: str, region: str, log: Path) -> None:
        self.provider = provider
        self.account = account
        self.region = region
        self.log = log
        #: Whether the sweep was asked to stop by something other than a signal (the app's
        #: Ctrl-C, which is a key there). Asked while a call waits, and an interrupt then.
        self.interrupted: Callable[[], bool] | None = None

    def asked_to_stop(self) -> bool:
        return self.interrupted is not None and self.interrupted()

    def env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("BURLA_PRIVATE", None)
        env["BURLA_CLOUD"] = self.provider
        if self.provider == "aws":
            env["AWS_REGION"] = self.region
        env["DISABLE_BURLA_TELEMETRY"] = "True"
        return env

    def note(self, text: str) -> None:
        try:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with self.log.open("a", encoding="utf-8") as fh:
                stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                fh.write(f"{stamp}  {text.rstrip()}\n")
        except OSError:
            pass

    def _run(
        self,
        argv: list[str],
        *,
        kill_on_interrupt: bool,
        timeout: float | None,
        tick: Callable[[], None] | None = None,
    ) -> str:
        """One command of the cluster software, until it ends: its output. Every command goes
        through here.

        ``tick`` is called as the command is waited for, about ten times a second, and may raise
        to end the wait. Whatever is raised here ends the command and its whole session, a
        caller's own exception from a signal handler included. With ``kill_on_interrupt`` False
        (the cluster's stop, which must not be cut short) only the time limit ends it."""
        self.log.parent.mkdir(parents=True, exist_ok=True)
        out = b""
        proc: subprocess.Popen[bytes] | None = None
        try:
            with self.log.open("ab") as log:
                proc = _session.start(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    env=self.env(),
                )
            until = None if timeout is None else time.time() + timeout
            assert proc.stdout is not None
            while True:
                ready, _, _ = select.select([proc.stdout], [], [], 0.1)
                if ready:
                    chunk = os.read(proc.stdout.fileno(), 1 << 16)
                    if not chunk:
                        break
                    out += chunk
                if until is not None and time.time() > until:
                    _killpg(proc)
                    raise _SoftwareError("TIMEOUT", f"{' '.join(argv[-3:])} did not answer")
                if self.asked_to_stop():
                    raise KeyboardInterrupt
                if tick is not None:
                    tick()
            proc.wait()
        except BaseException:
            if proc is not None and kill_on_interrupt:
                _killpg(proc)
            raise
        finally:
            if proc is not None and proc.stdout is not None:
                proc.stdout.close()
        text = out.decode("utf-8", "replace")
        self.note(text)
        return text

    def head(self, *args: str, timeout: float | None = 300) -> dict[str, Any]:
        text = self._run([*_head_argv(), *args], kill_on_interrupt=True, timeout=timeout)
        doc = _last_json(text)
        if doc is None:
            raise _SoftwareError(
                "HEAD_UNREACHABLE", f"the coordinator launcher said: {text[-2000:]}"
            )
        if doc.get("error"):
            raise _SoftwareError(
                str(doc.get("code") or "HEAD_UNREACHABLE"), str(doc.get("message"))
            )
        return doc

    def cli(
        self, url: str, *args: str, kill_on_interrupt: bool = True, timeout: float | None = 600
    ) -> dict[str, Any]:
        argv = [*_cli_argv(), "--head", url, *args]
        text = self._run(argv, kill_on_interrupt=kill_on_interrupt, timeout=timeout)
        doc = _last_json(text)
        if doc is None:
            raise _SoftwareError("TRANSPORT_ERROR", f"no answer from {' '.join(args)}")
        if not doc.get("ok"):
            error = doc.get("error") or {}
            raise _SoftwareError(str(error.get("code", "UNKNOWN")), str(error.get("message", "")))
        data = doc.get("data")
        return data if isinstance(data, dict) else {}

    def start_cluster(self, url: str, tick: Callable[[], None]) -> dict[str, Any]:
        """``cluster start``, which answers when every node is ready: its whole answer, an error
        included. It has no time limit of its own; ``tick`` holds the sweep's spend to its stop."""
        argv = [*_cli_argv(), "--head", url, "cluster", "start"]
        return _last_json(self._run(argv, kill_on_interrupt=True, timeout=None, tick=tick)) or {}


def _listed(status: Mapping[str, Any]) -> int:
    counts = status.get("node_counts") or {}
    return int(sum(int(v) for v in counts.values())) if isinstance(counts, Mapping) else 0


def _refuse_a_second(found: Mapping[str, Any] | None, provider: str) -> None:
    """One sweep per account at a time: refuse while the sweep of the account's record runs."""
    pid = held_by(found)
    if pid is not None:
        name = _prices_cloud.NAMES.get(provider, provider)
        where = "in this same program" if pid == os.getpid() else "from this machine"
        raise CloudRefusal(
            f"another sweep is running on this {name} account {where} (process {pid})"
        )


def _words(
    code: str, message: str, options: CloudOptions, log: Path, *, quota_fits: bool = False
) -> tuple[str, list[str]]:
    """The software's error in Prove's words, and the one next. ``quota_fits``: the account's
    vCPU quota, read, holds the cluster, so a refusal on it is the quota in use, not too small."""
    name = _prices_cloud.NAMES.get(options.provider, options.provider)
    region, machine = options.region, options.machine_type
    if code == "HEAD_UNREACHABLE" or "HEAD_UNREACHABLE" in message:
        return f"the cluster software did not start on this machine; the details are in {log}", []
    if "MissingDependency" in message or "botocore[crt]" in message:
        return (
            "the cloud extra is incomplete: signing in with aws login needs a package it installs",
            [_INSTALL_HINT],
        )
    if f"Not signed in to {name}" in message:
        return (
            f"the cluster could not start: this machine's {name} sign-in has expired or is missing",
            ["aws login"],
        )
    if "VcpuLimitExceeded" in message and quota_fits:
        # Instances still shutting down count against the quota: most likely the last cluster's.
        return (
            f"your {name} account's vCPU quota in {region} is in use (the last cluster may still "
            f"be stopping); try again in a minute, lower nodes, or ask {name} for more",
            [],
        )
    if "VcpuLimitExceeded" in message:
        return (
            f"your {name} account's vCPU quota in {region} is too small for {options.nodes} × "
            f"{machine}; lower nodes, or ask {name} for more",
            [],
        )
    if "INSUFFICIENT_INSTANCE_CAPACITY" in message:
        return (
            f"{name} has no {machine} capacity in {region} right now; try another machine type "
            "or region",
            [],
        )
    if "UnauthorizedOperation" in message and "service control policy" in message:
        # An organization's policy denies the launch, whoever signs in: on AWS a spend limit's
        # early control "Stop new resource launches" is one (the AWS rerun of 2026-11-12).
        return (
            f"a policy on this {name} account (such as a spend limit) does not allow starting "
            f"instances in {region}",
            ["check the account's spend limit, or ask its administrator"],
        )
    if "UnauthorizedOperation" in message:
        return f"your {name} sign-in is not allowed to start instances in {region}", []
    if "OptInRequired" in message:
        return f"your {name} account is not opted in to {region}", []
    if "Nodes cannot reach the head" in message or "its relay tunnel" in message:
        # The second is the coordinator's own start: its relay did not open in 15 s.
        return (
            "the cluster could not open its connection to this machine; check this machine's "
            "network and run the sweep again",
            [],
        )
    return (
        f"an unexpected failure inside poisson-prove ({code}); the details are in {log}",
        [],
    )


# ---------- the run ----------


def _placement(
    p: Plan,
    options: CloudOptions,
    resolved: Resolved,
    bundle: _Bundle,
    estimate: float,
    total: float,
    masked: str,
) -> dict[str, Any]:
    return {
        "cloud": {
            "provider": options.provider,
            "region": options.region,
            "machine_type": options.machine_type,
            "nodes": options.nodes,
            "slots_per_node": resolved.slots_per_node,
            "image": resolved.image,
            "max_vcpus": resolved.max_vcpus,
            "idle_minutes": options.idle_minutes,
            "usd_per_node_hour": resolved.usd_per_node_hour,
            "price_asof": resolved.price_source,
            "estimate": estimate,
            "ledger": str(options.ledger),
            "ledger_total": total,
            "stop_cost": options.stop_cost,
            "max_cost": options.max_cost,
            "pass_env": list(options.pass_env),
            "rehearsal": options.rehearsal,
            "func_cpu": options.func_cpu,
            "func_ram": options.func_ram,
            "boot_minutes": options.boot_minutes,
            "account": masked,
            "engine": dict(_ENGINE),
        },
        "bundle": bundle.record(),
    }


def _tell(on_cluster: Callable[[dict[str, Any]], None] | None, event: dict[str, Any]) -> None:
    if on_cluster is None:
        return
    with contextlib.suppress(BrokenPipeError, OSError, ValueError):
        on_cluster(event)


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class _Presses:
    """Ctrl-C, SIGTERM and SIGHUP during a cloud sweep the command line runs.

    Until the stop begins, the first of them is an interrupt where ``_stop`` says a signal
    interrupts: not while a batch that came back is written, nor after the last one, where it is
    only noted. From the interrupt on the stop is under way: no later press can interrupt the way
    to it. That holds for the interrupt the sweep raises itself once a batch is stored, for a
    signal that came while it was written. While the cluster stops, one press says once that
    Prove is stopping it, and the next leaves at once (the nodes then stop themselves, and the
    next cloud sweep finishes the stop).

    It stands in for the command line's own handlers and for Python's defaults, so a caller of
    the Python API who installed no handler has the cluster stopped as the command line does. A
    handler the caller installed stays in place, and a signal the process was started ignoring
    stays ignored (a sweep under ``nohup`` is not stopped by a closed terminal). Each signal
    taken is recorded, so the command line can name the first.

    An interrupt the caller is handling when the sweep starts (a sweep started inside ``except
    KeyboardInterrupt:``) is the caller's: it does not make this sweep's signals only noted. A
    handler the caller installs during the sweep, for a signal Prove took, is left in place at
    the end."""

    def __init__(self, on_cluster: Callable[[dict[str, Any]], None] | None, bound: float) -> None:
        self.on_cluster = on_cluster
        self.bound = bound
        self.stopping = False
        self.presses = 0
        self.previous: dict[int, Any] = {}
        self.counted = contextlib.ExitStack()
        self.outer: tuple[BaseException, ...] = ()
        # One bound method, installed and then recognised by identity.
        self.handler = self._pressed

    def __enter__(self) -> _Presses:
        if threading.current_thread() is not threading.main_thread():
            return self
        self.outer = _stop.in_flight()
        taken = [sig for sig in _stop.SIGNALS if _stop.takes(sig) or _stop.is_default(sig)]
        try:
            if taken:
                # Over Python's defaults the command line's count is not running: start it, so a
                # signal that comes while rows are written is kept for the next boundary.
                self.counted.enter_context(_stop.counting())
            for sig in taken:
                # What is there is kept before Prove's is installed, so a signal that comes
                # between the two leaves nothing unrecorded.
                self.previous[sig] = signal.getsignal(sig)
                signal.signal(sig, self.handler)
        except BaseException:
            # A signal taken part-way: nothing is left installed or counting.
            self._put_back()
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        self._put_back()

    def _put_back(self) -> None:
        """Each handler as it was, where Prove's is still the one installed: one the caller
        installed meanwhile stays."""
        previous, self.previous = self.previous, {}
        for sig, handler in previous.items():
            if signal.getsignal(sig) is self.handler:
                signal.signal(sig, handler)
        self.counted.close()

    def stop_begins(self) -> None:
        self.stopping = True

    def _pressed(self, signum: int, frame: Any) -> None:
        _stop.note(signum)
        if not self.stopping:
            if _stop.interrupts(self.outer):
                self.stopping = True
                raise KeyboardInterrupt
            if not _stop.answering(self.outer):
                return
            # The sweep raised the interrupt itself, for a signal noted while a batch was
            # written: the stop is under way, and this press is the one after it.
            self.stopping = True
        self.presses += 1
        if self.presses > 1:
            raise _LeftDuringStop
        _tell(
            self.on_cluster,
            {
                "phase": "note",
                "sentence": "stopping the cluster; press Ctrl-C again to leave it, and the "
                f"nodes will stop themselves within {self.bound:g} min",
            },
        )


class _Heartbeat:
    def __init__(self, record: Record) -> None:
        self.record = record
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._beat, daemon=True)

    def _beat(self) -> None:
        while not self.done.wait(_ALIVE_S):
            with contextlib.suppress(OSError):
                self.record.update(last_alive=alive_now())

    def __enter__(self) -> _Heartbeat:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.done.set()
        self.thread.join(timeout=5)


def _poll_off(software: _Software, url: str) -> tuple[bool, int]:
    """Status until the cluster is off with no node listed, up to ``_STOP_POLL_S``."""
    until = time.time() + _STOP_POLL_S
    listed = 0
    while True:
        try:
            status = software.cli(url, "cluster", "status", kill_on_interrupt=False, timeout=60)
            listed = _listed(status)
            if status.get("status") == "off" and listed == 0:
                return True, 0
        except _SoftwareError:
            pass
        if time.time() >= until:
            return False, listed
        time.sleep(min(1.0, max(0.05, _STOP_POLL_S / 20)))


def _limit_words(seconds: float) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        return f"{int(seconds // 60)} min"
    return _look.fmt_duration(seconds)


def _unconfirmed(region: str, listed: int, seconds: float, *, spent: bool) -> CloudStopUnconfirmed:
    return CloudStopUnconfirmed(
        f"the nodes may still be running in {region}; Prove could not confirm they stopped "
        f"({listed} listed after {_limit_words(seconds)})",
        spent=spent,
    )


def _foreign(name: str, pid: object) -> CloudRefusal:
    return CloudRefusal(
        f"a cluster coordinator Prove did not start is running for this {name} account "
        f"(process {pid}); Prove does not change or stop what it did not start"
    )


def _port(url: str) -> int | None:
    found = re.search(r":(\d+)(?:/|$)", url)
    return int(found[1]) if found else None


def _coordinator(url: str, pid: int) -> dict[str, Any]:
    """What the record says of the coordinator Prove started."""
    return {"pid": pid, "url": url, "port": _port(url), "started_at": time.time()}


def _keep_head_log(record: Record, source: object) -> None:
    """The coordinator's own log, copied beside the record when the coordinator stops."""
    if not isinstance(source, str) or not source:
        return
    with contextlib.suppress(OSError):
        record.head_log_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, record.head_log_path)


def _stop_coordinator(
    software: _Software,
    record: Record,
    pid: int,
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> bool:
    """Stop the coordinator Prove started and keep its log. Whether it is gone: one that is not
    is said once, and the record, left as it is, hands it to the next cloud sweep."""
    gone = False
    try:
        answer = software.head("stop", software.provider, software.account, str(pid))
    except _SoftwareError as exc:
        software.note(f"coordinator stop: {exc.code}: {exc.message}")
    else:
        _keep_head_log(record, answer.get("log"))
        gone = bool(answer.get("stopped", True))
    if gone or not alive(pid):
        return True
    _tell(
        on_cluster,
        {
            "phase": "note",
            "sentence": "the cluster software Prove started on this machine did not stop "
            f"(process {pid}); the next cloud sweep stops it",
        },
    )
    return False


def _whose(run_name: str | None) -> str:
    return "this sweep" if run_name is None else f'the sweep of "{run_name}"'


def _settle(
    software: _Software,
    region: str,
    since: float,
    until: float | None,
    run_name: str | None,
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> tuple[int | None, int]:
    """The cloud's own view of a sweep's nodes, after the cluster software's stop: every instance
    tagged ``burla-cluster-node`` launched in the window, read with the AWS CLI; any still running
    is terminated, with one note; then the read again until none is pending, running or shutting
    down, up to ``_CLOUD_WAIT_S``.

    ``run_name`` is None for the sweep stopping now, else the earlier sweep's name. Returns how
    many instances the sweep launched (None when the cloud could not be read) and how many still
    run at the end (pending or running: the stop is then not confirmed)."""
    if software.provider != "aws":
        return None, 0
    seen = _cloud_instances.read(region, since, until)
    if seen is None:
        software.note(f"describe-instances in {region} did not answer")
        again = "; poisson-prove where checks again" if run_name is None else ""
        _tell(
            on_cluster,
            {
                "phase": "note",
                "sentence": f"Prove could not read this AWS account's instances in {region}, so "
                f"it could not check that every node launched for {_whose(run_name)} has "
                f"stopped{again}",
            },
        )
        return None, 0
    ended: list[str] = []
    limit = time.time() + _CLOUD_WAIT_S
    while True:
        live = [i.id for i in seen if i.state in _cloud_instances.LIVE and i.id not in ended]
        if live and _cloud_instances.terminate(region, live):
            software.note(f"terminated in {region}: {', '.join(live)}")
            ended += live
        waiting = [i for i in seen if i.state in _cloud_instances.WAITED]
        now = time.time()
        if not waiting or now >= limit:
            break
        time.sleep(max(0.0, min(_CLOUD_POLL_S, limit - now)))
        seen = _cloud_instances.read(region, since, until) or seen
    if ended:
        n = len(ended)
        _tell(
            on_cluster,
            {
                "phase": "note",
                "sentence": f"the cluster software stopped, but {n} node{'s' if n != 1 else ''} "
                f"it launched for {_whose(run_name)} {'were' if n != 1 else 'was'} still "
                f"running in {region}; Prove terminated {'them' if n != 1 else 'it'} with the "
                f"AWS CLI ({', '.join(ended)})",
            },
        )
    left = [i for i in seen if i.state in _cloud_instances.LIVE and i.id not in ended]
    return len(seen), len(left)


def _last_window(
    found: Mapping[str, Any],
    software: _Software,
    region: str,
    name_of: Callable[[str], str],
    on_cluster: Callable[[dict[str, Any]], None] | None,
    *,
    until: float | None,
) -> None:
    """The last sweep's window, read again by bare ``where`` and the next cloud sweep: from its
    ``started_at`` to its ``stopped_at`` (open while it was not stopped). Only a sweep that asked
    for nodes has one. Raises when a node of it cannot be terminated."""
    if found.get("booted_at") is None or found.get("started_at") is None:
        return
    since = float(found["started_at"])
    name = name_of(str(found.get("run_id")))
    _, left = _settle(software, region, since, until, name, on_cluster)
    if left:
        raise _unconfirmed(region, left, _CLOUD_WAIT_S, spent=False)


def _region_of(found: Mapping[str, Any], opened: Mapping[str, Any] | None, fallback: str) -> str:
    return str(found.get("region") or (opened or {}).get("region") or fallback)


def _close_lost(found: Mapping[str, Any]) -> float | None:
    """Close the ledger line of a sweep that died ``lost``, at an upper bound: the charge, or
    None when its line was closed already or was never opened. A sweep whose record says it had
    asked for no machine is charged nothing; one that does not say, as an earlier Prove's does
    not, is taken to have asked."""
    run_id = str(found.get("run_id"))
    ledger = _Ledger(Path(str(found.get("ledger"))))
    opened = ledger.opened(run_id)
    if opened is None or run_id not in ledger.unclosed():
        return None
    since = float(opened.get("start") or found.get("started_at") or time.time())
    last_alive = float(found.get("last_alive") or since)
    minutes = (
        (last_alive - since) / 60
        + _bound_minutes(float(opened.get("idle_minutes", 5.0)))
        + float(opened.get("boot_minutes", 5.0))
    )
    rate = int(opened.get("nodes", 1)) * float(opened.get("usd_per_node_hour", 0.0))
    asked = "booted_at" not in found or found["booted_at"] is not None
    charge = rate * minutes / 60 if asked else 0.0
    try:
        ledger.close(run_id=run_id, end=time.time(), charge=charge, ended="lost")
    except OSError as exc:
        raise CloudLedgerError(
            f"ledger {ledger.path} cannot be written: {exc.strerror or exc}", what="written"
        ) from exc
    return charge


def _charge_unsure(exc: CloudLedgerError, run_name: str) -> CloudLedgerError:
    """The ledger's own trouble, and what it means for the sweep whose nodes were stopped."""
    return CloudLedgerError(
        f'{exc}; Prove stopped the nodes of the sweep of "{run_name}" but could not make sure '
        "its charge is in that file; mend it, then run poisson-prove where",
        what=exc.what,
    )


def _record_failed_restart(software: _Software, record: Record) -> None:
    """A coordinator start that failed or was interrupted may have begun one all the same. None
    was running for this account just before, so it is Prove's own: the record names it, and the
    next ``where`` or cloud sweep stops it, and the nodes through it."""
    with contextlib.suppress(_SoftwareError):
        left = software.head("find", software.provider, software.account)
        pid = left.get("pid")
        if left.get("alive") and isinstance(pid, int):
            record.update(coordinator=_coordinator(str(left.get("url")), pid))


def _finish_leftover(
    found: Mapping[str, Any],
    software: _Software,
    record: Record,
    name_of: Callable[[str], str],
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> None:
    """A record not ``stopped`` is a sweep that died. Stop its nodes and its coordinator, close
    its ledger line ``lost`` at an upper bound, and say so once. When the stop cannot be
    confirmed the record is left as it is, and the sweep that found it is refused.

    The nodes come first: a ledger that cannot be read or written is raised only once they are
    stopped, and the record then says the ledger is still to be seen to."""
    name = _prices_cloud.NAMES.get(software.provider, software.provider)
    run_id = str(found.get("run_id"))
    opened: dict[str, Any] | None = None
    with contextlib.suppress(CloudLedgerError):  # raised again below, the nodes stopped
        opened = _Ledger(Path(str(found.get("ledger")))).opened(run_id)
    region = _region_of(found, opened, software.region)
    recorded = found.get("coordinator")
    pid = recorded.get("pid") if isinstance(recorded, Mapping) else None
    began = time.time()
    try:
        head = software.head("find", software.provider, software.account)
        if head.get("alive") and pid is not None and head.get("pid") == pid:
            # Its coordinator outlived it: the nodes are stopped through it.
            url = str(head["url"])
            software.cli(url, "cluster", "stop", kill_on_interrupt=False)
            confirmed, listed = _poll_off(software, url)
        elif head.get("alive"):
            raise _foreign(name, head.get("pid"))
        else:
            # Its coordinator is gone: one is started only to ask what is listed, and stop it.
            try:
                started = software.head("start", software.provider, software.account)
            except BaseException:
                _record_failed_restart(software, record)
                raise
            url, pid = str(started["url"]), int(started["pid"])
            record.update(coordinator=_coordinator(url, pid))
            confirmed, listed = True, _listed(software.cli(url, "cluster", "status"))
            if listed:
                software.cli(url, "cluster", "stop", kill_on_interrupt=False)
                confirmed, listed = _poll_off(software, url)
    except _SoftwareError as exc:
        software.note(f"stopping what an earlier sweep left: {exc.code}: {exc.message}")
        raise _unconfirmed(region, 0, time.time() - began, spent=False) from None
    if not confirmed:
        raise _unconfirmed(region, listed, _STOP_POLL_S, spent=False)
    assert isinstance(pid, int)
    if not _stop_coordinator(software, record, pid, on_cluster):
        raise _unconfirmed(region, 0, time.time() - began, spent=False)
    # What the software missed: the window is open, since the sweep never stopped.
    _last_window(found, software, region, name_of, on_cluster, until=None)
    since = float((opened or {}).get("start") or found.get("started_at") or began)
    trouble: CloudLedgerError | None = None
    try:
        charge = _close_lost(found)
    except CloudLedgerError as exc:
        trouble = exc
        spent = f"its ledger could not be {exc.what}"
    else:
        spent = (
            "its ledger line was closed when it ended"
            if charge is None
            else f"charged {_look.fmt_dollars(charge)} to the ledger as an upper bound"
        )
    record.update(state="stopped", stopped_at=time.time(), ledger_unsure=trouble is not None)
    up_since = datetime.fromtimestamp(since, UTC).strftime("%H:%MZ")
    _tell(
        on_cluster,
        {
            "phase": "note",
            "sentence": f'the cluster from the sweep of "{name_of(run_id)}" had not stopped; '
            f"Prove stopped it (up since {up_since}, {spent})",
        },
    )
    if trouble is not None:
        raise _charge_unsure(trouble, name_of(run_id)) from trouble


def _see_to_ledger(
    found: Mapping[str, Any],
    record: Record,
    name_of: Callable[[str], str],
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> None:
    """The ledger of a sweep whose nodes were stopped while the file could not be read or
    written: its line is closed now, where it was left open. Raises while it still cannot be."""
    run_name = name_of(str(found.get("run_id")))
    try:
        charge = _close_lost(found)
    except CloudLedgerError as exc:
        raise _charge_unsure(exc, run_name) from exc
    record.update(ledger_unsure=False)
    if charge is not None:
        _tell(
            on_cluster,
            {
                "phase": "note",
                "sentence": f'the sweep of "{run_name}" was charged '
                f"{_look.fmt_dollars(charge)} to the ledger as an upper bound",
            },
        )


def _what_was_left(
    found: Mapping[str, Any],
    software: _Software,
    record: Record,
    name_of: Callable[[str], str],
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> None:
    """The last record of this account: a sweep that died is finished; a stopped one has
    its window read again, for a node the software never listed, and its ledger, where that
    could not be seen to when the nodes were stopped."""
    if found.get("state") != "stopped":
        _finish_leftover(found, software, record, name_of, on_cluster)
        return
    region = _region_of(found, None, software.region)
    end = found.get("stopped_at") or found.get("last_alive")
    _last_window(found, software, region, name_of, on_cluster, until=float(end) if end else None)
    if found.get("ledger_unsure"):
        _see_to_ledger(found, record, name_of, on_cluster)


def finish_what_was_left(
    provider: str,
    account: str,
    region: str,
    *,
    name_of: Callable[[str], str],
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> None:
    """Stop what an earlier sweep left on this account, as the next cloud sweep would; for the
    verb that only says where sweeps run."""
    record = Record(provider, account)
    found = record.read()
    if not found:
        return
    _refuse_a_second(found, provider)
    software = _Software(provider, account, region, record.log_path)
    _what_was_left(found, software, record, name_of, on_cluster)


def _hold_stop(run_id: str, options: CloudOptions, deadline: float) -> None:
    """Raise the spend stop once its deadline has passed."""
    if time.time() >= deadline:
        raise CloudSpendStop(
            f"run {run_id!r}: the stop fired at {_look.fmt_dollars(options.stop_cost)}"
        )


def _stopped_before(stop: CloudSpendStop) -> Mapper:
    """The mapper of a run whose spend stop came before its first batch: the run is stored with
    no row, so ``--resume`` continues it, and the stop goes on as it came."""

    def mapper(batches: Any) -> Any:
        raise stop

    return mapper


def _start_nodes(
    software: _Software,
    url: str,
    options: CloudOptions,
    run_id: str,
    booted_at: float,
    deadline: float,
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> dict[str, Any]:
    """``cluster start``, which answers when every node is ready, with the starting line's
    count asked of the status every ``_STATUS_S`` meanwhile. Returns the software's answer.
    Booting nodes are billed, so a start still waiting at ``deadline`` raises the spend stop."""

    def starting(ready: int) -> None:
        _tell(
            on_cluster,
            {
                "phase": "starting",
                "nodes": options.nodes,
                "ready": ready,
                "machine_type": options.machine_type,
                "region": options.region,
                "seconds": time.time() - booted_at,
            },
        )

    asked = time.time()

    def tick() -> None:
        nonlocal asked
        _hold_stop(run_id, options, deadline)
        if time.time() - asked < _STATUS_S:
            return
        asked = time.time()
        # A status that does not answer is given up at the deadline, not after it.
        limit = max(0.1, min(60.0, deadline - asked))
        with contextlib.suppress(_SoftwareError):
            counts = software.cli(url, "cluster", "status", timeout=limit).get("node_counts")
            if isinstance(counts, Mapping):
                starting(int(counts.get("ready", 0)) + int(counts.get("running", 0)))

    starting(0)
    return software.start_cluster(url, tick)


def run_cloud(
    p: Plan,
    import_path: str,
    store: Store,
    *,
    options: CloudOptions,
    account: str,
    on_progress: Callable[[int, int], None] | None = None,
    on_cluster: Callable[[dict[str, Any]], None] | None = None,
    name_of: Callable[[str], str] | None = None,
    cancel: threading.Event | None = None,
    rehearsal: _cost.Rehearsal = _cost.NOT_REHEARSED,
) -> RunSummary:
    """Start the cluster, run the plan on it through the launcher into ``store``, and stop
    everything Prove started, however the sweep ends.

    ``on_cluster`` is told the cluster's phases (``starting``, ``ready``, ``stopping``,
    ``stopped``), each ``note`` for the reader, and once, after a confirmed stop, the
    ``summary`` the result shows. ``name_of`` gives a run's name for a note about an earlier
    sweep. ``cancel``, once set, is a Ctrl-C from a face that gets no signal (the terminal
    app): whatever is under way (the coordinator's start, the boot, the job) is interrupted at
    once, the cluster is stopped, and the ledger's line closes ``cancelled``. ``rehearsal`` is the
    calls the plan priced beside the rollouts: the cap goes on holding them. A resume with nothing
    left to run marks the run complete, and starts and charges nothing."""
    stored = finish_stored(p, store)
    if stored is not None:
        return stored
    _where_checks.refuse_on_windows()
    resolved = resolve(options)
    name = _prices_cloud.NAMES.get(options.provider, options.provider)
    masked = mask(account)
    name_of = name_of or (lambda run: run)
    record = Record(options.provider, account)
    software = _Software(options.provider, account, options.region, record.log_path)
    ledger = _Ledger(options.ledger)
    estimate = estimate_cloud_cost(p, options)

    # One sweep per account at a time; then what an earlier sweep left; then what Prove did not
    # start. All of it before anything of this sweep is recorded or started.
    found = record.read()
    _refuse_a_second(found, options.provider)
    if found:
        _what_was_left(found, software, record, name_of, on_cluster)
    try:
        head = software.head("find", options.provider, account)
    except _SoftwareError as exc:
        software.note(f"coordinator find: {exc.code}: {exc.message}")
        line, nexts = _words(exc.code, exc.message, options, record.log_path)
        raise CloudStartError(line, nexts) from None
    if head.get("alive"):
        raise _foreign(name, head.get("pid"))
    total = _check_cap(ledger, estimate, options, agent=agent_part(p, options, rehearsal))
    # A variable can be gone since the plan. These values are the ones sent, whatever becomes of
    # this process's environment while the nodes start.
    passed = _passed_here(options)
    bundle = _build_bundle(options.packages)
    if p.produced_by is not None:
        p = dataclasses.replace(
            p, produced_by={**p.produced_by, "bundle": {"sha256": bundle.sha256}}
        )
    refuse_if_complete(p, store)

    start = time.time()
    rate = options.nodes * resolved.usd_per_node_hour / 3600
    allowances = (options.boot_minutes + options.idle_minutes) * 60
    deadline = start + max(0.0, (options.stop_cost - total) / rate - allowances)
    life = _Life()
    ended = "error"
    stop: CloudSpendStop | None = None
    summary: RunSummary | None = None
    failure: BaseException | None = None

    def worded(exc: _SoftwareError, *, started: bool = False) -> CloudStartError:
        fits = False
        if "VcpuLimitExceeded" in exc.message and options.provider == "aws":
            allowed = _where_checks.aws_quota(options.region)
            fits = allowed is not None and allowed >= options.nodes * resolved.vcpus
        line, nexts = _words(exc.code, exc.message, options, record.log_path, quota_fits=fits)
        return CloudStartError(line, nexts, started=started)

    with _Presses(on_cluster, _bound_minutes(options.idle_minutes)) as presses:
        # ``cancel`` is the interrupt of a face that gets no signal. It interrupts the way a
        # press does: until the stop begins, and never the stop itself.
        software.interrupted = lambda: (
            cancel is not None and cancel.is_set() and not presses.stopping
        )
        try:
            try:
                if software.asked_to_stop():
                    raise KeyboardInterrupt
                # The record and the ledger, before anything is started.
                record.write(
                    state="starting",
                    pid=os.getpid(),
                    run_id=p.run_id,
                    ledger=str(options.ledger),
                    started_at=start,
                    last_alive=alive_now(),
                    nodes=options.nodes,
                    region=options.region,
                    coordinator=None,
                    cluster_id=None,
                    software_version=_PIN,
                    booted_at=None,
                )
                life.recorded = True
                ledger.open(
                    run_id=p.run_id,
                    start=start,
                    estimate=estimate,
                    nodes=options.nodes,
                    machine_type=options.machine_type,
                    usd_per_node_hour=resolved.usd_per_node_hour,
                    price_asof=resolved.price_source,
                    stop_cost=options.stop_cost,
                    max_cost=options.max_cost,
                    provider=options.provider,
                    region=options.region,
                    account=masked,
                    idle_minutes=options.idle_minutes,
                    boot_minutes=options.boot_minutes,
                )
                life.opened = True
                # The coordinator.
                life.asked = True
                try:
                    started = software.head("start", options.provider, account)
                except _SoftwareError as exc:
                    software.note(f"coordinator start: {exc.code}: {exc.message}")
                    raise worded(exc) from None
                life.url, life.head_pid = str(started["url"]), int(started["pid"])
                record.update(coordinator=_coordinator(life.url, life.head_pid))
                # Nothing Prove did not ask for.
                try:
                    status = software.cli(life.url, "cluster", "status")
                except _SoftwareError as exc:
                    raise worded(exc) from None
                if _listed(status) or int(status.get("active_job_count") or 0):
                    life.leave_nodes = True
                    raise CloudRefusal(
                        f"the cluster on this {name} account has nodes or jobs Prove did not "
                        "start; Prove does not change or stop what it did not start"
                    )
                # The cluster's shape.
                shape = [
                    *("--region", options.region),
                    *("--machine-type", options.machine_type),
                    *("--quantity", str(options.nodes)),
                    *("--image", resolved.image),
                    # Always the disk: the software keeps an earlier sweep's on the account.
                    *("--disk-gb", str(options.disk_gb or _prices_cloud.DISK_DEFAULT_GB)),
                    *("--inactivity-timeout-seconds", str(round(options.idle_minutes * 60))),
                    *("--max-vcpus", str(resolved.max_vcpus)),
                ]
                try:
                    software.cli(life.url, "settings", "update", *shape)
                except _SoftwareError as exc:
                    raise worded(exc) from None
                # The nodes: from here some may be up, and billed. With the spend at its stop
                # already none is asked for.
                early: CloudSpendStop | None = None
                answer: dict[str, Any] = {"ok": True}
                refuse_if_complete(p, store)
                try:
                    _hold_stop(p.run_id, options, deadline)
                    life.booted_at = time.time()
                    life.any_node = True
                    life.started = options.nodes
                    # From here the window of the sweep's own nodes is open.
                    record.update(booted_at=life.booted_at)
                    answer = _start_nodes(
                        software,
                        life.url,
                        options,
                        p.run_id,
                        life.booted_at,
                        deadline,
                        on_cluster,
                    )
                except CloudSpendStop as exc:
                    early = exc
                if not answer.get("ok"):
                    error = answer.get("error")
                    error = error if isinstance(error, Mapping) else {}
                    with contextlib.suppress(_SoftwareError):
                        now = software.cli(life.url, "cluster", "status")
                        life.any_node = _listed(now) > 0
                        life.started = _listed(now)
                    raise worded(
                        _SoftwareError(
                            str(error.get("code", "UNKNOWN")), str(error.get("message", ""))
                        ),
                        started=life.any_node,
                    )
                mapper: Mapper
                if early is not None:
                    mapper = _stopped_before(early)
                else:
                    assert life.booted_at is not None
                    record.update(state="running", last_alive=alive_now())
                    _tell(
                        on_cluster,
                        {
                            "phase": "ready",
                            "nodes": options.nodes,
                            "vcpus": options.nodes * resolved.vcpus,
                            "seconds": time.time() - life.booted_at,
                        },
                    )
                    # The job, at the coordinator Prove started.
                    mapper = _CloudMapper(
                        p,
                        import_path,
                        options,
                        resolved,
                        bundle,
                        passed,
                        deadline,
                        life.url,
                        record.log_path,
                        cancel,
                    )
                runner_options = ModalOptions(
                    batch_size=options.batch_size,
                    episode_timeout=options.episode_timeout,
                    infra_retries=options.infra_retries,
                    max_rollouts=options.max_rollouts,
                )

                def cost_check(plan: Plan) -> None:
                    if early is not None:
                        return  # nothing more is spent
                    _check_cap(
                        ledger,
                        estimate,
                        options,
                        exclude=plan.run_id,
                        agent=agent_part(plan, options, rehearsal),
                    )

                with _Heartbeat(record):
                    summary = run_with_mapper(
                        p,
                        mapper,
                        store,
                        options=runner_options,
                        on_progress=on_progress,
                        backend=_BACKEND,
                        placement=_placement(p, options, resolved, bundle, estimate, total, masked),
                        cost_check=cost_check,
                    )
                ended = "stopped" if summary.stopped_by == FIRST_BATCH_ERRORED else "complete"
            finally:
                # From here a press no longer interrupts: the stop below always runs.
                presses.stop_begins()
        except CloudSpendStop as exc:
            ended = "stopped"
            stop = exc
        except (KeyboardInterrupt, _ExternalCancel) as exc:
            ended = "cancelled"
            failure = exc
        except BaseException as exc:  # noqa: BLE001 - stopped below, then raised as it came
            failure = exc
            if cancel is not None and cancel.is_set():
                # The face's cancel reached the runner between two batches: the same ending.
                ended = "cancelled"
        # Always, whatever happened above.
        try:
            stopped_at = _stop_all(
                software, record, ledger, options, p.run_id, start, life, ended, on_cluster
            )
        except KeyboardInterrupt:
            # ``_LeftDuringStop``, or the Ctrl-C of a Python caller, whose handlers are its own.
            if summary is None or not summary.complete:
                raise
            # The run had finished before anyone asked it to stop: leaving the cluster's stop
            # early does not make it a stopped run. The nodes stop themselves.
            stopped_at = None
            _tell(
                on_cluster,
                {
                    "phase": "note",
                    "sentence": "left before the cluster's stop was confirmed; the nodes will "
                    f"stop themselves within {_bound_minutes(options.idle_minutes):g} min",
                },
            )
        finally:
            record.let_go(p.run_id)
    ran = life.launched if life.launched is not None else life.started
    if life.booted_at is not None and stopped_at is not None and ran:
        _tell(
            on_cluster,
            {
                "phase": "summary",
                "provider": options.provider,
                "region": options.region,
                "machine_type": options.machine_type,
                "nodes": ran,
                "started": _iso(life.booted_at),
                "stopped": _iso(stopped_at),
                "up_seconds": stopped_at - life.booted_at,
                "charge": _charge(options, stopped_at - start, asked=True),
            },
        )
    if life.launched == 0:
        # The cloud launched nothing for the sweep: no work started and no node billed, whatever
        # the software listed (1.8.4 lists nodes whose launch was refused as booting), so exit 1.
        life.any_node = False
        if isinstance(failure, CloudStartError):
            failure.started = False
    elif life.launched:
        # And what it launched was billed, whether or not the software listed it: exit 3.
        life.any_node = True
        if isinstance(failure, CloudStartError):
            failure.started = True
    if failure is not None:
        if life.any_node and isinstance(failure, ExecutorError):
            # Nodes were started: work started and money spent, whatever was stored.
            failure.spent = True  # type: ignore[attr-defined]
        raise failure
    if stop is not None:
        until = stopped_at or time.time()
        # What reached the stop holds both allowances, before a machine is asked for too.
        reached = _charge(options, until - start, asked=True)
        unasked = " before it asked for a machine, so nothing is charged"
        where = f"(ledger {options.ledger}){unasked if life.booted_at is None else ''}"
        raise CloudSpendStop(
            f"run {p.run_id!r} stopped at {_look.fmt_dollars(reached)} against the stop "
            f"{_look.fmt_dollars(options.stop_cost)} {where}; the stored "
            f"batches stay, and --resume {p.run_id} continues it once the stop is raised in the "
            f"sweep file. {stop}"
        ) from stop
    assert summary is not None
    return summary


@dataclass
class _Life:
    """What one sweep has started so far, for the stop that follows every ending."""

    recorded: bool = False
    opened: bool = False
    asked: bool = False
    url: str | None = None
    head_pid: int | None = None
    leave_nodes: bool = False
    booted_at: float | None = None
    any_node: bool = False
    #: The nodes the software reported started: the stopped line's count when the cloud cannot
    #: be read.
    started: int = 0
    #: The instances the cloud shows the sweep launched, read at the stop (None when not read).
    launched: int | None = None


def _stop_all(
    software: _Software,
    record: Record,
    ledger: _Ledger,
    options: CloudOptions,
    run_id: str,
    start: float,
    life: _Life,
    ended: str,
    on_cluster: Callable[[dict[str, Any]], None] | None,
) -> float | None:
    """Stop the nodes, confirm it, stop the coordinator, mark the record, close the ledger.
    Returns when the stop was confirmed (None when no coordinator ever answered); raises when
    it could not be confirmed, with the record left ``stopping`` for the next cloud sweep."""

    def close(how: str, end: float) -> None:
        if life.opened:
            charge = _charge(options, end - start, asked=life.booted_at is not None)
            ledger.close(run_id=run_id, end=end, charge=charge, ended=how)

    if life.url is None or life.head_pid is None:
        # No coordinator answered. One the launcher began before it failed or was interrupted
        # is still Prove's own: none was running for this account when the sweep began.
        left: Mapping[str, Any] = {}
        if life.asked:
            with contextlib.suppress(_SoftwareError):
                left = software.head("find", software.provider, software.account)
        pid = left.get("pid")
        gone = True
        if left.get("alive") and isinstance(pid, int):
            record.update(state="stopping", coordinator=_coordinator(str(left.get("url")), pid))
            gone = _stop_coordinator(software, record, pid, on_cluster)
        if life.recorded and gone:
            record.update(state="stopped", stopped_at=time.time())
        close(ended, time.time())
        return None
    record.update(state="stopping")
    if life.booted_at is not None:
        _tell(on_cluster, {"phase": "stopping"})
    began = time.time()
    confirmed, listed = True, 0
    if not life.leave_nodes:
        try:
            software.cli(life.url, "cluster", "stop", kill_on_interrupt=False, timeout=None)
            confirmed, listed = _poll_off(software, life.url)
        except _SoftwareError as exc:
            software.note(f"cluster stop: {exc.code}: {exc.message}")
            confirmed = False
            with contextlib.suppress(_SoftwareError):
                listed = _listed(
                    software.cli(life.url, "cluster", "status", kill_on_interrupt=False)
                )
    if not confirmed:
        close("error", time.time())
        seconds = _STOP_POLL_S if listed else time.time() - began
        raise _unconfirmed(options.region, listed, seconds, spent=True)
    gone = _stop_coordinator(software, record, life.head_pid, on_cluster)
    # The cloud's own view, once nothing of the software's can launch more.
    launched: int | None = None
    if life.booted_at is not None and not life.leave_nodes:
        launched, running = _settle(software, options.region, start, None, None, on_cluster)
        life.launched = launched
        if running:
            close("error", time.time())
            raise _unconfirmed(options.region, running, _CLOUD_WAIT_S, spent=True)
    stopped_at = time.time()
    if gone:
        record.update(state="stopped", stopped_at=stopped_at)
    close(ended, stopped_at)
    if life.booted_at is not None:
        started = launched if launched is not None else life.started
        _tell(
            on_cluster,
            {"phase": "stopped", "nodes": started, "seconds": stopped_at - life.booted_at},
        )
    return stopped_at


def mask(account: str) -> str:
    """The account as the plan, the manifest and the ledger show it: first and last four."""
    return f"{account[:4]}…{account[-4:]}" if len(account) > 8 else account
