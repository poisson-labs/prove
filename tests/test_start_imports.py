"""A command loads ``scipy.stats`` and ``pandas`` only when it uses them.

Importing the two takes most of a second, more on a small machine, and a caller that starts the
command many times pays it on every start. Prove's own modules import them inside the functions
that use them, so:

- ``import poisson_prove.cli`` loads neither, and so does a command refused before it reads a run;
- ``runs --json`` loads neither: a listing works out no statistic and reads no rows into a frame.
  It reads the columns it counts through ``pyarrow.parquet.ParquetFile``, because
  ``pyarrow.parquet.read_table`` goes through pyarrow's dataset module, which imports pandas itself
  when pandas is installed;
- ``sweep --dry-run`` loads neither: a plan reads no rows, and the smallest change the design could
  flag is worked out without ``scipy.stats``. Two plans do load ``scipy.stats``: one with a power
  almost exactly on the target, and one that reads a count above 5,000 replicates a side. A design
  that passes Fisher's test is read at one larger count at least, so one of 5,000 a side loads it.

Every case runs in an interpreter of its own, because the test process has both modules loaded
already. The probe runs the command through the installed entry point's function and then writes the
names in ``sys.modules`` to a file, so the command's stdout and stderr stay as a caller sees them.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

#: The modules a command loads only when it uses them.
HEAVY = ("scipy.stats", "pandas")

PATCHED = "poisson_prove.examples.mock_agent:rollout_patched"

PROBE = """\
import json, sys
out = sys.argv[1]
words = sys.argv[2:]
code = None
try:
    if words:
        from poisson_prove._start import main
        code = main(words)
    else:
        import poisson_prove.cli
        code = 0
finally:
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"code": code, "modules": sorted(sys.modules)}, f)
"""


class Ran:
    def __init__(self, code: int | None, modules: list[str], stdout: str, stderr: str) -> None:
        self.code = code
        self.modules = set(modules)
        self.stdout = stdout
        self.stderr = stderr

    @property
    def heavy(self) -> list[str]:
        return [name for name in HEAVY if name in self.modules]


def run(folder: Path, *words: str) -> Ran:
    """Run ``poisson-prove WORDS`` in ``folder`` in a fresh interpreter, or with no words only
    import the command's module, and say what it loaded."""
    out = folder / f"modules-{len(list(folder.glob('modules-*')))}.json"
    r = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(out), *words],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=folder,
    )
    assert out.exists(), r.stderr
    seen = json.loads(out.read_text(encoding="utf-8"))
    return Ran(seen["code"], seen["modules"], r.stdout, r.stderr)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A folder holding the keyless quickstart's spec and, in ``./prove-runs``, its two runs: the
    mock agent, then the patched one paired with it."""
    folder = tmp_path_factory.mktemp("world")
    for words in (
        ("init", "--example"),
        ("sweep", "--yes"),
        ("sweep", "--yes", "--target", PATCHED, "--pair-with", "latest"),
    ):
        ran = run(folder, *words)
        assert ran.code == 0, (words, ran.stderr)
    yield folder


def test_importing_the_command_module_loads_neither(tmp_path: Path) -> None:
    ran = run(tmp_path)
    assert ran.code == 0, ran.stderr
    assert "poisson_prove.cli" in ran.modules
    assert ran.heavy == []


def test_listing_the_runs_loads_neither(world: Path) -> None:
    ran = run(world, "runs", "--json")
    assert ran.code == 0, ran.stderr
    assert [row["rows"] for row in json.loads(ran.stdout)["runs"]] == [1746, 1746]
    assert ran.heavy == []
    assert "pyarrow.dataset" not in ran.modules


def test_a_refused_listing_loads_neither(tmp_path: Path) -> None:
    ran = run(tmp_path, "--store", str(tmp_path / "none"), "runs", "--json")
    assert ran.code == 1, ran.stderr
    assert ran.stdout == "" and ran.stderr.startswith("error: no store at ")
    assert ran.heavy == []


@pytest.mark.parametrize("json_flag", [[], ["--json"]], ids=["text", "json"])
def test_a_dry_run_loads_no_pandas(world: Path, json_flag: list[str]) -> None:
    ran = run(world, "sweep", "--dry-run", *json_flag)
    assert ran.code == 0, ran.stderr
    if json_flag:
        assert json.loads(ran.stdout)["schema"].startswith("poisson-prove.")
    else:
        assert "1,746 rollouts" in ran.stdout
    assert "pandas" not in ran.modules


def test_the_probe_sees_a_command_that_uses_them(world: Path) -> None:
    """The check on the cases above: a comparison works out its statistics with scipy over frames,
    and the probe says so."""
    ran = run(world, "diff", "--json")
    assert ran.code == 0, ran.stderr
    assert json.loads(ran.stdout)["schema"].startswith("poisson-prove.")
    assert ran.heavy == list(HEAVY)
