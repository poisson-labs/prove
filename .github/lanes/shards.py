"""The gate's shard table: which test files each shard of the code suite runs.

    python .github/lanes/shards.py SHARD [--total N]
    python .github/lanes/shards.py measure REPORT [REPORT ...]

Reads the table from ``$SHARDS`` (the gate workflow's ``env``) and prints the pytest paths of one
shard, one per line. The table is one entry per shard: a name, a colon, and the words of the
entry, continued on indented lines. A word starting with ``--`` is a pytest option for that entry
alone, printed before its files; a path is a test file the entry runs.

The numbered entries are the gate's test shards. A numbered entry that says ``measured`` also
takes a share of the test files no entry names, spread over every such shard by their measured
times (``times.json`` beside this script): longest first, each into the shard with the least time
so far, counting the files it names. A test file with no measured time counts as the mean of the
measured ones, so a new test file goes to whichever shard has the least time, not to one fixed
shard. Every job computes the same spread from the same files. A numbered entry without
``measured`` runs only the files it names.

``backends`` is the Burla and Modal fakes, which run in a job of their own only when backend code
changes (``backends_lane.py``), so the spread leaves them out. The math entries (``math1``,
``math2``, ...) are a second cut of the same files for the gate's math lane: a file may be in a
code shard and a math entry, and among the math entries ``rest`` means every test file no other
math entry names.

With ``--total N`` it also checks that the numbered shards are exactly ``1`` to ``N``, the shards
the workflow's matrix runs. A file named twice in one cut, a name that is not a test file, no
numbered shard that says ``measured``, a ``rest`` outside the math entries, no ``backends``, or
numbered shards that are not ``1`` to ``N`` is an error: every test file of the suite runs in
exactly one shard or in the backends job.

``measure`` rewrites ``times.json`` from the test reports the gate's shards keep (artifacts
``junit-shard-N``; a REPORT is a ``junit.xml`` or a folder holding them, and the reports of several
runs may be given). A file's time in one report is the sum of its tests' times (setup, call and
teardown), scaled to the slowest hosted processor seen by that processor's factor in
``times.json``; ``lane.py`` writes the processor into each report. Its time is the mean over the
reports that hold it. A file the reports do not hold keeps the time it had.
"""

from __future__ import annotations

import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TIMES = Path(__file__).resolve().with_name("times.json")
REST = "rest"
MEASURED = "measured"
KEYWORDS = (REST, MEASURED)
BACKENDS = "backends"
MATH = re.compile(r"math\d+")


def group(name: str) -> str:
    """Which cut an entry belongs to: the math entries are a second cut of the same files."""
    return "math" if MATH.fullmatch(name) else "code"


def parse(text: str) -> dict[str, list[str]]:
    """``{name: [word, ...]}`` in table order."""
    table: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        if not line.strip():
            continue
        head = re.match(r"(\w+):(.*)", line)
        if head and not line[0].isspace():
            current = head.group(1)
            if current in table:
                raise ValueError(f"shard {current} is in the table twice")
            table[current] = head.group(2).split()
        elif current is None:
            raise ValueError(f"a line before the first shard: {line.strip()}")
        else:
            table[current] += line.split()
    return table


def files(words: list[str]) -> list[str]:
    """An entry's test files: its words without its options and without ``rest`` or ``measured``."""
    return [word for word in words if not word.startswith("-") and word not in KEYWORDS]


def options(words: list[str]) -> list[str]:
    return [word for word in words if word.startswith("-")]


def numbered(table: dict[str, list[str]]) -> list[str]:
    return sorted((name for name in table if name.isdigit()), key=int)


def problems(table: dict[str, list[str]], tests: list[str], total: int | None = None) -> list[str]:
    """What is wrong with ``table`` over the test files ``tests``; empty when nothing is."""
    out = []
    shards = numbered(table)
    if [int(name) for name in shards] != list(range(1, len(shards) + 1)):
        out.append(f"the numbered shards are {shards}, not 1 to {len(shards)}")
    if total is not None and len(shards) != total:
        out.append(f"the table has {len(shards)} shards and the matrix runs {total}")
    if not any(MEASURED in table[name] for name in shards):
        out.append(f"no numbered shard says {MEASURED}; at least one must")
    if not table.get(BACKENDS):
        out.append(f"no {BACKENDS} entry")
    maths = {name for name in table if group(name) == "math"}
    others = sorted(set(table) - set(shards) - {BACKENDS} - maths)
    if others:
        out.append(f"entries that are neither numbered nor {BACKENDS}: {others}")
    seen: dict[tuple[str, str], str] = {}
    for name, words in table.items():
        if REST in words and (group(name) != "math" or words != [REST]):
            out.append(f"{name} says {REST}: only a math entry may, and then nothing else")
        if MEASURED in words and name not in shards:
            out.append(f"{name} says {MEASURED}: only a numbered shard may")
        for path in files(words):
            key = (group(name), path)
            if key in seen:
                out.append(f"{path} is in {seen[key]} and {name}")
            seen[key] = name
            if path not in tests:
                out.append(f"{path} ({name}) is not a test file")
    return out


def load_times() -> dict[str, float]:
    """The measured seconds of each test file, from ``times.json``; empty when there is none."""
    if not TIMES.exists():
        return {}
    data = json.loads(TIMES.read_text(encoding="utf-8"))
    return {path: float(s) for path, s in data["seconds"].items()}


def spread(
    table: dict[str, list[str]], tests: list[str], times: dict[str, float]
) -> dict[str, list[str]]:
    """``{shard: [file, ...]}``: the test files no code entry names, over the shards that say
    ``measured``, by measured time. Ties go to the file first by name and the lowest shard."""
    known = [times[path] for path in tests if path in times]
    default = sum(known) / len(known) if known else 1.0

    def seconds(path: str) -> float:
        return times.get(path, default)

    named = {
        path for name, words in table.items() if group(name) == "code" for path in files(words)
    }
    targets = [name for name in numbered(table) if MEASURED in table[name]]
    load = {name: sum(seconds(path) for path in files(table[name])) for name in targets}
    out: dict[str, list[str]] = {name: [] for name in targets}
    for path in sorted((p for p in tests if p not in named), key=lambda p: (-seconds(p), p)):
        name = min(targets, key=lambda n: (load[n], int(n)))
        out[name].append(path)
        load[name] += seconds(path)
    return {name: sorted(paths) for name, paths in out.items()}


def paths(
    table: dict[str, list[str]],
    name: str,
    tests: list[str],
    times: dict[str, float] | None = None,
) -> list[str]:
    """The pytest options and paths entry ``name`` runs. ``times`` defaults to ``times.json``."""
    words = table[name]
    if words == [REST]:
        named = {
            path
            for other, others in table.items()
            if group(other) == group(name)
            for path in files(others)
        }
        return [path for path in tests if path not in named]
    if MEASURED in words:
        shared = spread(table, tests, load_times() if times is None else times)[name]
        return options(words) + files(words) + shared
    return options(words) + files(words)


def test_files() -> list[str]:
    return sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests").glob("test_*.py"))


def reports(where: list[str]) -> list[Path]:
    """The ``junit.xml`` files named, or held in the folders named."""
    found: list[Path] = []
    for word in where:
        path = Path(word)
        found += sorted(path.rglob("junit.xml")) if path.is_dir() else [path]
    return found


def measured(junits: list[Path], speed: dict[str, float]) -> tuple[dict[str, float], list[str]]:
    """Each test file's seconds: in each report the sum of its tests' times, scaled by the
    report's processor's factor, then the mean over the reports that hold the file (reports of
    several runs smooth out one runner's load). Also the reports whose processor has no factor,
    whose times are taken as they are."""
    runs: dict[str, list[float]] = defaultdict(list)
    unknown: list[str] = []
    for junit in junits:
        root = ET.parse(junit).getroot()
        processor = root.get("processor", "-")
        factor = speed.get(processor)
        if factor is None:
            unknown.append(f"{junit}: {processor}")
            factor = 1.0
        here: dict[str, float] = defaultdict(float)
        for case in root.iter("testcase"):
            path = case.get("classname", "").replace(".", "/") + ".py"
            here[path] += float(case.get("time", 0)) / factor
        for path, seconds in here.items():
            runs[path].append(seconds)
    return {path: sum(each) / len(each) for path, each in runs.items()}, unknown


def measure(where: list[str]) -> int:
    """Rewrite ``times.json`` from the reports in ``where``."""
    data = json.loads(TIMES.read_text(encoding="utf-8"))
    junits = reports(where)
    if not junits:
        print("no junit.xml in " + " ".join(where), file=sys.stderr)
        return 1
    seconds, unknown = measured(junits, data["speed"])
    for line in unknown:
        print(f"no speed factor for the processor of {line}; taken unscaled", file=sys.stderr)
    merged = {**data["seconds"], **{path: round(s, 1) for path, s in seconds.items()}}
    data["seconds"] = dict(sorted(merged.items()))
    TIMES.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{len(seconds)} files measured from {len(junits)} reports into {TIMES.name}")
    return 0


def main(argv: list[str]) -> int:
    name = argv[0]
    if name == "measure":
        return measure(argv[1:])
    total = int(argv[2]) if argv[1:2] == ["--total"] else None
    table, tests = parse(os.environ["SHARDS"]), test_files()
    wrong = problems(table, tests, total)
    if name not in table:
        wrong.append(f"the table has no entry {name}")
    if wrong:
        print("\n".join(wrong), file=sys.stderr)
        return 1
    print("\n".join(paths(table, name, tests)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
