"""A sweep's plan works out its detection limits quickly, and every number it gives is 0.7.5's.

A sweep works out two limits before its first rollout, one with Fisher's test and one with the paired
test. In 0.7.5 that imported ``scipy.stats`` on every start and read the 201 base rates of the grid one
at a time. ``_limits`` now has two ways to the chance of each count of events, ``_chances``: a quick
one, from log-factorials, with no import of ``scipy.stats`` and a row for every base rate at once; and
scipy's own binomial, 0.7.5's.

**What decides.** The quick chances decide only where they cannot be wrong. A power within ``_GUARD``
of the value it is compared with, a count above ``_MEASURED_TO`` runs a side, and a Fisher rejection
region whose rises are not the mirror of its falls are left to scipy's own chances, so a limit cannot
move. The paired test's critical counts are worked out in whole numbers.

**Where the expected numbers come from.** Never from the build under test:

- ``fixtures/sweep-start-0.7.5`` holds what 0.7.5 answered for 352 designs, what 28 commands printed
  and what files a sweep left, with the script that printed them;
- the same folder holds 0.7.5's own ``_limits.py``, byte for byte. A comparison whose target is one of
  0.7.5's powers, or the float next to it, needs that power as this machine rounds it, so 0.7.5's
  module works it out here;
- the paired critical counts come from ``math.comb`` and ``Fraction``, and four limits from the closed
  forms of ``test_worst_base_rate_limit.py``.

No test holds a time. What makes a start slow is held instead: what it imports and how often it asks
for the chances. A command runs in an interpreter of its own, because this process has ``scipy.stats``
loaded already.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import importlib.util
import inspect
import json
import math
import re
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest
from scipy import stats as sps

from conftest import shared
from poisson_prove import _limits
from test_pf4_stats import assert_limit
from test_worst_base_rate_limit import largest
from wording_support import block_since, plan_since, without_next

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sweep-start-0.7.5"
#: 0.7.5's ``src/poisson_prove/_limits.py``: ``git show v0.7.5:src/poisson_prove/_limits.py``.
BEFORE_SHA256 = "7ae272fd5aa790d12bd5021e090c02346d1910fcc172da5794c3cb1e59e10d9d"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


assert hashlib.sha256((FIXTURE / "_limits.py").read_bytes()).hexdigest() == BEFORE_SHA256
#: 0.7.5's limits.
before = _load("limits_of_0_7_5", FIXTURE / "_limits.py")
#: The designs, the commands and the helpers the kept answers were printed with.
printed = _load("sweep_start_printer", FIXTURE / "print_main.py")

Q, POWER = 0.05, 0.8
TESTS = ("fisher", "mcnemar")
Read = printed.Read


def forget() -> None:
    """Empty every memory of the module under test."""
    for kept in vars(_limits).values():
        if hasattr(kept, "cache_clear"):
            kept.cache_clear()


@pytest.fixture
def fresh() -> Iterator[None]:
    """The module's memories empty at the start, and nothing a changed module worked out left after."""
    forget()
    yield
    forget()


def note_chances(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, bool]]:
    """Every call of ``_chances`` from here on: the count, and whether it asked for scipy's own."""
    real, asked = _limits._chances, []

    def noted(n: int, rates: Any, exact: bool) -> Any:
        asked.append((int(n), bool(exact)))
        return real(n, rates, exact)

    monkeypatch.setattr(_limits, "_chances", noted)
    return asked


def reading(read: Any, *, n_a: int | None = None, power: float = POWER) -> Any:
    return _limits.design(
        conditions=read.tests, events=1, n_a=read.n if n_a is None else n_a, n_b=read.n,
        threshold=read.accepted, q=Q, power=power, test=read.test,
    )


def assert_same(now: dict[str, Any], then: dict[str, Any], where: Any) -> None:
    """Every field the very one 0.7.5 gives here, but Fisher's smallest p: 0.7.5 worked it out from
    logarithms, which round otherwise from one machine to the next. It is held to one part in 1e11."""
    now, then = dict(now), dict(then)
    smallest, was = now.pop("p_min"), then.pop("p_min")
    assert smallest == (pytest.approx(was, rel=1e-11, abs=0) if now["test"] == "fisher" else was), where
    assert now == then, where


def assert_reads_as_before(read: Any, *, n_a: int | None = None, power: float = POWER) -> None:
    now = printed.answer(_limits, read, n_a=n_a, power=power)
    assert_same(now, printed.answer(before, read, n_a=n_a, power=power), (read, n_a, power))


# ---------- the start: scipy.stats is not loaded ----------


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The folders of the three designs, the quickstart's with a store of one run (``one``) and a store
    of that run and the patched agent's paired with it (``two``)."""

    def build(folder: Path) -> str:
        printed.make(folder)
        return str(folder)

    return Path(shared(tmp_path_factory, "sweep-start", build))


@pytest.mark.parametrize("as_json", [(), ("--json",)], ids=["text", "json"])
def test_a_dry_run_of_the_quickstart_loads_no_scipy_stats(tmp_path: Path, as_json: tuple[str, ...]) -> None:
    assert printed.run(tmp_path, ["init", "--example"]).code == 0
    ran = printed.run(tmp_path, ["sweep", "--dry-run", *as_json])
    assert ran.code == 0, ran.stderr
    assert "0.199 at its worst base rate" in ran.stdout or json.loads(ran.stdout)["design_mde"]["mde"] == 0.1991
    assert not ran.loaded


STARTS = [
    pytest.param("large", (), 0, id="40-conditions-by-500"),
    pytest.param("small", ("--max-mde", "0.55"), 0, id="4-conditions-by-31"),
    pytest.param("quickstart", printed.PAIRED, 0, id="paired-with-an-earlier-run"),
    pytest.param("quickstart", ("--replicates", "1000"), 0, id="1000-replicates"),
    pytest.param("quickstart", ("--replicates", "2"), 1, id="refused-nothing-can-be-flagged"),
    pytest.param("quickstart", ("--replicates", "100"), 1, id="refused-too-few"),
]


@pytest.mark.parametrize(("folder", "words", "code"), STARTS)
def test_a_plan_loads_no_scipy_stats_whether_it_passes_or_is_refused(
    world: Path, folder: str, words: tuple[str, ...], code: int
) -> None:
    ran = printed.run(world / folder, ["sweep", "--dry-run", *words])
    assert ran.code == code, ran.stderr
    assert "rollouts of mock-agent" in ran.stdout
    assert not ran.loaded


NOTED = """\
import json, os, sys
from poisson_prove.examples import mock_agent

called = []


def rollout(cfg, seed):
    if not called:
        with open("first.json", "w", encoding="utf-8") as f:
            json.dump({"loaded": "scipy.stats" in sys.modules, "pid": os.getpid()}, f)
    called.append(seed)
    return mock_agent.rollout(cfg, seed)
"""


def test_scipy_stats_is_not_loaded_when_a_sweep_calls_its_first_rollout(tmp_path: Path) -> None:
    (tmp_path / "prove.toml").write_text(printed.SPECS["quickstart"], encoding="utf-8")
    (tmp_path / "noted.py").write_text(NOTED, encoding="utf-8")
    ran = printed.run(tmp_path, ["sweep", "--yes", "--target", "noted:rollout"])
    assert ran.code == 0, ran.stderr
    first = json.loads((tmp_path / "first.json").read_text(encoding="utf-8"))
    assert first["pid"] == ran.pid, "the first rollout ran in another process, which says nothing here"
    assert not first["loaded"]


def test_a_whole_sweep_gives_its_baseline_limits_and_loads_no_scipy_stats(tmp_path: Path) -> None:
    """The figure worked out after the last rollout, a limit for each condition and outcome."""
    (tmp_path / "prove.toml").write_text(printed.SPECS["small"], encoding="utf-8")
    ran = printed.run(tmp_path, ["sweep", "--yes", "--json", "--max-mde", "0.55"])
    assert ran.code == 0, ran.stderr
    by_event = json.loads(ran.stdout)["baseline"]["by_event"]
    rises = [cell["mde_rise"] for event in by_event.values() for cell in event["cells"]]
    assert len(rises) == 8 and any(isinstance(rise, float) for rise in rises), rises
    assert not ran.loaded


@pytest.mark.parametrize(("test", "most"), [("fisher", 700), ("mcnemar", 350)])
def test_a_reading_of_the_quickstart_asks_for_few_chances_and_never_scipys_own(
    test: str, most: int, monkeypatch: pytest.MonkeyPatch, fresh: None
) -> None:
    """One base rate at a time, the pass check alone would ask thousands of times under Fisher's test,
    which also reads larger counts than the design's own."""
    asked = note_chances(monkeypatch)
    assert reading(Read(18, 194, 0.2, test)).passes
    assert [n for n, exact in asked if exact] == []
    assert 0 < len(asked) <= most


# ---------- the numbers: 0.7.5's, kept ----------

KEPT = json.loads((FIXTURE / "designs.json").read_text(encoding="utf-8"))


def _blocks() -> Iterator[Any]:
    for test in TESTS:
        for tests in (1, 2, 8, 18):
            rows = [row for row in KEPT[: len(printed.GRID)] if row["read"][0] == tests and row["read"][3] == test]
            yield pytest.param(rows, id=f"{test}-over-{tests}")
    for row in KEPT[len(printed.GRID) :]:
        tests, n, accepted, test = row["read"]
        yield pytest.param([row], id=f"{test}-{n}-over-{tests}-accepting-{accepted}")


def test_the_kept_answers_are_of_every_design() -> None:
    assert [Read(*row["read"]) for row in KEPT] == printed.DESIGNS
    assert len(KEPT) == 336 + 16


@pytest.mark.parametrize("rows", list(_blocks()))
def test_a_design_reads_as_0_7_5_read_it(rows: list[dict[str, Any]]) -> None:
    """Every field but ``worst_power``. The last digit of the smallest p was the machine's, so it is held
    to one part in 1e9 of the kept one and closer to the value 0.7.5 gives here; every other field is the
    kept value itself."""
    for row in rows:
        read = Read(*row["read"])
        now, then = printed.answer(_limits, read), dict(row["answer"])
        smallest = now.pop("p_min")
        assert smallest == pytest.approx(then.pop("p_min"), rel=1e-9, abs=0), read
        here = before.paired_p_min(read.n) if read.test == "mcnemar" else before.fisher_p_min(read.n, read.n)
        assert smallest == pytest.approx(here, rel=1e-11 if read.test == "fisher" else 0, abs=0), read
        assert now == then, read


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("n", "tests"), [(20, 18), (60, 2), (102, 1), (194, 18)])
def test_the_limit_is_the_one_the_closed_forms_give(test: str, n: int, tests: int) -> None:
    found, want = reading(Read(tests, n, 0.2, test)), largest(test, n, tests)
    assert_limit(found.mde, want.limit, (found.base_rate, want))
    assert found.base_rate == want.base


# ---------- a power on the target: scipy's own chances decide ----------

SIZES = (12, 40, 75, 131, 194)
FAMILIES = (1, 4, 18)


def either_side(target: float) -> list[float]:
    """A target and the floats next to it, those a design may ask for."""
    near = (math.nextafter(target, 0.0), target, math.nextafter(target, 1.0))
    return [value for value in near if 0.0 < value < 1.0]


def lowest_before(n: int, tests: int, accepted: float, test: str) -> float:
    return float(before._worst(n, n, Q / tests, accepted, test, True)[0])


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize("tests", FAMILIES)
@pytest.mark.parametrize("n", SIZES)
def test_a_target_on_the_power_at_the_limit_moves_no_limit(test: str, tests: int, n: int) -> None:
    level = Q / tests
    base, steps = before._largest_limit(n, n, level, test, POWER)
    at_the_limit = before._power_at(base, n, n, level, float(before._grid(1.0 - base)[steps - 1]), test, True)
    for target in either_side(at_the_limit):
        assert_reads_as_before(Read(tests, n, 0.2, test), power=target)


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize("tests", FAMILIES)
@pytest.mark.parametrize("n", SIZES)
def test_a_target_on_the_lowest_power_passes_the_designs_it_passed(test: str, tests: int, n: int) -> None:
    """A lowest power passes from 1e-12 under the target, so that is where the answer turns."""
    for target in either_side(lowest_before(n, tests, 0.3, test) + 1e-12):
        assert_reads_as_before(Read(tests, n, 0.3, test), power=target)


#: The designs whose next count has a lower power than their own, so that a target on the next count's is
#: one their own count reaches: there the answer rests on the larger count alone.
FALLS_NEXT = {(1, 75, 0.3), (1, 75, 0.5), (4, 12, 0.5), (18, 12, 0.5)}


@pytest.mark.parametrize("accepted", [0.3, 0.5])
@pytest.mark.parametrize("tests", FAMILIES)
@pytest.mark.parametrize("n", SIZES)
def test_a_target_on_the_next_counts_power_refuses_the_designs_it_refused(n: int, tests: int, accepted: float) -> None:
    own, following = (lowest_before(count, tests, accepted, "fisher") for count in (n, n + 1))
    assert (following < own) == ((tests, n, accepted) in FALLS_NEXT) or own > 1.0 - 1e-6
    for target in either_side(following + 1e-12):
        assert_reads_as_before(Read(tests, n, accepted, "fisher"), power=target)


def _stops_at(power: float, n: int) -> float | None:
    """The target whose reading of larger counts stops at ``n`` for exactly this lowest power."""
    for target in (power - before._HOLD_MARGIN / math.sqrt(n), (power - before._HOLD_REACH) / (1.0 - before._HOLD_REACH)):
        if 0.0 < target < 1.0 and abs(before._hold_target(target, n) - power) < 1e-12:
            return target
    return None


def counts_read(module: ModuleType, n: int, level: float, accepted: float, target: float, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The larger counts a module reads for a design of ``n`` a side."""
    real, read = module._worst, []

    def noted(n_a: int, n_b: int, *rest: Any) -> Any:
        read.append(n_b)
        return real(n_a, n_b, *rest)

    with monkeypatch.context() as patched:
        patched.setattr(module, "_worst", noted)
        module._falls_short_above(n, n, level, accepted, target)
    return read


@pytest.mark.parametrize("accepted", [0.3, 0.5])
@pytest.mark.parametrize("tests", FAMILIES)
@pytest.mark.parametrize("n", SIZES)
def test_a_next_count_on_the_stopping_point_stops_the_reading_where_it_stopped(
    n: int, tests: int, accepted: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = _stops_at(lowest_before(n + 1, tests, accepted, "fisher"), n + 1)
    if stop is None:
        assert (tests, n, accepted) in {(1, 194, 0.5), (4, 12, 0.3), (4, 194, 0.5), (18, 12, 0.3), (18, 12, 0.5), (18, 194, 0.5)}
        return
    for target in either_side(stop):
        assert_reads_as_before(Read(tests, n, accepted, "fisher"), power=target)
        now, then = (counts_read(module, n, Q / tests, accepted, target, monkeypatch) for module in (_limits, before))
        assert now == then and now[0] == n + 1, (target, now, then)


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize(("events", "n"), [(0, 60), (7, 60), (30, 60), (50, 194), (97, 194)])
def test_a_target_on_the_power_at_a_rows_limit_moves_no_row(test: str, events: int, n: int) -> None:
    level, share = Q / 4, events / n

    def row(module: ModuleType, target: float) -> dict[str, Any]:
        found = module.paired_limits(events, n, level, target) if test == "mcnemar" else module.fisher_limits(events, n, n, level, target)
        return dataclasses.asdict(found)

    rise = np.array([row(before, POWER)["rise"]["value"]])
    power = before.paired_power(share, n, level, rise, True) if test == "mcnemar" else before.fisher_power(share, n, n, level, rise, True)
    for target in either_side(float(power[0])):
        assert_same(row(_limits, target), row(before, target), target)


# ---------- the quick chances ----------

CLOSE = 1e-10


def changes_from(base: float, changes: Sequence[float]) -> np.ndarray:
    """The changes there is room for, and the whole room: a share of exactly 1."""
    return np.array([*(change for change in changes if base + change <= 1.0), 1.0 - base])


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize("n", [50, 194, 500, 1000])
def test_the_quick_power_is_scipys_own_to_1e_10(test: str, n: int) -> None:
    level = Q / 18
    for base in (0.0, 0.1, 0.25, 0.375, 0.4, 0.5, 0.975):
        changes = changes_from(base, (0.05, 0.1, 0.2))
        if test == "mcnemar":
            want = before.paired_power(base, n, level, changes, True)
            quick = _limits.paired_power(base, n, level, changes, True, exact=False)
        else:
            want = before.fisher_power(base, n, n, level, changes, True)
            weights = _limits._fisher_weights(base, n, n, level, True, exact=False)
            quick = _limits._binomial_mean(weights, n, base + changes, exact=False)
        assert float(np.max(np.abs(quick - want))) < CLOSE, base


@pytest.mark.parametrize("n", [2500, 5000])
def test_the_quick_chances_hold_up_to_the_most_runs_they_are_used_for(n: int) -> None:
    shares = np.array([0.0, 0.1, 0.25, 0.375, 0.4, 0.45, 0.5, 0.975, 1.0])
    want = sps.binom.pmf(np.arange(n + 1), n, shares[:, None])
    assert float(np.max(np.abs(_limits._chances(n, shares, False) - want))) < CLOSE
    assert np.array_equal(_limits._chances(n, shares, True), want)
    for base in shares[:-1]:
        changes = changes_from(float(base), (0.02, 0.04, 0.05, 0.1, 0.2))
        quick = _limits.paired_power(float(base), n, Q / 18, changes, True, exact=False)
        power = before.paired_power(float(base), n, Q / 18, changes, True)
        assert float(np.max(np.abs(quick - power))) < CLOSE, base


# ---------- the paired test's critical counts ----------


@functools.cache
def critical_counts(pairs: int, level: float) -> list[int]:
    """For each count of discordant pairs, the smallest larger count whose exact two-sided p is below the
    level, or one more than the pairs when none is."""
    out, limit = [], Fraction(level)
    for discordant in range(pairs + 1):
        tail, found = 0, discordant + 1
        for smaller in range((discordant + 1) // 2):
            tail += math.comb(discordant, smaller)
            if not Fraction(2 * tail, 2**discordant) < limit:
                break
            found = discordant - smaller
        out.append(found)
    return out


CRITICAL = """\
import json, sys
from poisson_prove import _limits
found = [_limits._paired_critical(pairs, level).tolist() for pairs, level in json.loads(sys.argv[1])]
print(json.dumps({"found": found, "loaded": "scipy.stats" in sys.modules}))
"""


def test_the_critical_counts_are_the_exact_ones_and_load_no_scipy_stats() -> None:
    asked = [(pairs, Q / tests) for pairs in (1, 2, 3, 7, 50, 194, 500) for tests in (1, 2, 4, 18, 80, 200, 1e6, 1e10)]
    done = subprocess.run([sys.executable, "-I", "-c", CRITICAL, json.dumps(asked)], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout)
    for (pairs, level), found in zip(asked, seen["found"]):
        assert found == critical_counts(pairs, level), (pairs, level)
    assert not seen["loaded"]


@pytest.mark.parametrize("pairs", [14, 50, 194])
def test_a_paired_p_equal_to_the_level_does_not_reject(pairs: int) -> None:
    """At 1/4, 1/8 and on to 1/8192 a p can be the level itself: ``k`` pairs that all moved one way have a
    p of ``2 / 2**k``."""
    for halvings in range(2, 14):
        level = 2.0**-halvings
        found = _limits._paired_critical(pairs, level).tolist()
        assert found == critical_counts(pairs, level) == before._paired_critical(pairs, level).tolist(), level
        assert found[halvings + 1] == halvings + 2, "every pair one way, a p of the level: not a rejection"


# ---------- the limits of a row, and of arms of two sizes ----------


@pytest.mark.parametrize("test", TESTS)
@pytest.mark.parametrize("tests", [1, 4, 18, 80])
def test_a_rows_limits_are_the_ones_0_7_5_gave(test: str, tests: int) -> None:
    for n in (1, 2, 5, 10, 12, 20, 31, 60, 194):
        for events in sorted({0, 1, n // 3, n - 1, n}):
            now, then = (
                module.paired_limits(events, n, Q / tests, POWER) if test == "mcnemar"
                else module.fisher_limits(events, n, n, Q / tests, POWER)
                for module in (_limits, before)
            )
            assert_same(dataclasses.asdict(now), dataclasses.asdict(then), (events, n))


def test_a_rows_limits_with_arms_of_two_sizes_are_the_ones_0_7_5_gave() -> None:
    for events in (0, 1, 13, 39, 40):
        now, then = (module.fisher_limits(events, 40, 77, Q / 4, POWER) for module in (_limits, before))
        assert_same(dataclasses.asdict(now), dataclasses.asdict(then), events)


def test_a_design_with_arms_of_two_sizes_reads_as_0_7_5_read_it(fresh: None) -> None:
    """150 against 150 comes first, in the same process: an answer kept for it must not be given to 194
    against 150."""
    for n_a, read in (
        (150, Read(18, 150, 0.2, "fisher")),
        (194, Read(18, 150, 0.2, "fisher")),
        (30, Read(4, 60, 0.4, "fisher")),
        (60, Read(4, 30, 0.4, "fisher")),
        (90, Read(1, 30, 0.28, "fisher")),
        (194, Read(18, 150, 0.2, "mcnemar")),
        (30, Read(4, 60, 0.4, "mcnemar")),
    ):
        assert_reads_as_before(read, n_a=n_a)


# ---------- what the commands print and write ----------

PRINTED = json.loads((FIXTURE / "commands.json").read_text(encoding="utf-8"))
#: A line of a JSON document whose value is a float.
FLOAT_LINE = re.compile(r'^(\s*(?:"(?:[^"\\]|\\.)*": )?)(-?\d+(?:\.\d+(?:e[+-]\d+)?|e[+-]\d+))(,?)$')


def floats_apart(lines: list[str]) -> tuple[list[str], list[float]]:
    """A JSON document's lines with every float value taken out, and the floats."""
    words, floats = [], []
    for line in lines:
        found = FLOAT_LINE.match(line)
        if found:
            floats.append(float(found[2]))
            line = f"{found[1]}FLOAT{found[3]}"
        words.append(line)
    return words, floats


def said_since(lines: list[str], typed: bool) -> list[str]:
    """0.7.5's lines, with the two texts that name the accepted number as they read when none was typed."""
    if typed:
        return lines
    return [
        line.replace("and you accept 0.200", "and the most accepted by default is 0.200").replace(
            "you accept up to 0.200)", "the most accepted by default is 0.200)"
        )
        for line in lines
    ]


def baseline_since(lines: list[str]) -> list[str]:
    """0.7.5's lines, with the new baseline a paired sweep is refused for as it reads since: it sweeps
    the agent the earlier run called, so the target typed for the change is not in it."""
    changed = f" --target {printed.PAIRED[printed.PAIRED.index('--target') + 1]}"
    return [
        line.replace(changed, "") if "poisson-prove sweep" in line and "--pair-with" not in line else line
        for line in lines
    ]


def test_the_kept_outputs_are_of_every_command() -> None:
    assert list(PRINTED) == list(printed.COMMANDS)


@pytest.mark.parametrize("name", list(printed.COMMANDS))
def test_a_command_prints_what_0_7_5_printed(world: Path, name: str) -> None:
    """The exit code, stdout and stderr, but for a run's own id, salt, day and place. The floats of a
    document are held to one part in 1e9, since a p's last digit is the machine's. A command that
    typed no ``--max-mde`` is told since that 0.200 is the default and not what the person accepts,
    the new baseline of a sweep refused for its earlier run reads as ``baseline_since`` says, and
    ``diff``'s and ``check``'s lines under the verdict's as ``block_since`` says. A plan that can run
    has the one line ``plan_since`` adds, and ends with the sweep to run (``without_next``)."""
    folder, words = printed.COMMANDS[name]
    ran, kept = printed.run(world / folder, words), PRINTED[name]
    typed = "--max-mde" in words
    assert ran.code == kept["exit"], ran.stderr
    said, wrote = said_since(kept["stdout"], typed), said_since(kept["stderr"], typed)
    if name.startswith("refused-for-the-earlier-run"):
        assert baseline_since(said + wrote) != said + wrote
        said, wrote = baseline_since(said), baseline_since(wrote)
    assert printed.shown(ran.stderr) == wrote
    now, then = printed.shown(ran.stdout), said
    if "--json" in words:
        if '  "verdict": "plan",' in then and kept["exit"] == 0:
            # The document of a dry run that passed has the sweep to run in ``next``, which was empty.
            (at,) = [i for i, line in enumerate(now) if line.startswith('  "next": [')]
            assert re.fullmatch(r'    "poisson-prove sweep .*--json.*"', now[at + 1]) and "--dry-run" not in now[at + 1], now[at + 1]
            now[at : at + 3] = ['  "next": []' + now[at + 2].strip().removeprefix("]")]
        (now, now_floats), (then, then_floats) = floats_apart(now), floats_apart(then)
        assert now == then
        assert now_floats == pytest.approx(then_floats, rel=1e-9, abs=0)
    elif words[0] in ("diff", "check") and any(line.startswith("  fragility  ") for line in then):
        then = block_since("\n".join(then), "\n".join(now), words[0]).splitlines()
    elif kept["exit"] == 0 and then and then[0].startswith("plan  "):
        then = plan_since("\n".join(then)).splitlines()
        now = without_next("\n".join(now)).splitlines()
    assert now == then


FILES = json.loads((FIXTURE / "files.json").read_text(encoding="utf-8"))


def test_a_dry_run_leaves_no_file_anywhere(tmp_path: Path) -> None:
    """Not in the home, cache, state or temporary folder, the working folder or a store."""
    assert printed.left(tmp_path, printed.SMALL_PLAN) == ["work/prove.toml"] == FILES["plan"]


def test_a_whole_sweep_leaves_the_files_0_7_5_left_and_no_other(tmp_path: Path) -> None:
    assert printed.left(tmp_path, printed.SMALL_SWEEP) == FILES["sweep"]


# ---------- how the parts are put together ----------


@pytest.mark.parametrize("name", ["_worst", "_falls_short_above", "_hold_target", "design", "_paired_critical"])
def test_a_function_keeps_its_name_and_arguments(name: str) -> None:
    now, then = (
        [(p.name, p.kind, p.default) for p in inspect.signature(getattr(module, name)).parameters.values()]
        for module in (_limits, before)
    )
    assert now == then


def test_a_reading_reaches_the_pass_check_through_the_module(monkeypatch: pytest.MonkeyPatch) -> None:
    """For its own count and for the larger ones, so a test or a caller that replaces it is asked."""
    real, asked = _limits._worst, []

    def noted(*args: Any) -> Any:
        asked.append(args[1])
        return real(*args)

    assert len(real(102, 102, Q, 0.2, "fisher", True)) == 3
    monkeypatch.setattr(_limits, "_worst", noted)
    found = reading(Read(1, 102, 0.2, "fisher"))
    assert asked == [102, 103]
    assert (found.passes_alone, found.refused_above) == (True, 103)


LOWEST = [
    pytest.param(n, n, tests, accepted, test, id=f"{test}-{n}-over-{tests}-accepting-{accepted}")
    for n in (12, 60, 194, 500) for tests in (1, 18) for accepted in (0.054, 0.2, 0.5, 1.0) for test in TESTS
] + [
    pytest.param(n_a, n_b, tests, accepted, "fisher", id=f"fisher-{n_a}-against-{n_b}")
    for n_a, n_b, tests, accepted in ((194, 150, 18, 0.2), (30, 60, 4, 0.4), (30, 90, 1, 0.28), (90, 30, 1, 0.143))
]


@pytest.mark.parametrize(("n_a", "n_b", "tests", "accepted", "test"), LOWEST)
def test_the_lowest_power_over_the_base_rates_is_0_7_5s_to_1e_10(n_a: int, n_b: int, tests: int, accepted: float, test: str) -> None:
    now, then = (module._worst(n_a, n_b, Q / tests, accepted, test, True)[0] for module in (_limits, before))
    assert abs(now - then) < CLOSE


# ---------- above the most runs the quick chances were measured at ----------


@pytest.fixture
def ceiling(monkeypatch: pytest.MonkeyPatch, fresh: None) -> Callable[[Callable[[], Any]], tuple[Any, list[tuple[int, bool]]]]:
    """Runs a call with the quick chances allowed up to 40 runs a side, and gives what it asked for."""

    def run(call: Callable[[], Any]) -> tuple[Any, list[tuple[int, bool]]]:
        with monkeypatch.context() as patched:
            patched.setattr(_limits, "_MEASURED_TO", 40)
            asked = note_chances(patched)
            forget()
            return call(), asked

    return run


def test_the_quick_chances_are_used_up_to_5000_runs_a_side() -> None:
    assert _limits._MEASURED_TO == 5000


def test_at_the_most_runs_the_quick_chances_decide_and_a_larger_count_asks_for_scipys_own(ceiling: Any) -> None:
    """A design that passes Fisher's test is read at larger counts, each asked about on its own."""
    found, asked = ceiling(lambda: reading(Read(4, 40, 0.4, "fisher")))
    assert found.passes_alone
    assert {(n, exact) for n, exact in asked if n <= 40} == {(40, False)}
    larger = {(n, exact) for n, exact in asked if n > 40}
    assert (41, True) in larger and all(exact for _, exact in larger)
    for call in (
        lambda: reading(Read(4, 40, 0.4, "mcnemar")),
        lambda: _limits.fisher_limits(9, 40, 40, Q / 4, POWER),
        lambda: _limits.paired_limits(0, 40, Q / 4, POWER),
    ):
        assert set(ceiling(call)[1]) == {(40, False)}
    # From 9 of 40 the row's own walk may settle every change without asking for a chance.
    assert set(ceiling(lambda: _limits.paired_limits(9, 40, Q / 4, POWER))[1]) <= {(40, False)}


def test_above_the_most_runs_everything_asks_for_scipys_own(ceiling: Any) -> None:
    for call in (
        lambda: reading(Read(4, 41, 0.4, "fisher")),
        lambda: reading(Read(4, 41, 0.4, "mcnemar")),
        lambda: _limits.fisher_limits(9, 41, 41, Q / 4, POWER),
        lambda: _limits.paired_limits(0, 41, Q / 4, POWER),
    ):
        asked = ceiling(call)[1]
        assert asked and all(exact for _, exact in asked)
    assert all(exact for _, exact in ceiling(lambda: _limits.paired_limits(9, 41, Q / 4, POWER))[1])


@pytest.mark.parametrize(("n_a", "n_b"), [(41, 40), (40, 41), (41, 20), (20, 41)])
def test_fishers_test_reads_its_larger_arm_and_the_paired_test_its_pairs(ceiling: Any, n_a: int, n_b: int) -> None:
    for call in (
        lambda: reading(Read(1, n_b, 0.4, "fisher"), n_a=n_a),
        lambda: _limits.fisher_limits(9, n_a, n_b, Q / 4, POWER),
    ):
        asked = ceiling(call)[1]
        assert asked and all(exact for _, exact in asked)
    asked = ceiling(lambda: reading(Read(1, n_b, 0.4, "mcnemar"), n_a=n_a))[1]
    assert asked and not any(exact for _, exact in asked)


# ---------- near the value a power is compared with ----------

#: How far a power is from the value it is compared with, and whether scipy's own chances then decide.
DISTANCES = [(5e-10, True), (-5e-10, True), (3e-9, False), (-3e-9, False)]


@pytest.mark.parametrize(("off", "asks"), DISTANCES)
@pytest.mark.parametrize("own", [0.9999, 0.1])
def test_a_power_near_the_target_is_scipys_own_to_decide(off: float, asks: bool, own: float) -> None:
    asked: list[bool] = []

    def power(exact: bool) -> np.ndarray:
        asked.append(bool(exact))
        return np.array([own if exact else POWER + off])

    found = _limits._reaches(power, 100, POWER)
    assert (True in asked) == asks
    assert found.tolist() == [own >= POWER if asks else off > 0]


def replaced(monkeypatch: pytest.MonkeyPatch, at_102: float, own: float) -> tuple[list[int], list[int]]:
    """The pass check replaced: the lowest power given at 102 a side, a high one at every other count, and
    ``own`` from scipy's own chances. Gives the counts each of the two is asked for."""
    asked: list[int] = []
    asked_exact: list[int] = []

    def worst(n_a: int, n_b: int, *rest: Any) -> tuple[float, float, bool]:
        asked.append(n_b)
        return (at_102 if n_b == 102 else 0.9999), 0.0, True

    def worst_exact(n_a: int, n_b: int, *rest: Any) -> tuple[float, float, bool]:
        asked_exact.append(n_b)
        return own, 0.0, True

    monkeypatch.setattr(_limits, "_worst", worst)
    monkeypatch.setattr(_limits, "_worst_exact", worst_exact)
    return asked, asked_exact


@pytest.mark.parametrize(("off", "asks"), DISTANCES)
@pytest.mark.parametrize("own", [0.9999, 0.1])
def test_a_lowest_power_near_the_target_is_scipys_own_to_decide(
    off: float, asks: bool, own: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, exact = replaced(monkeypatch, POWER + off, own)
    found = reading(Read(1, 102, 0.2, "fisher"))
    assert exact == ([102] if asks else [])
    assert found.passes_alone == (own >= POWER if asks else off > 0)


@pytest.mark.parametrize(("off", "asks"), DISTANCES)
@pytest.mark.parametrize("own", [0.9999, 0.1])
def test_a_larger_counts_power_near_the_target_is_scipys_own_to_decide(
    off: float, asks: bool, own: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, exact = replaced(monkeypatch, POWER + off, own)
    found = _limits._falls_short_above(101, 101, Q, 0.2, POWER)
    assert exact == ([102] if asks else [])
    assert found == (None if (own >= POWER if asks else off > 0) else 102)


@pytest.mark.parametrize(("off", "asks"), DISTANCES)
@pytest.mark.parametrize("own", [0.9999, 0.85])
def test_a_larger_counts_power_near_the_stopping_point_is_scipys_own_to_decide(
    off: float, asks: bool, own: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At or above the stopping point the reading ends at 102; under it, 103 is read too."""
    stop = _limits._hold_target(POWER, 102)
    assert 0.85 < stop < 0.9
    asked, exact = replaced(monkeypatch, stop + off, own)
    assert _limits._falls_short_above(101, 101, Q, 0.2, POWER) is None
    assert exact == ([102] if asks else [])
    assert asked == ([102] if (own >= stop if asks else off > 0) else [102, 103])


# ---------- arrays the module keeps, and regions that are not mirror images ----------


def test_the_critical_counts_kept_between_calls_cannot_be_written_to(fresh: None) -> None:
    """The gate, a row's limits and a run's baseline figure share the array."""
    kept = _limits._paired_critical(50, 0.01)
    with pytest.raises(ValueError, match="read-only"):
        kept[0] = 0


def test_the_log_factorials_kept_between_calls_cannot_be_written_to(fresh: None) -> None:
    kept = _limits._log_choose(50)
    with pytest.raises(ValueError, match="read-only"):
        kept[0] = 0


def test_a_level_between_a_table_and_its_mirror_is_read_as_0_7_5_read_it() -> None:
    """A fall is worked out as the rise of the event's absence, which is right only while the region that
    rejects falls is the mirror of the one that rejects rises. In exact arithmetic it is. A table and its
    mirror are added up in a different order, though, so their p can differ in the last digit, and at a
    level between the two one is rejected and the other is not. Such levels are looked for here, since the
    last digit is the machine's: 30 against 60, the larger p of the two, between 0.01 and 0.02."""
    n_a, n_b, accepted = 30, 60, 0.365
    table = _limits._fisher_table(n_a, n_b)
    mirror = table[::-1, ::-1]
    levels = {
        float(mirror[a, b])
        for a, b in np.argwhere((table < mirror) & (mirror > 0.01) & (mirror < 0.02))
        if b * n_a > a * n_b
    }
    if not levels:
        pytest.skip("no table of 30 against 60 has a p below its mirror's between 0.01 and 0.02 as this machine rounds them")
    for level in sorted(levels):
        # Every base rate, a rise and a fall from each, with scipy's own chances.
        then = before._worst(n_a, n_b, level, accepted, "fisher", True)[0]
        found = _limits.design(
            conditions=1, events=1, n_a=n_a, n_b=n_b, threshold=accepted, q=level, power=POWER, test="fisher"
        )
        assert abs(found.worst_power - then) < CLOSE, level
        assert found.passes_alone == (then >= POWER - 1e-12), level
