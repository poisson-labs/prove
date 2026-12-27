# What a sweep's start answered, printed and wrote in Poisson Prove 0.7.5

`tests/test_sweep_start.py` holds this checkout to these files.

- `designs.json`: the power gate's reading of 352 designs, every field but `worst_power`, which no
  command prints or records.
- `commands.json`: the exit code, stdout and stderr of fourteen commands, each as text and with
  `--json`: ten plans, some of them refused, then `diff`, `check` and `runs --baseline` on a run of the
  quickstart's design and the patched agent's run paired with it. What is each run's own (its id, salt
  and day, the version that made it, where Prove is installed) is written `...` or `RUN`.
- `files.json`: the files a dry run and a whole sweep left, in the working folder and in empty home,
  cache, state and temporary folders.
- `_limits.py`: 0.7.5's own module, byte for byte, which the tests load beside the checkout's. Some
  comparisons are made exactly at one of its powers, whose last digit depends on the machine, so they
  are worked out where the test runs and not kept. It is

      git show v0.7.5:src/poisson_prove/_limits.py

The three JSON files were printed once, by a checkout of the tag `v0.7.5` installed in a virtualenv of
its own (Python 3.11, numpy 2.4.6, scipy 1.17.1, macOS arm64), with

    python -I tests/fixtures/sweep-start-0.7.5/print_main.py <out>

run by that virtualenv's interpreter, and copied here from `<out>`. No test runs the script's `main`:
the test imports its designs, commands and helpers.
