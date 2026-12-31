"""Lines of ``diff``, ``report``, the plan and the refusal that a person who is no statistician reads.

- **fragility** names the word the comparison would turn into, and the runs as before and after, as
  every other line does; it said only that the word "would change", and named the runs A and B. Where the
  comparison holds a change for the worse and the outcomes it names leave one, it also says how many would
  leave none: a small number beside ``trade`` is not a doubt about what got worse.
- **intervals** says how the intervals are computed, so it is printed where intervals are: with
  ``--full``, and not over the plain table, which has none.
- **method**, in ``report``'s and ``check``'s lines, has the name ``diff`` gives it, not the two
  estimators' own names.
- **the accepted change**, for a person who typed no ``--max-mde``, is said to be the default's, and so is
  the accepted limit of a refused grouping where no ``--max-group-mde`` was typed.
- **the one-run report's legend** names its ends as its cells print their rates, and **the legend of a
  comparison** its middle as its cells and its ends are printed; so does the axis of a one-axis chart.
- the example in the page for a person's own agent is what the build prints.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pf12_support import copy_store
from reading_support import _child_env, cli, reading_world  # noqa: F401

from poisson_prove import _facts
from poisson_prove.diff import MultiDiffResult

ROOT = Path(__file__).resolve().parents[1]
WORDS = ("no significant change", "too small to tell", "trade", "worse", "safer", "mixed", "higher", "lower")


def _detail(text: str, label: str) -> list[str]:
    return [line.removeprefix(f"  {label}  ") for line in text.splitlines() if line.startswith(f"  {label}  ")]


# ---------- fragility ----------


def _compare(a: dict[str, list[str]], b: dict[str, list[str]], method: str) -> MultiDiffResult:
    from test_limits_and_fragility import FAILURE, compare

    return compare(a, b, method, kinds=FAILURE)


def _failing(k: int, n: int) -> list[str]:
    return ["fail"] * k + ["ok"] * (n - k)


def _turned(result: MultiDiffResult) -> str:
    said = re.match(r'[\d,]+ outcomes? would change the word to "([^"]+)"', _facts._fragility_text(result))  # noqa: SLF001
    assert said is not None, _facts._fragility_text(result)  # noqa: SLF001
    return said.group(1)


@pytest.mark.parametrize("method", ["fisher_bh", "mcnemar_bh"])
def test_the_fragility_names_the_word_the_flips_turn_it_into(method: str) -> None:
    """Made in the data, the flips the line counts give a comparison with the word the line names."""
    from test_limits_and_fragility import assert_the_flips_change_the_word

    rng = np.random.default_rng(5)
    seen: set[str] = set()
    for _ in range(30):
        a, b = {}, {}
        for i in range(int(rng.integers(1, 4))):
            n, (p, r) = int(rng.integers(8, 14)), ((0.0, 1.0), (1.0, 0.0), (0.1, 0.9), (0.4, 0.4))[int(rng.integers(4))]
            a[f"c{i}"], b[f"c{i}"] = _failing(round(n * p), n), _failing(round(n * r), n)
        result = _compare(a, b, method)
        if result.fragility is None:
            continue
        after = _turned(result)
        assert after == assert_the_flips_change_the_word(a, b, result, kinds={"fail": "failure"})
        assert after in WORDS and after != result.comparison_verdict()
        seen.add(after)
    assert len(seen) >= 2, seen


def test_worse_that_would_turn_into_trade_says_so() -> None:
    """The case that misleads without the word: thirteen outcomes do not make the change for the worse go."""
    a = {"x": _failing(0, 40), "y": _failing(0, 20)}
    b = {"x": _failing(30, 40), "y": _failing(7, 20)}
    text = _facts._fragility_text(_compare(a, b, "mcnemar_bh"))  # noqa: SLF001
    assert text.startswith('13 outcomes would change the word to "trade", 17 would leave no change for the worse: '), text
    assert re.search(r"\d+ episodes of the before run in ", text) and re.search(r"\d+ episodes of the after run in ", text), text
    assert not re.search(r"\bruns? of [AB]\b", text), text


CLEARED = re.compile(r', (as many|[\d,]+) would leave no change for the worse')


@pytest.mark.parametrize("method", ["fisher_bh", "mcnemar_bh"])
def test_the_line_says_how_many_outcomes_would_leave_no_change_for_the_worse(method: str) -> None:
    """Said exactly where the comparison holds a change for the worse and the word the first number turns it into
    still does; made in the data, that many flips leave none; and as many as the first number is said in words."""
    from test_limits_and_fragility import flipped

    rng = np.random.default_rng(11)
    seen: set[tuple[str, str]] = set()
    for _ in range(60):
        a, b = {}, {}
        for i in range(int(rng.integers(2, 4))):
            n, (p, r) = int(rng.integers(8, 17)), ((0.0, 1.0), (0.0, 0.5), (1.0, 0.0), (1.0, 0.5), (0.5, 0.5))[int(rng.integers(5))]
            a[f"c{i}"], b[f"c{i}"] = _failing(round(n * p), n), _failing(round(n * r), n)
        result = _compare(a, b, method)
        if result.fragility is None:
            continue
        text, flips = _facts._fragility_text(result), result._fragility.clearing  # noqa: SLF001
        said, now, then = CLEARED.findall(text), result.comparison_verdict(), _turned(result)
        if not {now, then} <= {"worse", "trade"}:
            assert said == [] and flips is None and "for the worse" not in text, text
            seen.add(("", "not said"))
            continue
        assert flips and len(flips) >= result.fragility, text
        assert said == ["as many" if len(flips) == result.fragility else str(len(flips))], text
        assert _compare(flipped(a, flips, "a"), flipped(b, flips, "b"), method).comparison_verdict() not in ("worse", "trade")
        seen.add((now, "as many" if said == ["as many"] else "more"))
    assert {("", "not said"), ("worse", "more"), ("trade", "more")} < seen and "as many" in {how for _, how in seen}, seen


def test_a_search_that_is_not_exhaustive_says_when_it_found_no_set_that_clears_the_worse() -> None:
    """Under log-rank a row's flips are followed 400 deep. Of 1,500 episodes none failed before and 1,200 after,
    which no 400 clear, while three in a second condition, which got safer, turn trade to worse."""
    a = {"x": _failing(0, 1500), "y": _failing(40, 200)}
    b = {"x": _failing(1200, 1500), "y": _failing(22, 200)}
    text = _facts._fragility_text(_compare(a, b, "logrank_bh"))  # noqa: SLF001
    end = " (the search is not exhaustive: it may be fewer, and it found no set that would leave no change for the worse): "
    assert text.startswith(f'3 outcomes would change the word to "worse"{end}'), text[:400]


def test_no_change_for_the_worse_is_spoken_of_where_the_events_kinds_are_not_known() -> None:
    from test_limits_and_fragility import compare

    a = {"x": _failing(0, 40), "y": _failing(0, 20)}
    b = {"x": _failing(30, 40), "y": _failing(7, 20)}
    result = compare(a, b, "mcnemar_bh", kinds=None)
    text = _facts._fragility_text(result)  # noqa: SLF001
    assert result.comparison_verdict() == "higher" and text.startswith('13 outcomes would change the word to "mixed": '), text


@pytest.mark.parametrize("verb", ["diff", "report", "check"])
def test_every_command_prints_the_same_fragility(verb: str, reading_world: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    more = {"diff": (), "check": ("--fail-on", "worse", "--event", "timeout", "--event", "violated"), "report": ("--x", "task_id", "--y", "tool_fail_rate", "--out", str(tmp_path / "out"))}[verb]
    store = copy_store(reading_world["kinds"], tmp_path / "prove-runs")  # report saves the comparison it shows
    result = cli(store, verb, *more)
    text = result.out if verb != "report" else (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert re.search(r'would change the word to "(safer|worse)"', text), text[:1500]
    assert "runs of B" not in text and "runs of A" not in text


# ---------- intervals ----------


@pytest.mark.parametrize("name", ["kinds", "old", "both_ways"])
def test_the_intervals_line_is_printed_where_intervals_are(name: str, reading_world: dict[str, Path]) -> None:  # noqa: F811
    plain, full = cli(reading_world[name], "diff"), cli(reading_world[name], "diff", "--full")
    assert plain.code == full.code == 0, plain.err + full.err
    assert _detail(plain.out, "intervals") == []
    assert len(_detail(full.out, "intervals")) == 1
    assert "interval" not in plain.out.split("\n\n", 1)[0], plain.out[:900]


# ---------- the method ----------


@pytest.mark.parametrize("method", [None, "fisher_bh", "logrank_bh"])
def test_reports_lines_name_the_method_as_diff_does(method: str | None, reading_world: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    named = () if method is None else ("--method", method)
    store = copy_store(reading_world["kinds"], tmp_path / "prove-runs")
    (diffs,) = _detail(cli(store, "diff", *named).out, "method")
    report = cli(store, "report", "--x", "task_id", "--y", "tool_fail_rate", "--out", str(tmp_path / "out"), *named)
    checked = cli(store, "check", "--fail-on", "worse", "--event", "timeout", "--event", "violated", *named)
    for text in (report.out, checked.out):
        (said,) = [line for line in text.splitlines() if line.startswith("method: ")]
        assert said.startswith(f"method: {diffs}"), (said, diffs)
        assert "flags by Benjamini-Hochberg, q 0.05 over 18 tests" in said
        assert ("cause-specific hazard" in said) == (method == "logrank_bh")
        for inner in ("aalen_johansen", "mcnemar_bh", "fisher_bh", "logrank_bh"):
            assert inner not in text, (inner, text[-900:])


@pytest.mark.parametrize(("method", "named"), [
    (None, "paired test on shared seeds (McNemar)"),
    ("fisher_bh", "two separate samples (Fisher)"),
    ("logrank_bh", "time to the event (log-rank); it tests the cause-specific hazard"),
])
def test_the_full_comparison_and_the_saved_files_name_the_method_in_words_too(method: str | None, named: str, reading_world: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    """The line under the counts held the functions' own names, ``(aalen_johansen + mcnemar_bh, ...)``."""
    given = () if method is None else ("--method", method)
    store = copy_store(reading_world["kinds"], tmp_path / "prove-runs")
    full = cli(store, "diff", "--full", *given)
    assert cli(store, "report", "--x", "task_id", "--y", "tool_fail_rate", "--out", str(tmp_path / "out"), *given).code == 0
    line = f"({named}; flags by Benjamini-Hochberg, q 0.05 over 18 tests)"
    assert line in full.out.splitlines(), full.out[:900]
    for text in (full.out, *((tmp_path / "out" / name).read_text(encoding="utf-8") for name in ("report.md", "receipt.html", "heatmap.svg"))):
        assert "aalen_johansen" not in text
    assert line in (tmp_path / "out" / "report.md").read_text(encoding="utf-8").splitlines()
    assert line in (tmp_path / "out" / "receipt.html").read_text(encoding="utf-8")
    # The document a program reads keeps its own line.
    document = json.loads(cli(store, "diff", "--json", *given).out)
    assert document["headline"].splitlines()[1].startswith(f"(aalen_johansen + {method or 'mcnemar_bh'}")


# ---------- the accepted change ----------

SPEC = """\
target = "poisson_prove.examples.mock_agent:rollout"
target_id = "mock-agent"
t_unit = "tool_calls"
replicates = {replicates}

[axes.task_id]
type = "categorical"
values = ["search", "refund", "checkout"]

[declare]
failures = ["violated", "timeout"]
"""


def _dry(folder: Path, replicates: int, *more: str) -> subprocess.CompletedProcess[str]:
    folder.mkdir(exist_ok=True)
    (folder / "prove.toml").write_text(SPEC.format(replicates=replicates), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "poisson_prove", "--plain", "sweep", "--dry-run", *more], cwd=folder, env=_child_env(folder), stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", timeout=300,
    )


@pytest.mark.parametrize(("typed", "said"), [((), "the most accepted by default is 0.200"), (("--max-mde", "0.2"), "you accept 0.200"), (("--max-mde", "0.25"), "you accept 0.250")])
def test_a_refusal_says_whose_number_it_is(typed: Sequence[str], said: str, tmp_path: Path) -> None:
    done = _dry(tmp_path / "a", 20, *typed)
    assert done.returncode == 1
    assert f", and {said}\n" in done.stderr, done.stderr


@pytest.mark.parametrize(("typed", "said"), [((), "the most accepted by default is 0.200"), (("--max-mde", "0.2"), "you accept up to 0.200"), (("--max-mde", "0.5"), "you accept up to 0.500")])
def test_a_plan_says_whose_number_it_is(typed: Sequence[str], said: str, tmp_path: Path) -> None:
    done = _dry(tmp_path / "a", 400, *typed)
    assert done.returncode == 0, done.stderr
    assert f"4 times in 5; {said})" in done.stdout, done.stdout


@pytest.mark.parametrize(("typed", "said"), [((), "the most accepted by default is"), (("--max-group-mde", "0.2"), "you accepted")])
def test_a_refused_grouping_says_whose_limit_it_is(typed: Sequence[str], said: str, tmp_path: Path) -> None:
    """Four conditions of 20 episodes a side: no group of one could show a change of 0.200, so the axis is refused.
    The text and the document's ``detail`` say the same, and the numbers are the same either way."""
    (tmp_path / "agent.py").write_text(
        "from poisson_prove import Episode\n\n\ndef one(cfg, seed):\n"
        "    return Episode(outcome='bad' if seed % 2 else 'ok', t=1.0, horizon=1.0)\n", encoding="utf-8")
    (tmp_path / "prove.toml").write_text(
        'target = "agent:one"\ntarget_id = "agent"\nt_unit = "steps"\nreplicates = 20\n\n[axes.cell]\ntype = "categorical"\n'
        'values = ["a", "b", "c", "d"]\n\n[declare]\nfailures = ["bad"]\n', encoding="utf-8")
    for more in ((), ("--pair-with", "latest")):
        assert cli(None, "sweep", "--yes", "--max-mde", "1", *more, cwd=tmp_path).code == 0
    text = cli(None, "diff", "--full", *typed, cwd=tmp_path).out
    (line,) = [row for row in text.splitlines() if row.startswith("  refused cell (axis): underpowered; ")]
    assert f"), and {said} 0.200 (--max-group-mde 0.200). " in line, line
    refused = json.loads(cli(None, "diff", "--json", *typed, cwd=tmp_path).out)["tree"]["grouping"]["refused"][0]
    assert f"), and {said} 20.0 points (--max-group-mde 0.2000). " in refused["detail"], refused


# ---------- the one-run report's legend ----------


def test_the_one_run_reports_legend_names_its_ends_as_its_cells_print_their_rates(reading_world: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    out = tmp_path / "out"
    done = cli(reading_world["kinds"], "report", "latest", "--x", "tool_fail_rate", "--y", "task_id", "--event", "violated", "--out", str(out))
    assert done.code == 0, done.err
    written = re.findall(r">([^<>]+)</text>", (out / "heatmap.svg").read_text(encoding="utf-8"))
    rates = [text for text in written if re.fullmatch(r"[\d.]+", text) and "." in text and len(text.split(".")[1]) == 3]
    assert len(rates) == 9 + 2 and rates[-2:] == ["0.000", "1.000"], written
    assert "100.0" not in written and "0.0" not in written, written


def _drawn_changes(folder: Path, axes: dict[str, str]) -> tuple[list[str], list[str]]:
    """Every text of a comparison's drawing, and those that are a change: the first condition fell, the last rose."""
    (folder / "legend_agent.py").write_text(
        "from poisson_prove import Episode\n\n\ndef _ended(bad):\n"
        "    return Episode(outcome='bad' if bad else 'ok', t=1.0, horizon=1.0)\n\n\n"
        "def before(cfg, seed):\n    return _ended(cfg['cell'] == 'a' and cfg.get('kind', 'x') == 'x')\n\n\n"
        "def after(cfg, seed):\n    return _ended(cfg['cell'] == 'b' and cfg.get('kind', 'y') == 'y')\n", encoding="utf-8")
    tables = "".join(f'\n[axes.{name}]\ntype = "categorical"\nvalues = {values}\n' for name, values in axes.items())
    (folder / "prove.toml").write_text(f'target_id = "agent"\nt_unit = "steps"\nreplicates = 20\n{tables}', encoding="utf-8")
    for more in (("--target", "legend_agent:before"), ("--target", "legend_agent:after", "--pair-with", "latest")):
        assert cli(None, "sweep", "--yes", "--max-mde", "1", *more, cwd=folder).code == 0
    named = [word for option, name in zip(("--x", "--y"), axes) for word in (option, name)]
    done = cli(None, "report", *named, "--event", "bad", "--out", "out", cwd=folder)
    assert done.code == 0, done.err
    written = re.findall(r">([^<>]+)</text>", (folder / "out" / "heatmap.svg").read_text(encoding="utf-8"))
    return written, [text for text in written if re.fullmatch(r"[+-]?\d\.\d+", text)]


def test_a_comparisons_legend_names_its_middle_as_its_cells_and_its_ends_are_printed(tmp_path: Path) -> None:
    """One condition rose, one fell and two did not move, so the legend has both ends and the middle."""
    written, changes = _drawn_changes(tmp_path, {"cell": '["a", "b"]', "kind": '["x", "y"]'})
    assert sorted(changes[:-3]) == sorted(["-1.000", "0.000", "0.000", "1.000"]), written
    assert changes[-3:] == ["-1.000", "0.000", "+1.000"], written


def test_a_one_axis_charts_axis_names_its_middle_as_its_ends_are_printed(tmp_path: Path) -> None:
    """Its ends are as far as the longest bracket goes, the same each way."""
    written, changes = _drawn_changes(tmp_path, {"cell": '["a", "b"]'})
    low, middle, high = changes
    assert middle == "0.000" and re.fullmatch(r"\+\d\.\d{3}", high) and low == high.replace("+", "-"), written


# ---------- the page's example ----------


def _page_blocks(text: str, mark: str) -> list[str]:
    return re.findall(rf"<!-- docs-check: {mark} -->\n```\w*\n(.*?)```", text, flags=re.DOTALL)


def _events_said(line: str) -> list[str]:
    return re.findall(r"([a-z_]+): \S+ (?:safer|worse|higher|lower)", line)


def test_the_example_with_a_persons_own_agent_is_what_the_build_prints(tmp_path: Path) -> None:
    """The page's own files, swept and compared as it says: ``diff``'s first line names the outcomes the
    page shows it naming, the one the spec declares a success with the two failures."""
    page = (ROOT / "docs" / "your-own-agent.md").read_text(encoding="utf-8")
    files: dict[str, list[str]] = {}
    for name in ("prompts.py", "support_bot.py", "my_rollout.py", "support.toml"):
        files[name] = _page_blocks(page, f"file {re.escape(name)}")
    (shown,) = [
        block.split("$ poisson-prove diff\n", 1)[1].splitlines()[0]
        for block in _page_blocks(page, "run")
        if "$ poisson-prove diff\n" in block and "support.toml" in block
    ]
    declared: dict[str, Any] = tomllib.loads(files["support.toml"][0])["declare"]
    counted = [o for o in declared["outcomes"] if o in (*declared["failures"], *declared["successes"])]
    assert _events_said(shown) == counted, shown

    def prove(*argv: str) -> str:
        done = subprocess.run(
            [sys.executable, "-m", "poisson_prove", *argv], cwd=tmp_path, env=_child_env(tmp_path), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", timeout=300,
        )
        assert done.returncode == 0, done.stderr[-800:]
        return done.stdout

    for name, texts in files.items():
        (tmp_path / name).write_text(texts[0], encoding="utf-8")
    prove("sweep", "support.toml", "--yes")
    (tmp_path / "prompts.py").write_text(files["prompts.py"][1], encoding="utf-8")
    prove("sweep", "support.toml", "--yes", "--pair-with", "latest")
    first = prove("diff").splitlines()[0]
    assert first.split("  ", 1)[0] == shown.split("  ", 1)[0] and _events_said(first) == _events_said(shown), (first, shown)
