"""``Store._read_columns`` reads a few columns of every part without pyarrow's dataset module.

``pyarrow.parquet.read_table`` goes through ``pyarrow.dataset``, which imports pandas when pandas
is installed. A listing of the runs needs two columns of each part and no frame, so the store reads
them through ``pyarrow.parquet.ParquetFile``. What it returns is held here to what
``Store._read_table`` returns for the same columns: the same schema and the same values, for a part
as the store writes it, for a part written before a column existed (the column reads as nulls), for
a part whose strings were stored as another string type, and for a run with no part.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from poisson_prove import Episode
from poisson_prove.store import EpisodeRecord, RunManifest, Store

RUN = "r1"
PROJECTIONS = (["outcome", "error"], ["outcome"], ["error", "outcome", "case_id"], ["seed", "t", "trace"])


def _store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "store")
    store.create_run(
        RunManifest(
            run_id=RUN, target_id="policy@abc123", t_unit="steps", run_salt="salt",
            axis_types={"friction": "continuous"}, backend="local", environment={},
        )
    )
    return store


def _record(rep: int, outcome: str | None, error: str | None = None) -> EpisodeRecord:
    if outcome is None:
        assert error is not None
        return EpisodeRecord.errored(
            run_id=RUN, config={"friction": 0.5}, seed=rep, replicate_index=rep, error=error, wall_time=0.1
        )
    episode = Episode(outcome=outcome, t=3.0, horizon=10.0, meta={"case_id": f"case-{rep}"})
    return EpisodeRecord.from_episode(
        episode, run_id=RUN, config={"friction": 0.5}, seed=rep, replicate_index=rep, wall_time=0.1
    )


def _parts(store: Store) -> list[Path]:
    return store._parts(RUN)


def _same(store: Store) -> None:
    for columns in PROJECTIONS:
        through_dataset = store._read_table(RUN, columns=columns)
        direct = store._read_columns(RUN, columns)
        assert direct.schema.equals(through_dataset.schema, check_metadata=False), columns
        assert direct.column_names == columns
        assert direct.to_pylist() == through_dataset.to_pylist(), columns


def test_two_parts_as_the_store_writes_them(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append(RUN, [_record(0, "fell"), _record(1, None, "timeout: 5 s")])
    store.append(RUN, [_record(2, "survived"), _record(3, None, "boom")])
    assert len(_parts(store)) == 2
    _same(store)
    assert store._read_columns(RUN, ["outcome", "error"]).to_pylist() == [
        {"outcome": "fell", "error": None},
        {"outcome": None, "error": "timeout: 5 s"},
        {"outcome": "survived", "error": None},
        {"outcome": None, "error": "boom"},
    ]


def test_a_part_written_before_a_column_existed_reads_it_as_nulls(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append(RUN, [_record(0, "fell"), _record(1, "survived")])
    store.append(RUN, [_record(2, "fell")])
    old = _parts(store)[0]
    table = pq.read_table(old)
    pq.write_table(table.drop_columns(["case_id", "trace", "trace_obs"]), old)
    _same(store)
    assert store._read_columns(RUN, ["outcome", "case_id"]).column("case_id").to_pylist() == [None, None, "case-2"]


def test_a_part_that_holds_none_of_the_columns_asked_for(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append(RUN, [_record(0, "fell"), _record(1, "survived")])
    part = _parts(store)[0]
    pq.write_table(pq.read_table(part).drop_columns(["case_id", "trace", "trace_obs"]), part)
    direct = store._read_columns(RUN, ["case_id", "trace"])
    assert direct.to_pylist() == store._read_table(RUN, columns=["case_id", "trace"]).to_pylist()
    assert direct.to_pylist() == [{"case_id": None, "trace": None}] * 2


def test_a_part_whose_strings_are_another_string_type(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append(RUN, [_record(0, "fell"), _record(1, None, "boom")])
    part = _parts(store)[0]
    table = pq.read_table(part)
    for name in ("outcome", "error"):
        index = table.schema.get_field_index(name)
        table = table.set_column(index, pa.field(name, pa.large_string()), table.column(name).cast(pa.large_string()))
    pq.write_table(table, part)
    _same(store)
    assert store._read_columns(RUN, ["outcome"]).schema.field("outcome").type == pa.string()


def test_a_run_with_no_part(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _same(store)
    assert store._read_columns(RUN, ["outcome", "error"]).num_rows == 0


def test_the_tally_counts_what_it_counted(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append(RUN, [_record(0, "fell"), _record(1, None, "boom")])
    tally = store.tally(RUN)
    assert (tally.rows, tally.with_outcome, tally.no_outcome) == (2, 1, 1)
