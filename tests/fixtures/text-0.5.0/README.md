# The text Poisson Prove 0.5.0 printed

What `tests/test_lr_m2_facts.py` holds a build to for F10 of the lab release's module M2 ("no
text moves"): the bytes Poisson Prove 0.5.0 wrote to stdout, without `--json`, for the commands
whose JSON gains keys in 0.6.0.

- `printed/NAME.txt`: one command's stdout, 10 files: `runs` over each of the four stores of
  the stability corpus (`../stability-0.5.0/work`), a sweep's plan with and without a `[cost]`
  table, its done block with and without one, the done block of a paired sweep, and the block of
  a sweep stopped by `--max-rollouts`.
- `text.json`: each command's words and exit code, and what printed them.
- `print_text.py`: the script that printed all of it, once. No test runs it.

It was printed on 2026-11-30 from the wheel on PyPI, `poisson_prove-0.5.0-py3-none-any.whl`
(sha256 `0683754e6eaf443b31764350561c111805104b3e10bcdceefad27bf24839891d`), in a fresh virtualenv
on Python 3.11.15, macOS on arm64. Each sweep was given `--name` and `--salt`, so a build prints
the same lines but for the two durations of a done block, which the test takes out of both sides.

Nothing here is edited by hand.
