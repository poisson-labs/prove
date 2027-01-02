"""What ``tests/conftest.py`` gives every test: an empty ``HOME``, so no test reads the record of
compared runs another test wrote, and none of the variables that name a developer's own store."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import test_refused_dry_run as refused
from poisson_prove import core
from poisson_prove.core import _ops
from test_check_gate import _pair, A, B

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("turn", ["one test", "another"])
def test_two_tests_that_compare_runs_of_one_name_keep_two_records(turn: str, tmp_path: Path, home_of_its_own: Path) -> None:
    record = _ops._read_record()
    assert not record.exists(), f"{turn} starts with a record it did not write"
    assert record.is_relative_to(home_of_its_own)
    root = _pair(tmp_path / "s", {"c0": {"fail": 10, "ok": 90}}, {"c0": {"fail": 12, "ok": 88}})
    core.compare(core.open_store(root, verb="diff"), A, B)
    assert [json.loads(line)["run_id"] for line in record.read_text().splitlines()] == [A, B]


def test_a_developers_store_variables_reach_no_test(tmp_path: Path) -> None:
    """A suite started with them set, at a store that is not the tests': a screen of the terminal app
    and a comparison that counts its notes pass as they do without. The retired variable is noted
    only where the other is not set, so the second suite has it alone."""
    (tmp_path / "theirs").mkdir()
    screen = "test_verdict_both_directions.py::test_the_terminal_apps_condition_screen_shows_the_value_the_word_read"
    notes = "test_unpaired_warning.py::test_u16_a_cli_diff_with_the_unpaired_test_warns_once_as_a_note_on_stderr"
    suites = []
    for test, names in ((screen, ("POISSON_PROVE_STORE", "PROOFLOAD_STORE", "XDG_CACHE_HOME")), (notes, ("PROOFLOAD_STORE",))):
        suites.append(subprocess.Popen(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
             "--basetemp", str(tmp_path / f"inner-{len(suites)}"), f"tests/{test}"],
            cwd=ROOT, env={**os.environ, **{name: str(tmp_path / "theirs") for name in names}},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        ))
    for suite in suites:
        said, _ = suite.communicate(timeout=600)
        assert suite.returncode == 0 and "1 passed" in said, said[-4000:]
    assert list((tmp_path / "theirs").iterdir()) == []


def test_a_case_whose_extra_is_missing_is_skipped_with_its_reason_and_never_in_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    sites = [site for site in refused.SITES if site.needs]
    assert sorted(site.name for site in sites) == ["spec-retired-head-url", "spec-unknown-cloud-key", "spec-unknown-modal-key"]
    monkeypatch.setattr(refused.importlib.util, "find_spec", lambda name: None)
    monkeypatch.delenv("CI", raising=False)
    for site in sites:
        with pytest.raises(pytest.skip.Exception, match=f"needs {site.needs}"):
            refused.skip_without_its_extra(site)
    refused.skip_without_its_extra(refused.BY_NAME["spec-unknown-key"])  # needs none
    monkeypatch.setenv("CI", "true")
    for site in sites:
        try:
            refused.skip_without_its_extra(site)
        except pytest.skip.Exception:  # let out, it would skip this test and not fail it
            pytest.fail(f"{site.name} is skipped in CI")
