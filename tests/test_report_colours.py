"""The colours of the report's picture say what its words say: green is better, red is worse, and an
outcome nothing judges is orange where it rose and blue where it fell.

**The defect.** A change was painted by whether the event's share rose, red, or fell, green. For an
event declared a failure that is the verdict. For one declared a success it is the opposite: the
condition the words call ``safer`` was red and the one they call ``worse`` was green. A report of one
run painted every event's share toward red, so a success at 97% was the reddest cell of the page.

An event declared neither a failure nor a success, or compared between runs that declare nothing, is
``higher`` or ``lower`` in every word, and was red where it rose and green where it fell.

**What is pinned.** A success and the failure that is its complement give every condition one colour,
in the grid and in the forest, in both themes; the legend's swatches are the cells' colours; the files
``report`` writes and the picture ``serve`` shows agree; and one run's share of a success runs from
neutral to green. An event declared neither has the dashboard's own two colours, its rise's and its
fall's, and one run's share of it runs from neutral to the blue. Where the test calls it ``higher`` or
``lower``, the word gives the side, whichever way the share went. The legend has each side a condition
is painted in, whichever way its share moved. A kind given with ``--event NAME:success`` counts in a
report of one run as it does in a comparison.

**What did not move.** ``fixtures/report-colours`` holds the pictures as they were drawn before the
colours followed the verdict, and in them the panel of an event declared neither as it was drawn when
it took the two colours that judge nothing: its fills alone changed. The panel of a failure, and that
of an event declared neither, are those bytes. A success's panel differs from them in the fills of its conditions and swatches alone, and not
in those of a condition at 0% or at 100% in both runs, one with no change, or a missing one.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from io import StringIO
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pandas as pd
import pytest
from test_m7_multi import make_cell, make_event, make_multi

from poisson_prove import _look, _render_charts, cli, core
from poisson_prove.episode import Episode
from poisson_prove.report import ReportSpec, build_multi_report, build_survival_report
from poisson_prove.store import Declaration, EpisodeRecord, RunManifest, Store
from poisson_prove.survival import cell_table

KEPT = Path(__file__).parent / "fixtures" / "report-colours"
GREEN, RED = "#3ECF8E", "#FF4D4D"
#: The dashboard's colours of a rise and of a fall.
ROSE = {"dark": "#E0703F", "light": "#C4511F"}
FELL = {"dark": "#4F94E8", "light": "#2A6FC4"}
NEUTRAL = {"dark": "#1F1F22", "light": "#EDEDEA"}
SATURATED = {"dark": "#2A2A2E", "light": "#E3E3DF"}
THEMES = ("dark", "light")
SHAPES = ("grid", "forest")

SUCCESS, FAILURE, NEITHER = "resolved", "unresolved", "handed_off"
DECLARED = Declaration(outcomes=(SUCCESS, FAILURE, NEITHER), failures=(FAILURE,), successes=(SUCCESS,))

#: condition -> (the success's share before, its change, whether the change is flagged). The largest
#: change each way is the end of the colour scale, 0.4.
CHANGES: dict[str, tuple[float, float, bool]] = {
    "much_better": (0.5, 0.4, True),
    "much_worse": (0.5, -0.4, True),
    "better": (0.5, 0.25, True),
    "worse": (0.5, -0.25, True),
    "maybe_better": (0.5, 0.25, False),
    "maybe_worse": (0.5, -0.25, False),
    "the_same": (0.5, 0.0, False),
    "never": (0.0, 0.0, False),
    "always": (1.0, 0.0, False),
}
BETTER = ("much_better", "better", "maybe_better")
WORSE = ("much_worse", "worse", "maybe_worse")
STILL = ("the_same", "never", "always")


def _config(shape: str, name: str) -> dict[str, Any]:
    """A condition on one axis, or on two with half of the second axis's places empty."""
    if shape == "forest":
        return {"task": name}
    return {"task": name, "model": "large" if name in BETTER else "small"}


def _word(kind: str | None, delta: float, flagged: bool) -> str:
    if not flagged:
        return "unchanged"
    if kind is None:
        return "higher" if delta > 0 else "lower"
    return "safer" if (delta > 0) == (kind == "success") else "worse"


def _event(shape: str, event: str, kind: str | None) -> Any:
    """``event``'s conditions: the success's own shares, or, for the others, what is left of them."""
    cells = []
    for name, (before, change, flagged) in CHANGES.items():
        rate, delta = (before, change) if event == SUCCESS else (1.0 - before, -change)
        cells.append(make_cell(_config(shape, name), rate_a=rate, delta=delta, verdict=_word(kind, delta, flagged)))
    return make_event(event, cells, kind=kind)


def comparison(shape: str, theme: str) -> str:
    """The picture of one comparison of three events: a success, its complement, and the
    complement again under a name declared neither."""
    events = [_event(shape, SUCCESS, "success"), _event(shape, FAILURE, "failure"), _event(shape, NEITHER, None)]
    spec = ReportSpec(title="before vs after", x_axis="task", y_axis="model" if shape == "grid" else None, theme=theme)
    with _look.rule10():
        return build_multi_report(make_multi(events), spec).to_svg()


#: condition -> how many of its 40 conversations ended resolved. Of the others, up to eight were
#: handed off and the rest ended unresolved.
RESOLVED = {"none": 0, "a_few": 10, "half": 20, "most": 30, "all": 40}


def _manifest(run_id: str) -> RunManifest:
    return RunManifest(
        run_id=run_id, target_id="agent", t_unit="steps", run_salt=f"salt-{run_id}",
        axis_types={"task": "categorical"}, backend="local", environment={}, declared=DECLARED,
    )


def one_run(theme: str) -> str:
    """The picture of one run's shares: the same three events."""
    rows = [
        {"config_hash": f"c{i}", "config": {"task": name}, "outcome": outcome, "t": 1, "horizon": 10,
         "replicate_index": k, "seed": 100 * i + k, "error": None}
        for i, (name, good) in enumerate(RESOLVED.items())
        for k in range(40)
        for outcome in [SUCCESS if k < good else NEITHER if k < good + 8 else FAILURE]
    ]
    events = [SUCCESS, FAILURE, NEITHER]
    table = cell_table(pd.DataFrame(rows), SUCCESS, horizon=10.0, method="aj", events=events)
    with _look.rule10():
        return build_survival_report(
            table, ReportSpec(title="one run", x_axis="task", theme=theme),
            events=events, horizon=10.0, manifest=_manifest("one"),
        ).to_svg()


PICTURES = {
    **{f"comparison-{shape}-{theme}": (comparison, (shape, theme)) for shape in SHAPES for theme in THEMES},
    **{f"one-run-{theme}": (one_run, (theme,)) for theme in THEMES},
}


# ---------- reading a picture ----------


def _local(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _panel(svg: str, event: str) -> ET.Element:
    (panel,) = [g for g in ET.fromstring(svg).iter() if g.get("data-panel") == event]
    return panel


def _fills(svg: str, event: str) -> list[str]:
    """The colour of every present condition of a panel, in the order drawn: the grid's cell, or
    the point of the forest's row."""
    found = []
    for e in _panel(svg, event).iter():
        if e.get("data-cell") in (None, "absent"):
            continue
        marks = [e] if _local(e) == "rect" else [m for m in e.iter() if m.get("data-point")]
        found += [str(m.get("fill")) for m in marks]
    return found


def _fill_of(shape: str, theme: str, event: str) -> dict[str, str]:
    """condition -> its colour. The conditions are drawn in the order of the axes' values."""
    names = sorted(CHANGES)
    if shape == "grid":
        names = [n for n in names if n in BETTER] + [n for n in names if n not in BETTER]
    fills = _fills(comparison(shape, theme), event)
    assert len(fills) == len(names)
    return dict(zip(names, fills, strict=True))


def _swatches(svg: str, event: str) -> list[tuple[str, str]]:
    """The legend's (colour, label) pairs, in order; a swatch with no label has an empty one."""
    found: list[tuple[str, str]] = []
    for e in _panel(svg, event).iter():
        if _local(e) == "rect" and (e.get("width"), e.get("height")) == ("40", "10") and e.get("data-cell") is None:
            found.append((str(e.get("fill")), ""))
        elif found and _local(e) == "text" and not found[-1][1] and e.get("y") == str(_swatch_y(svg, event) + 22):
            found[-1] = (found[-1][0], str(e.text))
    return found


def _swatch_y(svg: str, event: str) -> int:
    ys = {int(str(e.get("y"))) for e in _panel(svg, event).iter()
          if _local(e) == "rect" and (e.get("width"), e.get("height")) == ("40", "10") and e.get("data-cell") is None}
    assert len(ys) == 1, ys
    return ys.pop()


def _side(fill: str, theme: str) -> str:
    """Which side of the scale a colour is on. Neutral has as much red as green."""
    if fill == NEUTRAL[theme]:
        return "neutral"
    return "green" if int(fill[3:5], 16) > int(fill[1:3], 16) else "red"


def _hue(fill: str, theme: str) -> str:
    """Which of the two colours that judge nothing a fill is made of: orange has the most red, and blue
    the most blue. The report's red has as much blue as green, and its green the most green."""
    red, green, blue = (int(fill[i:i + 2], 16) - int(NEUTRAL[theme][i:i + 2], 16) for i in (1, 3, 5))
    if fill == NEUTRAL[theme]:
        return "neutral"
    if red > green > blue:
        return "orange"
    return "blue" if blue > green > red else f"neither ({fill})"


def _from_neutral(fill: str, theme: str) -> int:
    return sum(abs(int(fill[i:i + 2], 16) - int(NEUTRAL[theme][i:i + 2], 16)) for i in (1, 3, 5))


# ---------- a comparison ----------


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("shape", SHAPES)
def test_a_success_and_its_complement_give_every_condition_one_colour(shape: str, theme: str) -> None:
    assert _fill_of(shape, theme, SUCCESS) == _fill_of(shape, theme, FAILURE)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("event", [SUCCESS, FAILURE])
def test_better_is_green_and_worse_is_red(event: str, shape: str, theme: str) -> None:
    fills = _fill_of(shape, theme, event)
    assert (fills["much_better"], fills["much_worse"]) == (GREEN, RED)
    assert {n: _side(fills[n], theme) for n in (*BETTER, *WORSE)} == {
        **{n: "green" for n in BETTER}, **{n: "red" for n in WORSE}
    }


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("shape", SHAPES)
def test_a_change_of_a_success_that_is_not_flagged_is_the_paler_shade_of_its_side(shape: str, theme: str) -> None:
    fills = _fill_of(shape, theme, SUCCESS)
    for flagged, unflagged, side in (("better", "maybe_better", "green"), ("worse", "maybe_worse", "red")):
        assert _side(fills[flagged], theme) == _side(fills[unflagged], theme) == side
        assert 0 < _from_neutral(fills[unflagged], theme) < _from_neutral(fills[flagged], theme)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("event", [SUCCESS, FAILURE])
def test_the_legend_s_ends_are_the_colours_of_the_conditions_that_changed_as_much(event: str, theme: str) -> None:
    """The label of a fall stands under the colour of a condition that fell by it: red for a
    success, green for a failure."""
    legend = _swatches(comparison("grid", theme), event)
    fills = _fill_of("grid", theme, event)
    fell, rose = ("much_worse", "much_better") if event == SUCCESS else ("much_better", "much_worse")
    assert legend[0] == (fills[fell], "-0.400") == (RED if event == SUCCESS else GREEN, "-0.400")
    assert legend[2] == (NEUTRAL[theme], "0.000")
    assert legend[4] == (fills[rose], "+0.400") == (GREEN if event == SUCCESS else RED, "+0.400")
    assert [_side(fill, theme) for fill, _ in (legend[1], legend[3])] == [_side(fills[n], theme) for n in (fell, rose)]


#: Conditions the test calls better or worse on when each episode ended: the change of the share says
#: another thing, or nothing. name -> (the event's share in each run, its change, the verdict).
BY_WHEN = {
    "worse_and_fell": (0.9, -0.1, "worse"),
    "worse_and_still": (0.5, 0.0, "worse"),
    "worse_and_all": (1.0, 0.0, "worse"),
    "safer_and_rose": (0.5, 0.1, "safer"),
    "safer_and_none": (0.0, 0.0, "safer"),
    "far": (0.5, 0.4, "worse"),
    "all": (1.0, 0.0, "unchanged"),
    "still": (0.5, 0.0, "unchanged"),
}


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("kind", ["failure", "success"])
def test_a_condition_the_words_call_worse_is_never_the_colour_of_better(kind: str, shape: str, theme: str) -> None:
    cells = [
        make_cell({"task": name}, rate_a=rate, delta=change, verdict=verdict)
        for name, (rate, change, verdict) in BY_WHEN.items()
    ]
    event = FAILURE if kind == "failure" else SUCCESS
    spec = ReportSpec(title="before vs after", x_axis="task", theme=theme, forest="always" if shape == "forest" else "never")
    with _look.rule10():
        svg = build_multi_report(make_multi([make_event(event, cells, kind=kind)]), spec).to_svg()
    fills = dict(zip(sorted(BY_WHEN), _fills(svg, event), strict=True))
    sides = {name: _side(fill, theme) for name, fill in fills.items() if BY_WHEN[name][2] != "unchanged"}
    assert sides == {name: "red" if BY_WHEN[name][2] == "worse" else "green" for name in sides}
    # The strength is the size of the change; with no change it is the palest step of its side.
    assert fills["worse_and_still"] == fills["worse_and_all"] == _palest(RED, theme)
    assert fills["safer_and_none"] == _palest(GREEN, theme)
    assert fills["far"] == RED and 0 < _from_neutral(fills["worse_and_fell"], theme) < _from_neutral(RED, theme)
    # With no verdict to give a side, each keeps its grey.
    assert (fills["all"], fills["still"]) == (SATURATED[theme], NEUTRAL[theme])


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("shape", SHAPES)
def test_a_condition_the_words_call_higher_is_never_the_colour_of_lower(shape: str, theme: str) -> None:
    """An event declared neither has no better way, and its words are ``higher`` and ``lower``. A test
    that reads when each episode ended can say either of a share that went the other way or stayed."""
    words = {"worse": "higher", "safer": "lower", "unchanged": "unchanged"}
    cells = [
        make_cell({"task": name}, rate_a=rate, delta=change, verdict=words[verdict])
        for name, (rate, change, verdict) in BY_WHEN.items()
    ]
    spec = ReportSpec(title="before vs after", x_axis="task", theme=theme, forest="always" if shape == "forest" else "never")
    with _look.rule10():
        svg = build_multi_report(make_multi([make_event(NEITHER, cells, kind=None)]), spec).to_svg()
    fills = dict(zip(sorted(BY_WHEN), _fills(svg, NEITHER), strict=True))
    hues = {name: _hue(fill, theme) for name, fill in fills.items() if BY_WHEN[name][2] != "unchanged"}
    assert hues == {name: "orange" if BY_WHEN[name][2] == "worse" else "blue" for name in hues}
    # The strength is the size of the change; with no change it is the palest step of its side.
    assert fills["worse_and_still"] == fills["worse_and_all"] == _palest(ROSE[theme], theme)
    assert fills["safer_and_none"] == _palest(FELL[theme], theme)
    assert fills["far"] == ROSE[theme]
    assert 0 < _from_neutral(fills["worse_and_fell"], theme) < _from_neutral(ROSE[theme], theme)
    # With no change called, each keeps the colour of its share.
    assert (fills["all"], fills["still"]) == (SATURATED[theme], NEUTRAL[theme])
    legend = _swatches(svg, NEITHER)
    if shape == "forest":
        assert legend == [
            (FELL[theme], "lower"), (ROSE[theme], "higher"), (NEUTRAL[theme], "same"), (SATURATED[theme], "both 0% / both 100%"),
        ]
    else:
        assert [_hue(fill, theme) for fill, _ in legend[:5]] == ["blue", "blue", "neutral", "orange", "orange"]


def _palest(side: str, theme: str) -> str:
    """A quarter of the way from neutral to the colour of ``side``."""
    ends = [(int(NEUTRAL[theme][i:i + 2], 16), int(side[i:i + 2], 16)) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(low + (high - low) / 4):02X}" for low, high in ends)


# ---------- an event declared neither ----------


def test_the_two_colours_that_judge_nothing_are_the_dashboard_s() -> None:
    for theme, tokens in (("light", _render_charts.LIGHT), ("dark", _render_charts.DARK)):
        assert (tokens["rise"].upper(), tokens["fall"].upper()) == (ROSE[theme], FELL[theme])


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("shape", SHAPES)
def test_an_event_declared_neither_is_orange_where_it_rose_and_blue_where_it_fell(shape: str, theme: str) -> None:
    """Its share moved the other way from the success's, in every condition."""
    fills = _fill_of(shape, theme, NEITHER)
    assert (fills["much_worse"], fills["much_better"]) == (ROSE[theme], FELL[theme])
    assert {n: _hue(fills[n], theme) for n in (*BETTER, *WORSE)} == {
        **{n: "blue" for n in BETTER}, **{n: "orange" for n in WORSE}
    }
    for flagged, unflagged in (("better", "maybe_better"), ("worse", "maybe_worse")):
        assert 0 < _from_neutral(fills[unflagged], theme) < _from_neutral(fills[flagged], theme)
    if shape == "grid":
        legend = _swatches(comparison(shape, theme), NEITHER)
        assert [_hue(fill, theme) for fill, _ in legend[:5]] == ["blue", "blue", "neutral", "orange", "orange"]
        assert (legend[0], legend[4]) == ((FELL[theme], "-0.400"), (ROSE[theme], "+0.400"))


@pytest.mark.parametrize("theme", THEMES)
def test_one_run_s_share_of_an_event_declared_neither_runs_from_neutral_to_the_blue(theme: str) -> None:
    svg = one_run(theme)
    a_few, everyone, half, most, none = _fills(svg, NEITHER)
    # Eight of forty were handed off wherever that many did not end resolved.
    assert a_few == half == most == none and everyone == NEUTRAL[theme]
    assert _hue(none, theme) == "blue"
    legend = [fill for fill, _ in _swatches(svg, NEITHER)]
    assert (legend[0], legend[-1]) == (NEUTRAL[theme], FELL[theme])
    away = [_from_neutral(fill, theme) for fill in legend]
    assert away == sorted(set(away)) and {_hue(fill, theme) for fill in legend[1:]} == {"blue"}


# ---------- the legend ----------


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize(
    ("kind", "names", "sides"),
    [
        ("failure", ("worse_and_fell", "still"), ["neutral", "red", "red"]),
        ("success", ("worse_and_fell", "still"), ["red", "red", "neutral"]),
        ("success", ("safer_and_rose", "worse_and_still"), ["red", "red", "neutral", "green", "green"]),
        ("failure", ("safer_and_rose", "worse_and_still"), ["green", "green", "neutral", "red", "red"]),
        ("failure", ("all", "still"), ["neutral", "saturated"]),
    ],
)
def test_the_legend_has_each_side_a_condition_is_painted_in(
    kind: str, names: tuple[str, ...], sides: list[str], theme: str
) -> None:
    """A test that reads when each episode ended can call a condition worse whose share fell. It is red,
    and the legend under it had no red."""
    cells = [make_cell({"task": n}, rate_a=BY_WHEN[n][0], delta=BY_WHEN[n][1], verdict=BY_WHEN[n][2]) for n in names]
    spec = ReportSpec(title="before vs after", x_axis="task", theme=theme, forest="never")
    with _look.rule10():
        svg = build_multi_report(make_multi([make_event(FAILURE, cells, kind=kind)]), spec).to_svg()
    legend = [fill for fill, _ in _swatches(svg, FAILURE)]
    assert ["saturated" if f == SATURATED[theme] else _side(f, theme) for f in legend] == sides
    painted = {_side(fill, theme) for fill in _fills(svg, FAILURE) if fill != SATURATED[theme]} - {"neutral"}
    assert painted == set(sides) - {"neutral", "saturated"}


# ---------- what the commands write and serve ----------

#: task -> (resolved of 200 before, resolved of 200 after).
STORED = {"billing_bug": (100, 160), "cancel": (150, 60)}


def _store_run(store: Store, run_id: str, side: int) -> None:
    store.create_run(_manifest(run_id))
    store.append(run_id, [
        EpisodeRecord.from_episode(
            Episode(outcome=SUCCESS if k < counts[side] else FAILURE, t=1, horizon=10), run_id=run_id,
            config={"task": task}, seed=1000 * i + k, replicate_index=k, wall_time=0.0,
        )
        for i, (task, counts) in enumerate(STORED.items()) for k in range(200)
    ])
    store.mark_complete(run_id)


@pytest.fixture(scope="module")
def stored(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("colours") / "runs"
    store = Store(root)
    _store_run(store, "before", 0)
    _store_run(store, "after", 1)
    return root


def _cli(root: Path, *argv: str) -> str:
    out, err = StringIO(), StringIO()
    code = cli.main(["--store", str(root), *argv], stdout=out, stderr=err, stdin=StringIO())
    assert code == 0, err.getvalue()
    return out.getvalue()


def _figure(page: str) -> str:
    (figure,) = re.findall(r"<svg .*?</svg>", page, re.S)
    return str(figure)


@pytest.mark.parametrize("forest", ["never", "always"])
def test_the_files_of_a_report_and_the_served_picture_paint_a_success_by_its_verdict(
    forest: str, stored: Path, tmp_path: Path
) -> None:
    pair = ("before", "after", "--x", "task", "--method", "fisher_bh", "--forest", forest)
    _cli(stored, "report", *pair, "--out", str(tmp_path / "out"))
    served = json.loads(_cli(stored, "serve", *pair, "--json"))
    pictures = {
        "heatmap.svg": ((tmp_path / "out" / "heatmap.svg").read_text(encoding="utf-8"), "dark"),
        "receipt.html": (_figure((tmp_path / "out" / "receipt.html").read_text(encoding="utf-8")), "light"),
        "serve": (served["heatmap_svg"], "dark"),
    }
    words = {p["event"]: [c["verdict"] for c in p["cells"]] for p in served["panels"]}
    assert words == {SUCCESS: ["safer", "worse"], FAILURE: ["safer", "worse"]}
    sides = {
        (name, event): [_side(fill, theme) for fill in _fills(svg, event)]
        for name, (svg, theme) in pictures.items() for event in (SUCCESS, FAILURE)
    }
    assert sides == dict.fromkeys(sides, ["green", "red"])


def _timed(store: Store, run_id: str, failed: tuple[int, int], ok: tuple[int, int]) -> None:
    """``x`` with ``failed`` and ``ok`` episodes, each (how many, when), and ``y`` the same in every run."""
    store.create_run(_manifest(run_id))
    store.append(run_id, [
        EpisodeRecord.from_episode(
            Episode(outcome=outcome, t=t, horizon=10), run_id=run_id, config={"task": task}, seed=1000 * i + k,
            replicate_index=k, wall_time=0.0,
        )
        for i, (task, parts) in enumerate({"x": (failed, ok), "y": ((50, 5), (50, 5))}.items())
        for k, (outcome, t) in enumerate(
            (outcome, t) for outcome, (n, t) in zip((FAILURE, SUCCESS), parts, strict=True) for _ in range(n)
        )
    ])
    store.mark_complete(run_id)


def test_a_failure_that_came_sooner_and_no_oftener_is_red_in_the_report_and_the_page(tmp_path: Path) -> None:
    """90 failed at the last step, then 80 at the first: the log-rank test calls it worse, and the
    share fell."""
    store = Store(tmp_path / "runs")
    _timed(store, "before", (90, 10), (10, 10))
    _timed(store, "after", (80, 1), (20, 1))
    pair = ("before", "after", "--x", "task", "--method", "logrank_bh", "--event", FAILURE)
    _cli(tmp_path / "runs", "report", *pair, "--out", str(tmp_path / "out"))
    served = json.loads(_cli(tmp_path / "runs", "serve", *pair, "--json"))
    assert [c["verdict"] for c in served["panels"][0]["cells"]] == ["worse", "unchanged"], served["panels"]
    for svg, theme in (
        ((tmp_path / "out" / "heatmap.svg").read_text(encoding="utf-8"), "dark"),
        (_figure((tmp_path / "out" / "receipt.html").read_text(encoding="utf-8")), "light"),
        (served["heatmap_svg"], "dark"),
    ):
        assert [_side(fill, theme) for fill in _fills(svg, FAILURE)] == ["red", "neutral"]
    # As a grid, which has a legend: the red it shows is in it.
    _cli(tmp_path / "runs", "report", *pair, "--forest", "never", "--out", str(tmp_path / "grid"))
    grid = (tmp_path / "grid" / "heatmap.svg").read_text(encoding="utf-8")
    served = json.loads(_cli(tmp_path / "runs", "serve", *pair, "--forest", "never", "--json"))
    for svg in (grid, served["heatmap_svg"]):
        assert [_side(fill, "dark") for fill, _ in _swatches(svg, FAILURE)] == ["neutral", "red", "red"]


@pytest.mark.parametrize("before, after", [
    (((90, 10), (10, 10)), ((80, 1), (20, 1))),
    (((100, 10), (0, 10)), ((100, 1), (0, 1))),
], ids=["the share fell", "every episode, sooner"])
def test_an_event_declared_neither_that_came_sooner_is_orange_in_the_report_and_the_page(
    before: Any, after: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The log-rank test calls it higher, though no more episodes ended in it. Under the picture of one
    axis the key says ``higher``, which is true of it, and not that it rose."""
    declared = _manifest
    monkeypatch.setitem(globals(), "_manifest", lambda run_id: replace(declared(run_id), declared=KINDLESS))
    store = Store(tmp_path / "runs")
    _timed(store, "before", *before)
    _timed(store, "after", *after)
    for forest in ("never", "always"):
        pair = ("before", "after", "--x", "task", "--method", "logrank_bh", "--event", FAILURE, "--forest", forest)
        _cli(tmp_path / "runs", "report", *pair, "--out", str(tmp_path / forest))
        served = json.loads(_cli(tmp_path / "runs", "serve", *pair, "--json"))
        assert [c["verdict"] for c in served["panels"][0]["cells"]] == ["higher", "unchanged"], served["panels"]
        for svg, theme in (
            ((tmp_path / forest / "heatmap.svg").read_text(encoding="utf-8"), "dark"),
            (_figure((tmp_path / forest / "receipt.html").read_text(encoding="utf-8")), "light"),
            (served["heatmap_svg"], "dark"),
        ):
            assert [_hue(fill, theme) for fill in _fills(svg, FAILURE)] == ["orange", "neutral"]
            legend = _swatches(svg, FAILURE)
            if forest == "always":
                assert legend == [(ROSE[theme], "higher"), (NEUTRAL[theme], "same")]
            else:
                assert [_hue(fill, theme) for fill, _ in legend] == ["neutral", "orange", "orange"]


# ---------- a report of one run ----------


@pytest.mark.parametrize("theme", THEMES)
def test_one_run_s_share_of_a_success_runs_from_neutral_to_green(theme: str) -> None:
    svg = one_run(theme)
    a_few, everyone, half, most, none = _fills(svg, SUCCESS)
    assert (none, everyone) == (NEUTRAL[theme], GREEN)
    assert {_side(fill, theme) for fill in (a_few, half, most)} == {"green"}
    away = [_from_neutral(fill, theme) for fill in (none, a_few, half, most, everyone)]
    assert away == sorted(set(away))
    assert [fill for fill, _ in _swatches(svg, SUCCESS)] == [none, a_few, half, most, everyone]


def test_the_files_of_a_report_of_one_run_paint_a_success_toward_green(stored: Path, tmp_path: Path) -> None:
    _cli(stored, "report", "after", "--x", "task", "--out", str(tmp_path / "out"))
    for svg, theme in (
        ((tmp_path / "out" / "heatmap.svg").read_text(encoding="utf-8"), "dark"),
        (_figure((tmp_path / "out" / "receipt.html").read_text(encoding="utf-8")), "light"),
    ):
        assert {_side(fill, theme) for fill in _fills(svg, SUCCESS)} == {"green"}
        assert {_side(fill, theme) for fill in _fills(svg, FAILURE)} == {"red"}


KINDLESS = Declaration(outcomes=(SUCCESS, FAILURE))


@pytest.fixture
def undeclared(tmp_path: Path) -> Path:
    """Two runs that list their outcomes and declare none of them a failure or a success."""
    store = Store(tmp_path / "undeclared")
    for side, run_id in enumerate(("before", "after")):
        store.create_run(replace(_manifest(run_id), declared=KINDLESS))
        store.append(run_id, [
            EpisodeRecord.from_episode(
                Episode(outcome=SUCCESS if k < counts[side] else FAILURE, t=1, horizon=10), run_id=run_id,
                config={"task": task}, seed=1000 * i + k, replicate_index=k, wall_time=0.0,
            )
            for i, (task, counts) in enumerate(STORED.items()) for k in range(200)
        ])
        store.mark_complete(run_id)
    return tmp_path / "undeclared"


def test_runs_that_declare_nothing_are_painted_in_the_two_colours_that_judge_nothing(
    undeclared: Path, tmp_path: Path
) -> None:
    pair = ("before", "after", "--x", "task", "--method", "fisher_bh", "--event", SUCCESS)
    _cli(undeclared, "report", *pair, "--out", str(tmp_path / "out"))
    served = json.loads(_cli(undeclared, "serve", *pair, "--json"))
    for svg, theme in (
        ((tmp_path / "out" / "heatmap.svg").read_text(encoding="utf-8"), "dark"),
        (_figure((tmp_path / "out" / "receipt.html").read_text(encoding="utf-8")), "light"),
        (served["heatmap_svg"], "dark"),
    ):
        assert [_hue(fill, theme) for fill in _fills(svg, SUCCESS)] == ["orange", "blue"]


@pytest.mark.parametrize(("given", "side"), [(":success", "green"), (":failure", "red"), ("", "blue")])
def test_a_kind_given_with_the_event_counts_in_a_report_of_one_run(
    given: str, side: str, undeclared: Path, tmp_path: Path
) -> None:
    _cli(undeclared, "report", "after", "--x", "task", "--event", f"{SUCCESS}{given}", "--out", str(tmp_path / "out"))
    for svg, theme in (
        ((tmp_path / "out" / "heatmap.svg").read_text(encoding="utf-8"), "dark"),
        (_figure((tmp_path / "out" / "receipt.html").read_text(encoding="utf-8")), "light"),
    ):
        shown = _hue if side == "blue" else _side
        assert {shown(fill, theme) for fill in _fills(svg, SUCCESS)} == {side}
    detail = core.run(core.open_store(undeclared), "after", events=[f"{SUCCESS}{given}"])
    assert detail.kinds == ({SUCCESS: given[1:]} if given else {})
    assert "kinds" not in detail.to_json()


def test_a_kind_the_run_contradicts_is_refused_as_a_comparison_refuses_it(stored: Path, tmp_path: Path) -> None:
    """The run declares it a success."""
    said = {}
    for name, argv in {
        "one run": ("report", "after", "--x", "task", "--out", str(tmp_path / "one")),
        "a comparison": ("report", "before", "after", "--x", "task", "--out", str(tmp_path / "two")),
    }.items():
        out, err = StringIO(), StringIO()
        code = cli.main(["--store", str(stored), *argv, "--event", f"{SUCCESS}:failure"], stdout=out, stderr=err, stdin=StringIO())
        said[name] = (code, out.getvalue(), err.getvalue())
    assert said["one run"] == said["a comparison"]
    assert said["one run"][0] == 1 and f'"{SUCCESS}" was given as a failure, and a run declares it a success' in said["one run"][2]
    assert not list((tmp_path / "one").glob("*"))


# ---------- what did not move ----------


def _kept(name: str) -> str:
    return (KEPT / f"{name}.svg").read_text(encoding="utf-8")


#: The key under the picture of one axis, which it has from 0.8.0: a swatch, and the word under it.
FOREST_KEY = re.compile(
    r'<rect x="(\d+)" y="\d+" width="40" height="10" fill="[^"]*"/>\n'
    r'<text x="\1" y="\d+" fill="[^"]*">(better|worse|lower|higher|same|both 0% / both 100%)</text>\n'
)


def _drawn(name: str) -> str:
    """The picture as it is drawn now, without the key the kept one of one axis had not."""
    draw, given = PICTURES[name]
    svg = draw(*given)
    if name.startswith("comparison-forest"):
        assert FOREST_KEY.search(_kept(name)) is None and FOREST_KEY.search(svg)
        svg = FOREST_KEY.sub("", svg)
    return svg


def _split(svg: str) -> dict[str, str]:
    """The picture's text, cut at its panels: what stands before the first, and each panel."""
    head, *panels = re.split(r'(?=<g data-panel=")', svg)
    return {"": head, **{re.findall(r'data-panel="([^"]+)"', p)[0]: p for p in panels}}


@pytest.mark.parametrize("name", PICTURES)
def test_a_failure_and_an_event_declared_neither_are_painted_as_they_were(name: str) -> None:
    now, kept = _split(_drawn(name)), _split(_kept(name))
    assert list(now) == list(kept) and set(now) == {"", SUCCESS, FAILURE, NEITHER}
    for part in ("", FAILURE, NEITHER):
        assert now[part] == kept[part], part


@pytest.mark.parametrize("name", PICTURES)
def test_nothing_of_a_success_moved_but_the_fills_of_its_conditions_and_swatches(name: str) -> None:
    """Every word, number, mark, place and size of the panel is the kept one."""
    painted = re.compile(
        r'(<rect [^>]*width="40" height="10" fill="|<rect [^>]*?fill="(?=[^"]*" data-cell="(?!absent))'
        r'|<circle [^>]*?fill=")[^"]*'
    )
    now, kept = (painted.sub(r"\1", _split(svg)[SUCCESS]) for svg in (_drawn(name), _kept(name)))
    assert now == kept


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("event", [SUCCESS, FAILURE, NEITHER])
def test_a_condition_with_nothing_to_judge_keeps_its_grey(event: str, shape: str, theme: str) -> None:
    fills = _fill_of(shape, theme, event)
    assert [fills[n] for n in STILL] == [NEUTRAL[theme], SATURATED[theme], SATURATED[theme]]
