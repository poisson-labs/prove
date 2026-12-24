"""What two pages say a reader can rely on, held to the command: the exit codes of ``where`` for a
number out of its range, and the files a cloud sweep writes in the project.

``docs/commands/where.md`` listed every such number under exit 1, and ``--max-cost`` exits 2. No
page named the launcher's log, which every cloud sweep writes beside its ledger. On the fakes of
``rb_cloud_support.py``; no account is touched.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from rb_cloud_support import CloudWorld, Pool, cloud_table, world

DOCS = Path(__file__).resolve().parents[1] / "docs"


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            yield made
    finally:
        pool.stop()


def where_exits() -> dict[int, str]:
    """The page's exit codes, each with what it lists."""
    page = (DOCS / "commands" / "where.md").read_text(encoding="utf-8")
    section = page.split("\n## Exit codes\n", 1)[1].split("\n## ", 1)[0]
    parts = re.split(r"^- `(\d+)`: ", section, flags=re.M)
    return {int(code): " ".join(text.split()) for code, text in zip(parts[1::2], parts[2::2], strict=True)}


@pytest.mark.parametrize(
    ("answer", "option", "value", "code"),
    [
        *[(answer, "--max-cost", value, 2) for answer in ("cloud", "modal") for value in ("0", "-1", "inf", "nan")],
        ("cloud", "--stop-cost", "0", 1),
        ("cloud", "--nodes", "0", 1),
        ("cloud", "--max-vcpus", "0", 1),
    ],
)
def test_a_number_out_of_its_range_exits_as_the_page_says(
    w: CloudWorld, answer: str, option: str, value: str, code: int
) -> None:
    before = w.write_spec().read_text(encoding="utf-8")
    done = w.run("where", answer, f"{option}={value}", "--yes")
    assert done.code == code and w.spec.read_text(encoding="utf-8") == before, done
    said = where_exits()
    assert f"`{option}`" in said[code], said
    assert not any(f"`{option}`" in text for other, text in said.items() if other != code), said
    assert "a number out of its range" not in said[1], said[1]


@pytest.mark.parametrize("ledger", ["cloud-ledger.jsonl", "spend.v2.jsonl"])
def test_the_pages_name_every_file_a_cloud_sweep_writes_in_the_project(w: CloudWorld, ledger: str) -> None:
    w.write_spec(table=cloud_table(ledger=ledger))
    before = {path.name for path in w.root.iterdir()}
    assert w.sweep().code == 0
    log = ledger.removesuffix(".jsonl") + ".launcher.log"
    assert {path.name for path in w.root.iterdir()} - before == {ledger, log, w.store.name}
    for name in ("backends.md", "sweep-spec.md"):
        page = " ".join((DOCS / name).read_text(encoding="utf-8").split())
        assert "`cloud-ledger.launcher.log`" in page and "between sweeps" in page, name


def test_the_launchers_log_can_be_deleted_between_sweeps_and_is_only_added_to(w: CloudWorld) -> None:
    w.write_spec(table=cloud_table())
    log = w.root / "ledger.launcher.log"
    log.write_text("an earlier sweep's line\n", encoding="utf-8")
    assert w.sweep().code == 0
    assert log.read_text(encoding="utf-8").startswith("an earlier sweep's line\n")
    log.unlink()
    assert w.sweep().code == 0 and log.exists()
