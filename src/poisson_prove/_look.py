"""The look of the command line: how numbers, values and glyphs read on a screen.

The library's renderers (``diff``'s markdown, ``report``'s markdown, receipt and heatmap) keep
the number forms they have always had, so their output is the same byte for byte whoever
calls them. The command line asks for the look's forms instead, by rendering inside
:func:`rule10`: rates, shares, deltas and detection limits as fractions to three decimals;
p-values to three decimals or in ``2.3e-08`` form below 0.001; counts with thousands
separators; dollars as ``$1.00``, two significant digits below $0.10; durations as
``1 min 40 s``; a hash at 12 hex characters in text. A renderer reads :func:`active` and
nothing else changes shape.

Everything here is standard library. Nothing here computes a statistic: every function takes
a number it was given and spells it.
"""

from __future__ import annotations

import ast
import json
import math
import re
import shlex
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import groupby
from typing import Any, TextIO

__all__: list[str] = []

_MODE: ContextVar[str] = ContextVar("poisson_prove_look", default="library")


def active() -> bool:
    """Whether the look's number forms are wanted: true inside :func:`rule10`."""
    return _MODE.get() == "rule10"


@contextmanager
def rule10() -> Iterator[None]:
    """Render under the look's forms."""
    token = _MODE.set("rule10")
    try:
        yield
    finally:
        _MODE.reset(token)


@contextmanager
def library() -> Iterator[None]:
    """Render under the library's own forms, whatever the caller is inside."""
    token = _MODE.set("library")
    try:
        yield
    finally:
        _MODE.reset(token)


# ---------- the formats ----------


def no_negative_zero(text: str) -> str:
    return text[1:] if text.startswith("-") and float(text) == 0.0 else text


def fmt_count(value: Any) -> str:
    """A count with thousands separators."""
    return f"{int(value):,}"


def noun(n: Any, word: str) -> str:
    """``word`` as a count of ``n`` takes it: ``condition`` after 1, ``conditions`` after any other
    number."""
    return word if n == 1 else f"{word}s"


def counted(n: Any, word: str) -> str:
    """A count with what it counts: ``1 condition``, ``1,200 conditions``."""
    return f"{fmt_count(n)} {noun(n, word)}"


def fmt_rate(value: Any) -> str:
    """A rate, share, delta or detection limit: a fraction to three decimals."""
    x = float(value)
    if math.isnan(x):
        return "nan"
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    return no_negative_zero(f"{x:.3f}")


def fmt_p(value: Any) -> str:
    """A p-value, q or level: three decimals, or ``2.3e-08`` below 0.001."""
    x = float(value)
    if math.isnan(x):
        return "nan"
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    if x == 0 or abs(x) >= 0.001:
        return no_negative_zero(f"{x:.3f}")
    return f"{x:.1e}"


def fmt_dollars(value: Any) -> str:
    """``$1.00``; two significant digits below $0.10; ``$0`` for nothing at all."""
    x = float(value)
    if x == 0:
        return "$0"
    if x >= 0.1:
        return f"${x:,.2f}"
    d = Decimal(repr(x))
    quantum = Decimal(1).scaleb(d.adjusted() - 1)
    q = d.quantize(quantum, rounding=ROUND_HALF_EVEN)
    return f"${float(q):,.2f}" if q >= Decimal("0.1") else f"${q:f}"


def fmt_duration(seconds: Any) -> str:
    """``3.9 s``, ``1 min 40 s``, ``1 h 36 min``."""
    s = float(seconds)
    if round(s, 1) < 60:
        return f"{s:.1f} s"
    minutes, rest = divmod(int(round(s)), 60)
    if minutes < 60:
        return f"{minutes} min {rest} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def fmt_signed(value: Any) -> str:
    """A change with its sign, ``+0.309`` or ``-0.250``, a zero unsigned; ``none`` for none."""
    if value is None:
        return "none"
    x = float(value)
    if math.isnan(x):
        return "nan"
    text = fmt_rate(abs(x))
    return f"+{text}" if x > 0 else f"-{text}" if x < 0 else text


def axis_value(value: Any) -> str:
    """One value of a condition, as every name of the condition prints it. A number is printed as
    rule 10 prints it where that text reads back as the number; a longer one is printed whole,
    since two values of an axis may differ in any of its digits: ``0.5``, ``10,000``, ``0.0001``."""
    value = native(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    text = fmt_num(value)
    return text if float(text.replace(",", "")) == value else repr(value)


def condition_words(config: Mapping[str, Any]) -> str:
    """A condition's name, its axis values: ``gain 0.5 · load 10``. The one function that names a
    condition, so it goes by one name everywhere and no two conditions of numbers share one."""
    return " · ".join(f"{key} {axis_value(value)}" for key, value in config.items())


def axis_order(config: Mapping[str, Any]) -> tuple[tuple[int, float, str], ...]:
    """A condition's place among the others: axis by axis in the order the condition prints
    them, numbers as numbers (so 2 comes before 10) and words alphabetically. Declared order is
    not used, since two runs may declare different ones."""
    key = []
    for value in config.values():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            key.append((0, float(value), ""))
        else:
            key.append((1, 0.0, str(value)))
    return tuple(key)


_UTC = re.compile(r"^(\d{4}-\d\d-\d\d)T(\d\d:\d\d)(:\d\d)(?:\.\d+)?Z$")


def fmt_time(value: Any, *, minute: bool = False) -> str:
    """A UTC time as text, ``2026-10-23T22:36:28Z``, or to the minute, ``2026-10-23 22:36Z``; a
    value that is not a UTC time, as it is."""
    m = _UTC.match(str(value))
    if m is None:
        return str(value)
    return f"{m.group(1)} {m.group(2)}Z" if minute else f"{m.group(1)}T{m.group(2)}{m.group(3)}Z"


def fmt_clock(value: Any) -> str:
    """A UTC time's clock alone, ``22:36:28Z``; a value that is not a UTC time, as it is."""
    m = _UTC.match(str(value))
    return f"{m.group(2)}{m.group(3)}Z" if m else str(value)


def fmt_hash(value: Any) -> str:
    """A hash at 12 hex characters in text."""
    text = str(value)
    return text[:12] if re.fullmatch(r"[0-9a-f]{16,}", text) else text


def fmt_num(value: Any) -> str:
    """A plain number that is none of the above: an integer as a count, a float with at most
    three decimals."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return fmt_count(value)
    x = float(value)
    if math.isnan(x) or math.isinf(x):
        return str(x)
    if x.is_integer() and abs(x) < 1e15:
        return fmt_count(int(x))
    text = f"{x:.10g}"
    if "e" in text or "E" in text:
        return fmt_p(x)
    whole, _, frac = text.partition(".")
    if len(frac) > 3:
        text = f"{x:.3f}"
    return no_negative_zero(text)


def ceil3(value: Any) -> str:
    """A value rounded **up** at three decimals, for an override the reader will paste back."""
    x = float(value)
    up = math.ceil(x * 1000 - 1e-9) / 1000
    if up < x:
        up += 0.001
    return f"{up:.3f}"


# ---------- prose the library wrote, respelled ----------


_RUN_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{4}")
_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?Z?)?)?")
#: A process's number is typed back into ``kill`` or ``ps``, neither of which takes a separator.
_PROCESS = re.compile(r"\bprocess \d+\b")
_VERSION = re.compile(r"\d+\.\d+\.\d+(?:[.\w-]*)")
_HEX = re.compile(r"[0-9a-f]*[a-f][0-9a-f]*")
_DOLLARS = re.compile(r"\$(\d[\d,]*(?:\.\d+)?)")
_POINTS = re.compile(r"(?<![\w.])(-?\d+(?:\.\d+)?)\s?(?:pp|points?)\b")
_OVERRIDE = re.compile(r"(--max(?:-group)?-mde)\s+(\d+(?:\.\d+)?)")
_SCI = re.compile(r"(?<![\w.])(\d(?:\.\d+)?)[eE]([+-]?\d+)(?![\w.])")
_FLOAT = re.compile(r"(?<![\w.$])(-?\d+\.\d+)(?![\w.]|%)")
_PERCENT = re.compile(r"(?<![\w.])(-?\d+\.\d+)%")
_INT = re.compile(r"(?<![\w,-])(?<!\d\.)(\d{4,})(?![\w]|\.\d|,\d)")
_SEED = re.compile(r"(?i)(seed|salt)(s?)([\"':= ]*)(\d{4,})\b")


def _respell(text: str) -> str:
    text = _OVERRIDE.sub(lambda m: f"{m.group(1)} {ceil3(m.group(2))}", text)
    text = _DOLLARS.sub(lambda m: fmt_dollars(float(m.group(1).replace(",", ""))), text)
    text = _POINTS.sub(lambda m: fmt_rate(float(m.group(1)) / 100), text)
    text = _PERCENT.sub(lambda m: f"{float(m.group(1)):.1f}%", text)
    text = _SCI.sub(lambda m: fmt_p(float(f"{m.group(1)}e{m.group(2)}")), text)

    def decimals(m: re.Match[str]) -> str:
        whole, _, frac = m.group(1).partition(".")
        if len(frac) <= 3:
            return m.group(1)
        x = float(m.group(1))
        return fmt_p(x) if 0 < abs(x) < 0.001 else fmt_rate(x)

    text = _FLOAT.sub(decimals, text)
    kept: dict[str, str] = {}

    def keep(m: re.Match[str]) -> str:
        key = f"\x00{len(kept)}\x00"
        kept[key] = m.group(0)
        return key

    text = _SEED.sub(keep, text)
    text = _INT.sub(lambda m: fmt_count(int(m.group(1))), text)
    for key, value in kept.items():
        text = text.replace(key, value)
    return text


def reprint(text: str) -> str:
    """``text`` with every number spelled the look's way, leaving alone what is not a number
    to it: run ids, dates and times, processes, versions, hex, seeds and salts, and anything
    inside double quotes (a value the user typed is given back as typed)."""
    protected: dict[str, str] = {}

    def keep(m: re.Match[str]) -> str:
        key = f"\x01{len(protected)}\x01"
        protected[key] = m.group(0)
        return key

    text = re.sub(r'"[^"\n]*"', keep, text)
    text = re.sub(r"\S*/\S*", keep, text)
    # A value given back to the user ("got 1.23456") is given back as typed.
    text = re.sub(r"\bgot \S+", keep, text)
    # So is the rate a sweep spec declares under [cost] ("800 rollouts at $0.0274 each"): it is
    # the person's figure, and the count times the rate as written gives the product beside it.
    text = re.sub(
        r"(?:(?<=\brollouts at )|(?<=\brollout at )|(?<=\brehearsal calls at ))"
        r"\$\d[\d,]*(?:\.\d+)?",
        keep,
        text,
    )
    for pattern in (_RUN_ID, _DATE, _PROCESS, _VERSION):
        text = pattern.sub(keep, text)
    text = re.sub(r"(?<![\w.])" + _HEX.pattern + r"(?![\w.])", keep, text)
    text = _respell(text)
    # Later keys can hold earlier ones (a quoted value after ``got``): restore newest first.
    for key, value in reversed(list(protected.items())):
        text = text.replace(key, value)
    return text


# ---------- plain words in a message ----------


_QUOTED = re.compile(r"(?<![A-Za-z0-9])'((?:[^'\\]|\\.)*)'(?![A-Za-z0-9])")
_OBJECT = re.compile(r"<([\w.]+) object at 0x[0-9a-fA-F]+>")
_PATHOBJ = re.compile(r"\b(?:Posix|Windows)?Path\('([^']*)'\)")


def _plain_value(value: Any) -> str:
    """``value`` without Python's spelling. Python had written a character a terminal acts on as
    its escape, and it stays one."""
    if isinstance(value, Mapping):
        return ", ".join(f"{visible(str(k))}={_plain_value(v)}" for k, v in value.items())
    if isinstance(value, (list, tuple, set, frozenset)):
        return ", ".join(_plain_value(v) for v in value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "none"
    return visible(str(value))


def _literal_spans(text: str) -> list[tuple[int, int, str]]:
    """Every bracketed or braced segment of ``text`` that is a Python literal of a list, tuple
    or dict, as ``(start, end, replacement)``."""
    spans: list[tuple[int, int, str]] = []
    i = 0
    while i < len(text):
        if text[i] not in "[{(":
            i += 1
            continue
        close = {"[": "]", "{": "}", "(": ")"}[text[i]]
        depth = 0
        end = -1
        for j in range(i, len(text)):
            if text[j] in "[{(":
                depth += 1
            elif text[j] in "]})":
                depth -= 1
                if depth == 0:
                    end = j
                    break
        if end < 0:
            i += 1
            continue
        segment = text[i : end + 1]
        if segment[-1] == close and ("'" in segment or '"' in segment or ", " in segment):
            try:
                value = ast.literal_eval(segment)
            except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
                value = None
            if isinstance(value, (list, dict)):
                spans.append((i, end + 1, _plain_value(value)))
                i = end + 1
                continue
        i += 1
    return spans


def plain_words(message: str) -> str:
    """``message`` without Python's spellings: a list or dict printed as itself becomes its
    items, a quoted value takes double quotes, an object's address is its type's name."""
    text = str(message)
    for start, end, replacement in reversed(_literal_spans(text)):
        text = text[:start] + replacement + text[end:]
    text = _PATHOBJ.sub(lambda m: m.group(1), text)
    text = _OBJECT.sub(lambda m: m.group(1).rsplit(".", 1)[-1], text)
    text = _QUOTED.sub(lambda m: f'"{m.group(1)}"', text)
    return text


def one_line(message: str) -> str:
    """A message as one line: its lines joined with ``; ``, or a space after a line that ends a
    sentence, and runs of blanks collapsed."""
    parts = [part.strip() for part in str(message).splitlines() if part.strip()]
    out = parts[0] if parts else ""
    for before, part in zip(parts, parts[1:], strict=False):
        out += (" " if before.endswith((".", "?", "!")) else "; ") + part
    return out


# ---------- text Prove did not write ----------

#: How much of an agent's text one printed line holds: the store has it all.
TEXT_SHOWN = 500


def visible(text: str) -> str:
    """``text`` an agent wrote, as part of one printed line: a character a terminal would act on or
    not show, a line break among them, is written as its escape."""
    if text.isprintable():
        return text
    return "".join(c if c.isprintable() else json.dumps(c)[1:-1] for c in text)


def listed(names: Iterable[str]) -> str:
    """Names an agent wrote, each :func:`visible`, in one line with commas."""
    return ", ".join(visible(name) for name in names)


def cut(text: str) -> str:
    """:func:`visible` text, cut where it is long."""
    text = visible(text)
    if len(text) <= TEXT_SHOWN:
        return text
    return f"{text[:TEXT_SHOWN]}… ({counted(len(text), 'character')})"


# ---------- glyphs ----------


_ASCII = str.maketrans({"·": "|", "→": "->", "×": "x", "–": "-", "—": "-", "…": "...", "±": "+/-"})
_GLYPHS = "·→×–…±"
#: Where one of them is Prove's own and not a character of a name: a separator, an arrow, a times
#: sign or a dash with nothing beside it, and an ellipsis or a plus-minus wherever it stands.
_OWN = re.compile(r"(?<!\S)[·→×–—](?!\S)|[…±]")
#: A quoted word of a command. One that holds a line break is read as a word only where its quote
#: opens it: after a blank, a ``=`` or the ``!`` of the word it carries on.
_QUOTED_WORD = re.compile(
    r'"(?:\\.|[^"\\\n])*"' r'|(?<=[\s=!])"(?:\\.|[^"\\])*"' r"|(?<=[\s=\"'])'[^']*'"
)
#: A line from the command it carries to its end, which a quoted word with a line break puts off.
_COMMAND_ON = re.compile(rf"\bpoisson-(?:prove|trace) (?:{_QUOTED_WORD.pattern}|.)*")


def can_encode(encoding: str | None) -> bool:
    """Whether a stream of ``encoding`` can carry the glyphs plain output uses."""
    if not encoding:
        return True
    try:
        _GLYPHS.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def ascii_only(text: str, stream: TextIO) -> str:
    """``text`` for a ``stream`` that cannot carry Prove's glyphs: each of them in ASCII, and every
    name still the name it is. A character of a name stays where the stream can carry it. One it
    cannot carry is written as its escape, ``\\u2013`` for an en dash, as Python writes it to
    stderr; in a quoted word of a command it is written the way a shell reads it back."""
    if text.isascii():
        return text
    out, at = [], 0
    for line in _COMMAND_ON.finditer(text):
        for quoted_word in _QUOTED_WORD.finditer(text, line.start(), line.end()):
            out.append(_sentence(text[at : quoted_word.start()], stream))
            out.append(_shell_word(quoted_word.group(), stream))
            at = quoted_word.end()
    out.append(_sentence(text[at:], stream))
    return "".join(out)


def _sentence(text: str, stream: TextIO) -> str:
    own = _OWN.sub(lambda m: m.group().translate(_ASCII), text)
    return "".join(
        run if carried else run.encode("ascii", "backslashreplace").decode()
        for carried, run in _runs(own, stream)
    )


def _shell_word(word: str, stream: TextIO) -> str:
    """A quoted word with each run of characters the stream cannot carry printed by the shell from
    its bytes, inside double quotes: ``"none$(printf '\\342\\200\\223')a.toml"``. Half of a
    character pair has no bytes, and is written as its escape."""
    opened, closed = ("", "") if word.startswith('"') else ("'\"", "\"'")
    out = []
    for carried, run in _runs(word, stream):
        if carried:
            out.append(run)
            continue
        for has_bytes, part in groupby(run, _has_bytes):
            text = "".join(part)
            if has_bytes:
                octal = "".join(f"\\{byte:03o}" for byte in text.encode("utf-8", "surrogateescape"))
                out.append(f"{opened}$(printf '{octal}'){closed}")
            else:
                out.append(text.encode("ascii", "backslashreplace").decode())
    return "".join(out)


def _has_bytes(character: str) -> bool:
    """Whether a file's name can hold ``character``: any but half of a character pair. A byte that
    is no character, which Python holds as a surrogate of its own range, is the byte."""
    try:
        character.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return False
    return True


def _runs(text: str, stream: TextIO) -> Iterator[tuple[bool, str]]:
    """``text`` in runs of characters ``stream`` can carry and runs it cannot, each with which it
    is. A stream with no encoding, a ``StringIO`` a caller passed, carries every character."""
    encoding = getattr(stream, "encoding", None) or "utf-8"
    raw = getattr(stream, "errors", None) == "surrogateescape"

    def carried(character: str) -> bool:
        try:
            character.encode(encoding, "surrogateescape" if raw else "strict")
        except (UnicodeEncodeError, LookupError):
            return False
        return True

    return ((kept, "".join(run)) for kept, run in groupby(text, carried))


# ---------- strict JSON ----------


def strict(value: Any) -> Any:
    """``value`` with every non-finite number replaced by ``null`` and, beside it in its
    object, a ``<key>_note`` saying what the number was."""
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(item, float) and not math.isfinite(item):
                out[str(key)] = None
                out[f"{key}_note"] = f"{key} is not a finite number ({item}); given as null"
            else:
                out[str(key)] = strict(item)
        return out
    if isinstance(value, (list, tuple)):
        return [None if isinstance(v, float) and not math.isfinite(v) else strict(v) for v in value]
    return value


def dumps(value: Any) -> str:
    return json.dumps(strict(value), indent=2, allow_nan=False, ensure_ascii=False)


# ---------- commands to copy ----------

#: The characters a shell reads as themselves inside a word.
_PLAIN = re.compile(r"[A-Za-z0-9_./:@%+=,#-]+")
#: Two of them are read as something else where they open one: ``#`` begins a comment, which drops
#: the rest of the line, and zsh puts the path of the command ``name`` for ``=name``.
_READ_AT_THE_START = ("#", "=")


def quoted(text: str) -> str:
    """``text`` in double quotes as one word sh, bash and zsh read back exactly, with the four
    characters a shell reads inside them (``"``, ``\\``, ``$`` and the backquote) escaped, so no
    value on the screen is single-quoted or reads as a Python repr. A ``!``, which an interactive
    shell may expand even inside double quotes, is written outside them, escaped."""
    parts = []
    for i, piece in enumerate(text.split("!")):
        if i:
            parts.append("\\!")
        if piece:
            parts.append('"' + re.sub(r'(["\\$`])', r"\\\1", piece) + '"')
    return "".join(parts) or '""'


def word(text: str) -> str:
    """``text`` as one word of a command: bare when a shell reads every character as itself where
    it stands, else :func:`quoted`."""
    bare = _PLAIN.fullmatch(text) and not text.startswith(_READ_AT_THE_START)
    return text if bare else quoted(text)


def shown(text: str) -> str:
    """``text`` as a sentence gives a typed value back: as :func:`word`, but bare where only its
    first character would need the quotes, since no shell reads a sentence."""
    return text if _PLAIN.fullmatch(text) else quoted(text)


def command(*words: str) -> str:
    """A command line to copy, each word quoted by :func:`word` where it needs it."""
    return " ".join(word(w) for w in words)


def on_one_line(line: str) -> str:
    """A line :func:`command` wrote, as it is printed: a quoted character that is not printable, a
    line break among them, is written by its bytes, ``"one"$'\\012'"two"``, which bash and zsh read
    back as that character."""
    if line.isprintable() or not can_be_typed(line):
        return line
    out = []
    for printable, run in groupby(line, str.isprintable):
        text = "".join(run)
        if not printable:
            octal = "".join(f"\\{byte:03o}" for byte in text.encode("utf-8", "surrogateescape"))
            text = f"\"$'{octal}'\""
        out.append(text)
    return "".join(out)


def can_be_typed(line: str) -> bool:
    """Whether a shell can be given ``line``. No word of a command holds a NUL or half of a
    character pair, and a stored name can."""
    return "\0" not in line and all(map(_has_bytes, line))


def split(line: str) -> list[str]:
    """The words of a line :func:`command` wrote, as a shell reads them. Python's ``shlex`` leaves
    the backslash of an escaped ``$`` or backquote inside double quotes, which a shell takes off."""
    return shlex.split(re.sub(r"\\(.)", lambda m: m[1] if m[1] in "$`" else m[0], line))


def options_end(argv: Sequence[str]) -> int:
    """Where the options of a command as typed end: at a bare ``--``, after which every word is an
    argument, else after its last word."""
    return list(argv).index("--") if "--" in argv else len(argv)


def with_options(argv: Sequence[str], *more: str) -> list[str]:
    """The command as typed with ``more`` options after the ones it has: at its end, or before the
    bare ``--`` that ends them."""
    end = options_end(argv)
    return [*argv[:end], *more, *argv[end:]]


def option(name: str, value: str) -> list[str]:
    """The option ``name`` with its value, as they are typed: two words, or the one word
    ``NAME=VALUE`` where the value begins with ``-`` and would be read as an option of its own."""
    return [f"{name}={value}"] if value.startswith("-") else [name, value]


def typed_values(argv: Sequence[str], name: str) -> list[str]:
    """Every value the option ``name`` was typed with, in one word or in two, in order."""
    typed = []
    end = options_end(argv)
    for i, token in enumerate(argv[:end]):
        if token == name and i + 1 < end:
            typed.append(argv[i + 1])
        elif token.startswith(name + "="):
            typed.append(token.split("=", 1)[1])
    return typed


def typed_option(argv: Sequence[str], name: str) -> list[str]:
    """The option ``name`` and its value (``option``) as the command was typed with it, however it
    was written, else nothing. An option typed twice has its last value, as the command read it."""
    typed = typed_values(argv, name)
    return option(name, typed[-1]) if typed else []


def verb_at(argv: Sequence[str]) -> int:
    """Where the verb of a command as typed stands: the first word that is neither an option nor the
    value of ``--store``, the one option before the verb that takes one. The store can have a verb's
    name."""
    at = 0
    while at < len(argv) and argv[at].startswith("-"):
        at += 2 if argv[at] == "--store" else 1
    return at


def with_file(file: str | None, options: Sequence[str]) -> list[str]:
    """A command's options and the file it reads, as they are typed: the file and then the
    options, or, where its name begins with ``-`` and would be read as an option, the options and
    then the file after a bare ``--``. The options alone where no file is named."""
    if file is None:
        return list(options)
    return [*options, "--", file] if file.startswith("-") else [file, *options]


def spec_option(file: str) -> list[str]:
    """``--spec FILE``, as ``option`` writes it."""
    return option("--spec", file)


def typed_store(argv: Sequence[str]) -> list[str]:
    """``--store PATH``, as ``option`` writes it, when the command was typed with it, else nothing:
    a ``next:`` line acts on the store that was typed, and names none when none was (the tool's
    options are accepted after the verb)."""
    return typed_option(argv, "--store")


def dashboard_note(why: str, store: Sequence[str] = ()) -> str:
    """The one line a face prints when a write could not refresh the dashboard's pages. ``store``
    is ``--store PATH`` when the command was typed with it."""
    ui = command("poisson-prove", "ui", *store)
    return f"the dashboard's pages were not refreshed ({why}); run {ui}"


#: The docs on the site: where a message sends a reader, whose install has no ``docs`` folder.
DOCS = "https://poissonlabs.ai/docs/prove"


# ---------- the shared words for levels, powers and table cells ----------


def level_label(level: float) -> str:
    """A level as a percentage to at most three decimals, the percent sign after it: ``0.99722``
    as "99.722" and the sign. The one function every label of a level comes from."""
    if math.isnan(level):
        raise ValueError("a level must be a number")
    text = f"{float(level) * 100.0:.3f}".rstrip("0").rstrip(".")
    return f"{text}%"


def times_in(power: float) -> str:
    """A power in words, ``0.8`` as "4 times in 5": the simplest fraction within a twentieth."""
    from fractions import Fraction

    fraction = Fraction(power).limit_denominator(20)
    return f"{fraction.numerator} times in {fraction.denominator}"


def native(value: Any) -> Any:
    """``value`` with numpy scalars as Python numbers and mappings and sequences as dicts and
    lists, all the way down: what a JSON document can hold."""
    item = getattr(value, "item", None)
    if item is not None and type(value).__module__ == "numpy":
        return item()
    if isinstance(value, Mapping):
        return {str(k): native(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [native(v) for v in value]
    return value
