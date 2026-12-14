"""What a refusal is about, as one word a reader of ``sweep --dry-run --json`` can act on.

A refusal is raised where the problem is found, often deep under the plan, and is turned into
the command line's ``error:`` line on its way up. The word travels the same way: it is put on the
exception where it is raised (``tagged``) or on whatever leaves a part of the plan that is about
one thing (``about``), and read from the exception, or from the one it was raised from, where
the document is printed (``of``). The first word given wins, so a narrower word set close to
the cause is not replaced by a wider one further up.

The words: ``store`` (the store cannot be opened or read), ``spec`` (the sweep file),
``option`` (the command line), ``run`` (the run named by ``--resume`` or ``--pair-with``),
``target`` (the rollout), ``setup`` (this machine or the account), ``cost`` (the money), and
``underpowered`` (the power gate, which carries its own keys).
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import TypeVar

WORDS = ("underpowered", "store", "spec", "option", "run", "target", "setup", "cost")

_E = TypeVar("_E", bound=BaseException)


def tagged(exc: _E, word: str) -> _E:
    """``exc``, saying what it is about unless it already says."""
    if getattr(exc, "reason", None) is None:
        with contextlib.suppress(AttributeError, TypeError):
            exc.reason = word  # type: ignore[attr-defined]
    return exc


@contextlib.contextmanager
def about(word: str) -> Iterator[None]:
    """Whatever is raised inside the block and does not say what it is about is about ``word``."""
    try:
        yield
    except Exception as exc:
        if of(exc) is None:
            tagged(exc, word)
        raise


def of(exc: BaseException) -> str | None:
    """The word ``exc`` carries, or the exception it was raised from."""
    seen: set[int] = set()
    at: BaseException | None = exc
    while at is not None and id(at) not in seen:
        seen.add(id(at))
        word = getattr(at, "reason", None)
        if isinstance(word, str) and word in WORDS:
            return word
        at = at.__cause__
    return None
