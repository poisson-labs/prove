"""The rate a sweep spec declares is printed as it is typed where the rehearsal's calls are counted
beside the rollouts, in a refusal as in the plan: the count times that rate is the figure beside it.

On the fakes of ``rb_cloud_support.py``: no account is touched, and nothing is started.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from rb_cloud_support import CloudWorld, Pool, cloud_table, world


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


@pytest.mark.parametrize("mode", ["run", "compare", "off"])
@pytest.mark.parametrize("rate", ["2.0274", "2.0", "12"])
def test_a_refusal_over_the_cap_gives_the_rate_as_typed(w: CloudWorld, rate: str, mode: str) -> None:
    w.write_spec(table=cloud_table(max_cost=5.5, rehearsal=mode), extra=f"\n[cost]\nusd_per_rollout = {rate}\n")
    done = w.sweep("--dry-run")
    assert done.code == 1 and "is over the cap" in done.err, done
    assert f" at ${rate} each, declared in prove.toml" in done.err, done
    assert f" at ${rate} each, declared in prove.toml" in done.out, done
