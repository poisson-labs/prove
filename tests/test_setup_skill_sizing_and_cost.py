"""The setup skill sizes the paired sweep as well as the first, says what an axis costs, and
says what the comparison leaves out.

Three things a person met after a coding agent set Prove up from the skill: the replicates were
sized as if the first sweep were the whole job, so the paired sweep needed more; an axis the
person asked for was written with nothing said of what it multiplies; and the hand-over did not
say the comparison skips an outcome declared neither a failure nor a success unless it is named.

These tests read the skill's text as it ships, and hold the lines the skill quotes from Prove
against what Prove prints.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from poisson_prove import cli

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "src" / "poisson_prove" / "skills" / "poisson-prove-setup" / "SKILL.md"

#: How the plan's line for the paired sweep starts, as the skill must quote it.
PAIRED_LINE = "and in a sweep paired with this one"


def body() -> str:
    return SKILL.read_text(encoding="utf-8")


def flat(text: str) -> str:
    return " ".join(text.split())


def step(number: int) -> str:
    """One numbered step of ``## Steps``, whole, on one line."""
    steps = body().split("\n## Steps\n", 1)[1].split("\n## ", 1)[0]
    found = re.search(rf"^{number}\. \*\*.*?(?=^\d+\. \*\*|\Z)", steps, re.S | re.M)
    assert found, steps
    return flat(found.group(0))


def hand_over() -> str:
    return body().split("\n## Hand over\n", 1)[1].split("\n## ", 1)[0]


def hand_over_item(opening: str) -> str:
    """One numbered item of the hand-over, by how it starts."""
    items = re.findall(r"^\d+\. .*?(?=^\d+\. |^Do not run these commands|\Z)", hand_over(), re.S | re.M)
    (item,) = [flat(i) for i in items if re.match(rf"\d+\. {opening}", i)]
    return item


def confirm_items() -> list[str]:
    tail = hand_over().split("What the person must confirm:", 1)[1]
    return [flat(line) for line in tail.splitlines() if line.startswith("- ")]


# ---------- the paired sweep is sized too ----------


def test_step_5_says_the_check_sizes_the_paired_sweep_as_well_as_the_first() -> None:
    text = step(5)
    assert "Run the check" in text, text
    assert PAIRED_LINE in text, text
    said = [s for s in re.split(r"(?<=[.:;]) ", text) if re.search(r"\bboth sweeps\b", s)]
    assert said and any(re.search(r"\breplicates\b", s) for s in said), text


def test_step_5_never_sets_the_replicates_below_what_the_check_gave() -> None:
    text = step(5)
    assert re.search(r"\bnever\b[^.]*\b(lower|fewer)\b[^.]*\bpaired\b", text, re.I), text


def test_the_confirm_list_says_the_replicates_were_sized_for_both_sweeps() -> None:
    (item,) = [i for i in confirm_items() if "replicates" in i and "cost" in i]
    assert re.search(r"\bsized for both sweeps\b", item), item


SPEC = """\
target = "poisson_prove.examples.mock_agent:rollout"
target_id = "sized"
t_unit = "steps"
replicates = 20

[axes.x]
type = "categorical"
values = ["a", "b"]

[declare]
outcomes = ["ok", "bad"]
failures = ["bad"]
successes = ["ok"]
"""


def dry_run(tmp_path: Path, *extra: str) -> tuple[int, str]:
    (tmp_path / "prove.toml").write_text(SPEC, encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--store", str(tmp_path / "runs"), "sweep", str(tmp_path / "prove.toml"), "--dry-run", *extra],
        stdout=out, stderr=err, stdin=io.StringIO(),
    )
    return code, out.getvalue() + err.getvalue()


def test_the_line_the_skill_quotes_is_the_one_the_check_prints(tmp_path: Path) -> None:
    code, printed = dry_run(tmp_path, "--max-mde", "1")
    assert code == 0, printed
    assert any(line.strip().startswith(PAIRED_LINE) for line in printed.splitlines()), printed


def test_the_number_the_check_gives_passes_for_the_paired_sweep_too(tmp_path: Path) -> None:
    """What step 5 tells the agent is true of the check: the replicates on its ``next:`` line
    are enough for the first sweep and for the one paired with it."""
    code, printed = dry_run(tmp_path)
    assert code == 1 and "underpowered design" in printed, printed
    (needed,) = re.findall(r"next: .*--dry-run --replicates (\d+)$", printed, re.M)
    code, printed = dry_run(tmp_path, "--replicates", needed)
    assert code == 0, printed
    assert any(line.strip().startswith(PAIRED_LINE) for line in printed.splitlines()), printed


# ---------- what an axis costs, and the smallest design ----------


def test_step_3_says_what_each_added_axis_multiplies() -> None:
    text = step(3)
    assert re.search(r"\bmultipl\w+ the rollouts\b", text), text
    assert re.search(r"\ban axis of two values doubles\b", text), text


def test_step_3_prefers_the_smallest_design_that_answers_the_question() -> None:
    text = step(3)
    assert re.search(r"\bthe smallest design that answers\b", text), text
    assert re.search(r"\bfewest\b", text), text
    assert not re.search(r"two or three ax[ei]s", text, re.I), text


def test_the_hand_over_gives_each_axis_with_the_factor_it_multiplies_the_rollouts_by() -> None:
    item = hand_over_item("Each axis")
    assert re.search(r"\bfactor\b", item) and re.search(r"\bmultipl\w+ the rollouts\b", item), item
    assert re.search(r"\bcells\b.*\breplicates\b.*\brollouts\b", item), item


# ---------- what the comparison leaves out ----------


def test_the_hand_over_says_the_comparison_leaves_out_an_outcome_declared_neither_unless_named() -> None:
    text = flat(hand_over())
    assert re.search(r"leaves out each outcome declared neither", text), text
    assert "poisson-prove diff --event NAME" in text, text
    assert re.search(r"\bunless\b[^.]*\bnamed\b", text), text
