"""An errored episode takes its pair from the paired test, and at the replicates a plan asks for no
pair is to spare: the word can turn from ``no significant change`` to ``too small to tell`` with
nothing counted either way. A few more replicates in both runs hold it. The recipe for a run that is
too small says so."""

from __future__ import annotations

from pathlib import Path

import pytest

from poisson_prove import compare
from test_check_gate import _pair, A, B


@pytest.mark.parametrize(
    ("replicates", "failing", "errored", "word"),
    [(194, 78, 0, "no significant change"), (194, 78, 1, "too small to tell"), (200, 80, 5, "no significant change")],
)
def test_one_errored_episode_can_turn_the_word_and_spare_replicates_hold_it(
    replicates: int, failing: int, errored: int, word: str, tmp_path: Path
) -> None:
    before = {f"c{i}": {"fail": failing, "ok": replicates - failing} for i in range(9)}
    after = {**before, "c0": {"fail": failing, "ok": replicates - failing - errored, None: errored}}
    result = compare.diff(_pair(tmp_path / "s", before, after), A, B, method="mcnemar_bh")
    assert result.verdict == word
    (lost,) = [cell for cell in result.to_json()["by_event"]["fail"]["cells"] if cell["config"] == {"case": "c0"}]
    assert lost["pairs"] == replicates - errored and lost["delta"] == pytest.approx(0, abs=0.01)
