"""Print the documents and texts ``tests/test_lc_logrank_caveat.py`` holds a later build to.

Run once, from the repository's root, by the build the files are to record:

    python tests/fixtures/logrank-caveat/print_documents.py

It writes every pair of ``tests/lc_support.py`` into a scratch folder, runs the commands listed in
``index.json`` in process, and keeps what each printed: ``documents/<name>.json`` is the output of
``diff --json``; ``checks.json`` is ``check``'s exit code, ``passed`` and ``verdict`` under each
``--fail-on``; ``text/<name>.txt`` is the output of ``diff``, ``diff --full`` and ``check`` as text.
The quickstart texts are read from a copy of ``tests/fixtures/stability-0.5.0/work/quickstart-runs``.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TESTS = HERE.parents[1]
sys.path.insert(0, str(TESTS))

import lc_support as lc  # noqa: E402

QUICKSTART = TESTS / "fixtures" / "stability-0.5.0" / "work" / "quickstart-runs"
QUICKSTART_TEXTS = {
    "quickstart-diff": ("diff",),
    "quickstart-diff-full": ("diff", "--full"),
    "quickstart-check": ("check", "--event", "violated"),
}


def main() -> None:
    scratch = Path(tempfile.mkdtemp(prefix="lc-print-"))
    os.environ["HOME"] = str(scratch / "home")
    (scratch / "home").mkdir()
    root = lc.build(scratch / "stores")
    for folder in ("documents", "text"):
        shutil.rmtree(HERE / folder, ignore_errors=True)
        (HERE / folder).mkdir()
    commands: dict[str, list[str]] = {}
    checks: dict[str, dict[str, dict[str, object]]] = {}

    def keep(folder: str, name: str, store: Path, argv: list[str], codes: tuple[int, ...] = (0,)) -> lc.Result:
        ran = lc.prove(store, *argv)
        assert ran.code in codes, (name, ran.code, ran.err)
        assert str(scratch) not in ran.out, name
        commands[f"{folder}/{name}"] = argv
        suffix = "json" if folder == "documents" else "txt"
        (HERE / folder / f"{name}.{suffix}").write_text(ran.out, encoding="utf-8")
        return ran

    for name, world, method in lc.COMPARISONS:
        store = lc.store_of(root, world, method)
        keep("documents", name, store, [*lc.diff_argv(world, method), "--json"])
        keep("text", f"{name}-diff", store, lc.diff_argv(world, method))
        keep("text", f"{name}-diff-full", store, [*lc.diff_argv(world, method), "--full"])
        keep("text", f"{name}-check", store, lc.check_argv(world, method, "any"), (0, 4))
        checks[name] = {}
        for fail_on in lc.FAIL_ON:
            ran = lc.prove(store, *lc.check_argv(world, method, fail_on), "--json")
            assert ran.code in (0, 4), (name, fail_on, ran.code, ran.err)
            doc = lc.strict(ran.out)
            checks[name][fail_on] = {"code": ran.code, "passed": doc["passed"], "verdict": doc["verdict"]}
    keep("documents", "rise-all-methods", lc.store_of(root, "rise", "mcnemar_bh"),
         ["diff", lc.A_ID, lc.B_ID, *lc.events_of("rise"), "--methods", "all", "--json"])

    work = scratch / "work"
    work.mkdir()
    shutil.copytree(QUICKSTART, work / "quickstart-runs")
    with contextlib.chdir(work):
        for name, argv in QUICKSTART_TEXTS.items():
            keep("text", name, Path("quickstart-runs"), list(argv))

    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=TESTS, capture_output=True, text=True, check=True).stdout.strip()
    index = {
        "printed_by": {
            "poisson-prove": importlib.metadata.version("poisson-prove"),
            "commit": commit,
            "python": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
            **{dist: importlib.metadata.version(dist) for dist in ("numpy", "scipy", "pandas")},
        },
        "command": "python tests/fixtures/logrank-caveat/print_documents.py",
        "commands": {name: ["poisson-prove", "--store", "<the pair's store>", *argv] for name, argv in sorted(commands.items())},
    }
    (HERE / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    (HERE / "checks.json").write_text(json.dumps(checks, indent=1) + "\n", encoding="utf-8")
    shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
