"""Whether a p-value is below a level: every comparison of one with the other is made here.

A p-value that equals its level is not below it. Floats hold neither of them to the last digit, so
the two can come out on either side of each other: 1 failure in 20 ways is ``0.05`` worked out one
way and ``0.049999999999999996`` another. What is within ``ROUNDING`` of a level is therefore read
as equal to it. That is far wider than the error of any p-value a comparison works out (Fisher's
is within 1e-14 of its own size at 20,000 episodes a run, the paired test's within 1e-13 at 10,000
pairs), and far narrower than the gap between a level and a p-value that is truly below it.
"""

from __future__ import annotations

from typing import TypeVar

import numpy as np
from numpy.typing import NDArray

#: The share of a level a p-value must be below it by.
ROUNDING = 1e-12

_Level = TypeVar("_Level", float, NDArray[np.float64])


def edge(level: _Level) -> _Level:
    """What a p-value below the level is less than."""
    return level * (1.0 - ROUNDING)


def below(p: float, level: float) -> bool:
    """Whether the p-value, or the adjusted one, is below the level."""
    return bool(p < edge(level))
