"""Print O11's baseline: what ``sweep --try`` printed at main 35606d3, before named cases.

Run from the repository's root with main's code first on the path:

    PYTHONPATH=src:tests python tests/fixtures/try-main-35606d3/print_main.py

It builds the folder the test builds, runs ``print_main`` from the test module and writes
``printed.json`` beside this file.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

import test_lr_m5_one_conversation as m5


def main() -> None:
    with tempfile.TemporaryDirectory() as held, pytest.MonkeyPatch.context() as mp:
        for name in ("PROOFLOAD_STORE", "POISSON_PROVE_STORE", "COLUMNS", "LINES"):
            mp.delenv(name, raising=False)
        here = m5.make(Path(held), mp)
        printed = m5.print_main(here)
    out = Path(__file__).with_name("printed.json")
    out.write_text(json.dumps(printed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out} with {sys.executable} from {os.getcwd()}")


if __name__ == "__main__":
    main()
