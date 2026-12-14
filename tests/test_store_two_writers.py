"""Two writers appending to one run at the same moment.

A part's name is taken once: a writer that finds the name it chose taken reads the run again
and takes the next, so no part is ever replaced and no row is lost. The duplicate check holds
across the two writers, each writer has a temporary file of its own, and a write that dies
leaves no part. Each case runs where the folder has hard links and where it has none.
"""

from __future__ import annotations

import errno
import hashlib
import os
import subprocess
import sys
import textwrap
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.store as store_module
from poisson_prove import Episode
from poisson_prove.store import DuplicateEpisode, EpisodeRecord, RunManifest, Store, StoreError

RUN = "r1"
CFG = {"friction": 0.5}


def _manifest() -> RunManifest:
    return RunManifest(
        run_id=RUN,
        target_id="policy@abc123",
        t_unit="steps",
        run_salt="salt",
        axis_types={"friction": "continuous"},
        backend="local",
        environment={},
    )


def _rec(rep: int) -> EpisodeRecord:
    episode = Episode(outcome="fell", t=3.0, horizon=10.0)
    return EpisodeRecord.from_episode(
        episode, run_id=RUN, config=CFG, seed=rep, replicate_index=rep, wall_time=0.1
    )


def _parts(root: Path) -> list[str]:
    return sorted(p.name for p in (root / RUN / "episodes").glob("part-*.parquet"))


def _reps(root: Path) -> list[int]:
    return sorted(int(i) for i in Store(root).read(RUN, meta=False)["replicate_index"])


@pytest.fixture(params=["hard links", "no hard links"])
def root(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """A store with one open run, on a folder with hard links and on one that refuses them."""
    if request.param == "no hard links":

        def refused(src: Any, dst: Any, **_: Any) -> None:
            raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP), str(src))

        monkeypatch.setattr(store_module.os, "link", refused, raising=False)
    Store(tmp_path).create_run(_manifest())
    return tmp_path


@pytest.fixture
def listed_together(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Two writers on two threads have each read the run's parts before either places a part:
    each thread's first reading of the run waits for the other's."""
    gate = threading.Barrier(2, timeout=20)
    waited = threading.local()
    real = Store._keys_on_disk

    def read_then_wait(self: Store, run_id: str) -> Any:
        found = real(self, run_id)
        if not getattr(waited, "done", False):
            waited.done = True
            gate.wait()
            # The set is the Store's own and the other writer has not placed anything yet.
        return found

    monkeypatch.setattr(Store, "_keys_on_disk", read_then_wait)
    yield


def _both(root: Path, first: Callable[[Store], Any], second: Callable[[Store], Any]) -> list[Any]:
    """Run the two writers, each on a thread and a ``Store`` of its own; what each returned, or
    the exception it raised."""
    out: list[Any] = [None, None]

    def work(i: int, fn: Callable[[Store], Any]) -> None:
        try:
            out[i] = fn(Store(root))
        except BaseException as exc:  # noqa: BLE001 - the test reads what was raised
            out[i] = exc

    threads = [
        threading.Thread(target=work, args=(i, fn)) for i, fn in enumerate((first, second))
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return out


def test_two_writers_that_read_the_run_together_each_keep_their_row(
    root: Path, listed_together: None
) -> None:
    out = _both(root, lambda st: st.append(RUN, [_rec(0)]), lambda st: st.append(RUN, [_rec(1)]))
    assert out == [1, 1]
    assert _parts(root) == ["part-00000.parquet", "part-00001.parquet"]
    assert Store(root).count(RUN) == 2
    assert _reps(root) == [0, 1]


def test_two_writers_with_one_key_and_one_of_them_is_refused(
    root: Path, listed_together: None
) -> None:
    out = _both(root, lambda st: st.append(RUN, [_rec(7)]), lambda st: st.append(RUN, [_rec(7)]))
    assert sorted(type(x).__name__ for x in out) == ["DuplicateEpisode", "int"]
    assert isinstance(next(x for x in out if not isinstance(x, int)), DuplicateEpisode)
    assert _parts(root) == ["part-00000.parquet"]
    assert Store(root).count(RUN) == 1


def test_a_part_placed_after_a_writer_read_the_run_is_not_replaced(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Writer B reads the run, writer A places a part, then B places its own: A's part is as A
    wrote it, byte for byte, and B's row is in the next part."""
    b = Store(root)
    real = Store._keys_on_disk
    placed: dict[str, str] = {}

    def read_then_other_writes(self: Store, run_id: str) -> Any:
        found = real(self, run_id)
        if self is b and not placed:
            keys, last = found
            snapshot = (set(keys), last)
            assert Store(root).append(RUN, [_rec(0)]) == 1
            part = root / RUN / "episodes" / "part-00000.parquet"
            placed["sha"] = hashlib.sha256(part.read_bytes()).hexdigest()
            return snapshot
        return found

    monkeypatch.setattr(Store, "_keys_on_disk", read_then_other_writes)
    assert b.append(RUN, [_rec(1)]) == 1
    part = root / RUN / "episodes" / "part-00000.parquet"
    assert hashlib.sha256(part.read_bytes()).hexdigest() == placed["sha"]
    assert _parts(root) == ["part-00000.parquet", "part-00001.parquet"]
    assert _reps(root) == [0, 1]
    # B's next append knows both parts' keys.
    with pytest.raises(DuplicateEpisode):
        b.append(RUN, [_rec(0)])


def test_a_key_placed_after_a_writer_read_the_run_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The duplicate check is made against the run as it is when the part is placed."""
    b = Store(root)
    real = Store._keys_on_disk
    done: list[bool] = []

    def read_then_other_writes(self: Store, run_id: str) -> Any:
        found = real(self, run_id)
        if self is b and not done:
            done.append(True)
            keys, last = found
            snapshot = (set(keys), last)
            assert Store(root).append(RUN, [_rec(5)]) == 1
            return snapshot
        return found

    monkeypatch.setattr(Store, "_keys_on_disk", read_then_other_writes)
    with pytest.raises(DuplicateEpisode):
        b.append(RUN, [_rec(5), _rec(6)])
    assert _parts(root) == ["part-00000.parquet"]
    assert _reps(root) == [5]
    assert [p.name for p in (root / RUN / "episodes").iterdir()] == ["part-00000.parquet"]


def test_each_writer_writes_a_temporary_file_of_its_own(
    root: Path, listed_together: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[str] = []
    real = store_module.pq.write_table

    def noted(table: Any, where: Any, *args: Any, **kwargs: Any) -> Any:
        written.append(os.fspath(where))
        return real(table, where, *args, **kwargs)

    monkeypatch.setattr(store_module.pq, "write_table", noted)
    out = _both(root, lambda st: st.append(RUN, [_rec(0)]), lambda st: st.append(RUN, [_rec(1)]))
    assert out == [1, 1]
    assert len(written) == 2 and len(set(written)) == 2
    for name in written:
        assert name.endswith(".tmp") and Path(name).parent == root / RUN / "episodes"
    # Nothing but the two parts is left.
    assert sorted(p.name for p in (root / RUN / "episodes").iterdir()) == _parts(root)


def test_a_write_that_dies_leaves_no_part_and_the_next_append_is_whole(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A writer stopped while it writes leaves at most a temporary file, which is not a part:
    the run reads as it did, and the next append takes the name the dead write never took."""
    st = Store(root)
    assert st.append(RUN, [_rec(0)]) == 1
    real = store_module.pq.write_table

    def half(table: Any, where: Any, *args: Any, **kwargs: Any) -> Any:
        Path(where).write_bytes(b"PAR1 half a part")
        raise KeyboardInterrupt

    monkeypatch.setattr(store_module.pq, "write_table", half)
    with pytest.raises(KeyboardInterrupt):
        st.append(RUN, [_rec(1)])
    monkeypatch.setattr(store_module.pq, "write_table", real)
    assert _parts(root) == ["part-00000.parquet"]
    assert Store(root).count(RUN) == 1
    assert st.append(RUN, [_rec(1)]) == 1
    assert _parts(root) == ["part-00000.parquet", "part-00001.parquet"]
    assert _reps(root) == [0, 1]


def test_a_writer_stopped_after_its_part_is_placed_leaves_a_whole_part(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part is in place whole or not at all: a writer stopped just after placing it leaves a
    part every reader reads, and what is left of its temporary file is not a part."""
    st = Store(root)
    real = store_module.os.unlink

    def stopped(path: Any, *args: Any, **kwargs: Any) -> None:
        if os.fspath(path).endswith(".tmp"):
            raise KeyboardInterrupt
        real(path, *args, **kwargs)

    monkeypatch.setattr(store_module.os, "unlink", stopped)
    try:
        st.append(RUN, [_rec(0)])
    except KeyboardInterrupt:
        pass
    monkeypatch.setattr(store_module.os, "unlink", real)
    assert _parts(root) == ["part-00000.parquet"]
    assert _reps(root) == [0]
    assert Store(root).append(RUN, [_rec(1)]) == 1
    assert _parts(root) == ["part-00000.parquet", "part-00001.parquet"]
    assert _reps(root) == [0, 1]


def test_a_folder_without_hard_links_refuses_while_another_writer_holds_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where a part's name cannot be taken by a hard link, one writer at a time places a part,
    under a lock file in the run's folder. A lock nobody releases is named in the refusal, and
    nothing is written."""

    def refused(src: Any, dst: Any, **_: Any) -> None:
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP), str(src))

    monkeypatch.setattr(store_module.os, "link", refused, raising=False)
    monkeypatch.setattr(store_module, "_LOCK_WAIT_S", 0.2, raising=False)
    st = Store(tmp_path)
    st.create_run(_manifest())
    lock = tmp_path / RUN / "episodes" / "append.lock"
    lock.write_text("held by a test\n", encoding="utf-8")
    with pytest.raises(StoreError) as refusal:
        st.append(RUN, [_rec(0)])
    assert str(lock) in str(refusal.value)
    assert _parts(tmp_path) == []
    assert sorted(p.name for p in lock.parent.iterdir()) == ["append.lock"]
    lock.unlink()
    assert st.append(RUN, [_rec(0)]) == 1
    assert sorted(p.name for p in lock.parent.iterdir()) == ["part-00000.parquet"]


WRITER = textwrap.dedent(
    """
    import sys, time
    from pathlib import Path
    from poisson_prove import Episode
    from poisson_prove.store import EpisodeRecord, Store

    root, run, writer, count, go = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
    st = Store(root)
    while not Path(go).exists():
        time.sleep(0.001)
    for i in range(count):
        rep = writer * 1000 + i
        ep = Episode(outcome="fell", t=3.0, horizon=10.0)
        rec = EpisodeRecord.from_episode(
            ep, run_id=run, config={"friction": 0.5}, seed=rep, replicate_index=rep, wall_time=0.1
        )
        assert st.append(run, [rec]) == 1
    """
)


def test_four_processes_appending_to_one_run_lose_no_row(tmp_path: Path) -> None:
    writers, each = 4, 25
    Store(tmp_path).create_run(_manifest())
    go = tmp_path / "go"
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", WRITER, str(tmp_path), RUN, str(w), str(each), str(go)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for w in range(writers)
    ]
    go.write_text("go", encoding="utf-8")
    results = [(p.wait(120), p.communicate()[1]) for p in procs]
    assert [code for code, _ in results] == [0] * writers, [err for _, err in results]
    assert Store(tmp_path).count(RUN) == writers * each
    assert _reps(tmp_path) == sorted(w * 1000 + i for w in range(writers) for i in range(each))
    assert len(_parts(tmp_path)) == writers * each
    assert sorted(p.name for p in (tmp_path / RUN / "episodes").iterdir()) == _parts(tmp_path)


def test_an_old_temporary_file_of_a_dead_writer_is_removed_and_a_live_one_is_kept(
    tmp_path: Path,
) -> None:
    """What a killed writer left is removed by a later append once it is over an hour old; a
    file of a process still running, or a recent one, is some writer's own and stays."""
    Store(tmp_path).create_run(_manifest())
    episodes = tmp_path / RUN / "episodes"
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait(60)
    old = 1_000_000_000
    dead_old = episodes / f"append-{gone.pid}-0a0b0c0d.parquet.tmp"
    dead_new = episodes / f"append-{gone.pid}-1a1b1c1d.parquet.tmp"
    live_old = episodes / f"append-{os.getpid()}-2a2b2c2d.parquet.tmp"
    other = episodes / "part-00099.parquet.tmp"
    for path in (dead_old, dead_new, live_old, other):
        path.write_bytes(b"PAR1 half a part")
    for path in (dead_old, live_old, other):
        os.utime(path, (old, old))
    assert Store(tmp_path).append(RUN, [_rec(0)]) == 1
    assert sorted(p.name for p in episodes.iterdir()) == sorted(
        [dead_new.name, live_old.name, other.name, "part-00000.parquet"]
    )
    assert _reps(tmp_path) == [0]
