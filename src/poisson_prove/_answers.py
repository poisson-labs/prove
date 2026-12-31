"""Whether a condition of a run has an answer to compare.

An *answer* is an episode that ended in an outcome its run declares a failure or a success. When a
provider refuses every call, an agent that catches the error ends each episode in an outcome of the
provider's, declared neither: the episodes all have an outcome, none is an answer, and two such runs
do not differ. The rule is read only where a run declares at least one failure and at least one
success, since with one of the two nothing says which other endings are answers.

``without`` finds the conditions and ``clause`` words them. The paired test reads only the
replicates that have an outcome in both runs, so ``without_among_pairs`` asks the same of those
alone. Every face that says a run was not answered prints ``clause``, so it is said in one way.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from poisson_prove import _look

if TYPE_CHECKING:
    import pandas as pd

    from poisson_prove.store import RunManifest


def answers_of(manifest: RunManifest | None) -> frozenset[str]:
    """The outcomes that are answers in a run; empty for a run the rule is not read for."""
    declared = None if manifest is None else manifest.declared
    if declared is None or not declared.failures or not declared.successes:
        return frozenset()
    return frozenset((*declared.failures, *declared.successes))


def without(
    frame: pd.DataFrame, manifest: RunManifest | None, among: Collection[str] | None = None
) -> list[dict[str, Any]]:
    """The conditions of a run in which no episode was an answer (of ``among``, by hash, when
    given), in the order the tables have: each with its episodes, 0 answers, how many ended in each
    outcome, the commonest first, and how many had none. ``frame`` is the run's stored rows, the
    errored ones included."""
    answers = answers_of(manifest)
    if not answers:
        return []
    answered = set(frame.loc[frame["outcome"].isin(answers), "config_hash"].astype(str))
    found = []
    for key, rows in frame.groupby("config_hash", sort=True):
        h = str(key)
        if h in answered or (among is not None and h not in among):
            continue
        counts = rows["outcome"].dropna().astype(str).value_counts()
        ended = sorted(((str(k), int(n)) for k, n in counts.items()), key=lambda e: (-e[1], e[0]))
        found.append(
            {
                "config_hash": h,
                "config": dict(rows["config"].iloc[0]),
                "episodes": int(len(rows)),
                "answers": 0,
                "outcomes": dict(ended),
                "no_outcome": int(rows["outcome"].isna().sum()),
            }
        )
    return sorted(found, key=lambda r: (_look.axis_order(r["config"]), str(r["config_hash"])))


def without_among_pairs(
    frame: pd.DataFrame,
    other: pd.DataFrame,
    manifest: RunManifest | None,
    among: Collection[str],
) -> list[dict[str, Any]]:
    """``without`` over a run's matched pairs alone, its replicates with an outcome in both runs:
    every number of a row is of the pairs, and ``pairs``, which no other row has, is how many. A
    condition with no pair has no row."""

    def held(rows: pd.DataFrame) -> pd.MultiIndex:
        import pandas as pd

        return pd.MultiIndex.from_arrays(
            [rows["config_hash"].astype(str), rows["replicate_index"].astype("int64")]
        )

    ended = frame.loc[frame["outcome"].notna()]
    matched = ended.loc[held(ended).isin(held(other.loc[other["outcome"].notna()]))]
    return [{**row, "pairs": row["episodes"]} for row in without(matched, manifest, among)]


def counts(row: Mapping[str, Any]) -> str:
    """``0 of 200 answers; all 200 ended in api_error``: what a condition's episodes ended in."""
    n = _look.fmt_count
    episodes = int(row["episodes"])
    ended = [(f"ended in {_look.visible(name)}", int(k)) for name, k in row["outcomes"].items()]
    if row["no_outcome"]:
        ended.append(("with no outcome", int(row["no_outcome"])))
    if len(ended) == 1:
        ((how, _),) = ended
        if episodes == 1:
            words = f"it {how}" if how.startswith("ended") else "it had no outcome"
        else:
            words = f"all {n(episodes)} {how}"
    else:
        words = ", ".join(f"{n(k)} {how}" for how, k in ended)
    return f"0 of {n(episodes)} answers; {words}"


def neither(
    frame: pd.DataFrame, answers: Collection[str], unanswered: Collection[str] = ()
) -> dict[str, Any]:
    """How a run's episodes ended in an outcome that is neither a failure nor a success: its
    ``episodes``, the errored ones included, and each such outcome, the commonest first, with how
    many ended in it. ``said`` is whether every one of them is in a condition of ``unanswered``, by
    hash, which is already named for having no answers."""
    held = frame.loc[frame["outcome"].notna()]
    held = held.loc[~held["outcome"].isin(list(answers))]
    found = held["outcome"].astype(str).value_counts()
    ended = sorted(((str(k), int(n)) for k, n in found.items()), key=lambda e: (-e[1], e[0]))
    return {
        "episodes": int(len(frame)),
        "outcomes": dict(ended),
        "said": bool(held["config_hash"].astype(str).isin(set(unanswered)).all()),
    }


def neither_clause(runs: Sequence[Mapping[str, Any]]) -> str | None:
    """``ended in neither a failure nor a success: 0 of 600, then 577 of 600 (api_error)``, of the
    one run or the two that ``neither`` gave. None where that is no news: no more than half of a
    run ended so, and the two runs' shares of each outcome are the same; or where it is said."""
    totals = [sum(run["outcomes"].values()) for run in runs]
    names = list(dict.fromkeys(name for run in runs for name in run["outcomes"]))
    most = any(2 * n > run["episodes"] for n, run in zip(totals, runs, strict=True))
    first, last = runs[0], runs[-1]
    moved = any(
        first["outcomes"].get(name, 0) * last["episodes"]
        != last["outcomes"].get(name, 0) * first["episodes"]
        for name in names
    )
    if not (most or moved) or all(run["said"] for run in runs):
        return None
    counts = [
        f"{_look.fmt_count(n)} of {_look.fmt_count(run['episodes'])}"
        for n, run in zip(totals, runs, strict=True)
    ]
    if len(names) == 1:
        counts[-1] += f" ({_look.visible(names[0])})"
    else:
        for i, run in enumerate(runs):
            ended = [f"{_look.visible(k)} {_look.fmt_count(n)}" for k, n in run["outcomes"].items()]
            counts[i] += f" ({', '.join(ended)})" if ended else ""
    return f"ended in neither a failure nor a success: {', then '.join(counts)}"


def by_run(rows: Sequence[Mapping[str, Any]]) -> list[tuple[str, list[Mapping[str, Any]]]]:
    """A comparison's rows under the words for the run each is in: the first, the second, and
    ``either`` for a condition whose episodes ended the same in both, which is then said once."""
    said = {(row["run"], str(row["config_hash"]), counts(row), "pairs" in row) for row in rows}
    groups: dict[str, list[Mapping[str, Any]]] = {"first": [], "second": [], "either": []}
    for row in rows:
        key = (str(row["config_hash"]), counts(row), "pairs" in row)
        if ("a", *key) in said and ("b", *key) in said:
            if row["run"] == "a":
                groups["either"].append(row)
        else:
            groups["first" if row["run"] == "a" else "second"].append(row)
    return [(f" in {'' if k == 'either' else 'the '}{k} run", v) for k, v in groups.items() if v]


def how_many(rows: Sequence[Mapping[str, Any]]) -> str:
    """``6 conditions with no answers``, a condition counted once whichever runs it is in. Those
    whose matched pairs alone hold none are said to be that."""
    k = len({str(row["config_hash"]) for row in rows})
    words = f"{_look.counted(k, 'condition')} with no answers"
    paired = k - len({str(row["config_hash"]) for row in rows if "pairs" not in row})
    if paired == 0:
        return words
    if paired == k:
        return f"{words} among {'its' if k == 1 else 'their'} matched pairs"
    return f"{words}, {_look.fmt_count(paired)} of them among the matched pairs only"


def clause(rows: Sequence[Mapping[str, Any]], where: str = "") -> str:
    """The conditions of ``rows`` named under what their episodes ended in; ``where`` says which run
    of a comparison they are in. Conditions that ended alike are named together."""
    alike: dict[tuple[str, bool], list[Mapping[str, Any]]] = {}
    for row in rows:
        alike.setdefault((counts(row), "pairs" in row), []).append(row)
    return "; ".join(
        f"{how_many(group)}{where} ({'in each, ' if len(group) > 1 else ''}{words}): "
        + ", ".join(_look.condition_words(row["config"]) for row in group)
        for (words, _), group in alike.items()
    )


def compared_clauses(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """What a comparison says of its conditions with no answers: a clause for each run."""
    return [clause(group, where) for where, group in by_run(rows)]


def in_condition(rows: Sequence[Mapping[str, Any]], config_hash: str) -> str:
    """What one condition of a comparison says of its own answers; empty when each run had one."""
    mine = [row for row in rows if str(row["config_hash"]) == config_hash]
    return "; ".join(
        f"no answers{' among its matched pairs' if 'pairs' in row else ''}{where} ({counts(row)})"
        for where, group in by_run(mine)
        for row in group
    )


def run_sentence(name: str, status: str, episodes: int, rows: Sequence[Mapping[str, Any]]) -> str:
    """The line that heads a run: what it is and how many rows it holds, then its conditions with
    no answers."""
    said = f'"{name}": {status}, {_look.counted(episodes, "row")}'
    return f"{said}; {clause(rows)}" if rows else said
