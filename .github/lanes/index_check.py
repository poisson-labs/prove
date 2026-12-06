"""The index check: the files an index serves for a version are the files that were built.

    python .github/lanes/index_check.py INDEX DIR VERSION

INDEX is ``pypi`` or ``testpypi``. The files the index lists for ``poisson-prove`` VERSION must be
DIR's files, byte for byte (sha256), no more and no fewer. The index can take a few minutes to list
a file just uploaded, so the check asks again every 15 seconds for up to ten minutes. Prints each
file's digest as the index gives it; exits 1 with the two listings if they differ.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

NAME = "poisson-prove"
INDEXES = {"pypi": "https://pypi.org", "testpypi": "https://test.pypi.org"}
ATTEMPTS = 40
PAUSE = 15


def built(folder: Path) -> dict[str, str]:
    """The sha256 of each file in ``folder``, by file name."""
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}


def served(url: str) -> dict[str, str]:
    """The sha256 of each file the index's JSON page lists, by file name; empty if it lists none."""
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return {f["filename"]: f["digests"]["sha256"] for f in json.load(response)["urls"]}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError):
        return {}


def problems(want: dict[str, str], got: dict[str, str], url: str) -> list[str]:
    """One line when the served files are not exactly the built ones; empty when they are."""
    if got == want:
        return []
    return [f"{url} lists {got}, the files are {want}"]


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] not in INDEXES:
        print(__doc__, file=sys.stderr)
        return 2
    index, folder, version = argv[0], Path(argv[1]), argv[2]
    url = f"{INDEXES[index]}/pypi/{NAME}/{version}/json"
    want = built(folder)
    got: dict[str, str] = {}
    for _ in range(ATTEMPTS):
        got = served(url)
        if set(got) >= set(want):
            break
        time.sleep(PAUSE)
    wrong = problems(want, got, url)
    if wrong:
        print("\n".join(wrong))
        return 1
    for name, digest in want.items():
        print(f"{index}: {name} sha256 {digest}")
    print(f"{index} serves these files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
