"""A sweep runs the agent of its own spec's folder, as it is on disk, in a process that has swept
before.

Python imports a module once and keeps it by its name. A sweep imports the rollout's module, and
whatever that imports, with the spec's folder first on the import path; a later sweep in the same
process (the terminal app, ``core.plan`` called twice, a script that sweeps two folders) would run
the first sweep's modules whatever its own folder holds, and compare a change with the code it was
meant to replace.

So before a sweep imports its target, two things are looked for:

- a module the spec's folder has itself, loaded from another place: two folders that each hold an
  ``agent.py``. It is forgotten, with everything inside it, and the import finds the folder's own;
- a module loaded from the spec's folder whose file has changed since Prove last saw it.

When either is found, every module loaded from that folder is forgotten too, and the import that
follows reads them all again: all of them, because a module that did not change may hold names it
took from one that did. When neither is, nothing is forgotten and the modules' state lives on
between sweeps. A module the folder does not have itself is never forgotten: a helper that two
folders' agents import from a third place keeps its state.

A module counts as loaded from the spec's folder when its source file is under that folder and
is not part of an installed environment (the running Python's own folders, ``site-packages`` or
``dist-packages``). An installed module, one of the standard library, ``__main__`` and Prove's own
are never forgotten, whatever the folder holds.

A folder with no ``__init__.py`` is a package too, and stays imported while what is in it is
forgotten. It holds each of its modules under its name, which ``from agent import tools`` reads
before it looks for a file, so a forgotten module is taken off the package that holds it.

"Since Prove last saw it" is exact for a module Prove has seen: its file's bytes are compared by
digest. A module first imported after the last sweep's check (a rollout that imports as it
runs) has no digest yet; it is taken as changed when its file was modified after that check,
which can forget once more than needed and never misses an edit.
"""

from __future__ import annotations

import functools
import hashlib
import importlib
import importlib.machinery
import os
import sys
import sysconfig
import threading
import time
from collections.abc import Sequence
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


@functools.lru_cache(maxsize=1)
def _library_roots() -> tuple[str, ...]:
    """The standard library's folders. Not the running Python's prefix, which can be ``/usr`` or a
    person's home and hold their own code."""
    return tuple(
        os.path.realpath(path)
        for path in (sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib"))
        if path
    )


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


def _is_inside(place: str, folder: str) -> bool:
    return place == folder or place.startswith(folder.rstrip(os.sep) + os.sep)


def _places(spec: importlib.machinery.ModuleSpec | None) -> tuple[list[str], bool]:
    """Where a module was found, symbolic links in its folder resolved: its one file, or, with
    True, the folders of a package that has no ``__init__.py``. Nothing for a module that came from
    no file: a built-in one, or one made by hand."""
    if spec is None:
        return [], False
    if spec.has_location and isinstance(spec.origin, str):
        directory, file = os.path.split(spec.origin)
        return [os.path.join(_real(directory), file)], False
    if spec.loader is None or isinstance(spec.loader, importlib.machinery.NamespaceLoader):
        return [_real(str(place)) for place in spec.submodule_search_locations or ()], True
    return [], False


def _is_installed(place: str) -> bool:
    return bool(_INSTALLED_PARTS.intersection(Path(place).parts)) or any(
        _is_inside(place, root) for root in _library_roots()
    )


def _holds_python(directory: str) -> bool:
    """Whether a folder with no ``__init__.py`` has a module in it, at any depth. One that has none
    is a folder of something else, such as data."""
    return any(file.endswith(".py") for _, _, files in os.walk(directory) for file in files)


def _from_elsewhere(root: Path) -> set[str]:
    """The imported modules that the folder ``root`` has itself and that were loaded from another
    place. The folder is first on the import path, so what Python would find now is asked of the
    path: a module found outside the folder is not the folder's, and is left out."""
    folder = str(root)
    try:
        here = {entry.split(".", 1)[0] for entry in os.listdir(folder)}
    except OSError:
        return set()
    waiting: list[tuple[str, Sequence[str] | None]] = [
        (name, None)
        for name in sorted(here & set(sys.modules))
        if name not in ("__main__", _OWN_PACKAGE)
    ]
    found: set[str] = set()
    while waiting:
        name, path = waiting.pop()
        loaded, loaded_is_folders = _places(getattr(sys.modules.get(name), "__spec__", None))
        if not loaded:
            continue
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        now, now_is_folders = _places(spec)
        if now_is_folders and loaded_is_folders:
            # One package spread over several places: each module in it is asked for by itself.
            inside = name + "."
            waiting += [
                (child, now)
                for child in list(sys.modules)
                if child.startswith(inside) and "." not in child[len(inside) :]
            ]
            continue
        own = [place for place in now if _is_inside(place, folder)]
        if now_is_folders:
            own = [place for place in own if _holds_python(place)]
        if own and loaded != now and not any(_is_installed(place) for place in loaded):
            found.add(name)
    return found


def _forget(names: set[str]) -> None:
    """Take the modules out of ``sys.modules``, and off a package that stays and holds one."""
    modules = {name: sys.modules.pop(name, None) for name in names}
    for name, module in modules.items():
        _seen.pop(name, None)
        package, _, last = name.rpartition(".")
        held = getattr(sys.modules.get(package), "__dict__", {})
        if module is not None and held.get(last) is module:
            del held[last]
    importlib.invalidate_caches()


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
    """Forget what a sweep of ``folder``, first on the import path, must import again; the names
    forgotten. Those are each module the folder has itself that was loaded from another place, and
    every module loaded from the folder when there is one such or when one of the folder's own has
    changed on disk since Prove last saw it."""
    root = Path(folder).resolve()
    with _lock:
        importlib.invalidate_caches()
        elsewhere = _from_elsewhere(root)
        modules = _modules_of(root)
        looked = _looked.get(str(root))
        if not elsewhere and not any(_edited(name, path, looked) for name, path in modules.items()):
            return ()
        inside = tuple(f"{name}." for name in elsewhere)
        gone = elsewhere.union(
            modules, (name for name in list(sys.modules) if name.startswith(inside))
        )
        _forget(gone)
        return tuple(sorted(gone))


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
