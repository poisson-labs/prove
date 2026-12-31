"""The variables a cloud sweep passes to its workers, and their values kept out of what is shown.

``[cloud] pass_env`` names them. A value is a key more often than not, so in every text Prove
prints or logs of the target's import and of the rehearsal a value is replaced by its name,
``<OPENAI_API_KEY>``. This module is the one place that does it.

Three rules hold it together. A text is masked whole, before any of it is cut, joined or taken by
its first line, or half a value would show. The longest value goes first, or a value inside
another would leave the rest of the longer one. And the strings of a result are masked before
Python writes the result out, since ``repr`` spells a quote, a backslash or a line end another
way. A value shorter than eight characters is left: masking it would hide ordinary words.
"""

from __future__ import annotations

import contextlib
import os
import re
import tomllib
import traceback
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_SHORTEST = 8


@dataclass(frozen=True)
class Passed:
    """The variables named, with their values here. The values are never part of its ``repr``."""

    values: Mapping[str, str] = field(default_factory=dict, repr=False)

    def mask(self, text: str) -> str:
        """``text`` with each value in it replaced by its variable's name."""
        names: dict[str, str] = {}
        for name, value in self.values.items():
            if len(value) >= _SHORTEST:
                names.setdefault(value, name)
        if not names:
            return text
        longest_first = sorted(names, key=len, reverse=True)
        pattern = "|".join(re.escape(value) for value in longest_first)
        return re.sub(pattern, lambda found: f"<{names[found[0]]}>", text)

    def mask_strings(self, value: Any) -> Any:
        """``value`` with every string in its dicts, lists and tuples masked."""
        if isinstance(value, str):
            return self.mask(value)
        if isinstance(value, Mapping):
            return {self.mask_strings(k): self.mask_strings(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.mask_strings(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.mask_strings(item) for item in value)
        return value


NOTHING = Passed()


def set_here(names: Iterable[object]) -> Passed:
    """The variables of ``names`` that are set on this machine; any other entry is left out."""
    here = dict(os.environ)
    return Passed({name: here[name] for name in names if isinstance(name, str) and name in here})


def listed(spec_path: Path) -> Passed:
    """What a sweep file's ``[cloud] pass_env`` names, read before the table is checked: the
    target's first import comes before that check, and what it says may hold a value. A list that
    will be refused is refused later, where the table is read, so nothing is refused here."""
    try:
        with spec_path.open("rb") as fh:
            table = tomllib.load(fh).get("cloud")
    except (OSError, ValueError):
        return NOTHING
    names = table.get("pass_env") if isinstance(table, Mapping) else None
    if isinstance(names, str):
        names = [names]
    return set_here(names) if isinstance(names, list) else NOTHING


@contextmanager
def around(passed: Passed) -> Iterator[None]:
    """An exception that leaves this carries what its traceback must not show. One nobody expected
    (a target that ends the command as it is imported, say) leaves as it came, and is reported by
    a face that knows nothing of the sweep's variables."""
    try:
        yield
    except BaseException as exc:
        with contextlib.suppress(AttributeError, TypeError):
            exc.passed = passed  # type: ignore[attr-defined]
        raise


def carried(exc: BaseException) -> Passed:
    """What ``around`` left with ``exc`` for whoever reports it."""
    passed = getattr(exc, "passed", None)
    return passed if isinstance(passed, Passed) else NOTHING


def reported(exc: BaseException) -> str:
    """The traceback of ``exc`` as the errors log and ``--debug`` give it."""
    return carried(exc).mask("".join(traceback.format_exception(exc)))
