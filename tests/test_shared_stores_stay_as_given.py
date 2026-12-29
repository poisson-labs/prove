"""A test that changes a store built once for the run fails itself, and not a test that reads it later.

``reading_world`` and the stores beside it are built once and read by the tests of many files. ``report``
saves the comparison it shows into the store it reads, so a test that ran it on a shared store left one there,
and a test of another file, which reads the store's one comparison, failed whenever it came second. Here a
child pytest loads this suite's ``conftest.py`` and runs probes over a small shared store of their own.
"""

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

PROBES = '''\
import pytest
from pf12_support import copy_store, shared_world


def _build(folder):
    (folder / "kept.txt").write_text("as built")
    return {}


@pytest.fixture(scope="session")
def reading_world(tmp_path_factory):
    return shared_world(tmp_path_factory, "reading", _build)[0]


def test_reads(reading_world):
    assert (reading_world / "kept.txt").read_text() == "as built"


def test_writes_in_a_copy(reading_world, tmp_path):
    (copy_store(reading_world, tmp_path / "own") / "added.txt").write_text("more")


def test_adds_a_file(reading_world):
    (reading_world / "added.txt").write_text("more")


def test_reads_after_it(reading_world):
    assert (reading_world / "added.txt").exists()


def test_rewrites_a_file(reading_world):
    (reading_world / "kept.txt").write_text("rewritten")


def test_removes_a_file(reading_world):
    (reading_world / "kept.txt").unlink()


def test_asks_for_no_store():
    pass
'''


@pytest.fixture(scope="module")
def outcomes(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """What each probe failed with, empty for one that passed."""
    folder = tmp_path_factory.mktemp("probes")
    (folder / "test_probes.py").write_text(PROBES, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "tests"), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "conftest", "-c", str(ROOT / "pyproject.toml"),
         "--rootdir", str(folder), "--basetemp", str(folder / "bt"), "--junitxml", str(folder / "junit.xml"), "test_probes.py"],
        cwd=folder, env=env, capture_output=True, text=True, timeout=600,
    )
    assert (folder / "junit.xml").exists(), done.stdout[-3000:] + done.stderr[-3000:]
    cases = ET.parse(folder / "junit.xml").getroot().iter("testcase")
    return {str(case.get("name")): " ".join(child.get("message") or "" for child in case) for case in cases}


@pytest.mark.parametrize("name, file", [("adds", "added.txt"), ("rewrites", "kept.txt"), ("removes", "kept.txt")])
def test_a_test_that_changes_a_shared_store_fails(outcomes: dict[str, str], name: str, file: str) -> None:
    said = outcomes[f"test_{name}_a_file"]
    assert "changed a store the whole run shares (1 of its files: " in said and f"reading/{file}" in said, outcomes


@pytest.mark.parametrize("name", ["reads", "writes_in_a_copy", "reads_after_it", "asks_for_no_store"])
def test_a_test_that_leaves_it_as_it_was_passes(outcomes: dict[str, str], name: str) -> None:
    assert outcomes[f"test_{name}"] == "", outcomes
