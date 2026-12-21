"""A dashboard rebuild keeps ``.poisson/ui/trace/``, the pages Trace writes beside Prove's (the code suite).

Prove builds the whole of ``.poisson/ui/`` beside the old one and renames it in, and every command
that writes a run or saves a comparison refreshes a dashboard the store already has. Trace writes
its own pages into ``ui/trace/``; they link to Prove's ``ui/index.html``. That one folder is not
Prove's: a rebuild leaves it as it was and never writes in it.

- ``ui``, ``sweep``, ``diff --save`` and ``check --save`` leave every file under ``ui/trace/`` as it
  was: the same paths, bytes, permissions and modification times. Prove's own pages are rebuilt whole.
- A store with no ``ui/trace/`` gets none.
- A saved comparison's pages are still carried over from the dashboard as it stands.
- A build that fails or is stopped part-way loses nothing of Trace's: the folder stands as it was,
  or the next build puts it back as it was, and no build leaves a staging folder behind.
- No page of Prove's has an address under ``trace/``.

``tests/test_pf12_ui.py`` holds the dashboard's own pages.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from pf12_support import LOOSE, MOCK, SMALL_SPEC, SRC, TESTS, cli, copy_store, listing, pages_of
from test_pf12_ui import expected_pages


@pytest.fixture(autouse=True)
def _empty_home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    for name in ("POISSON_PROVE_STORE", "PROOFLOAD_STORE", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)


def _ui(store: Path) -> Path:
    return store / ".poisson" / "ui"


#: What Trace's folder holds in these tests: its index, a nested page, a bundle file of its own
#: and a file that is not text.
TRACE_FILES: dict[str, bytes] = {
    "index.html": b'<!doctype html><title>trace</title><a href="../index.html">runs</a>\n',
    "runs/2026-01-05-a/steps/0003.html": b"<!doctype html><title>a step</title>\n",
    "style.css": b"body { color: #123456 }\n",
    "signals.bin": bytes(range(256)),
}


def _plant(store: Path) -> dict[str, tuple[bytes, int, int]]:
    """Write Trace's folder into the store's dashboard, dated in the past, and return its state."""
    folder = _ui(store) / "trace"
    for name, data in TRACE_FILES.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (1_700_000_000, 1_700_000_000))
    os.chmod(folder / "signals.bin", 0o600)
    return _state(store)


def _state(store: Path) -> dict[str, tuple[bytes, int, int]]:
    """Every file under ``ui/trace/``: its bytes, permissions and modification time."""
    folder = _ui(store) / "trace"
    return {
        p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def _proves_pages(store: Path) -> set[str]:
    """The pages in the dashboard outside Trace's folder."""
    found = {p.relative_to(_ui(store)).as_posix() for p in pages_of(_ui(store))}
    return {address for address in found if not address.startswith("trace/")}


def _leftovers(store: Path) -> list[str]:
    return sorted(p.name for p in (store / ".poisson").iterdir() if p.name.startswith(".ui-"))


VERBS = ("ui", "sweep", "diff --save", "check --save")


def _run_verb(verb: str, store: Path, stats_world: Any, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    spec = work / "spec.toml"
    spec.write_text(SMALL_SPEC, encoding="utf-8")
    pair = stats_world[1]["pairs"]["grid"]
    a, b, ev = pair["a"], pair["b"], pair["argv"]
    argv = {
        "ui": ["ui"],
        "sweep": ["sweep", spec, "--target", f"{MOCK}:rollout", "--yes", *LOOSE],
        "diff --save": ["diff", a, b, *ev, "--save"],
        "check --save": ["check", a, b, *ev, "--save"],
    }[verb]
    r = cli(store, *argv, cwd=work)
    assert r.code in (0, 4), r.err


def _fresh(stats_world: Any, tmp_path: Path) -> Path:
    """A copy of the hand-written pairs' store with no saved artifact and a dashboard just built,
    so a save in the test is a new one."""
    store = copy_store(Path(stats_world[1]["store"]), tmp_path / "prove-runs")
    shutil.rmtree(store / ".poisson" / "artifacts")
    shutil.rmtree(_ui(store))
    assert cli(store, "ui").code == 0
    return store


@pytest.mark.parametrize("verb", VERBS)
def test_a_rebuild_leaves_traces_pages_as_they_were(verb: str, stats_world: Any, tmp_path: Path) -> None:
    """Each command that builds or refreshes the dashboard leaves ``ui/trace/`` byte for byte as it
    was, with each file's permissions and modification time, and rebuilds Prove's own pages whole."""
    store = _fresh(stats_world, tmp_path)
    before = _plant(store)
    assert sorted(before) == sorted(TRACE_FILES)
    proves_before = {k: v for k, v in listing(_ui(store)).items() if not k.startswith("trace/")}
    _run_verb(verb, store, stats_world, tmp_path)
    assert (_ui(store) / "trace").is_dir(), f"{verb} removed ui/trace/"
    assert _state(store) == before, verb
    assert _proves_pages(store) == expected_pages(store)
    assert _leftovers(store) == []
    if verb in ("sweep", "diff --save"):  # the rebuild ran: a page of Prove's changed
        proves_now = {k: v for k, v in listing(_ui(store)).items() if not k.startswith("trace/")}
        assert proves_now != proves_before, verb


def test_a_second_rebuild_still_leaves_traces_pages_as_they_were(stats_world: Any, tmp_path: Path) -> None:
    """The folder survives rebuild after rebuild, not only the first."""
    store = _fresh(stats_world, tmp_path)
    before = _plant(store)
    for verb in ("diff --save", "ui", "ui"):
        work = tmp_path / "work"
        if work.exists():
            shutil.rmtree(work)
        _run_verb(verb, store, stats_world, tmp_path)
        assert _state(store) == before, verb


@pytest.mark.parametrize("verb", VERBS)
def test_a_store_with_no_trace_folder_gets_none(verb: str, stats_world: Any, tmp_path: Path) -> None:
    store = _fresh(stats_world, tmp_path)
    _run_verb(verb, store, stats_world, tmp_path)
    assert not (_ui(store) / "trace").exists()
    assert _proves_pages(store) == expected_pages(store)


def test_no_page_of_proves_has_an_address_under_trace(old_world: Any, stats_world: Any, sweep_world: Any) -> None:
    for world in (old_world, stats_world, sweep_world):
        store = Path(world[1]["store"])
        assert not (_ui(store) / "trace").exists(), store
        assert not [a for a in expected_pages(store) if a == "trace" or a.startswith("trace/")]


def test_a_saved_comparisons_pages_are_still_carried_over(stats_world: Any, tmp_path: Path) -> None:
    """The pages of a saved comparison the dashboard already holds are copied across a rebuild, not
    built again, with Trace's folder there and without it: their bytes and modification times stand."""
    store = _fresh(stats_world, tmp_path)
    _run_verb("diff --save", store, stats_world, tmp_path)
    comparisons = _ui(store) / "comparisons"
    files = sorted(p for p in comparisons.rglob("*") if p.is_file())
    assert files and any(p.parent == comparisons for p in files) and any(p.parent != comparisons for p in files)
    for path in files:
        os.utime(path, (1_700_000_000, 1_700_000_000))
    kept = {p.relative_to(comparisons).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in files}
    for with_trace in (False, True):
        if with_trace:
            _plant(store)
        assert cli(store, "ui").code == 0
        now = {p.relative_to(comparisons).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
               for p in sorted(comparisons.rglob("*")) if p.is_file()}
        assert now == kept, f"with ui/trace/: {with_trace}"


# ---------- a build that fails or is stopped part-way ----------

#: Where the build is stopped: at the rename that puts the new dashboard in place, or at the
#: rename that puts Trace's folder into it.
STEPS = ("the new dashboard", "trace's folder")
HOWS = ("ctrl-c", "killed", "refused")


def _stopped_build(store: Path, step: str, how: str) -> subprocess.CompletedProcess[str]:
    """``poisson-prove ui`` with one rename stopped: by Ctrl-C, by a kill, or by the system
    refusing it (``OSError``)."""
    script = f"""
import errno, os, sys
real_replace, real_rename = os.replace, os.rename
fired = []
def wanted(dst):
    d = os.fspath(dst)
    folder, name = os.path.basename(os.path.dirname(d)), os.path.basename(d)
    if {step!r} == 'the new dashboard':
        return folder == '.poisson' and name == 'ui'
    return folder == 'ui' and name == 'trace'
def guard(real):
    def move(src, dst, *a, **k):
        if not fired and wanted(dst):
            fired.append(dst)
            if {how!r} == 'killed':
                os._exit(70)
            if {how!r} == 'refused':
                raise OSError(errno.EACCES, 'Permission denied', os.fspath(dst))
            raise KeyboardInterrupt
        return real(src, dst, *a, **k)
    return move
os.replace, os.rename = guard(real_replace), guard(real_rename)
from poisson_prove import cli
code = cli.main(sys.argv[1:])
print('fired' if fired else 'not fired', file=sys.stderr)
sys.exit(code)
"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(SRC), str(TESTS)])}
    return subprocess.run([sys.executable, "-c", script, "--store", str(store), "ui"], capture_output=True, text=True, env=env, timeout=300)


@pytest.mark.parametrize("how", HOWS)
@pytest.mark.parametrize("step", STEPS)
def test_a_build_stopped_part_way_loses_nothing_of_traces(step: str, how: str, old_world: Any, tmp_path: Path) -> None:
    """Whatever stops a build, and wherever, Trace's pages are not lost: they stand as they were
    once the next build ends, and where the build itself could put things back (Ctrl-C or a refused
    rename of the new dashboard) they stand at once, beside the previous pages."""
    store = copy_store(Path(old_world[1]["store"]), tmp_path / "prove-runs")
    before = _plant(store)
    previous = listing(_ui(store))
    stopped = _stopped_build(store, step, how)
    tail = stopped.stderr[-600:]
    if how == "killed":
        assert stopped.returncode == 70, (stopped.returncode, tail)
    else:
        assert stopped.stderr.rstrip().endswith("fired") and "not fired" not in stopped.stderr, tail
    if step == "the new dashboard" and how != "killed":
        assert stopped.returncode == (130 if how == "ctrl-c" else 1), (stopped.returncode, tail)
        assert listing(_ui(store)) == previous
        assert _state(store) == before
        assert _leftovers(store) == []
    if step == "trace's folder" and how == "refused":
        # the dashboard itself was built; only putting Trace's folder back was refused
        assert stopped.returncode == 0, (stopped.returncode, tail)
    held = [p for p in (store / ".poisson").rglob("trace") if p.is_dir()]
    assert held, "Trace's folder is nowhere in the store after the stopped build"
    rebuilt = cli(store, "ui")
    assert rebuilt.code == 0, rebuilt.err
    assert _state(store) == before, (step, how)
    assert _proves_pages(store) == expected_pages(store)
    assert _leftovers(store) == []


def test_a_writing_command_after_a_killed_build_puts_traces_pages_back(stats_world: Any, tmp_path: Path) -> None:
    """The refresh a writing command does puts the folder back too, not only ``ui``."""
    store = _fresh(stats_world, tmp_path)
    before = _plant(store)
    stopped = _stopped_build(store, "trace's folder", "killed")
    assert stopped.returncode == 70, (stopped.returncode, stopped.stderr[-600:])
    _run_verb("diff --save", store, stats_world, tmp_path)
    assert _state(store) == before
    assert _proves_pages(store) == expected_pages(store)
    assert _leftovers(store) == []


def test_trace_pages_written_after_a_killed_build_are_not_replaced_by_the_old_ones(old_world: Any, tmp_path: Path) -> None:
    """After a kill, a folder Trace has written since is the one that stands: the next build does
    not put the older one over it."""
    store = copy_store(Path(old_world[1]["store"]), tmp_path / "prove-runs")
    _plant(store)
    stopped = _stopped_build(store, "trace's folder", "killed")
    assert stopped.returncode == 70, (stopped.returncode, stopped.stderr[-600:])
    assert not (_ui(store) / "trace").exists()
    newer = _ui(store) / "trace" / "index.html"
    newer.parent.mkdir()
    newer.write_bytes(b"<!doctype html><title>trace, written again</title>\n")
    now = _state(store)
    assert cli(store, "ui").code == 0
    assert _state(store) == now
    assert _leftovers(store) == []
