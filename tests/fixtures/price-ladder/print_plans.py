"""Prints the plans of ``PLANS`` in ``tests/test_pl_price_ladder.py`` as the command under this
interpreter gives them, and keeps them in ``plans.json`` beside this file. They were kept from the
commit before ``sweep --ladder``, so that a test can hold that the option moved none of them; run it
again only for a change that means to move one.

    python tests/fixtures/price-ladder/print_plans.py
"""

import importlib
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

ladder = importlib.import_module("test_pl_price_ladder")

with tempfile.TemporaryDirectory() as made:
    os.environ["HOME"] = made
    os.environ.pop("POISSON_PROVE_STORE", None)
    folders = Path(ladder.make_folders(Path(made)))
    kept = {name: ladder.printed(folders, name) for name in ladder.PLANS}
(HERE / "plans.json").write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
