"""Where a drawing's marks lie, read from the SVG text: no browser, so every Python can hold it.

The drawings are set in a monospaced face, so a label's length is its characters times one advance.
The widest advance among the faces the drawings name is 0.62 of the font size; ``outside`` measures
by it, so a label that fits here fits in whichever of those faces a browser picks. The arithmetic
knows the elements the drawings use (``rect``, ``line``, ``circle``, ``text``, and a ``path`` of
straight strokes) and the transforms on them (``translate`` and ``rotate``), and refuses any other, so
a new kind of mark cannot pass unread.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from typing import NamedTuple
from xml.etree import ElementTree

#: The advance of one character, in em: the widest of the faces the drawings name.
ADVANCE = 0.62
#: How far past the frame a mark may lie before it is outside, in px: half a hairline.
SLACK = 0.6
_BARE = frozenset({"svg", "g", "style", "title", "desc", "tspan"})

Matrix = tuple[float, float, float, float, float, float]


class Mark(NamedTuple):
    kind: str
    words: str
    left: float
    top: float
    right: float
    bottom: float


def _times(m: Matrix, n: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n  # noqa: E741
    return (a * g + c * h, b * g + d * h, a * i + c * j, b * i + d * j, a * k + c * l + e, b * k + d * l + f)


def _matrix(text: str) -> Matrix:
    out: Matrix = (1, 0, 0, 1, 0, 0)
    for name, given in re.findall(r"(\w+)\(([^)]*)\)", text):
        numbers = [float(n) for n in re.split(r"[ ,]+", given.strip())]
        if name == "translate":
            out = _times(out, (1, 0, 0, 1, numbers[0], numbers[1] if len(numbers) > 1 else 0))
        elif name == "rotate":
            turn = math.radians(numbers[0])
            cos, sin = math.cos(turn), math.sin(turn)
            x, y = (numbers[1], numbers[2]) if len(numbers) == 3 else (0.0, 0.0)
            spin: Matrix = (cos, sin, -sin, cos, x - cos * x + sin * y, y - sin * x - cos * y)
            out = _times(out, spin)
        else:
            raise AssertionError(f"a transform this arithmetic does not know: {name}")
    return out


def _px(text: str | None) -> float:
    return float(re.sub(r"px$", "", text or "0"))


def _path_box(drawn: str) -> tuple[float, float, float, float]:
    """The box round a path of absolute moves and straight strokes."""
    across, down = [], []
    for stroke, given in re.findall(r"([A-Za-z])([^A-Za-z]*)", drawn):
        numbers = [float(n) for n in re.split(r"[ ,]+", given.strip()) if n]
        assert stroke in "MLHVZ", f"a stroke this arithmetic does not know: {stroke}"
        if stroke in "ML":
            across += numbers[::2]
            down += numbers[1::2]
        elif stroke == "H":
            across += numbers
        elif stroke == "V":
            down += numbers
    return min(across), min(down), max(across), max(down)


def marks(svg: str) -> Iterator[Mark]:
    """Every mark of the drawing and the box around it, in the drawing's own units."""
    yield from _walk(ElementTree.fromstring(svg), (1, 0, 0, 1, 0, 0), 11.0, "start")


def _walk(node: ElementTree.Element, at: Matrix, font: float, anchor: str) -> Iterator[Mark]:
    kind = node.tag.rsplit("}", 1)[-1]
    if node.get("transform"):
        at = _times(at, _matrix(node.get("transform", "")))
    font = _px(node.get("font-size")) or font
    anchor = node.get("text-anchor") or anchor
    words = ""
    if kind == "rect":
        x, y = _px(node.get("x")), _px(node.get("y"))
        box = (x, y, x + _px(node.get("width")), y + _px(node.get("height")))
    elif kind == "line":
        xs = sorted((_px(node.get("x1")), _px(node.get("x2"))))
        ys = sorted((_px(node.get("y1")), _px(node.get("y2"))))
        box = (xs[0], ys[0], xs[1], ys[1])
    elif kind == "circle":
        x, y, r = _px(node.get("cx")), _px(node.get("cy")), _px(node.get("r"))
        box = (x - r, y - r, x + r, y + r)
    elif kind == "path":
        box = _path_box(node.get("d", ""))
    elif kind == "text":
        words = (node.text or "") + "".join((c.text or "") for c in node if c.tag.rsplit("}", 1)[-1] == "tspan")
        long = len(words) * ADVANCE * font
        x = _px(node.get("x")) - {"start": 0.0, "middle": long / 2, "end": long}[anchor]
        y = _px(node.get("y"))
        box = (x, y - 0.8 * font, x + long, y + 0.2 * font)
    else:
        assert kind in _BARE, f"a mark this arithmetic does not know: {kind}"
        box = None
    if box is not None:
        a, b, c, d, e, f = at
        corners = [(a * x + c * y + e, b * x + d * y + f) for x in (box[0], box[2]) for y in (box[1], box[3])]
        across, down = [x for x, _ in corners], [y for _, y in corners]
        yield Mark(kind, words, min(across), min(down), max(across), max(down))
    for child in node:
        yield from _walk(child, at, font, anchor)


def frame(svg: str) -> tuple[float, float]:
    """The drawing's own width and height: its view box, which must start at 0 0."""
    given = ElementTree.fromstring(svg).get("viewBox", "")
    left, top, width, height = (float(n) for n in given.split())
    assert (left, top) == (0, 0), given
    return width, height


def outside(svg: str) -> list[str]:
    """Every mark that lies past the drawing's frame, in words a failing test can show."""
    width, height = frame(svg)
    return [
        f"{m.kind} {m.words!r} at {m.left:.0f}..{m.right:.0f} by {m.top:.0f}..{m.bottom:.0f} in {width:.0f} by {height:.0f}"
        for m in marks(svg)
        if m.left < -SLACK or m.top < -SLACK or m.right > width + SLACK or m.bottom > height + SLACK
    ]


def words_over_words(svg: str) -> list[tuple[str, str]]:
    """The pairs of labels that are printed over each other by more than a pixel or two."""
    labels = [m for m in marks(svg) if m.kind == "text" and m.words.strip()]
    return [
        (a.words, b.words)
        for i, a in enumerate(labels)
        for b in labels[i + 1 :]
        if min(a.right, b.right) - max(a.left, b.left) > 2 and min(a.bottom, b.bottom) - max(a.top, b.top) > 2
    ]
