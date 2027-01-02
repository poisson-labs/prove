"""``compare.diff`` and ``compare.check`` read their level from ``stats.DEFAULT_Q`` at the call."""

from __future__ import annotations

from pathlib import Path

import pytest

from poisson_prove import compare, stats
from test_check_gate import _pair, A, B

CELLS = {"c0": {"fail": 10, "ok": 90}, "c1": {"fail": 40, "ok": 60}}


def test_the_default_level_is_the_one_stats_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _pair(tmp_path / "s", CELLS, {"c0": {"fail": 12, "ok": 88}, "c1": {"fail": 52, "ok": 48}})
    was = compare.diff(root, A, B).to_json()
    assert was["q"] == stats.DEFAULT_Q == 0.05
    assert was == compare.diff(root, A, B, q=0.05).to_json()
    gate = compare.check(root, A, B, events=["fail"]).to_json()
    assert gate == compare.check(root, A, B, events=["fail"], q=0.05).to_json()

    monkeypatch.setattr(stats, "DEFAULT_Q", 0.2)
    assert compare.diff(root, A, B).to_json() == compare.diff(root, A, B, q=0.2).to_json() != was
    looser = compare.check(root, A, B, events=["fail"]).to_json()
    assert looser == compare.check(root, A, B, events=["fail"], q=0.2).to_json() != gate
    assert compare.diff(root, A, B, q=0.05).to_json() == was  # a level given is the level used
