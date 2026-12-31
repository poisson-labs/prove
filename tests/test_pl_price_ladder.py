"""``sweep --ladder``: the plan of a sweep with what it takes to catch three sizes of change: one and
a half times the change the launcher accepts, that change, and half of it. Each row has the fewest
replicates that pass the power gate, the price of one sweep and of the whole comparison, and the
command that runs it. It is a dry run: nothing is run and nothing is written.

**How the numbers are checked.** No count, price or limit is written down here. Each is asked of the
plain ``sweep --dry-run --json`` with the row's own size and replicates, and compared with the row:
the count the gate's refusal needs, the plan it then passes, and its refusal at one replicate fewer.

**What the tests know of the build.** The command line, its text and its document, and
``executor._design``, which every reading of the gate goes through. A few tests replace that one
reading with a stand-in, for designs no real sweep reaches in a test's time and for counts that must
fall on a limit.

**No cost.** The rollouts are the packaged mock agent, Modal is an empty package of that name, and
the cloud account is the stand-in of ``rb_cloud_support``. Nothing here calls a model or an account.

**Built once.** A case (``CASES``) is the text and the document of one command, with the plain dry
runs that check it. The first test to ask for it builds it, and every worker reads it. The gate's
reading of one design is a pure function of its arguments, so each is worked out once in a process.

**Lanes.** The two cases whose search takes more than ten seconds are marked ``slow``.
"""

from __future__ import annotations

import dataclasses
import functools
import io
import json
import re
import shlex
from collections.abc import Callable, Iterator, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import test_pf11_setup_agent as pf11
from conftest import shared
from poisson_prove import _look, cli, executor
from rb_cloud_support import CloudWorld, Pool, cloud_table, world
from test_frs_m6_cost import MODAL_IMAGE, SPEC, cost_table, modal_plan
from wording_support import plan_since, without_next

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "tests" / "fixtures" / "price-ladder" / "plans.json"
COMMAND = "poisson-prove"
MOCK = "poisson_prove.examples.mock_agent"
ROLLOUT, PATCHED = f"{MOCK}:rollout", f"{MOCK}:rollout_patched"
BOUND = 1000

ONE = f"""\
target = "{ROLLOUT}"
target_id = "one-condition"
t_unit = "tool_calls"
replicates = 108

[axes.task_id]
type = "categorical"
values = ["refund"]

[declare]
failures = ["violated"]
"""
THREE = f"""\
target = "{ROLLOUT}"
target_id = "triage"
t_unit = "tool_calls"
replicates = 161

[axes.task_id]
type = "categorical"
values = ["search", "checkout", "refund"]

[declare]
failures = ["timeout", "violated"]
"""

ROW_KEYS = {
    "accepted", "replicates", "rollouts", "sweeps", "rollouts_all_sweeps", "cost", "all_sweeps_usd",
    "over_cap", "all_sweeps_over_cap", "mde", "note", "command",
}
LADDER_KEYS = {"accepted", "accepted_source", "power", "paired_with_replicates", "rows"}
COST_KEYS = {"compute_usd", "agent_usd_per_rollout", "agent_usd", "agent_basis", "total_usd"}
HEADS = ["change", "replicates", "one sweep", "in all"]
MARK = "over your cap"
LABELS = ("pick", "cap", "beyond", "left out", "sweeps", "catch")
LABELLED = re.compile(r"^  (?:(pick) (\d\.\d{3})|(cap|beyond|left out|sweeps|catch))  (\S.*)$")


# ---------- the command line ----------


@pytest.fixture(autouse=True)
def _empty_home_and_no_store_variables(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.delenv("PROOFLOAD_STORE", raising=False)
    monkeypatch.delenv("POISSON_PROVE_STORE", raising=False)


@pytest.fixture(autouse=True, scope="module")
def _each_design_is_read_once() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(executor, "design", functools.lru_cache(maxsize=None)(executor.design))
        yield


def strict(text: str) -> dict[str, Any]:
    doc = json.loads(text, parse_constant=lambda word: pytest.fail(f"{word} in a strict JSON document"))
    assert doc["schema"] == "poisson-prove.sweep/1", text[:200]
    return doc


def asked(cwd: Path, *typed: str) -> pf11.Result:
    """A ``--ladder`` command that is a plan or a refusal, not a wrong command line."""
    got = pf11.run(cwd, *typed)
    assert got.code in (0, 1), got.err
    return got


def without(words: Sequence[str], flags: Sequence[str] = (), options: Sequence[str] = ()) -> list[str]:
    """``words`` without the ``flags``, and without the ``options`` and their values, in either
    spelling."""
    kept, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word in options:
            skip = True
        elif word not in flags and not any(word.startswith(f"{option}=") for option in options):
            kept.append(word)
    return kept


def value_of(words: Sequence[str], option: str) -> str | None:
    for at, word in enumerate(words):
        if word == option:
            return words[at + 1]
        if word.startswith(f"{option}="):
            return word.split("=", 1)[1]
    return None


def on_a_terminal(cwd: Path, monkeypatch: pytest.MonkeyPatch, width: int, *argv: str, pretty: bool = False) -> pf11.Result:
    """The command with both its streams a terminal ``width`` columns wide."""

    class Terminal(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

        def fileno(self) -> int:
            raise OSError("no file behind it")

    monkeypatch.setenv("COLUMNS", str(width))
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("CI", raising=False)
    if pretty:
        monkeypatch.delenv("NO_COLOR", raising=False)
    else:
        monkeypatch.setenv("NO_COLOR", "1")
    out, err = Terminal(), Terminal()
    with pf11.inside(cwd):
        code = cli.main(list(argv), stdout=out, stderr=err, stdin=io.StringIO())
    return pf11.Result(code, re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out.getvalue()), err.getvalue())


# ---------- the block ----------


@dataclasses.dataclass(frozen=True)
class Block:
    """The ladder as printed through a pipe: its first line, the table's heads and cells, and each
    labelled line."""

    first: str
    heads: list[str]
    cells: list[list[str]]
    lines: list[tuple[str, str]]
    picks: list[tuple[str, str]]

    def said(self, label: str) -> str:
        (value,) = [value for name, value in self.lines if name == label]
        return value


def block_lines(text: str) -> list[str]:
    """The lines of the ladder in a piped plan: they start under the plan's first line, and the
    ``catch`` line is the last."""
    lines = text.splitlines()
    assert len(lines) > 2, "no plan and no ladder were printed"
    assert lines[0].startswith("plan  ") and lines[1].startswith("ladder  "), text[:600]
    end = next(at for at, line in enumerate(lines) if line.startswith("  catch  "))
    return lines[1 : end + 1]


def block_of(text: str) -> Block:
    first, head, *rest = block_lines(text)
    assert head.startswith("  change  "), head
    names = [*HEADS, *([MARK] if head.endswith(MARK) else [])]
    starts = [head.index(name) for name in names]
    assert head.split() == " ".join(names).split(), head
    cells = []
    while rest and re.match(r"  \d\.\d{3}(  |$)", rest[0]):
        line = rest.pop(0)
        cells.append([line[a:b].strip() for a, b in zip(starts, [*starts[1:], None])])
    lines, picks = [], []
    for line in rest:
        found = LABELLED.match(line)
        assert found, f"not one labelled fact: {line!r}"
        label = found.group(1) or found.group(3)
        lines.append((label, found.group(4)))
        if label == "pick":
            picks.append((found.group(2), found.group(4)))
    return Block(first, names, cells, lines, picks)


# ---------- the cases ----------


@dataclasses.dataclass(frozen=True)
class Case:
    """One ``--ladder`` command: its text, its document, the same command as a plain dry run, and for
    each row with a count what the plain dry run says of it."""

    typed: list[str]
    text: pf11.Result
    doc: dict[str, Any]
    #: ``sweep --replicates 1`` at the row's size, the cap aside.
    needs: dict[float, dict[str, Any]]
    #: The row's command, and the same with one replicate fewer, as dry runs: exit code, document.
    picked: dict[float, tuple[int, dict[str, Any]]]
    fewer: dict[float, tuple[int, dict[str, Any]]]
    #: One sweep of the row with the words typed, the cap among them: exit code, document.
    one: dict[float, tuple[int, dict[str, Any]]]

    @property
    def ladder(self) -> dict[str, Any]:
        return self.doc["ladder"]

    @property
    def rows(self) -> list[dict[str, Any]]:
        return self.ladder["rows"]

    @property
    def counted(self) -> list[dict[str, Any]]:
        return [row for row in self.rows if row["replicates"] is not None]


CASES = {
    "the quickstart": ("quickstart", ""),
    "no declared price": ("three", "unpriced.toml"),
    "a declared price": ("three", "priced.toml"),
    "too few replicates": ("quickstart", "--replicates 20 --yes"),
    "a small size written with =": ("quickstart", "--max-mde=0.1 --replicates=20"),
    "names and a cap": ("three", f"cents.toml --target {ROLLOUT} --name 'spring baseline' --max-cost=2 --yes"),
    "a cap one comparison is over": ("three", "priced.toml --max-cost 1"),
    "a plan over its cap": ("three", "priced.toml --max-cost 0.50"),
    "a cap to the cent": ("three", "priced.toml --max-mde 0.3 --max-cost 0.7104"),
    "a cap one sweep comes to": ("three", "priced.toml --max-cost 3"),
    "a size of 0.9": ("one", "--max-mde 0.9"),
    "a size of 1": ("one", "--max-mde 1"),
    "a half past the bound": ("one", "--max-mde 0.12"),
    "four decimals": ("one", "--max-mde 0.0625"),
    "an asked size past the bound": ("one", "--max-mde 0.06"),
    "a short baseline": ("baseline", "--pair-with short-baseline"),
    "a short baseline and a small size": ("baseline", "--pair-with=short-baseline --max-mde 0.1"),
    "a changed agent": ("baseline", f"--pair-with short-baseline --target {PATCHED} --name 'new prompt' --note 'shorter answers'"),
    "a baseline of another target": ("another", f"--pair-with before --max-mde 0.6 --target={ROLLOUT} --name=mine"),
    "a changed agent written with =": ("baseline", f"--pair-with=short-baseline --max-mde=0.4 --target={PATCHED} --name='new prompt' --note='shorter answers'"),
    "a baseline with no target": ("no-target", f"--pair-with before --max-mde 0.6 --target {PATCHED} --name mine --note 'shorter answers'"),
    "a baseline with no target and none typed": ("no-target", "--pair-with before --max-mde 0.6 --name mine"),
    "a baseline with no replicates": ("no-replicates", "--pair-with before --max-mde 0.5"),
    "a baseline as long as its row": ("as-long", "--pair-with before --max-mde 0.4"),
    "a baseline one replicate short of its row": ("one-fewer", "--pair-with before --max-mde 0.4"),
    "a baseline as long as its row and a cap": ("as-long", "--pair-with before --max-mde 0.4 --max-cost 0.3"),
}
SLOW = ("four decimals", "an asked size past the bound")
PAIRED = [name for name, (_, words) in CASES.items() if "--pair-with" in words]
CAPPED = [name for name, (_, words) in CASES.items() if "--max-cost" in words]


def cases(*names: str) -> list[Any]:
    return [pytest.param(name, marks=pytest.mark.slow) if name in SLOW else name for name in names or CASES]


def store_folder(base: Path, name: str, spec: str, *argv: str, forget: Callable[[dict[str, Any]], Any] | None = None) -> None:
    """A folder with ``spec`` and one finished sweep of it, whose record then has what ``forget``
    leaves of its environment."""
    repo = base / name
    repo.mkdir()
    (repo / "prove.toml").write_text(spec, encoding="utf-8")
    done = pf11.run(repo, "sweep", *argv, "--yes")
    assert done.code == 0, done
    if forget is not None:
        (manifest,) = repo.glob("prove-runs/*/manifest.json")
        record = json.loads(manifest.read_text(encoding="utf-8"))
        forget(record["environment"])
        manifest.write_text(json.dumps(record), encoding="utf-8")


def make_folders(base: Path) -> str:
    priced = THREE + cost_table("0.0016", "one conversation, measured")
    quickstart = (ROOT / "src" / "poisson_prove" / "examples" / "quickstart.toml").read_text(encoding="utf-8")
    for name, files in {
        "quickstart": {"prove.toml": quickstart},
        "one": {"prove.toml": ONE},
        "three": {"unpriced.toml": THREE, "priced.toml": priced, "cents.toml": THREE + cost_table("0.0021")},
    }.items():
        (base / name).mkdir()
        for file, text in files.items():
            (base / name / file).write_text(text, encoding="utf-8")
    store_folder(base, "baseline", quickstart, "--replicates", "100", "--max-mde", "0.3", "--name", "short-baseline")
    store_folder(base, "another", quickstart, "--replicates", "20", "--max-mde", "0.7", "--name", "before", "--target", PATCHED)
    store_folder(base, "no-target", quickstart, "--replicates", "20", "--max-mde", "0.7", "--name", "before", forget=lambda env: env.pop("import_path"))
    store_folder(base, "no-replicates", ONE, "--replicates", "8", "--max-mde", "0.9", "--name", "before", forget=lambda env: env["sweep"].pop("replicates"))
    # As many replicates as the gate needs at a size of 0.4, and one fewer.
    needed = strict(pf11.run(base / "three", "sweep", "priced.toml", "--replicates", "1", "--max-mde", "0.4", "--dry-run", "--json").out)["replicates_needed"]
    for name, count in {"as-long": needed, "one-fewer": needed - 1}.items():
        store_folder(base, name, priced, "--replicates", str(count), "--max-mde", "0.7", "--name", "before")
    return str(base)


@pytest.fixture(scope="module")
def folders(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return Path(shared(tmp_path_factory, "price-ladder-folders", make_folders))


def case_from(run: Callable[..., Any], typed: list[str], *, priced_only: bool = False) -> Case:
    """The case of the words ``typed``; ``run`` runs one command and returns its code and streams.
    ``priced_only`` leaves out the plain dry runs of a row's count and command, for a cloud account,
    where each dry run first checks the account."""

    def dry(*words: str) -> tuple[int, dict[str, Any]]:
        got = run(*words, "--dry-run", "--json")
        return got.code, strict(got.out)

    text, document = run(*typed, "--ladder"), run(*typed, "--ladder", "--json")
    assert text.code != 2 and document.out, text.err
    doc = strict(document.out)
    assert "ladder" in doc, sorted(doc)
    needs, picked, fewer, one = {}, {}, {}, {}
    bare = without(typed, ["--yes"], ["--replicates", "--max-mde"])
    for row in doc["ladder"]["rows"]:
        size, count = row["accepted"], row["replicates"]
        if count is None or size >= 1:
            continue
        unpaired = bare if row["sweeps"] == 1 else without(bare, options=["--pair-with"])
        one[size] = dry(*unpaired, "--replicates", str(count), "--max-mde", repr(size))
        if priced_only:
            continue
        needs[size] = dry(*without(bare, options=["--max-cost"]), "--replicates", "1", "--max-mde", repr(size))[1]
        if row["command"] is not None:
            words = shlex.split(row["command"])[1:]
            picked[size] = dry(*words)
            fewer[size] = dry(*without(words, options=["--replicates"]), "--replicates", str(count - 1))
    return Case(typed, text, doc, needs, picked, fewer, one)


@pytest.fixture
def case(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory, folders: Path) -> Case:
    folder, words = CASES[request.param]
    typed = ["sweep", *shlex.split(words)]
    name = "price-ladder-" + re.sub(r"\W+", "-", request.param)
    return shared(tmp_path_factory, name, lambda _: case_from(functools.partial(pf11.run, folders / folder), typed))


def every_case(*names: str) -> Any:
    return pytest.mark.parametrize("case", cases(*names), indirect=True)


# ---------- Modal and a cloud account ----------


AGENTS = {"free": cost_table("0"), "priced": cost_table("0.0016"), "unpriced": ""}


@pytest.fixture
def on_modal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Case]:
    """The ladder of a two-condition sweep on Modal, by what its agent declares and what is typed."""

    def build(agent: str, *typed: str) -> Case:
        repo = tmp_path / "repo"
        plan = modal_plan(tmp_path, monkeypatch, SPEC + AGENTS[agent] + MODAL_IMAGE, "--dry-run")
        assert plan.code == 0, plan
        return case_from(functools.partial(pf11.run, repo), ["sweep", "--backend", "modal", "--max-mde", "0.6", *typed])

    return build


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    made = Pool(2)
    yield made
    made.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        yield made


CLOUD = ["sweep", "prove.toml", "--target", "bu_targets.cloud:quick", "--backend", "cloud", "--max-mde", "0.6"]


def spent(w: CloudWorld, dollars: float) -> None:
    """The ledger with one earlier sweep that cost ``dollars``."""
    lines = [{"event": "open", "run_id": "earlier", "stop_cost": 0.01}, {"event": "close", "run_id": "earlier", "charge": dollars}]
    (w.root / "ledger.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")


# ---------- a stand-in for the gate's reading ----------


def fewest_is(monkeypatch: pytest.MonkeyPatch, count: Callable[[float], int]) -> None:
    """The gate as one that passes a size at ``count(size)`` replicates of each condition."""
    real = executor._design

    def stand_in(spec: Any, *, threshold: float, paired_replicates: int | None) -> Any:
        read = real(dataclasses.replace(spec, replicates=108), threshold=0.2, paired_replicates=None if paired_replicates is None else 108)
        return dataclasses.replace(read, mde=round(threshold, 4), passes=spec.replicates >= count(threshold))

    monkeypatch.setattr(executor, "_design", stand_in)


# ---------- what it does not do ----------


AGENT = """\
import os

from poisson_prove import Episode


def note(what):
    with open(os.environ["AGENT_LOG"], "a", encoding="utf-8") as log:
        log.write(what + "\\n")


note("imported")


def rollout(cfg, seed):
    note("called")
    return Episode(t=1, outcome="solved")
"""


@pytest.mark.parametrize("typed", ["--ladder", "--dry-run --ladder", "--ladder --yes", "--ladder --json"])
def test_a_ladder_calls_no_rollout_imports_the_target_as_a_dry_run_does_and_writes_nothing(typed: str, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "agent.py").write_text(AGENT, encoding="utf-8")
    (repo / "prove.toml").write_text(ONE.replace(ROLLOUT, "agent:rollout"), encoding="utf-8")

    def loaded(name: str, *words: str) -> list[str]:
        log = tmp_path / f"{name}.log"
        log.touch()
        before = pf11.snapshot(repo)
        done = pf11.run_child(repo, tmp_path / name, "sweep", "--max-mde", "0.9", *words,
                              extra={"AGENT_LOG": str(log), "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.code == 0, done
        assert pf11.snapshot(repo) == before, "a plan wrote in the folder"
        return log.read_text(encoding="utf-8").splitlines()

    plain, ladder = loaded("plain", "--dry-run"), loaded("ladder", *typed.split())
    assert plain and "called" not in plain
    assert "called" not in ladder and len(ladder) <= len(plain), (ladder, plain)


# ---------- what stays as it is ----------


UNCHANGED = [name for name in CASES if name not in SLOW]


@pytest.mark.parametrize("name", UNCHANGED)
def test_the_rest_of_the_text_the_streams_and_the_exit_code_are_the_dry_runs(name: str, folders: Path) -> None:
    folder, words = CASES[name]
    typed = ["sweep", *shlex.split(words)]
    ladder, plain = (pf11.run(folders / folder, *typed, option) for option in ("--ladder", "--dry-run"))
    assert (ladder.code, ladder.err) == (plain.code, plain.err)
    lines = ladder.out.splitlines()
    block = block_lines(ladder.out)
    # A ladder gives a command for each size in place of the one the dry run ends with.
    dry = without_next(plain.out) if plain.code == 0 else plain.out
    assert lines[:1] + lines[1 + len(block) :] == dry.splitlines()

    ladder, plain = (pf11.run(folders / folder, *typed, option, "--json") for option in ("--ladder", "--dry-run"))
    assert (ladder.code, ladder.err) == (plain.code, plain.err)
    one, other = strict(ladder.out), strict(plain.out)
    assert "ladder" in one and "ladder" not in other
    if plain.code == 0:
        # The dry run's ``next`` is the sweep to run; the ladder's rows each give their own.
        (_,) = other["next"]
        other["next"] = []
    of_one_run = {"ladder", "run_id", "run_name", "run_salt"}
    assert {k: v for k, v in one.items() if k not in of_one_run} == {k: v for k, v in other.items() if k not in of_one_run}
    assert list(without(list(one), ["ladder"])) == list(other)


@pytest.mark.parametrize("typed", ["--ladder", "--dry-run --ladder", "--ladder --dry-run"])
def test_a_refusals_next_lines_say_dry_run_once_and_never_ladder(typed: str, folders: Path) -> None:
    refused = pf11.run(folders / "quickstart", "sweep", *typed.split(), "--replicates", "20", "--max-mde", "0.5", "--yes")
    assert refused.code == 1 and len(refused.nexts) == 2, refused
    for line in refused.nexts:
        words = shlex.split(line)
        assert words.count("--dry-run") == 1 and "--ladder" not in words, line
        assert "--yes" in words, line


#: Plans and refusals as the command printed them before it had a ladder, with how each was asked
#: for: ``tests/fixtures/price-ladder/print_plans.py`` wrote them.
PLANS = {
    "a plan": ("one", "sweep --dry-run --max-mde 0.9"),
    "the example": ("quickstart", "sweep --dry-run --replicates 20 --max-mde 0.7"),
    "too few replicates": ("quickstart", "sweep --dry-run --replicates 20 --max-mde 0.5"),
    "a declared price": ("three", "sweep priced.toml --dry-run --max-mde 0.5"),
    "a cap": ("three", "sweep priced.toml --dry-run --max-mde 0.5 --max-cost 2"),
    "over the cap": ("three", "sweep priced.toml --dry-run --max-mde 0.5 --max-cost 0.50"),
    "a cap with nothing to hold": ("three", "sweep unpriced.toml --dry-run --max-cost 2"),
    "a short baseline": ("baseline", "sweep --pair-with short-baseline --dry-run --replicates 100 --max-mde 0.2"),
    "a trial that is a dry run": ("one", "sweep --try --dry-run"),
}


def printed(folders: Path, name: str) -> dict[str, Any]:
    """What one of ``PLANS`` prints, as text and as its document, without what names one run or
    one checkout."""
    folder, words = PLANS[name]
    text = pf11.run(folders / folder, *words.split())
    document = pf11.run(folders / folder, *words.split(), "--json")
    doc = json.loads(document.out) if document.out else None
    for key in ("run_id", "run_name", "run_salt", "target_file", "earlier_run"):
        if doc is not None and key in doc:
            doc[key] = "" if doc[key] is not None else None
    return {"code": text.code, "out": text.out, "err": text.err, "json": {"code": document.code, "err": document.err, "document": doc}}


def near(value: Any) -> Any:
    """``value`` with each fraction compared to twelve figures."""
    if isinstance(value, dict):
        return {key: near(item) for key, item in value.items()}
    if isinstance(value, list):
        return [near(item) for item in value]
    return pytest.approx(value, rel=1e-12) if isinstance(value, float) else value


@pytest.mark.parametrize("name", PLANS)
def test_without_the_option_a_plan_and_a_refusal_print_what_they_printed_before_it(name: str, folders: Path) -> None:
    """What each printed at 0.7.5, but for the line a plan that can run has since (``plan_since``); a
    refused one has none. A cap refused for want of a price now says what to add to the sweep file."""
    before = json.loads(MAIN.read_text(encoding="utf-8"))[name]
    if before["code"] == 0:
        before["out"] = plan_since(before["out"])
    if name == "a cap with nothing to hold":
        said = (
            "add two lines at the end of unpriced.toml, with what one rollout costs in dollars: "
            "[cost] and then usd_per_rollout = 0.01"
        )
        before["err"] += f"  next: {said}\n"
        before["json"]["err"] += f"  next: {said}\n"
        before["json"]["document"]["next"] = [said]
    now = printed(folders, name)
    if now["code"] == 0:
        # The sweep to run, last of the text and in the document.
        (said,) = [line.removeprefix("  next: ") for line in now["out"].splitlines() if line.startswith("  next: ")]
        now["out"] = without_next(now["out"])
        assert before["json"]["document"]["next"] == [] and now["json"]["document"]["next"] == [f"{said} --json"]
        now["json"]["document"]["next"] = []
    assert now == near(before)
    assert "ladder" not in json.dumps(now)


def test_no_other_commands_help_names_a_ladder(tmp_path: Path) -> None:
    top = pf11.run(tmp_path, "--help")
    verbs = re.findall(r"^    ([a-z][a-z-]*)(?: |$)", top.out, re.MULTILINE)
    assert "sweep" in verbs and "diff" in verbs and len(verbs) > 8, top.out
    assert "ladder" not in top.out
    for verb in verbs:
        shown = pf11.run(tmp_path, verb, "--help")
        assert shown.code == 0, shown
        assert ("--ladder" in shown.out) == (verb == "sweep"), shown.out


@pytest.mark.parametrize(("folder", "words", "readings"), [
    ("quickstart", "--replicates 20 --max-mde 0.7", 4),
    ("quickstart", "--replicates 20 --max-mde 0.5", 34),
    ("one", "--max-mde 0.5", 4),
    ("one", "--replicates 5 --max-mde 0.5", 14),
])
def test_without_the_option_the_gate_reads_a_design_as_often_as_it_did(folder: str, words: str, readings: int, folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The counts are those of the release before the option, on a plan that passes and on one that
    is refused."""
    real, seen = executor._design, []
    monkeypatch.setattr(executor, "_design", lambda *a, **k: (seen.append(1), real(*a, **k))[1])
    pf11.run(folders / folder, "sweep", "--dry-run", *words.split())
    assert len(seen) == readings


# ---------- the sizes ----------


def sizes_of(typed: Sequence[str]) -> tuple[float, list[float]]:
    """The size asked for and the sizes that have a row, by the rule."""
    own = float(value_of(typed, "--max-mde") or 0.2)
    return own, [size for size in (round(own * 1.5, 3), own, round(own * 0.5, 3)) if size < 1]


@every_case()
def test_the_sizes_are_one_and_a_half_times_the_asked_size_that_size_and_its_half_largest_first(case: Case) -> None:
    own, kept = sizes_of(case.typed)
    block = block_of(case.text.out)
    assert [row["accepted"] for row in case.rows] == kept
    assert [cells[0] for cells in block.cells] == [f"{size:.3f}" for size in kept]
    assert [name for name, _ in block.picks] == [f"{row['accepted']:.3f}" for row in case.rows if row["command"] is not None]
    left = [size for size in (round(own * 1.5, 3), own) if size >= 1]
    assert ("left out" in dict(block.lines)) == bool(left)
    for size in left:
        assert f"{size:.3f}" in block.said("left out"), block
    # No line says how many rows there are, so none can be wrong of it.
    said = " ".join([block.first, *(value for label, value in block.lines if label != "pick")])
    assert not re.search(r"\b(?:one|two|three|[123]) (?:rows?|sizes?)\b", said), said


@every_case()
def test_the_document_says_the_size_as_typed_or_the_default_and_a_row_has_it(case: Case) -> None:
    typed = value_of(case.typed, "--max-mde")
    assert case.ladder["accepted"] == float(typed or 0.2)
    assert case.ladder["accepted_source"] == ("default" if typed is None else "typed")
    assert case.ladder["power"] == 0.8
    if case.ladder["accepted"] < 1:
        assert case.ladder["accepted"] in [row["accepted"] for row in case.rows]
    assert f"{case.ladder['accepted']:.3f}" in block_of(case.text.out).first


def test_two_sizes_that_take_one_count_are_one_row_the_asked_sizes(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fewest_is(monkeypatch, lambda size: 50)
    got = strict(asked(folders / "quickstart", "sweep", "--ladder", "--json").out)
    assert [(row["accepted"], row["replicates"]) for row in got["ladder"]["rows"]] == [(0.2, 50)]


@pytest.mark.parametrize(("size", "kept"), [
    # One and a half times it and it print as 0.001; its half prints as 0.000.
    ("0.0006", [0.0006]),
    # Its half, 0.001, prints as it does; one and a half times it is 0.002.
    ("0.0012", [0.002, 0.0012]),
])
def test_a_size_that_prints_as_zero_or_as_the_asked_size_has_no_row_and_is_named(size: str, kept: list[float], folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fewest_is(monkeypatch, lambda size: 100 - round(size * 10000))
    typed = ("sweep", "--ladder", "--max-mde", size)
    got = strict(asked(folders / "quickstart", *typed, "--json").out)
    assert [row["accepted"] for row in got["ladder"]["rows"]] == kept
    assert "left out" in dict(block_of(asked(folders / "quickstart", *typed).out).lines)


@pytest.mark.parametrize(("size", "kept"), [("0.666", [0.999, 0.666, 0.333]), ("0.6665", [0.6665, 0.333])])
def test_one_and_a_half_times_the_asked_size_has_no_row_where_it_is_1_at_three_decimals(size: str, kept: list[float], folders: Path) -> None:
    """One and a half times 0.6665 is 0.99975, which is under 1 until it is rounded."""
    typed = ("sweep", "--ladder", "--max-mde", size)
    got = strict(asked(folders / "one", *typed, "--json").out)
    assert [row["accepted"] for row in got["ladder"]["rows"]] == kept
    left = dict(block_of(asked(folders / "one", *typed).out).lines).get("left out", "")
    assert ("1.000" in left) == (len(kept) == 2), left


# ---------- the counts ----------


@every_case()
def test_a_rows_replicates_are_the_ones_a_refusal_at_its_size_needs(case: Case) -> None:
    assert case.counted
    for row in case.counted:
        refused = case.needs[row["accepted"]]
        assert refused["reason"] == "underpowered" and refused["replicates_needed"] == row["replicates"], (row, refused)
    if case.doc["verdict"] == "refused" and case.doc["reason"] == "underpowered":
        (own,) = [row for row in case.rows if row["accepted"] == case.ladder["accepted"]]
        assert own["replicates"] == case.doc["replicates_needed"]


@every_case()
def test_a_rows_command_plans_its_rollouts_and_with_one_replicate_fewer_is_refused(case: Case) -> None:
    assert set(case.picked) == {row["accepted"] for row in case.rows if row["command"] is not None}
    for row in case.counted:
        assert row["rollouts_all_sweeps"] == row["rollouts"] * row["sweeps"]
        if row["command"] is None:
            continue
        code, plan = case.picked[row["accepted"]]
        assert code == 0 and plan["verdict"] == "plan", plan
        assert (plan["plan"]["rollouts"], plan["plan"]["replicates"]) == (row["rollouts"], row["replicates"])
        code, refused = case.fewer[row["accepted"]]
        assert code == 1 and refused["reason"] == "underpowered", refused


@every_case()
def test_a_row_has_the_limits_the_gate_read_both_of_them_where_it_starts_a_pair(case: Case) -> None:
    for row in case.counted:
        assert set(row["mde"]) == {"fisher", "mcnemar"}
        _, plan = case.one[row["accepted"]]
        read = {design["test"]: design["mde"] for design in (plan["design_mde"], plan.get("design_paired")) if design is not None}
        if plan.get("reason") == "cost":
            assert (row["mde"]["fisher"] is None) == (row["sweeps"] == 1) and row["mde"]["mcnemar"] is not None
        else:
            assert row["mde"] == near({"fisher": read.get("fisher"), "mcnemar": read["mcnemar"]})
        assert (row["mde"]["fisher"] is None) == (row["sweeps"] == 1), row


@pytest.mark.parametrize(("folder", "words", "half", "recorded"), [
    ("one", "--max-mde 0.12", 0.06, set()),
    ("baseline", "--pair-with short-baseline --max-mde 0.1", 0.05, {100}),
])
def test_a_half_past_the_bound_is_read_at_the_bound_alone_and_its_row_says_so(folder: str, words: str, half: float, recorded: set[int], folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No search is made for it. Beside an earlier run it is read at that run's own replicates too,
    which is how the row is found to need a new baseline."""
    real, read = executor._design, set()

    def seen(spec: Any, **how: Any) -> Any:
        read.add((how["threshold"], spec.replicates))
        return real(spec, **how)

    monkeypatch.setattr(executor, "_design", seen)
    got = asked(folders / folder, "sweep", "--ladder", *words.split())
    assert {count for size, count in read if size == half} - recorded == {BOUND}
    block = block_of(got.out)
    assert block.cells[-1][:2] == [f"{half:.3f}", f"over {BOUND:,}"] and not any(block.cells[-1][2:]), block
    assert f"--max-mde {half}" in block.said("beyond")


@pytest.mark.parametrize(("folder", "words", "sweeps"), [
    ("quickstart", "", 2),
    ("baseline", "--pair-with short-baseline", 2),
    ("no-replicates", "--pair-with before", 1),
], ids=["a first sweep", "a new baseline", "one sweep beside an earlier run"])
@pytest.mark.parametrize("takes", [BOUND, BOUND + 1])
def test_a_half_that_takes_the_bound_has_its_count_and_one_that_takes_one_more_has_none(takes: int, folder: str, words: str, sweeps: int, folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fewest_is(monkeypatch, lambda size: takes if size < 0.2 else 500 if size == 0.2 else 200)
    typed = ("sweep", "--ladder", *words.split())
    half = strict(asked(folders / folder, *typed, "--json").out)["ladder"]["rows"][-1]
    assert half["accepted"] == 0.1
    assert (half["replicates"], half["sweeps"]) == ((BOUND, sweeps) if takes == BOUND else (None, None)), half
    block = block_of(asked(folders / folder, *typed).out)
    assert block.cells[-1][1] == (f"{BOUND:,}" if takes == BOUND else f"over {BOUND:,}"), block
    assert ("beyond" in dict(block.lines)) == (takes > BOUND), block


@every_case()
def test_only_the_half_can_be_past_the_bound_and_then_it_has_a_note_and_nothing_else(case: Case) -> None:
    block = block_of(case.text.out)
    past = [row for row in case.rows if row["replicates"] is None]
    assert len(past) <= 1 and ("beyond" in dict(block.lines)) == bool(past)
    for row in case.rows:
        if row["accepted"] >= case.ladder["accepted"]:
            assert row["replicates"] is not None, row
        elif row["replicates"] is not None:
            assert row["replicates"] <= BOUND, row
    for row in past:
        assert row["note"] and f"{BOUND:,}" in row["note"], row
        assert all(value is None for key, value in row.items() if key not in ("accepted", "note")), row


# ---------- the prices ----------


def money(dollars: Decimal) -> str:
    return "$0" if dollars == 0 else f"~{_look.fmt_dollars(float(dollars))}"


def prices(row: dict[str, Any]) -> tuple[str, str]:
    """The two price cells of ``row``, from its declared rate and its compute, by the rule."""
    rate, compute = row["cost"]["agent_usd_per_rollout"], row["cost"]["compute_usd"]
    calls = None if rate is None else Decimal(repr(row["cost"]["agent_usd"]))
    machine = None if compute is None else Decimal(repr(compute))

    def price(times: int) -> str:
        if calls is not None and machine is not None:
            return money((calls + machine) * times)
        if calls is not None:
            return "compute not priced" if calls == 0 else f"{money(calls * times)} + compute"
        if machine:
            return f"{money(machine * times)} compute only"
        return "not priced"

    both = price(row["sweeps"])
    if both == "not priced":
        both = _look.counted(row["rollouts"] * row["sweeps"], "rollout")
    return (
        f"{_look.counted(row['rollouts'], 'rollout')}, {price(1)}",
        f"{_look.counted(row['sweeps'], 'sweep')}, {both}",
    )


def assert_priced(case: Case) -> None:
    """Each row's price is the plan's own at its replicates, and the table prints it."""
    cells = {line[0]: line for line in block_of(case.text.out).cells}
    for row in case.counted:
        _, plan = case.one[row["accepted"]]
        assert row["cost"] == near({key: value for key, value in plan["cost"].items() if key != "cap_usd"})
        rate, compute = row["cost"]["agent_usd_per_rollout"], row["cost"]["compute_usd"]
        if rate is None or compute is None:
            assert row["cost"]["total_usd"] is None and row["all_sweeps_usd"] is None, row
        else:
            total = (Decimal(repr(row["cost"]["agent_usd"])) + Decimal(repr(compute))) * row["sweeps"]
            # With no compute the sum is exact in decimals; an estimate of the compute is a float.
            assert row["all_sweeps_usd"] == (float(total) if compute == 0 else pytest.approx(float(total), rel=1e-12)), row
        name = f"{row['accepted']:.3f}"
        assert cells[name][1:4] == [f"{row['replicates']:,}", *prices(row)], (cells[name], row)


@every_case()
def test_a_rows_price_is_the_plans_own_and_the_comparisons_is_that_times_its_sweeps(case: Case) -> None:
    assert_priced(case)


@pytest.mark.parametrize(("agent", "typed", "reads"), [
    ("free", "--est-seconds 30", r"~\$[\d.,]+"),
    ("priced", "--est-seconds 30", r"~\$[\d.,]+"),
    ("priced", "", r"~\$[\d.,]+ \+ compute"),
    ("free", "", r"compute not priced"),
    ("unpriced", "--est-seconds 30", r"~\$[\d.,]+ compute only"),
    ("unpriced", "", r"not priced"),
])
def test_a_price_on_modal_says_which_part_of_it_is_a_figure(agent: str, typed: str, reads: str, on_modal: Callable[..., Case]) -> None:
    case = on_modal(agent, *typed.split())
    assert_priced(case)
    for cells in block_of(case.text.out).cells:
        assert re.fullmatch(rf"[\d,]+ rollouts, {reads}", cells[2]), cells
        both = r"[\d,]+ rollouts" if reads == "not priced" else reads
        assert re.fullmatch(rf"2 sweeps, {both}", cells[3]), cells


@pytest.mark.parametrize("agent", AGENTS)
def test_a_rows_compute_on_a_cloud_account_is_the_backends_own_estimate(agent: str, w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(), extra=AGENTS[agent], replicates=60)
    case = case_from(w.run, CLOUD, priced_only=True)
    assert all(row["cost"]["compute_usd"] > 0 for row in case.counted)
    assert_priced(case)


def test_a_price_of_nothing_is_said_only_where_the_agent_and_the_machine_are_both_free(folders: Path) -> None:
    def cells(folder: str, *words: str) -> str:
        return " ".join(" ".join(line) for line in block_of(asked(folders / folder, "sweep", *words, "--ladder", "--max-mde", "0.6").out).cells)

    assert "$0" in cells("quickstart")
    assert "$" not in cells("three", "unpriced.toml")
    assert not re.search(r"\$0(?![\d.])", cells("three", "priced.toml"))


# ---------- the cap ----------


def assert_held(case: Case, cap: float, spent: float = 0.0) -> None:
    """The marks of each row against the refusal of one sweep of it, and the sum of all of them."""
    block = block_of(case.text.out)
    picks = dict(block.picks)
    marks = []
    for row, cells in zip(case.rows, block.cells, strict=True):
        if row["replicates"] is None:
            continue
        code, one = case.one[row["accepted"]]
        refused = one.get("reason") == "cost"
        assert (code == 1) == refused, one
        priced = sum(Decimal(repr(part)) for part in (row["cost"]["agent_usd"], row["cost"]["compute_usd"]) if part is not None)
        together = Decimal(repr(spent)) + priced * row["sweeps"] > Decimal(repr(cap))
        assert (row["over_cap"], row["all_sweeps_over_cap"]) == (refused, together), (row, one)
        mark = "one sweep" if refused else "both sweeps" if together else ""
        assert (cells[4] if block.heads[-1] == MARK else "") == mark, cells
        assert (row["command"] is None) == refused and (cells[0] in picks) == (not refused), row
        marks.append(mark)
    assert (block.heads[-1] == MARK) == any(marks) == ("cap" in dict(block.lines)), block
    if any(marks):
        ledger = f"counting the {_look.fmt_dollars(spent)} already in the ledger"
        assert block.said("cap").endswith(ledger) if spent else "ledger" not in block.said("cap"), block
    if "both sweeps" in marks:
        assert "both sweeps together are over" in block.said("cap") and "Prove checks each sweep as it starts" in block.said("cap"), block


@every_case(*CAPPED)
def test_a_row_over_the_cap_is_marked_with_what_is_over_and_has_no_command_where_one_sweep_is(case: Case) -> None:
    cap = value_of(case.typed, "--max-cost")
    assert cap is not None
    assert_held(case, float(cap))


def under_the_cap(block: Block) -> list[str]:
    """The sizes the ``cap`` line has nothing to say of."""
    named = re.findall(r"\b\d\.\d{3}\b", dict(block.lines).get("cap", ""))
    return [cells[0] for cells in block.cells if cells[0] not in named]


@every_case("a cap one sweep comes to")
def test_a_row_whose_one_sweep_is_the_cap_keeps_its_command_and_its_two_are_over(case: Case) -> None:
    row, cells = case.rows[-1], block_of(case.text.out).cells[-1]
    assert Decimal(repr(row["cost"]["total_usd"])) == Decimal(value_of(case.typed, "--max-cost") or 0), row
    assert (row["sweeps"], row["over_cap"], row["all_sweeps_over_cap"], cells[-1]) == (2, False, True, "both sweeps"), row
    assert row["command"] is not None


@every_case("a baseline as long as its row and a cap")
def test_a_cap_two_sweeps_would_pass_says_nothing_of_a_row_that_is_one(case: Case) -> None:
    (own,) = [row for row in case.rows if row["accepted"] == 0.4]
    cap = float(value_of(case.typed, "--max-cost") or 0)
    assert own["sweeps"] == 1 and own["cost"]["total_usd"] < cap < 2 * own["cost"]["total_usd"], own
    assert (own["over_cap"], own["all_sweeps_over_cap"]) == (False, False) and own["command"] is not None
    block = block_of(case.text.out)
    assert [cells[4] for cells in block.cells] == ["", "", "one sweep"], block
    assert under_the_cap(block) == ["0.600", "0.400"], block


def test_a_cap_of_0_holds_an_agent_and_a_machine_that_cost_nothing(folders: Path) -> None:
    typed = ("sweep", "--max-mde", "0.6", "--max-cost", "0")
    assert pf11.run(folders / "quickstart", *typed, "--dry-run").code == 0
    rows = strict(asked(folders / "quickstart", *typed, "--ladder", "--json").out)["ladder"]["rows"]
    assert [(row["over_cap"], row["all_sweeps_over_cap"], row["command"] is None) for row in rows] == [(False, False, False)] * 3
    assert block_of(asked(folders / "quickstart", *typed, "--ladder").out).heads == HEADS


@every_case(*[name for name in CASES if name not in CAPPED])
def test_with_no_cap_nothing_is_said_of_one(case: Case) -> None:
    block = block_of(case.text.out)
    assert block.heads == HEADS and "cap" not in dict(block.lines)
    assert all(row["over_cap"] is None and row["all_sweeps_over_cap"] is None for row in case.rows)


@pytest.mark.parametrize("agent", AGENTS)
def test_a_cap_on_modal_holds_the_part_that_is_priced(agent: str, on_modal: Callable[..., Case]) -> None:
    free = {row["accepted"]: row for row in on_modal(agent, "--est-seconds", "30").rows}
    own = free[0.6]["cost"]
    # A cap one sweep of the asked size is under and two are over.
    cap = round(1.5 * ((own["agent_usd"] or 0) + own["compute_usd"]), 4)
    case = on_modal(agent, "--est-seconds", "30", "--max-cost", str(cap))
    assert_held(case, cap)
    assert [(row["over_cap"], row["all_sweeps_over_cap"]) for row in case.rows][1:] == [(False, True), (True, True)]


@pytest.mark.parametrize(("agent", "sweeps_left"), [("priced", 0.5), ("priced", 1.5), ("priced", 2.5), ("free", 1.5), ("unpriced", 1.5)])
def test_a_cap_on_a_cloud_account_counts_the_ledger_with_one_sweep_and_with_all_of_them(agent: str, sweeps_left: float, w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.01, max_cost=1.0), extra=AGENTS[agent], replicates=60)
    empty = w.run(*CLOUD, "--ladder", "--json")
    assert empty.code in (0, 1), empty
    (own,) = [row for row in strict(empty.out)["ladder"]["rows"] if row["accepted"] == 0.6]
    assert (own["over_cap"], own["all_sweeps_over_cap"]) == (False, False), "an empty ledger leaves room for both"
    one = (own["cost"]["agent_usd"] or 0) + own["cost"]["compute_usd"]
    already = round(1.0 - sweeps_left * one, 6)
    spent(w, already)
    case = case_from(w.run, CLOUD, priced_only=True)
    assert_held(case, 1.0, already)
    (own,) = [row for row in case.rows if row["accepted"] == 0.6]
    assert (own["over_cap"], own["all_sweeps_over_cap"]) == (sweeps_left < 1, sweeps_left < 2), own


def test_with_nothing_in_the_ledger_the_cap_line_names_none(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.01), extra=AGENTS["priced"], replicates=60)
    got = w.run(*CLOUD, "--max-cost", "0.05", "--ladder")
    assert got.code in (0, 1), got.err
    block = block_of(got.out)
    assert block.said("cap") and "ledger" not in block.said("cap"), block


#: The sweeps of the asked size's row (one beside an earlier run long enough for it, two before any
#: run), the cap in sweeps of that row, what the agent declares, and what the row then says: whether
#: one sweep of it is over the cap, and whether all of its sweeps are.
CAPS = {
    "one sweep, and two would be over": (1, "1.5", "priced", (False, False)),
    "one sweep that is the cap": (1, "1", "unpriced", (False, False)),
    "one sweep that is over": (1, "0.5", "priced", (True, True)),
    "two sweeps, and one is the cap": (2, "1", "priced", (False, True)),
    "two sweeps that are the cap": (2, "2", "unpriced", (False, False)),
}


@pytest.mark.parametrize("cap", CAPS)
@pytest.mark.parametrize("backend", ["local", "modal", "cloud"])
def test_a_cap_holds_a_rows_own_sweeps_on_every_backend_and_a_price_that_is_the_cap_is_under_it(backend: str, cap: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    sweeps, times, agent, over = CAPS[cap]
    already = 0.0
    run: Callable[..., Any]
    if backend == "cloud":
        w = request.getfixturevalue("w")
        # A minute of a node is six and a quarter cents and a wave of batches is a minute, so an
        # estimate and its sum with the ledger are the same figure in decimals and in floats.
        table = cloud_table(stop_cost=0.01, max_cost=100.0, usd_per_node_hour=3.75, price_asof="a round price", est_seconds_per_episode=30.0)
        w.write_spec(table=table, extra=AGENTS[agent], replicates=60)
        already = 0.5
        spent(w, already)
        run, typed = w.run, CLOUD
    else:
        # A cap on this machine has nothing to hold where the agent declares no price.
        declared = AGENTS["priced" if backend == "local" else agent]
        assert modal_plan(tmp_path, monkeypatch, SPEC + declared + MODAL_IMAGE, "--dry-run").code == 0
        run = functools.partial(pf11.run, tmp_path / "repo")
        typed = ["sweep", "--backend", backend, "--max-mde", "0.6", *(["--est-seconds", "30"] if backend == "modal" else [])]
    if sweeps == 1:
        local = without(typed, options=["--backend", "--max-mde", "--est-seconds"])
        done = run(*local, "--backend", "local", "--replicates", "30", "--max-mde", "0.9", "--name", "before", "--yes")
        assert done.code == 0, done
        typed = [*typed, "--pair-with", "before"]

    def own(rows: list[dict[str, Any]]) -> dict[str, Any]:
        (row,) = [row for row in rows if row["accepted"] == 0.6]
        assert row["sweeps"] == sweeps, row
        return row

    free = run(*typed, "--ladder", "--json")
    assert free.code in (0, 1), free.err
    rows = strict(free.out)["ladder"]["rows"]
    # A cloud account always has a cap, here one far over every row.
    none = (False, False) if backend == "cloud" else (None, None)
    assert [(row["over_cap"], row["all_sweeps_over_cap"]) for row in rows] == [none] * 3
    cost = own(rows)["cost"]
    one = sum(Decimal(repr(part)) for part in (cost["agent_usd"], cost["compute_usd"]) if part is not None)
    limit = str(Decimal(repr(already)) + one * Decimal(times))
    case = case_from(run, [*typed, "--max-cost", limit], priced_only=True)
    assert_held(case, float(limit), already)
    row, block = own(case.rows), block_of(case.text.out)
    assert (row["over_cap"], row["all_sweeps_over_cap"]) == over, (row, limit)
    assert ("0.600" in under_the_cap(block)) == (not any(over)), block


# ---------- the sweeps of a comparison ----------


@every_case()
def test_a_row_is_one_sweep_only_where_the_earlier_run_is_long_enough_for_its_size(case: Case) -> None:
    for row in case.counted:
        paired = value_of(case.typed, "--pair-with") is not None
        long_enough = paired and case.needs[row["accepted"]]["earlier_run"] is None
        assert row["sweeps"] == (1 if long_enough else 2), row
        if row["command"] is not None:
            assert (value_of(shlex.split(row["command"]), "--pair-with") is not None) == long_enough, row


def test_the_short_baselines_ladder_has_a_row_of_each_kind(folders: Path) -> None:
    got = strict(asked(folders / "baseline", "sweep", "--ladder", "--pair-with", "short-baseline", "--json").out)["ladder"]
    assert [row["sweeps"] for row in got["rows"]] == [1, 2, 2]
    assert got["paired_with_replicates"] == 100


@every_case("a baseline as long as its row", "a baseline one replicate short of its row")
def test_an_earlier_run_of_the_rows_own_replicates_is_long_enough_and_one_replicate_fewer_is_not(case: Case) -> None:
    (own,) = [row for row in case.rows if row["accepted"] == 0.4]
    short = own["replicates"] - case.ladder["paired_with_replicates"]
    assert short in (0, 1), "the earlier run was swept at the count the gate needs, or at one fewer"
    assert own["sweeps"] == 1 + short, own
    assert (value_of(shlex.split(own["command"]), "--pair-with") == "before") == (short == 0), own
    assert [row["sweeps"] for row in case.rows if row is not own] == [1, 2]


@every_case("a baseline with no replicates")
def test_beside_a_run_that_recorded_no_replicates_every_row_is_one_sweep_paired_with_it(case: Case) -> None:
    assert case.ladder["paired_with_replicates"] is None
    assert len(case.counted) == 3
    for row in case.counted:
        assert row["sweeps"] == 1 and value_of(shlex.split(row["command"]), "--pair-with") == "before", row
    said = block_of(case.text.out).said("sweeps")
    assert said == '1: run "before" recorded no replicates, so it is taken to be as long as the row'


# ---------- the commands ----------


#: The target a new baseline's command names, for the cases beside a run that recorded its own: the
#: one that run recorded, where the sweep file has another.
RECORDED = {"a short baseline": None, "a short baseline and a small size": None, "a changed agent": None, "a changed agent written with =": None, "a baseline of another target": PATCHED}


@pytest.mark.parametrize(("case", "name"), [pytest.param(name, name, marks=pytest.mark.slow if name in SLOW else ()) for name in CASES], indirect=["case"])
def test_a_rows_command_is_what_was_typed_with_its_own_size_and_replicates(case: Case, name: str) -> None:
    picks = dict(block_of(case.text.out).picks)
    for row in case.counted:
        if row["command"] is None:
            continue
        assert picks[f"{row['accepted']:.3f}"] == row["command"]
        first, *words = shlex.split(row["command"])
        assert first == COMMAND
        *words, option, count, size, accepted = words
        assert (option, int(count), size, float(accepted)) == ("--replicates", row["replicates"], "--max-mde", row["accepted"])
        dropped = ["--replicates", "--max-mde"]
        if row["sweeps"] == 2:
            dropped.append("--pair-with")
            if name in RECORDED:
                dropped += ["--target", "--name", "--note"]
                assert value_of(words, "--target") == RECORDED[name], row["command"]
                words = without(words, options=["--target"])
        assert words == without(case.typed, ["--yes"], dropped), row["command"]


def test_a_command_drops_what_makes_a_dry_run_wherever_it_was_typed(folders: Path) -> None:
    typed = ["--store", "elsewhere", "sweep", "--json", "--ladder", "--yes", "--dry-run", "--max-mde=0.9", "--name", "first"]
    got = strict(asked(folders / "one", *typed).out)["ladder"]
    for row in got["rows"]:
        assert shlex.split(row["command"]) == [
            COMMAND, "--store", "elsewhere", "sweep", "--name", "first", "--replicates", str(row["replicates"]), "--max-mde", repr(row["accepted"]),
        ]


@pytest.mark.parametrize(("folder", "words"), [
    ("one", "--max-mde 0.9"),
    ("another", f"--pair-with before --target {ROLLOUT} --max-mde 0.6"),
], ids=["a first sweep", "beside an earlier run"])
def test_a_commands_own_options_stand_before_a_bare_double_dash(folder: str, words: str, folders: Path) -> None:
    """After ``--`` every word is a file's name, so an option written there would be refused."""
    got = strict(asked(folders / folder, "sweep", "--ladder", "--json", *words.split(), "--", "prove.toml").out)
    for row in got["ladder"]["rows"]:
        first, verb, *more = shlex.split(row["command"])
        assert (first, verb) == (COMMAND, "sweep")
        assert more[-6:] == ["--replicates", str(row["replicates"]), "--max-mde", repr(row["accepted"]), "--", "prove.toml"], row["command"]
        plan = pf11.run(folders / folder, "sweep", "--dry-run", "--json", *more)
        assert plan.code == 0 and strict(plan.out)["plan"]["rollouts"] == row["rollouts"], plan


@every_case("a short baseline", "a changed agent", "a baseline of another target")
def test_a_new_baseline_is_said_to_be_the_agent_as_it_was_before_the_change(case: Case) -> None:
    said = block_of(case.text.out).said("sweeps")
    assert "new baseline" in said and "before the change" in said and "same name" in said, said


#: What the ``sweeps`` line says beside a run that recorded no target, where one was typed.
KEPT = 'run "before" recorded no target, so the pick line keeps your --target: point it at your agent as it was before the change'


@pytest.mark.parametrize(("case", "name"), [(name, name) for name in PAIRED], indirect=["case"])
def test_a_new_baseline_is_said_to_keep_a_typed_target_only_beside_a_run_that_recorded_none(case: Case, name: str) -> None:
    said = block_of(case.text.out).said("sweeps")
    assert said.count(KEPT) == (name == "a baseline with no target"), said
    assert ("recorded no target" in said) == ("your --target" in said) == (KEPT in said), said


def test_beside_a_run_that_recorded_no_target_nothing_more_is_said_where_none_was_typed(folders: Path) -> None:
    def said(folder: str, *words: str) -> str:
        return block_of(asked(folders / folder, "sweep", "--ladder", *words).out).said("sweeps")

    plain = said("no-target", "--pair-with", "before", "--max-mde", "0.6")
    assert plain == said("another", "--pair-with", "before", "--max-mde", "0.6"), "the same as beside a run that recorded one"
    for typed in (["--target", PATCHED], [f"--target={PATCHED}"]):
        assert KEPT in said("no-target", "--pair-with", "before", "--max-mde", "0.6", *typed)


def test_a_typed_target_is_not_said_to_be_kept_where_no_row_starts_a_new_baseline(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fewest_is(monkeypatch, lambda size: 20 - round(size * 10))
    typed = ("sweep", "--ladder", "--pair-with", "before", "--max-mde", "0.6", "--target", PATCHED)
    rows = strict(asked(folders / "no-target", *typed, "--json").out)["ladder"]["rows"]
    assert [row["sweeps"] for row in rows] == [1, 1, 1]
    said = block_of(asked(folders / "no-target", *typed).out).said("sweeps")
    assert "target" not in said and "new baseline" not in said, said


# ---------- the lines and the keys ----------


@every_case()
def test_the_labels_and_the_heads_stand_in_one_order_each_only_where_it_has_something_to_say(case: Case) -> None:
    block = block_of(case.text.out)
    _, kept = sizes_of(case.typed)
    marked = any(row["all_sweeps_over_cap"] for row in case.rows)
    past = any(row["replicates"] is None for row in case.rows)
    expected = {
        "pick": sum(row["command"] is not None for row in case.rows), "cap": marked, "beyond": past,
        "left out": len(kept) < 3, "sweeps": True, "catch": True,
    }
    assert [label for label, _ in block.lines] == [label for label in LABELS for _ in range(int(expected[label]))]
    assert block.heads == [*HEADS, *([MARK] if marked else [])]


@every_case()
def test_the_document_holds_these_keys_and_no_others(case: Case) -> None:
    assert set(case.ladder) == LADDER_KEYS and case.rows
    for row in case.rows:
        assert set(row) == ROW_KEYS, row
        if row["replicates"] is not None:
            assert set(row["cost"]) == COST_KEYS and row["note"] is None, row


@every_case()
def test_a_ladder_is_a_plan_or_a_refusal_with_the_exit_code_of_each(case: Case) -> None:
    assert (case.doc["verdict"], case.text.code) in {("plan", 0), ("refused", 1)}
    assert case.text.out.startswith("plan  ")


# ---------- the refusals ----------


@every_case("too few replicates", "a small size written with =", "a plan over its cap", "a short baseline")
def test_a_design_too_small_and_a_sweep_over_its_cap_are_refused_with_their_ladder(case: Case) -> None:
    assert case.text.code == 1 and case.doc["verdict"] == "refused"
    assert case.doc["reason"] == ("cost" if "0.50" in case.typed else "underpowered")
    assert case.rows and block_of(case.text.out).cells


def assert_no_ladder(run: Callable[..., Any], *typed: str) -> dict[str, Any]:
    """The refusal of ``typed`` with ``--ladder``, which prints no ladder and is the dry run's own."""
    text, plain = run(*typed, "--ladder"), run(*typed, "--dry-run")
    assert text.code == plain.code == 1, text
    assert text.out == plain.out and text.err == plain.err, text
    document = run(*typed, "--ladder", "--json")
    doc = strict(document.out)
    assert document.code == 1 and doc["verdict"] == "refused" and "ladder" not in doc, doc
    return doc


@pytest.mark.parametrize(("words", "reason"), [
    ("broken.toml", "spec"),
    ("prove.toml --target nowhere:rollout", "target"),
    ("prove.toml --max-mde 2", "option"),
    ("prove.toml --max-mde 0", "option"),
    ("prove.toml --max-cost 2", "option"),
    ("prove.toml --pair-with nothing", None),
])
def test_a_refusal_for_any_other_reason_prints_no_ladder(words: str, reason: str | None, tmp_path: Path) -> None:
    (tmp_path / "prove.toml").write_text(ONE, encoding="utf-8")
    (tmp_path / "broken.toml").write_text(ONE.replace("replicates = 108", "replicates = -1"), encoding="utf-8")
    doc = assert_no_ladder(functools.partial(pf11.run, tmp_path), "sweep", *words.split())
    assert reason is None or doc["reason"] == reason, doc


@pytest.mark.parametrize(("words", "reason"), [([], "cost"), (["--replicates", "20"], "underpowered")], ids=["enough replicates", "too few replicates"])
def test_a_cap_on_modal_with_no_estimate_prints_no_ladder(words: list[str], reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Such a cap refuses every sweep, so no row's command would run, whichever refusal comes first."""
    assert modal_plan(tmp_path, monkeypatch, SPEC + MODAL_IMAGE, "--dry-run").code == 0
    doc = assert_no_ladder(functools.partial(pf11.run, tmp_path / "repo"), "sweep", "--backend", "modal", "--max-cost", "1", *words)
    assert doc["reason"] == reason


@pytest.mark.parametrize("size", ["0", "1.5"])
def test_a_size_the_gate_does_not_take_has_no_ladder_where_the_cap_is_refused_first(size: str, w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate is a stand-in, so that a search for a change of 0 would end."""
    fewest_is(monkeypatch, lambda size: 100)
    w.write_spec(table=cloud_table(stop_cost=0.01, max_cost=1.0), extra=AGENTS["priced"], replicates=60)
    spent(w, 0.999)
    assert assert_no_ladder(w.run, *without(CLOUD, options=["--max-mde"]), "--max-mde", size)["reason"] == "cost"


def test_a_size_of_1_is_one_the_gate_takes_and_has_its_ladder_where_the_cap_is_refused_first(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.01, max_cost=1.0), extra=AGENTS["priced"], replicates=60)
    spent(w, 0.999)
    got = w.run(*without(CLOUD, options=["--max-mde"]), "--max-mde", "1", "--ladder", "--json")
    assert got.code == 1, got.err
    doc = strict(got.out)
    assert doc["reason"] == "cost" and [row["accepted"] for row in doc["ladder"]["rows"]] == [0.5], doc


def test_on_a_cloud_account_a_sweep_over_its_cap_has_its_ladder_and_a_ledger_that_cannot_be_read_has_none(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(stop_cost=0.01, max_cost=1.0), extra=AGENTS["priced"], replicates=60)
    spent(w, 0.999)
    case = case_from(w.run, CLOUD, priced_only=True)
    assert case.text.code == 1 and case.doc["reason"] == "cost" and len(case.rows) == 3
    assert not block_of(case.text.out).picks
    (w.root / "ledger.jsonl").write_text("not a ledger\n", encoding="utf-8")
    assert_no_ladder(w.run, *CLOUD)


def assert_part_of_a_design(run: Callable[..., Any], table: str, *typed: str) -> None:
    text, document = run(*typed, "--ladder"), run(*typed, "--ladder", "--json")
    assert text.code == document.code == 1 and text.out == "", text
    (error,) = [line for line in text.err.splitlines() if line.startswith("error: ")]
    assert "max_rollouts" in error and f"[{table}]" in error, error
    doc = strict(document.out)
    assert (doc["verdict"], doc["reason"]) == ("refused", "spec") and "ladder" not in doc, doc


def test_a_sweep_file_whose_backend_table_runs_part_of_a_design_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = SPEC + "\n[modal]\nmax_rollouts = 100\n" + MODAL_IMAGE
    assert modal_plan(tmp_path, monkeypatch, spec, "--dry-run").code == 0, "without the ladder it is a plan"
    assert_part_of_a_design(functools.partial(pf11.run, tmp_path / "repo"), "modal", "sweep", "--backend", "modal")


def test_a_sweep_file_whose_cloud_table_runs_part_of_a_design_is_refused(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table(max_rollouts=2), replicates=60)
    assert w.run(*CLOUD, "--dry-run").code == 0, "without the ladder it is a plan"
    assert_part_of_a_design(w.run, "cloud", *CLOUD)


@pytest.mark.parametrize(("backend", "table"), [("local", "modal"), ("local", "cloud"), ("modal", "cloud")])
def test_the_table_of_a_backend_the_sweep_does_not_run_on_refuses_nothing(backend: str, table: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def rows(spec: str) -> list[dict[str, Any]]:
        assert modal_plan(tmp_path, monkeypatch, spec, "--dry-run").code == 0
        got = asked(tmp_path / "repo", "sweep", "--backend", backend, "--max-mde", "0.6", "--ladder", "--json")
        assert got.code == 0, got
        return strict(got.out)["ladder"]["rows"]

    assert rows(SPEC + f"\n[{table}]\nmax_rollouts = 100\n" + (MODAL_IMAGE if backend == "modal" else "")) == rows(SPEC + MODAL_IMAGE)


@pytest.mark.parametrize("more", [["--try"], ["--resume"], ["--resume", "latest"], ["--max-rollouts", "10"], ["--max-rollouts=10"]], ids=" ".join)
@pytest.mark.parametrize("shape", [[], ["--json"], ["--dry-run"]], ids=["alone", "--json", "--dry-run"])
def test_the_ladder_takes_no_option_that_runs_part_of_a_design(more: list[str], shape: list[str], folders: Path) -> None:
    got = pf11.run(folders / "one", "sweep", "--ladder", *more, *shape)
    assert got.code == 2 and got.out == "", got
    lines = got.err.splitlines()
    assert lines[0].startswith("error: ") and more[0].split("=")[0] in lines[0] and "--ladder" in lines[0], got
    assert len(lines) > 1 and all(line.startswith("  next: ") for line in lines[1:]), got


# ---------- how it is drawn ----------


@pytest.mark.parametrize("width", [40, 80, 110])
def test_a_command_is_one_line_at_any_width(width: int, folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    typed = ("sweep", "--ladder", "--max-mde", "0.6", "--name", "a name as long as a line of a narrow terminal is wide")
    rows = strict(asked(folders / "one", *typed, "--json").out)["ladder"]["rows"]
    lines = on_a_terminal(folders / "one", monkeypatch, width, *typed).out.splitlines()
    for row in rows:
        assert f"  pick {row['accepted']:.3f}  {row['command']}" in lines, lines


@pytest.mark.parametrize("spec", ["priced.toml", "unpriced.toml"])
def test_the_table_fits_80_columns_under_a_million_rollouts(spec: str, folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fewest_is(monkeypatch, lambda size: 333_333 if size == 0.2 else 111_111 if size > 0.2 else 10_000_000)
    got = on_a_terminal(folders / "three", monkeypatch, 80, "sweep", spec, "--ladder")
    assert got.code in (0, 1), got.err
    lines = got.out.splitlines()
    at = next(at for at, line in enumerate(lines) if line.startswith("  change  "))
    assert all(len(line) <= 80 for line in lines[at : at + 4]), lines
    assert [line.split()[0] for line in lines[at + 1 : at + 4]] == ["0.300", "0.200", "0.100"], lines
    assert "999,999 rollouts" in lines[at + 2] and "2 sweeps, " in lines[at + 2], lines
    assert "over 1,000" in lines[at + 3] and lines[at + 4].startswith("  pick 0.300  "), lines


def test_a_table_wider_than_the_terminal_names_each_cell_under_its_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    typed = ("sweep", "--backend", "modal", "--est-seconds", "30", "--max-mde", "0.6", "--max-cost", "0.05", "--ladder")
    assert modal_plan(tmp_path, monkeypatch, SPEC + MODAL_IMAGE, "--dry-run").code == 0
    wide = block_of(asked(tmp_path / "repo", *typed).out)
    assert wide.heads[-1] == MARK, "a cap this small marks a row"
    lines = on_a_terminal(tmp_path / "repo", monkeypatch, 80, *typed, pretty=True).out.splitlines()
    text = "\n".join(lines)
    assert "  change  replicates" not in text, text
    for cells in wide.cells:
        at = lines.index(f"  {cells[0]}")
        end = next(i for i in range(at + 1, len(lines)) if not lines[i].startswith("      "))
        record = " ".join(" ".join(lines[at + 1 : end]).split())
        for head, cell in zip(wide.heads[1:], cells[1:]):
            assert cell == "" or f"{head} {cell}" in record, (record, head, cell)
