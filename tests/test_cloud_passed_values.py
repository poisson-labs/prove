"""A failure of Prove's own, while it holds a value it passes to a cloud account's workers, is
logged and shown under ``--debug`` with the value replaced by its variable's name.

On the fakes of ``rb_cloud_support.py``: no account is touched.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from poisson_prove.core import _ops
from rb_cloud_support import CloudWorld, Pool, cloud_table, world

VALUE = "planted-value-7c1f"


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


@pytest.mark.parametrize("fails", ["rehearse_cloud", "run_cloud"])
@pytest.mark.parametrize("flags", [(), ("--json",), ("--debug",)], ids=["plain", "json", "debug"])
def test_a_failure_of_proves_own_never_shows_a_passed_value(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch, fails: str, flags: tuple[str, ...]
) -> None:
    def fail(*_: Any, **__: Any) -> None:
        raise ZeroDivisionError(f"while it held {VALUE}")

    monkeypatch.setenv("PV_KEY", VALUE)
    monkeypatch.setattr(_ops, fails, fail)
    w.write_spec(table=cloud_table(pass_env=["PV_KEY"]))
    done = w.sweep(*flags)
    log = (w.home / ".cache" / "poisson-prove" / "errors.log").read_text(encoding="utf-8")
    assert done.code == 3, done
    assert VALUE not in done.out + done.err + log, (done, log)
    assert "while it held <PV_KEY>" in log, log
    assert ("while it held <PV_KEY>" in done.err) == ("--debug" in flags), done
