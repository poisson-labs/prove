"""Compare two runs from Python: the same comparison, check and run names the command line
gives, as result objects.

Every function takes the store as a path, a string or a ``poisson_prove.store.Store``, and a run
in any form the command line takes: ``latest``, ``previous``, ``latest:TARGET``, ``#N``, a name
or an id. A refusal is ``Refusal``, whose text is the sentence the command line prints.

>>> from poisson_prove import compare
>>> result = compare.diff("prove-runs")          # previous against latest
>>> result.verdict, result.method                # doctest: +SKIP
('trade', 'mcnemar_bh')
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from poisson_prove import core, stats
from poisson_prove.core import CheckResult, Comparison, Refusal, RunInfo
from poisson_prove.store import Store

__all__ = ["CheckResult", "Comparison", "Refusal", "RunInfo", "check", "diff", "resolve", "runs"]


def _opened(store: str | Path | Store, verb: str) -> Store:
    """The store as the command line opens it for ``verb``: a missing or empty one is refused
    with the same sentence."""
    if isinstance(store, Store):
        return store
    opened: Store = core.open_store(store, verb=verb)
    return opened


def _level(q: float | None) -> float:
    """The level a comparison is read at: ``q``, or ``stats.DEFAULT_Q`` as it is now."""
    return stats.DEFAULT_Q if q is None else q


def diff(
    store: str | Path | Store,
    a: str | None = None,
    b: str | None = None,
    *,
    events: Sequence[str] | None = None,
    method: str | None = None,
    q: float | None = None,
) -> Comparison:
    """Compare run ``a`` with run ``b`` (``previous`` with ``latest`` when neither is given) over
    ``events`` (inferred when not given) by ``method`` (``fisher_bh``, ``mcnemar_bh`` or
    ``logrank_bh``; by default the paired test when the runs share their seeds, else Fisher's)
    at the false discovery rate ``q`` (``stats.DEFAULT_Q`` when not given). Its ``to_json()`` is
    the document ``poisson-prove diff --json`` prints, under the comparison's own schema: the
    ``verdict`` and ``sentence``, the ``method`` and whether it was the default, every condition's
    row, the limits, the intervals, the fragility and the caveats."""
    result: Comparison = core.compare(
        _opened(store, "diff"), a, b, events=events, method=method, q=_level(q)
    )
    return result


def check(
    store: str | Path | Store,
    a: str | None = None,
    b: str | None = None,
    *,
    events: Sequence[str],
    fail_on: str = "worse",
    method: str | None = None,
    q: float | None = None,
) -> CheckResult:
    """A gate over two runs: ``passed`` unless a condition counted as a change of the kind
    ``fail_on`` names (``worse``, ``any``, ``higher`` or ``lower``) in one of ``events``, or a
    condition is lost: its episodes all errored in one of the runs or in both, or only the
    first run has it. One the second run adds is lost only when no episode of it has an outcome
    or the first run is partial. Under the paired test it also fails on a condition with no
    replicate that has an outcome in both runs. Where a run declares a failure and a success, it
    fails too on a condition in which no episode of that run ended in either, also one only the
    second run has. ``failed_for`` says which. ``q`` is the level, ``stats.DEFAULT_Q`` when not
    given. Its ``to_json()`` is the document
    ``poisson-prove check --json`` prints, under the check's own schema;
    ``passed`` says how it went."""
    result: CheckResult = core.check(
        _opened(store, "check"), a, b, events=events, fail_on=fail_on, method=method, q=_level(q)
    )
    return result


def runs(store: str | Path | Store) -> list[RunInfo]:
    """Every run in the store, newest first, each a ``RunInfo`` with its id and name; the list's
    ``to_json()`` is what ``poisson-prove runs --json`` prints."""
    listed: list[RunInfo] = core.runs(_opened(store, "runs"))
    return listed


def resolve(store: str | Path | Store, name: str) -> str:
    """The id of the one run ``name`` reaches, in any form the command line takes; a word that
    reaches no run, or more than one, is refused with ``Refusal``."""
    return str(core.resolve(_opened(store, "runs"), name))
