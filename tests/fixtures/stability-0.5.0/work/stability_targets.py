"""Rollouts for the stability corpus. No model and no network: the same condition and seed give
the same episode, and one draw decides the outcome, so a paired run differs from its baseline only
where its rates differ."""

import random

from poisson_prove import Episode


def _episode(seed: int, violated: float, timeout: float) -> Episode:
    draw = random.Random(seed).random()
    steps = float(1 + int(draw * 1000) % 6)
    if draw < violated:
        return Episode(outcome="violated", t=steps, horizon=8.0)
    if draw > 1.0 - timeout:
        return Episode(outcome="timeout", t=8.0, horizon=8.0)
    return Episode(outcome="completed", t=steps, horizon=8.0)


def rollout(cfg: dict, seed: int) -> Episode:
    return _episode(seed, cfg["difficulty"], 0.10)


def rollout_safer(cfg: dict, seed: int) -> Episode:
    return _episode(seed, cfg["difficulty"] * 0.25, 0.10)


def rollout_worse(cfg: dict, seed: int) -> Episode:
    return _episode(seed, cfg["difficulty"] + 0.30, 0.10)


def rollout_trade(cfg: dict, seed: int) -> Episode:
    return _episode(seed, cfg["difficulty"] * 0.25, 0.45)


#: How much more often a scenario ends ``violated`` under ``rollout_graded``, at the lower and
#: at the higher difficulty: a large rise, a middling one and a small one, so one comparison
#: holds conditions flagged at several levels.
GRADES = {"refund": (0.30, 0.30), "search": (0.07, 0.035), "checkout": (0.04, 0.025)}


def rollout_graded(cfg: dict, seed: int) -> Episode:
    rise = GRADES[cfg["scenario"]][cfg["difficulty"] > 0.3]
    return _episode(seed, cfg["difficulty"] + rise, 0.10)


def rollout_raises(cfg: dict, seed: int) -> Episode:
    raise ValueError("the rollout raised")
