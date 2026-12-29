"""Attribution's plan, its public names and its refusals that need no run.

An attribution is computed from a plan written before the first arm ran: the change set, the
candidates tested and what each reaches, the candidates held, the events and their kinds, the level
and the power, and one pin list per arm. The plan is checked before any statistic and before any
store is opened: that it is well formed, that its mode is built, that it tests a candidate, that
every event has a kind, and that each arm differs from the arm with no change in its own candidate
only. A plan that fails a check is answered with a ``Refused`` holding one word of a closed list;
nothing is raised.

Every test here gives ``gate`` and ``attribute`` a store that fails the test when anything is
asked of it.
"""

from __future__ import annotations

import copy
import dataclasses
import inspect
import itertools
import math
from typing import Any

import pytest

import attribution_support as support
from poisson_prove import attribution
from poisson_prove.attribution import Refused, combine_readings, read_plan, stage_inputs

NAMES = [
    "Attributed", "Candidate", "Counts", "Decision", "GateAnswer", "PLAN_FORMAT", "REFUSALS", "RESULT_FORMAT", "Reading",
    "Refused", "SENTENCES", "STATEMENTS", "attribute", "combine_readings", "decide", "gate", "read_plan", "stage_inputs",
]
REFUSALS = (
    "plan_invalid", "mode_not_built", "no_tested_candidate", "event_kind_missing", "pins_not_isolated", "arm_not_whole",
    "salt_mismatch", "event_kind_conflict", "unit_mismatch", "arm_empty", "mixed_cases", "not_paired", "conditions_missing",
)
STATEMENTS = (
    "gate_not_moved", "gate_could_not_tell", "one_candidate", "named", "not_named", "direction_explained",
    "no_single_change_explained", "named_other_way", "nothing_blamed", "not_tested", "held", "measured_with_held", "gate_blind",
    "limits_are_estimates", "no_offset_assumed", "attempt", "sequence",
)
SENTENCES = {
    "still": "Replay showed no significant change with every tested change applied. Nothing is blamed.",
    "small": "Replay was too small to tell whether the tested changes moved the agent. Nothing is blamed.",
    "one": "Replay moved with the one tested change applied: {word}.",
    "explained": "Replay moved with every tested change applied: {word}. {n} of {m} tested changes named.",
    "unexplained": "Replay moved with every tested change applied: {word}. No single change explained it.",
    "part": "Replay moved with every tested change applied: {word}. No single change explained the {direction} direction; "
            "{n} of {m} tested changes named.",
}


def refused_everywhere(plan: dict[str, Any], reason: str, detail: str | None) -> None:
    """``read_plan``, ``gate`` and ``attribute`` each answer the plan with that refusal, and none
    opens the store or raises."""
    arms = {"all-before": support.whole("run-1"), "all-after": support.whole("run-2")}
    answers = [
        read_plan(plan),
        attribution.gate(support.Closed(), plan=plan, all_before="run-1", all_after="run-2"),  # type: ignore[arg-type]
        attribution.attribute(support.Closed(), plan=plan, arms=arms),  # type: ignore[arg-type]
    ]
    for answer in answers:
        assert answer == Refused(reason=reason, detail=detail), answer


def read_everywhere(plan: dict[str, Any]) -> None:
    """``read_plan`` reads the plan, and ``gate`` and ``attribute`` refuse nothing in it: each goes on
    to open the store."""
    assert isinstance(read_plan(plan), dict)
    arms = {"all-before": support.whole("run-1"), "all-after": support.whole("run-2")}
    with pytest.raises(AssertionError, match="the store was opened"):
        attribution.gate(support.Closed(), plan=plan, all_before="run-1", all_after="run-2")  # type: ignore[arg-type]
    with pytest.raises(AssertionError, match="the store was opened"):
        attribution.attribute(support.Closed(), plan=plan, arms=arms)  # type: ignore[arg-type]


def entries(plan: dict[str, Any], arm: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = next(a for a in plan["arms"] if a["arm"] == arm)["list"]["entries"]
    return found


def entry(plan: dict[str, Any], arm: str, service: str) -> dict[str, Any]:
    return next(e for e in entries(plan, arm) if e["service"] == service)


# ---------- the public names ----------


def test_the_module_exports_exactly_its_public_names() -> None:
    """The module's public names are these eighteen, in this order, each reachable. None is a
    function that computes a number of replicates or a list of the words that mean the gate moved,
    and none speaks of a factorial or an interaction."""
    assert list(attribution.__all__) == NAMES
    for name in NAMES:
        assert hasattr(attribution, name), name
        assert not any(part in name.lower() for part in ("factorial", "interaction", "replicate", "moved", "size", "sample"))
    assert attribution.PLAN_FORMAT == "poisson-prove.attribution-plan/1"
    assert attribution.RESULT_FORMAT == "poisson-prove.attribution/1"


def test_the_closed_lists_are_the_refusals_the_statement_codes_and_the_sentences() -> None:
    """The thirteen refusals in the order their checks run, the seventeen statement codes in the
    order a result lists them, and the six sentences, each template character for character."""
    assert attribution.REFUSALS == REFUSALS and isinstance(attribution.REFUSALS, tuple)
    assert attribution.STATEMENTS == STATEMENTS and isinstance(attribution.STATEMENTS, tuple)
    assert list(attribution.SENTENCES) == list(SENTENCES)
    assert dict(attribution.SENTENCES) == SENTENCES
    assert set(support.STATEMENT_PARAMETERS) == set(STATEMENTS)


def test_the_types_are_frozen_and_take_their_fields_by_keyword() -> None:
    """Each type is a frozen data class whose fields are given by keyword only, with these fields
    in this order and these defaults."""
    wanted = {
        "Counts": (["event", "config_hash", "config", "scenario", "pairs", "n01", "n10", "events_before", "naming_pairs",
                    "naming_events_before"], {"naming_pairs": None, "naming_events_before": None}),
        "Candidate": (["key", "n_rows", "rows"], {}),
        "Decision": (["M_g", "M", "gate", "candidates_family", "candidates", "explained", "statements"], {}),
        "GateAnswer": (["moved", "word"], {}),
        "Attributed": (["id", "gate", "candidates"], {}),
        "Refused": (["reason", "detail"], {"detail": None}),
        "Reading": (["word", "named", "words", "rests_on"], {}),
    }
    for name, (fields, defaults) in wanted.items():
        cls = getattr(attribution, name)
        assert dataclasses.is_dataclass(cls) and cls.__dataclass_params__.frozen, name
        found = dataclasses.fields(cls)
        assert [f.name for f in found] == fields, name
        assert all(f.kw_only for f in found), name
        assert {f.name: f.default for f in found if f.default is not dataclasses.MISSING} == defaults, name
    refused = Refused(reason="plan_invalid")
    assert refused.detail is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        refused.reason = "other"  # type: ignore[misc]
    with pytest.raises(TypeError):
        Refused("plan_invalid")  # type: ignore[misc]


def test_the_functions_take_their_arguments_as_the_orchestrator_gives_them() -> None:
    """``gate`` and ``attribute`` take the store first and everything else by keyword, under the
    names the orchestrator calls them with; no argument has a default."""
    shapes = {
        "gate": (["store", "plan", "all_before", "all_after"], ["plan", "all_before", "all_after"]),
        "attribute": (["store", "plan", "arms"], ["plan", "arms"]),
        "read_plan": (["plan"], []),
        "stage_inputs": (["plan_budget", "stage_index"], []),
        "combine_readings": (["one", "two"], []),
    }
    for name, (parameters, by_keyword) in shapes.items():
        found = inspect.signature(getattr(attribution, name)).parameters
        assert list(found) == parameters, name
        assert [p for p, value in found.items() if value.kind is inspect.Parameter.KEYWORD_ONLY] == by_keyword, name
        assert all(value.default is inspect.Parameter.empty for value in found.values()), name


# ---------- the plan as read ----------


def test_the_plan_is_read_as_its_own_keys_under_a_schema_and_every_other_key_is_dropped() -> None:
    """A plan as the orchestrator writes it today, with the six keys an attribution adds, is read
    without a refusal: the schema first, then the plan's keys in their order, each as given. A key
    an attribution does not read (the planned pairs among them) is dropped. The plan given is not
    changed."""
    plan = support.plan(held={"cache": "before"}, outside=["ledger"])
    plan["note"] = {"anything": [1, 2, 3]}
    kept = copy.deepcopy(plan)
    read = read_plan(plan)
    assert isinstance(read, dict) and plan == kept
    assert list(read) == ["schema", *support.PLAN_KEYS]
    assert read["schema"] == "poisson-prove.attribution-plan/1"
    assert {key: read[key] for key in support.PLAN_KEYS} == {key: plan[key] for key in support.PLAN_KEYS}
    assert "pairs" not in read and "note" not in read
    assert read == read_plan(support.without(plan, "pairs")) == read_plan(support.changed(plan, pairs=999, note=None))
    one = read_plan(support.plan(["pricing"]))
    assert isinstance(one, dict) and [arm["arm"] for arm in one["arms"]] == ["all-before", "all-after"]


def test_a_flat_plan_holds_its_mode_its_stage_and_a_budget_of_five_keys() -> None:
    """A flat plan holds the mode ``flat``, stage 0, no parent and a budget of exactly five keys. A
    stage's level and power are read from the budget: the level and the power as given with one
    attempt planned, and the level split equally over a sequence of attempts declared in advance."""
    read = read_plan(support.plan())
    assert isinstance(read, dict)
    assert (read["mode"], read["stage_index"], read["parent_attribution_id"]) == ("flat", 0, None)
    assert read["plan_budget"] == {"q": "0.05", "power": "0.8", "stages": 1, "range": None, "attempts_planned": 1}
    assert stage_inputs(read["plan_budget"], 0) == (0.05, 0.8)
    level, power = stage_inputs({"q": "0.05", "power": "0.8", "stages": 1, "range": None, "attempts_planned": 3}, 0)
    assert level == pytest.approx(0.05 / 3, rel=1e-12) and power == 0.8
    assert stage_inputs({"q": "0.01", "power": "0.9", "stages": 1, "range": None, "attempts_planned": 1}, 0) == (0.01, 0.9)


@pytest.mark.parametrize(
    ("key", "bad"),
    [("attempts_planned", bad) for bad in (0, -2, 1.5, math.nan, math.inf, "0")]
    + [("q", bad) for bad in ("7", "nan", "-0.05", 0, 1)]
    + [("power", bad) for bad in ("1.5", math.nan, 0, 1.0)],
)
def test_a_stages_inputs_are_refused_when_they_cannot_be(key: str, bad: Any) -> None:
    """A budget handed straight to ``stage_inputs`` was read by nobody first: attempts that are not
    a whole number of one or more, and a level or a power that is not between 0 and 1, are refused
    by name."""
    budget = {"q": "0.05", "power": "0.8", "stages": 1, "range": None, "attempts_planned": 1, key: bad}
    with pytest.raises(ValueError, match=key):
        stage_inputs(budget, 0)


# ---------- a plan that is not well formed ----------


@pytest.mark.parametrize("key", support.PLAN_KEYS)
def test_a_plan_without_one_of_its_keys_is_not_valid(key: str) -> None:
    """Each key an attribution reads must be there: without it the plan is ``plan_invalid``, and the
    refusal names the key."""
    refused_everywhere(support.without(support.plan(), key), "plan_invalid", key)


WRONG = {
    "change_set": 7, "try": "1", "attempt": 0, "interim": True, "mode": None, "stage_index": "0", "parent_attribution_id": 3,
    "plan_budget": {"q": "0.05", "power": "0.8", "stages": 1, "range": None}, "q": 0.05, "power": 0.8, "accepted_change": 0.2,
    "events": {"failed": "failure"}, "scenario_axis": None, "scenarios": "scenario-1", "tested": "pricing", "reaches": [],
    "not_tested": {}, "gate_blind": "cache", "arms": {}, "all_before": "before", "paired_with": "all-after",
}


@pytest.mark.parametrize("key", sorted(WRONG))
def test_a_plan_with_a_key_of_the_wrong_kind_is_not_valid(key: str) -> None:
    """A key of the wrong type, an attempt below 1, an interim check, a budget of four keys, or
    another arm to pair with than the arm with no change: ``plan_invalid``, naming the key."""
    refused_everywhere(support.changed(support.plan(), **{key: WRONG[key]}), "plan_invalid", key)


def test_a_budget_that_is_not_exactly_its_five_keys_is_not_valid() -> None:
    """The plan budget has exactly five keys: four, or six, is ``plan_invalid``. So is a number of
    attempts planned below 1."""
    plan = support.plan()
    for budget in (
        {k: v for k, v in plan["plan_budget"].items() if k != "attempts_planned"},
        {k: v for k, v in plan["plan_budget"].items() if k != "range"},
        {**plan["plan_budget"], "steps": 2},
        {**plan["plan_budget"], "attempts_planned": 0},
        {**plan["plan_budget"], "stages": "1"},
    ):
        refused_everywhere(support.changed(plan, plan_budget=budget), "plan_invalid", "plan_budget")


def test_the_two_copies_of_the_level_and_of_the_power_must_be_one_text() -> None:
    """The plan carries the level and the power twice, beside its settings and in its budget. Where
    the two differ the plan is ``plan_invalid``, naming which."""
    plan = support.plan()
    refused_everywhere(support.changed(plan, q="0.10"), "plan_invalid", "q")
    refused_everywhere(support.changed(plan, power="0.9"), "plan_invalid", "power")
    refused_everywhere(support.changed(plan, plan_budget={**plan["plan_budget"], "q": "0.050"}), "plan_invalid", "q")
    refused_everywhere(support.changed(plan, plan_budget={**plan["plan_budget"], "power": "0.80"}), "plan_invalid", "power")


#: Plans whose keys are all there and of the right kind, and that nothing can be computed from: the
#: keys changed, those of the budget changed, and the refusal.
UNFIT: dict[str, tuple[dict[str, Any], dict[str, Any], str, str | None]] = {
    "two stages": ({}, {"stages": 2}, "mode_not_built", None),
    "no stage": ({}, {"stages": 0}, "plan_invalid", "plan_budget"),
    "no event": ({"events": []}, {}, "plan_invalid", "events"),
    **{f"q of {value}": ({"q": value}, {"q": value}, "plan_invalid", "q") for value in ("0", "-0.05", "1.0", "1.5")},
    **{f"power of {value}": ({"power": value}, {"power": value}, "plan_invalid", "power") for value in ("0", "-1", "1.0", "1.5")},
    **{f"accepted change of {value}": ({"accepted_change": value}, {}, "plan_invalid", "accepted_change") for value in ("0", "-0.2", "1.5")},
    **{
        f"an event twice, {label}": ({"events": [{"name": support.EVENT, "kind": kind} for kind in kinds]}, {}, "plan_invalid", "events")
        for label, kinds in (("one kind", ("failure", "failure")), ("two kinds", ("failure", "success")))
    },
}


@pytest.mark.parametrize("unfit", UNFIT)
def test_a_plan_nothing_can_be_computed_from_is_refused(unfit: str) -> None:
    """A number of stages other than one, no event, an event named twice, and a level, a power or an
    accepted change outside its range. Each once passed the plan's checks: ``gate`` then raised, or
    gave a word read at a power or a change that means nothing."""
    keys, budget, reason, detail = UNFIT[unfit]
    plan = support.plan(["pricing"])
    refused_everywhere(support.changed(plan, plan_budget={**plan["plan_budget"], **budget}, **keys), reason, detail)


def test_an_accepted_change_of_one_is_read() -> None:
    read_everywhere(support.plan(accepted_change="1"))


def test_a_tested_change_named_twice_is_refused_by_its_key() -> None:
    refused_everywhere(support.plan(("pricing", "pricing")), "plan_invalid", "tested")


def _also_tested(plan: dict[str, Any]) -> None:
    plan["not_tested"][0]["candidate"] = plan["tested"][0]


def _named_twice(plan: dict[str, Any]) -> None:
    plan["not_tested"].append(copy.deepcopy(plan["not_tested"][0]))


def _key_not_text(plan: dict[str, Any]) -> None:
    plan["not_tested"][0]["candidate"] = 7


def _held_elsewhere(plan: dict[str, Any]) -> None:
    plan["not_tested"][0]["held_at"] = "sideways"


@pytest.mark.parametrize("change", [_also_tested, _named_twice, _key_not_text, _held_elsewhere], ids=lambda f: f.__name__.strip("_"))
def test_a_candidate_not_tested_that_the_format_does_not_allow_is_refused_by_its_key(change: Any) -> None:
    """A candidate the plan did not test that it also tests, one named twice, one whose key is not
    text, and one held somewhere other than ``before``, ``after`` or null (outside the replay)."""
    plan = support.plan(["pricing"], held={"cache": "before"})
    change(plan)
    refused_everywhere(plan, "plan_invalid", "not_tested")


@pytest.mark.parametrize("held_at", ["before", "after", None])
def test_a_candidate_not_tested_held_where_the_format_allows_is_read(held_at: str | None) -> None:
    plan = support.plan(["pricing"], held={"cache": "before"})
    plan["not_tested"][0]["held_at"] = held_at
    read_everywhere(plan)


def test_what_a_candidate_reaches_is_a_part_of_the_plans_scenarios_in_their_order() -> None:
    """For each tested candidate the plan lists the scenarios it reaches: a list that is empty,
    names a scenario the plan does not hold, is out of the plan's order, or is missing for a tested
    candidate (or given for another) is ``plan_invalid``, naming the key."""
    plan = support.plan()
    names = plan["scenarios"]
    for reaches in (
        {"pricing": names, "decoy": []},
        {"pricing": names, "decoy": [names[0], "elsewhere"]},
        {"pricing": names, "decoy": [names[2], names[0]]},
        {"pricing": names},
        {"pricing": names, "decoy": names, "other": names},
        {"pricing": names, "decoy": "all"},
    ):
        refused_everywhere(support.changed(plan, reaches=reaches), "plan_invalid", "reaches")
    fine = read_plan(support.changed(plan, reaches={"pricing": names, "decoy": [names[0], names[2]]}))
    assert isinstance(fine, dict)


def test_the_arms_are_the_plans_and_no_others() -> None:
    """The arms are the arm with no change, the arm with every change and, with two or more tested
    candidates, one arm per tested candidate in their order. Any other list is ``plan_invalid``."""
    plan = support.plan()
    arms = plan["arms"]
    for other in (arms[:3], [arms[0], arms[1], arms[3], arms[2]], [arms[1], arms[0], *arms[2:]], arms[:2], [*arms, arms[2]]):
        refused_everywhere(support.changed(plan, arms=other), "plan_invalid", "arms")
    one = support.plan(["pricing"])
    refused_everywhere(support.changed(one, arms=[*one["arms"], arms[2]]), "plan_invalid", "arms")
    broken = support.changed(plan)
    del broken["arms"][2]["list"]["entries"][0]["version"]
    refused_everywhere(broken, "plan_invalid", "arms")


# ---------- the mode, the candidates, the kinds ----------


def test_only_a_flat_plan_is_built() -> None:
    """The mode is ``flat``. ``bisection`` is kept for later and answered ``mode_not_built``, as is
    a stage other than the first. Any other mode, a factorial or ``flat`` in capitals or no word at
    all, is ``plan_invalid``, naming the key."""
    plan = support.plan()
    refused_everywhere(support.changed(plan, mode="bisection"), "mode_not_built", None)
    refused_everywhere(support.changed(plan, stage_index=1), "mode_not_built", None)
    for mode in ("factorial", "interaction", "FLAT", ""):
        refused_everywhere(support.changed(plan, mode=mode), "plan_invalid", "mode")
    with pytest.raises(ValueError):
        stage_inputs(plan["plan_budget"], 1)


def test_a_plan_that_tests_no_candidate_is_refused() -> None:
    """With no tested candidate there is nothing to attribute: ``no_tested_candidate``."""
    refused_everywhere(support.plan([], held={"cache": "before"}), "no_tested_candidate", None)
    refused_everywhere(support.plan([]), "no_tested_candidate", None)


@pytest.mark.parametrize("tested", [("pricing", "decoy"), ("pricing",)])
def test_every_compared_event_needs_a_kind_of_failure_or_success(tested: tuple[str, ...]) -> None:
    """An event with no kind, or a kind other than ``failure`` and ``success``, is refused before
    any statistic with ``event_kind_missing`` and the event's name. ``success`` is a kind."""
    plan = support.plan(tested)
    refused_everywhere(support.changed(plan, events=[{"name": support.EVENT}]), "event_kind_missing", support.EVENT)
    for kind in ("higher", "lower", "mixed", None, "Failure"):
        refused_everywhere(support.changed(plan, events=[{"name": support.EVENT, "kind": kind}]), "event_kind_missing", support.EVENT)
    two = [{"name": "passed", "kind": "success"}, {"name": "timeout", "kind": "higher"}]
    refused_everywhere(support.changed(plan, events=two), "event_kind_missing", "timeout")
    assert isinstance(read_plan(support.changed(plan, events=[{"name": "passed", "kind": "success"}])), dict)


# ---------- the pins ----------


def _second_candidate_moved(plan: dict[str, Any]) -> str:
    entry(plan, "only-pricing", "decoy").update(side="after", version="decoy-after")
    return "only-pricing"


def _own_pin_not_moved(plan: dict[str, Any]) -> str:
    entry(plan, "only-pricing", "pricing").update(side="before", version="pricing-before")
    return "only-pricing"


def _held_version_differs(plan: dict[str, Any]) -> str:
    entry(plan, "only-decoy", "cache")["version"] = "cache-after"
    return "only-decoy"


def _other_keys(plan: dict[str, Any]) -> str:
    entry(plan, "all-after", "cache")["service"] = "queue"
    return "all-after"


def _keys_in_another_order(plan: dict[str, Any]) -> str:
    entries(plan, "only-decoy").reverse()
    return "only-decoy"


def _an_entry_missing(plan: dict[str, Any]) -> str:
    entries(plan, "only-pricing").pop()
    return "only-pricing"


def _tested_pin_with_no_side(plan: dict[str, Any]) -> str:
    entry(plan, "all-before", "decoy")["side"] = None
    return "all-before"


def _held_pin_with_a_side(plan: dict[str, Any]) -> str:
    entry(plan, "all-before", "cache")["side"] = "before"
    return "all-before"


def _later_arm_at_the_same_version(plan: dict[str, Any]) -> str:
    entry(plan, "all-after", "pricing")["version"] = "pricing-before"
    return "all-after"


def _later_arm_not_moved(plan: dict[str, Any]) -> str:
    entry(plan, "all-after", "decoy").update(side="before", version="decoy-before")
    return "all-after"


def _held_state_differs_in_the_later_arm(plan: dict[str, Any]) -> str:
    entry(plan, "all-after", "cache")["how"] = "config"
    return "all-after"


def _own_arm_at_another_version(plan: dict[str, Any]) -> str:
    entry(plan, "only-pricing", "pricing")["version"] = "pricing-other"
    return "only-pricing"


def _arm_moves_another_candidates_pin(plan: dict[str, Any]) -> str:
    entry(plan, "only-pricing", "pricing").update(side="before", version="pricing-before")
    entry(plan, "only-pricing", "decoy").update(side="after", version="decoy-after")
    return "only-pricing"


BREACHES = [
    _second_candidate_moved, _own_pin_not_moved, _held_version_differs, _other_keys, _keys_in_another_order, _an_entry_missing,
    _tested_pin_with_no_side, _held_pin_with_a_side, _later_arm_at_the_same_version, _later_arm_not_moved,
    _held_state_differs_in_the_later_arm, _own_arm_at_another_version,
]


@pytest.mark.parametrize("breach", BREACHES, ids=lambda f: f.__name__.strip("_"))
def test_an_arm_that_differs_from_the_arm_with_no_change_in_more_than_its_own_candidate_is_refused(breach: Any) -> None:
    """Each arm lists the same pins in the same order; the arm with no change holds each tested
    candidate's pin at ``before`` and every other with no side; the arm with every change moves
    exactly the tested candidates' pins, each to another version; a candidate's own arm moves its
    own pin to that later state and nothing else. A breach is ``pins_not_isolated`` with the arm,
    found from the plan alone."""
    plan = support.plan(held={"cache": "before"}, outside=["ledger"])
    arm = breach(plan)
    refused_everywhere(plan, "pins_not_isolated", arm)


def test_two_candidates_arms_that_move_the_same_pin_are_refused() -> None:
    """Where one candidate's arm moves the other candidate's pin and not its own, two arms move one
    pin and no arm moves the other: ``pins_not_isolated``, naming one of the two arms."""
    plan = support.plan()
    _arm_moves_another_candidates_pin(plan)
    arms = {"all-before": support.whole("run-1"), "all-after": support.whole("run-2")}
    for answer in (read_plan(plan), attribution.attribute(support.Closed(), plan=plan, arms=arms)):  # type: ignore[arg-type]
        assert isinstance(answer, Refused) and answer.reason == "pins_not_isolated"
        assert answer.detail in ("only-pricing", "only-decoy")


@pytest.mark.parametrize(("tested", "at", "arm"), [(["pricing"], 0, "all-before"), (["pricing"], 1, "all-after"), (["pricing", "decoy"], 3, "only-decoy")])
def test_a_pin_list_giving_its_arm_as_null_is_refused_with_that_arm(tested: list[str], at: int, arm: str) -> None:
    """A list that names no arm is refused with the arm it sits under, as one naming another arm is."""
    plan = support.plan(tested)
    assert plan["arms"][at]["arm"] == arm
    plan["arms"][at]["list"]["arm"] = None
    refused_everywhere(plan, "pins_not_isolated", arm)


def test_an_only_arms_pin_list_that_names_another_change_is_refused() -> None:
    """Two candidates' own arms with their pin lists the other way round: each would be read for the
    other's change. The same plan is read with the lists in their places."""
    plan = support.plan(("pricing", "decoy"))
    read_everywhere(plan)
    one, two = plan["arms"][2], plan["arms"][3]
    assert (one["arm"], two["arm"]) == ("only-pricing", "only-decoy")
    one["list"], two["list"] = two["list"], one["list"]
    refused_everywhere(plan, "pins_not_isolated", "only-pricing")


def test_an_only_arms_pin_list_that_names_its_candidate_is_read() -> None:
    plan = support.plan(("pricing", "decoy"))
    for arm in plan["arms"][2:]:
        arm["list"]["candidate"] = arm["arm"][len("only-") :]
    read_everywhere(plan)


def test_a_candidate_named_on_an_only_arms_pin_list_must_be_its_own() -> None:
    plan = support.plan(("pricing", "decoy"))
    plan["arms"][2]["list"]["candidate"] = "decoy"
    refused_everywhere(plan, "pins_not_isolated", "only-pricing")


def test_a_gate_arms_pin_list_names_no_candidate() -> None:
    plan = support.plan(("pricing", "decoy"))
    plan["arms"][1]["list"]["candidate"] = "pricing"
    refused_everywhere(plan, "pins_not_isolated", "all-after")


def test_a_pin_is_its_service_and_kind_and_its_state_is_how_side_and_version() -> None:
    """Two entries of one built image differ in their reference between the arm with no change and
    a candidate's own arm, while how they are pinned, their side and their version hold: that is
    not a breach. Nor is a route or a declared mark that differs. With one tested candidate its own
    pin is the one entry at ``before``."""
    plan = support.plan(held={"cache": "after"}, outside=["ledger"])
    for arm in ("only-pricing", "all-after", "only-decoy"):
        for item in entries(plan, arm):
            item["ref"] = f"registry.example/built-for-{arm}:{item['service']}"
            item["route"] = f"route-{arm}"
            item["declared"] = False
    assert isinstance(read_plan(plan), dict)
    one = support.plan(["pricing"], held={"cache": "before"})
    assert isinstance(read_plan(one), dict)
    entry(one, "all-after", "cache")["version"] = "cache-after"
    refused_everywhere(one, "pins_not_isolated", "all-after")


# ---------- the order of the checks ----------


def test_a_plan_with_two_defects_is_refused_with_the_earlier_word() -> None:
    """The checks run in the order of the refusals: a plan that is not well formed before its mode,
    the mode before the candidates, the candidates before the kinds, the kinds before the pins."""
    plan = support.plan()
    no_kind = [{"name": support.EVENT}]
    broken = support.changed(plan, events=no_kind)
    _own_pin_not_moved(broken)
    cases: list[tuple[dict[str, Any], str]] = [
        (support.changed(plan, interim=True, mode="bisection"), "plan_invalid"),
        (support.changed(support.plan([]), mode="bisection"), "mode_not_built"),
        (support.changed(support.plan([]), events=no_kind), "no_tested_candidate"),
        (broken, "event_kind_missing"),
        (support.changed(support.without(plan, "try"), events=no_kind), "plan_invalid"),
    ]
    for document, reason in cases:
        answer = read_plan(document)
        assert isinstance(answer, Refused) and answer.reason == reason, (reason, answer)
        again = attribution.attribute(support.Closed(), plan=document, arms={})  # type: ignore[arg-type]
        assert isinstance(again, Refused) and again.reason == reason
    pins = support.plan()
    _own_pin_not_moved(pins)
    answer = attribution.attribute(support.Closed(), plan=pins, arms={})  # type: ignore[arg-type]
    assert answer == Refused(reason="pins_not_isolated", detail="only-pricing")
    assert [REFUSALS.index(reason) for _, reason in cases[:4]] == [0, 1, 2, 3]


def test_a_gate_arm_that_did_not_end_whole_is_refused_before_the_store_is_opened() -> None:
    """``attribute`` is given how each arm ended. A gate arm that ended any other way than whole,
    or has no entry, is ``arm_not_whole`` with the arm; the arm with no change is looked at first."""
    plan = support.plan()
    whole = {"all-before": support.whole("run-1"), "all-after": support.whole("run-2")}
    for arm in ("all-before", "all-after"):
        for ended in ("stopped", "lost", "spoiled"):
            arms = {**whole, arm: {"run": "run-9", "ended": ended, "marks": []}}
            assert attribution.attribute(support.Closed(), plan=plan, arms=arms) == Refused(reason="arm_not_whole", detail=arm)  # type: ignore[arg-type]
        arms = {name: given for name, given in whole.items() if name != arm}
        assert attribution.attribute(support.Closed(), plan=plan, arms=arms) == Refused(reason="arm_not_whole", detail=arm)  # type: ignore[arg-type]
    neither = attribution.attribute(support.Closed(), plan=plan, arms={})  # type: ignore[arg-type]
    assert neither == Refused(reason="arm_not_whole", detail="all-before")


# ---------- two readings ----------

WORDS = ("worse", "safer", "trade", None)
#: Two readings of one candidate, and the word both share (None: not named).
COMBINED = {
    ("worse", "worse"): "worse", ("safer", "safer"): "safer", ("trade", "trade"): "trade",
    ("trade", "worse"): "worse", ("worse", "trade"): "worse", ("trade", "safer"): "safer", ("safer", "trade"): "safer",
    ("worse", "safer"): None, ("safer", "worse"): None,
}


@pytest.mark.parametrize(("one", "two"), list(itertools.product(WORDS, WORDS)))
def test_two_readings_name_a_candidate_only_in_a_direction_both_name(one: str | None, two: str | None) -> None:
    """Every pair of words for one candidate under two readings: it is named only in a direction
    both readings name; a rise under one and a fall under the other names nothing; both words are
    carried always; and where one reading names it and the other does not, it is not named and the
    reading that named it is the one the difference rests on."""
    reading = combine_readings(one, two)
    assert reading.words == (one, two)
    if one is None or two is None:
        assert (reading.word, reading.named) == (None, False)
        assert reading.rests_on == (None if one is two else 1 if one is not None else 2)
    else:
        assert reading.word == COMBINED[(one, two)]
        assert reading.named == (COMBINED[(one, two)] is not None) and reading.rests_on is None
