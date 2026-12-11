"""A plan the gate and the attribution cannot compute from is refused, never raised on.

``read_plan`` checks a plan before any store is opened, and ``gate`` and ``attribute`` answer a plan
they cannot judge with a ``Refused``. Each plan below once passed ``read_plan`` and then made
``gate`` raise (``ValueError`` or ``DiffError``) or read the wrong arm for a change:

- a budget of a number of stages other than one: two is a plan of stages not built
  (``mode_not_built``), none is not a plan (``plan_invalid``, ``plan_budget``);
- no event (``plan_invalid``, ``events``);
- a ``q`` outside 0 to 1 (``plan_invalid``, ``q``);
- a ``power`` outside 0 to 1, or an ``accepted_change`` of 0 or less or over 1 (``plan_invalid``,
  with the key): these did not raise, but gave a word read at a power or a change that means
  nothing;
- an event named twice, with one kind or two (``plan_invalid``, ``events``);
- a tested change named twice (``plan_invalid``, ``tested``);
- an ``only-<key>`` arm whose pin list names another arm or another change
  (``pins_not_isolated``, with the arm).

Amendment 2026-12-10 (PR-13, post-release review finding 1.3): written for 0.7.1. Amended
2026-12-11 (PB-2): the power and the accepted change are held to their ranges too.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import attribution_support as support
from attribution_support import condition, ended, whole, write_arm
from poisson_prove.attribution import REFUSALS, Refused, attribute, gate, read_plan
from poisson_prove.store import Store

Plan = dict[str, Any]


def _stages(count: int) -> Callable[[Plan], None]:
    def change(plan: Plan) -> None:
        plan["plan_budget"]["stages"] = count

    return change


def _q(value: str) -> Callable[[Plan], None]:
    def change(plan: Plan) -> None:
        plan["q"] = plan["plan_budget"]["q"] = value

    return change


def _power(value: str) -> Callable[[Plan], None]:
    def change(plan: Plan) -> None:
        plan["power"] = plan["plan_budget"]["power"] = value

    return change


def _accepted(value: str) -> Callable[[Plan], None]:
    def change(plan: Plan) -> None:
        plan["accepted_change"] = value

    return change


def _events(*kinds: str) -> Callable[[Plan], None]:
    def change(plan: Plan) -> None:
        plan["events"] = [{"name": support.EVENT, "kind": kind} for kind in kinds]

    return change


CASES: list[tuple[str, Callable[[Plan], None], Refused]] = [
    ("two stages", _stages(2), Refused(reason="mode_not_built")),
    ("no stage", _stages(0), Refused(reason="plan_invalid", detail="plan_budget")),
    ("no event", _events(), Refused(reason="plan_invalid", detail="events")),
    ("q of 0", _q("0"), Refused(reason="plan_invalid", detail="q")),
    ("q below 0", _q("-0.05"), Refused(reason="plan_invalid", detail="q")),
    ("q of 1", _q("1.0"), Refused(reason="plan_invalid", detail="q")),
    ("q above 1", _q("1.5"), Refused(reason="plan_invalid", detail="q")),
    ("power of 0", _power("0"), Refused(reason="plan_invalid", detail="power")),
    ("power below 0", _power("-1"), Refused(reason="plan_invalid", detail="power")),
    ("power of 1", _power("1.0"), Refused(reason="plan_invalid", detail="power")),
    ("power above 1", _power("1.5"), Refused(reason="plan_invalid", detail="power")),
    ("accepted change of 0", _accepted("0"), Refused(reason="plan_invalid", detail="accepted_change")),
    ("accepted change below 0", _accepted("-0.2"), Refused(reason="plan_invalid", detail="accepted_change")),
    ("accepted change above 1", _accepted("1.5"), Refused(reason="plan_invalid", detail="accepted_change")),
    ("an event twice, one kind", _events("failure", "failure"), Refused(reason="plan_invalid", detail="events")),
    ("an event twice, two kinds", _events("failure", "success"), Refused(reason="plan_invalid", detail="events")),
]


@pytest.fixture
def gate_runs(tmp_path: Path) -> tuple[Store, str, str, list[str]]:
    """Two runs of two conditions in which the gate moves under a plan of one tested change."""
    names = support.scenarios(2)
    store = Store(tmp_path / "runs")
    before = write_arm(store, 1, "all-before", [(condition(names[0]), ended(0)), (condition(names[1]), ended(8))])
    after = write_arm(store, 2, "all-after", [(condition(names[0]), ended(10)), (condition(names[1]), ended(2))])
    return store, before, after, names


def test_the_control_plan_is_read_and_its_gate_answers(gate_runs: tuple[Store, str, str, list[str]]) -> None:
    store, before, after, names = gate_runs
    plan = support.plan(["pricing"], scenario_names=names)
    assert isinstance(read_plan(plan), dict)
    assert not isinstance(gate(store, plan=plan, all_before=before, all_after=after), Refused)


@pytest.mark.parametrize(("label", "change", "refused"), CASES, ids=[c[0] for c in CASES])
def test_a_plan_the_gate_cannot_compute_from_is_refused_by_each_entry(
    label: str, change: Callable[[Plan], None], refused: Refused, gate_runs: tuple[Store, str, str, list[str]]
) -> None:
    store, before, after, names = gate_runs
    plan = support.plan(["pricing"], scenario_names=names)
    change(plan)
    assert refused.reason in REFUSALS
    assert read_plan(copy.deepcopy(plan)) == refused, label
    assert gate(store, plan=copy.deepcopy(plan), all_before=before, all_after=after) == refused, label
    arms = {"all-before": whole(before), "all-after": whole(after)}
    assert attribute(store, plan=copy.deepcopy(plan), arms=arms) == refused, label


def test_an_accepted_change_of_one_is_read() -> None:
    assert isinstance(read_plan(support.plan(accepted_change="1")), dict)


def test_a_tested_change_named_twice_is_refused_by_its_key() -> None:
    plan = support.plan(("pricing", "pricing"))
    assert read_plan(plan) == Refused(reason="plan_invalid", detail="tested")


def test_an_only_arms_pin_list_that_names_another_change_is_refused() -> None:
    plan = support.plan(("pricing", "decoy"))
    assert isinstance(read_plan(plan), dict)
    swapped = copy.deepcopy(plan)
    one, two = swapped["arms"][2], swapped["arms"][3]
    assert (one["arm"], two["arm"]) == ("only-pricing", "only-decoy")
    one["list"], two["list"] = two["list"], one["list"]
    assert read_plan(swapped) == Refused(reason="pins_not_isolated", detail="only-pricing")


def test_an_only_arms_pin_list_that_names_its_candidate_is_read() -> None:
    plan = support.plan(("pricing", "decoy"))
    for arm in plan["arms"][2:]:
        arm["list"]["candidate"] = arm["arm"][len("only-") :]
    assert isinstance(read_plan(plan), dict)


def test_a_candidate_named_on_an_only_arms_pin_list_must_be_its_own() -> None:
    plan = support.plan(("pricing", "decoy"))
    plan["arms"][2]["list"]["candidate"] = "decoy"
    assert read_plan(plan) == Refused(reason="pins_not_isolated", detail="only-pricing")


def test_a_gate_arms_pin_list_names_no_candidate() -> None:
    plan = support.plan(("pricing", "decoy"))
    plan["arms"][1]["list"]["candidate"] = "pricing"
    assert read_plan(plan) == Refused(reason="pins_not_isolated", detail="all-after")
