"""Attribution from runs in a store: how the arms are read, what is saved, what is refused and
what the caller is answered.

``gate`` reads two runs and answers whether the arm with every change applied moved against the
arm with none. ``attribute`` reads the gate again and, when it moved, each tested candidate's own
arm, saves the result as an artifact of the kind ``attribution`` and answers with its id, the gate
and one line per candidate. Every store here is written through the store's own writer by
``attribution_support``; no model, no network, no key.

The worked example is ``attribution_support``'s: two tested candidates, eight conditions, one
failure event, 24 replicates in every arm.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import attribution_support as support
from attribution_support import EVENT, OTHER, condition, ended, whole, write_arm
from conftest import skip_if_still_writable
from poisson_prove import _limits, attribution, compare, core, stats
from poisson_prove.attribution import Attributed, GateAnswer, Refused, attribute, gate, read_plan
from poisson_prove.core import _artifacts, _ops
from poisson_prove.store import EpisodeRecord, Store, StoreError, config_hash

Q = stats.DEFAULT_Q
POWER = stats.POWER
NOTHING = ("no significant change", "too small to tell")
HEX16 = re.compile(r"^[0-9a-f]{16}$")


@pytest.fixture(autouse=True)
def _a_read_record_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test keeps its own record of which runs a comparison has read."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


def root_of(store: Store) -> Path:
    return Path(store._root)


def folder_of(store: Store, identity: str) -> Path:
    return root_of(store) / ".poisson" / "artifacts" / "attribution" / identity


def saved(store: Store, answer: Any) -> dict[str, Any]:
    assert isinstance(answer, Attributed), answer
    document: dict[str, Any] = json.loads((folder_of(store, answer.id) / "attribution.json").read_text(encoding="utf-8"))
    return document


def descriptor(store: Store, answer: Any) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((folder_of(store, answer.id) / "artifact.json").read_text(encoding="utf-8"))
    return document


def run_example(tmp_path: Path, plan: Mapping[str, Any] | None = None, **more: Any) -> tuple[Store, dict[str, Any], Any]:
    store, arms = support.write_example(tmp_path / "runs", **more)
    return store, arms, attribute(store, plan=support.plan() if plan is None else plan, arms=arms)


def two_conditions() -> list[str]:
    return support.scenarios(2)


def arm(first: int, second: int, *, replicates: int = 24) -> list[tuple[dict[str, Any], list[str | None]]]:
    """An arm over two conditions: the first replicates of each end in the event."""
    one, two = two_conditions()
    return [(condition(one), ended(first, replicates)), (condition(two), ended(second, replicates))]


# ---------- the gate and the attribution agree, and a save is written once ----------


def test_the_gate_and_the_attribution_give_one_answer_and_a_second_save_writes_nothing(tmp_path: Path) -> None:
    """On the worked example: ``gate`` saves nothing; ``attribute`` reads the same gate; called
    twice it returns one id, the saved result is byte for byte the same, and the descriptor is not
    written again."""
    store, arms = support.write_example(tmp_path / "runs")
    plan = support.plan()
    first = gate(store, plan=plan, all_before=arms["all-before"]["run"], all_after=arms["all-after"]["run"])
    assert first == GateAnswer(moved=True, word="worse")
    assert not (root_of(store) / ".poisson" / "artifacts").exists()
    answer = attribute(store, plan=plan, arms=arms)
    assert isinstance(answer, Attributed) and answer.gate == first
    assert answer.candidates == (("pricing", "worse", None), ("decoy", "too small to tell", None))
    folder = folder_of(store, answer.id)
    kept = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in folder.iterdir()}
    again = attribute(store, plan=plan, arms=arms)
    assert again == answer
    assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in folder.iterdir()} == kept
    assert len(list(folder.parent.iterdir())) == 1


def test_an_attribution_is_a_saved_kind_of_its_own_with_no_table(tmp_path: Path) -> None:
    """Its folder holds the descriptor and ``attribution.json`` only; nothing is written under a
    comparison's or a check's folder; the descriptor names the kind, every arm's run in the arms'
    order, exactly five settings, the gate's word and the result's sentence, and lists
    ``attribution.json`` alone. The id is the format's sixteen hex. The core lists it by kind and id
    and returns it by its id."""
    store, arms, answer = run_example(tmp_path)
    root = root_of(store)
    assert sorted(p.relative_to(root / ".poisson" / "artifacts").as_posix() for p in (root / ".poisson" / "artifacts").rglob("*")) == [
        "attribution", f"attribution/{answer.id}", f"attribution/{answer.id}/artifact.json", f"attribution/{answer.id}/attribution.json",
    ]
    assert HEX16.match(answer.id)
    described, result = descriptor(store, answer), saved(store, answer)
    plan = support.plan()
    assert (described["format"], described["kind"], described["id"]) == ("poisson.artifact/1", "attribution", answer.id)
    assert described["inputs"]["runs"] == [arms[name]["run"] for name in ("all-before", "all-after", "only-pricing", "only-decoy")]
    assert list(described["settings"]) == list(support.SETTINGS_KEYS)
    assert described["settings"] == {
        "plan_digest": described["settings"]["plan_digest"], "events": plan["events"], "q": "0.05", "power": "0.8", "accepted_change": "0.2",
    }
    assert (described["summary"]["verdict"], described["summary"]["sentence"]) == (result["verdict"], result["sentence"]) == (
        "worse", "Replay moved with every tested change applied: worse. 1 of 2 tested changes named.")
    assert not described["summary"].get("detail")
    assert [entry["path"] for entry in described["files"]] == ["attribution.json"]
    listed = described["files"][0]
    assert (listed["role"], listed["media_type"], listed["schema"]) == ("result", "application/json", "poisson-prove.attribution/1")
    assert listed["sha256"] == hashlib.sha256((folder_of(store, answer.id) / "attribution.json").read_bytes()).hexdigest()
    assert answer.id == _artifacts.artifact_id("attribution", described["inputs"], described["settings"])
    opened = core.open_store(root)
    assert [(ref.kind, ref.id) for ref in core.artifacts(opened)] == [("attribution", answer.id)]
    assert [(ref.kind, ref.id) for ref in core.artifacts(opened, kind="attribution")] == [("attribution", answer.id)]
    assert core.artifacts(opened, kind="comparison") == []
    assert core.artifact(opened, answer.id).descriptor == described


def test_a_comparison_saved_beside_an_attribution_is_what_it_was(tmp_path: Path) -> None:
    """A comparison of the gate's two runs, saved before the attribution, has the same files and
    bytes after it, its table included; the store still lists its runs and compares them."""
    store, arms = support.write_example(tmp_path / "runs")
    root = root_of(store)
    opened = core.open_store(root)
    before, after = arms["all-before"]["run"], arms["all-after"]["run"]
    ref = core.save(opened, core.compare(opened, before, after, method="mcnemar_bh"))
    folder = root / ".poisson" / "artifacts" / "comparison" / ref.id
    kept = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert "conditions.parquet" in kept and "comparison.json" in kept
    answer = attribute(store, plan=support.plan(), arms=arms)
    assert isinstance(answer, Attributed)
    assert {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == kept
    assert not (root / ".poisson" / "artifacts" / "check").exists()
    again = core.open_store(root)
    assert core.save(again, core.compare(again, before, after, method="mcnemar_bh")).id == ref.id
    assert {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == kept
    assert len(core.runs(again)) == 4
    assert sorted((r.kind, r.id) for r in core.artifacts(again)) == sorted([("attribution", answer.id), ("comparison", ref.id)])


# ---------- what the saved result holds ----------


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_shape(result: dict[str, Any], *, several: bool) -> None:
    assert list(result) == list(support.RESULT_KEYS)
    assert result["schema"] == "poisson-prove.attribution/1" and result["verdict"] == result["gate"]["word"]
    assert (result["flag_rule"], result["verdict_rule"], result["next"]) == ("benjamini-hochberg", "holm-one-sided", [])
    assert all(_is_number(result[key]) for key in ("q", "power", "accepted_change"))
    assert isinstance(result["M_g"], int) and isinstance(result["M"], int)
    assert list(result["gate"]) == list(support.GATE_KEYS) and result["gate"]["n_tests"] == result["M_g"]
    assert list(result["candidates_family"]) == list(support.FAMILY_KEYS) and result["candidates_family"]["n_tests"] == result["M"]
    assert list(result["attempt"]) == list(support.ATTEMPT_KEYS)
    assert list(result["explained"]) == ["worse", "safer"]
    assert list(result["plan"]) == ["schema", *support.PLAN_KEYS]
    for shown in result["gate"]["rows"]:
        assert list(shown) == list(support.ROW_KEYS)
    for entry in result["candidates"]:
        assert list(entry) == list(support.ENTRY_KEYS), entry["key"]
        assert entry["status"] == ("tested" if entry["word"] is not None else "not_tested")
        assert isinstance(entry["named"], bool) and isinstance(entry["in_family"], bool) and isinstance(entry["gate_blind"], bool)
        assert entry["family"] in ("gate", "candidates", None)
        for shown in entry["rows"]:
            assert list(shown) == [*support.ROW_KEYS, *support.NAMING_KEYS]
    for shown in [*result["gate"]["rows"], *(r for e in result["candidates"] for r in e["rows"])]:
        assert shown["events_after"] == shown["events_before"] - shown["n10"] + shown["n01"]
        assert (shown["direction"] is not None) == (shown["word"] is not None) == shown["holm"]
        assert shown["direction"] in ("rise", "fall", None) and shown["word"] in ("worse", "safer", None)
        assert shown["kind"] in ("failure", "success") and shown["ci_method"] == "tango"
        assert all(isinstance(shown[key], bool) for key in ("holm", "flagged", "asked_rise", "asked_fall", "could_tell"))
        assert all(isinstance(shown[key], int) for key in ("pairs", "n01", "n10", "events_before", "events_after"))
        assert all(_is_number(shown[key]) for key in ("p", "p_rise", "p_fall", "q", "q_holm", "ci_lo", "ci_hi", "ci_level"))
        if shown["pairs"]:
            assert shown["share_before"] == shown["events_before"] / shown["pairs"]
            assert shown["share_after"] == shown["events_after"] / shown["pairs"]
            assert shown["delta"] == (shown["n01"] - shown["n10"]) / shown["pairs"]
    codes = [s["code"] for s in result["statements"]]
    assert codes == sorted(codes, key=list(attribution.STATEMENTS).index)
    for statement in result["statements"]:
        assert list(statement) == ["code", *support.STATEMENT_PARAMETERS[statement["code"]]], statement
    assert result["candidates_family"]["read"] == (result["gate"]["moved"] and several)


def test_the_saved_result_holds_every_key_in_its_order_and_needs_no_recomputation(tmp_path: Path) -> None:
    """On the worked example and on a result with one tested candidate: the keys of the result, of
    its gate, of the candidates' family, of a candidate's entry and of a row are the format's, in its
    order; a row's later count is its earlier count less the pairs that lost the event plus those
    that gained it; a direction and a word are on exactly the rows that count; the six naming keys
    are on a candidate's own rows only; the plan is the plan as read and the arms are as given."""
    store, arms, answer = run_example(tmp_path)
    result = saved(store, answer)
    check_shape(result, several=True)
    plan = support.plan()
    assert result["plan"] == attribution.read_plan(plan)
    assert result["arms"] == {name: arms[name] for name in ("all-before", "all-after", "only-pricing", "only-decoy")}
    assert list(result["arms"]) == ["all-before", "all-after", "only-pricing", "only-decoy"]
    assert (result["q"], result["power"], result["accepted_change"], result["M_g"], result["M"]) == (0.05, 0.8, 0.2, 8, 16)
    assert result["attempt"] == {"number": 1, "bound_scope": "this_attempt", "bound_across_attempts": 0.05}
    assert result["peeking"] == []
    names = support.scenarios(8)
    hashes = [row["config_hash"] for row in result["gate"]["rows"]]
    assert hashes == sorted(hashes) and [row["scenario"] for row in result["gate"]["rows"]] == names
    assert [row["config"] for row in result["gate"]["rows"]] == [condition(name) for name in names]
    assert [(r["n01"], r["n10"], r["pairs"]) for r in result["gate"]["rows"]] == [(21, 0, 24), (19, 0, 24), (3, 0, 24)] + [(0, 0, 24)] * 5
    pricing, decoy = result["candidates"]
    assert [(r["n01"], r["n10"]) for r in pricing["rows"]] == [(22, 0), (18, 0), (3, 0)] + [(0, 0)] * 5
    assert [r["config_hash"] for r in pricing["rows"]] == hashes == [r["config_hash"] for r in decoy["rows"]]
    assert (pricing["scenarios"], pricing["n_rows"], pricing["family"], pricing["held_with"]) == (names, 8, "candidates", [])
    assert pricing["rows"][0]["q_holm"] == pytest.approx(32 * 0.5**22, rel=1e-12)
    assert pricing["rows"][1]["q_holm"] == pytest.approx(31 * 0.5**18, rel=1e-12)
    assert result["gate"]["rows"][0]["q_holm"] == pytest.approx(16 * 0.5**21, rel=1e-12)
    assert result["candidates_family"]["interval_level"] == pytest.approx(0.99375)
    assert decoy["rows"][0]["naming_rise"] == pytest.approx(0.5055, abs=1e-9)

    one_store = Store(tmp_path / "one")
    one_arms = {name: whole(write_arm(one_store, i + 1, name, support.example_cells(name))) for i, name in enumerate(("all-before", "all-after"))}
    one = saved(one_store, attribute(one_store, plan=support.plan(["pricing"]), arms=one_arms))
    check_shape(one, several=False)
    assert list(one["arms"]) == ["all-before", "all-after"]
    assert not any(key in row for row in one["gate"]["rows"] for key in support.NAMING_KEYS)


def test_no_interaction_is_computed_for_two_candidates_though_four_arms_exist(tmp_path: Path) -> None:
    """With two tested candidates the four arms are every combination of the two changes. The
    result holds each candidate's own comparison and nothing computed across the two: no key at any
    depth speaks of an interaction or a factorial."""
    store, _, answer = run_example(tmp_path)
    keys = set(_keys(saved(store, answer))) | set(_keys(descriptor(store, answer)))
    assert not [key for key in keys if "interaction" in key.lower() or "factorial" in key.lower()]


def _keys(value: Any) -> Iterator[str]:
    if isinstance(value, Mapping):
        for key, inner in value.items():
            yield str(key)
            yield from _keys(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _keys(inner)


# ---------- the plan's digest, and what does not change a result ----------


def test_the_digest_is_taken_over_the_plan_as_read(tmp_path: Path) -> None:
    """The digest is the 64 hex of the SHA-256 of the canonical JSON of the plan as read (sorted
    keys, no spaces). Two plans that differ only in a key an attribution does not read, the planned
    pairs among them, give one digest, one id and the same result bytes; a plan that differs in
    what a candidate reaches gives another digest and another id."""
    store, arms = support.write_example(tmp_path / "runs")
    plan = support.plan()
    answer = attribute(store, plan=plan, arms=arms)
    read = attribution.read_plan(plan)
    canonical = json.dumps(read, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert canonical == _artifacts.canonical(read)
    digest = descriptor(store, answer)["settings"]["plan_digest"]
    assert re.fullmatch(r"[0-9a-f]{64}", digest) and digest == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    kept = (folder_of(store, answer.id) / "attribution.json").read_bytes()
    for other in (support.changed(plan, pairs=7), support.without(plan, "pairs"), support.changed(plan, written_by="another tool", pairs=1000)):
        again = attribute(store, plan=other, arms=arms)
        assert again == answer and (folder_of(store, answer.id) / "attribution.json").read_bytes() == kept
    names = plan["scenarios"]
    narrower = support.changed(plan, reaches={"pricing": names, "decoy": names[:3]})
    different = attribute(store, plan=narrower, arms=arms)
    assert isinstance(different, Attributed) and different.id != answer.id
    assert descriptor(store, different)["settings"]["plan_digest"] != digest
    assert saved(store, different)["M"] == 11


def test_the_same_episodes_written_in_another_order_give_the_same_bytes(tmp_path: Path) -> None:
    """Two stores holding the same episodes, written in opposite orders, give the same id and the
    same ``attribution.json``, byte for byte."""
    store, arms, answer = run_example(tmp_path / "one")
    other, other_arms, again = run_example(tmp_path / "two", reverse=True)
    assert arms == other_arms and isinstance(answer, Attributed) and answer == again
    assert (folder_of(store, answer.id) / "attribution.json").read_bytes() == (folder_of(other, again.id) / "attribution.json").read_bytes()


# ---------- how the arms are read ----------


def test_the_gates_counts_are_a_plain_paired_comparisons(tmp_path: Path) -> None:
    """For a pair of runs with a missing replicate, a conversation that raised, differing rows and
    a shorter horizon in the later run: each gate row's pairs, counts, two-sided p,
    Benjamini-Hochberg value and interval equal those of a plain paired comparison of the same two
    runs, and the gate moved exactly when that comparison names a direction."""
    one, two = two_conditions()
    first = list(ended(10))
    later_one: dict[int, str | None] = {k: (EVENT if k < 2 or k >= 14 else OTHER) for k in range(24)}
    later_one[3] = None
    del later_one[20]
    later_two = {k: (EVENT if k % 3 == 0 else OTHER) for k in range(24)}
    store = Store(tmp_path / "runs")
    before = write_arm(store, 1, "all-before", [(condition(one), first), (condition(two), ended(6))], t={EVENT: 4.0, OTHER: 1.0})
    after = write_arm(store, 2, "all-after", [(condition(one), later_one), (condition(two), later_two)], horizon=5.0)
    plan = support.plan(["pricing"], scenario_names=[one, two])
    answer = attribute(store, plan=plan, arms={"all-before": whole(before), "all-after": whole(after)})
    result = saved(store, answer)
    plain = compare.diff(root_of(store), before, after, method="mcnemar_bh").to_json()
    cells = {cell["config_hash"]: cell for cell in plain["by_event"][EVENT]["cells"]}
    assert len(result["gate"]["rows"]) == len(cells) == 2
    for shown in result["gate"]["rows"]:
        cell = cells[shown["config_hash"]]
        assert (shown["pairs"], shown["n01"], shown["n10"]) == (cell["pairs"], cell["n01"], cell["n10"])
        assert shown["p"] == pytest.approx(cell["p"], rel=1e-12) and shown["q"] == pytest.approx(cell["q"], rel=1e-12)
        assert (shown["ci_lo"], shown["ci_hi"]) == pytest.approx((cell["ci_lo"], cell["ci_hi"]), rel=1e-12)
        assert shown["ci_level"] == pytest.approx(cell["ci_level"]) and shown["config"] == cell["config"]
        assert (shown["mde_rise"], shown["mde_fall"]) == (cell["mde_rise"], cell["mde_fall"])
    assert [r["pairs"] for r in result["gate"]["rows"]] == [22, 24] or [r["pairs"] for r in result["gate"]["rows"]] == [24, 22]
    assert result["gate"]["moved"] == (plain["verdict"] in ("worse", "safer", "trade"))
    # Amended 2026-12-08 (ruling of 2026-12-04 19:26; HS-1): a comparison's verdict rule is the gate's, ``holm-one-sided``; it was ``holm``.
    assert (result["flag_rule"], plain["flag_rule"], plain["verdict_rule"]) == ("benjamini-hochberg", "benjamini-hochberg", "holm-one-sided")


def test_each_comparison_is_cut_at_its_own_two_arms_horizon(tmp_path: Path) -> None:
    """All-before ends six replicates of one condition in the event late, at 8 of its 10 steps. The
    arm with every change ran 5 steps, so the gate is cut at 5 and counts none of them; the
    candidate's own arm ran 10, so its row counts all six. One condition's earlier count differs
    between the two. The naming limit is worked out at the gate's horizon, from no event, and comes
    out below the limit of the row's own test, from six: the row shows its own limit in its place,
    for it cannot name a change its own test cannot catch."""
    one, two = two_conditions()
    store = Store(tmp_path / "runs")
    before = write_arm(store, 1, "all-before", arm(6, 0), t={EVENT: 8.0, OTHER: 1.0})
    after = write_arm(store, 2, "all-after", arm(24, 0), horizon=5.0)
    own = write_arm(store, 3, "only-pricing", arm(24, 0))
    quiet = write_arm(store, 4, "only-decoy", arm(6, 0), t={EVENT: 8.0, OTHER: 1.0})
    arms = {"all-before": whole(before), "all-after": whole(after), "only-pricing": whole(own), "only-decoy": whole(quiet)}
    result = saved(store, attribute(store, plan=support.plan(scenario_names=[one, two]), arms=arms))
    gate_row = result["gate"]["rows"][0]
    own_row = result["candidates"][0]["rows"][0]
    assert gate_row["config_hash"] == own_row["config_hash"]
    assert (gate_row["events_before"], gate_row["n01"], gate_row["n10"], gate_row["pairs"]) == (0, 24, 0, 24)
    assert (own_row["events_before"], own_row["n01"], own_row["n10"], own_row["pairs"]) == (6, 18, 0, 24)
    assert (own_row["naming_pairs"], own_row["naming_events_before"]) == (24, 0)
    assert result["candidates"][1]["rows"][0]["events_before"] == 6
    assert (result["gate"]["moved"], result["M_g"], result["M"]) == (True, 2, 4)
    alone = _limits.naming_limits(0, 24, Q / 4, Q / 2, POWER).rise.value
    row_limit = _limits.paired_limits(6, 24, Q / 4, POWER).rise.value
    assert alone is not None and row_limit is not None and alone < row_limit
    for entry in result["candidates"]:
        shown = entry["rows"][0]
        assert (shown["mde_rise"], shown["naming_rise"], shown["naming_rise_note"]) == (row_limit, row_limit, None)


def test_an_errored_conversation_is_in_no_pair_and_a_condition_with_no_matched_pair_is_a_row(tmp_path: Path) -> None:
    """A conversation whose rollout raised is dropped from its arm, so its replicate is in no pair.
    A condition whose replicates do not overlap between the two arms is a row all the same: no
    pairs, every p-value 1, no limit either way with the note ``no matched pairs``, an interval of -1
    to 1, and it could not tell. Nothing is refused."""
    one, two = two_conditions()
    store = Store(tmp_path / "runs")
    raised: list[str | None] = list(ended(20))
    raised[3] = None
    before = write_arm(store, 1, "all-before", [(condition(one), ended(0)), (condition(two), dict(enumerate(ended(0, 12))))])
    after = write_arm(store, 2, "all-after", [(condition(one), raised), (condition(two), {k: OTHER for k in range(12, 24)})])
    plan = support.plan(["pricing"], scenario_names=[one, two])
    answer = gate(store, plan=plan, all_before=before, all_after=after)
    assert answer == GateAnswer(moved=True, word="worse")
    result = saved(store, attribute(store, plan=plan, arms={"all-before": whole(before), "all-after": whole(after)}))
    first, second = result["gate"]["rows"]
    assert (first["pairs"], first["n01"], first["n10"], first["events_before"]) == (23, 19, 0, 0)
    assert (second["pairs"], second["n01"], second["n10"], second["events_before"], second["events_after"]) == (0, 0, 0, 0, 0)
    assert (second["p"], second["p_rise"], second["p_fall"], second["q_holm"], second["holm"]) == (1.0, 1.0, 1.0, 1.0, False)
    assert (second["mde_rise"], second["mde_fall"]) == (None, None)
    assert (second["mde_rise_note"], second["mde_fall_note"]) == ("no matched pairs", "no matched pairs") == (_limits.NO_MATCHED_PAIRS,) * 2
    assert (second["ci_lo"], second["ci_hi"], second["could_tell"]) == (-1.0, 1.0, False)
    assert (second["share_before"], second["share_after"], second["delta"]) == (None, None, None)


def test_the_naming_limit_is_computed_on_the_replicates_matched_in_all_three_arms(tmp_path: Path) -> None:
    """In one condition of 24 replicates the candidate's own arm lacks replicate 5 and the arm with
    every change lacks replicate 9. The candidate's row has 23 pairs; its naming limit is computed
    on the 22 replicates in all three arms, at all-before's count over those, and the row says so.
    With no replicate missing the naming limit's pairs and count are the row's own, on every row."""
    one, two = two_conditions()
    store = Store(tmp_path / "runs")
    earlier = {k: (EVENT if k in (0, 5) else OTHER) for k in range(24)}
    before = write_arm(store, 1, "all-before", [(condition(one), earlier), (condition(two), ended(0))])
    after = write_arm(store, 2, "all-after", [(condition(one), {k: v for k, v in earlier.items() if k != 9}), (condition(two), ended(24))])
    own = write_arm(store, 3, "only-pricing", [(condition(one), {k: v for k, v in earlier.items() if k != 5}), (condition(two), ended(24))])
    other = write_arm(store, 4, "only-decoy", [(condition(one), earlier), (condition(two), ended(0))])
    arms = {"all-before": whole(before), "all-after": whole(after), "only-pricing": whole(own), "only-decoy": whole(other)}
    result = saved(store, attribute(store, plan=support.plan(scenario_names=[one, two]), arms=arms))
    assert result["gate"]["moved"] is True and (result["M_g"], result["M"]) == (2, 4)
    shown = result["candidates"][0]["rows"][0]
    assert (shown["pairs"], shown["events_before"], shown["naming_pairs"], shown["naming_events_before"]) == (23, 1, 22, 1)
    assert result["gate"]["rows"][0]["pairs"] == 23 and result["gate"]["rows"][0]["events_before"] == 2
    naming = _limits.naming_limits(1, 22, Q / 4, Q / 2, POWER)
    row_limit = _limits.paired_limits(1, 23, Q / 4, POWER)
    assert naming.rise.value >= row_limit.rise.value
    assert (shown["naming_rise"], shown["mde_rise"]) == (naming.rise.value, row_limit.rise.value)
    other_row = result["candidates"][1]["rows"][0]
    assert other_row["config_hash"] == shown["config_hash"]
    assert (other_row["pairs"], other_row["naming_pairs"], other_row["naming_events_before"]) == (24, 23, 2)
    for entry in result["candidates"]:
        assert (entry["rows"][1]["pairs"], entry["rows"][1]["naming_pairs"], entry["rows"][1]["naming_events_before"]) == (24, 24, 0)
    whole_store, _, answer = run_example(tmp_path / "whole")
    for entry in saved(whole_store, answer)["candidates"]:
        for row in entry["rows"]:
            assert (row["naming_pairs"], row["naming_events_before"]) == (row["pairs"], row["events_before"])


def test_a_candidates_row_shows_its_own_missing_limit_where_the_last_arm_lost_the_event(tmp_path: Path) -> None:
    """Six of 24 replicates end in the event in all-before, and those six are errors in all-after.
    The replicates in all three arms hold no event, so the naming pairs have no room for a fall. The
    row's own 24 pairs have room for one of 0.25 and its test catches none: the row says that, was
    asked the fall, and could not tell."""
    one, two = two_conditions()
    store = Store(tmp_path / "runs")
    before = [(condition(one), ended(6)), (condition(two), ended(0))]
    after = [(condition(one), [None] * 6 + [OTHER] * 18), (condition(two), ended(20))]
    own = [(condition(one), ended(6)), (condition(two), ended(20))]
    written = {"all-before": before, "all-after": after, "only-pricing": own, "only-decoy": before}
    arms = {name: whole(write_arm(store, i, name, cells)) for i, (name, cells) in enumerate(written.items(), start=1)}
    result = saved(store, attribute(store, plan=support.plan(scenario_names=[one, two]), arms=arms))
    assert result["gate"]["moved"] is True
    for entry in result["candidates"]:
        shown = next(r for r in entry["rows"] if r["scenario"] == one)
        assert (shown["pairs"], shown["events_before"], shown["naming_pairs"], shown["naming_events_before"]) == (24, 6, 18, 0)
        assert (shown["mde_fall"], shown["mde_fall_note"]) == (None, _limits.NONE_DETECTABLE)
        assert (shown["naming_fall"], shown["naming_fall_note"]) == (None, _limits.NONE_DETECTABLE)
        assert (shown["asked_fall"], shown["could_tell"]) == (True, False)


def test_a_candidate_has_rows_only_for_the_conditions_it_reaches(tmp_path: Path) -> None:
    """Three tested candidates reaching 8, 3 and 1 of the 8 conditions, one event: the family is
    twelve rows, and each candidate's rows are the conditions of its scenarios, in the gate's order."""
    names = support.scenarios(8)
    plan = support.plan(["pricing", "decoy", "third"], reaches={"decoy": [names[1], names[4], names[6]], "third": [names[7]]})
    store, arms = support.write_example(tmp_path / "runs")
    arms["only-third"] = whole(write_arm(store, 9, "only-third", support.example_cells("only-decoy")))
    result = saved(store, attribute(store, plan=plan, arms=arms))
    assert (result["M_g"], result["M"], result["candidates_family"]["n_tests"]) == (8, 12, 12)
    assert [(e["n_rows"], len(e["rows"])) for e in result["candidates"]] == [(8, 8), (3, 3), (1, 1)]
    assert [r["scenario"] for r in result["candidates"][1]["rows"]] == [names[1], names[4], names[6]]
    assert result["candidates"][1]["scenarios"] == [names[1], names[4], names[6]]
    assert [r["scenario"] for r in result["candidates"][2]["rows"]] == [names[7]]
    assert result["candidates"][0]["rows"][0]["q_holm"] == pytest.approx(24 * 0.5**22, rel=1e-12)


def test_a_condition_outside_the_plans_scenarios_is_not_a_row_and_two_conditions_of_one_scenario_are_two(tmp_path: Path) -> None:
    """A condition is one hash; its scenario is its value on the plan's scenario axis. A condition
    of either arm whose scenario the plan does not hold is no row and no refusal; two conditions of
    one scenario are two rows, and a candidate that reaches the scenario has both."""
    one, two = two_conditions()
    extra = (condition("elsewhere"), ended(24))
    twice = [(condition(one, level=1), ended(0)), (condition(one, level=2), ended(0)), (condition(two, level=1), ended(0))]
    later = [(condition(one, level=1), ended(24)), (condition(one, level=2), ended(24)), (condition(two, level=1), ended(0))]
    store = Store(tmp_path / "runs")
    arms = {
        "all-before": whole(write_arm(store, 1, "all-before", [*twice, (condition("elsewhere", level=1), ended(0))])),
        "all-after": whole(write_arm(store, 2, "all-after", [*later, (condition("other", level=1), extra[1])])),
        "only-pricing": whole(write_arm(store, 3, "only-pricing", later)),
        "only-decoy": whole(write_arm(store, 4, "only-decoy", twice)),
    }
    plan = support.plan(scenario_names=[one, two], reaches={"decoy": [one]})
    result = saved(store, attribute(store, plan=plan, arms=arms))
    assert (result["M_g"], result["M"]) == (3, 5)
    assert sorted(r["scenario"] for r in result["gate"]["rows"]) == sorted([one, one, two])
    assert [r["scenario"] for r in result["candidates"][1]["rows"]] == [one, one]
    assert [r["config_hash"] for r in result["gate"]["rows"]] == sorted(r["config_hash"] for r in result["gate"]["rows"])


@pytest.mark.parametrize(("accepted", "word", "limit"), [("0.5", "too small to tell", None), ("0.6", "no significant change", 0.5055)])
def test_the_plans_accepted_change_decides_what_a_quiet_candidate_reads(tmp_path: Path, accepted: str, word: str, limit: float | None) -> None:
    """The worked example under a plan that accepts another change: at 24 pairs the decoy could have
    been named from a rise of 0.5055, so it reads ``too small to tell`` when 0.5 is accepted and ``no
    significant change``, with that limit, when 0.6 is. The answer, the saved entry, its rows and its
    statement say so, and the result carries the accepted change it was read at."""
    store, _, answer = run_example(tmp_path, support.plan(accepted_change=accepted))
    assert answer.candidates == (("pricing", "worse", None), ("decoy", word, None))
    result = saved(store, answer)
    assert (result["accepted_change"], result["plan"]["accepted_change"]) == (float(accepted), accepted)
    entry = result["candidates"][1]
    wanted = None if limit is None else pytest.approx(limit, abs=1e-9)
    assert (entry["key"], entry["word"], entry["verdict_limit"]) == ("decoy", word, wanted)
    assert [(r["asked_rise"], r["asked_fall"], r["could_tell"]) for r in entry["rows"]] == [(True, False, limit is not None)] * 8
    assert {"code": "not_named", "candidate": "decoy", "word": word, "limit": wanted} in result["statements"]


def test_two_events_are_two_rows_a_condition_in_the_plans_order(tmp_path: Path) -> None:
    """With two events, a failure and a success, each condition has two rows, the events in the
    plan's order; a rise of the success reads ``safer`` and the families count both events."""
    one, two = two_conditions()
    events = (("passed", "success"), (EVENT, "failure"))
    plan = support.plan(scenario_names=[one, two], events=events)

    def cells(first: str, second: str) -> list[tuple[dict[str, Any], list[str | None]]]:
        return [(condition(one), [first] * 24), (condition(two), [second] * 24)]

    store = Store(tmp_path / "runs")
    declared = {"failures": (EVENT,), "successes": ("passed",)}
    arms = {
        "all-before": whole(write_arm(store, 1, "all-before", cells(OTHER, OTHER), **declared)),
        "all-after": whole(write_arm(store, 2, "all-after", cells("passed", EVENT), **declared)),
        "only-pricing": whole(write_arm(store, 3, "only-pricing", cells("passed", OTHER), **declared)),
        "only-decoy": whole(write_arm(store, 4, "only-decoy", cells(OTHER, EVENT), **declared)),
    }
    answer = attribute(store, plan=plan, arms=arms)
    result = saved(store, answer)
    assert (result["M_g"], result["M"], result["verdict"]) == (4, 8, "trade")
    assert [(r["event"], r["kind"]) for r in result["gate"]["rows"]] == [("passed", "success"), (EVENT, "failure")] * 2
    assert [r["word"] for r in result["gate"]["rows"]] == ["safer", None, None, "worse"]
    assert answer.candidates == (("pricing", "safer", None), ("decoy", "worse", None))
    assert result["explained"] == {"worse": {"explained": True, "by": ["decoy"]}, "safer": {"explained": True, "by": ["pricing"]}}
    assert result["sentence"] == "Replay moved with every tested change applied: trade. 2 of 2 tested changes named."


# ---------- one tested candidate ----------


@pytest.mark.parametrize("moved", [True, False])
def test_with_one_tested_candidate_the_gate_is_its_test(tmp_path: Path, moved: bool) -> None:
    """One tested candidate that reaches 3 of the 8 scenarios, one event: both families are the
    gate's eight rows, there is no candidates' family to read, the candidate's entry has the gate
    for its family and no rows of its own, and its word is the gate's whether the gate moved or
    not."""
    names = support.scenarios(8)
    plan = support.plan(["pricing"], reaches={"pricing": names[:3]})
    store = Store(tmp_path / "runs")
    arms = {
        "all-before": whole(write_arm(store, 1, "all-before", support.example_cells("all-before"))),
        "all-after": whole(write_arm(store, 2, "all-after", support.example_cells("all-after" if moved else "all-before"))),
    }
    answer = attribute(store, plan=plan, arms=arms)
    result = saved(store, answer)
    word = "worse" if moved else "too small to tell"
    assert answer.gate == GateAnswer(moved=moved, word=word) and answer.candidates == (("pricing", word, None),)
    assert (result["M_g"], result["M"]) == (8, 8)
    assert result["candidates_family"] == {"n_tests": 8, "read": False, "n_flagged": 0, "n_flagged_only": 0, "interval_level": None}
    (entry,) = result["candidates"]
    assert (entry["key"], entry["status"], entry["in_family"], entry["reason"], entry["word"]) == ("pricing", "tested", True, None, word)
    assert (entry["named"], entry["family"], entry["n_rows"], entry["rows"], entry["scenarios"]) == (moved, "gate", 8, [], names[:3])
    assert entry["verdict_limit"] == result["gate"]["verdict_limit"]
    statements = result["statements"]
    assert {"code": "one_candidate", "candidate": "pricing"} in statements
    assert {"code": "limits_are_estimates"} in statements and "no_offset_assumed" not in [s["code"] for s in statements]
    if moved:
        assert {"code": "named", "candidate": "pricing", "word": "worse"} in statements
        assert {"code": "direction_explained", "direction": "worse", "by": ["pricing"]} in statements
        assert result["explained"] == {"worse": {"explained": True, "by": ["pricing"]}, "safer": None}
        assert result["sentence"] == "Replay moved with the one tested change applied: worse."
        assert "nothing_blamed" not in [s["code"] for s in statements]
    else:
        assert statements[0] == {"code": "gate_not_moved", "word": word}
        assert {"code": "nothing_blamed", "direction": None} in statements
        assert "named" not in [s["code"] for s in statements]
        assert result["sentence"] == "Replay was too small to tell whether the tested changes moved the agent. Nothing is blamed."


def test_a_gate_with_no_failure_on_either_side_is_answered_and_saved(tmp_path: Path) -> None:
    """Eight conditions, one event, no replicate with the event in either arm, 72 replicates: the
    gate does not refuse. It reads ``no significant change`` with its limit of 0.1544, the sentence
    says nothing is blamed, and with two tested candidates each is answered ``gate_not_moved``."""
    names = support.scenarios(8)
    quiet = [(condition(name), ended(0, 72)) for name in names]
    store = Store(tmp_path / "runs")
    before, after = write_arm(store, 1, "all-before", quiet), write_arm(store, 2, "all-after", quiet)
    plan = support.plan()
    assert gate(store, plan=plan, all_before=before, all_after=after) == GateAnswer(moved=False, word="no significant change")
    answer = attribute(store, plan=plan, arms={"all-before": whole(before), "all-after": whole(after)})
    result = saved(store, answer)
    assert answer.candidates == (("pricing", None, "gate_not_moved"), ("decoy", None, "gate_not_moved"))
    assert result["gate"]["verdict_limit"] == pytest.approx(0.1544, abs=1e-9)
    assert result["sentence"] == "Replay showed no significant change with every tested change applied. Nothing is blamed."
    assert result["statements"] == [
        {"code": "gate_not_moved", "word": "no significant change"},
        {"code": "nothing_blamed", "direction": None},
        {"code": "not_tested", "candidate": "pricing", "reason": "gate_not_moved"},
        {"code": "not_tested", "candidate": "decoy", "reason": "gate_not_moved"},
        {"code": "limits_are_estimates"},
    ]
    assert result["candidates_family"] == {"n_tests": 16, "read": False, "n_flagged": 0, "n_flagged_only": 0, "interval_level": None}
    for entry in result["candidates"]:
        assert (entry["status"], entry["in_family"], entry["word"], entry["named"], entry["family"], entry["rows"], entry["n_rows"]) == (
            "not_tested", True, None, False, None, [], 8)
    assert descriptor(store, answer)["inputs"]["runs"] == [before, after]
    assert list(result["arms"]) == ["all-before", "all-after"]


# ---------- a tested candidate with no word ----------


@pytest.mark.parametrize("ending", ["lost", "stopped", "spoiled", None])
def test_a_tested_candidate_whose_arm_did_not_end_whole_stays_in_the_family(tmp_path: Path, ending: str | None) -> None:
    """The worked example with the decoy's arm lost, stopped or spoiled, or never run: the family
    stays at sixteen rows, the pricing rows' Holm values are unchanged (7.629e-6 and 1.183e-4), and
    the decoy is in the family with its eight rows, none shown, not tested, answered with the word
    its arm ended by (or with no reason when its arm never ran). The rows shown keep the level of
    sixteen rows in their limits and their intervals."""
    store, arms = support.write_example(tmp_path / "runs")
    if ending is None:
        del arms["only-decoy"]
    else:
        arms["only-decoy"] = {"run": arms["only-decoy"]["run"], "ended": ending, "marks": ["a mark"]}
    answer = attribute(store, plan=support.plan(), arms=arms)
    result = saved(store, answer)
    assert answer.candidates == (("pricing", "worse", None), ("decoy", None, ending))
    assert (result["M"], result["candidates_family"]["n_tests"], result["candidates_family"]["read"]) == (16, 16, True)
    pricing, decoy = result["candidates"]
    assert pricing["rows"][0]["q_holm"] == pytest.approx(32 * 0.5**22, rel=1e-12)
    assert pricing["rows"][1]["q_holm"] == pytest.approx(31 * 0.5**18, rel=1e-12)
    assert result["candidates_family"]["interval_level"] == pytest.approx(1 - result["q"] * 2 / 16)
    for shown in pricing["rows"]:
        assert shown["ci_level"] == pytest.approx(1 - result["q"] * 2 / 16)
        sixteen = _limits.paired_limits(shown["events_before"], shown["pairs"], result["q"] / 16, POWER)
        assert (shown["mde_rise"], shown["mde_fall"]) == (sixteen.rise.value, sixteen.fall.value)
    assert (decoy["status"], decoy["in_family"], decoy["n_rows"], decoy["rows"], decoy["word"], decoy["reason"]) == (
        "not_tested", True, 8, [], None, ending)
    assert (decoy["named"], decoy["family"], decoy["verdict_limit"]) == (False, None, None)
    assert {"code": "not_tested", "candidate": "decoy", "reason": ending} in result["statements"]
    assert "not_named" not in [s["code"] for s in result["statements"]]
    assert result["sentence"] == "Replay moved with every tested change applied: worse. 1 of 2 tested changes named."
    wanted = ["all-before", "all-after", "only-pricing"] + ([] if ending is None else ["only-decoy"])
    assert list(result["arms"]) == wanted and result["arms"] == {name: arms[name] for name in wanted}
    assert descriptor(store, answer)["inputs"]["runs"] == [arms[name]["run"] for name in wanted]


def test_an_unexplained_direction_lists_the_candidates_with_no_word(tmp_path: Path) -> None:
    """The gate moved, the one candidate whose rows were read has no counting row and the other's
    arm was lost: no single change explained the direction, nothing is blamed for it, and the
    statement lists the candidate with no word as an explanation that was not tested."""
    store, arms = support.write_example(tmp_path / "runs")
    arms["only-pricing"] = {"run": arms["only-pricing"]["run"], "ended": "lost", "marks": []}
    answer = attribute(store, plan=support.plan(), arms=arms)
    result = saved(store, answer)
    assert answer.candidates == (("pricing", None, "lost"), ("decoy", "too small to tell", None))
    assert result["explained"] == {"worse": {"explained": False, "by": []}, "safer": None}
    assert result["statements"] == [
        {"code": "not_named", "candidate": "decoy", "word": "too small to tell", "limit": None},
        {"code": "no_single_change_explained", "direction": "worse", "not_tested": ["pricing"]},
        {"code": "nothing_blamed", "direction": "worse"},
        {"code": "not_tested", "candidate": "pricing", "reason": "lost"},
        {"code": "limits_are_estimates"},
        {"code": "no_offset_assumed"},
    ]
    assert result["sentence"] == "Replay moved with every tested change applied: worse. No single change explained it."


# ---------- candidates the plan did not test ----------


def test_a_candidate_the_plan_did_not_test_is_in_the_result_with_its_state_and_outside_the_family(tmp_path: Path) -> None:
    """A plan with one candidate held at ``before``, one held at ``after`` and one that runs outside
    the replay: each is in the result as not tested with the plan's reason, has no row and is not in
    the family; its entry carries the state it was held at (none for the one outside) and whether
    the gate is blind to it; every candidate with a word carries every such candidate and its state;
    and the statements say each of these."""
    plan = support.plan(held={"cache": "before", "queue": "after"}, outside=["ledger"])
    store, arms, answer = run_example(tmp_path, plan)
    result = saved(store, answer)
    assert answer.candidates == (
        ("pricing", "worse", None), ("decoy", "too small to tell", None),
        ("cache", None, "not_pinnable"), ("queue", None, "not_pinnable"), ("ledger", None, "not_runnable"),
    )
    assert (result["M_g"], result["M"]) == (8, 16)
    held_with = [{"candidate": "cache", "held_at": "before"}, {"candidate": "queue", "held_at": "after"}, {"candidate": "ledger", "held_at": None}]
    by_key = {entry["key"]: entry for entry in result["candidates"]}
    assert list(by_key) == ["pricing", "decoy", "cache", "queue", "ledger"]
    for key in ("pricing", "decoy"):
        assert by_key[key]["held_with"] == held_with and by_key[key]["held_at"] is None and by_key[key]["gate_blind"] is False
    for key, state, blind, reason in (("cache", "before", True, "not_pinnable"), ("queue", "after", True, "not_pinnable"), ("ledger", None, False, "not_runnable")):
        entry = by_key[key]
        assert (entry["status"], entry["in_family"], entry["reason"], entry["word"], entry["named"], entry["family"]) == (
            "not_tested", False, reason, None, False, None)
        assert (entry["scenarios"], entry["n_rows"], entry["rows"], entry["verdict_limit"], entry["held_with"]) == ([], 0, [], None, [])
        assert (entry["held_at"], entry["gate_blind"]) == (state, blind)
    assert result["statements"] == [
        {"code": "named", "candidate": "pricing", "word": "worse"},
        {"code": "not_named", "candidate": "decoy", "word": "too small to tell", "limit": None},
        {"code": "direction_explained", "direction": "worse", "by": ["pricing"]},
        {"code": "not_tested", "candidate": "cache", "reason": "not_pinnable"},
        {"code": "not_tested", "candidate": "queue", "reason": "not_pinnable"},
        {"code": "not_tested", "candidate": "ledger", "reason": "not_runnable"},
        {"code": "held", "candidate": "cache", "state": "before"},
        {"code": "held", "candidate": "queue", "state": "after"},
        {"code": "measured_with_held", "candidate": "pricing", "held": "cache", "state": "before"},
        {"code": "measured_with_held", "candidate": "pricing", "held": "queue", "state": "after"},
        {"code": "measured_with_held", "candidate": "pricing", "held": "ledger", "state": None},
        {"code": "measured_with_held", "candidate": "decoy", "held": "cache", "state": "before"},
        {"code": "measured_with_held", "candidate": "decoy", "held": "queue", "state": "after"},
        {"code": "measured_with_held", "candidate": "decoy", "held": "ledger", "state": None},
        {"code": "gate_blind", "candidate": "cache", "state": "before"},
        {"code": "gate_blind", "candidate": "queue", "state": "after"},
        {"code": "limits_are_estimates"},
        {"code": "no_offset_assumed"},
    ]


def test_an_unexplained_direction_names_a_held_candidate_as_not_tested(tmp_path: Path) -> None:
    """With a candidate held and the tested candidates' rows not counting, the direction is not
    explained and the held candidate is among the explanations that were not tested."""
    plan = support.plan(held={"cache": "before"})
    store, arms = support.write_example(tmp_path / "runs")
    arms["only-pricing"] = whole(write_arm(store, 9, "quiet", support.example_cells("only-decoy")))
    result = saved(store, attribute(store, plan=plan, arms=arms))
    assert {"code": "no_single_change_explained", "direction": "worse", "not_tested": ["cache"]} in result["statements"]
    assert {"code": "nothing_blamed", "direction": "worse"} in result["statements"]


# ---------- what the caller is answered ----------


def test_the_caller_is_answered_one_line_per_candidate_the_tested_first(tmp_path: Path) -> None:
    """With two tested candidates and a gate that did not move, no tested candidate has a word:
    each is ``gate_not_moved``, whether or not an arm of its own is given; the candidates the plan
    did not test follow, in the plan's order, each with the plan's reason."""
    plan = support.plan(held={"cache": "after"}, outside=["ledger"])
    store = Store(tmp_path / "runs")
    quiet = support.example_cells("all-before")
    arms = {name: whole(write_arm(store, i + 1, name, quiet)) for i, name in enumerate(("all-before", "all-after", "only-pricing"))}
    for given in (arms, {name: arms[name] for name in ("all-before", "all-after")}):
        answer = attribute(store, plan=plan, arms=given)
        assert isinstance(answer, Attributed) and answer.gate == GateAnswer(moved=False, word="too small to tell")
        assert answer.candidates == (
            ("pricing", None, "gate_not_moved"), ("decoy", None, "gate_not_moved"), ("cache", None, "not_pinnable"), ("ledger", None, "not_runnable"),
        )
        assert all(entry["rows"] == [] for entry in saved(store, answer)["candidates"])
        assert "held_with" in saved(store, answer)["candidates"][0]


# ---------- attempts ----------


def test_a_second_attempt_says_its_bound_covers_this_attempt_alone(tmp_path: Path) -> None:
    """Attempt 2 at a level of 0.05 with no sequence declared: the result carries the attempt's
    number, that the bound is this attempt's, that two attempts carry up to 0.10, and the statement
    ``attempt``; the levels are computed from 0.05 as on a first attempt, which carries no such
    statement."""
    store, arms, first = run_example(tmp_path)
    second = attribute(store, plan=support.plan(attempt=2), arms=arms)
    assert isinstance(second, Attributed) and second.id != first.id
    one, two = saved(store, first), saved(store, second)
    assert two["attempt"] == {"number": 2, "bound_scope": "this_attempt", "bound_across_attempts": pytest.approx(0.10)}
    (statement,) = [s for s in two["statements"] if s["code"] == "attempt"]
    assert (statement["number"], statement["across"]) == (2, pytest.approx(0.10))
    assert list(statement) == ["code", "number", "bound", "across"] and isinstance(statement["bound"], float)
    assert "sequence" not in [s["code"] for s in two["statements"]]
    assert not [s for s in one["statements"] if s["code"] in ("attempt", "sequence")]
    assert two["q"] == one["q"] == 0.05
    assert [r["q_holm"] for r in two["gate"]["rows"]] == [r["q_holm"] for r in one["gate"]["rows"]]
    assert [r["mde_rise"] for r in two["gate"]["rows"]] == [r["mde_rise"] for r in one["gate"]["rows"]]


def test_a_declared_sequence_of_attempts_is_tested_at_the_level_split_over_it(tmp_path: Path) -> None:
    """Attempt 2 of a sequence of three declared before the first: every level is computed from
    ``0.05 / 3``, the bound is the sequence's 0.05, and the result carries the statement
    ``sequence`` and no ``attempt``."""
    store, arms = support.write_example(tmp_path / "runs")
    result = saved(store, attribute(store, plan=support.plan(attempt=2, attempts_planned=3), arms=arms))
    level = 0.05 / 3
    assert result["q"] == pytest.approx(level, rel=1e-12) and result["power"] == 0.8
    assert result["attempt"] == {"number": 2, "bound_scope": "sequence", "bound_across_attempts": 0.05}
    (statement,) = [s for s in result["statements"] if s["code"] == "sequence"]
    assert statement == {"code": "sequence", "attempts_planned": 3, "level": pytest.approx(level, rel=1e-12)}
    assert "attempt" not in [s["code"] for s in result["statements"]]
    assert result["gate"]["rows"][0]["mde_rise"] == _limits.paired_limits(0, 24, result["q"] / 8, POWER).rise.value
    assert result["gate"]["rows"][0]["mde_rise"] > _limits.paired_limits(0, 24, Q / 8, POWER).rise.value
    assert result["gate"]["interval_level"] == pytest.approx(1 - level * 2 / 8)
    assert result["candidates"][1]["rows"][0]["naming_rise"] == max(
        _limits.naming_limits(0, 24, result["q"] / 16, result["q"] / 8, POWER).rise.value, result["candidates"][1]["rows"][0]["mde_rise"])
    first = saved(store, attribute(store, plan=support.plan(attempt=1, attempts_planned=3), arms=arms))
    assert first["attempt"] == {"number": 1, "bound_scope": "sequence", "bound_across_attempts": 0.05}
    assert [s for s in first["statements"] if s["code"] == "sequence"] == [statement]


# ---------- peeking, and the record of what was read ----------


def test_planned_comparisons_against_the_one_earlier_arm_are_not_peeking(tmp_path: Path) -> None:
    """An attribution of four whole arms marks nothing, though the arm with no change is read once
    per comparison, and so does the same attribution computed again. An arm that a resume added to
    after a comparison read it is listed, and so is an arm that is partial."""
    store, arms, answer = run_example(tmp_path)
    assert saved(store, answer)["peeking"] == []
    assert saved(store, attribute(store, plan=support.plan(attempt=2), arms=arms))["peeking"] == []
    resumed = write_arm(store, 9, "resumed", support.example_cells("only-decoy"), resumes=[{"added": 3, "after_comparison": True}])
    part = write_arm(store, 10, "part", support.example_cells("all-after"), complete=False)
    marked = {**arms, "only-decoy": whole(resumed), "all-after": whole(part)}
    result = saved(store, attribute(store, plan=support.plan(), arms=marked))
    assert result["peeking"] == [
        {"run_id": part, "run_name": "part", "reason": "partial"},
        {"run_id": resumed, "run_name": "resumed", "reason": "resumed after a comparison"},
    ]
    assert gate(store, plan=support.plan(), all_before=arms["all-before"]["run"], all_after=part) == GateAnswer(moved=True, word="worse")


def test_reading_the_arms_is_recorded_as_a_comparisons_read_is(tmp_path: Path) -> None:
    """``gate`` records its two runs, each line with the four keys a comparison's read has.
    ``attribute`` records every arm that has a run, each line with those four and the attribution's
    id, its mode, its stage and its parent; and each run then counts as compared before."""
    store, arms = support.write_example(tmp_path / "runs")
    plan = support.plan()
    record = _ops._read_record()
    assert not record.exists()
    for run in arms.values():
        assert _ops._compared_before(store.manifest(run["run"])) is False
    gate(store, plan=plan, all_before=arms["all-before"]["run"], all_after=arms["all-after"]["run"])
    lines = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert [line["run_id"] for line in lines] == [arms["all-before"]["run"], arms["all-after"]["run"]]
    assert all(list(line) == ["run_id", "created_at", "episodes", "at"] for line in lines)
    assert _ops._compared_before(store.manifest(arms["only-decoy"]["run"])) is False
    arms["only-decoy"] = {"run": arms["only-decoy"]["run"], "ended": "lost", "marks": []}
    answer = attribute(store, plan=plan, arms=arms)
    written = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()][2:]
    assert [line["run_id"] for line in written] == [arms[name]["run"] for name in ("all-before", "all-after", "only-pricing", "only-decoy")]
    for line in written:
        assert list(line) == ["run_id", "created_at", "episodes", "at", "attribution", "mode", "stage_index", "parent_attribution_id"]
        assert (line["attribution"], line["mode"], line["stage_index"], line["parent_attribution_id"]) == (answer.id, "flat", 0, None)
        assert line["created_at"] == store.manifest(line["run_id"]).created_at and line["episodes"] == 192
    for run in arms.values():
        assert _ops._compared_before(store.manifest(run["run"])) is True


def test_a_plain_read_record_line_is_written_as_before(tmp_path: Path) -> None:
    """The record's writer, called with no extra keys, writes the four keys it always wrote; with
    extra keys it writes them after those four."""
    store, arms = support.write_example(tmp_path / "runs", arms=("all-before",))
    run = arms["all-before"]["run"]
    _ops._record_read(store, (run, 5))
    _ops._record_read(store, (run, 5), extra={"attribution": "0123456789abcdef", "mode": "flat"})
    plain, extra = [json.loads(line) for line in _ops._read_record().read_text(encoding="utf-8").splitlines()]
    assert list(plain) == ["run_id", "created_at", "episodes", "at"] and plain["episodes"] == 5
    assert list(extra) == ["run_id", "created_at", "episodes", "at", "attribution", "mode"]


# ---------- refusals from the runs ----------


def refused_by_both(store: Store, plan: dict[str, Any], arms: dict[str, Any], reason: str, detail: str | None, *, gate_too: bool = True) -> None:
    answer = attribute(store, plan=plan, arms=arms)
    assert answer == Refused(reason=reason, detail=detail), answer
    if gate_too:
        first = gate(store, plan=plan, all_before=arms["all-before"]["run"], all_after=arms["all-after"]["run"])
        assert first == Refused(reason=reason, detail=detail), first
    assert not (root_of(store) / ".poisson" / "artifacts").exists()
    assert not _ops._read_record().exists()


def four_arms(store: Store, **changed: Any) -> dict[str, Any]:
    """The worked example's arms, with one arm written another way: ``changed`` maps an arm's name
    (underscores for hyphens) to the keywords its run is written with."""
    arms = {}
    for i, name in enumerate(support.EXAMPLE):
        more = dict(changed.get(name.replace("-", "_"), {}))
        cells = more.pop("cells", support.example_cells(name))
        arms[name] = whole(write_arm(store, i + 1, name, cells, **more))
    return arms


def test_a_comparisons_two_arms_must_carry_one_salt(tmp_path: Path) -> None:
    """A differing salt on the arm with every change refuses the gate and the attribution with
    ``salt_mismatch`` and that arm; a differing salt on one candidate's own arm refuses the
    attribution with that arm, and the gate, which does not read it, is answered."""
    store = Store(tmp_path / "gate")
    refused_by_both(store, support.plan(), four_arms(store, all_after={"salt": "another"}), "salt_mismatch", "all-after")
    store = Store(tmp_path / "own")
    arms = four_arms(store, only_decoy={"salt": "another"})
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="salt_mismatch", detail="only-decoy")
    assert not (root_of(store) / ".poisson" / "artifacts").exists()
    assert gate(store, plan=support.plan(), all_before=arms["all-before"]["run"], all_after=arms["all-after"]["run"]) == GateAnswer(moved=True, word="worse")


#: The smallest positive float: over a family of two rows it is zero.
SMALLEST = "5e-324"


def test_a_q_whose_row_level_is_zero_in_the_gates_family_is_refused_once_the_runs_are_read(tmp_path: Path) -> None:
    """A row is tested at ``q`` over its family's size, which is the runs' conditions times the
    events: the plan alone cannot say it, so ``read_plan`` reads such a plan and ``gate`` and
    ``attribute`` refuse it, ``plan_invalid`` with the key. The gate's family is two rows here."""
    one, two = two_conditions()
    store = Store(tmp_path / "runs")
    arms = {"all-before": whole(write_arm(store, 1, "all-before", arm(0, 8))), "all-after": whole(write_arm(store, 2, "all-after", arm(10, 2)))}
    plan = support.plan(["pricing"], scenario_names=[one, two], q=SMALLEST)
    assert isinstance(read_plan(plan), dict)
    refused_by_both(store, plan, arms, "plan_invalid", "q")


def test_a_q_whose_row_level_is_zero_only_in_the_candidates_family_is_refused_by_the_attribution(tmp_path: Path) -> None:
    """One condition: the gate's family is one row and is answered, the candidates' is two."""
    (name,) = support.scenarios(1)
    store = Store(tmp_path / "runs")
    before = write_arm(store, 1, "all-before", [(condition(name), ended(0))])
    after = write_arm(store, 2, "all-after", [(condition(name), ended(10))])
    plan = support.plan(["pricing", "decoy"], scenario_names=[name], q=SMALLEST)
    assert isinstance(read_plan(plan), dict)
    arms = {"all-before": whole(before), "all-after": whole(after)}
    refused_by_both(store, plan, arms, "plan_invalid", "q", gate_too=False)
    assert isinstance(gate(store, plan=plan, all_before=before, all_after=after), GateAnswer)


def test_the_next_q_up_is_read_and_answered(tmp_path: Path) -> None:
    """The control: ``q`` at twice the smallest float, over two rows, is a level above zero."""
    one, two = two_conditions()
    store = Store(tmp_path / "runs")
    before, after = write_arm(store, 1, "all-before", arm(0, 8)), write_arm(store, 2, "all-after", arm(10, 2))
    plan = support.plan(["pricing"], scenario_names=[one, two], q="1e-323")
    assert isinstance(read_plan(plan), dict)
    assert isinstance(gate(store, plan=plan, all_before=before, all_after=after), GateAnswer)
    assert isinstance(attribute(store, plan=plan, arms={"all-before": whole(before), "all-after": whole(after)}), Attributed)


def test_a_run_that_declares_another_kind_or_other_outcomes_is_a_conflict(tmp_path: Path) -> None:
    """A run whose own declaration gives the event another kind than the plan is refused with
    ``event_kind_conflict`` and the event; two runs of a comparison that declare different sets of
    outcomes are refused with it and no event."""
    store = Store(tmp_path / "kind")
    arms = four_arms(store, all_after={"failures": (), "successes": (EVENT,)})
    refused_by_both(store, support.plan(), arms, "event_kind_conflict", EVENT)
    store = Store(tmp_path / "both")
    arms = four_arms(store, all_before={"failures": (), "successes": (EVENT,)}, all_after={"failures": (), "successes": (EVENT,)})
    refused_by_both(store, support.plan(), arms, "event_kind_conflict", EVENT)
    store = Store(tmp_path / "sets")
    arms = four_arms(store, all_before={"outcomes": (EVENT, OTHER)}, all_after={"outcomes": (EVENT, OTHER, "third")})
    refused_by_both(store, support.plan(), arms, "event_kind_conflict", None)
    store = Store(tmp_path / "own")
    arms = four_arms(store, only_pricing={"failures": (), "successes": (EVENT,)})
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="event_kind_conflict", detail=EVENT)


def test_two_arms_that_record_time_in_different_units_are_refused(tmp_path: Path) -> None:
    """``unit_mismatch``, with the later arm."""
    store = Store(tmp_path / "gate")
    refused_by_both(store, support.plan(), four_arms(store, all_after={"t_unit": "seconds"}), "unit_mismatch", "all-after")
    store = Store(tmp_path / "own")
    arms = four_arms(store, only_pricing={"t_unit": "seconds"})
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="unit_mismatch", detail="only-pricing")


def test_an_arm_with_no_conversation_that_ended_is_refused(tmp_path: Path) -> None:
    """A run in which every conversation raised has no row with an outcome: ``arm_empty``, with
    the arm."""
    names = support.scenarios(8)
    raised = [(condition(name), [None] * 24) for name in names]
    store = Store(tmp_path / "after")
    refused_by_both(store, support.plan(), four_arms(store, all_after={"cells": raised}), "arm_empty", "all-after")
    store = Store(tmp_path / "before")
    refused_by_both(store, support.plan(), four_arms(store, all_before={"cells": raised}), "arm_empty", "all-before")
    store = Store(tmp_path / "own")
    arms = four_arms(store, only_decoy={"cells": raised})
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="arm_empty", detail="only-decoy")


def test_a_condition_that_ran_more_than_one_case_is_refused(tmp_path: Path) -> None:
    """A condition whose conversations name two cases in one arm: ``mixed_cases``, with that arm,
    the earlier arm included."""
    cases = {k: ("case-a" if k < 12 else "case-b") for k in range(24)}
    store = Store(tmp_path / "gate")
    refused_by_both(store, support.plan(), four_arms(store, all_after={"cases": cases}), "mixed_cases", "all-after")
    store = Store(tmp_path / "own")
    arms = four_arms(store, only_pricing={"cases": cases})
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="mixed_cases", detail="only-pricing")
    store = Store(tmp_path / "earlier")
    refused_by_both(store, support.plan(), four_arms(store, all_before={"cases": cases}), "mixed_cases", "all-before")
    store = Store(tmp_path / "one-case")
    one_case = {k: "case-a" for k in range(24)}
    arms = four_arms(store, all_before={"cases": one_case}, all_after={"cases": one_case})
    assert isinstance(attribute(store, plan=support.plan(), arms=arms), Attributed)


def test_two_arms_that_are_not_the_same_conversations_by_seed_are_refused(tmp_path: Path) -> None:
    """A matched row whose seed differs between the two arms, and two arms that share no matched
    row at all: ``not_paired``, with the later arm."""
    store = Store(tmp_path / "seeds")
    refused_by_both(store, support.plan(), four_arms(store, all_after={"seed_shift": 1}), "not_paired", "all-after")
    store = Store(tmp_path / "own")
    arms = four_arms(store, only_decoy={"seed_shift": 1})
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="not_paired", detail="only-decoy")
    names = support.scenarios(8)
    apart = [(condition(name), {k: OTHER for k in range(24, 48)}) for name in names]
    store = Store(tmp_path / "apart")
    refused_by_both(store, support.plan(), four_arms(store, all_after={"cells": apart}), "not_paired", "all-after")


def a_part_of_another_copy(store: Store, run: str, index: int, name: str, cells: support.Cells, folder: Path) -> None:
    """Put a part that another copy of the run holds into the run's folder, as merging two copies of
    a store does. The store's own writer refuses a replicate the run already has."""
    other = Store(folder)
    assert write_arm(other, index, name, cells) == run
    episodes = root_of(store) / run / "episodes"
    assert [path.name for path in episodes.iterdir()] == ["part-00000.parquet"]
    shutil.copyfile(root_of(other) / run / "episodes" / "part-00000.parquet", episodes / "part-00001.parquet")


@pytest.mark.parametrize("name", ["all-before", "all-after", "only-pricing", "only-decoy"])
def test_an_arm_that_holds_a_replicate_twice_is_refused(tmp_path: Path, name: str) -> None:
    """One arm holds the first replicate of a condition twice, with one seed and two outcomes, so
    which of the two a pair would take is anyone's guess: ``not_paired``, with the comparison's later
    arm. The gate reads the first two arms alone. A replicate held twice in a condition outside the
    plan refuses nothing."""
    one, two = two_conditions()
    counts = {"all-before": 0, "all-after": 24, "only-pricing": 24, "only-decoy": 0}
    plan = support.plan(scenario_names=[one, two])
    for where in (one, "elsewhere"):
        store = Store(tmp_path / where)
        arms = {}
        for i, (each, first) in enumerate(counts.items(), start=1):
            run = write_arm(store, i, each, [*arm(first, 0), (condition("elsewhere"), ended(0))])
            if each == name:
                again = [(condition(where), [OTHER if where == one and first else EVENT])]
                a_part_of_another_copy(store, run, i, each, again, tmp_path / f"{where}-copy")
            arms[each] = whole(run)
        if where == one and name in ("all-before", "all-after"):
            refused_by_both(store, plan, arms, "not_paired", "all-after")
            continue
        answer = attribute(store, plan=plan, arms=arms)
        if where == one:
            assert answer == Refused(reason="not_paired", detail=name)
        else:
            assert isinstance(answer, Attributed), answer
        gated = gate(store, plan=plan, all_before=arms["all-before"]["run"], all_after=arms["all-after"]["run"])
        assert gated == GateAnswer(moved=True, word="worse")


#: An arm read in from another tool's results: one salt and the seed 0 on every row, whatever was
#: read, and a condition's rows numbered in the order its file lists them.
READ_IN: dict[str, Any] = {"backend": "import:table", "salt": "import", "seed": 0}


@pytest.mark.parametrize("order", ["as listed", "reversed"])
def test_arms_read_in_from_another_tool_are_refused_in_any_order_of_their_rows(tmp_path: Path, order: str) -> None:
    """Two imported tables, 20 of 100 results the event in each condition before and 36 of 100 in
    one after. Taken as pairs by their place in the file, the same rows were ``worse`` in one order
    and ``too small to tell`` in the other. They hold no seeds, so no arm is paired with another:
    ``not_paired``, with the later arm."""
    one, two = two_conditions()
    later = [(condition(one), ended(36, 100)), (condition(two), ended(20, 100))]
    if order == "reversed":
        later = [(config, how[::-1]) for config, how in later]
    store = Store(tmp_path / "runs")
    arms = {
        "all-before": whole(write_arm(store, 1, "all-before", arm(20, 20, replicates=100), **READ_IN)),
        "all-after": whole(write_arm(store, 2, "all-after", later, **READ_IN)),
    }
    refused_by_both(store, support.plan(["pricing"], scenario_names=[one, two]), arms, "not_paired", "all-after")


@pytest.mark.parametrize("imported", [("all-before",), ("all-after",), ("only-decoy",), tuple(support.EXAMPLE)], ids="+".join)
def test_one_imported_arm_is_enough_to_refuse_the_comparison_that_reads_it(tmp_path: Path, imported: tuple[str, ...]) -> None:
    """Whichever arm of a comparison was imported, though the salt and every seed agree. A gate that
    does not read the imported arm is answered."""
    store = Store(tmp_path / "runs")
    arms = four_arms(store, **{name.replace("-", "_"): {"backend": "import:table"} for name in imported})
    if imported == ("only-decoy",):
        assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="not_paired", detail="only-decoy")
        answer = gate(store, plan=support.plan(), all_before=arms["all-before"]["run"], all_after=arms["all-after"]["run"])
        assert answer == GateAnswer(moved=True, word="worse")
    else:
        refused_by_both(store, support.plan(), arms, "not_paired", "all-after")


def test_every_condition_the_rows_need_must_be_in_both_arms(tmp_path: Path) -> None:
    """A condition of the arm with no change that the arm with every change lacks, a scenario of
    the plan that no condition runs, and a condition a candidate reaches that its own whole arm
    lacks: ``conditions_missing``, with the arm that lacks it. A candidate's arm may lack a condition
    the candidate does not reach."""
    names = support.scenarios(8)
    store = Store(tmp_path / "after")
    arms = four_arms(store, all_after={"cells": support.example_cells("all-after")[:7]})
    refused_by_both(store, support.plan(), arms, "conditions_missing", "all-after")
    store = Store(tmp_path / "scenario")
    arms = four_arms(store)
    plan = support.plan(scenario_names=[*names, "never-run"])
    refused_by_both(store, plan, arms, "conditions_missing", "all-before")
    store = Store(tmp_path / "own")
    arms = four_arms(store, only_decoy={"cells": support.example_cells("only-decoy")[:7]})
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="conditions_missing", detail="only-decoy")
    assert not (root_of(store) / ".poisson" / "artifacts").exists()
    reaching = support.plan(reaches={"decoy": names[:7]})
    assert isinstance(attribute(store, plan=reaching, arms=arms), Attributed)


def write_arm_of_parts(store: Store, index: int, name: str, *parts: tuple[support.Cells, Mapping[str, Any]], **more: Any) -> dict[str, Any]:
    """One whole arm whose conditions are written in different ways: each part is its conditions
    and how they are written, with ``seed_shift``, ``cases`` (a case per replicate index), ``t``
    (when each conversation ended) and ``horizon``."""
    run = write_arm(store, index, name, parts[0][0], complete=False, **parts[0][1], **more)
    for cells, how in parts[1:]:
        cases = how.get("cases", {})
        store.append(run, [
            EpisodeRecord(
                run_id=run, config_hash=config_hash(config), config=dict(config),
                seed=support.seed_of(config, k, how.get("seed_shift", 0)), replicate_index=k, outcome=outcome,
                t=None if outcome is None else how.get("t", 1.0),
                horizon=None if outcome is None else how.get("horizon", more.get("horizon", 10.0)),
                confidence=None, meta={"case_id": cases[k]} if k in cases else {},
                error=None if outcome is not None else "ValueError: the rollout raised", wall_time=0.001, backend_meta={},
            )
            for config, outcomes in cells for k, outcome in enumerate(outcomes)
        ])
    store.mark_complete(run)
    return whole(run)


TWO_CASES = {k: ("case-a" if k < 12 else "case-b") for k in range(24)}
#: What is wrong with one condition: how it is written in all-before and in the later arm, the word
#: a comparison that reads it is refused with, and whether the refusal names the later arm.
DEFECTS: dict[str, tuple[dict[str, Any], dict[str, Any], str, bool]] = {
    "other seeds": ({}, {"seed_shift": 1}, "not_paired", True),
    "two cases in the later arm": ({}, {"cases": TWO_CASES}, "mixed_cases", True),
    "two cases in all-before": ({"cases": TWO_CASES}, {}, "mixed_cases", False),
    "another case in each arm": ({"cases": dict.fromkeys(range(24), "case-a")}, {"cases": dict.fromkeys(range(24), "case-b")}, "mixed_cases", True),
}


@pytest.mark.parametrize("defect", sorted(DEFECTS))
def test_a_condition_outside_the_plan_refuses_no_gate(tmp_path: Path, defect: str) -> None:
    """Both of the gate's runs hold a condition whose scenario the plan does not name, and it could
    not be compared: its seeds differ, or it ran two cases. The gate and the saved attribution are
    those of the same runs without it. The same defect in a condition the plan names is refused."""
    earlier, later, reason, names_later = DEFECTS[defect]
    one, two = two_conditions()
    outside = [(condition("elsewhere"), ended(0))]
    plan = support.plan(["pricing"], scenario_names=[one, two])

    def arms_of(store: Store, *extra: support.Cells) -> dict[str, Any]:
        return {
            "all-before": write_arm_of_parts(store, 1, "all-before", (arm(0, 0), {}), *((cells, earlier) for cells in extra)),
            "all-after": write_arm_of_parts(store, 2, "all-after", (arm(20, 0), {}), *((cells, later) for cells in extra)),
        }

    clean, store = Store(tmp_path / "clean"), Store(tmp_path / "outside")
    alone, arms = arms_of(clean), arms_of(store, outside)
    assert gate(store, plan=plan, all_before=arms["all-before"]["run"], all_after=arms["all-after"]["run"]) == GateAnswer(moved=True, word="worse")
    answer = attribute(store, plan=plan, arms=arms)
    assert saved(store, answer) == saved(clean, attribute(clean, plan=plan, arms=alone))
    named = support.plan(["pricing"], scenario_names=[one, two, "elsewhere"])
    assert attribute(store, plan=named, arms=arms) == Refused(reason=reason, detail="all-after" if names_later else "all-before")


@pytest.mark.parametrize("defect", ["other seeds", "two cases in the later arm"])
def test_a_condition_a_candidate_does_not_reach_refuses_no_attribution(tmp_path: Path, defect: str) -> None:
    """A candidate reaches the first of two conditions, and its own arm ran the second with other
    seeds, or with two cases: the saved attribution is that of the same runs with the second
    condition as it should be. A candidate that reaches it is refused, with its own arm."""
    _, later, reason, _ = DEFECTS[defect]
    one, two = two_conditions()

    def arms_of(store: Store, how: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "all-before": whole(write_arm(store, 1, "all-before", arm(0, 0))),
            "all-after": whole(write_arm(store, 2, "all-after", arm(24, 0))),
            "only-pricing": whole(write_arm(store, 3, "only-pricing", arm(24, 0))),
            "only-decoy": write_arm_of_parts(store, 4, "only-decoy", (arm(0, 0)[:1], {}), (arm(0, 0)[1:], how)),
        }

    clean, store = Store(tmp_path / "clean"), Store(tmp_path / "unreached")
    alone, arms = arms_of(clean, {}), arms_of(store, later)
    plan = support.plan(scenario_names=[one, two], reaches={"decoy": [one]})
    answer = attribute(store, plan=plan, arms=arms)
    assert isinstance(answer, Attributed), answer
    assert answer.candidates == (("pricing", "worse", None), ("decoy", "too small to tell", None))
    assert saved(store, answer) == saved(clean, attribute(clean, plan=plan, arms=alone))
    reaching = support.plan(scenario_names=[one, two])
    assert attribute(store, plan=reaching, arms=arms) == Refused(reason=reason, detail="only-decoy")


#: Conversations that ran their whole budget, 10 of 10 steps, and those of a longer one.
AT_THE_END: dict[str, Any] = {"t": 10.0, "horizon": 10.0}
LONGER: dict[str, Any] = {"t": 1.0, "horizon": 20.0}


@pytest.mark.parametrize("longer", [("all-before",), ("all-after",), ("all-before", "all-after")], ids="+".join)
def test_a_condition_outside_the_plan_moves_no_horizon(tmp_path: Path, longer: tuple[str, ...]) -> None:
    """All-after ends 20 of 24 conversations of one condition in the event, on the last of their 10
    steps. A condition outside the plan ran with a budget of 20 steps in one arm or both. The gate
    and the saved attribution are those of the same runs without it. A plan that names the condition
    reads its horizon: when one arm alone has it, the endings on step 10 are then not yet endings."""
    one, two = two_conditions()
    outside = [(condition("elsewhere"), ended(0))]
    plan = support.plan(["pricing"], scenario_names=[one, two])

    def arms_of(store: Store, *with_it: str) -> dict[str, Any]:
        return {
            name: write_arm_of_parts(
                store, i, name, (arm(count, 0), AT_THE_END), *([(outside, LONGER if name in with_it else {})] if with_it else [])
            )
            for i, (name, count) in enumerate((("all-before", 0), ("all-after", 20)), start=1)
        }

    clean, store = Store(tmp_path / "clean"), Store(tmp_path / "outside")
    alone, arms = arms_of(clean), arms_of(store, *longer)
    before, after = arms["all-before"]["run"], arms["all-after"]["run"]
    assert gate(store, plan=plan, all_before=before, all_after=after) == GateAnswer(moved=True, word="worse")
    answer = attribute(store, plan=plan, arms=arms)
    assert saved(store, answer) == saved(clean, attribute(clean, plan=plan, arms=alone))
    named = support.plan(["pricing"], scenario_names=[one, two, "elsewhere"])
    read = gate(store, plan=named, all_before=before, all_after=after)
    assert read == (GateAnswer(moved=True, word="worse") if len(longer) == 2 else GateAnswer(moved=False, word="too small to tell"))


def test_a_longer_condition_outside_the_plan_in_both_arms_lets_no_later_ending_count(tmp_path: Path) -> None:
    """All-before's conversations could run for 10 steps and all-after's for 20, where 20 of 24 of
    one condition end in the event on step 15: past the comparison's horizon of 10, so none counts.
    A condition outside the plan that both arms ran for 20 steps leaves that horizon at 10."""
    one, two = two_conditions()
    plan = support.plan(["pricing"], scenario_names=[one, two])
    answers = []
    for name, outside in (("clean", []), ("outside", [([(condition("elsewhere"), ended(0))], LONGER)])):
        store = Store(tmp_path / name)
        before = write_arm_of_parts(store, 1, "all-before", (arm(0, 0), {"t": 1.0, "horizon": 10.0}), *outside)
        after = write_arm_of_parts(store, 2, "all-after", (arm(20, 0), {"t": 15.0, "horizon": 20.0}), *outside)
        answers.append(gate(store, plan=plan, all_before=before["run"], all_after=after["run"]))
    assert answers == [GateAnswer(moved=False, word="too small to tell")] * 2


def own_row_of(tmp_path: Path, name: str, reaches: list[str], arms: Mapping[str, tuple[Any, Any]]) -> dict[str, Any]:
    """The saved row of ``decoy``, which reaches ``reaches``, in the first condition. ``arms`` gives
    each arm's two conditions as ``(events, how they are written)``."""
    one, two = two_conditions()
    store = Store(tmp_path / name)
    written = {
        arm_name: write_arm_of_parts(
            store, i, arm_name, *(([(condition(scenario), ended(events))], how) for scenario, (events, how) in zip((one, two), cells, strict=True))
        )
        for i, (arm_name, cells) in enumerate(arms.items(), start=1)
    }
    result = saved(store, attribute(store, plan=support.plan(scenario_names=[one, two], reaches={"decoy": reaches}), arms=written))
    row: dict[str, Any] = next(entry for entry in result["candidates"] if entry["key"] == "decoy")["rows"][0]
    assert row["scenario"] == one
    return row


def test_a_condition_a_candidate_does_not_reach_moves_no_horizon_of_its_rows(tmp_path: Path) -> None:
    """``decoy`` reaches the first of two conditions, and its own arm ends 22 of 24 conversations
    there in the event, on the last of their 10 steps. That arm ran the second condition with a
    budget of 20 steps: the row is the one a budget of 10 gives, and names the change. A candidate
    that reaches both is cut below step 10, where none of them has ended."""
    one, two = two_conditions()

    def arms(second: Mapping[str, Any]) -> dict[str, tuple[Any, Any]]:
        quiet = ((0, AT_THE_END), (0, {}))
        return {"all-before": quiet, "all-after": ((22, AT_THE_END), (0, {})), "only-pricing": quiet, "only-decoy": ((22, AT_THE_END), (0, second))}

    alike = own_row_of(tmp_path, "alike", [one], arms({}))
    row = own_row_of(tmp_path, "longer", [one], arms(LONGER))
    assert row == alike
    assert (row["n01"], row["word"]) == (22, "worse")
    both = own_row_of(tmp_path, "both", [one, two], arms(LONGER))
    assert (both["n01"], both["word"]) == (0, None)


@pytest.mark.parametrize(
    ("t", "first", "second", "counted", "counted_when_both_are_reached"),
    [
        (10.0, {"horizon": 10.0}, {"horizon": 20.0}, 6, 0),
        (10.0, {"horizon": 5.0}, {"horizon": 10.0}, 0, 6),
        (7.0, {"horizon": 5.0}, {"horizon": 10.0}, 0, 6),
    ],
    ids=["longer where it is not reached", "shorter where it is reached", "shorter, and the events between the two"],
)
def test_the_naming_limit_is_cut_at_the_horizons_of_the_conditions_reached(
    tmp_path: Path, t: float, first: Mapping[str, Any], second: Mapping[str, Any], counted: int, counted_when_both_are_reached: int
) -> None:
    """All-before ends six conversations of the first condition in the event on step ``t`` of their
    10. The arm with every change gave the two conditions budgets of their own. The naming
    limit of ``decoy``, which reaches the first condition alone, counts all-before's events by the
    shortest of the three arms' budgets there, not by the longest that arm gave anywhere."""
    one, two = two_conditions()
    earlier = ((6, {"t": t, "horizon": 10.0}), (0, {}))
    arms = {"all-before": earlier, "all-after": ((24, first), (24, second)), "only-pricing": earlier, "only-decoy": earlier}
    row = own_row_of(tmp_path, "reaches-one", [one], arms)
    assert (row["naming_pairs"], row["naming_events_before"], row["events_before"]) == (24, counted, 6)
    row = own_row_of(tmp_path, "reaches-both", [one, two], arms)
    assert (row["naming_pairs"], row["naming_events_before"], row["events_before"]) == (24, counted_when_both_are_reached, 6)


def test_an_arm_with_nothing_to_read_in_the_conditions_read_is_refused_whatever_else_it_ran(tmp_path: Path) -> None:
    """Every conversation of the plan's conditions raised in one arm, or none of them ended by the
    comparison's horizon in either, and a condition outside the plan ended as it should:
    ``arm_empty``, as without that condition. So for a candidate's own arm over what it reaches. The
    plan's conditions share no replicate and the condition outside does: ``not_paired``."""
    one, two = two_conditions()
    fine: tuple[support.Cells, Mapping[str, Any]] = ([(condition("elsewhere"), ended(0))], {})
    raised = [(condition(one), [None] * 24), (condition(two), [None] * 24)]
    apart = [(condition(name), {k: OTHER for k in range(24, 48)}) for name in (one, two)]
    plan = support.plan(["pricing"], scenario_names=[one, two])
    cases: list[tuple[str, tuple[Any, dict[str, Any]], tuple[Any, dict[str, Any]], str, str]] = [
        ("after", ((arm(0, 0), {}), {}), ((raised, {}), {}), "arm_empty", "all-after"),
        ("before", ((raised, {}), {}), ((arm(0, 0), {}), {}), "arm_empty", "all-before"),
        ("late", ((arm(0, 0), {"t": 8.0}), {}), ((arm(0, 0), {"t": 5.0}), {"horizon": 5.0}), "arm_empty", "all-after"),
        ("apart", ((arm(0, 0), {}), {}), ((apart, {}), {}), "not_paired", "all-after"),
    ]
    for name, (earlier, before_how), (later, after_how), reason, detail in cases:
        for extra in ((), (fine,)):
            store = Store(tmp_path / f"{name}-{len(extra)}")
            arms = {
                "all-before": write_arm_of_parts(store, 1, "all-before", earlier, *extra, **before_how),
                "all-after": write_arm_of_parts(store, 2, "all-after", later, *extra, **after_how),
            }
            refused_by_both(store, plan, arms, reason, detail)
    store = Store(tmp_path / "own")
    arms = {
        "all-before": whole(write_arm(store, 1, "all-before", arm(0, 0))),
        "all-after": whole(write_arm(store, 2, "all-after", arm(24, 0))),
        "only-pricing": whole(write_arm(store, 3, "only-pricing", arm(24, 0))),
        "only-decoy": whole(write_arm(store, 4, "only-decoy", [raised[0], arm(0, 0)[1]])),
    }
    reaching_one = support.plan(scenario_names=[one, two], reaches={"decoy": [one]})
    assert attribute(store, plan=reaching_one, arms=arms) == Refused(reason="arm_empty", detail="only-decoy")


def test_an_arm_that_ran_only_other_conditions_is_missing_the_plans(tmp_path: Path) -> None:
    """An arm whose conversations are all of a condition outside the plan has none of the plan's
    conditions: ``conditions_missing``, with that arm, whether or not the other arm ran that
    condition too, and whether its conversations there ended or all raised. So for a candidate's own
    arm over what it reaches. An arm with no conversation at all is ``arm_empty``."""
    one, two = two_conditions()
    ran, raised = [(condition("elsewhere"), ended(0))], [(condition("elsewhere"), [None] * 24)]
    plan = support.plan(["pricing"], scenario_names=[one, two])
    for how, outside in (("ran", ran), ("raised", raised)):
        for name, before, after, detail in (
            ("after", [*arm(0, 0), *outside], outside, "all-after"),
            ("after-alone", arm(0, 0), outside, "all-after"),
            ("before", outside, [*arm(0, 0), *outside], "all-before"),
            ("both", outside, outside, "all-before"),
        ):
            store = Store(tmp_path / f"{name}-{how}")
            arms = {"all-before": whole(write_arm(store, 1, "all-before", before)), "all-after": whole(write_arm(store, 2, "all-after", after))}
            refused_by_both(store, plan, arms, "conditions_missing", detail)
        store = Store(tmp_path / f"own-{how}")
        arms = {
            "all-before": whole(write_arm(store, 1, "all-before", arm(0, 0))),
            "all-after": whole(write_arm(store, 2, "all-after", arm(24, 0))),
            "only-pricing": whole(write_arm(store, 3, "only-pricing", arm(24, 0))),
            "only-decoy": whole(write_arm(store, 4, "only-decoy", outside)),
        }
        both = support.plan(scenario_names=[one, two])
        assert attribute(store, plan=both, arms=arms) == Refused(reason="conditions_missing", detail="only-decoy")
    store = Store(tmp_path / "nothing")
    before = write_arm(store, 1, "all-before", arm(0, 0))
    empty = replace(store.manifest(before), run_id=support.stamp(2)[0])
    store.create_run(empty)
    store.mark_complete(empty.run_id)
    refused_by_both(store, plan, {"all-before": whole(before), "all-after": whole(empty.run_id)}, "arm_empty", "all-after")


def test_an_arm_that_did_not_end_whole_is_read_for_nothing(tmp_path: Path) -> None:
    """A candidate's own arm that ended any other way than whole fails no check: with another salt
    and no conversation that ended, the attribution is still computed and the candidate is not
    tested."""
    names = support.scenarios(8)
    store = Store(tmp_path / "runs")
    arms = four_arms(store, only_decoy={"salt": "another", "cells": [(condition(names[0]), [None] * 24)]})
    arms["only-decoy"] = {"run": arms["only-decoy"]["run"], "ended": "spoiled", "marks": []}
    answer = attribute(store, plan=support.plan(), arms=arms)
    assert isinstance(answer, Attributed) and answer.candidates[1] == ("decoy", None, "spoiled")


def test_runs_with_two_defects_are_refused_with_the_earlier_word(tmp_path: Path) -> None:
    """Within one comparison the checks run in the refusals' order: the salt before the kinds, the
    kinds before the unit, the unit before an empty arm, an empty arm before the seeds, the seeds
    before a missing condition."""
    names = support.scenarios(8)
    raised = [(condition(name), [None] * 24) for name in names]
    cases: list[tuple[dict[str, Any], str]] = [
        ({"salt": "another", "failures": (), "successes": (EVENT,)}, "salt_mismatch"),
        ({"failures": (), "successes": (EVENT,), "t_unit": "seconds"}, "event_kind_conflict"),
        ({"t_unit": "seconds", "cells": raised}, "unit_mismatch"),
        ({"cells": raised[:7], "seed_shift": 1}, "arm_empty"),
        ({"cells": support.example_cells("all-after")[:7], "seed_shift": 1}, "not_paired"),
        ({"cases": {k: f"case-{k % 2}" for k in range(24)}, "seed_shift": 1}, "mixed_cases"),
        ({"backend": "import:table", "salt": "another"}, "salt_mismatch"),
        ({"backend": "import:table", "cases": {k: f"case-{k % 2}" for k in range(24)}}, "mixed_cases"),
        ({"backend": "import:table", "cells": support.example_cells("all-after")[:7]}, "not_paired"),
    ]
    for i, (how, reason) in enumerate(cases):
        store = Store(tmp_path / f"runs-{i}")
        arms = four_arms(store, all_after=how)
        answer = attribute(store, plan=support.plan(), arms=arms)
        assert isinstance(answer, Refused) and answer.reason == reason, (how, answer)
    store = Store(tmp_path / "plan-first")
    arms = four_arms(store, all_after={"salt": "another"})
    assert attribute(store, plan=support.changed(support.plan(), interim=True), arms=arms) == Refused(reason="plan_invalid", detail="interim")
    arms["all-after"] = {**arms["all-after"], "ended": "lost"}
    assert attribute(store, plan=support.plan(), arms=arms) == Refused(reason="arm_not_whole", detail="all-after")


def test_what_is_not_a_judgement_of_the_plan_or_the_runs_is_raised(tmp_path: Path) -> None:
    """A run id the store does not hold raises the store's own error, from ``gate`` and from
    ``attribute``; a store that cannot be written raises an ``OSError`` from ``attribute``. Neither
    is answered with a refusal."""
    store, arms = support.write_example(tmp_path / "runs")
    plan = support.plan()
    with pytest.raises(StoreError):
        gate(store, plan=plan, all_before=arms["all-before"]["run"], all_after="no-such-run")
    with pytest.raises(StoreError):
        attribute(store, plan=plan, arms={**arms, "all-before": whole("no-such-run")})
    with pytest.raises(StoreError):
        attribute(store, plan=plan, arms={**arms, "only-decoy": whole("no-such-run")})
    hidden = root_of(store) / ".poisson"
    hidden.mkdir(exist_ok=True)
    (hidden / "artifacts").mkdir(exist_ok=True)
    (hidden / "artifacts").chmod(0o500)
    try:
        skip_if_still_writable(hidden / "artifacts")
        with pytest.raises(OSError):
            attribute(store, plan=plan, arms=arms)
    finally:
        (hidden / "artifacts").chmod(0o700)
