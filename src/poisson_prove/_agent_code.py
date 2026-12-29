"""What the code of a cloud sweep's agent needs of this machine, read without running any of it.

A worker has the packages the sweep lists and the variables it passes, and nothing else of this
machine. So the plan parses the target's module and every local module it leads to, at the top or
inside a function, and finds the local packages they import and the variables they read by name.
What it cannot see (a module imported by a string, ``os.environ`` under another name, what an
installed package reads) is left to the rehearsal.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import sys
import sysconfig
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from poisson_prove._resolve import split_import_path

_PROVE = "poisson_prove"
#: What a variable's name is made of. ``[cloud] pass_env`` takes no other, so a text the code looks
#: up that is not one is not named to the reader as a variable to pass.
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class Needs:
    """The local top-level packages the code needs, and the variables it reads by name."""

    packages: frozenset[str]
    variables: frozenset[str]


def read(import_path: str) -> Needs:
    """What the target's module needs, and every local module it imports, as far as they lead.
    Prove's own modules are not read: a worker always has them."""
    first, _ = split_import_path(import_path)
    packages, variables = {first.partition(".")[0]}, set[str]()
    seen: set[str] = set()
    waiting = [first]
    while waiting:
        name = waiting.pop()
        if name in seen or name.partition(".")[0] == _PROVE:
            continue
        seen.add(name)
        # Importing a module runs the ``__init__`` of every package it is in.
        parent = name.rpartition(".")[0]
        if parent:
            waiting.append(parent)
        source = _source(name)
        if source is None:
            continue
        try:
            tree = ast.parse(source.read_bytes())
        except (OSError, SyntaxError, ValueError):
            continue
        variables |= _variables(tree)
        package = name if source.name == "__init__.py" else parent
        # The refusal of a single file says to move it "and any file they import", so a file that
        # only another single file leads to is read here and not named.
        moves_with_it = name != first and not package
        for module in _imported(tree, package):
            top = module.partition(".")[0]
            if _is_local(top):
                waiting.append(module)
                if not (moves_with_it and _is_single_file(top)):
                    packages.add(top)
    return Needs(frozenset(packages), frozenset(variables))


def _source(name: str) -> Path | None:
    """The file of a module, or None where it has none. Only the top-level package is asked of
    Python, which runs nothing; finding ``pkg.module`` that way would import ``pkg``."""
    top, *rest = name.split(".")
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    if not rest:
        return Path(spec.origin) if spec.origin and spec.origin.endswith(".py") else None
    for folder in spec.submodule_search_locations or ():
        path = Path(folder).joinpath(*rest)
        for source in (path / "__init__.py", path.with_name(f"{path.name}.py")):
            if source.is_file():
                return source
    return None


def _is_single_file(top: str) -> bool:
    source = _source(top)
    return source is not None and source.name != "__init__.py"


def _outside(folder: str) -> bool:
    """Whether ``folder`` is neither the standard library's nor the venv's ``site-packages``."""
    paths = sysconfig.get_paths()
    known = tuple(
        os.path.realpath(paths[key]) + os.sep
        for key in ("stdlib", "platstdlib", "purelib", "platlib")
        if paths.get(key)
    )
    return not (os.path.realpath(folder) + os.sep).startswith(known)


def _is_local(top: str) -> bool:
    """Whether this machine finds the top-level module in the person's own code: outside the
    standard library and the venv's ``site-packages``, so a worker lacks it unless it is listed."""
    if top in sys.builtin_module_names:
        return False
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    if spec.origin in (None, "built-in", "frozen"):
        folders = list(spec.submodule_search_locations or ())
        return bool(folders) and _outside(folders[0])
    return _outside(os.path.dirname(str(spec.origin)))


def _imported(tree: ast.AST, package: str) -> Iterator[str]:
    """The full name of every module ``tree`` may import. ``package`` is the one its relative
    imports start from. ``from a import b`` gives ``a`` and ``a.b``, since ``b`` may be either a
    module or something ``a`` holds."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".") if package else []
                kept = parts[: max(0, len(parts) - node.level + 1)]
                base = ".".join([*kept, base] if base else kept)
            if base:
                yield base
                yield from (f"{base}.{alias.name}" for alias in node.names)


def _variables(tree: ast.AST) -> set[str]:
    """The variables read by a literal name: ``os.environ["X"]``, ``os.environ.get("X")``,
    ``os.getenv("X")``, ``"X" in os.environ`` and ``"X" not in os.environ``, and the same through
    ``environ`` and ``getenv`` where the module takes them from ``os`` under those names."""
    bare = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "os" and not node.level
        for alias in node.names
        if alias.asname in (None, alias.name)
    }

    def is_from_os(node: ast.AST, name: str) -> bool:
        if isinstance(node, ast.Name):
            return node.id == name and name in bare
        return (
            isinstance(node, ast.Attribute)
            and node.attr == name
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
        )

    def looked_up(node: ast.AST) -> ast.AST | None:
        if isinstance(node, ast.Subscript) and is_from_os(node.value, "environ"):
            return node.slice
        if isinstance(node, ast.Call) and node.args:
            called = node.func
            of_environ = (
                isinstance(called, ast.Attribute)
                and called.attr == "get"
                and is_from_os(called.value, "environ")
            )
            return node.args[0] if of_environ or is_from_os(called, "getenv") else None
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            return node.left if is_from_os(node.comparators[0], "environ") else None
        return None

    found = set()
    for node in ast.walk(tree):
        name = looked_up(node)
        if isinstance(name, ast.Constant) and isinstance(name.value, str):
            if VARIABLE.fullmatch(name.value):
                found.add(name.value)
    return found
