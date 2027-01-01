"""The plain register: the sentences the serve page opens with, built once over the payload's own
objects and carried in it as ``summary``, so that ``serve``, the dashboard and any later surface say
the same words from one source.

**It states, it does not decide.** Counts, changes, how sure, and how large a change the run would
catch. No sentence recommends, and no word here is a verdict. **It computes nothing**: every number
in a sentence is a ``text`` value, a ``config_text`` value or an integer field of the payload,
carried verbatim; the two thresholds are the only constants.

"How sure" attaches to a cell's ``q`` -- the BH-adjusted p-value its verdict was decided on --
and never to ``p``: very sure below 0.001, sure below 0.01, fairly sure below 0.05, and above that
no label, with the value printed. "Too small to tell" attaches to the event's ``mde_unchanged`` --
the detection limit over the cells the run did not call a change -- at 50 points or more, and
qualifies the absence of a finding, never a finding.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from poisson_prove import _facts, _look
from poisson_prove._level import below

# The two constants are public (docs/python.md); ``build_summary`` is what the serve page calls, and
# private.
__all__ = ["CONFIDENCE_THRESHOLDS", "TOO_SMALL_TO_TELL"]

#: (upper bound, label): a cell's ``q`` strictly below the bound takes the label, first match wins.
CONFIDENCE_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (0.001, "very sure"),
    (0.01, "sure"),
    (0.05, "fairly sure"),
)
#: The detection limit, as a fraction, at or above which the absence of a finding is labelled.
TOO_SMALL_TO_TELL: float = 0.50
_TOO_SMALL_LABEL = "too small to tell"
_LABELS_START = str(CONFIDENCE_THRESHOLDS[-1][0])
_POINTER = (
    "Every number above is below with the statistics it came from: the omnibus, the honesty "
    "block and its bound, the per-condition table, the intervals, and what this comparison could "
    "not establish."
)
_NO_LIMIT = (
    "Every condition moved significantly, so there is no condition left to state a detection "
    "limit from."
)


def _confidence(q: float) -> str | None:
    for bound, label in CONFIDENCE_THRESHOLDS:
        if below(q, bound):
            return label
    return None


def _counts(panel: Mapping[str, Any], q: str) -> str:
    """The event's counts: worse and safer when its kind is known, else what rose and what fell;
    the rest were not flagged. Where some of the flagged do not count for the verdict, how many
    do is said after them."""
    conditions = _look.noun(panel["n_present"], "condition")
    were = "was" if panel["n_unchanged"] == 1 else "were"
    if panel.get("kind") is None:
        line = (
            f"{panel['event']}: rose in {panel['n_higher']} of {panel['n_present']} {conditions}, "
            f"fell in {panel['n_lower']}, and {panel['n_unchanged']} {were} not flagged "
            f"at q = {q}."
        )
    else:
        line = (
            f"{panel['event']}: {panel['n_worse']} of {panel['n_present']} {conditions} got worse, "
            f"{panel['n_safer']} got safer, and {panel['n_unchanged']} {were} not flagged "
            f"at q = {q}."
        )
    flagged = [c for c in panel["cells"] if c["verdict"] != "unchanged"]
    # A cell that carries neither key was compared before the two were told apart.
    counted = sum(c.get("holm_one_sided", c.get("holm")) is not False for c in flagged)
    if counted == len(flagged):
        return line
    verb = "is" if counted == 1 else "are"
    return f"{line} Of the {len(flagged)} flagged, {counted or 'none'} {verb} sure enough to count."


def _moved(cell: Mapping[str, Any]) -> str:
    """Which way a condition's share went and how far, with no sign: the word is the direction. A
    test that reads when each episode ended can flag one whose share stayed."""
    if not cell["delta"]:
        return "the same share"
    way = "rise" if cell["delta"] > 0 else "fall"
    return f"a {way} of {str(cell['text']['delta']).lstrip('+-')} percentage points"


def _row(event: str, cell: Mapping[str, Any]) -> dict[str, Any]:
    text = cell["text"]
    label = _confidence(cell["q"])
    # Where the paired test's shares are not the rates, the cell carries them, and the change is
    # their difference.
    paired = "share_a" in text
    before, after = (
        (text["share_a"], text["share_b"]) if paired else (text["rate_a"], text["rate_b"])
    )
    of = "the matched pairs" if paired else "trials"
    head = (
        f"{cell['coords']}: {event} was {before}% of {of} and is now {after}%, "
        f"{_moved(cell)}. How sure: "
    )
    if label is None:
        line = f"{head}no label (q = {text['q']}; the labels start at {_LABELS_START})."
    else:
        line = f"{head}{label} (q = {text['q']})."
    return {
        "where": cell["coords"],
        "config_hash": cell["config_hash"],
        "before": before,
        "after": after,
        "change": text["delta"],
        "confidence": label,
        "q": text["q"],
        "line": line,
    }


def _flagged(panel: Mapping[str, Any], words: tuple[str, str], top_n: int) -> list[dict[str, Any]]:
    """The conditions flagged ``words``' first when the event's kind is known, its second when it is
    not, the largest change first."""
    word = words[1] if panel.get("kind") is None else words[0]
    cells = sorted(
        (c for c in panel["cells"] if c["verdict"] == word),
        key=lambda c: (
            -abs(c["delta"]),
            c["q"],
            math.inf if c["mde"] is None else c["mde"],
            c["config_hash"],
        ),
    )
    return [_row(str(panel["event"]), c) for c in cells[:top_n]]


def _limit(panel: Mapping[str, Any], not_compared: int) -> dict[str, Any]:
    """The detection limit the event's conditions that did not move rest on. A condition with no
    limit counts above every threshold and is named with its reason; with no unchanged
    condition the line counts what was compared and what was not. "All moved" is said only of a
    panel that counts no unchanged condition: one that counts some and carries no limit for them
    gets a line that says that."""
    block = panel["mde_unchanged"]
    threshold = panel.get("threshold", TOO_SMALL_TO_TELL)
    if block["value"] is None:
        if block["where"] is not None:
            cell = next(c for c in panel["cells"] if c["coords"] == block["where"])
            line = (
                "The least sensitive condition among those this run did not call a change "
                f"({cell['coords']}, n = {cell['n_a']}/{cell['n_b']}) has no limit: "
                f"{cell['mde_note']}."
            )
            return {"label": _TOO_SMALL_LABEL, "mde": None, "where": cell["coords"], "line": line}
        if panel["n_unchanged"]:
            one = panel["n_unchanged"] == 1
            line = (
                f"{panel['n_unchanged']} of {panel['n_present']} compared "
                f"{_look.noun(panel['n_present'], 'condition')} {'was' if one else 'were'} not "
                f"flagged, and this view holds no limit for {'it' if one else 'them'}."
            )
            return {"label": None, "mde": None, "where": None, "line": line}
        line = _facts.all_moved(panel["n_present"], not_compared)
        return {"label": None, "mde": None, "where": None, "line": line}
    cell = next(c for c in panel["cells"] if c["coords"] == block["where"])
    where, n_a, n_b, mde = block["where"], cell["n_a"], cell["n_b"], block["text"]
    # The number is the larger of the condition's two limits, or its one limit when the other way
    # has no room: the rise's unless it is the fall's alone.
    fall = cell.get("mde_fall") == block["value"] and cell.get("mde_rise") != block["value"]
    # The limit is a power, never a wall: a smaller change is caught too, less often.
    often = f"at least {_facts.power_words(cell.get('mde_power'))}"
    way = "fall" if fall else "rise"
    seen = f"would have caught a {way} of {mde}pp or more {often}, and a smaller one less often"
    if cell.get("mde") is None and cell.get("mde_rise") is None and cell.get("mde_note"):
        # A limit on a fall and none on a rise: the number is the fall's, or the room of the rise
        # the condition could not catch when that is larger.
        if cell.get("mde_fall") == block["value"]:
            seen = (
                f"would have caught a fall of {mde}pp or more {often}, a smaller one less often, "
                f"and no rise: {cell['mde_note']}"
            )
        else:
            seen = f"could have hidden a rise of up to {mde}pp: {cell['mde_note']}"
    elif (
        cell.get("mde") is None and cell.get("mde_note") and cell.get("mde_rise") != block["value"]
    ):
        seen = f"could have hidden a fall of up to {mde}pp: {cell['mde_note']}"
    if block["value"] > threshold:
        label: str | None = _TOO_SMALL_LABEL
        line = (
            f"Too small to tell: the least sensitive condition among those this run did not call "
            f"a change ({where}, n = {n_a}/{n_b}) {seen}. "
            "A change this run did not flag may still be there."
        )
    else:
        label = None
        line = (
            f"The least sensitive condition among those this run did not call a change ({where}, "
            f"n = {n_a}/{n_b}) {seen}."
        )
    return {"label": label, "mde": mde, "where": where, "line": line}


def _partial(pair: Mapping[str, Any]) -> dict[str, Any] | None:
    arms = [pair["a"], pair["b"]]
    partial = [arm for arm in arms if arm["status"] != "complete"]
    if not partial:
        return None
    lines = [
        f'Run {arm["run_id"]} ({arm["role"]}) recorded status "partial": it stopped before '
        "everything it planned had run. What is below compares the conditions both runs have."
        for arm in partial
    ]
    return {"runs": [str(arm["run_id"]) for arm in partial], "line": " ".join(lines)}


_PAIRING = (
    "Compared as two separate samples. The runs share their seeds; this test does not use that."
)


def _pairing(diff: Mapping[str, Any]) -> dict[str, Any]:
    """The one plain line beside the word "unpaired": printed only when the runs share their seeds
    and the requested test treats them as separate samples, which is what ``unpaired_analysis``
    records."""
    return {"line": _PAIRING if diff["unpaired_analysis"] else None}


def _complement(
    complement: tuple[str, ...] | None, trade_line: str | None
) -> dict[str, Any] | None:
    """The comparison's answer as data, and its own sentence beside it: the complement line is
    ``trade_line`` verbatim, never composed here, so the page's Result block, report.md, the
    receipt and this object say one thing from one source. ``None`` line when nothing traded."""
    if complement is None:
        return None
    return {"events": list(complement), "line": trade_line}


def build_summary(
    *,
    panels: Sequence[Mapping[str, Any]],
    view: Mapping[str, Any],
    pair: Mapping[str, Any],
    diff: Mapping[str, Any],
    complement: tuple[str, ...] | None,
    trade_line: str | None,
    not_compared: int | None = None,
) -> dict[str, Any]:
    """The ``summary`` object: the partial banner, the complement, one entry per event in
    ``panels`` order, and the pointer down the page. Takes the payload's own objects and nothing
    else, so a stored payload can rebuild it. ``not_compared`` is how many conditions were left
    out, those errored in both runs included, which ``diff``'s ``n_not_comparable`` does not count;
    without it that count is read."""
    if not_compared is None:
        not_compared = int(diff.get("n_not_comparable", 0))
    q = str(diff["q"])
    top_n = int(view["top_n"])
    return {
        "partial": _partial(pair),
        "complement": _complement(complement, trade_line),
        "pairing": _pairing(diff),
        "events": [
            {
                "event": str(panel["event"]),
                "line": _counts(panel, q),
                # What changed for the worse, a rise when the event's kind is not known, and then
                # what changed the other way.
                "worse": _flagged(panel, ("worse", "higher"), top_n),
                "better": _flagged(panel, ("safer", "lower"), top_n),
                "limit": _limit(panel, not_compared),
            }
            for panel in panels
        ],
        "pointer": _POINTER,
    }
