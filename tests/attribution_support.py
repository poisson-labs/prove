"""What the attribution tests share: a plan as the orchestrator writes it, arms written into a
store conversation by conversation, and the worked example every exact check starts from. No
model, no network, no key.

**The plan.** ``plan()`` writes the document an attribution is computed from: the change set, its
tested candidates and what each reaches, the candidates held or outside, the events and their
kinds, and one pin list per arm. A tested candidate's pin is at ``before`` in all-before and at
``after`` in all-after and in its own arm; every other pin has one state in every arm.

**The arms.** ``write_arm()`` writes one run: per condition, how each replicate ended (an event's
name, or None for a conversation whose rollout raised). Runs written here share their seeds by
condition and replicate, as the arms of one replay do.

**The worked example.** Two tested candidates, ``pricing`` then ``decoy``, each reaching all eight
scenarios; eight conditions, one per scenario; one failure event; 24 replicates in every arm, none
missing; all-before has the event in no replicate. All-after has it in 21, 19 and 3 replicates of
the first three conditions in the order of their hashes; only-``pricing`` in 22, 18 and 3 of the
same three; only-``decoy`` in none.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration

EVENT = "failed"
OTHER = "done"
SALT = "replay"
AXIS = "scenario"
REPLICATES = 24

#: The keys of a plan an attribution reads, in the order it keeps them.
PLAN_KEYS = (
    "change_set", "try", "attempt", "interim", "mode", "stage_index", "parent_attribution_id", "plan_budget", "q", "power",
    "accepted_change", "events", "scenario_axis", "scenarios", "tested", "reaches", "not_tested", "gate_blind", "arms",
    "all_before", "paired_with",
)
#: The keys of a saved result, of its gate, of its candidates' family, of a candidate's entry and
#: of a row, each in its order; the last six of a row are on a candidate's own row only.
RESULT_KEYS = (
    "schema", "verdict", "sentence", "plan", "arms", "q", "power", "accepted_change", "M_g", "M", "flag_rule", "verdict_rule",
    "gate", "candidates_family", "candidates", "explained", "statements", "attempt", "peeking", "next",
)
GATE_KEYS = ("moved", "word", "n_tests", "n_flagged", "n_flagged_only", "interval_level", "verdict_limit", "rows")
FAMILY_KEYS = ("n_tests", "read", "n_flagged", "n_flagged_only", "interval_level")
ENTRY_KEYS = (
    "key", "status", "in_family", "reason", "word", "named", "family", "scenarios", "n_rows", "rows", "verdict_limit",
    "held_at", "gate_blind", "held_with",
)
ROW_KEYS = (
    "event", "kind", "config", "config_hash", "scenario", "pairs", "n01", "n10", "events_before", "events_after",
    "share_before", "share_after", "delta", "p", "p_rise", "p_fall", "q", "q_holm", "holm", "direction", "word", "flagged",
    "ci_lo", "ci_hi", "ci_level", "ci_method", "mde_rise", "mde_fall", "mde_rise_note", "mde_fall_note", "asked_rise",
    "asked_fall", "could_tell",
)
NAMING_KEYS = ("naming_rise", "naming_fall", "naming_rise_note", "naming_fall_note", "naming_pairs", "naming_events_before")
ATTEMPT_KEYS = ("number", "bound_scope", "bound_across_attempts")
SETTINGS_KEYS = ("plan_digest", "events", "q", "power", "accepted_change")
#: Each statement code's parameters.
STATEMENT_PARAMETERS: dict[str, tuple[str, ...]] = {
    "gate_not_moved": ("word",),
    "gate_could_not_tell": ("rows",),
    "one_candidate": ("candidate",),
    "named": ("candidate", "word"),
    "not_named": ("candidate", "word", "limit"),
    "direction_explained": ("direction", "by"),
    "no_single_change_explained": ("direction", "not_tested"),
    "named_other_way": ("candidate", "word", "direction"),
    "nothing_blamed": ("direction",),
    "not_tested": ("candidate", "reason"),
    "held": ("candidate", "state"),
    "measured_with_held": ("candidate", "held", "state"),
    "gate_blind": ("candidate", "state"),
    "limits_are_estimates": (),
    "no_offset_assumed": (),
    "attempt": ("number", "bound", "across"),
    "sequence": ("attempts_planned", "level"),
}


# ---------- conditions ----------


def condition(scenario: str, **more: Any) -> dict[str, Any]:
    return {AXIS: scenario, **more}


def scenarios(count: int) -> list[str]:
    """``count`` scenario names, in the order of their conditions' hashes."""
    names = [f"scenario-{i + 1}" for i in range(count)]
    return sorted(names, key=lambda name: config_hash(condition(name)))


def ended(events: int, replicates: int = REPLICATES, *, event: str = EVENT, other: str = OTHER) -> list[str | None]:
    """A condition's replicates: the first ``events`` end in ``event``, the rest in ``other``."""
    return [event] * events + [other] * (replicates - events)


# ---------- the plan ----------


def _entry(key: str, side: str | None, version: str | None, *, outside: bool = False) -> dict[str, Any]:
    return {
        "service": key, "kind": "image", "how": "outside" if outside else "image",
        "ref": "-" if outside else f"registry.example/{key}:{version}", "route": None, "side": side, "version": version,
        "declared": True,
    }


def plan(
    tested: Sequence[str] = ("pricing", "decoy"),
    *,
    scenario_names: Sequence[str] | None = None,
    events: Sequence[tuple[str, str]] = ((EVENT, "failure"),),
    reaches: Mapping[str, Sequence[str]] | None = None,
    held: Mapping[str, str] | None = None,
    outside: Sequence[str] = (),
    attempt: int = 1,
    attempts_planned: int = 1,
    q: str = "0.05",
    power: str = "0.8",
    accepted_change: str = "0.2",
) -> dict[str, Any]:
    """A plan as the orchestrator writes it before the gate's first arm. ``held`` gives each
    candidate the plan does not test and the state it is held at (``before`` or ``after``);
    ``outside`` those that run outside the replay."""
    names = list(scenarios(8) if scenario_names is None else scenario_names)
    held = dict(held or {})

    def pins(arm: str, later: Sequence[str]) -> dict[str, Any]:
        entries = [_entry(key, "after" if key in later else "before", f"{key}-{'after' if key in later else 'before'}") for key in tested]
        entries += [_entry(key, None, f"{key}-{state}") for key, state in held.items()]
        entries += [_entry(key, None, None, outside=True) for key in outside]
        return {"schema": "poisson.pins/1", "id": f"pins-{arm}", "arm": arm, "kind": "arm", "candidate": None, "entries": entries}

    arm_names = ["all-before", "all-after"] + ([f"only-{key}" for key in tested] if len(tested) >= 2 else [])
    later = {"all-before": (), "all-after": tuple(tested), **{f"only-{key}": (key,) for key in tested}}
    not_tested = [
        {"candidate": key, "reason": "not_pinnable", "service": key, "kind": "image", "side": state, "held_at": state, "other_way": False}
        for key, state in held.items()
    ] + [
        {"candidate": key, "reason": "not_runnable", "service": key, "kind": "image", "side": None, "held_at": None, "other_way": False}
        for key in outside
    ]
    return {
        "change_set": "set-1",
        "try": 1,
        "attempt": attempt,
        "interim": False,
        "mode": "flat",
        "stage_index": 0,
        "parent_attribution_id": None,
        "plan_budget": {"q": q, "power": power, "stages": 1, "range": None, "attempts_planned": attempts_planned},
        "q": q,
        "power": power,
        "accepted_change": accepted_change,
        "events": [{"name": name, "kind": kind} for name, kind in events],
        "scenario_axis": AXIS,
        "scenarios": names,
        "tested": list(tested),
        "reaches": {key: list((reaches or {}).get(key, names)) for key in tested},
        "not_tested": not_tested,
        "gate_blind": list(held),
        "arms": [{"arm": arm, "pins": f"pins-{arm}", "list": pins(arm, later[arm])} for arm in arm_names],
        "all_before": "all-before",
        "paired_with": "all-before",
        "pairs": REPLICATES,
    }


def changed(document: Mapping[str, Any], **keys: Any) -> dict[str, Any]:
    """A deep copy of a plan with some keys replaced."""
    out = copy.deepcopy(dict(document))
    out.update(keys)
    return out


def without(document: Mapping[str, Any], key: str) -> dict[str, Any]:
    out = copy.deepcopy(dict(document))
    del out[key]
    return out


# ---------- the arms ----------

#: One condition of an arm: its config and how each replicate ended, by replicate index (a list
#: is indices 0, 1, ...); None is a conversation whose rollout raised.
Cells = Sequence[tuple[Mapping[str, Any], Sequence[str | None] | Mapping[int, str | None]]]


def seed_of(config: Mapping[str, Any], replicate: int, shift: int = 0) -> int:
    return (int(config_hash(config), 16) + 7919 * replicate + shift) % (2**31)


def stamp(index: int) -> tuple[str, str]:
    minutes, seconds = (index // 60) % 60, index % 60
    return f"20261201T00{minutes:02d}{seconds:02d}Z-{index:04x}", f"2026-12-01T00:{minutes:02d}:{seconds:02d}Z"


def write_arm(
    store: Store,
    index: int,
    name: str,
    cells: Cells,
    *,
    salt: str = SALT,
    horizon: float = 10.0,
    t: float | Mapping[str, float] = 1.0,
    failures: Sequence[str] = (EVENT,),
    successes: Sequence[str] = (),
    outcomes: Sequence[str] = (),
    t_unit: str = "steps",
    seed_shift: int = 0,
    cases: Mapping[int, str] | None = None,
    resumes: Sequence[Mapping[str, Any]] = (),
    complete: bool = True,
    reverse: bool = False,
    backend: str = "local",
    seed: int | None = None,
) -> str:
    """One run written through the store's own writer; returns its id. ``t`` is when each
    conversation ended (a number, or one per outcome); ``cases`` names a case per replicate index;
    ``reverse`` writes the conversations in the opposite order; ``seed`` is every conversation's
    seed, as an import writes it, or None for a seed of its own on each."""
    run_id, created_at = stamp(index)
    environment: dict[str, Any] = {"import_path": "written:rollout"}
    if resumes:
        environment["resumes"] = [dict(entry) for entry in resumes]
    first = dict(cells[0][0])
    store.create_run(
        RunManifest(
            run_id=run_id, target_id="written", t_unit=t_unit, run_salt=salt,
            axis_types={key: "categorical" if isinstance(value, str) else "continuous" for key, value in first.items()},
            backend=backend, environment=environment, created_at=created_at,
            declared=Declaration(outcomes=tuple(outcomes), failures=tuple(failures), successes=tuple(successes)), name=name,
        )
    )
    records = []
    for config, how in cells:
        by_index = dict(how) if isinstance(how, Mapping) else dict(enumerate(how))
        for k, outcome in by_index.items():
            when = None if outcome is None else (t[outcome] if isinstance(t, Mapping) else t)
            records.append(
                EpisodeRecord(
                    run_id=run_id, config_hash=config_hash(config), config=dict(config),
                    seed=seed_of(config, k, seed_shift) if seed is None else seed,
                    replicate_index=k, outcome=outcome, t=when, horizon=None if outcome is None else horizon, confidence=None,
                    meta={"case_id": cases[k]} if cases and k in cases else {},
                    error=None if outcome is not None else "ValueError: the rollout raised", wall_time=0.001, backend_meta={},
                )
            )
    store.append(run_id, records[::-1] if reverse else records)
    if complete:
        store.mark_complete(run_id)
    return run_id


def whole(run: str) -> dict[str, Any]:
    return {"run": run, "ended": "whole", "marks": []}


# ---------- the worked example ----------

#: The replicates with the event in the first three conditions, by arm.
EXAMPLE = {"all-before": (0, 0, 0), "all-after": (21, 19, 3), "only-pricing": (22, 18, 3), "only-decoy": (0, 0, 0)}


def example_cells(arm: str, names: Sequence[str] | None = None) -> list[tuple[dict[str, Any], list[str | None]]]:
    names = list(scenarios(8) if names is None else names)
    counts = list(EXAMPLE[arm]) + [0] * (len(names) - 3)
    return [(condition(name), ended(k)) for name, k in zip(names, counts, strict=True)]


def write_example(root: Path, *, arms: Sequence[str] = tuple(EXAMPLE), reverse: bool = False) -> tuple[Store, dict[str, dict[str, Any]]]:
    """The worked example's store, and what ``attribute`` is given as ``arms``."""
    store = Store(root)
    given = {arm: whole(write_arm(store, i + 1, arm, example_cells(arm), reverse=reverse)) for i, arm in enumerate(arms)}
    return store, given


class Closed:
    """A store that fails the test when anything is asked of it."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the store was opened: {name}")
