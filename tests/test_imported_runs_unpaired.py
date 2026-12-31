"""Two runs read in from another tool's results are two separate samples.

An import writes every run with one salt and the seed 0 on every row, and numbers a condition's
rows in the order its file lists them. Read as a pair, row 7 of one file was the twin of row 7 of
the other, so the same results in another order gave another verdict. A run whose backend starts
with ``import:`` holds no seeds, so it is never half of a pair: the default test takes the two runs
as separate samples, and the paired test on them is refused with the reason.

Nothing else changes. Two runs written on one salt by anything that is not an import, through
``Store`` or by a sweep, are still paired.

A sweep asked to pair with an imported run is refused while it is planned, before a rollout runs:
its plan would be sized as a pair that no comparison could then read as one.

The worked case is two tables of 800 results over four cases, 40 misses of 200 in each case before
and 66 of 200 in one case after. The rows of the second table come in three orders.
"""

from __future__ import annotations

import json
import random
import re
import shlex
import sys
import warnings
from collections.abc import Sequence
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.cli as cli
from pf6_support import drive
from poisson_prove import core
from poisson_prove.core import _ops
from poisson_prove.diff import NotPairable, UnpairedAnalysis, diff, multi_diff
from poisson_prove.episode import Episode
from poisson_prove.executor import PairMismatch, derive_seed, plan
from poisson_prove.sampler import SweepSpec
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.survival import censor

CASES = ("a", "b", "c", "d")
ROWS = 200
BEFORE = {case: 40 for case in CASES}
AFTER = {**BEFORE, "a": 66}
ORDERS = ("sorted", "shuffled", "reversed")
PAIRED_WORDS = "paired test on shared seeds"


def _table(misses: dict[str, int], order: str = "sorted") -> list[tuple[str, str]]:
    """The rows of one results table, a case and its outcome each, in ``order``."""
    rows = [(c, "missed" if i < misses[c] else "met") for c in CASES for i in range(ROWS)]
    if order == "shuffled":
        random.Random(3).shuffle(rows)
    elif order == "reversed":
        rows.reverse()
    return rows


def _write(
    store: Store, run_id: str, rows: Sequence[tuple[str, str]], *, day: int,
    backend: str = "import:table", salt: str = "import", seed: int | str | None = 0, year: int = 2026,
    target_id: str = "import/table",
) -> None:
    """``rows`` as one stored run: a condition's rows are numbered in the order given. ``seed`` is
    every row's seed, as an import writes it, None for a seed of its own on each, or "salt" for the
    seed a sweep on the salt gives."""
    store.create_run(
        RunManifest(
            run_id=run_id, target_id=target_id, t_unit="steps", run_salt=salt,
            axis_types={"case": "categorical"}, backend=backend, environment={},
            created_at=f"{year}-12-{day:02d}T09:00:00Z",
        )
    )
    seen = dict.fromkeys(CASES, 0)
    records = []
    for case, outcome in rows:
        k, seen[case] = seen[case], seen[case] + 1
        its_own = 1000 * CASES.index(case) + k
        given = {None: its_own, "salt": derive_seed(salt, config_hash({"case": case}), k)}.get(seed, seed)
        records.append(
            EpisodeRecord.from_episode(
                Episode(outcome=outcome, t=1.0, horizon=1.0), run_id=run_id, config={"case": case},
                seed=given,
                replicate_index=k, wall_time=0.0,
            )
        )
    store.append(run_id, records)
    store.mark_complete(run_id)


@pytest.fixture(scope="module")
def imported(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The table before and the table after in its three orders, each an imported run."""
    root = tmp_path_factory.mktemp("imported") / "store"
    store = Store(root)
    _write(store, "before", _table(BEFORE), day=1)
    for day, order in enumerate(ORDERS, start=2):
        _write(store, order, _table(AFTER, order), day=day)
    return root


def _run(root: Path, *argv: str) -> tuple[int, str, str]:
    out, err = StringIO(), StringIO()
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        code = cli.main(["--store", str(root), *argv], stdout=out, stderr=err, stdin=StringIO())
    return code, out.getvalue(), err.getvalue()


def _arms(root: Path, a: str, b: str) -> tuple[Any, Any, RunManifest, RunManifest]:
    store = Store(root)
    return store.read(a), store.read(b), store.manifest(a), store.manifest(b)


# ---------- the order of the rows ----------


def test_check_gives_one_answer_whatever_order_the_imported_rows_are_in(imported: Path) -> None:
    codes = {o: _run(imported, "check", "before", o, "--event", "missed", "--fail-on", "higher")[0] for o in ORDERS}
    assert codes == dict.fromkeys(ORDERS, 4), codes


@pytest.mark.parametrize("argv", [["diff"], ["serve", "--x", "case"]], ids=["diff", "serve"])
def test_the_whole_comparison_is_the_same_in_every_order(argv: list[str], imported: Path) -> None:
    """Every number of every condition, not only the verdict: no number is read off the rows'
    order."""
    documents = []
    for order in ORDERS:
        code, out, err = _run(imported, argv[0], "before", order, "--event", "missed", "--json", *argv[1:])
        assert code == 0, err
        payload = json.loads(out)
        payload = payload.get("diff", payload)
        documents.append({key: payload[key] for key in ("method", "seed_identity_match", "unpaired_analysis", "n_tests")})
    assert documents == [{"method": "fisher_bh", "seed_identity_match": False, "unpaired_analysis": False, "n_tests": 4}] * 3
    results = []
    for order in ORDERS:
        a, b, ma, mb = _arms(imported, "before", order)
        results.append(multi_diff(a, b, events=["missed"], method=None, manifest_a=ma, manifest_b=mb))
    first = results[0]
    for other in results[1:]:
        assert other.comparison_verdict() == first.comparison_verdict() == "higher"
        assert other.by_event["missed"].cells.to_dict("records") == first.by_event["missed"].cells.to_dict("records")


# ---------- the test that runs, and what is said about it ----------


def test_the_default_test_takes_two_imported_runs_as_separate_samples_and_no_line_says_seeds(imported: Path) -> None:
    for argv in (["diff"], ["check", "--fail-on", "higher"]):
        _, out, err = _run(imported, argv[0], "before", "sorted", "--event", "missed", *argv[1:])
        assert out.splitlines()[0].endswith("(two separate samples)"), out
        assert "two separate samples (Fisher), the default for runs not paired at sweep time" in out
        assert "seeds" not in out + err and "note:" not in err, out + err


@pytest.mark.parametrize("method", ["fisher_bh", "logrank_bh"])
def test_naming_a_test_for_separate_samples_warns_of_no_shared_seeds(method: str, imported: Path) -> None:
    a, b, ma, mb = _arms(imported, "before", "sorted")
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnpairedAnalysis)
        many = multi_diff(a, b, events=["missed"], method=method, manifest_a=ma, manifest_b=mb)  # type: ignore[arg-type]
        one = diff(censor(a, "missed"), censor(b, "missed"), event="missed", method=method, manifest_a=ma, manifest_b=mb)  # type: ignore[arg-type]
    for result in (many, one):
        assert (result.seed_identity_match, result.unpaired_analysis) == (False, False)


def test_report_and_serve_say_two_separate_samples_and_never_shared_seeds(imported: Path, tmp_path: Path) -> None:
    code, _, err = _run(imported, "report", "before", "sorted", "--event", "missed", "--x", "case", "--out", str(tmp_path / "out"))
    assert code == 0, err
    for name in ("report.md", "receipt.html"):
        text = (tmp_path / "out" / name).read_text(encoding="utf-8")
        assert "mcnemar" not in text.lower() and "share their seeds" not in text, name
    code, out, err = _run(imported, "serve", "before", "sorted", "--event", "missed", "--x", "case", "--json")
    assert code == 0 and "note:" not in err, err
    assert json.loads(out)["summary"]["pairing"]["line"] is None


def test_the_conversations_block_makes_no_pairs_of_imported_rows(imported: Path) -> None:
    code, out, err = _run(imported, "diff", "before", "sorted", "--event", "missed", "--json", "--conversations")
    assert code == 0, err
    document = json.loads(out)
    assert "conversations" in document and document["conversations"] is None


# ---------- the paired test asked for by name ----------


@pytest.mark.parametrize("argv", [
    ["diff"], ["check", "--fail-on", "higher"], ["serve", "--x", "case", "--json"], ["report", "--x", "case"],
])
def test_the_paired_test_on_imported_runs_is_refused_with_the_reason(argv: list[str], imported: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    code, out, err = _run(imported, argv[0], "before", "sorted", "--event", "missed", "--method", "mcnemar_bh", *argv[1:])
    assert code == 1, (out, err)
    said = err if err else out
    assert "before (import:table) and sorted (import:table)" in said, said
    assert "holds no seeds" in said and "the order its file lists them" in said, said
    assert list(tmp_path.iterdir()) == []


#: The commands that run every method, the paired test among them.
EVERY_METHOD = [["diff"], ["report", "--x", "case"]]


@pytest.mark.parametrize("argv", EVERY_METHOD)
def test_every_method_at_once_is_refused_on_imported_runs_too(argv: list[str], imported: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    code, out, err = _run(imported, argv[0], "before", "sorted", "--event", "missed", "--methods", "all", *argv[1:])
    assert code == 1 and "holds no seeds" in err + out, (out, err)


@pytest.mark.parametrize("page,places", [("CHANGELOG.md", 2), ("docs/stability.md", 1)])
def test_the_pages_name_every_command_that_stops_on_two_imported_runs(page: str, places: int) -> None:
    """Each paragraph that says two imported runs are two separate samples, and that ``--method
    mcnemar_bh`` stops on them, says it of the commands that run every method too."""
    text = (Path(__file__).resolve().parents[1] / page).read_text(encoding="utf-8")
    if page == "CHANGELOG.md":
        text = text.partition("\n## 0.7.5")[2].partition("\n## ")[0]
    parts = [" ".join(part.split()) for part in re.split(r"\n\n|\n- ", text)]
    said = [part for part in parts if "separate samples" in part and "`--method mcnemar_bh`" in part]
    assert len(said) == places, said
    for part in said:
        assert "`diff --methods all`" in part and "`report --methods all`" in part, part


def test_both_entry_points_refuse_the_paired_test_on_imported_runs(imported: Path) -> None:
    a, b, ma, mb = _arms(imported, "before", "sorted")
    with pytest.raises(NotPairable, match="holds no seeds"):
        multi_diff(a, b, events=["missed"], method="mcnemar_bh", manifest_a=ma, manifest_b=mb)
    with pytest.raises(NotPairable, match="holds no seeds"):
        diff(censor(a, "missed"), censor(b, "missed"), event="missed", method="mcnemar_bh", manifest_a=ma, manifest_b=mb)


# ---------- an imported run beside one that is not ----------


@pytest.mark.parametrize("salt", ["9f4a1c62d08e5b37", "import"], ids=["its own salt", "the imports' salt"])
def test_an_imported_run_against_a_run_of_this_store_is_two_samples(salt: str, tmp_path: Path) -> None:
    """Whichever of the two is imported, and even when the other took the imports' salt, as a sweep
    asked to pair with an imported run does. The refusal names the imported run alone."""
    store = Store(tmp_path)
    _write(store, "old", _table(BEFORE), day=1)
    _write(store, "swept", _table(AFTER), day=2, backend="local", salt=salt)
    for one, two in (("old", "swept"), ("swept", "old")):
        a, b, ma, mb = _arms(tmp_path, one, two)
        result = multi_diff(a, b, events=["missed"], method=None, manifest_a=ma, manifest_b=mb)
        assert (result.method, result.seed_identity_match, result.unpaired_analysis) == ("fisher_bh", False, False)
        with pytest.raises(NotPairable) as refused:
            multi_diff(a, b, events=["missed"], method="mcnemar_bh", manifest_a=ma, manifest_b=mb)
        if salt == "import":
            assert "old (import:table)" in str(refused.value) and "swept" not in str(refused.value)
        else:
            assert "needs matching run_salt" in str(refused.value)


@pytest.mark.parametrize("backend", ["local", "poisson-tasks", "import", "imported", "my-import:table"])
def test_runs_written_on_one_salt_by_anything_but_an_import_are_still_paired(backend: str, tmp_path: Path) -> None:
    """A tool that writes two runs of the same jobs through ``Store`` on one salt and the same seeds
    pairs them on purpose. Only a backend that starts with ``import:`` is an import."""
    store = Store(tmp_path)
    _write(store, "one", _table(BEFORE), day=1, backend=backend, salt="jobs", seed=None)
    _write(store, "two", _table(AFTER), day=2, backend=backend, salt="jobs", seed=None)
    a, b, ma, mb = _arms(tmp_path, "one", "two")
    result = multi_diff(a, b, events=["missed"], method=None, manifest_a=ma, manifest_b=mb)
    assert (result.method, result.seed_identity_match) == ("mcnemar_bh", True)
    _, out, _ = _run(tmp_path, "diff", "one", "two", "--event", "missed")
    assert out.splitlines()[0].endswith(f"({PAIRED_WORDS})"), out
    assert core.view(core.open_store(str(tmp_path)), "runs/two.html").document["paired_with"] == "one"


# ---------- the dashboard and the terminal app ----------


def test_the_dashboard_pairs_no_imported_run_with_another(imported: Path) -> None:
    opened = core.open_store(str(imported))
    for run in ("before", *ORDERS):
        document = core.view(opened, f"runs/{run}.html").document
        assert document["paired_with"] is None and "paired_with_name" not in document, run
    assert core.view(opened, "home").document["latest_run"]["paired_with"] is None


def test_a_run_is_paired_with_the_newest_run_on_its_salt_that_is_not_an_import(tmp_path: Path) -> None:
    store = Store(tmp_path)
    _write(store, "swept", _table(BEFORE), day=1, backend="local")
    _write(store, "read-in", _table(BEFORE), day=2)
    _write(store, "again", _table(AFTER), day=3, backend="local")
    opened = core.open_store(str(tmp_path))
    assert core.view(opened, "runs/again.html").document["paired_with"] == "swept"


@pytest.mark.parametrize("backend, says", [
    ("import:table", "no: an imported run holds no seeds"),
    ("local", "yes: the two runs share their seeds"),
])
def test_the_terminal_apps_compare_screen_says_whether_the_two_runs_pair(backend: str, says: str, tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    _write(store, "one", _table(BEFORE), day=1, backend=backend)
    _write(store, "two", _table(AFTER), day=2, backend=backend)

    async def scenario(s: Any) -> str:
        await s.press("c")
        text = (await s.wait_title("compare")).text()
        await s.press("q")
        return str(text)

    _, text = drive(scenario, cwd=tmp_path, store="store", size=(120, 40))
    assert says in text, text


# ---------- a sweep asked to pair with an imported run ----------

SPEC = """target_id = "{target_id}"
target = "pairs_with_no_import:rollout"
t_unit = "steps"
replicates = 200

[axes.case]
type = "categorical"
values = ["a", "b"]

[declare]
failures = ["missed"]
"""
ROLLOUT = """from pathlib import Path

from poisson_prove import Episode


def rollout(cfg, seed):
    Path("called").touch()
    return Episode(outcome="missed" if seed % 5 == 0 else "met", t=1, horizon=1)
"""


@pytest.fixture
def agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with a spec, a rollout that leaves the file ``called`` when it runs, and a store
    whose one run is an imported table."""
    folder = tmp_path / "agent"
    folder.mkdir()
    (folder / "prove.toml").write_text(SPEC.format(target_id="agent"), encoding="utf-8")
    (folder / "pairs_with_no_import.py").write_text(ROLLOUT, encoding="utf-8")
    _write(Store(folder / "prove-runs"), "table", _table(BEFORE), day=1)
    monkeypatch.chdir(folder)
    # Each test's rollout is a file of its own folder, under one module name.
    monkeypatch.delitem(sys.modules, "pairs_with_no_import", raising=False)
    return folder


def _here(*argv: str) -> tuple[int, str, str]:
    out, err = StringIO(), StringIO()
    code = cli.main(list(argv), stdout=out, stderr=err, stdin=StringIO())
    return code, out.getvalue(), err.getvalue()


def _nexts(err: str) -> list[list[str]]:
    """Each ``next:`` command of a refusal, as the words a shell passes."""
    return [shlex.split(line.split("next: ", 1)[1])[1:] for line in err.splitlines() if line.startswith("  next: ")]


def _stored(folder: Path) -> set[str]:
    return {p.parent.name for p in (folder / "prove-runs").glob("*/manifest.json")}


@pytest.mark.parametrize("ask", [["--dry-run"], ["--yes"], ["--dry-run", "--json"]], ids=" ".join)
@pytest.mark.parametrize("pair", [["--pair-with", "table"], ["--pair-with", "latest"], ["--pair-with=latest"]], ids=" ".join)
def test_a_sweep_paired_with_an_imported_run_is_refused_at_its_plan(agent: Path, ask: list[str], pair: list[str]) -> None:
    """Exit 1 for the dry run and the sweep alike, whether the run is named or is what ``latest``
    finds: the refusal names the run and why, nothing is stored and no rollout is called. Its
    ``next:`` is the sweep as typed, paired with nothing, and it runs."""
    code, out, err = _here("sweep", *pair, *ask)
    assert code == 1, (out, err)
    assert 'run "table" was imported (import:table) and holds no seeds' in err
    assert ("--pair-with latest: run" in err) == ("latest" in pair[-1])
    assert _stored(agent) == {"table"} and not (agent / "called").exists()
    if "--json" in ask:
        document = json.loads(out)
        assert (document["verdict"], document["reason"]) == ("refused", "run")
        assert [shlex.split(line)[1:] for line in document["next"]] == [["sweep", *ask]]
    assert _nexts(err) == [["sweep", *ask]]
    code, out, err = _here(*_nexts(err)[0])
    assert code == 0, (out, err)
    assert (agent / "called").exists() == ("--yes" in ask)


def test_latest_finding_an_import_offers_the_last_sweep_that_can_be_paired(agent: Path) -> None:
    """The newest run is an import and an older one is a sweep of the same target: the first
    ``next:`` names that sweep, and the sweep it gives takes its salt. A sweep of another target,
    newer than both, is not offered, nor is an import of the same target, and naming the import by its
    own name offers no other run."""
    assert _here("sweep", "--yes", "--name", "baseline")[0] == 0
    (baseline,) = _stored(agent) - {"table"}
    (agent / "other.toml").write_text(SPEC.format(target_id="another"), encoding="utf-8")
    assert _here("sweep", "other.toml", "--yes", "--name", "elsewhere")[0] == 0
    store = Store(agent / "prove-runs")
    for day, run in enumerate(("older", "newest"), start=1):
        _write(store, run, _table(BEFORE), day=day, year=2099, target_id="agent")
    before = _stored(agent)
    code, _, err = _here("sweep", "--pair-with", "latest", "--yes")
    assert code == 1 and 'run "newest" was imported' in err, err
    assert _nexts(err) == [["sweep", "--pair-with", "baseline", "--yes"], ["sweep", "--yes"]]
    code, _, named = _here("sweep", "--pair-with", "newest", "--yes")
    assert code == 1 and _nexts(named) == [["sweep", "--yes"]]
    assert _stored(agent) == before
    assert _here(*_nexts(err)[0])[0] == 0
    (paired,) = _stored(agent) - before
    assert store.manifest(paired).run_salt == store.manifest(baseline).run_salt


def test_latest_offers_no_sweep_that_counts_time_in_another_unit(agent: Path) -> None:
    """A sweep in another ``t_unit`` cannot be paired with either, so it is not the ``next:``."""
    (agent / "seconds.toml").write_text(SPEC.format(target_id="agent").replace('"steps"', '"seconds"'), encoding="utf-8")
    assert _here("sweep", "seconds.toml", "--yes")[0] == 0
    _write(Store(agent / "prove-runs"), "newest", _table(BEFORE), day=1, year=2099)
    code, _, err = _here("sweep", "--pair-with", "latest", "--dry-run")
    assert code == 1 and _nexts(err) == [["sweep", "--dry-run"]], err


def test_the_executors_own_plan_refuses_an_imported_partner_and_no_other(tmp_path: Path) -> None:
    """The rule is the plan's, so a caller of ``executor.plan`` meets it too; a run written on the
    same salt by anything but an import, with the seeds that salt gives, is still a partner."""
    store = Store(tmp_path / "store")
    _write(store, "table", _table(BEFORE), day=1)
    _write(store, "own", _table(BEFORE), day=2, backend="local", seed="salt")
    spec = SweepSpec.build([{"case": "a"}], target_id="agent", t_unit="steps", replicates=5)
    with pytest.raises(PairMismatch, match="was imported"):
        plan(spec, store, pair_with="table")
    assert plan(spec, store, pair_with="own").run_salt == "import"


def test_a_resumed_sweep_takes_no_imported_run_for_its_pair(tmp_path: Path) -> None:
    """A resumed sweep ends on the comparison with the run it was paired with, looked up by the
    salt. An imported run on that salt, newer than the partner, is not it."""
    store = Store(tmp_path / "store")
    for day, (run, backend) in enumerate((("base", "local"), ("table", "import:table"), ("mine", "local")), start=1):
        _write(store, run, _table(BEFORE), day=day, backend=backend, salt="shared")
    index = _ops._index(_ops._opened(store))
    assert _ops._earlier_pair(store, index, "mine") == "base"
    assert _ops._earlier_pair(store, index, "table") is None
