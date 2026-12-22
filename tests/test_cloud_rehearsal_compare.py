"""What the cloud backend compares when it rehearses job 0 in two views.

Two calls of one rollout never share a span id, a clock reading or, between this machine and the
unpacked bundle, the file the code was loaded from. A rollout that keeps a trace is the same
rollout in both views, so those are left out of the comparison; everything else a trace says is
compared. An error is compared by its last line, whichever of its two shapes it came back in.

- **c1** two results that differ only in ``wall_time`` compare equal, as before
- **c2** a ``Trace`` in ``meta`` whose span ids, times and code file differ compares equal
- **c3** the stored form of a trace (``[capture]``) whose ids, times and trace id differ compares equal
- **c4** a trace that differs in anything else (a name, an attribute, which span is the parent) differs
- **c5** one error as bare text and as the dict that kept a trace compares equal; two errors differ
- **c6** end to end: a cloud dry run of a rollout that returns its trace in ``meta`` is not refused
"""

from __future__ import annotations

import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from rb_cloud_support import CloudWorld, Pool, cloud_table, world

import poisson_prove.executor_cloud as ec
from poisson_prove.trace import Span, Trace

HERE_FILE = "/home/me/project/agent/__init__.py"
BUNDLE_FILE = "/tmp/poisson-prove-rehearsal-x/bundle/agent/__init__.py"


def span(
    span_id: str, parent_id: str | None, name: str, start: int, file: str, **attrs: Any
) -> Span:
    return Span(
        span_id=span_id,
        parent_id=parent_id,
        kind="tool",
        name=name,
        start_ns=start,
        end_ns=start + 7,
        code={"filepath": file, "function": "rollout", "lineno": 28},
        attrs=attrs,
    )


def trace(
    ids: tuple[str, str],
    start: int,
    file: str,
    *,
    child: str = "lookup",
    nested: bool = True,
    **attrs: Any,
) -> Trace:
    root, leaf = ids
    return Trace(
        spans=(
            span(root, None, "plan", start, file),
            span(leaf, root if nested else None, child, start + 9, file, **attrs),
        ),
        source="record",
    )


def ok(meta: dict[str, Any], wall_time: float = 0.25) -> dict[str, Any]:
    return {
        "outcome": "survived",
        "t": 1.0,
        "horizon": 10.0,
        "confidence": None,
        "meta": meta,
        "backend_meta": {"i": 0},
        "wall_time": wall_time,
    }


HERE = trace(("00000000273b5105", "00000000273b5106"), 1_797_914_659_310_023_000, HERE_FILE)
THERE = trace(("000000002495d5c4", "000000002495d5c5"), 1_797_914_659_987_470_000, BUNDLE_FILE)


def test_c1_results_that_differ_only_in_wall_time_compare_equal() -> None:
    assert ec._comparable(ok({"reply": "yes"}, 0.25)) == ec._comparable(ok({"reply": "yes"}, 3.5))
    assert ec._comparable(ok({"reply": "yes"})) != ec._comparable(ok({"reply": "no"}))


def test_c2_a_trace_object_whose_ids_times_and_code_file_differ_compares_equal() -> None:
    assert HERE != THERE
    assert ec._comparable(ok({"trace": HERE})) == ec._comparable(ok({"trace": THERE}))


def test_c3_a_stored_trace_whose_ids_times_and_trace_id_differ_compares_equal() -> None:
    here = trace(
        ("06741f08e3dd94b7", "06741f08e3dd94b8"),
        1_797_914_661_405_221_000,
        HERE_FILE,
        **{"otel.trace_id": "bb426ed16831c1a9cb2f9cffeda27bae", "otel.status_code": "UNSET"},
    )
    there = trace(
        ("b6b0c1606e31d10a", "b6b0c1606e31d10b"),
        1_797_914_662_106_197_000,
        BUNDLE_FILE,
        **{"otel.trace_id": "5a73db762e5902c89a9b309d06c001c5", "otel.status_code": "UNSET"},
    )
    assert ec._comparable(ok({"trace": here.to_dict()})) == ec._comparable(
        ok({"trace": there.to_dict()})
    )


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(trace(("a1", "a2"), 5, BUNDLE_FILE, child="search"), id="a-span-name"),
        pytest.param(
            trace(("a1", "a2"), 5, BUNDLE_FILE, nested=False), id="which-span-is-the-parent"
        ),
        pytest.param(trace(("a1", "a2"), 5, BUNDLE_FILE, model="other"), id="an-attribute"),
        pytest.param(Trace(spans=THERE.spans[:1], source="record"), id="how-many-spans"),
        pytest.param(Trace(spans=THERE.spans, source="otel"), id="the-source"),
    ],
)
@pytest.mark.parametrize("stored", [False, True], ids=["object", "stored"])
def test_c4_a_trace_that_differs_in_anything_else_differs(other: Trace, stored: bool) -> None:
    here: Any = HERE.to_dict() if stored else HERE
    there: Any = other.to_dict() if stored else other
    assert ec._comparable(ok({"trace": here})) != ec._comparable(ok({"trace": there}))


def test_c4_a_different_line_of_the_same_code_differs() -> None:
    moved = Trace(
        spans=tuple(
            Span(**{**s.to_dict(), "code": {**dict(s.code or {}), "lineno": 99}})
            for s in THERE.spans
        ),
        source="record",
    )
    assert ec._comparable(ok({"trace": HERE})) != ec._comparable(ok({"trace": moved}))


BOOM = (
    'Traceback (most recent call last):\n  File "agent.py", line 3, in rollout\nValueError: boom\n'
)


def test_c5_one_error_in_its_two_shapes_compares_equal() -> None:
    bare = ec._comparable(BOOM)
    kept = ec._comparable({"error": BOOM, "meta": {"trace": HERE}})
    assert bare == kept == ("error", "ValueError: boom")
    assert ec._comparable("timeout") == ec._comparable(
        {"error": "timeout", "meta": {"trace": THERE}}
    )
    assert ec._comparable("") == ec._comparable({"error": "", "meta": {}}) == ("error", "")


def test_c5_two_errors_differ_and_an_error_is_not_a_result() -> None:
    other = BOOM.replace("boom", "bang")
    assert ec._comparable(BOOM) != ec._comparable(other)
    assert ec._comparable({"error": BOOM, "meta": {"trace": HERE}}) != ec._comparable(other)
    assert ec._comparable(BOOM) != ec._comparable(ok({}))


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
            yield made
    finally:
        pool.stop()


RECORDS = """
from typing import Any

import poisson_prove
from poisson_prove import trace as _trace
from poisson_prove.episode import Episode


def rollout(cfg: dict[str, Any], seed: int) -> Episode:
    with _trace.collect() as collected:
        with poisson_prove.record("tool", "lookup"):
            pass
    return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"trace": collected.trace})
"""


def test_c6_a_cloud_dry_run_of_a_rollout_that_returns_its_trace_is_not_refused(
    w: CloudWorld,
) -> None:
    package = w.root / "pkgs" / "keeps_a_trace"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(textwrap.dedent(RECORDS), encoding="utf-8")
    w.write_spec(table=cloud_table(packages=["keeps_a_trace"]))
    done = w.sweep("--dry-run", target="keeps_a_trace:rollout")
    assert done.code == 0, done
    assert "differs" not in done.err, done.err
