"""The report's figure: all of it inside its frame, at its own size, in every form it is drawn in.

**The defect.** The figure's frame was sized by the title and the cells and not by what is written
round them, so the axis name, the legend and the names under the last column ran past it and were
cut; and the page stretched the drawing to the page's width, so its labels were four times the size
of the text beside them.

**What is pinned.** For every form (one event and two; changes and one run's rates; one axis and two;
names and numbers; short names, long names; one column and forty; both themes) no mark lies
outside the frame, no two labels are printed over each other, and every value of the axes can be
read. The receipt shows the drawing at its own size, and all of it on a page narrower than it.
``drawing_support`` measures without a browser; the last test opens the receipt in one.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from drawing_support import frame, marks, outside, words_over_words
from test_m7_multi import make_cell, make_event, make_multi

from poisson_prove import _look
from poisson_prove.report import ReportSpec, build_multi_report, build_survival_report
from poisson_prove.survival import cell_table

LONG_ACROSS = [
    "refund_request_with_partial_shipment_and_store_credit",
    "address_change_after_the_parcel_has_left_the_warehouse",
    "duplicate_charge_dispute_across_two_payment_methods",
]
LONG_DOWN = ["small-instruct-2026-11 at temperature 0.0", "large-reasoning-2026-12 at temperature 0.7"]
FORTY = [f"scenario_{i:02d}" for i in range(40)]

#: name -> (values across, values down or none, the across axis, the down axis, the cells' options)
FORMS: dict[str, tuple[list[Any], list[Any] | None, str, str | None, dict[str, Any]]] = {
    "two_axes": (["checkout", "refund", "search"], [0, 0.3, 0.55], "task_id", "tool_fail_rate", {}),
    "long_names": (LONG_ACROSS, LONG_DOWN, "customer_request_category", "orchestrator_model_and_temperature", {}),
    "one_column": (["only"], [1, 2], "arm", "level", {}),
    "forty_across": (FORTY, [0.0, 0.7], "scenario", "temperature", {}),
    "forty_down": ([0.0, 0.7], FORTY, "temperature", "scenario", {}),
    "forty_numbers": ([round(i / 40, 3) for i in range(40)], [10, 20], "mu", "push", {}),
    "one_axis": (["checkout", "refund", "search"], None, "task_id", None, {}),
    "one_axis_no_change_wide_limits": (["checkout", "refund", "search"], None, "task_id", None, {"delta": 0.0, "mde": 0.36}),
    "one_axis_no_limits": (["checkout", "refund", "search"], None, "task_id", None, {"delta": 0.0, "mde": [float("nan"), float("nan"), 0.2]}),
    "one_axis_long_names": (LONG_ACROSS, None, "customer_request_category", None, {}),
    "one_axis_forty": (FORTY, None, "scenario", None, {}),
    "one_axis_numbers": ([0, 0.3, 0.55], None, "tool_fail_rate", None, {}),
    "no_change": (["checkout", "refund"], [0, 0.3], "task_id", "tool_fail_rate", {"delta": 0.0}),
}
BROWSERS = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "ms-playwright")


def _configs(form: str) -> list[dict[str, Any]]:
    across, down, x, y, _ = FORMS[form]
    return [{x: v} if y is None else {x: v, y: w} for v in across for w in (down or [None])]


def _changes(form: str, events: int, theme: str = "dark") -> Any:
    options = FORMS[form][4]
    limits = options.get("mde", 0.2)
    cells = []
    for i, config in enumerate(_configs(form)):
        delta = options.get("delta", (0.345, -0.459, 0.0, -0.1)[i % 4])
        word = "worse" if delta > 0.2 else "safer" if delta < -0.2 else "unchanged"
        cells.append(make_cell(config, rate_a=0.5, delta=delta, verdict=word, mde=limits[i] if isinstance(limits, list) else limits))
    made = [make_event(name, cells) for name in ("timeout", "violated")[:events]]
    x, y = FORMS[form][2:4]
    with _look.rule10():
        return build_multi_report(make_multi(made), ReportSpec(title=f"before vs after, {form}", x_axis=x, y_axis=y, theme=theme))


def _rates(form: str, events: int, theme: str = "dark") -> Any:
    names = ["timeout", "violated"][:events]
    rows = [
        {"config_hash": f"{i:016x}", "config": config, "seed": s, "t": 1.0 + s % 5, "horizon": 10.0,
         "outcome": ("timeout", "violated", "completed", "completed")[(s + i) % 4], "replicate_index": s}
        for i, config in enumerate(_configs(form))
        for s in range(8)
    ]
    x, y = FORMS[form][2:4]
    spec = ReportSpec(title=f"one run, {form}", x_axis=x, y_axis=y, theme=theme)
    competing = ["timeout", "violated", "completed"]
    cells = cell_table(pd.DataFrame(rows), names[0], horizon=10.0, method="aj", events=competing)
    with _look.rule10():
        return build_survival_report(cells, spec, events=names, horizon=10.0)


KINDS = {"changes": _changes, "rates": _rates}


def _written(svg: str) -> list[str]:
    return [m.words for m in marks(svg) if m.kind == "text"]


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("events", [1, 2])
@pytest.mark.parametrize("form", list(FORMS))
@pytest.mark.parametrize("kind", list(KINDS))
def test_nothing_is_drawn_outside_the_frame(kind: str, form: str, events: int, theme: str) -> None:
    svg = KINDS[kind](form, events, theme).to_svg()
    assert len(list(marks(svg))) > 5
    assert outside(svg) == []
    assert "nan" not in svg


@pytest.mark.parametrize("events", [1, 2])
@pytest.mark.parametrize("form", list(FORMS))
@pytest.mark.parametrize("kind", list(KINDS))
def test_no_label_is_printed_over_another(kind: str, form: str, events: int) -> None:
    assert words_over_words(KINDS[kind](form, events).to_svg()) == []


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.parametrize("form", ["two_axes", "long_names", "one_axis", "one_axis_long_names", "forty_across", "forty_down", "one_axis_forty"])
def test_every_name_on_the_axes_is_written_whole(kind: str, form: str) -> None:
    """A name is what a person looks a condition up by. (A name past sixty characters is cut in the
    figure and whole in the tables; a long row of numbers may label every second or third one.)"""
    across, down, x, y, _ = FORMS[form]
    written = _written(KINDS[kind](form, 1).to_svg())
    for value in [*across, *(down or [])]:
        if isinstance(value, str):
            assert value in written, (value, written)
    text = " ".join(written)
    assert x in text and (y is None or y in text)


@pytest.mark.parametrize("form", list(FORMS))
def test_the_panels_of_one_figure_are_one_size(form: str) -> None:
    """Two events of one comparison are read against each other, so their columns stand under each other."""
    svg = _changes(form, 2).to_svg()
    cells = [m for m in marks(svg) if m.kind in ("rect", "circle")]
    half = frame(svg)[1] / 2
    upper = sorted({round(m.left, 1) for m in cells if 0 < m.top < half and m.right - m.left < frame(svg)[0]})
    lower = sorted({round(m.left, 1) for m in cells if m.top >= half and m.right - m.left < frame(svg)[0]})
    assert upper == lower


def test_a_bar_past_the_end_of_the_scale_never_leaves_a_forest_plot() -> None:
    """A forest plot whose limits (36.0 points) are wider than its largest change once drew them past both ends."""
    svg = _changes("one_axis_no_change_wide_limits", 1).to_svg()
    assert outside(svg) == []
    ends = [float(w) for w in _written(svg) if re.fullmatch(r"[+-]\d+\.\d", w)]
    assert len(ends) == 2 and ends[0] == -ends[1] and abs(ends[0]) >= 36.0, ends


@pytest.mark.parametrize("kind", list(KINDS))
def test_the_receipt_shows_the_drawing_at_its_own_size_and_never_stretched(kind: str) -> None:
    html = KINDS[kind]("two_axes", 2).to_html()
    rule = re.search(r"\.figure svg\{([^}]*)\}", html)
    assert rule is not None
    said = dict(part.split(":", 1) for part in rule.group(1).split(";") if part)
    assert "width" not in said and "min-width" not in said, said
    assert said["max-width"] == "100%" and said["height"] == "auto", said


def _launch(playwright: Any) -> Any:
    try:
        return playwright.chromium.launch()
    except Exception as exc:
        # A cached headless shell of another Playwright build drives these pages as well.
        shells = sorted(BROWSERS.glob("chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"))
        if shells:
            return playwright.chromium.launch(executable_path=str(shells[-1]))
        pytest.fail(f"Playwright's chromium is not installed ({type(exc).__name__}); install it with: python -m playwright install chromium")


#: The drawing on the page: its box, the page's width, and the marks a reader cannot see: past the
#: drawing's box, or past a box round it that hides what overflows.
_ON_PAGE = """() => {
  const svg = document.querySelector('.figure svg'), box = svg.getBoundingClientRect();
  let left = box.left, right = box.right;
  for (let e = svg.parentElement; e; e = e.parentElement) {
    if (getComputedStyle(e).overflowX === 'visible') continue;
    const r = e.getBoundingClientRect(); left = Math.max(left, r.left); right = Math.min(right, r.right);
  }
  right = Math.min(right, document.documentElement.clientWidth);
  const lost = [...svg.querySelectorAll('text, rect, line, circle')].filter(e => {
    const r = e.getBoundingClientRect();
    return (r.width || r.height) && (r.left < left - 1 || r.right > right + 1 || r.top < box.top - 1 || r.bottom > box.bottom + 1);
  }).map(e => e.tagName + ' ' + e.textContent);
  return {width: box.width, height: box.height, own: svg.viewBox.baseVal.width, tall: svg.viewBox.baseVal.height, lost};
}"""


@pytest.mark.slow
@pytest.mark.parametrize("kind", list(KINDS))
def test_every_mark_is_seen_in_a_browser_at_a_laptops_width_and_a_phones(kind: str, tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            for form in FORMS:
                page_file = tmp_path / f"{kind}-{form}.html"
                page_file.write_text(KINDS[kind](form, 2).to_html(), encoding="utf-8")
                for width in (1280, 390):
                    page = browser.new_page(viewport={"width": width, "height": 844})
                    page.goto(page_file.as_uri())
                    seen = page.evaluate(_ON_PAGE)
                    page.close()
                    assert seen["lost"] == [], (form, width, seen["lost"][:5])
                    assert seen["width"] <= seen["own"] + 0.5, (form, width, seen)
                    if seen["own"] < width - 200:
                        assert abs(seen["width"] - seen["own"]) < 0.5, (form, width, seen)
                    assert abs(seen["height"] / seen["width"] - seen["tall"] / seen["own"]) < 0.02, (form, width, seen)
        finally:
            browser.close()
