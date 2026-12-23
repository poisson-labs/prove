"""Targets that change the containers inside their config in place, as an agent that owns its
config does. Each says in ``meta["started"]`` the config it was handed, copied before the change.

- ``appends``: adds its reply to the ``messages`` list, and an entry and a key to the ``limits``
  table.
- ``removes``: takes a message off the list and the ``calls`` list out of the table.
"""

import copy
from typing import Any

from poisson_prove.episode import Episode

HORIZON = 10.0


def _episode(started: dict[str, Any]) -> Episode:
    return Episode(outcome="survived", t=HORIZON, horizon=HORIZON, meta={"started": started})


def appends(cfg: dict[str, Any], seed: int) -> Episode:
    started = copy.deepcopy(cfg)
    cfg["messages"].append(f"reply to {seed}")
    cfg["limits"]["calls"].append(seed)
    cfg["limits"]["spent"] = seed
    return _episode(started)


def removes(cfg: dict[str, Any], seed: int) -> Episode:
    started = copy.deepcopy(cfg)
    if cfg["messages"]:
        cfg["messages"].pop()
    cfg["limits"].pop("calls", None)
    return _episode(started)
