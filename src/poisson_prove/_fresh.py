"""A sweep runs the agent of its own spec's folder, as it is on disk, in a process that has swept
before.

Python imports a module once and keeps it by its name. A sweep imports the rollout's module, and
whatever that imports, with the spec's folder first on the import path; a later sweep in the same
process (the terminal app, ``core.plan`` called twice, a script that sweeps two folders) would run
the first sweep's modules whatever its own folder holds, and compare a change with the code it was
meant to replace.

So before a sweep imports its target, three things are looked for:

- a module the spec's folder has itself, loaded from another place: two folders that each hold an
  ``agent.py``. It is forgotten, with everything inside it, and the import finds the folder's own;
- a module loaded from the folder of an earlier sweep that Python would not find there now: a
  helper only that folder has. It is forgotten, so an agent that lacks it is refused as it is when
  its folder is swept alone;
- a module loaded from the spec's folder whose file has changed since Prove last saw it.

When the first or the last is found, every module loaded from the spec's folder is forgotten too,
and the import that follows reads them all again: all of them, because a module that did not
change may hold names it took from one that did. Otherwise they are kept and their state lives on
between sweeps. A module from any other place keeps its state: a helper that two folders' agents
import from a third place, and one from an earlier sweep's folder that is on the import path
still.

A sweep starts some time after it is planned, and another folder's sweep may have been planned in
between, so the first two are looked for once more as it starts. An edit is not: what runs is
what was planned.

A module counts as loaded from the spec's folder when its source file is under that folder and
is not part of an installed environment (the running Python's own folders, ``site-packages`` or
``dist-packages``). An installed module, one of the standard library, ``__main__`` and Prove's own
are never forgotten, whatever the folder holds.

A module imported from a zip archive has no file of its own: its source is a part of the archive, or
only a compiled copy is. It is watched by the archive, so an edit to any part of the archive counts
as an edit to every module loaded from it.

A folder with no ``__init__.py`` is a package too, and stays imported while what is in it is
forgotten. It holds each of its modules under its name, which ``from agent import tools`` reads
before it looks for a file, so a forgotten module is taken off the package that holds it.

What the import then reads is the source. Python keeps a compiled copy of a module, and takes it
for the source's own when the source has the size and the whole second it had when the copy was
made, which an edit can leave as they were. So from a process's first sweep on
(``run_from_source``), a module that is not installed is compiled from its source each time it is
loaded, and no copy of it is written for a later process to find. An installed one is loaded as
Python loads it, copy and all.

"Since Prove last saw it" is exact for a module loaded so: the digest is of the bytes that ran, and
the file's bytes are compared with it. A module the process had imported before its first sweep is
taken as current then, and its digest noted; an archive's is noted after the import too. One that
another program's loader brought in after the last sweep's check has no digest yet; it is taken as
changed when its file was modified after that check, which can forget once more than needed.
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
import zipimport
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

__all__ = ["forget_edited", "forget_others", "remember", "run_from_source"]

_OWN_PACKAGE = __name__.split(".", 1)[0]
_INSTALLED_PARTS = frozenset({"site-packages", "dist-packages"})

_lock = threading.Lock()
#: Each module Prove has seen, by name: the file it is watched by (``_watched``) and the digest of
#: that file's bytes.
_seen: dict[str, tuple[str, str]] = {}
#: When the modules of each folder were last looked at, in nanoseconds since the epoch: one entry
#: for each folder a sweep in this process imported its target from.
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


def _watched(spec: Any) -> tuple[str, str] | None:
    """The file whose bytes say whether a module has changed, and where in it the module is: its
    source file and nothing, or the zip archive it was imported from and the folder inside it. None
    for a module that came from neither."""
    loader = getattr(spec, "loader", None)
    if isinstance(loader, zipimport.zipimporter):
        return loader.archive, loader.prefix
    origin = getattr(spec, "origin", None)
    return (origin, "") if isinstance(origin, str) and origin.endswith(".py") else None


def _modules_of(folder: Path) -> dict[str, Path]:
    """Every imported module that is the person's own and whose source file, or the archive it was
    imported from, is under ``folder``; with that file."""
    installed = [root for root in _installed_roots() if _under(root, folder) and root != folder]
    inside = str(folder)
    found: dict[str, Path] = {}
    for name, module in list(sys.modules.items()):
        if name == "__main__" or name.split(".", 1)[0] == _OWN_PACKAGE:
            continue
        watched = _watched(getattr(module, "__spec__", None))
        if watched is None:
            continue
        directory, file = os.path.split(watched[0])
        real = _real(directory)
        if real != inside and not real.startswith(inside + os.sep):
            continue
        path = Path(real, file)
        if _INSTALLED_PARTS.intersection((*path.parts, *Path(watched[1]).parts)):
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
    place. The folder is first on the import path, and what Python would find now is asked as an
    import asks it: a module found outside the folder, by a finder that comes before the path or on
    the path itself, is not the folder's, and is left out."""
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
        now, now_is_folders = _places(_found_now(name, path))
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


def _found_now(name: str, path: Sequence[str] | None) -> importlib.machinery.ModuleSpec | None:
    """What an import of ``name`` would find now, were it not imported already. Every finder is
    asked, as an import does: one that an editable install adds knows modules the path does not."""
    for finder in list(sys.meta_path):
        find = getattr(finder, "find_spec", None)
        try:
            spec = None if find is None else find(name, path)
        except Exception:  # noqa: BLE001 - a finder that fails here fails the import that follows
            continue
        if isinstance(spec, importlib.machinery.ModuleSpec):
            return spec
    return None


def _left_behind(root: Path) -> set[str]:
    """The modules loaded from the folder of an earlier sweep, not ``root``, that Python would not
    find where they were loaded from now that ``root`` is first on the import path."""
    left: set[str] = set()
    for folder in _looked:
        if folder == str(root):
            continue
        theirs = set(_modules_of(Path(folder)))
        for name, module in list(sys.modules.items()):
            # A package with no __init__.py has no file of its own.
            places, are_folders = _places(getattr(module, "__spec__", None))
            if are_folders and places and all(_is_inside(place, folder) for place in places):
                if not any(_is_installed(place) for place in places):
                    theirs.add(name)
        # A package comes before what is inside it, which is found through it.
        for name in sorted(theirs - left):
            package = name.rpartition(".")[0]
            if package in left:
                left.add(name)
                continue
            path = getattr(sys.modules.get(package), "__path__", None) if package else None
            now = None if package and path is None else _found_now(name, path)
            if _places(now) != _places(getattr(sys.modules.get(name), "__spec__", None)):
                left.add(name)
    return left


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


class _FromSource(importlib.machinery.SourceFileLoader):
    """Loads a module from its source, and notes the digest of the bytes it ran."""

    def path_stats(self, path: Any) -> Any:
        """No size and time to tell a compiled copy by: Python then neither reads nor writes one."""
        raise OSError(f"{path} is compiled from its source")

    def source_to_code(  # type: ignore[override]
        self, data: Any, path: Any, *args: Any, **options: Any
    ) -> Any:
        directory, file = os.path.split(os.fspath(path))
        _seen[self.name] = (os.path.join(_real(directory), file), hashlib.sha256(data).hexdigest())
        return super().source_to_code(data, path, *args, **options)


class _OwnModules:
    """Finds what the finders after it on ``sys.meta_path`` find, as an import would ask them, and
    has a module that is not installed loaded from its source. A module that something else than
    Python's own loader of source files would load is left to it."""

    def find_spec(
        self, name: str, path: Sequence[str] | None = None, target: Any = None
    ) -> importlib.machinery.ModuleSpec | None:
        if name.split(".", 1)[0] == _OWN_PACKAGE:
            return None
        finders = list(sys.meta_path)
        for finder in finders[finders.index(self) + 1 :] if self in finders else ():
            find = getattr(finder, "find_spec", None)
            spec: importlib.machinery.ModuleSpec | None = (
                None if find is None else find(name, path, target)
            )
            if spec is None:
                continue
            places, _ = _places(spec)
            if type(spec.loader) is importlib.machinery.SourceFileLoader and not any(
                map(_is_installed, places)
            ):
                spec.loader = _FromSource(spec.loader.name, spec.loader.path)
            return spec
        return None


_own_modules = _OwnModules()


def run_from_source() -> None:
    """From now on, load each module that is not installed from its source, whatever compiled copy
    lies beside it, and leave none. For the life of the process: a rollout imports as it runs."""
    # Found before the finder is in place. ``sysconfig`` imports a module as it first works out its
    # paths, and from Python 3.13 a finder that asks it for them during that import is refused.
    _library_roots()
    with _lock:
        if sys.meta_path[:1] != [_own_modules]:
            sys.meta_path[:] = [_own_modules, *(f for f in sys.meta_path if f is not _own_modules)]


def _digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _edited(
    name: str, path: Path, looked: int | None, digest: Callable[[Path], str | None]
) -> bool:
    seen = _seen.get(name)
    if seen is not None and seen[0] == str(path):
        return digest(path) != seen[1]
    if looked is None:
        # The first sweep of this folder in this process: what is imported is taken as current.
        return False
    try:
        return path.stat().st_mtime_ns > looked
    except OSError:
        return True


def forget_others(folder: str | os.PathLike[str]) -> tuple[str, ...]:
    """Forget what the sweeps of other folders imported that a sweep of ``folder``, first on the
    import path, must not find; the names forgotten. Those are each module the folder has itself
    that was loaded from another place, with every module loaded from the folder when there is one
    such, and each module of an earlier sweep's folder that Python would not find there now."""
    root = Path(folder).resolve()
    with _lock:
        importlib.invalidate_caches()
        elsewhere = _from_elsewhere(root)
        gone = elsewhere | _left_behind(root)
        inside = tuple(f"{name}." for name in gone)
        gone.update(name for name in list(sys.modules) if name.startswith(inside))
        if elsewhere:
            gone.update(_modules_of(root))
        if gone:
            _forget(gone)
        return tuple(sorted(gone))


def forget_edited(folder: str | os.PathLike[str]) -> tuple[str, ...]:
    """Forget every module loaded from ``folder`` when one of them has changed on disk since Prove
    last saw it; the names forgotten."""
    root = Path(folder).resolve()
    with _lock:
        modules = _modules_of(root)
        looked = _looked.get(str(root))
        digest = functools.cache(_digest)  # an archive is read once, however many modules it has
        if not any(_edited(name, path, looked, digest) for name, path in modules.items()):
            return ()
        _forget(set(modules))
        return tuple(sorted(modules))


def remember(folder: str | os.PathLike[str]) -> None:
    """Note the modules loaded from ``folder`` as they are on disk now, after an import."""
    root = Path(folder).resolve()
    with _lock:
        now = time.time_ns()
        digest = functools.cache(_digest)
        for name, path in _modules_of(root).items():
            seen = _seen.get(name)
            if seen is not None and seen[0] == str(path):
                continue
            found = digest(path)
            if found is not None:
                _seen[name] = (str(path), found)
        _looked[str(root)] = now
