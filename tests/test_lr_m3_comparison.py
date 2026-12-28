"""The lab release, module M3: what a comparison says about its two runs. The frozen tests for
invariants T1 to T5 and V1 to V3 and V5 to V8 (Lab Release Spec section 5; LR-29 to LR-32 and LR-34
as ruled 2026-11-28). V4, the listed pairs against the paired test's own counts, is in the math
suite, ``test_lr_m3_pairs_math.py``.

What M3 adds, in one line: ``diff --json`` and ``check --json`` name the two runs they compared
(``runs``, ``run_names``) and give what each was priced at (``cost``), and
``diff --json --conversations`` lists every conversation with its outcome in each run. No test
here calls a model, a cloud account or any paid service: every rollout is a few lines of
arithmetic, and the runs 0.5.0 stored are the M1 corpus's.

**The worlds.** ``lr_m3_support.build_world`` sweeps nine runs with this build (its table) and
prints thirteen comparisons of them with ``--conversations``. The M1 corpus
(``tests/fixtures/stability-0.5.0``) gives the runs made before this release, the documents 0.5.0
printed for them and one comparison 0.5.0 saved. Runs that need a row no rollout gives (a
conversation past the horizon, a seed that differs) are written through the store's own writer.

**Readings, named here** (each a point of section 5 read one way and lettered).

- (a) *The ids ``runs/1`` lists* (T1). The list is newest first, so ``latest`` is its first entry
  and ``previous`` its second; ``#N`` is the entry numbered N; a name is the entry of that name.
- (b) *The price* (T2). ``cost.a`` and ``cost.b`` are held equal to the two runs' entries in
  ``runs --json``, and, so that a mistake both share is seen, to the declared rate times the
  stored rows worked out here in decimal.
- (c) *T3 on the same runs.* Three stores hold the same two runs, row for row and id for id, with
  three different recorded prices (a cheap one, a dear one, none). Every key of each document but
  ``cost`` is equal across the three; that is T3 with ``runs`` and ``run_names`` held equal too.
- (d) *The id 0.5.0 gives* (T4). The id is the digest of the kind, the tool, its major.minor
  version, the two run ids and the settings. 0.5.0's formula, worked out here, reproduces the id
  of the comparison 0.5.0 saved in the corpus; this build's id for the same comparison is the
  same formula with this build's major.minor. So it is 0.5.0's id while the version is 0.5 and
  moves with the version, as every minor release's ids do, and with nothing else.
- (e) *"Differs only by"* (V1). This build's document with ``runs``, ``run_names`` and ``cost``
  taken out is 0.5.0's document: the same bytes where the numeric libraries and the machine are
  the corpus's (M1's reading (f)), the same keys, order and values anywhere else.
- (f) *A side's values* (V2). ``outcome`` is the stored string, null for a conversation without
  one; ``t`` the stored number, null when there is none.
- (g) *No seeds, no pairs* (V5): two runs with different salts, and two runs with one salt whose
  matched rows store different seeds; both read ``seed_identity_match`` false.
- (h) *The pages and the CHANGELOG* are pinned by facts, not sentences (M1's reading (j)).

**Seams.** The price a run records and its ``runs/1`` entry are M2's (``test_lr_m2_facts.py``).
``check`` takes no ``--conversations``; ``diff``'s text gains no line.

**Suite.** The code suite. Every command runs as a child process.

**Invariant-to-test map**

| invariant | tests |
|---|---|
| T1 the two runs, by id and name | ``test_t1_*`` |
| T2 what each was priced at | ``test_t2_*`` |
| T3 the verdict does not read the price | ``test_t3_*`` |
| T4 a saved comparison holds them; its id | ``test_t4_*`` |
| T5 ``--methods all`` | ``test_t5_*`` |
| V1 not asked, not there | ``test_v1_*`` |
| V2 every conversation, once | ``test_v2_*`` |
| V3 the counts | ``test_v3_*`` |
| V4 it agrees with the test | ``test_lr_m3_pairs_math.py`` |
| V5 no seeds, no pairs | ``test_v5_*`` |
| V6 never saved | ``test_v6_*`` |
| V7 ``--conversations`` needs ``--json`` | ``test_v7_*`` |
| V8 the same bytes | ``test_v8_*`` |
| section 5.5, 9: the pages and the CHANGELOG | ``test_the_promise_*``, ``test_every_key_m3_*``, ``test_the_page_*``, ``test_the_0_6_0_*`` |
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import re
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import lr_m2_support as m2
import lr_m3_support as m3
import test_lr_m1_contract as m1
from conftest import shared
from poisson_prove.store import Store

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
NEW = ("runs", "run_names", "cost")
BLOCK = "conversations"
COST_KEYS = ["agent_usd_per_rollout", "agent_basis", "rollouts", "agent_usd", "compute_usd", "total_usd"]
COUNTS = ("n_pairs", "n_changed", "n_only_a", "n_only_b")
PAIR_KEYS = ["config_hash", "replicate_index", "seed", "a", "b"]
#: The corpus's comparisons and checks: the documents 0.5.0 printed for runs made before 0.6.0.
OLD = [name for name in m1.READS if m1.COMMANDS[name]["argv"][0] in ("diff", "check")]
OLD_DIFFS = [name for name in OLD if m1.COMMANDS[name]["argv"][0] == "diff"]
ALL_METHODS = "diff-quickstart-all-methods"


class World:
    """The world as the tests read it: each command's document, the entries of ``runs --json`` by
    name, and the store through Prove's own reader."""

    def __init__(self, built: dict[str, Any]) -> None:
        self.work = Path(built["work"])
        self.kept: dict[str, m3.Kept] = {name: tuple(value) for name, value in built["kept"].items()}  # type: ignore[misc]
        self.store = Store(self.work / "runs")

    def doc(self, name: str) -> dict[str, Any]:
        code, document, err = self.kept[name]
        assert code == 0 and document is not None, (name, code, err)
        return document

    def pair(self, a: str, b: str) -> dict[str, Any]:
        """``diff A B --json --conversations``, as the world printed it."""
        return self.doc(m3.pair_name(a, b))

    @property
    def listed(self) -> list[dict[str, Any]]:
        """The entries of ``runs --json``, newest first."""
        return list(self.doc("runs")["runs"])

    @property
    def entries(self) -> dict[str, dict[str, Any]]:
        found = {entry["run_name"]: entry for entry in self.listed}
        assert sorted(found) == sorted(m3.RUNS), sorted(found)
        return found

    def run_id(self, name: str) -> str:
        return str(self.entries[name]["run_id"])

    def copy(self, into: Path) -> Path:
        """The world's folder, copied, for a command that writes."""
        return Path(shutil.copytree(self.work, into / "work"))


@pytest.fixture(scope="session")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return World(shared(tmp_path_factory, "lr-m3-world", m3.build_world))


@pytest.fixture(scope="session")
def replayed(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], m1.Ran]:
    """The corpus's commands, run again by this build: M1's own replay, built once a session and
    shared with M1's tests when they run beside these."""
    folder = m1._shared(tmp_path_factory, "replay", m1._replay)

    def of(name: str) -> m1.Ran:
        code, _, err = (folder / f"{name}.code").read_text(encoding="utf-8").partition("\n")
        return m1.Ran(int(code), (folder / f"{name}.out").read_bytes(), err)

    return of


def ran_ok(ran: m1.Ran, code: int = 0) -> dict[str, Any]:
    assert ran.code == code and ran.out.strip(), (ran.code, ran.err[-800:])
    return ran.doc


def without(document: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key not in keys}


#: What each cell row gained in 0.7.0, after ``holm``: Holm over both directions, which the verdict reads.
ONE_SIDED = ("q_holm_one_sided", "holm_one_sided", "holm_one_sided_direction")


def without_the_one_sided_keys(document: Any) -> Any:
    """``document`` with ``ONE_SIDED`` taken out of every cell row, at any depth; every row that
    has ``holm`` must carry the three, right after it."""
    if isinstance(document, list):
        return [without_the_one_sided_keys(item) for item in document]
    if not isinstance(document, dict):
        return document
    if "holm" in document:
        keys = list(document)
        at = keys.index("holm")
        assert tuple(keys[at + 1 : at + 4]) == ONE_SIDED, keys
    return {key: without_the_one_sided_keys(value) for key, value in document.items() if key not in ONE_SIDED}


def test_the_world_is_the_runs_and_the_comparisons_its_tables_name(world: World) -> None:
    """The fixture itself: every sweep ended as its table says (``partial`` stopped, exit 3), the
    list holds the nine runs, and every comparison of ``PAIRS`` was printed with exit 0."""
    assert {name: world.kept[name][0] for name in m3.RUNS} == {name: 3 if name == "partial" else 0 for name in m3.RUNS}
    assert {entry["run_name"]: entry["rows"] for entry in world.listed} == {
        "base": 36, "other": 36, "fresh": 36, "partial": 5, "patchy": 36, "narrow": 24, "short": 18, "dear": 36, "unpriced": 36,
    }
    assert all(world.pair(a, b)["schema"] == m1.DIFF for a, b in m3.PAIRS)


# ---------- T1: the two runs ----------


@pytest.mark.parametrize("name", OLD)
def test_t1_every_comparison_and_check_names_its_two_runs_by_id_and_by_name(name: str, replayed: Callable[[str], m1.Ran]) -> None:
    """T1, on runs made before this release: every ``diff/1`` and ``check/1`` of the corpus has
    ``runs`` and ``run_names``, each with exactly ``a`` and ``b``, all four strings. Where the
    command named its runs, the names are the two words in their order and the ids are run
    folders of that store; on the quickstart's store, whose commands say ``latest``,
    ``previous`` or nothing, they are the ids and names that store's list gives (reading (a))."""
    document = ran_ok(replayed(name), m1.COMMANDS[name]["exit"])
    argv = m1.COMMANDS[name]["argv"]
    store = argv[argv.index("--store") + 1]
    for key in ("runs", "run_names"):
        assert isinstance(document.get(key), dict) and list(document[key]) == ["a", "b"], (key, document.get(key))
        assert all(type(value) is str and value for value in document[key].values()), document[key]
    assert all((m1.CORPUS / "work" / store / run / "manifest.json").is_file() for run in document["runs"].values()), document["runs"]
    assert document["runs"]["a"] != document["runs"]["b"]
    if store == "quickstart-runs":
        latest, previous = ran_ok(replayed("runs-quickstart"))["runs"]
        a, b = (latest, previous) if argv[1:3] == ["latest", "previous"] else (previous, latest)
        assert document["runs"] == {"a": a["run_id"], "b": b["run_id"]}
        assert document["run_names"] == {"a": a["run_name"], "b": b["run_name"]}
    else:
        assert document["run_names"] == {"a": argv[1], "b": argv[2]}


#: How a command line names the baseline and the candidate, as the runs the list gives (reading (a)).
WORDS: dict[str, Callable[[World], tuple[list[str], tuple[str, str]]]] = {
    "no word": lambda w: ([], (w.listed[1]["run_id"], w.listed[0]["run_id"])),
    "previous and latest": lambda w: (["previous", "latest"], (w.listed[1]["run_id"], w.listed[0]["run_id"])),
    "latest and previous": lambda w: (["latest", "previous"], (w.listed[0]["run_id"], w.listed[1]["run_id"])),
    "two names": lambda w: (["base", "other"], (w.run_id("base"), w.run_id("other"))),
    "two names, the other way": lambda w: (["other", "base"], (w.run_id("other"), w.run_id("base"))),
    "two ids": lambda w: ([w.run_id("short"), w.run_id("base")], (w.run_id("short"), w.run_id("base"))),
    "two numbers": lambda w: (
        [f"#{w.entries['base']['number']}", f"#{w.entries['narrow']['number']}"], (w.run_id("base"), w.run_id("narrow"))
    ),
    "an id and a name": lambda w: ([w.run_id("patchy"), "dear"], (w.run_id("patchy"), w.run_id("dear"))),
    "a run with itself": lambda w: (["base", "base"], (w.run_id("base"), w.run_id("base"))),
}


@pytest.mark.parametrize("verb", ["diff", "check"])
@pytest.mark.parametrize("how", list(WORDS))
def test_t1_runs_holds_the_ids_the_list_gives_whichever_word_named_them(how: str, verb: str, world: World) -> None:
    """T1, readings (a): ``runs.a`` is the baseline's id and ``runs.b`` the candidate's, as
    ``runs --json`` lists them, for ``latest``, ``previous``, ``#N``, a name, an id and no word;
    ``run_names`` holds the two names the list gives those ids."""
    words, (a, b) = WORDS[how](world)
    more = ["--event", "violated"] if verb == "check" else []
    ran = m1.prove(world.work, verb, *words, *more, "--json", "--store", "runs")
    assert ran.code in (0, 4), ran.err[-800:]
    document = ran.doc
    by_id = {entry["run_id"]: entry["run_name"] for entry in world.listed}
    assert document["runs"] == {"a": a, "b": b}
    assert document["run_names"] == {"a": by_id[a], "b": by_id[b]}


# ---------- T2: the price ----------

#: What each run of the world declared a conversation costs, as its spec wrote it.
RATES = {name: None if name == "unpriced" else m3.DEAR_RATE if name == "dear" else m2.RATE for name in m3.RUNS}
BASES = {name: None if name == "unpriced" else m3.DEAR_BASIS if name == "dear" else m2.BASIS for name in m3.RUNS}


def priced_here(name: str, rows: int) -> dict[str, Any]:
    """Reading (b): a run's price worked out from its spec's words and its stored rows."""
    rate = RATES[name]
    agent = None if rate is None else float(Decimal(rate) * rows)
    return {
        "agent_usd_per_rollout": None if rate is None else float(rate), "agent_basis": BASES[name], "rollouts": rows,
        "agent_usd": agent, "compute_usd": 0.0, "total_usd": agent,
    }


@pytest.mark.parametrize(("a", "b"), m3.PAIRS)
def test_t2_each_sides_cost_is_its_runs_entry_in_the_list_and_the_declared_rate_times_its_rows(a: str, b: str, world: World) -> None:
    """T2, reading (b): ``cost`` has exactly ``a`` and ``b``; each is the ``cost`` of that run's
    ``runs/1`` entry, key for key in the entry's order, and is the spec's rate times the rows the
    run holds: a stopped run is priced on the five conversations it kept, a run whose spec
    declared no cost has a null rate, basis and total."""
    cost = world.pair(a, b)["cost"]
    assert list(cost) == ["a", "b"]
    for side, name in (("a", a), ("b", b)):
        entry = world.entries[name]
        assert cost[side] == entry["cost"] and list(cost[side]) == list(entry["cost"]) == COST_KEYS, (side, cost[side], entry["cost"])
        assert cost[side] == priced_here(name, world.store.count(world.run_id(name))), (side, cost[side])


def test_t2_a_check_carries_the_same_cost_as_the_comparison_of_the_same_runs(world: World) -> None:
    """T2 on ``check/1``: the same object, for a pair whose two sides were priced differently. The
    partial run stopped before every condition ran, so from 0.7.5 the gate fails on the ones only
    the other run has, and prints its document as before."""
    document = ran_ok(m1.prove(world.work, "check", "partial", "dear", "--event", "violated", "--json", "--store", "runs"), 4)
    assert document["failed_for"] == ["no_outcome"]
    assert document["cost"] == {"a": priced_here("partial", 5), "b": priced_here("dear", 36)}
    assert document["cost"] == world.pair("base", "dear")["cost"] | {"a": world.entries["partial"]["cost"]}


@pytest.mark.parametrize("name", OLD)
def test_t2_runs_made_before_this_release_have_a_null_cost_on_both_sides(name: str, replayed: Callable[[str], m1.Ran]) -> None:
    """T2, section 5.4: no run of the corpus recorded a price, so every comparison and check of
    them has ``cost`` exactly ``{"a": null, "b": null}``."""
    assert ran_ok(replayed(name), m1.COMMANDS[name]["exit"])["cost"] == {"a": None, "b": None}


@pytest.mark.parametrize("verb", ["diff", "check"])
def test_t2_an_old_run_compared_with_a_new_one_has_null_on_its_side_only(verb: str, tmp_path: Path) -> None:
    """T2: a run 0.5.0 stored and a run this build sweeps on its seeds. The old side is null and
    the new side an object, whichever is the baseline."""
    work = m1.work_copy(tmp_path)
    swept = m1.prove(work, "sweep", "kinds.toml", "--yes", "--json", "--batch-size", "4096", "--store", "words-runs",
                     "--target", "stability_targets:rollout_safer", "--pair-with", "base", "--name", "swept-now", "--max-mde", "1")
    rows = ran_ok(swept)["rows"]
    more = ["--event", "violated", "--fail-on", "any"] if verb == "check" else []
    for words, old in ((("base", "swept-now"), "a"), (("swept-now", "base"), "b")):
        ran = m1.prove(work, verb, *words, *more, "--json", "--store", "words-runs")
        assert ran.code in (0, 4), ran.err[-800:]
        cost = ran.doc["cost"]
        new = "b" if old == "a" else "a"
        assert cost[old] is None, cost
        assert cost[new] == {"agent_usd_per_rollout": None, "agent_basis": None, "rollouts": rows, "agent_usd": None, "compute_usd": 0.0, "total_usd": None}, cost


# ---------- T3: the verdict does not read the price ----------

PRICES: dict[str, tuple[dict[str, Any] | None, dict[str, Any] | None]] = {
    "cheap": ({"agent_usd_per_rollout": 0.001, "agent_basis": "a cheap model", "compute_usd": 0.0},
              {"agent_usd_per_rollout": 0.001, "agent_basis": "a cheap model", "compute_usd": 0.0}),
    "dear": ({"agent_usd_per_rollout": 0.001, "agent_basis": "a cheap model", "compute_usd": 0.0},
             {"agent_usd_per_rollout": 250.0, "agent_basis": "a dear model", "compute_usd": 75.5}),
    "none": (None, None),
}
T3_COMMANDS = {
    "diff": ["diff", "before", "after", "--json", "--conversations"],
    "diff --methods all": ["diff", "before", "after", "--json", "--methods", "all"],
    "check": ["check", "before", "after", "--event", "bad", "--json"],
}


def _t3_rows(worse: bool) -> list[m3.Row]:
    """Three conditions at forty replicates; in the candidate the last condition fails far more."""
    rows: list[m3.Row] = []
    for j in range(3):
        for k in range(40):
            bad = k % 10 == 0 or (worse and j == 2 and k % 2 == 0)
            rows.append(({"scenario": f"s{j}"}, k, "bad" if bad else "fine", 3.0 if bad else 5.0))
    return rows


def _t3_stores(folder: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"work": str(folder)}
    for name, (price_a, price_b) in PRICES.items():
        store = Store(folder / name)
        m3.write_run(store, 1, "before", _t3_rows(False), cost=price_a)
        m3.write_run(store, 2, "after", _t3_rows(True), cost=price_b)
        for label, argv in T3_COMMANDS.items():
            ran = m1.prove(folder, *argv, "--store", name)
            out[f"{name}: {label}"] = (ran.code, m1.strict(ran.out) if ran.out.strip() else None, ran.err[-2000:])
    return out


@pytest.fixture(scope="session")
def t3(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return dict(shared(tmp_path_factory, "lr-m3-t3", _t3_stores))


@pytest.mark.parametrize("command", list(T3_COMMANDS))
def test_t3_equal_rows_at_three_recorded_prices_give_one_document_but_for_cost(command: str, t3: dict[str, Any]) -> None:
    """T3, reading (c): the same two runs stored with a cheap price, a dear one and none. The exit
    code and every key of the document but ``cost`` are equal across the three, the verdict,
    every condition's row and the conversations among them, and the comparison did find the
    change (so there was a verdict to move); ``cost`` is each store's own."""
    codes, documents = zip(*(t3[f"{name}: {command}"][:2] for name in PRICES), strict=True)
    assert set(codes) == {4 if command == "check" else 0} and all(documents), [t3[f"{name}: {command}"] for name in PRICES]
    cheap, dear, none = documents
    assert without(cheap, "cost") == without(dear, "cost") == without(none, "cost")
    assert cheap["verdict"] == ("failed" if command == "check" else "worse"), cheap["verdict"]
    assert none["cost"] == {"a": None, "b": None}
    assert (cheap["cost"]["b"]["agent_usd"], dear["cost"]["b"]["agent_usd"], dear["cost"]["b"]["total_usd"]) == (0.12, 30000.0, 30075.5)
    assert cheap["cost"]["a"] == dear["cost"]["a"] and cheap["cost"]["b"] != dear["cost"]["b"]


# ---------- T4: a saved comparison ----------


def saved_under(store: Path, kind: str) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """Every saved result of ``kind`` in the store: its descriptor and its document, by id."""
    folder = store / ".poisson" / "artifacts" / kind
    return {
        path.name: (json.loads((path / "artifact.json").read_text(encoding="utf-8")), json.loads((path / f"{kind}.json").read_text(encoding="utf-8")))
        for path in (sorted(folder.iterdir()) if folder.is_dir() else []) if (path / "artifact.json").is_file()
    }


def id_by_0_5_0s_formula(descriptor: dict[str, Any], version: str) -> str:
    """Reading (d): the first 16 hex of the sha256 of the canonical JSON of the kind, the tool,
    its major.minor version, the inputs and the settings but how the method was asked for."""
    payload = {
        "kind": descriptor["kind"], "tool": "poisson-prove", "tool_version": ".".join(version.split(".")[:2]),
        "inputs": descriptor["inputs"], "settings": {key: value for key, value in descriptor["settings"].items() if key != "method_chosen"},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


SAVERS = {
    "diff --save": ("comparison", ["diff", "base", "dear", "--save", "--json"]),
    "check --save": ("check", ["check", "base", "dear", "--event", "violated", "--save", "--json"]),
    "report": ("comparison", ["report", "base", "dear", "--x", "scenario", "--out", "report-out", "--json"]),
}


@pytest.mark.parametrize("how", list(SAVERS))
def test_t4_a_comparison_or_check_saved_by_this_build_holds_runs_run_names_and_cost(how: str, world: World, tmp_path: Path) -> None:
    """T4: what ``diff --save``, ``check --save`` and ``report`` save holds the three keys, with
    the values the comparison of those runs prints; its descriptor's inputs are the two run ids
    and nothing else, and its id is 0.5.0's formula over them (reading (d))."""
    kind, argv = SAVERS[how]
    work = world.copy(tmp_path)
    ran = m1.prove(work, *argv, "--store", "runs")
    assert ran.code == 0, ran.err[-800:]
    ((identity, (descriptor, document)),) = saved_under(work / "runs", kind).items()
    printed = world.pair("base", "dear")
    assert {key: document.get(key) for key in NEW} == {key: printed[key] for key in NEW}
    assert document["cost"]["b"]["agent_usd"] == 54.0 and BLOCK not in document
    assert descriptor["inputs"] == {"runs": [world.run_id("base"), world.run_id("dear")]}
    assert identity == descriptor["id"] == id_by_0_5_0s_formula(descriptor, importlib.metadata.version("poisson-prove"))
    assert not [key for key in descriptor["settings"] if key in (*NEW, BLOCK)], sorted(descriptor["settings"])


def test_t4_the_id_is_the_one_0_5_0_gives_the_same_comparison(tmp_path: Path) -> None:
    """T4, reading (d): the corpus holds one comparison 0.5.0 saved. The formula here reproduces
    its id from its own descriptor, so it is 0.5.0's; and this build, saving the same comparison
    into a copy of the store that lacks it, records the same inputs and settings and gives the id
    of that formula at this build's major.minor: 0.5.0's own id for as long as that is 0.5."""
    work = m1.work_copy(tmp_path)
    ((old_id, (old, _)),) = saved_under(work / "words-runs", "comparison").items()
    assert old["tool_version"] == "0.5.0" and id_by_0_5_0s_formula(old, "0.5.0") == old_id
    shutil.rmtree(work / "words-runs" / ".poisson" / "artifacts" / "comparison" / old_id)
    ran_ok(m1.prove(work, "diff", *old["inputs"]["runs"], "--save", "--json", "--store", "words-runs"))
    ((new_id, (new, document)),) = saved_under(work / "words-runs", "comparison").items()
    assert (new["inputs"], new["settings"]) == (old["inputs"], old["settings"])
    version = importlib.metadata.version("poisson-prove")
    assert new_id == id_by_0_5_0s_formula(old, version)
    assert (new_id == old_id) == (version.split(".")[:2] == ["0", "5"])
    assert document["runs"] == dict(zip(("a", "b"), old["inputs"]["runs"], strict=True)) and document["cost"] == {"a": None, "b": None}


# ---------- T5: --methods all ----------


@pytest.mark.parametrize("asked", [(), ("--conversations",)])
def test_t5_with_methods_all_the_keys_are_at_the_top_level_once(asked: tuple[str, ...], world: World) -> None:
    """T5, section 5.1 step 5: under ``--methods all`` each method's document is nested under its
    name and ``runs``, ``run_names``, ``cost`` and, when asked, ``conversations`` are at the top,
    with the values the one-method document has; no nested document holds any of them."""
    document = ran_ok(m1.prove(world.work, "diff", "base", "narrow", "--json", "--methods", "all", *asked, "--store", "runs"))
    alone = world.pair("base", "narrow")
    wanted = (*NEW, *((BLOCK,) if asked else ()))
    assert {key: document.get(key) for key in wanted} == {key: alone[key] for key in wanted}
    assert (BLOCK in document) == bool(asked)
    nested = [document[method] for method in m1.METHODS]
    assert all(isinstance(part, dict) and "by_event" in part for part in nested)
    assert not [(part["method"], key) for part in nested for key in (*NEW, BLOCK) if key in part]
    assert list(document)[:3] == list(m1.ENVELOPE[:3]) and list(document)[-1] == "next"


@pytest.mark.parametrize("more", [(), ("--methods", "all")])
def test_t5_the_document_of_report_gains_none_of_the_keys(more: tuple[str, ...], world: World, tmp_path: Path) -> None:
    """Section 5 names ``diff/1`` and ``check/1``: ``report --json``, which copies the
    comparison's keys into a document of its own, has none of the new ones, with one method or
    with all three (where the copy is of one method's nested document and could hold none)."""
    work = world.copy(tmp_path)
    document = ran_ok(m1.prove(work, "report", "base", "dear", "--x", "scenario", "--out", "report-out", "--json", *more, "--store", "runs"))
    assert "by_event" in document and not [key for key in (*NEW, BLOCK) if key in document], sorted(document)


# ---------- V1: not asked, not there ----------


@pytest.mark.parametrize("name", OLD)
def test_v1_without_the_option_the_document_is_0_5_0s_but_for_runs_run_names_and_cost(name: str, replayed: Callable[[str], m1.Ran]) -> None:
    """V1, reading (e): over the corpus's comparisons and checks, run by this build without
    ``--conversations``, no document has ``conversations``, each has the three new keys, and
    with those three taken out it is the document 0.5.0 printed."""
    document = ran_ok(replayed(name), m1.COMMANDS[name]["exit"])
    old = m1.strict(m1.printed_by_050(name))
    assert BLOCK not in document
    # Amended 2026-12-21: each cell row gains ``holm_one_sided_note`` after ``holm_one_sided_direction``
    # and each comparison ``n_approximate_level`` after ``n_flagged_only``, the caveat on the level a
    # log-rank row was counted at when its two runs differ much in size. No comparison of the corpus is
    # one, so the first is null and the second 0 throughout; with those taken out the document is
    # 0.5.0's, as before.
    document = without_the_level_caveat(document)
    # From 0.7.5 a check carries ``failed_for``, why the gate failed. Every check of the corpus has an
    # outcome in both runs in every condition, so it is ``change`` for a check that failed and empty
    # for one that passed; with it taken out the document is 0.5.0's, as before.
    document = without_the_reason(document)
    assert [key for key in document if key not in old] == list(NEW), [key for key in document if key not in old]
    rest = without(document, *NEW)
    # Amended 2026-12-08 (ruling of 2026-12-04 19:26; HS-1; HSA-9): from 0.7.0 the verdict counts rows by
    # Holm over both directions. Each cell row gains the three keys of ``ONE_SIDED``; the rule's name
    # and the two keys that count flips under it are held by ``m1.apart_from_the_verdicts_rule``;
    # with those taken out the document is 0.5.0's, as before.
    was = m1.apart_from_the_verdicts_rule(old, m1.VERDICT_RULE_0_5_0)
    now = m1.apart_from_the_verdicts_rule(without_the_one_sided_keys(rest), m1.VERDICT_RULE)
    # From 0.7.2 each event gains ``n_unchanged_without_limit``, and ``max_mde_unchanged`` reads an
    # unchanged condition with a limit one way only too: ``m1.apart_from_the_unchanged_limit``
    # holds both, and with them taken out the document is 0.5.0's, as before.
    now = without_the_unchanged_count(now)
    was, now = m1.apart_from_the_unchanged_limit(was, now, document)
    # From 0.7.5 a check's sentence counts what the gate read: ``m1.apart_from_the_gates_counts``
    # holds the counts and puts back 0.5.0's; ``m1.apart_from_the_marked_flags`` does so for the headline,
    # and ``m1.apart_from_the_default_group_limit`` for a grouping refused under the default limit.
    now = m1.apart_from_the_marked_flags(m1.apart_from_the_gates_counts(now, document), document)
    now = m1.apart_from_the_default_group_limit(now, name)
    found = m1.differences(was, now)
    assert not found, found[:10]
    if m1.same_install():
        assert m1.as_printed(now) == m1.as_printed(was)


def without_the_reason(document: dict[str, Any]) -> dict[str, Any]:
    """``document`` without a check's ``failed_for``, which must stand right after ``fail_on`` and
    say ``change`` exactly when the check failed; a comparison must not carry it."""
    if document["schema"] != m1.CHECK:
        assert "failed_for" not in document
        return document
    keys = list(document)
    assert keys[keys.index("fail_on") + 1] == "failed_for", keys
    assert document["failed_for"] == ([] if document["passed"] else ["change"]), document["failed_for"]
    return without(document, "failed_for")


def without_the_level_caveat(document: Any) -> Any:
    """``document`` without the two keys of the log-rank level's caveat, at any depth: every cell
    row must carry ``holm_one_sided_note`` right after ``holm_one_sided_direction``, null, and every
    comparison ``n_approximate_level`` right after ``n_flagged_only``, 0."""
    if isinstance(document, list):
        return [without_the_level_caveat(item) for item in document]
    if not isinstance(document, dict):
        return document
    keys = list(document)
    for before, key, value in (("holm_one_sided_direction", "holm_one_sided_note", None), ("n_flagged_only", "n_approximate_level", 0)):
        if before in document:
            assert keys[keys.index(before) + 1 : keys.index(before) + 2] == [key], keys
            assert document[key] == value and type(document[key]) is type(value), (key, document[key])
    return {key: without_the_level_caveat(value) for key, value in document.items() if key not in ("holm_one_sided_note", "n_approximate_level")}


def without_the_unchanged_count(document: Any) -> Any:
    """``document`` without each event's ``n_unchanged_without_limit``, wherever a ``by_event`` sits."""
    if not isinstance(document, dict):
        return document
    out = {}
    for key, value in document.items():
        if key == "by_event":
            out[key] = {name: {k: v for k, v in event.items() if k != "n_unchanged_without_limit"} for name, event in value.items()}
        else:
            out[key] = without_the_unchanged_count(value)
    return out


@pytest.mark.parametrize(("a", "b"), [("base", "other"), ("base", "partial"), ("narrow", "base")])
def test_v1_asking_adds_the_one_key_and_changes_no_other(a: str, b: str, world: World) -> None:
    """V1, section 5.1 step 3: the document printed with ``--conversations`` is, with that key
    taken out, the document printed without it; and without it there is no such key."""
    plain = ran_ok(m1.prove(world.work, "diff", a, b, "--json", "--store", "runs"))
    assert BLOCK not in plain
    assert without(world.pair(a, b), BLOCK) == plain and list(without(world.pair(a, b), BLOCK)) == list(plain)


@pytest.mark.parametrize("more", [("--full",), ("--methods", "all"), ("--save",)])
def test_v1_no_other_option_brings_the_key(more: tuple[str, ...], world: World, tmp_path: Path) -> None:
    """V1 and LR-32: ``--conversations`` alone asks. ``--full``, ``--methods all`` and ``--save``
    with ``--json`` print a document without the key."""
    work = world.copy(tmp_path)
    document = ran_ok(m1.prove(work, "diff", "base", "other", "--json", *more, "--store", "runs"))
    assert BLOCK not in document and all(key in document for key in NEW)


def test_v1_a_check_never_has_the_key(world: World) -> None:
    document = ran_ok(m1.prove(world.work, "check", "base", "other", "--event", "violated", "--json", "--store", "runs"))
    assert BLOCK not in document and all(key in document for key in NEW)


# ---------- V2: every conversation, once ----------


@pytest.mark.parametrize(("a", "b"), m3.PAIRS)
def test_v2_the_list_is_every_conversation_either_run_holds_once_sorted_as_the_store_has_it(a: str, b: str, world: World) -> None:
    """V2, reading (f): the items are exactly the ``(config_hash, replicate_index)`` that
    ``Store.read`` returns for either run, each once, in the order of the hash and then the
    replicate; each item has the five keys in the spec's order; each side holds the stored
    ``outcome`` and ``t`` under those two keys, and is null exactly when that run has no such
    row, with ``t`` the number the store holds (``2.0``, never ``2``); ``seed`` is the stored
    seed, a whole number."""
    block = world.pair(a, b)[BLOCK]
    rows_a, rows_b = m3.stored(world.store, world.run_id(a)), m3.stored(world.store, world.run_id(b))
    assert block["pairs"] == m3.expected_pairs(rows_a, rows_b)
    keys = [(item["config_hash"], item["replicate_index"]) for item in block["pairs"]]
    assert keys == sorted(set(rows_a) | set(rows_b)) and len(keys) == len(set(keys))
    for item in block["pairs"]:
        assert list(item) == PAIR_KEYS and type(item["seed"]) is int and type(item["replicate_index"]) is int, item
        assert all(side is None or list(side) == ["outcome", "t"] for side in (item["a"], item["b"])), item
        assert all(side is None or side["t"] is None or type(side["t"]) is float for side in (item["a"], item["b"])), item


def test_v2_the_order_is_the_hash_then_the_replicate_whatever_order_the_rows_were_written_in(tmp_path: Path) -> None:
    """V2, reading (f): two runs of one condition written out of order, each holding replicates
    the other lacks between the ones they share. The list is in the order of the replicate, not
    the baseline's rows first and the candidate's own after."""
    one = {"scenario": "s0"}
    store = Store(tmp_path / "hand")
    m3.write_run(store, 1, "before", [(one, 4, "bad", 2.0), (one, 2, "fine", 1.0), (one, 0, "fine", 3.0)])
    m3.write_run(store, 2, "after", [(one, 4, "fine", 2.0), (one, 3, "bad", 1.0), (one, 1, "fine", 3.0)])
    document = ran_ok(m1.prove(tmp_path, "diff", "before", "after", "--json", "--conversations", "--method", "fisher_bh", "--store", "hand"))
    assert [item["replicate_index"] for item in document[BLOCK]["pairs"]] == [0, 1, 2, 3, 4]
    assert [(item["a"] is None, item["b"] is None) for item in document[BLOCK]["pairs"]] == [(False, True), (True, False), (False, True), (True, False), (False, False)]


def test_v2_a_conversation_that_errored_is_a_side_with_a_null_outcome_and_a_null_t(world: World) -> None:
    """Section 5.4: in ``patchy`` every ``refund`` conversation raised and some of ``search``.
    Each is listed, its side ``{"outcome": null, "t": null}``, never a null side."""
    block = world.pair("base", "patchy")[BLOCK]
    errored = [item for item in block["pairs"] if item["b"] == {"outcome": None, "t": None}]
    assert len(errored) == world.entries["patchy"]["no_outcome"] > 12 and all(item["a"]["outcome"] for item in errored)
    assert not [item for item in block["pairs"] if item["b"] is None]


def test_v2_a_partial_run_and_a_condition_one_run_lacks_are_items_with_a_null_side(world: World) -> None:
    """Section 5.4: the 31 conversations a stopped run never ran, and the twelve of a condition
    the other spec does not have, are listed with that side null and the other side as stored."""
    partial, narrow = world.pair("base", "partial")[BLOCK], world.pair("narrow", "base")[BLOCK]
    assert sum(1 for item in partial["pairs"] if item["b"] is None) == 31 and not [item for item in partial["pairs"] if item["a"] is None]
    lone = [item for item in narrow["pairs"] if item["a"] is None]
    assert len(lone) == 12 and len({item["config_hash"] for item in lone}) == 1 and all(item["b"]["outcome"] for item in lone)
    assert world.pair("narrow", "base")["dropped_b"] == 1


@pytest.mark.parametrize("method", ["fisher_bh", "logrank_bh"])
def test_v2_runs_that_share_seeds_compared_with_an_unpaired_test_are_listed_all_the_same(method: str, world: World) -> None:
    """Section 5.4: pairing by seed is a fact about the runs, not the test. Under an unpaired
    test the block is the one the paired test's document has."""
    document = ran_ok(m1.prove(world.work, "diff", "base", "short", "--method", method, "--json", "--conversations", "--store", "runs"))
    assert document["method"] == method and document["seed_identity_match"] is True and document["unpaired_analysis"] is True
    assert document[BLOCK] == world.pair("base", "short")[BLOCK]


def test_v2_runs_made_before_this_release_are_listed_from_their_stored_rows(tmp_path: Path) -> None:
    """Section 5.4: ``--conversations`` on the quickstart's pair, stored by 0.5.0: 1,746 items,
    each side as ``Store.read`` gives it."""
    work = m1.work_copy(tmp_path)
    document = ran_ok(m1.prove(work, "diff", "--json", "--conversations", "--store", "quickstart-runs"))
    store = Store(work / "quickstart-runs")
    wanted = m3.expected_pairs(m3.stored(store, document["runs"]["a"]), m3.stored(store, document["runs"]["b"]))
    assert document[BLOCK]["pairs"] == wanted and len(wanted) == 1746
    assert {key: document[BLOCK][key] for key in COUNTS} == m3.counted(wanted) and document[BLOCK]["n_pairs"] == 1746


# ---------- V3: the counts ----------


@pytest.mark.parametrize(("a", "b"), m3.PAIRS)
def test_v3_the_four_counts_are_what_the_list_gives_when_counted(a: str, b: str, world: World) -> None:
    """V3: the block's keys are the four counts and then ``pairs``; each count is a whole number
    and equals the list counted, and together the counts account for every item."""
    block = world.pair(a, b)[BLOCK]
    assert list(block) == [*COUNTS, "pairs"]
    assert {key: block[key] for key in COUNTS} == m3.counted(block["pairs"]) and all(type(block[key]) is int for key in COUNTS)
    assert block["n_pairs"] + block["n_only_a"] + block["n_only_b"] == len(block["pairs"])


def test_v3_the_counts_of_the_worlds_pairs(world: World) -> None:
    """V3 in fixed numbers: a run with itself changes nothing; a stopped run pairs its five
    conversations; a spec with one condition fewer leaves twelve on one side; six replicates of
    twelve leave eighteen."""
    found = {m3.pair_name(a, b): tuple(world.pair(a, b)[BLOCK][key] for key in COUNTS) for a, b in m3.PAIRS}
    assert {name: found[name] for name in ("base with base", "base with partial", "partial with base", "base with narrow", "narrow with base", "base with short", "short with partial")} == {
        "base with base": (36, 0, 0, 0), "base with partial": (5, found["base with partial"][1], 31, 0),
        "partial with base": (5, found["base with partial"][1], 0, 31), "base with narrow": (24, found["base with narrow"][1], 12, 0),
        "narrow with base": (24, found["base with narrow"][1], 0, 12), "base with short": (18, found["base with short"][1], 18, 0),
        "short with partial": (5, 0, 13, 0),
    }
    assert found["base with other"][1] > 0 and found["base with other"] == found["other with base"]


C0, C1, C2 = {"scenario": "s0"}, {"scenario": "s1"}, {"scenario": "s2"}
#: A pair written row by row: (condition, replicate, how it ended, when) for each run.
HAND_A: list[m3.Row] = [
    (C0, 0, "fine", 2.0), (C0, 1, "bad", 3.0), (C0, 2, None, None), (C0, 3, None, None), (C0, 4, "bad", 9.0), (C0, 5, "fine", 2.0),
    (C1, 0, "fine", 1.0), (C1, 1, "fine", 1.0),
]
HAND_B: list[m3.Row] = [
    (C0, 0, "fine", 4.0), (C0, 1, "fine", 3.0), (C0, 2, "bad", 1.0), (C0, 3, None, None), (C0, 4, "bad", 2.0), (C0, 6, "fine", 2.0),
    (C2, 0, "bad", 1.0),
]


def hand_store(folder: Path, *, salt_b: str = "written", seed_shift_b: int = 0) -> Path:
    store = Store(folder / "hand")
    m3.write_run(store, 1, "before", HAND_A, horizon=10.0)
    m3.write_run(store, 2, "after", HAND_B, horizon=6.0, salt=salt_b, seed_shift=seed_shift_b)
    return folder


def test_v3_a_pair_written_by_hand_is_counted_as_section_5_4_says(tmp_path: Path) -> None:
    """V3 and section 5.4, on ten conversations written row by row: both sides errored is a pair
    that did not change; errored on one side and an outcome on the other is a pair that changed;
    the same outcome at another time did not change; a replicate or a condition one run lacks is
    one-sided. A conversation that ended after the comparison's horizon (9.0, horizon 6.0) is
    listed with its stored outcome and ``t``, above ``horizon``."""
    work = hand_store(tmp_path)
    document = ran_ok(m1.prove(work, "diff", "before", "after", "--json", "--conversations", "--store", "hand"))
    block = document[BLOCK]
    assert {key: block[key] for key in COUNTS} == {"n_pairs": 5, "n_changed": 2, "n_only_a": 3, "n_only_b": 2}
    by_key = {(item["config_hash"], item["replicate_index"]): item for item in block["pairs"]}
    from poisson_prove.store import config_hash

    late = by_key[(config_hash(C0), 4)]
    assert document["horizon"] == 6.0 and late["a"] == {"outcome": "bad", "t": 9.0} and late["b"] == {"outcome": "bad", "t": 2.0}
    assert by_key[(config_hash(C0), 3)] == {"config_hash": config_hash(C0), "replicate_index": 3, "seed": m3.seed_of(C0, 3),
                                           "a": {"outcome": None, "t": None}, "b": {"outcome": None, "t": None}}
    assert by_key[(config_hash(C2), 0)]["a"] is None and by_key[(config_hash(C2), 0)]["seed"] == m3.seed_of(C2, 0)
    assert by_key[(config_hash(C1), 1)]["b"] is None and document["dropped_a"] == 1 and document["dropped_b"] == 1


# ---------- V5: no seeds, no pairs ----------


def test_v5_two_runs_with_different_salts_have_conversations_null_and_the_rest_as_without(world: World) -> None:
    """V5: ``base`` and ``fresh`` share no seed. ``--conversations`` exits 0 with the key there
    and null, and the rest of the document is the one printed without the option."""
    asked = m1.prove(world.work, "diff", "base", "fresh", "--json", "--conversations", "--store", "runs")
    plain = m1.prove(world.work, "diff", "base", "fresh", "--json", "--store", "runs")
    document = ran_ok(asked)
    assert BLOCK in document and document[BLOCK] is None and document["seed_identity_match"] is False
    assert without(document, BLOCK) == ran_ok(plain) and BLOCK not in plain.doc


@pytest.mark.parametrize("why", ["another salt", "one salt, other seeds"])
def test_v5_a_pair_whose_matched_rows_do_not_share_their_seeds_has_conversations_null(why: str, tmp_path: Path) -> None:
    """V5, reading (g): the hand-written pair with the candidate under another salt, and under
    the same salt with other seeds stored, compared by Fisher's test (the paired test refuses
    such a pair). Either way ``seed_identity_match`` is false and the block is null; with the
    seeds shared the same command lists it."""
    more = {"salt_b": "another"} if why == "another salt" else {"seed_shift_b": 1}
    work = hand_store(tmp_path, **more)  # type: ignore[arg-type]
    document = ran_ok(m1.prove(work, "diff", "before", "after", "--method", "fisher_bh", "--json", "--conversations", "--store", "hand"))
    assert document["seed_identity_match"] is False and BLOCK in document and document[BLOCK] is None
    shared_seeds = hand_store(tmp_path / "shared")
    listed = ran_ok(m1.prove(shared_seeds, "diff", "before", "after", "--method", "fisher_bh", "--json", "--conversations", "--store", "hand"))
    assert listed["seed_identity_match"] is True and listed[BLOCK]["n_pairs"] == 5


# ---------- V6: never saved ----------


def files_of(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def test_v6_save_with_conversations_prints_the_block_and_saves_what_save_alone_saves(world: World, tmp_path: Path) -> None:
    """V6, LR-34: ``diff --save --conversations --json`` prints the block, and the comparison it
    saves has no ``conversations`` and is, file for file, what ``diff --save --json`` saves into
    another copy of the store (the descriptor but for the time it was made)."""
    saved: dict[str, dict[str, bytes]] = {}
    printed: dict[str, dict[str, Any]] = {}
    for label, asked in (("alone", ()), ("asked", ("--conversations",))):
        work = world.copy(tmp_path / label)
        printed[label] = ran_ok(m1.prove(work, "diff", "base", "short", "--save", "--json", *asked, "--store", "runs"))
        saved[label] = files_of(work / "runs" / printed[label]["saved"])
    assert printed["asked"][BLOCK] == world.pair("base", "short")[BLOCK] and BLOCK not in printed["alone"]
    assert without(printed["asked"], BLOCK) == printed["alone"]
    document = json.loads(saved["asked"]["comparison.json"])
    assert BLOCK not in document and all(key in document for key in NEW)
    assert sorted(saved["asked"]) == sorted(saved["alone"])
    assert {name: data for name, data in saved["asked"].items() if name != "artifact.json"} == {name: data for name, data in saved["alone"].items() if name != "artifact.json"}
    descriptors = [without(json.loads(files["artifact.json"]), "created_at") for files in saved.values()]
    assert descriptors[0] == descriptors[1] and BLOCK not in json.dumps(descriptors[0])
    assert b'"conversations"' not in b"".join(saved["asked"].values())


# ---------- V7: --conversations needs --json ----------


@pytest.mark.parametrize("more", [(), ("--save",), ("--full",), ("--methods", "all")])
def test_v7_diff_conversations_without_json_exits_2_with_one_error_line_naming_json(more: tuple[str, ...], world: World, tmp_path: Path) -> None:
    """V7, LR-34: a wrong command line. Exit 2, nothing on stdout, one ``error:`` line, which
    names ``--json``, and nothing saved."""
    work = world.copy(tmp_path)
    ran = m1.prove(work, "diff", "base", "other", "--conversations", *more, "--store", "runs")
    errors = [line for line in ran.err.splitlines() if line.startswith("error:")]
    assert (ran.code, ran.out) == (2, b""), (ran.code, ran.out[:200], ran.err[-400:])
    assert len(errors) == 1 and "--json" in errors[0] and "--conversations" in errors[0], ran.err
    assert not (work / "runs" / ".poisson" / "artifacts").exists()


@pytest.mark.parametrize("more", [(), ("--json",)])
def test_v7_check_takes_no_conversations(more: tuple[str, ...], world: World) -> None:
    """V7, section 5.1 step 4: ``check --conversations`` is a wrong command line, with ``--json``
    or without: exit 2, nothing on stdout."""
    ran = m1.prove(world.work, "check", "base", "other", "--event", "violated", "--conversations", *more, "--store", "runs")
    assert (ran.code, ran.out) == (2, b""), (ran.code, ran.out[:200], ran.err[-400:])
    assert [line for line in ran.err.splitlines() if line.startswith("error:") and "--conversations" in line], ran.err


def test_v7_the_text_of_diff_and_check_gains_no_price_and_no_list(world: World) -> None:
    """Section 5.1 step 3 and 5.6: nothing new is in a line a person reads. The text of ``diff``,
    ``diff --full`` and ``check`` on a priced pair holds neither run's price or basis, and no
    run id but in the words it had."""
    for argv in (["diff", "base", "dear"], ["diff", "base", "dear", "--full"], ["check", "base", "dear", "--event", "violated"]):
        ran = m1.prove(world.work, *argv, "--store", "runs")
        text = ran.out.decode("utf-8")
        assert ran.code == 0 and text, ran.err[-400:]
        assert not [word for word in (m2.BASIS, m3.DEAR_BASIS, "54.0", "2.52", "usd", "$", "n_pairs", "n_changed") if word in text], text[:600]


# ---------- V8: the same bytes ----------


@pytest.mark.parametrize("store", ["world", "quickstart"])
def test_v8_diff_json_conversations_twice_gives_equal_bytes(store: str, world: World, tmp_path: Path) -> None:
    """V8 (S7's rule, LR-8, LR-9): two processes whose ``PYTHONHASHSEED`` differs print equal
    bytes into a UTF-8 stdout and into one that is not; the two encodings carry one document,
    and it holds the block."""
    if store == "world":
        work, argv = world.work, ["diff", "base", "patchy", "--json", "--conversations", "--store", "runs"]
    else:
        work, argv = m1.work_copy(tmp_path), ["diff", "--json", "--conversations", "--store", "quickstart-runs"]
    cases = [(seed, encoding) for encoding in ("utf-8", "ascii") for seed in m1.HASH_SEEDS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        ran = list(pool.map(lambda case: m1.prove(work, *argv, PYTHONHASHSEED=case[0], PYTHONIOENCODING=case[1]), cases))
    assert {r.code for r in ran} == {0}, [(r.code, r.err[-300:]) for r in ran]
    utf8, utf8_again, ascii_, ascii_again = (r.out for r in ran)
    assert utf8 and utf8 == utf8_again and ascii_ == ascii_again and ascii_.isascii()
    assert m1.strict(utf8) == m1.strict(ascii_) and m1.strict(utf8)[BLOCK]["pairs"]


# ---------- section 5.5: the promise's rows ----------

ARRIVED = "from 0.6.0"
#: M3's keys in the layout ``test_lr_m1_contract.py`` reads (its readings (a) to (c)). A row here
#: must be on the page with this type and this presence; the page may name more.
M3_ROWS: list[tuple[str, str, str]] = [
    ("`runs`", "object", "always"),
    ("`runs.a`, `.b`", "string", "always"),
    ("`run_names`", "object", "always"),
    ("`run_names.a`, `.b`", "string", "always"),
    ("`cost`", "object", "always"),
    ("`cost.a`, `.b`", "object or null", "always"),
    ("`cost.<run>.agent_usd_per_rollout`, `.agent_usd`, `.compute_usd`, `.total_usd`", "number or null", "always"),
    ("`cost.<run>.agent_basis`", "string or null", "always"),
    ("`cost.<run>.rollouts`", "whole number", "always"),
]
BLOCK_ROWS: list[tuple[str, str, str]] = [
    ("`conversations`", "object or null", "only with `--conversations`"),
    ("`conversations.n_pairs`, `.n_changed`, `.n_only_a`, `.n_only_b`", "whole number", "always"),
    ("`conversations.pairs`", "list", "always"),
]
ROWS_OF = {m1.DIFF: [*M3_ROWS, *BLOCK_ROWS], m1.CHECK: M3_ROWS}


def m3_rows(schema: str) -> m1.Rows:
    return m1.read_rows([["Key", "Type", "Present"], *map(list, ROWS_OF[schema])], m3_rows, f"M3_ROWS, {schema}")


@pytest.mark.parametrize("schema", [m1.DIFF, m1.CHECK])
def test_the_promise_names_each_key_m3_adds_with_its_type_when_it_is_present_and_from_0_6_0(schema: str) -> None:
    """Section 5.5, LR-4: M3's keys join the page's tables, each a row of this type and this
    presence. In ``diff/1``'s own table the row of each new top-level key says it is from 0.6.0.
    ``check/1`` takes ``diff/1``'s rows but ``conversations``, which a check never has."""
    on_page, wanted = m1.page_rows(schema), m3_rows(schema)
    missing = [m1.shown(path) for path in wanted if path not in on_page]
    assert not missing, missing
    moved = {m1.shown(path): (on_page[path], row) for path, row in wanted.items() if on_page[path] != row}
    assert not moved, moved
    present = {line[0]: line[2] for line in m1.key_table(m1.DIFF)[1:]}
    undated = [name for name in (*NEW, BLOCK) if ARRIVED not in present.get(f"`{name}`", "")]
    assert not undated, undated
    if schema == m1.CHECK:
        assert (BLOCK,) not in on_page


def test_every_key_m3_adds_is_in_this_builds_documents_with_its_rows_type(world: World, replayed: Callable[[str], m1.Ran]) -> None:
    """S2's reading, on real documents: every row of ``M3_ROWS`` holds on the world's thirteen
    comparisons (the block asked for), on the pair with no shared seed (the block null), and on
    the corpus's comparison under ``--methods all``, where the keys are read at the top."""
    documents = {m3.pair_name(a, b): world.pair(a, b) for a, b in m3.PAIRS}
    documents["no seeds"] = ran_ok(m1.prove(world.work, "diff", "base", "fresh", "--json", "--conversations", "--store", "runs"))
    documents["a check"] = ran_ok(m1.prove(world.work, "check", "base", "unpriced", "--event", "violated", "--json", "--store", "runs"))
    documents[ALL_METHODS] = ran_ok(replayed(ALL_METHODS))
    found = {name: m1.problems(document, m3_rows(document["schema"])) for name, document in documents.items()}
    assert len(found) == 16 and not {name: lines for name, lines in found.items() if lines}, found


def test_the_promise_lists_the_option_and_says_the_block_is_never_saved_and_what_an_item_holds() -> None:
    """Section 5.5, reading (h): the page's options table lists ``--conversations`` for ``diff``
    (so S10 holds it to the help); what it says of ``conversations`` says it is never saved; and
    it names each key of an item of ``pairs``."""
    assert "--conversations" in m1.page_options()["diff"] and "--conversations" not in m1.page_options()["check"]
    said = said_of("stability.md", BLOCK)
    assert any("never saved" in part for part in said), said
    under = m1.section(m1.section(m1.page(), "named keys"), f"`{m1.DIFF}`", level=3)
    assert not [name for name in ("conversations.pairs", "config_hash", "replicate_index", "seed", "outcome", "t", "a", "b") if f"`{name}`" not in under]


# ---------- section 5.5: the other pages ----------


def read_page(page: str) -> str:
    return (DOCS / page).read_text(encoding="utf-8")


def said_of(page: str, name: str) -> list[str]:
    """Each paragraph, list item or table row of ``page`` that names ``name`` in backticks."""
    text = read_page(page)
    parts = [part for block in re.split(r"\n\s*\n", text) for part in (block.splitlines() if block.lstrip().startswith("|") else re.split(r"\n(?=- )", block))]
    return [" ".join(part.split()) for part in parts if f"`{name}`" in part and not part.lstrip().startswith(("```", "$ "))]


def test_the_page_of_diff_gives_the_option_the_three_keys_the_blocks_shape_its_size_and_that_it_is_never_saved() -> None:
    """Section 5.5, reading (h): ``docs/commands/diff.md`` has ``--conversations`` in its options
    list, in an item that says it needs ``--json``, names the block's four counts and ``pairs``
    and an item's keys, gives a size in KB or MB (the docs give the reckoning) and says the block
    is never saved; and it names ``runs``, ``run_names`` and ``cost``."""
    items = [part for part in said_of("commands/diff.md", "--conversations") if part.startswith("- `--conversations`")]
    assert len(items) == 1, items
    (item,) = items
    assert not [name for name in ("--json", BLOCK, *COUNTS, "pairs", "config_hash", "replicate_index", "seed", "outcome", "t") if f"`{name}`" not in item], item
    assert re.search(r"(with|needs) `--json`", item), item
    assert re.search(r"\d ?(KB|MB)\b", item) and "never saved" in item, item
    assert not [name for name in NEW if not said_of("commands/diff.md", name)]


def test_the_page_of_check_names_the_three_keys_and_no_option() -> None:
    assert not [name for name in NEW if not said_of("commands/check.md", name)]
    assert "--conversations" not in read_page("commands/check.md")


def test_the_artifact_format_page_lists_the_three_keys_of_a_saved_comparison_and_says_conversations_is_never_in_one() -> None:
    """Section 5.5: the comparison's top-level table names ``runs``, ``run_names`` and ``cost``,
    and one sentence of the page says ``conversations`` is never in a saved comparison."""
    table = m1.section(read_page("artifact-format.md"), "The comparison's top level", level=4)
    rows = [line for line in table.splitlines() if line.startswith("|")]
    assert not [name for name in NEW if not any(f"`{name}`" in row.split("|")[1] for row in rows)], rows[-4:]
    assert any("never" in part and "saved" in part for part in said_of("artifact-format.md", BLOCK))


def test_the_pairing_page_says_what_the_option_shows() -> None:
    """Section 5.5: one sentence of ``docs/concepts/pairing.md`` names ``--conversations``."""
    assert "--conversations" in read_page("concepts/pairing.md")


# ---------- section 9: the CHANGELOG ----------


def test_the_0_6_0_entry_says_what_diff_and_check_gained() -> None:
    """Section 9: one Added item of the 0.6.0 entry names ``diff --json`` and ``check --json``,
    the three keys and ``--conversations``."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(r"^## 0\.6\.0\b.*?$(.*?)(?=^## )", text, flags=re.M | re.S)
    assert found, "CHANGELOG.md has no 0.6.0 entry"
    added = re.search(r"^### Added\s*$(.*?)(?=^### |\Z)", found.group(1), flags=re.M | re.S)
    items = [" ".join(item.split()) for item in re.split(r"^- ", added.group(1) if added else "", flags=re.M)[1:]]
    named = [item for item in items if "`run_names`" in item]
    assert len(named) == 1, items
    assert not [word for word in ("diff --json", "check --json", "`runs`", "`cost`", "--conversations") if word not in named[0]], named[0]
