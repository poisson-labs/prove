"""A sweep runs the agent's code as it is on disk, in a process that has swept before.

Python imports a module once and keeps it. A sweep imports the rollout's module, and whatever
that imports, with the spec's folder first on the import path; a later sweep in the same process
(the terminal app, ``core.plan`` called twice) would run the first sweep's modules whatever the
files hold by then, and compare a change with the code it was meant to replace.

So before a sweep imports its target, the modules loaded from the spec's folder are checked
against their files. When one has changed since Prove last saw it, every module loaded from that
folder is forgotten, and the import that follows reads them all again: all of them, because a
module that did not change may hold names it took from one that did. When none has changed,
nothing is forgotten and the modules' state lives on between sweeps.

A module counts as loaded from the spec's folder when its source file is under that folder and
is not part of an installed environment (the running Python's own folders, ``site-packages`` or
``dist-packages``). ``__main__`` and Prove's own modules are never forgotten.

"Since Prove last saw it" is exact for a module Prove has seen: its file's bytes are compared by
digest. A module first imported after the last sweep's check (a rollout that imports as it
runs) has no digest yet; it is taken as changed when its file was modified after that check,
which can forget once more than needed and never misses an edit.
"""

from __future__ import annotations

import functools
import hashlib
import importlib
import os
import sys
import sysconfig
import threading
import time
from pathlib import Path

__all__ = ["forget_edited", "remember"]

_OWN_PACKAGE = __name__.split(".", 1)[0]
_INSTALLED_PARTS = frozenset({"site-packages", "dist-packages"})

_lock = threading.Lock()
#: Each module Prove has seen, by name: its source file and the digest of that file's bytes.
_seen: dict[str, tuple[str, str]] = {}
#: When the modules of each folder were last looked at, in nanoseconds since the epoch.
_looked: dict[str, int] = {}


@functools.lru_cache(maxsize=1)
def _installed_roots() -> tuple[Path, ...]:
    roots = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    roots.update(p for p in sysconfig.get_paths().values() if p)
    found = []
    for root in roots:
        try:
            found.append(Path(root).resolve())
        except OSError:
            continue
    return tuple(found)


@functools.lru_cache(maxsize=4096)
def _real(directory: str) -> str:
    """A directory with its symbolic links resolved; kept, as a process imports from few."""
    return os.path.realpath(directory)


def _under(path: Path, root: Path) -> bool:
    return root == path or root in path.parents


def _modules_of(folder: Path) -> dict[str, Path]:
    """Every imported module whose source file is under ``folder`` and is the person's own."""
    installed = [root for root in _installed_roots() if _under(root, folder) and root != folder]
    inside = str(folder)
    found: dict[str, Path] = {}
    for name, module in list(sys.modules.items()):
        if name == "__main__" or name.split(".", 1)[0] == _OWN_PACKAGE:
            continue
        spec = getattr(module, "__spec__", None)
        origin = getattr(spec, "origin", None)
        if not isinstance(origin, str) or not origin.endswith(".py"):
            continue
        directory, file = os.path.split(origin)
        real = _real(directory)
        if real != inside and not real.startswith(inside + os.sep):
            continue
        path = Path(real, file)
        if _INSTALLED_PARTS.intersection(path.parts):
            continue
        if any(_under(path, root) for root in installed):
            continue
        found[name] = path
    return found


def _digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _edited(name: str, path: Path, looked: int | None) -> bool:
    seen = _seen.get(name)
    if seen is not None and seen[0] == str(path):
        return _digest(path) != seen[1]
    if looked is None:
        # The first sweep of this folder in this process: what is imported is taken as current.
        return False
    try:
        return path.stat().st_mtime_ns > looked
    except OSError:
        return True


def forget_edited(folder: str | os.PathLike[str]) -> tuple[str, ...]:
    """Forget every module loaded from ``folder`` when one of them has changed on disk since
    Prove last saw it; the names forgotten, none when nothing changed."""
    root = Path(folder).resolve()
    with _lock:
        modules = _modules_of(root)
        looked = _looked.get(str(root))
        if not any(_edited(name, path, looked) for name, path in modules.items()):
            return ()
        for name in modules:
            sys.modules.pop(name, None)
            _seen.pop(name, None)
        importlib.invalidate_caches()
        return tuple(sorted(modules))


def remember(folder: str | os.PathLike[str]) -> None:
    """Note the modules loaded from ``folder`` as they are on disk now, after an import."""
    root = Path(folder).resolve()
    with _lock:
        now = time.time_ns()
        for name, path in _modules_of(root).items():
            seen = _seen.get(name)
            if seen is not None and seen[0] == str(path):
                continue
            digest = _digest(path)
            if digest is not None:
                _seen[name] = (str(path), digest)
        _looked[str(root)] = now
