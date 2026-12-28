"""Produce the list of configs a sweep will run, typed per axis, as a SweepSpec.

The primitive is a list of dicts. ``grid``, ``sobol`` and ``scenarios`` are three ways to
make one, and ``+`` is how you combine them. This module knows nothing about seeds, execution, or
results. Its one hard promise is determinism: the same inputs yield the same list in the
same order, every time, on every machine.

Two layers, both correct: ``grid`` keeps ``5`` as ``int`` so the user's rollout sees what
they wrote; ``config_hash`` treats ``5`` and ``5.0`` as one cell so the store does not
split them. ``SweepSpec.build`` deduplicates on the hash and keeps the first representation.
"""

from __future__ import annotations

import dataclasses
import difflib
import math
import re
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from decimal import Decimal
from itertools import product
from pathlib import Path
from typing import Any, Literal

from poisson_prove import _look
from poisson_prove._names import note_unfit
from poisson_prove.capture import CaptureSpec
from poisson_prove.chaos import ChaosSpec
from poisson_prove.store import InvalidConfig, config_hash
from poisson_prove.trace import Declaration

AxisType = Literal["continuous", "categorical"]

_AXIS_TYPES: tuple[str, ...] = ("continuous", "categorical")
_TOOL_RELIABILITY_RATES: tuple[float, ...] = (0.0, 0.05, 0.10, 0.20, 0.30)
_CAPTURE_FIELDS: tuple[str, ...] = ("instrument", "content", "max_observation_bytes", "max_spans")
_CHAOS_FIELDS: tuple[str, ...] = ("fault", "rate", "steps")
_DECLARE_FIELDS: tuple[str, ...] = ("steps", "outcomes", "gates", "failures", "successes")
_COST_FIELDS: tuple[str, ...] = ("usd_per_rollout", "basis")
#: Every top-level key and table a sweep spec has; ``[[scenarios]]`` entries are configs and
#: hold any key, and ``[modal]``'s subtables are image sections under any name.
_TOP_FIELDS: tuple[str, ...] = (
    "target",
    "target_id",
    "t_unit",
    "replicates",
    "retain_traces_for",
    "axes",
    "scenarios",
    "capture",
    "chaos",
    "declare",
    "cost",
    "modal",
    "cloud",
)
_AXIS_FIELDS: tuple[str, ...] = ("type", "values")
_PART = r'(?:"[^"]*"|\'[^\']*\'|[A-Za-z0-9_-]+)'
_HEADER = re.compile(rf"^\[\[?\s*({_PART}(?:\s*\.\s*{_PART})*)\s*\]\]?\s*(?:#.*)?$")
_KEY = re.compile(rf"^({_PART}(?:\s*\.\s*{_PART})*)\s*=(.*)$")
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'')


class SamplerError(Exception):
    """A sampler input cannot be turned into a config list or a SweepSpec."""


# ---------- normalization ----------


def _normalize(value: Any, path: str) -> Any:
    """Copy nested containers into plain dicts/lists/tuples; reject non-finite numbers."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise SamplerError(f"non-finite number at config{path}: {value!r}")
        return value
    if isinstance(value, Mapping):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            out[k] = _normalize(v, f"{path}.{k}")
        return out
    if isinstance(value, tuple):
        return tuple(_normalize(v, f"{path}[{i}]") for i, v in enumerate(value))
    if isinstance(value, list):
        return [_normalize(v, f"{path}[{i}]") for i, v in enumerate(value)]
    return value


def _jsonable(value: Any) -> Any:
    """Tuples become lists so ``to_dict()`` output survives ``json.dumps``."""
    if isinstance(value, Mapping):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _hash(config: Mapping[str, Any]) -> str:
    try:
        return config_hash(config)
    except InvalidConfig as exc:
        raise SamplerError(str(exc)) from exc


# ---------- samplers ----------


def grid(axes: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    """Cartesian product. Axis order = declaration order; the last axis varies fastest."""
    if not isinstance(axes, Mapping) or len(axes) == 0:
        raise SamplerError("grid needs at least one axis")
    keys = list(axes)
    columns: list[list[Any]] = []
    for key in keys:
        values = axes[key]
        if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
            raise SamplerError(f"axis {key!r} must be a sequence of values")
        if len(values) == 0:
            raise SamplerError(f"axis {key!r} has no values")
        columns.append([_normalize(v, f".{key}") for v in values])
    return [dict(zip(keys, combo, strict=True)) for combo in product(*columns)]


def sobol(bounds: Mapping[str, tuple[float, float]], n: int, *, seed: int) -> list[dict[str, Any]]:
    """n scrambled Sobol points scaled into bounds. n must be a power of 2."""
    from scipy.stats import qmc

    if isinstance(n, bool) or not isinstance(n, int) or n < 1 or (n & (n - 1)) != 0:
        raise SamplerError(f"sobol needs n to be a power of 2 (1, 2, 4, 8, ...), got {n!r}")
    if len(bounds) == 0:
        raise SamplerError("sobol needs at least one bounded axis")
    keys = list(bounds)
    lows: list[float] = []
    highs: list[float] = []
    for key in keys:
        try:
            lo, hi = (float(x) for x in bounds[key])
        except (TypeError, ValueError) as exc:
            raise SamplerError(f"bounds for {key!r} must be a (low, high) pair") from exc
        if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
            raise SamplerError(f"bounds for {key!r} must be finite with low <= high")
        lows.append(lo)
        highs.append(hi)
    sampler = qmc.Sobol(d=len(keys), scramble=True, seed=seed)
    unit = sampler.random(n)
    scaled = qmc.scale(unit, lows, highs)
    return [
        {key: min(max(float(row[j]), lows[j]), highs[j]) for j, key in enumerate(keys)}
        for row in scaled
    ]


def scenarios(configs: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Validate and normalize a hand-written list. Rejects non-mappings and non-finite numbers."""
    out: list[dict[str, Any]] = []
    for i, cfg in enumerate(configs):
        if not isinstance(cfg, Mapping):
            raise SamplerError(f"scenario {i} is not a mapping: {type(cfg).__name__}")
        normalized = _normalize(cfg, "")
        out.append(dict(normalized))
    return out


def infer_axis_types(configs: Sequence[Mapping[str, Any]]) -> dict[str, AxisType]:
    """Top-level keys only. All values numeric (not bool) -> continuous; otherwise categorical."""
    keys: dict[str, None] = {}
    for cfg in configs:
        for key in cfg:
            keys.setdefault(key, None)
    out: dict[str, AxisType] = {}
    for key in keys:
        if not all(key in cfg for cfg in configs):
            out[key] = "categorical"
            continue
        numeric = all(
            isinstance(cfg[key], (int, float)) and not isinstance(cfg[key], bool) for cfg in configs
        )
        out[key] = "continuous" if numeric else "categorical"
    return out


# ---------- SweepSpec ----------


def _checked_positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SamplerError(f"[capture].{name} must be an int >= 1, got {value!r}")
    return value


def _optional_positive_int(table: Mapping[str, Any], name: str) -> int | None:
    """``max_spans``'s parse: absent is ``None``, present is an int >= 1."""
    return None if name not in table else _checked_positive_int(table[name], name)


#: The refusal a person meets who has never heard of the field. It names
#: what the number is, two anchors an order of magnitude apart, the second spelling, the way to
#: measure it from this target, and the one line that reproduces what a file without it stored.
#: It names no corpus and no percentile, and recommends no single number: an error that hands
#: out one value to everyone who meets it has restored by another route the default this field
#: refuses to have.
_CAP_REQUIRED = (
    "[capture].max_observation_bytes is required and has no default.\n"
    "It is the largest single observation value (one prompt, one tool result) this target "
    "stores whole, in bytes; anything larger is stored as its head, its tail and its original "
    'length. Set it to "none" to store every value whole. To size it from this target, run a '
    'short sweep with "max_observation_bytes = 64" and read `poisson-prove inspect`, which '
    "records every value's true length though not the values; an LLM agent whose prompt carries "
    "a system prompt and tool schemas needs tens of thousands of bytes, and a target whose "
    'observations are scalars is served by "max_observation_bytes = 1024". Releases before '
    '0.1.0 stored "max_observation_bytes = 8192" for a spec without this line. See '
    f"{_look.DOCS}/what-capture-stores/"
)

#: The spelling of *store whole*, and exactly this one: a string that says what it means, where a
#: large number is the thing being prevented, ``0`` reads at least as naturally as *cut
#: everything*, ``false`` reads as *no capture*, and TOML's ``inf`` is the one value a JSON
#: manifest cannot carry.
_NO_CAP = "none"


def _capture_cap(table: Mapping[str, Any]) -> int | None:
    """``[capture].max_observation_bytes``: required, an int >= 1, or ``"none"`` for *whole*.

    The refusal is here rather than at the cut sites because here the run does not exist yet:
    a person who has to be told is told before anything is written, and a person who declared
    a number gets it honoured end to end.
    """
    if "max_observation_bytes" not in table:
        raise SamplerError(_CAP_REQUIRED)
    value = table["max_observation_bytes"]
    if isinstance(value, str) and value == _NO_CAP:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SamplerError(
            "[capture].max_observation_bytes must be an int >= 1 or the string "
            f'"{_NO_CAP}", got {value!r}'
        )
    return value


def _capture_table(table: Any) -> CaptureSpec | None:
    """The optional ``[capture]`` table of a sweep file, as a ``CaptureSpec``.

    An empty ``instrument`` list is a request, not a no-op: a target that emits spans through
    the OpenTelemetry API itself needs no instrumentor.
    """
    if table is None:
        return None
    if not isinstance(table, Mapping):
        raise SamplerError("[capture] must be a table")
    unknown = sorted(set(table) - set(_CAPTURE_FIELDS))
    if unknown:
        raise SamplerError(
            f"[capture] has unknown field(s): {', '.join(unknown)}; "
            f"the fields are {', '.join(_CAPTURE_FIELDS)}"
        )
    instrument = table.get("instrument", [])
    if not isinstance(instrument, list) or not all(isinstance(n, str) for n in instrument):
        raise SamplerError("[capture].instrument must be a list of instrumentor names")
    content = table.get("content", False)
    if not isinstance(content, bool):
        raise SamplerError(f"[capture].content must be true or false, got {content!r}")
    return CaptureSpec(
        instrument=tuple(instrument),
        content=content,
        max_observation_bytes=_capture_cap(table),
        max_spans=_optional_positive_int(table, "max_spans"),
    )


def _chaos_table(table: Any) -> ChaosSpec | None:
    """The optional ``[chaos]`` table of a sweep file, as a ``ChaosSpec``.

    Validated by field name the way ``[capture]`` is, and -- like ``[capture]`` -- it rides
    the spec without entering ``to_dict()``: an injection request is not what makes two
    sweeps the same sweep, and keeping it out of the sweep's identity is what lets the
    faulted arm and the ``none`` arm derive the same seeds and pair under ``diff``.

    The fault *name* is not checked here. ``chaos.install`` owns the vocabulary and refuses
    an unknown name before the run exists; a second gate in the sampler would be a second
    copy of the catalogue's membership rule.
    """
    if table is None:
        return None
    if not isinstance(table, Mapping):
        raise SamplerError("[chaos] must be a table")
    unknown = sorted(set(table) - set(_CHAOS_FIELDS))
    if unknown:
        raise SamplerError(
            f"[chaos] has unknown field(s): {', '.join(unknown)}; "
            f"the fields are {', '.join(_CHAOS_FIELDS)}"
        )
    fault = table.get("fault", "none")
    if not isinstance(fault, str) or not fault:
        raise SamplerError(f"[chaos].fault must be a non-empty fault name, got {fault!r}")
    rate = table.get("rate", 1.0)
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0.0 <= rate <= 1.0:
        raise SamplerError(f"[chaos].rate must be a number in [0, 1], got {rate!r}")
    steps = table.get("steps", [])
    if not isinstance(steps, list) or not all(isinstance(name, str) for name in steps):
        raise SamplerError(f"[chaos].steps must be a list of step names, got {steps!r}")
    return ChaosSpec(fault=fault, rate=float(rate), steps=tuple(steps))


def _declare_table(table: Any) -> Declaration | None:
    """The optional ``[declare]`` table of a sweep file, as a ``Declaration``.

    Validated by field name the way ``[capture]`` is. The three lists are validated by
    ``Declaration`` itself -- non-empty names, no duplicates, gates among the steps, not all
    three empty, sorted at construction -- so a declaration read back from a manifest is held to
    exactly the rules that refused the sweep file. A duplicate is refused, never collapsed: a
    repeated name in a hand-written list is a typo, and collapsing it would be inferring what
    was meant from what was written.

    Like ``[capture]`` and ``[chaos]`` the table rides the spec and stays out of ``to_dict()``:
    what a run expects of itself is not what makes two sweeps the same sweep, and keeping it out
    of the sweep's identity is what lets a declaring arm and a non-declaring one derive the same
    seeds and pair under ``diff``. ``failures`` and ``successes`` name the outcomes' kinds; the
    manifest records them beside the three lists. A misspelled ``[declair]`` or field is refused
    before this runs, by the spec's strict check.
    """
    if table is None:
        return None
    if not isinstance(table, Mapping):
        raise SamplerError("[declare] must be a table")
    unknown = sorted(set(table) - set(_DECLARE_FIELDS))
    if unknown:
        raise SamplerError(
            f"[declare] has unknown field(s): {', '.join(unknown)}; "
            f"the fields are {', '.join(_DECLARE_FIELDS)}"
        )
    try:
        return Declaration(
            steps=table.get("steps", ()),
            outcomes=table.get("outcomes", ()),
            gates=table.get("gates", ()),
            failures=table.get("failures", ()),
            successes=table.get("successes", ()),
        )
    except ValueError as exc:
        raise SamplerError(f"[declare] {exc}") from exc


@dataclass(frozen=True)
class CostSpec:
    """The ``[cost]`` table of a sweep file: what one rollout costs at the agent's own providers,
    in dollars, as the person declares it. Prove multiplies it by the rollouts a sweep will run
    and says whose figure it is; it measures nothing and holds no price of its own."""

    usd_per_rollout: float
    #: The figure as the spec writes it, digit for digit, which is how every line prints it.
    written: str
    #: One line saying where the figure came from, or None.
    basis: str | None = None


_PLAIN_DECIMAL = re.compile(r"\d+(?:\.\d+)?")


def _as_written(value: float, text: str, line: int) -> str:
    """The figure as the file writes it when that is plain decimals; else the same number spelled
    out in plain decimals (an exponent, an underscore or an inline table is not printed back)."""
    rows = text.splitlines()
    if 1 <= line <= len(rows):
        found = re.match(r"\s*usd_per_rollout\s*=\s*([^\s#]+)\s*(?:#.*)?$", rows[line - 1])
        if found and _PLAIN_DECIMAL.fullmatch(found.group(1)):
            return found.group(1)
    return format(Decimal(repr(value)), "f")


def _cost_table(table: Any, file: Path, text: str) -> CostSpec | None:
    """The optional ``[cost]`` table of a sweep file, read strictly: ``usd_per_rollout``, a finite
    number at or above 0 and not a boolean, and an optional ``basis``, one line by ``--note``'s
    rule. Anything else is refused naming the key. No table means nothing is declared.

    Like ``[declare]`` the table rides the spec and stays out of ``to_dict()``: what a rollout
    costs is not what makes two sweeps the same sweep, so a spec that gains the table still
    pairs with the runs made before it, and no manifest records the figure."""
    if table is None:
        return None
    lines = _key_lines(text)

    def refused(key: str, why: str) -> SamplerError:
        line = _line_of(lines, ("cost", key))
        return SamplerError(f"{file}, line {line}: [cost] {key} {why}")

    if not isinstance(table, Mapping):
        raise SamplerError(
            f"{file}, line {_line_of(lines, ('cost',))}: cost must be a table, [cost]"
        )
    if "usd_per_rollout" not in table:
        raise refused("usd_per_rollout", "is missing: it is what one rollout costs, in dollars")
    usd = table["usd_per_rollout"]
    if isinstance(usd, bool) or not isinstance(usd, (int, float)):
        raise refused("usd_per_rollout", "must be a number of dollars, 0 or more")
    if not math.isfinite(usd) or usd < 0:
        raise refused("usd_per_rollout", f"must be a number of dollars, 0 or more, got {usd}")
    basis = table.get("basis")
    if basis is not None:
        if not isinstance(basis, str):
            raise refused("basis", "must be one line of text saying where the figure came from")
        why = note_unfit(basis.strip())
        if why is not None:
            raise refused("basis", f"cannot be printed back: {why.replace('a note', 'a basis')}")
        basis = basis.strip()
    written = _as_written(float(usd), text, _line_of(lines, ("cost", "usd_per_rollout")))
    return CostSpec(usd_per_rollout=float(usd), written=written, basis=basis)


def _dotted(path: str) -> tuple[str, ...]:
    return tuple(m.group(0).strip("\"'") for m in re.finditer(_PART, path))


def _key_lines(text: str) -> dict[tuple[str, ...], int]:
    """The line each table header and each key of a TOML text first sits on, by its dotted path.

    A plain line reader, enough for the files people write: a header ``[a.b]`` or ``[[a]]``, and
    ``key = ...`` or a dotted ``key.sub = ...`` under it, every prefix of the path recorded. The
    lines of a value that spans several (an array, an inline table) are not read as headers or
    keys. A key it cannot place (inside an inline table) is given the line of the nearest path
    it did.
    """
    where: dict[tuple[str, ...], int] = {}
    table: tuple[str, ...] = ()
    depth = 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if depth > 0:
            bare = _STRING.sub("", line.split("#", 1)[0])
            depth = max(depth + _opened(bare), 0)
            continue
        header = _HEADER.match(line)
        if header:
            table = _dotted(header.group(1))
            for end in range(1, len(table) + 1):
                where.setdefault(table[:end], number)
            continue
        key = _KEY.match(line)
        if key:
            path = (*table, *_dotted(key.group(1)))
            for end in range(len(table) + 1, len(path) + 1):
                where.setdefault(path[:end], number)
            bare = _STRING.sub("", key.group(2).split("#", 1)[0])
            depth = max(_opened(bare), 0)
    return where


def _opened(text: str) -> int:
    """Brackets and braces a value's line opens and leaves open (strings taken out first)."""
    return text.count("[") + text.count("{") - text.count("]") - text.count("}")


def _line_of(lines: Mapping[tuple[str, ...], int], path: tuple[str, ...]) -> int:
    """The line of ``path``, else of its longest prefix the reader placed, else the first."""
    for end in range(len(path), 0, -1):
        if path[:end] in lines:
            return lines[path[:end]]
    return 1


def _strict(file: Path, text: str, data: Mapping[str, Any]) -> None:
    """Every key and table of a sweep spec is one the spec has, whatever the backend, or the file
    is refused naming the file, the line and the nearest known key of the same table.

    Checked when the spec is read, before the target is resolved or any table's values are
    read. The ``[modal]`` and ``[cloud]`` fields are their option classes' own, imported here so
    the two lists cannot drift.
    """
    from poisson_prove.executor_cloud import CloudOptions
    from poisson_prove.executor_modal import ImageSpec, ModalOptions

    lines = _key_lines(text)

    def check(path: tuple[str, ...], keys: Iterable[str], known: Sequence[str], where: str) -> None:
        for key in keys:
            if key in known:
                continue
            nearest = difflib.get_close_matches(key, known, n=1, cutoff=0.0) or [known[0]]
            line = _line_of(lines, (*path, key))
            what = f"[{key}]" if not path and isinstance(data.get(key), Mapping) else f'"{key}"'
            raise SamplerError(
                f"{file}, line {line}: {what} is not {where}; the nearest known key is "
                f'"{nearest[0]}"'
            )

    def names(cls: Any) -> list[str]:
        return [f.name for f in dataclasses.fields(cls)]

    if isinstance(data.get("burla"), Mapping):
        moved = SamplerError(
            f"{file}, line {_line_of(lines, ('burla',))}: [burla] is now [cloud]; rename the "
            "table, delete head_url, and add provider and region (Prove now starts the cluster on "
            "your cloud account and stops it after)"
        )
        spec = [] if file == Path("prove.toml") else _look.spec_option(str(file))
        moved.nexts = [  # type: ignore[attr-defined]
            _look.command("poisson-prove", "where", "cloud", *spec)
        ]
        raise moved
    cloud = data.get("cloud")
    if isinstance(cloud, Mapping) and "head_url" in cloud:
        raise SamplerError(
            f"{file}, line {_line_of(lines, ('cloud', 'head_url'))}: head_url is gone from "
            "[cloud], since Prove now starts the cluster itself; delete the line"
        )
    check((), data, _TOP_FIELDS, "a key or table a sweep spec has")
    axes = data.get("axes")
    if isinstance(axes, Mapping):
        for axis, table in axes.items():
            if isinstance(table, Mapping):
                check(("axes", axis), table, _AXIS_FIELDS, f"a key of [axes.{axis}]")
    for name, known in (
        ("capture", _CAPTURE_FIELDS),
        ("chaos", _CHAOS_FIELDS),
        ("declare", _DECLARE_FIELDS),
        ("cost", _COST_FIELDS),
        ("cloud", tuple(names(CloudOptions))),
    ):
        table = data.get(name)
        if isinstance(table, Mapping):
            check((name,), table, known, f"a key of [{name}]")
    modal = data.get("modal")
    if isinstance(modal, Mapping):
        scalars = [key for key, value in modal.items() if not isinstance(value, Mapping)]
        check(("modal",), scalars, names(ModalOptions), "a key of [modal]")
        for section, table in modal.items():
            if isinstance(table, Mapping):
                check(("modal", section), table, names(ImageSpec), f"a key of [modal.{section}]")


@dataclass(frozen=True)
class SweepSpec:
    configs: tuple[dict[str, Any], ...]
    axis_types: Mapping[str, AxisType]
    replicates: int
    target_id: str
    t_unit: str
    retain_traces_for: tuple[str, ...] | None = None
    duplicates_dropped: int = 0
    #: The spec's ``target`` key, the import path ``sweep`` runs when no ``--target`` is given.
    #: Like ``capture`` it rides the spec and stays out of ``to_dict()``: the manifest records
    #: the target a run used as ``environment.import_path``.
    target: str | None = None
    #: The ``[capture]`` table, when the sweep file has one. It rides the spec but is
    #: deliberately absent from ``to_dict()``: that dict is the sweep's identity in
    #: ``manifest.environment["sweep"]``, and asking for a trace is not part of what makes two
    #: sweeps the same sweep. The manifest records the request at ``environment["capture"]``.
    capture: CaptureSpec | None = None
    #: The ``[chaos]`` table, when the sweep file has one. It rides the spec and is absent
    #: from ``to_dict()`` for the same reason ``capture`` is, and for one more: an injected
    #: fault must never touch ``config_hash``, because that is what
    #: ``derive_seed`` reads and what makes two arms the same episode at the same seed.
    chaos: ChaosSpec | None = None
    #: The ``[declare]`` table, when the sweep file has one: the steps, outcomes and gates the
    #: run expects. It rides the spec and is absent from ``to_dict()`` for ``chaos``'s
    #: reason: a declaration must not touch ``config_hash``, so a declaring arm and a
    #: non-declaring arm derive the same seeds and pair under ``diff`` -- the comparison a
    #: declaration is most wanted for. The manifest records it as ``declared``.
    declare: Declaration | None = None
    #: The ``[cost]`` table, when the sweep file has one: what the person declares a rollout
    #: costs. It rides the spec and is absent from ``to_dict()``, for ``declare``'s reason, and
    #: no manifest records it: the figure is the person's, not something a run measured.
    cost: CostSpec | None = None
    #: The name of the file the spec was read from, without its folder, so a line that says what
    #: the file declares can name it; None for a spec built in code.
    source: str | None = dataclass_field(default=None, compare=False)

    @classmethod
    def build(
        cls,
        configs: Sequence[Mapping[str, Any]],
        *,
        replicates: int,
        target_id: str,
        t_unit: str,
        axis_types: Mapping[str, AxisType] | None = None,
        retain_traces_for: Sequence[str] | None = None,
        capture: CaptureSpec | None = None,
        chaos: ChaosSpec | None = None,
        declare: Declaration | None = None,
    ) -> SweepSpec:
        if isinstance(replicates, bool) or not isinstance(replicates, int) or replicates < 1:
            raise SamplerError(f"replicates must be an int >= 1, got {replicates!r}")
        if not isinstance(target_id, str) or not target_id:
            raise SamplerError("target_id must be a non-empty str")
        if not isinstance(t_unit, str) or not t_unit:
            raise SamplerError("t_unit must be a non-empty str")
        normalized = scenarios(configs)
        if not normalized:
            raise SamplerError("configs must not be empty")

        survivors: dict[str, dict[str, Any]] = {}
        for cfg in normalized:
            survivors.setdefault(_hash(cfg), cfg)
        kept = tuple(survivors.values())
        dropped = len(normalized) - len(kept)

        inferred = infer_axis_types(kept)
        if axis_types is not None:
            present = {key for cfg in kept for key in cfg}
            for key, kind in axis_types.items():
                if key not in present:
                    raise SamplerError(f"axis_types names {key!r}, which no config carries")
                if kind not in _AXIS_TYPES:
                    raise SamplerError(f"axis_types[{key!r}] must be one of {_AXIS_TYPES}")
                inferred[key] = kind

        retain: tuple[str, ...] | None = None
        if retain_traces_for is not None:
            if isinstance(retain_traces_for, str):
                raise SamplerError("retain_traces_for must be a sequence of outcome names")
            retain = tuple(str(o) for o in retain_traces_for)

        return cls(
            configs=kept,
            axis_types=inferred,
            replicates=replicates,
            target_id=target_id,
            t_unit=t_unit,
            retain_traces_for=retain,
            duplicates_dropped=dropped,
            capture=capture,
            chaos=chaos,
            declare=declare,
        )

    @staticmethod
    def unreadable(file: Path | str, exc: Exception) -> str:
        """Why a sweep file could not be read, in the words every command gives: ``exc`` is what
        reading it as UTF-8, or parsing it as TOML, raised."""
        if isinstance(exc, UnicodeDecodeError):
            return f"cannot read sweep file {file}: it is not UTF-8 text"
        if isinstance(exc, tomllib.TOMLDecodeError):
            return f"invalid TOML in {file}: {exc}"
        return f"cannot read sweep file {file}: {exc}"

    @classmethod
    def load(cls, path: Path | str) -> SweepSpec:
        """Load a TOML sweep file.

        Top-level fields, ``[axes.*]`` tables in file order, optional ``[[scenarios]]``.
        """
        file = Path(path)
        try:
            text = file.read_text(encoding="utf-8")
            data = tomllib.loads(text)
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise SamplerError(cls.unreadable(file, exc)) from exc

        if "name" in data:
            raise SamplerError(
                f"sweep file {file}: name is not a key a sweep spec has; a run is named on the "
                "command line with sweep --name"
            )
        _strict(file, text, data)
        target = data.get("target")
        if target is not None and (not isinstance(target, str) or not target.strip()):
            raise SamplerError(
                f"sweep file {file}: target must be an import path, pkg.module:rollout"
            )
        for field in ("target_id", "t_unit", "replicates"):
            if field not in data:
                raise SamplerError(f"sweep file {file.name} is missing required field {field!r}")

        axes = data.get("axes")
        if not isinstance(axes, Mapping) or len(axes) == 0:
            raise SamplerError(f"sweep file {file.name} has no [axes.*] tables")
        values_by_axis: dict[str, list[Any]] = {}
        axis_types: dict[str, AxisType] = {}
        for name, table in axes.items():
            if not isinstance(table, Mapping):
                raise SamplerError(f"axis {name!r} must be a table with 'type' and 'values'")
            if "type" not in table:
                raise SamplerError(f"axis {name!r} is missing required field 'type'")
            kind = table["type"]
            if kind not in _AXIS_TYPES:
                raise SamplerError(
                    f"axis {name!r} has type {kind!r}; expected one of {_AXIS_TYPES}"
                )
            if "values" not in table:
                raise SamplerError(f"axis {name!r} is missing required field 'values'")
            values = table["values"]
            if not isinstance(values, list) or len(values) == 0:
                raise SamplerError(f"axis {name!r} needs a non-empty 'values' list")
            values_by_axis[name] = values
            axis_types[name] = "continuous" if kind == "continuous" else "categorical"

        configs = grid(values_by_axis)
        extra = data.get("scenarios", [])
        if not isinstance(extra, list):
            raise SamplerError("scenarios must be an array of tables")
        configs += scenarios(extra)

        retain = data.get("retain_traces_for")
        if retain is not None and (
            not isinstance(retain, list) or not all(isinstance(o, str) for o in retain)
        ):
            raise SamplerError("retain_traces_for must be a list of outcome names")

        built = cls.build(
            configs,
            replicates=data["replicates"],
            target_id=data["target_id"],
            t_unit=data["t_unit"],
            axis_types=axis_types,
            retain_traces_for=retain,
            capture=_capture_table(data.get("capture")),
            chaos=_chaos_table(data.get("chaos")),
            declare=_declare_table(data.get("declare")),
        )
        return dataclasses.replace(
            built,
            target=None if target is None else target.strip(),
            cost=_cost_table(data.get("cost"), file, text),
            source=file.name,
        )

    def cells(self) -> list[str]:
        return [_hash(cfg) for cfg in self.configs]

    def total_rollouts(self) -> int:
        return len(self.configs) * self.replicates

    def to_dict(self) -> dict[str, Any]:
        return {
            "configs": [_jsonable(cfg) for cfg in self.configs],
            "axis_types": dict(self.axis_types),
            "replicates": self.replicates,
            "target_id": self.target_id,
            "t_unit": self.t_unit,
            "retain_traces_for": (
                None if self.retain_traces_for is None else list(self.retain_traces_for)
            ),
            "duplicates_dropped": self.duplicates_dropped,
        }


# ---------- presets ----------


def preset(
    name: Literal["tool-reliability"], *, tasks: Sequence[Any], **overrides: Any
) -> list[dict[str, Any]]:
    """tool-reliability: tasks (categorical) x tool_fail_rate (continuous)."""
    if name != "tool-reliability":
        raise SamplerError(f"unknown preset {name!r}; available: 'tool-reliability'")
    if isinstance(tasks, str) or len(tasks) == 0:
        raise SamplerError("tool-reliability needs a non-empty sequence of tasks")
    rates = overrides.pop("tool_fail_rate", _TOOL_RELIABILITY_RATES)
    if overrides:
        raise SamplerError(f"unknown overrides for tool-reliability: {sorted(overrides)}")
    if isinstance(rates, str) or len(rates) == 0:
        raise SamplerError("tool_fail_rate override must be a non-empty sequence")
    return grid({"task_id": list(tasks), "tool_fail_rate": list(rates)})
