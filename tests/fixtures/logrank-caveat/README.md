# What the log-rank caveat tests read

Under `--method logrank_bh`, a condition whose two runs differ much in size carries a caveat on the
level its verdict was counted at. The caveat adds two keys and one line and moves nothing else.
`tests/test_lc_logrank_caveat.py` holds a build to that with the files here.

- `documents/`, `checks.json` and `text/` are what the build before the caveat printed, at the
  commit `index.json` names, for the pairs `tests/lc_support.py` writes: every `diff --json`
  document, `check`'s exit code, `passed` and `verdict` under each `--fail-on`, and the text of
  `diff`, `diff --full` and `check`. The quickstart texts come from a copy of
  `../stability-0.5.0/work/quickstart-runs`. `index.json` lists each command.
- They were printed by `python tests/fixtures/logrank-caveat/print_documents.py`, run from the
  repository's root. Do not print them again with a later build: they record what must not move.
- `pages.json` is the text each docs page carries for the caveat. `from N` stands for "from" and the
  release that first carries it.
