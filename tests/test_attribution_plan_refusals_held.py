"""Three more plans the gate and the attribution cannot judge, each refused by ``read_plan``,
``gate`` and ``attribute`` alike, never raised on and never read as another plan:

- a pin list that gives its ``arm`` as null names no arm, and is refused ``pins_not_isolated``
  with the arm it sits under, as a list naming another arm is;
- a ``q`` so small that a row's level comes out as zero (``q`` over the family's size
  underflows): refused ``plan_invalid`` with the key ``q`` once the runs are read, since a family's
  size is the runs' conditions times the events and the plan alone cannot say it. ``read_plan``
  reads such a plan; ``gate`` and ``attribute`` refuse it, for the gate's family and for the
  candidates' family;
- a candidate the plan did not test that it also tests, one named twice, one whose key is not
  text, and one held somewhere other than ``before``, ``after`` or null (outside the replay):
  refused ``plan_invalid`` with the key ``not_tested``.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import attribution_support as support
from attribution_support import condition, ended, whole, write_arm
from poisson_prove.attribution import REFUSALS, GateAnswer, Refused, attribute, gate, read_plan
from poisson_prove.store import Store

Plan = dict[str, Any]
SMALLEST = "5e-324"  # the smallest positive float: over a family of two rows it is zero


@pytest.fixture
def runs(tmp_path: Path) -> tuple[Store, str, str, list[str]]:
    """Two runs of two conditions in which the gate moves."""
    names = support.scenarios(2)
    store = Store(tmp_path / "runs")
    before = write_arm(store, 1, "all-before", [(condition(names[0]), ended(0)), (condition(names[1]), ended(8))])
    after = write_arm(store, 2, "all-after", [(condition(names[0]), ended(10)), (condition(names[1]), ended(2))])
    return store, before, after, names


def every_entry(store: Store, plan: Plan, before: str, after: str) -> tuple[Any, Any, Any]:
    arms = {"all-before": whole(before), "all-after": whole(after)}
    return (
        read_plan(copy.deepcopy(plan)),
        gate(store, plan=copy.deepcopy(plan), all_before=before, all_after=after),
        attribute(store, plan=copy.deepcopy(plan), arms=arms),
    )


# ---------- a pin list that gives its arm as null ----------


def _null_arm(at: int) -> Callable[[Plan], None]:
    def change(plan: Plan) -> None:
        plan["arms"][at]["list"]["arm"] = None

    return change


@pytest.mark.parametrize(("tested", "at", "arm"), [(["pricing"], 0, "all-before"), (["pricing"], 1, "all-after"), (["pricing", "decoy"], 3, "only-decoy")])
def test_a_pin_list_giving_its_arm_as_null_is_refused_with_that_arm(
    tested: list[str], at: int, arm: str, runs: tuple[Store, str, str, list[str]]
) -> None:
    store, before, after, names = runs
    plan = support.plan(tested, scenario_names=names)
    assert plan["arms"][at]["arm"] == arm
    _null_arm(at)(plan)
    refused = Refused(reason="pins_not_isolated", detail=arm)
    assert every_entry(store, plan, before, after) == (refused, refused, refused)


# ---------- a q whose row level is zero ----------


def test_a_q_whose_row_level_is_zero_in_the_gates_family_is_refused_once_the_runs_are_read(
    runs: tuple[Store, str, str, list[str]],
) -> None:
    store, before, after, names = runs  # the gate's family: two conditions, one event
    plan = support.plan(["pricing"], scenario_names=names, q=SMALLEST)
    read, answer, attributed = every_entry(store, plan, before, after)
    assert isinstance(read, dict)
    refused = Refused(reason="plan_invalid", detail="q")
    assert (answer, attributed) == (refused, refused)


def test_a_q_whose_row_level_is_zero_only_in_the_candidates_family_is_refused_by_the_attribution(tmp_path: Path) -> None:
    names = support.scenarios(1)  # the gate's family: one row; the candidates': two
    store = Store(tmp_path / "runs")
    before = write_arm(store, 1, "all-before", [(condition(names[0]), ended(0))])
    after = write_arm(store, 2, "all-after", [(condition(names[0]), ended(10))])
    plan = support.plan(["pricing", "decoy"], scenario_names=names, q=SMALLEST)
    read, answer, attributed = every_entry(store, plan, before, after)
    assert isinstance(read, dict)
    assert isinstance(answer, GateAnswer)
    assert attributed == Refused(reason="plan_invalid", detail="q")


def test_the_next_q_up_is_read_and_answered(runs: tuple[Store, str, str, list[str]]) -> None:
    """The control: ``q`` at twice the smallest float, over two rows, is a level above zero."""
    store, before, after, names = runs
    plan = support.plan(["pricing"], scenario_names=names, q="1e-323")
    read, answer, attributed = every_entry(store, plan, before, after)
    assert isinstance(read, dict) and not isinstance(answer, Refused) and not isinstance(attributed, Refused)


# ---------- a candidate the plan did not test ----------


def _also_tested(plan: Plan) -> None:
    plan["not_tested"][0]["candidate"] = plan["tested"][0]


def _twice(plan: Plan) -> None:
    plan["not_tested"].append(copy.deepcopy(plan["not_tested"][0]))


def _not_text(plan: Plan) -> None:
    plan["not_tested"][0]["candidate"] = 7


def _held_elsewhere(plan: Plan) -> None:
    plan["not_tested"][0]["held_at"] = "sideways"


@pytest.mark.parametrize(
    "change", [_also_tested, _twice, _not_text, _held_elsewhere], ids=["also tested", "named twice", "key not text", "held elsewhere"]
)
def test_a_candidate_not_tested_that_the_format_does_not_allow_is_refused_by_its_key(
    change: Callable[[Plan], None], runs: tuple[Store, str, str, list[str]]
) -> None:
    store, before, after, names = runs
    plan = support.plan(["pricing"], scenario_names=names, held={"cache": "before"})
    change(plan)
    refused = Refused(reason="plan_invalid", detail="not_tested")
    assert refused.reason in REFUSALS
    assert every_entry(store, plan, before, after) == (refused, refused, refused)


@pytest.mark.parametrize("held_at", ["before", "after", None])
def test_a_candidate_not_tested_held_where_the_format_allows_is_read(held_at: str | None, runs: tuple[Store, str, str, list[str]]) -> None:
    """The control: each place the format page allows is read."""
    store, before, after, names = runs
    plan = support.plan(["pricing"], scenario_names=names, held={"cache": "before"})
    plan["not_tested"][0]["held_at"] = held_at
    read, answer, attributed = every_entry(store, plan, before, after)
    assert isinstance(read, dict) and not isinstance(answer, Refused) and not isinstance(attributed, Refused)
