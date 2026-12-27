"""The comparison page at a laptop's width: the answer is in view, whole, and in one order.

**The defects.** At 1,280 wide the conditions table ran past its panel, and ``verdict`` was one of its
last columns, so it was cut off beside a column of rates. The threshold's label was cut at the edge
of both limits charts, and a long axis name past the edge of the others. The table's caption spoke
of an interval the table does not hold, ``method`` said one thing three times, and the tables listed
the conditions by the hash of their settings while the charts above them went by the axes' values.

**What is pinned.** The pages ``poisson-prove ui`` writes, read as a tree; the drawings measured by
``drawing_support``; and, in a browser at 1,280, the verdict column inside the panel's own box, with
nothing scrolled. One design has the example's short names, one has names of fifty characters.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from drawing_support import marks, outside, words_over_words
from pf12_support import Page, copy_store, pages_of, read_page, shared_world, stamp, write_run
from reading_support import cli, reading_world  # noqa: F401

BROWSERS = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "ms-playwright")
LONG = [
    "refund_request_with_partial_shipment_and_store_credit",
    "address_change_after_the_parcel_has_left_the_warehouse",
    "duplicate_charge_dispute_across_two_payment_methods",
]
RATES = [0.0, 0.3, 0.55]


def _long_names(root: Path) -> None:
    """Two runs of three long names by three rates; the last name gets worse and the first safer."""
    configs = {f"{i}{j}": {"customer_request_category": name, "tool_fail_rate": rate} for i, name in enumerate(LONG) for j, rate in enumerate(RATES)}
    for index, moved in enumerate((0, 12)):
        cells = {}
        for key in configs:
            fell = 14 + (moved if key[0] == "2" else -moved if key[0] == "0" else 0)
            cells[key] = [(r, "fell" if r < fell else "slow" if r < fell + 6 else "ok", 1.0 + 0.1 * r) for r in range(40)]
        run_id, created = stamp(index)
        write_run(root, run_id, cells, created_at=created, configs=configs, axis_types={"customer_request_category": "categorical", "tool_fail_rate": "continuous"})


def _build(world: dict[str, Path], folder: Path) -> dict[str, str]:
    stores = {name: copy_store(world[name], folder / name / "prove-runs") for name in ("kinds", "order")}
    stores["long"] = folder / "long" / "prove-runs"
    _long_names(stores["long"])
    for name, store in stores.items():
        events = ("--event", "fell", "--event", "slow") if name == "long" else ()
        for argv in (("diff", *events, "--save"), ("ui",)):
            done = cli(store, *argv)
            assert done.code == 0, (name, argv, done.err[-600:])
    return {name: str(store) for name, store in stores.items()}


@pytest.fixture(scope="module")
def stores(tmp_path_factory: pytest.TempPathFactory, reading_world: dict[str, Path]) -> dict[str, Path]:  # noqa: F811
    _, built = shared_world(tmp_path_factory, "comparison-laptop", lambda folder: _build(reading_world, folder))
    return {name: Path(store) for name, store in built.items()}


NAMES = ["kinds", "order", "long"]


def _pages(store: Path) -> dict[str, Page]:
    ui = store / ".poisson" / "ui"
    return {page.address: page for page in (read_page(ui, path) for path in pages_of(ui))}


def _comparison(store: Path) -> Page:
    (page,) = [page for address, page in _pages(store).items() if re.fullmatch(r"comparisons/[0-9a-f]+\.html", address)]
    return page


def _heads(page: Page, table: str) -> list[str]:
    (found,) = [node for node in page.root.find_all("table") if node.attrs.get("id") == table]
    return [" ".join(th.text().split()) for th in found.find_all("th")]


def _drawings(source: str) -> list[str]:
    return re.findall(r"<svg.*?</svg>", source, flags=re.DOTALL)


# ---------- the table ----------


@pytest.mark.parametrize("name", NAMES)
def test_the_verdict_is_the_column_beside_the_change(name: str, stores: dict[str, Path]) -> None:
    heads = _heads(_comparison(stores[name]), "conditions")
    assert heads[:6] == ["condition", "event", "before", "after", "change", "verdict"], heads


@pytest.mark.parametrize("name", NAMES)
def test_the_caption_speaks_of_an_interval_only_where_the_table_has_one(name: str, stores: dict[str, Path]) -> None:
    """The shares, before and after, stand with theirs in brackets; the change stands alone."""
    page = _comparison(stores[name])
    (rule,) = [node.text() for node in page.facts() if node.attrs["data-fact"] == "/rows_rule"]
    clauses = dict(clause.strip().split(": ", 1) for clause in rule.split(";") if ": " in clause)
    (table,) = [node for node in page.root.find_all("table") if node.attrs.get("id") == "conditions"]
    row = dict(zip(_heads(page, "conditions"), (td.text() for td in table.find_all("td")), strict=False))
    for said, column in (("before and after", "before"), ("change", "change")):
        assert ("interval" in clauses[said]) == ("[" in row[column]), (clauses[said], row[column])
    assert "after minus before" in clauses["change"]


@pytest.mark.parametrize("name", NAMES)
def test_the_method_is_said_once(name: str, stores: dict[str, Path]) -> None:
    page = _comparison(stores[name])
    (definitions,) = [dl for dl in page.root.find_all("dl") if dl.find_all("dt") and dl.find_all("dt")[0].text().strip() == "pair"]
    said = dict(zip((dt.text().strip() for dt in definitions.find_all("dt")), (" ".join(dd.text().split()) for dd in definitions.find_all("dd")), strict=True))
    method = said["method"].replace(" ,", ",").replace("( ", "(").replace(" )", ")")
    for word in ("McNemar", "paired test", "Fisher", "two separate samples", "default"):
        assert method.count(word) <= 1, method
    assert re.search(r"\(--method (mcnemar_bh|fisher_bh)\)$", method), method
    line = cli(stores[name], "diff", *(("--event", "fell", "--event", "slow") if name == "long" else ())).out
    (printed,) = [row.removeprefix("  method  ") for row in line.splitlines() if row.startswith("  method  ")]
    assert method.startswith(printed), (method, printed)


# ---------- the one order ----------


def _in_axis_order(configs: list[dict[str, Any]]) -> bool:
    def key(config: dict[str, Any]) -> list[Any]:
        return [(0, value, "") if isinstance(value, (int, float)) else (1, 0, str(value)) for _, value in sorted(config.items())]

    return configs == sorted(configs, key=key)


def _view(store: Path, address: str) -> dict[str, Any]:
    from pf12_support import view_document

    return view_document(store, address)


def _by_event(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        out.setdefault(row.get("event", ""), []).append(row["config"])
    return out


@pytest.mark.parametrize("name", NAMES)
def test_every_table_lists_the_conditions_in_the_order_of_the_axes_values(name: str, stores: dict[str, Path]) -> None:
    """The comparison page, the page of what it could not detect (those that could not tell first),
    and a run's own page. ``order`` has values that neither the hash nor the text sorts: 0.5, 2 and
    10 are numbers."""
    store, page = stores[name], _comparison(stores[name])
    compared = _view(store, page.address)
    assert compared["rows"]
    for event, configs in _by_event(compared["rows"]).items():
        assert _in_axis_order(configs), (event, configs)
    missed = _view(store, page.address.replace(".html", "/could-not-detect.html"))
    for told in (False, True):
        for event, configs in _by_event([row for row in missed["rows"] if row["could_tell"] is told]).items():
            assert _in_axis_order(configs), (event, configs)
    for address in (compared["before"]["address"], compared["after"]["address"]):
        configs = [cell["config"] for cell in _view(store, address)["cells"]]
        assert len(configs) > 1 and _in_axis_order(configs), (address, configs)


def test_the_app_lists_them_in_that_order_when_the_comparison_was_not_saved(stores: dict[str, Path]) -> None:
    from poisson_prove._cli_app_pages import _rows_of

    document = json.loads(cli(stores["order"], "diff", "--json").out)
    by_event = _by_event(_rows_of(document))
    assert by_event and all(_in_axis_order(configs) and len(configs) == 8 for configs in by_event.values()), by_event


# ---------- the drawings ----------


@pytest.mark.parametrize("name", NAMES)
def test_every_mark_of_every_chart_is_inside_its_frame(name: str, stores: dict[str, Path]) -> None:
    drawn = 0
    for address, page in _pages(stores[name]).items():
        if not address.startswith("comparisons/"):
            continue
        for svg in _drawings(page.source):
            drawn += 1
            assert outside(svg) == [], address
            assert words_over_words(svg) == [], address
    assert drawn >= 8


@pytest.mark.parametrize("name", NAMES)
def test_the_threshold_is_named_whole_in_each_limits_chart(name: str, stores: dict[str, Path]) -> None:
    page = _comparison(stores[name])
    charts = [svg for svg in _drawings(page.source) if re.search(r'<svg[^>]*id="limits', svg)]
    assert charts
    for svg in charts:
        labels = [m for m in marks(svg) if m.kind == "text" and "threshold" in m.words]
        assert labels, [m.words for m in marks(svg) if m.kind == "text"]


def test_a_long_name_is_written_whole_on_every_chart(stores: dict[str, Path]) -> None:
    """On as many lines as it takes."""
    for svg in _drawings(_comparison(stores["long"]).source):
        written = "".join(m.words for m in marks(svg) if m.kind == "text").replace(" ", "")
        for name in LONG:
            assert name in written, (name, written[:400])


# ---------- in a browser ----------

_COLUMN = """(name) => {
  const table = document.querySelector('table#conditions'), panel = table.closest('.tablewrap');
  const at = [...table.querySelectorAll('th')].findIndex(th => th.textContent.trim() === name);
  const right = Math.max(...[...table.rows].map(row => row.cells[at].getBoundingClientRect().right));
  const box = panel.getBoundingClientRect();
  return {right, panel: box.left + panel.clientLeft + panel.clientWidth, scrolled: panel.scrollLeft,
          page: document.documentElement.scrollWidth <= document.documentElement.clientWidth};
}"""


@pytest.mark.slow
@pytest.mark.parametrize("name", NAMES)
def test_change_and_verdict_are_in_view_at_1280_with_nothing_scrolled(name: str, stores: dict[str, Path]) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception:
            shells = sorted(BROWSERS.glob("chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"))
            assert shells, "Playwright's chromium is not installed; install it with: python -m playwright install chromium"
            browser = playwright.chromium.launch(executable_path=str(shells[-1]))
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(_comparison(stores[name]).path.as_uri())
            for column in ("change", "verdict"):
                seen = page.evaluate(_COLUMN, column)
                assert seen["scrolled"] == 0 and seen["page"], seen
                assert seen["right"] <= seen["panel"] + 0.5, (column, seen)
        finally:
            browser.close()
