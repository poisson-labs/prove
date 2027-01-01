"""Whether a function can be called as a rollout is.

A rollout is called with its condition and its seed by position, so what its parameters are
named does not matter to the call. The dry run, the sweep and a cloud worker's view of the target
each read the parameters where they import it, and ask here."""

from __future__ import annotations

import inspect
from collections.abc import Sequence
from typing import Any, NamedTuple

_BY_POSITION = ("POSITIONAL_ONLY", "POSITIONAL_OR_KEYWORD")


class Param(NamedTuple):
    """A parameter as ``inspect`` gives it."""

    name: str
    kind: str
    has_default: bool


def of(fn: Any, *, follow_wrapped: bool = True) -> list[Param] | None:
    """The parameters of ``fn``, or None when Python cannot say."""
    try:
        found = inspect.signature(fn, follow_wrapped=follow_wrapped).parameters.values()
    except (TypeError, ValueError):
        return None
    return [Param(p.name, p.kind.name, p.default is not p.empty) for p in found]


def seen(wrapped: Sequence[Param] | None, called: Sequence[Param] | None) -> list[Param] | None:
    """The parameters to go by, of the two a decorated function has: those of the function that is
    called (``called``), when a rollout's call does not fit it or it names the two values itself. A
    decorator may hand them on in another order, so what it names them is their order, whatever the
    function it wraps calls them. One that takes them as ``*args`` names neither, and is gone by the
    parameters of the function it wraps (``wrapped``), which are the ones its author wrote. A
    decorator may fill in what the call does not give, and may take less than what it wraps."""
    if called is not None and not (takes_two(called) and _names_fewer_than_two(called)):
        return list(called)
    if wrapped is None or called is None or takes_two(wrapped):
        return None if wrapped is None else list(wrapped)
    return list(called)


def _names_fewer_than_two(params: Sequence[Param]) -> bool:
    return sum(p.kind in _BY_POSITION for p in params) < 2


def takes_two(params: Sequence[Param]) -> bool:
    """Whether two values given by position are a whole call."""
    positional = [p for p in params if p.kind in _BY_POSITION]
    if len(positional) < 2 and not any(p.kind == "VAR_POSITIONAL" for p in params):
        return False
    rest = [*positional[2:], *(p for p in params if p.kind == "KEYWORD_ONLY")]
    return all(p.has_default for p in rest)


def takes_cfg_and_seed(params: Sequence[Param]) -> bool:
    """Whether a rollout can be called on these: two values by position are a whole call, and the
    first is not named ``seed``, which would hold the condition."""
    first = next((p.name for p in params if p.kind in _BY_POSITION), None)
    return takes_two(params) and first != "seed"


def named_so(params: Sequence[Param]) -> bool:
    """Whether the first two are named ``cfg`` and ``seed``, as the docs write them."""
    return [p.name for p in params if p.kind in _BY_POSITION][:2] == ["cfg", "seed"]


def shown(params: Sequence[Param]) -> str:
    """The parameters as a ``def`` lists them, without defaults and annotations."""
    words: list[str] = []
    for i, p in enumerate(params):
        if p.kind == "KEYWORD_ONLY" and not any(
            q.kind in ("VAR_POSITIONAL", "KEYWORD_ONLY") for q in params[:i]
        ):
            words.append("*")
        words.append({"VAR_POSITIONAL": "*", "VAR_KEYWORD": "**"}.get(p.kind, "") + p.name)
    return "(" + ", ".join(words) + ")"
