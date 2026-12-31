"""The ownership record of the cloud backend: what Prove started on one cloud account from this
machine, written before it starts it.

``$XDG_STATE_HOME/poisson-prove/cloud/<provider>-<account>.json`` (``~/.local/state`` when the
variable is unset), JSON, replaced whole by a rename on every change so a process killed at any
point leaves one that parses. Beside it go what the cluster software answered Prove
(``<provider>-<account>.log``) and, copied when the coordinator stops, the coordinator's own log
(``<provider>-<account>.head.log``).

The record names the sweep's process by its number, and a number goes to another program once its
process has ended. ``held_by`` is the one place that says whether the process with that number is
still the sweep.
"""

from __future__ import annotations

import calendar
import functools
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: ``ps`` gives a start in whole seconds, and the record's clock is read a moment apart from it.
_START_MARGIN_S = 2
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
#: The runs whose sweeps go on in this process, from their record to the end of their stop. The
#: record names a process, and a container gives its programs the same few numbers each time, so
#: this process's own number in a record says nothing by itself.
_GOING_ON: set[str] = set()
_STARTED = re.compile(r"\b([A-Z][a-z]{2}) +(\d+) +(\d+):(\d+):(\d+) +(\d{4})\b")


def state_home() -> Path:
    given = os.environ.get("XDG_STATE_HOME")
    base = Path(given) if given else Path.home() / ".local" / "state"
    return base / "poisson-prove" / "cloud"


class Record:
    def __init__(self, provider: str, account: str) -> None:
        folder = state_home()
        self.path = folder / f"{provider}-{account}.json"
        self.log_path = folder / f"{provider}-{account}.log"
        self.head_log_path = folder / f"{provider}-{account}.head.log"
        self._lock = threading.Lock()

    def read(self) -> dict[str, Any] | None:
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return loaded if isinstance(loaded, dict) else None

    def write(self, **fields: Any) -> None:
        """The first record of a sweep, which this process is in when it names this process."""
        if fields.get("pid") == os.getpid():
            _GOING_ON.add(str(fields.get("run_id")))
        with self._lock:
            self._write(dict(fields))

    def update(self, **fields: Any) -> None:
        with self._lock:
            current = self.read() or {}
            current.update(fields)
            self._write(current)

    def let_go(self, run_id: str) -> None:
        """Called when this process's sweep of ``run_id`` is over. A record whose stop was not
        confirmed stays as it is, for the next command to finish, but no longer names this process:
        a dashboard or a notebook lives on after its sweep, and would hold the account until it
        ended. The record of another sweep is left alone."""
        _GOING_ON.discard(run_id)
        with self._lock:
            current = self.read()
            if (
                current
                and current.get("state") != "stopped"
                and current.get("pid") == os.getpid()
                and current.get("run_id") == run_id
            ):
                self._write({**current, "pid": None})

    def _write(self, body: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(body, fh, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


# ---------- whose the record is ----------


def alive(pid: object) -> bool:
    """Whether a process has that number, whichever program it is."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass(frozen=True)
class _Process:
    """What ``ps`` says of a process: when it started, None where that cannot be read, and whether
    it has ended and only waits for its parent to collect it."""

    started: float | None = None
    ended: bool = False


def _process(pid: int) -> _Process:
    """The process with that number, asked for in one language and one time zone, so the answer
    reads the same whatever this machine is set to."""
    ps = shutil.which("ps")
    if ps is None:
        return _Process()
    try:
        done = subprocess.run(
            [ps, "-o", "stat=", "-o", "lstart=", "-p", str(pid)],
            capture_output=True,
            text=True,
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
            timeout=10,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return _Process()
    if done.returncode != 0:
        return _Process()
    ended = done.stdout.lstrip().startswith("Z")
    found = _STARTED.search(done.stdout)
    if found is None or found[1] not in _MONTHS:
        return _Process(ended=ended)
    day, hour, minute, second, year = (int(found[at]) for at in range(2, 7))
    month = _MONTHS.index(found[1]) + 1
    return _Process(float(calendar.timegm((year, month, day, hour, minute, second))), ended)


def held_by(found: Mapping[str, Any] | None) -> int | None:
    """The number of the process whose sweep holds the account by this record, or None when the
    sweep is over: the record says stopped, or names no process that is still the sweep. This
    process's own number is given back while the sweep goes on in it, in another thread.

    A process that started after the record was last alive is another program with the sweep's old
    number. The record was last alive at the latest of its times, not at ``last_alive`` alone,
    which is not renewed while the nodes start or stop and goes back with the clock. Where either
    cannot be read the process is taken for the sweep: a refusal costs a wait, and stopping a live
    sweep's nodes costs its run."""
    if not found or found.get("state") == "stopped":
        return None
    pid = found.get("pid")
    if not isinstance(pid, int) or not alive(pid):
        return None
    if pid == os.getpid():
        return pid if str(found.get("run_id")) in _GOING_ON else None
    process = _process(pid)
    if process.ended:
        return None
    times = [found.get(key) for key in ("started_at", "booted_at", "last_alive")]
    known = [float(at) for at in times if isinstance(at, (int, float))]
    if process.started is not None and known and process.started > max(known) + _START_MARGIN_S:
        return None
    return pid


@functools.lru_cache(maxsize=1)
def _own_start(pid: int) -> float:
    return _process(pid).started or 0.0


def alive_now() -> float:
    """What a sweep writes as ``last_alive``: the clock, or the time its own process started where
    that is later. A clock set back since then would date the record before its own process, and
    ``held_by`` would read a live sweep as another program."""
    return max(time.time(), _own_start(os.getpid()))
