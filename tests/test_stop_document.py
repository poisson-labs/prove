"""What ``sweep --json`` prints when a sweep stops or fails, and what it leaves beside it.

The rule: every ending of ``sweep --json`` with exit 3, and every ending with exit 130, prints one
``poisson-prove.sweep/1`` document. After the run is written the document names the run and counts
what the store holds. ``verdict`` is ``failed`` exactly when ``stopped_by`` is ``error`` and
``stopped`` for every other stop; ``signal`` names the first stop signal when one came. Stderr is
as it was: one ``error:`` line for an error, no ``next:`` line. Without ``--json`` an error after
work started prints ``failed`` where a stop prints ``stopped``. An unexpected failure after the run
is written closes the run's ``events.jsonl`` with an ``interrupted`` line.

Each ending is a real ``poisson-prove`` process (``stop_support``): the target raises, exits or
holds at a counted rollout, or the store it writes to raises at a counted write.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from rb_cloud_support import PRICE, CloudWorld, Pool, cloud_table, world
from stop_support import (
    HOOK_APPEND,
    HOOK_CREATE,
    HOOK_EVENT,
    HOOKS_BREAK,
    REPO,
    SWEEP,
    Child,
    events,
    folder,
    manifest_file,
    reap,
    rows,
    run,
    run_ids,
    stop,
    the_store,
)

JSON = (*SWEEP, "--json")
BATCH = ("--batch-size", "4")
MODAL = ("--backend", "modal")
TIMEOUT = ("--episode-timeout", "600")
EVERY = "1,2,3,4,5,6,7,8"
IMPORT_HOLDS = '_note("marker.txt", str(os.getpid()))\ntime.sleep(600)\n'

BARE = {"schema", "verdict", "sentence", "next"}
PLAN = {"plan", "cost", "run_salt", "target_file", "design_mde", "design_paired"}
#: The keys of a sweep's document once its run is written.
FULL = BARE | PLAN | {
    "run_id", "run_name", "status", "rows", "with_outcome", "no_outcome", "timed_out", "wall_time_s",
    "stopped_by", "outcomes",
}
OF_A_RUN = FULL - BARE - PLAN - {"stopped_by"}


class Ending(NamedTuple):
    """One way ``sweep --json`` ends: what is run, and what it prints."""

    code: int
    verdict: str
    #: The word, None for a null, or "" when the key is not there.
    stopped_by: str | None
    #: "run" once the run is written, "plan" when only the plan was made, "" before the plan.
    reached: str
    argv: tuple[str, ...] = ()
    env: dict[str, str] = {}
    at_import: str = ""
    modal: bool = False
    #: A file run in the command's own process before it starts.
    hooks: str = ""
    #: The signal sent once the target holds, or "" for a command left to end by itself.
    send: str = ""
    status: str = "partial"


ENDINGS: dict[str, Ending] = {
    # Unchanged endings.
    "ran to the end": Ending(0, "done", None, "run", status="complete"),
    "stopped at --max-rollouts": Ending(3, "stopped", "max_rollouts", "run", ("--max-rollouts", "3")),
    "every rollout errored": Ending(3, "stopped", None, "run", env={"ERR_AT": EVERY}, status="complete"),
    "the first batch had no outcome": Ending(
        3, "stopped", "first_batch_errored", "run", MODAL, {"ERR_AT": "1,2,3,4"}, modal=True),
    # An error after the run is written.
    "the store refuses a write": Ending(
        3, "failed", "error", "run", BATCH, {"APPEND": "2:known"}, HOOK_APPEND),
    "the store breaks at a write": Ending(
        3, "failed", "error", "run", BATCH, {"APPEND": "2:unexpected"}, HOOK_APPEND),
    "the store breaks at a write, timeout path": Ending(
        3, "failed", "error", "run", (*BATCH, *TIMEOUT), {"APPEND": "2:unexpected"}, HOOK_APPEND),
    "the store breaks at a write, Modal": Ending(
        3, "failed", "error", "run", MODAL, {"APPEND": "2:unexpected"}, HOOK_APPEND, modal=True),
    "a rollout calls sys.exit(7)": Ending(3, "failed", "error", "run", env={"EXIT_AT": "3:7"}),
    "a rollout calls sys.exit(0)": Ending(3, "failed", "error", "run", env={"EXIT_AT": "3:0"}),
    # A failure with no run written.
    # An import that raises an error is refused, exit 1 (``test_refused_dry_run.py``, SR.64).
    "the import calls sys.exit(0)": Ending(3, "failed", "error", "", at_import="sys.exit(0)"),
    "the run cannot be created": Ending(3, "failed", "error", "plan", at_import=HOOK_CREATE),
    "a dry run breaks": Ending(3, "failed", "error", "", ("--dry-run",), {"BREAK": "plan"}, hooks=HOOKS_BREAK),
    "a trial call breaks": Ending(3, "failed", "error", "plan", ("--try",), {"BREAK": "try"}, hooks=HOOKS_BREAK),
    # An interrupt.
    "SIGINT during a rollout": Ending(130, "stopped", "interrupt", "run", env={"HOLD_AT": "4"}, send="SIGINT"),
    "SIGTERM during a rollout": Ending(130, "stopped", "interrupt", "run", env={"HOLD_AT": "4"}, send="SIGTERM"),
    "SIGHUP during a rollout": Ending(130, "stopped", "interrupt", "run", env={"HOLD_AT": "4"}, send="SIGHUP"),
    "SIGTERM during a batch on Modal": Ending(
        130, "stopped", "interrupt", "run", MODAL, {"HOLD_AT": "6"}, modal=True, send="SIGTERM"),
    "a rollout raises KeyboardInterrupt": Ending(130, "stopped", "interrupt", "run", env={"RAISE_AT": "3"}),
    "SIGTERM while a dry run imports": Ending(
        130, "stopped", "interrupt", "", ("--dry-run",), at_import=IMPORT_HOLDS, send="SIGTERM"),
    "SIGINT while a dry run imports": Ending(
        130, "stopped", "interrupt", "", ("--dry-run",), at_import=IMPORT_HOLDS, send="SIGINT"),
    "the import raises KeyboardInterrupt": Ending(
        130, "stopped", "interrupt", "", at_import="raise KeyboardInterrupt"),
    # Endings that print no stop document.
    "a refused dry run": Ending(1, "refused", "", "", ("--dry-run", "--max-rollouts", "8")),
    "the command line is wrong": Ending(2, "", "", "", ("--no-such-option",)),
}
#: The power gate refuses the dry run above once ``--max-mde`` is taken away.
NO_MAX_MDE = ("--store", "store", "sweep", "prove.toml", "--target", "held:rollout", "--yes", "--json")
#: The ``stopped_by`` words these endings print; ``stop_cost`` is printed on a cloud account only.
WORDS = {"max_rollouts", "first_batch_errored", "stop_cost", "error", "interrupt"}


def ended(base: Path, name: str, *, as_json: bool = True) -> tuple[int, Child]:
    """The ending run in ``base``: the exit code and the finished command."""
    ending = ENDINGS[name]
    folder(base, at_import=ending.at_import, modal=ending.modal)
    words = NO_MAX_MDE if name == "a refused dry run" else JSON
    argv = [word for word in (*words, *ending.argv) if as_json or word != "--json"]
    more: dict[str, Any] = dict(ending.env)
    if ending.hooks:
        hooks = base / "hooks.py"
        hooks.write_text(ending.hooks, encoding="utf-8")
        more["hooks"] = hooks
    try:
        if ending.send:
            return stop(base, argv, ending.send, **more)
        return run(base, argv, **more)
    finally:
        reap(base)


def named(endings: Any) -> list[str]:
    return [name for name, ending in ENDINGS.items() if endings(ending)]


def one_run(base: Path) -> str:
    (run_id,) = run_ids(base)
    return run_id


def assert_names_the_run(base: Path, doc: dict[str, Any], status: str = "partial") -> str:
    """The document names the one run in the store and counts what the store holds."""
    run_id = one_run(base)
    store = the_store(base)
    assert doc["run_id"] == run_id and isinstance(doc["run_name"], str) and doc["run_name"], doc
    assert doc["status"] == status == store.manifest(run_id).status, (doc["status"], store.manifest(run_id).status)
    tally = store.tally(run_id)
    assert doc["rows"] == len(rows(base, run_id)) == tally.rows, (doc["rows"], tally)
    assert (doc["with_outcome"], doc["no_outcome"], doc["timed_out"]) == (
        tally.with_outcome, tally.no_outcome, tally.timed_out), (doc, tally)
    return run_id


# ---------- SR.20, SR.21: an error Prove names, after rows were kept ----------


def test_sr20_an_error_after_rows_were_kept_exits_3_and_prints_the_failed_document_of_the_run(tmp_path: Path) -> None:
    code, child = ended(tmp_path, "the store refuses a write")
    assert code == 3, (code, child.report())
    doc = child.document()
    assert doc["schema"] == "poisson-prove.sweep/1"
    assert (doc["verdict"], doc["stopped_by"]) == ("failed", "error"), doc
    assert_names_the_run(tmp_path, doc)
    assert doc["rows"] == 4, doc
    assert set(doc) == FULL, sorted(set(doc) ^ FULL)


def test_sr21_stderr_under_json_holds_the_one_error_line_naming_the_run_and_no_next_line(tmp_path: Path) -> None:
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, [*JSON, *BATCH], APPEND="2:known-next")
    assert code == 3, (code, child.report())
    (error,) = child.error_lines()
    assert "the disk the store is on is full" in error and error.endswith(f'(run "{one_run(tmp_path)}")'), error
    assert not [line for line in child.stderr.splitlines() if line.lstrip().startswith("next:")], child.report()


def test_sr21_the_documents_next_holds_the_errors_commands_and_then_the_resume(tmp_path: Path) -> None:
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, [*JSON, *BATCH], APPEND="2:known-next")
    assert code == 3, (code, child.report())
    first, resume = child.document()["next"]
    assert first == "df -h", first
    assert resume.startswith("poisson-prove sweep") and "--resume" in resume, resume


# ---------- SR.22, SR.23: a target that ends the process, and an unexpected failure ----------


@pytest.mark.parametrize("name", named(lambda e: e.code == 3 and e.verdict == "failed" and e.reached == "run"))
def test_sr22_a_failure_after_the_run_is_written_exits_3_with_the_failed_document_of_the_run(
    tmp_path: Path, name: str
) -> None:
    """A rollout that calls ``sys.exit`` on the serial path, and something nobody expected on each
    backend: one document, ``failed`` by ``error``, naming the run, and one ``error:`` line."""
    code, child = ended(tmp_path, name)
    assert code == 3, (code, child.report())
    doc = child.document()
    assert (doc["verdict"], doc["stopped_by"]) == ("failed", "error"), doc
    assert_names_the_run(tmp_path, doc)
    assert set(doc) == FULL, sorted(set(doc) ^ FULL)
    assert len(child.error_lines()) == 1, child.report()


@pytest.mark.parametrize("path", ["timeout", "modal"])
def test_sr22_sys_exit_in_a_rollout_stays_an_errored_row_where_the_rollout_has_a_process_of_its_own(
    tmp_path: Path, path: str
) -> None:
    folder(tmp_path, modal=path == "modal")
    code, child = run(tmp_path, [*JSON, *(MODAL if path == "modal" else TIMEOUT)], EXIT_AT="6:7")
    assert code == 0, (code, child.report())
    doc = child.document()
    assert (doc["verdict"], doc["rows"], doc["no_outcome"]) == ("done", 8, 1), doc


@pytest.mark.parametrize("name", named(lambda e: e.code == 3 and e.reached != "run"))
def test_sr23_a_failure_with_no_run_written_exits_3_with_the_failed_document_and_no_run(
    tmp_path: Path, name: str
) -> None:
    code, child = ended(tmp_path, name)
    assert code == 3, (code, child.report())
    doc = child.document()
    assert (doc["schema"], doc["verdict"], doc["stopped_by"]) == ("poisson-prove.sweep/1", "failed", "error"), doc
    assert isinstance(doc["sentence"], str) and isinstance(doc["next"], list), doc
    assert not set(doc) & (OF_A_RUN | {"call", "signal", "try"}), sorted(doc)
    if ENDINGS[name].reached == "plan":
        assert {"plan", "cost"} <= set(doc) <= BARE | {"stopped_by"} | PLAN, sorted(doc)
    else:
        assert set(doc) == BARE | {"stopped_by"}, sorted(doc)
    assert run_ids(tmp_path) == []
    assert len(child.error_lines()) == 1, child.report()


# ---------- SR.25, SR.26, SR.27: an interrupt ----------


@pytest.mark.parametrize("name", named(lambda e: e.code == 130 and e.reached == "run"))
def test_sr25_an_interrupt_after_the_run_is_written_prints_the_full_stop_document(tmp_path: Path, name: str) -> None:
    """``signal`` names the signal sent; a rollout that raises ``KeyboardInterrupt`` itself gives the
    same document without it."""
    code, child = ended(tmp_path, name)
    assert code == 130, (code, child.report())
    doc = child.document()
    assert (doc["verdict"], doc["stopped_by"]) == ("stopped", "interrupt"), doc
    assert_names_the_run(tmp_path, doc)
    sent = ENDINGS[name].send
    assert set(doc) == FULL | ({"signal"} if sent else set()), sorted(set(doc) ^ FULL)
    if sent:
        assert doc["signal"] == sent, doc["signal"]
    (resume,) = doc["next"]
    assert resume.startswith("poisson-prove sweep") and "--resume" in resume, resume
    assert child.error_lines() == [], child.report()


@pytest.mark.parametrize(("first", "second"), [("SIGINT", "SIGTERM"), ("SIGTERM", "SIGINT"), ("SIGHUP", "SIGTERM")])
def test_sr25_signal_names_the_first_signal_of_two(tmp_path: Path, first: str, second: str) -> None:
    """The sixth rollout is interrupted by ``first``; ``second`` comes as the stop writes its part."""
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, JSON, SIGNAL_AT=f"6:{first}", SIGNAL_THEN="600", APPEND=f"stop:signal-before:{second}")
    assert code == 130, (code, child.report())
    doc = child.document()
    assert (doc["stopped_by"], doc["signal"]) == ("interrupt", first), doc


@pytest.mark.parametrize("as_json", [True, False], ids=["json", "text"])
@pytest.mark.parametrize("second", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_sr26_a_signal_while_the_interrupted_line_is_written_does_not_say_nothing_was_written(
    tmp_path: Path, second: str, as_json: bool
) -> None:
    """The fourth rollout is interrupted; a second signal comes as ``interrupted`` goes into the
    run's event log. The run exists and holds three rows, and the ending says so."""
    folder(tmp_path, at_import=HOOK_APPEND + HOOK_EVENT)
    argv = JSON if as_json else SWEEP
    code, child = run(tmp_path, argv, SIGNAL_AT="4:SIGINT", SIGNAL_THEN="600", EVENT=f"interrupted:{second}")
    assert (tmp_path / "fired.txt").read_text(encoding="utf-8").split("\n")[0] == "event interrupted", child.report()
    assert code == 130, (code, child.report())
    assert "nothing was written" not in child.stdout + child.stderr, child.report()
    run_id = one_run(tmp_path)
    assert the_store(tmp_path).count(run_id) == 3
    assert events(tmp_path, run_id)[-1]["kind"] == "interrupted"
    if as_json:
        doc = child.document()
        assert doc["run_id"] == run_id and doc["rows"] == 3 and doc["signal"] == "SIGINT", doc
    else:
        assert any(line.startswith("stopped  interrupted: 3 of 8") for line in child.stdout.splitlines()), child.report()


@pytest.mark.parametrize("name", named(lambda e: e.code == 130 and e.reached != "run"))
def test_sr27_an_interrupt_before_the_run_is_written_prints_the_bare_document_with_what_stopped_it(
    tmp_path: Path, name: str
) -> None:
    code, child = ended(tmp_path, name)
    assert code == 130, (code, child.report())
    doc = child.document()
    sent = ENDINGS[name].send
    assert set(doc) == BARE | {"stopped_by"} | ({"signal"} if sent else set()), sorted(doc)
    assert (doc["verdict"], doc["stopped_by"]) == ("stopped", "interrupt"), doc
    if sent:
        assert doc["signal"] == sent, doc
    assert run_ids(tmp_path) == []


# ---------- SR.28, SR.29, SR.58: every ending ----------


@pytest.mark.parametrize("name", list(ENDINGS)[:4])
def test_sr28_the_documents_of_the_unchanged_endings_are_key_for_key_what_they_were(tmp_path: Path, name: str) -> None:
    ending = ENDINGS[name]
    code, child = ended(tmp_path, name)
    assert code == ending.code, (code, child.report())
    doc = child.document()
    assert list(doc) == [
        "schema", "verdict", "sentence", "run_id", "run_name", "plan", "cost", "run_salt", "target_file",
        "design_mde", "design_paired", "status", "rows", "with_outcome", "no_outcome", "timed_out",
        "wall_time_s", "stopped_by", "outcomes", "next",
    ], list(doc)
    assert (doc["verdict"], doc["stopped_by"]) == (ending.verdict, ending.stopped_by), doc
    assert_names_the_run(tmp_path, doc, ending.status)


@pytest.mark.parametrize("name", list(ENDINGS))
def test_sr29_stdout_is_exactly_one_document_or_for_exit_2_empty(tmp_path: Path, name: str) -> None:
    ending = ENDINGS[name]
    code, child = ended(tmp_path, name)
    assert code == ending.code, (code, child.report())
    if code == 2:
        assert child.stdout == "", child.report()
    else:
        doc = child.document()
        assert doc["schema"] == "poisson-prove.sweep/1" and doc["verdict"] == ending.verdict, doc


@pytest.mark.parametrize("name", named(lambda e: e.code in (3, 130)))
def test_sr58_the_verdict_is_failed_exactly_when_stopped_by_is_error_and_no_stop_document_has_call(
    tmp_path: Path, name: str
) -> None:
    ending = ENDINGS[name]
    code, child = ended(tmp_path, name)
    assert code == ending.code, (code, child.report())
    doc = child.document()
    assert doc["stopped_by"] == ending.stopped_by, doc
    assert (doc["verdict"] == "failed") == (doc["stopped_by"] == "error"), doc
    assert doc["verdict"] == ("failed" if code == 3 and ending.stopped_by == "error" else "stopped"), doc
    assert "call" not in doc, sorted(doc)


def test_sr58_the_failed_document_of_a_trial_call_is_what_it_was(tmp_path: Path) -> None:
    folder(tmp_path)
    code, child = run(tmp_path, [*JSON, "--try"], ERR_AT="1")
    assert code == 1, (code, child.report())
    doc = child.document()
    assert list(doc) == ["schema", "verdict", "sentence", "call", "next"], list(doc)
    assert doc["verdict"] == "failed" and isinstance(doc["call"], dict), doc


# ---------- SR.30: the page's words ----------


def page_words() -> list[str | None]:
    """The first column of the table headed ``stopped_by`` on the promise page."""
    lines = (REPO / "docs" / "stability.md").read_text(encoding="utf-8").splitlines()
    heads = [
        i for i, line in enumerate(lines[:-1])
        if re.match(r"\|\s*`stopped_by`\s*\|", line) and re.match(r"\|\s*:?-+", lines[i + 1])
    ]
    assert len(heads) == 1, f"{len(heads)} tables headed `stopped_by` on docs/stability.md"
    words: list[str | None] = []
    for line in lines[heads[0] + 2:]:
        if not line.startswith("|"):
            break
        cell = line.split("|")[1].strip()
        word = re.fullmatch(r"`([a-z_]+)`", cell)
        assert word or cell == "null", cell
        words.append(word.group(1) if word else None)
    return words


def test_sr30_the_page_lists_the_words_the_endings_print_and_no_other() -> None:
    words = page_words()
    assert {word for word in words if word} == WORDS, words
    assert None in words
    printed = {ending.stopped_by for ending in ENDINGS.values() if ending.stopped_by}
    assert printed | {"stop_cost"} == WORDS, printed


# ---------- SR.31: the manifest ----------


@pytest.mark.parametrize(
    "name",
    ["stopped at --max-rollouts", "the store refuses a write", "SIGINT during a rollout",
     "SIGTERM during a rollout", "the first batch had no outcome"],
)
def test_sr31_a_runs_manifest_records_what_stopped_it_for_a_first_batch_with_no_outcome_only(
    tmp_path: Path, name: str
) -> None:
    ended(tmp_path, name)
    run_id = one_run(tmp_path)
    word = "first_batch_errored" if name == "the first batch had no outcome" else None
    assert manifest_file(tmp_path, run_id).get("stopped_by") == word
    code, listed = run(tmp_path, ["--store", "store", "runs", "--json"])
    assert code == 0, (code, listed.report())
    (entry,) = listed.document()["runs"]
    assert entry.get("stopped_by") == word and ("stopped_by" in entry) == (word is not None), entry


# ---------- SR.59: without --json ----------


def test_sr59_without_json_an_error_after_rows_were_kept_prints_failed_and_its_next_lines(tmp_path: Path) -> None:
    folder(tmp_path, at_import=HOOK_APPEND)
    code, child = run(tmp_path, [*SWEEP, *BATCH], APPEND="2:known-next")
    assert code == 3, (code, child.report())
    out = child.stdout.splitlines()
    (failed,) = [i for i, line in enumerate(out) if line.startswith("failed  ")]
    assert not [line for line in out if line.startswith("stopped  ")], child.report()
    after = [line.strip() for line in out[failed + 1:]]
    assert after[0] == "next: df -h" and "--resume" in after[1] and after[1].startswith("next: "), after
    (error,) = child.error_lines()
    assert "the disk the store is on is full" in error, error


def test_sr59_without_json_a_sweep_stopped_at_max_rollouts_prints_stopped(tmp_path: Path) -> None:
    code, child = ended(tmp_path, "stopped at --max-rollouts", as_json=False)
    assert code == 3, (code, child.report())
    out = child.stdout.splitlines()
    assert [line for line in out if line.startswith("stopped  ")] and not [
        line for line in out if line.startswith("failed  ")], child.report()


# ---------- SR.60: the run's events after an unexpected failure ----------


@pytest.mark.parametrize(
    ("argv", "env", "modal"),
    [
        (BATCH, {"APPEND": "2:unexpected"}, False),
        (BATCH, {"APPEND": "1:unexpected"}, False),
        ((), {"EXIT_AT": "1:7"}, False),
        ((), {"EXIT_AT": "6:7"}, False),
        (MODAL, {"APPEND": "2:unexpected"}, True),
    ],
    ids=["a-later-write", "the-first-write", "sys.exit-first-rollout", "sys.exit-later", "modal"],
)
def test_sr60_an_unexpected_failure_after_the_run_is_written_closes_the_runs_events(
    tmp_path: Path, argv: tuple[str, ...], env: dict[str, str], modal: bool
) -> None:
    folder(tmp_path, at_import=HOOK_APPEND, modal=modal)
    code, child = run(tmp_path, [*JSON, *argv], **env)
    assert code == 3, (code, child.report())
    run_id = one_run(tmp_path)
    log = events(tmp_path, run_id)
    assert [event["kind"] for event in log[:2]] == ["planned", "started"], log
    last = log[-1]
    assert last["kind"] == "interrupted", [event["kind"] for event in log]
    assert last["detail"]["kept"] == the_store(tmp_path).count(run_id), last
    assert last["detail"]["status"] == "partial" and isinstance(last["detail"]["error"], str), last


# ---------- SR.24, SR.59: the spend reaching stop_cost on a cloud account ----------


@pytest.fixture(scope="module")
def pool() -> Any:
    shared = Pool(2)
    yield shared
    shared.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


def run_folders(w: CloudWorld) -> list[str]:
    return [p.name for p in w.store.iterdir() if p.is_dir() and not p.name.startswith(".")]


def ended_clean(w: CloudWorld) -> list[str]:
    problems = []
    if w.listed_nodes():
        problems.append(f"nodes still listed: {w.listed_nodes()}")
    if w.alive_heads():
        problems.append(f"a coordinator is alive: {w.alive_heads()}")
    record = w.record()
    if record is not None and record.get("state") != "stopped":
        problems.append(f"the record reads {record.get('state')!r}")
    return problems

def spend_stop(w: CloudWorld, *args: str) -> Any:
    """A sweep of slow rollouts whose spend passes ``stop_cost`` while its job runs."""
    # 12 s after the start, the 2 min allowance aside: the nodes are up and the job, 8 rollouts of
    # 4 s two at a time, is not yet done.
    w.write_spec(table=cloud_table(stop_cost=132 * PRICE / 3600, max_cost=1.0, est_seconds_per_episode=0.01),
                 cells=("a", "b"), replicates=4)
    return w.sweep(*args, target="bu_targets.cloud:slower")


def test_sr24_the_spend_reaching_stop_cost_exits_3_and_prints_the_document_stopped_by_stop_cost(w: CloudWorld) -> None:
    done = spend_stop(w, "--json")
    assert done.code == 3, done
    assert done.out.strip(), done
    doc = json.loads(done.out)
    assert (doc["verdict"], doc["stopped_by"]) == ("stopped", "stop_cost"), doc
    assert "signal" not in doc and "call" not in doc, sorted(doc)
    (run,) = run_folders(w)
    assert doc["run_id"] == run and doc["status"] == "partial", doc
    from poisson_prove.store import Store

    assert doc["rows"] == Store(w.store).count(run), doc
    assert len(done.errors) == 1 and "next:" not in done.err, done
    assert ended_clean(w) == [], done


def test_sr59_the_spend_reaching_stop_cost_prints_stopped_without_json(w: CloudWorld) -> None:
    done = spend_stop(w)
    assert done.code == 3, done
    verdicts = [line.split("  ")[0] for line in done.out.splitlines() if line.startswith(("stopped  ", "failed  ", "done  "))]
    assert verdicts == ["stopped"], done


# ---------- the terminal app ----------

#: A rollout that counts its calls in the app's own process. The call ``STOP_APP_ERR`` numbers
#: raises, so its row has no outcome. ``STOP_APP=N:WHAT``: at call N it
#: sends this process the signal WHAT names and then waits a moment before it returns, so the app
#: has taken the signal while this conversation was still in flight; with WHAT ``key`` it writes
