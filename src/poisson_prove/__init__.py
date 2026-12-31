"""Poisson Prove: find where an agent breaks, and prove a change fixed it.

Write a rollout, a function ``(cfg, seed) -> Episode``; record its steps with ``record`` and
``step``; sweep it with the ``poisson-prove`` command; compare two runs from Python with
``poisson_prove.compare``.
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any

    from poisson_prove.episode import Episode as Episode
    from poisson_prove.episode import EpisodeValidationError as EpisodeValidationError
    from poisson_prove.episode import Rollout as Rollout
    from poisson_prove.trace import record as record
    from poisson_prove.trace import step as step

__version__ = "0.7.7"

__all__ = ["Episode", "EpisodeValidationError", "Rollout", "__version__", "record", "step"]

#: The module each public name is from, read when the name is first asked for. The command imports
#: this package before it can answer a Ctrl-C, so the package loads nothing of its own by itself.
_FROM = {
    "Episode": "episode",
    "EpisodeValidationError": "episode",
    "Rollout": "episode",
    "record": "trace",
    "step": "trace",
}


def __getattr__(name: str) -> Any:
    module = _FROM.get(name, name)
    if module not in _FROM.values():
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    found = import_module(f"{__name__}.{module}")
    if name in _FROM:
        found = globals()[name] = getattr(found, name)
    return found


def __dir__() -> list[str]:
    return sorted({*globals(), *_FROM, *_FROM.values()})
