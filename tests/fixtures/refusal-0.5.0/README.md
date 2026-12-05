# The power gate's refusals in text, as Poisson Prove 0.5.0 printed them

`printed.json` holds, for each command `print_refusals.py` names, the stdout, stderr and exit code
that Poisson Prove 0.5.0 (the wheel from PyPI, in a virtualenv of its own, Python 3.12, macOS
arm64) printed for the four refusals of the power gate, each as `--dry-run` and as `--yes`, and
the paired one under `--try`, none of them with `--json`.

It was printed once with

    python -I print_refusals.py <out>

run by that virtualenv's interpreter, and `<out>/printed.json` copied here. No test runs the
script: `tests/test_lr_m4_refusal.py` imports its specs and commands, runs the same commands with
this checkout, and compares the bytes.
