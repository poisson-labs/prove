"""Lines of ``diff``, ``report``, the plan and the refusal that a person who is no statistician reads.

- **fragility** names the word the comparison would turn into, and the runs as before and after, as
  every other line does; it said only that the word "would change", and named the runs A and B.
- **intervals** says how the intervals are computed, so it is printed where intervals are: with
  ``--full``, and not over the plain table, which has none.
- **method**, in ``report``'s and ``check``'s lines, has the name ``diff`` gives it, not the two
  estimators' own names.
- **the accepted change**, for a person who typed no ``--max-mde``, is said to be the default's.
- the example in the page for a person's own agent is what the build prints.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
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


def _turned(result: MultiDiffResult) -> tuple[str, str]:
    said = re.match(r'[\d,]+ outcomes? would change the word from "([^"]+)" to "([^"]+)"', _facts._fragility_text(result))  # noqa: SLF001
    assert said is not None, _facts._fragility_text(result)  # noqa: SLF001
    return said.group(1), said.group(2)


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
        before, after = _turned(result)
        assert (before, after) == (result.comparison_verdict(), assert_the_flips_change_the_word(a, b, result, kinds={"fail": "failure"}))
        assert before in WORDS and after in WORDS
        seen.add(after)
    assert len(seen) >= 2, seen


def test_worse_that_would_turn_into_trade_says_so() -> None:
    """The case that misleads without the word: thirteen outcomes do not make the change for the worse go."""
    a = {"x": _failing(0, 40), "y": _failing(0, 20)}
    b = {"x": _failing(30, 40), "y": _failing(7, 20)}
    text = _facts._fragility_text(_compare(a, b, "mcnemar_bh"))  # noqa: SLF001
    assert text.startswith('13 outcomes would change the word from "worse" to "trade": '), text
    assert re.search(r"\d+ episodes of the before run in ", text) and re.search(r"\d+ episodes of the after run in ", text), text
    assert not re.search(r"\bruns? of [AB]\b", text), text


@pytest.mark.parametrize("verb", ["diff", "report", "check"])
def test_every_command_prints_the_same_fragility(verb: str, reading_world: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    more = {"diff": (), "check": ("--fail-on", "worse", "--event", "timeout", "--event", "violated"), "report": ("--x", "task_id", "--y", "tool_fail_rate", "--out", str(tmp_path / "out"))}[verb]
    result = cli(reading_world["kinds"], verb, *more)
    text = result.out if verb != "report" else (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert re.search(r'would change the word from "trade" to "(safer|worse)"', text), text[:1500]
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
    (diffs,) = _detail(cli(reading_world["kinds"], "diff", *named).out, "method")
    report = cli(reading_world["kinds"], "report", "--x", "task_id", "--y", "tool_fail_rate", "--out", str(tmp_path / "out"), *named)
    checked = cli(reading_world["kinds"], "check", "--fail-on", "worse", "--event", "timeout", "--event", "violated", *named)
    for text in (report.out, checked.out):
        (said,) = [line for line in text.splitlines() if line.startswith("method: ")]
        assert said.startswith(f"method: {diffs}"), (said, diffs)
        assert "flags by Benjamini-Hochberg, q 0.05 over 18 tests" in said
        assert ("cause-specific hazard" in said) == (method == "logrank_bh")
        for inner in ("aalen_johansen", "mcnemar_bh", "fisher_bh", "logrank_bh"):
            assert inner not in text, (inner, text[-900:])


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
