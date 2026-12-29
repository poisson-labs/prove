# The stability corpus, printed by Poisson Prove 0.5.0

What `tests/test_lr_m1_contract.py` and `tests/test_lr_m1_names.py` compare a build with: the
documents Poisson Prove 0.5.0 printed, and the stores it printed them from.

- `documents/NAME.json`: the bytes one command wrote to stdout, 45 documents.
- `corpus.json`: each command's words, its exit code and its document, and what printed them.
  A command with no document is a step a later sweep needs.
- `work/`: the folder the commands ran in. The sweep specs, `stability_targets.py` (rollouts that
  call no model and no network), `prove.toml` as `poisson-prove init --example` wrote it, and the
  four stores (`quickstart-runs`, `words-runs`, `kindless-runs`, `listing-runs`).
- `print_corpus.py`: the script that printed all of it, once. No test runs it.

It was printed on 2026-11-28 from the wheel on PyPI,
`poisson_prove-0.5.0-py3-none-any.whl` (sha256
`0683754e6eaf443b31764350561c111805104b3e10bcdceefad27bf24839891d`), installed alone into a fresh
virtualenv on Python 3.11.15, macOS on arm64, with numpy 2.4.6, scipy 1.17.1, pandas 3.1.1 and
pyarrow 26.0.1.

Nothing here is edited by hand, but for the `error` column of the run
`work/listing-runs/20261128T153344Z-33dc`: the two folders its traceback names are written `/work`.
To print the corpus again, run `print_corpus.py` with the interpreter of a virtualenv that holds
`poisson-prove==0.5.0`; the run ids and times will be new ones, so every document changes with them.
