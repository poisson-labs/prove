"""Print the stability corpus from an installed Poisson Prove 0.5.0.

Run once, by the interpreter of a fresh virtualenv that holds ``poisson-prove==0.5.0`` from PyPI::

    /path/to/venv/bin/python print_corpus.py

It copies ``work/`` (the specs and the rollouts) to a temporary folder, runs every command of
``COMMANDS`` there in order, and writes back the stores the commands made (``work/*-runs``), each
document a command printed (``documents/NAME.json``, the bytes of its stdout) and ``corpus.json``
(each command's words, exit code and document, and what printed them). No model, no network, no
key. ``tests/test_lr_m1_promise.py`` reads what this leaves and never runs it.
"""

from __future__ import annotations

import hashlib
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
VERSION = "0.5.0"
MOCK = "poisson_prove.examples.mock_agent"
T = "stability_targets"

#: Every sweep that stores rows writes them as one part, so a store is a few small files.
STORED = ("--yes", "--json", "--batch-size", "4096")


def sweep(spec: str, store: str, name: str, *more: str) -> tuple[str, ...]:
    return ("sweep", spec, *STORED, "--store", store, "--name", name, *more)


def paired(spec: str, store: str, name: str, target: str, *more: str) -> tuple[str, ...]:
    return sweep(spec, store, name, "--target", f"{T}:{target}", "--pair-with", "base", *more)


Q, W, K, L = "quickstart-runs", "words-runs", "kindless-runs", "listing-runs"

#: (name, words after ``poisson-prove``). A name starting ``_`` is a step whose document is not
#: kept: it only makes a run a later command reads.
COMMANDS: list[tuple[str, tuple[str, ...]]] = [
    # The quickstart, as its page types it, into a store of its own.
    ("_quickstart-init", ("init", "--example")),
    ("_quickstart-a", ("sweep", *STORED, "--store", Q)),
    ("_quickstart-b", ("sweep", *STORED, "--store", Q, "--target", f"{MOCK}:rollout_patched", "--pair-with", "latest")),
    ("diff-quickstart", ("diff", "--json", "--store", Q)),
    ("diff-quickstart-fisher", ("diff", "--json", "--store", Q, "--method", "fisher_bh")),
    ("diff-quickstart-mcnemar", ("diff", "--json", "--store", Q, "--method", "mcnemar_bh")),
    ("diff-quickstart-logrank", ("diff", "--json", "--store", Q, "--method", "logrank_bh")),
    ("diff-quickstart-event", ("diff", "--json", "--store", Q, "--event", "violated")),
    ("diff-quickstart-q", ("diff", "--json", "--store", Q, "--q", "0.01")),
    ("diff-quickstart-all-methods", ("diff", "--json", "--store", Q, "--methods", "all")),
    ("diff-quickstart-reversed", ("diff", "latest", "previous", "--json", "--store", Q)),
    ("check-worse-passed", ("check", "--event", "violated", "--fail-on", "worse", "--json", "--store", Q)),
    ("check-worse-failed", ("check", "latest", "previous", "--event", "violated", "--fail-on", "worse", "--json", "--store", Q)),
    ("check-any-failed", ("check", "--event", "violated", "--fail-on", "any", "--json", "--store", Q)),
    ("check-higher-passed", ("check", "--event", "violated", "--fail-on", "higher", "--json", "--store", Q)),
    ("check-higher-failed", ("check", "latest", "previous", "--event", "violated", "--fail-on", "higher", "--json", "--store", Q)),
    ("check-lower-failed", ("check", "--event", "violated", "--fail-on", "lower", "--json", "--store", Q)),
    ("check-lower-passed", ("check", "latest", "previous", "--event", "violated", "--fail-on", "lower", "--json", "--store", Q)),
    ("check-default", ("check", "--event", "violated", "--event", "timeout", "--json", "--store", Q)),
    ("runs-quickstart", ("runs", "--json", "--store", Q)),
    # One design, declared kinds: a baseline and the runs compared with it.
    # The salts are given, so printing the corpus again gives the same seeds and the same counts.
    ("_words-base", sweep("kinds.toml", W, "base", "--salt", "5eed5eed5eed5eed")),
    ("_words-safer", paired("kinds.toml", W, "safer", "rollout_safer")),
    ("_words-worse", paired("kinds.toml", W, "worse", "rollout_worse")),
    ("_words-trade", paired("kinds.toml", W, "trade", "rollout_trade")),
    ("_words-same", paired("kinds.toml", W, "same", "rollout")),
    ("_words-graded", paired("kinds.toml", W, "graded", "rollout_graded")),
    ("_words-fresh", sweep("kinds.toml", W, "fresh", "--salt", "0ddba11c0ffee000")),
    ("_words-fewer-conditions", paired("fewer.toml", W, "fewer-conditions", "rollout_safer")),
    ("_words-fewer-replicates", paired("kinds.toml", W, "fewer-replicates", "rollout_safer", "--replicates", "100", "--max-mde", "1")),
    ("_words-noted-before", paired("kinds.toml", W, "noted-before", "rollout", "--note", "the prompt as it was")),
    ("_words-noted-after", paired("kinds.toml", W, "noted-after", "rollout_safer", "--note", "the prompt asks for a check first")),
    ("_words-tiny-a", sweep("tiny.toml", W, "tiny-a", "--max-mde", "1", "--salt", "7e57ab1e7e57ab1e")),
    ("_words-tiny-b", sweep("tiny.toml", W, "tiny-b", "--max-mde", "1", "--target", f"{T}:rollout", "--pair-with", "tiny-a")),
    ("diff-safer", ("diff", "base", "safer", "--json", "--store", W)),
    ("diff-worse", ("diff", "base", "worse", "--json", "--store", W)),
    ("diff-trade", ("diff", "base", "trade", "--json", "--store", W)),
    ("diff-graded", ("diff", "base", "graded", "--json", "--store", W)),
    ("diff-no-significant-change", ("diff", "base", "same", "--json", "--store", W)),
    ("diff-different-salts", ("diff", "base", "fresh", "--json", "--store", W)),
    ("diff-fewer-conditions", ("diff", "base", "fewer-conditions", "--json", "--store", W)),
    ("diff-fewer-replicates", ("diff", "base", "fewer-replicates", "--json", "--store", W)),
    ("diff-notes", ("diff", "noted-before", "noted-after", "--json", "--store", W)),
    ("diff-too-small-to-tell", ("diff", "tiny-a", "tiny-b", "--json", "--store", W)),
    ("check-any-passed", ("check", "base", "same", "--event", "violated", "--fail-on", "any", "--json", "--store", W)),
    ("check-notes", ("check", "noted-before", "noted-after", "--event", "violated", "--json", "--store", W)),
    # The same design with no kind declared: the kindless words.
    ("_kindless-base", sweep("kindless.toml", K, "base", "--salt", "5eed5eed5eed5eed")),
    ("_kindless-lower", paired("kindless.toml", K, "lower", "rollout_safer")),
    ("_kindless-higher", paired("kindless.toml", K, "higher", "rollout_worse")),
    ("_kindless-mixed", paired("kindless.toml", K, "mixed", "rollout_trade")),
    ("diff-kindless-lower", ("diff", "base", "lower", "--json", "--store", K)),
    ("diff-kindless-higher", ("diff", "base", "higher", "--event", "violated", "--json", "--store", K)),
    ("diff-kindless-mixed", ("diff", "base", "mixed", "--json", "--store", K)),
    ("check-kindless-any-failed", ("check", "base", "lower", "--event", "violated", "--fail-on", "any", "--json", "--store", K)),
    # The plans.
    ("sweep-plan-with-cost", ("sweep", "prove.toml", "--dry-run", "--json", "--store", "no-runs")),
    ("sweep-plan-no-cost", ("sweep", "kinds.toml", "--dry-run", "--json", "--store", "no-runs")),
    ("sweep-plan-paired", ("sweep", "kinds.toml", "--dry-run", "--json", "--store", W, "--target", f"{T}:rollout_safer", "--pair-with", "base")),
    ("sweep-plan-one-conversation", ("sweep", "one.toml", "--dry-run", "--json", "--store", "no-runs", "--max-mde", "1")),
    # A store to list: an empty one, then a noted run, a paired run, a resumed run, a partial run,
    # a run whose every rollout raised, and a run that stopped early.
    ("runs-empty", ("runs", "--json", "--store", "empty-runs")),
    ("sweep-done", sweep("listing.toml", L, "noted", "--max-mde", "1", "--note", "the first run of the list")),
    ("sweep-done-paired", sweep("listing.toml", L, "paired", "--max-mde", "1", "--target", f"{T}:rollout_safer", "--pair-with", "noted")),
    ("_listing-resumed-start", sweep("listing.toml", L, "resumed", "--max-mde", "1", "--max-rollouts", "5")),
    ("sweep-done-resumed", ("sweep", "listing.toml", "--resume", "resumed", *STORED, "--store", L, "--max-mde", "1")),
    ("sweep-stopped-max-rollouts", sweep("listing.toml", L, "partial", "--max-mde", "1", "--max-rollouts", "5")),
    ("sweep-stopped-every-rollout-raised", sweep("listing.toml", L, "raised", "--max-mde", "1", "--target", f"{T}:rollout_raises")),
    ("_listing-stopped-early", sweep("listing.toml", L, "stopped-early", "--max-mde", "1", "--max-rollouts", "5")),
    ("_listing-mark-stopped", ("<mark_stopped>", L, "stopped-early", "first_batch_errored")),
    ("sweep-try", ("sweep", "listing.toml", "--try", "--yes", "--json", "--store", "no-runs", "--max-mde", "1")),
    ("runs-listing", ("runs", "--json", "--store", L)),
]

ENV_KEPT = ("PATH", "TMPDIR", "LANG", "LC_ALL")


def main() -> int:
    import poisson_prove

    installed = importlib.metadata.version("poisson-prove")
    origin = Path(poisson_prove.__file__).resolve()
    if installed != VERSION or "site-packages" not in origin.parts:
        print(f"this interpreter holds poisson-prove {installed} at {origin}; the corpus is {VERSION}'s, from a wheel", file=sys.stderr)
        return 1
    command = Path(sys.executable).with_name("poisson-prove")
    base = Path(tempfile.mkdtemp(prefix="stability-corpus-"))
    work, home = base / "work", base / "home"
    home.mkdir()
    shutil.copytree(HERE / "work", work, ignore=shutil.ignore_patterns("*-runs", "__pycache__", "prove.toml"))
    (work / "empty-runs").mkdir()
    env = {key: os.environ[key] for key in ENV_KEPT if key in os.environ}
    env.update(HOME=str(home), PYTHONPATH=str(work), NO_COLOR="1", PYTHONIOENCODING="utf-8", PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1")
    documents = HERE / "documents"
    shutil.rmtree(documents, ignore_errors=True)
    documents.mkdir()
    index = []
    for name, words in COMMANDS:
        if words[0] == "<mark_stopped>":
            # What a remote sweep does when its first stored batch has no outcome, through the
            # store's own method: the one way a run's manifest comes to record ``stopped_by``.
            _, store, run, why = words
            script = (
                "import sys; from poisson_prove import compare; from poisson_prove.store import Store; "
                "store, run, why = sys.argv[1:]; Store(store).mark_stopped(compare.resolve(store, run), why)"
            )
            subprocess.run([sys.executable, "-c", script, store, run, why], cwd=work, env=env, check=True)
            continue
        done = subprocess.run([str(command), *words], cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True)
        print(f"{done.returncode:>3}  {name}", file=sys.stderr)
        if name.startswith("_"):
            if done.returncode not in (0, 3):
                print(done.stderr.decode("utf-8", "replace"), file=sys.stderr)
                return 1
            if name.startswith("_listing-"):
                # A step a later sweep of the list needs, kept so the sweeps can be run again in order.
                index.append({"name": name, "argv": list(words), "exit": done.returncode, "document": None})
            continue
        (documents / f"{name}.json").write_bytes(done.stdout)
        json.loads(done.stdout)
        index.append({"name": name, "argv": list(words), "exit": done.returncode, "document": f"documents/{name}.json"})
    for store in sorted(work.glob("*-runs")):
        kept = HERE / "work" / store.name
        shutil.rmtree(kept, ignore_errors=True)
        if store.name != "empty-runs":
            shutil.copytree(store, kept)
    shutil.copyfile(work / "prove.toml", HERE / "work" / "prove.toml")
    wheel = next((Path(str(f.locate())) for f in importlib.metadata.files("poisson-prove") or () if str(f).endswith("RECORD")), None)
    printed_by = {
        "poisson-prove": installed,
        "record_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest() if wheel else None,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        **{dist: importlib.metadata.version(dist) for dist in ("numpy", "scipy", "pandas", "pyarrow")},
    }
    corpus = {"printed_by": printed_by, "env": {k: env[k] for k in ("NO_COLOR", "PYTHONIOENCODING")}, "commands": index}
    (HERE / "corpus.json").write_text(json.dumps(corpus, indent=2) + "\n", encoding="utf-8")
    shutil.rmtree(base, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
