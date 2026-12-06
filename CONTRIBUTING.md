# Contributing

Thank you for helping. This page says how to set up a checkout, run the tests, and send a change.
[Architecture](https://github.com/poisson-labs/prove/blob/main/docs/architecture.md) says where a
change belongs.

## Set up

Prove needs Python 3.11 or later. Install the checkout with every extra and the development tools,
in a virtual environment of its own:

<!-- docs-check: skip: installs a checkout for development, run from its root -->
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[all,dev]"
```

## Running the tests

Two suites. Run the code suite before every pull request, and the math suite (the statistics,
marked `math`) when you change statistics code:

<!-- docs-check: skip: runs the test suites of a checkout -->
```bash
python -m pytest tests -n 10 -m "not math and not calibration and not backend and not slow"
python -m pytest tests -n 10 -m math
```

`-n` runs the tests in parallel (`pytest-xdist`); pick a number near your machine's cores. The code
suite takes a few minutes. Tests marked `calibration` are the slow statistical checks of the error
rates; tests marked `backend` call a real Modal or cloud account and never run unless you opt in.

Run each lane in the foreground. A test lane started as a background shell job ignores SIGINT, so
the interrupt tests go falsely red: the shell starts a background job with SIGINT ignored, pytest
and every process it starts inherit that, and a test that sends its sweep a Ctrl-C then waits for
an exit that never comes.

Tests marked `slow` take longer and some reach the package index: a browser check of the
dashboard's pages, every docs page run again from the built wheel in a fresh environment, and the
code suite with every requirement installed at its stated floor on Python 3.11. At the floors,
numpy and SciPy each start a BLAS thread pool in every process, so set `OPENBLAS_NUM_THREADS=1`
for this run or the parallel workers swamp the machine. The browser check needs Playwright's
engines:

<!-- docs-check: skip: runs the slow tests of a checkout -->
```bash
python -m playwright install chromium firefox webkit
OPENBLAS_NUM_THREADS=1 python -m pytest tests -n 6 -m "slow and not backend"
```

## CI

CI runs on GitHub's own runners, which cost nothing on a public repository. No job runs on a
machine of ours or reads a secret, and every action is pinned to a full commit SHA.

- **The gate** (`ci.yml`) runs on every pull request and every push to main: ruff, the format check
  on `src`, mypy, and the code suite on Linux with Python 3.11, cut into shards that run side by
  side, in under five minutes. A change to the statistics, a test of the math suite, or the version
  a statistics library resolves to also runs the math suite, without calibration and without
  anything slow, in two jobs. The release pull request (the one that changes the version) and the
  push to main after a change that ran the math suite also run `calibration`, every calibration
  test cut by test into eight jobs; an ordinary pull request does not, nightly does. A change to
  the Modal or cloud backend, to the command line, the core's operations, where a sweep runs
  (`_where.py`) or the terminal app (`_cli_app.py`), or to the backends' fakes or tests, also runs
  the backend tests, `backends`, in ten minutes: the fakes of Modal and of the cluster software,
  and the cluster's whole life on them. A change to the docs, the version or the CHANGELOG runs
  the gate alone. The job `gate` always runs and is the one check main requires; the
  job summary says why the math suite or the backend tests ran or not.
- **tasks-check** (in `ci.yml`, one more need of `gate`) runs Poisson Tasks' own Prove check,
  `scripts/release/prove_e2e.py` from Tasks' latest release tag, unedited, against Prove built from
  this tree. The check installs Prove from PyPI on purpose, so the job builds the wheel under a
  local version PyPI cannot hold and offers it through a pip config (`.github/lanes/tasks_check.py`);
  the job passes only when the check's last line names that version. It runs on every pull request,
  whatever it changes, and a red check closes the gate. It needs the network: PyPI, GitHub for the
  Tasks tag, and the tokenizer file the check fetches.
- **Nightly** (`nightly.yml`) runs everything slow: the code suite on every supported Python on Linux
  and macOS, the math suite and the slow tests on every supported Python, the floors run and the
  code suite in a Debian container. The two tests that run a suite of their own have a job each,
  alone on its runner: `floors`, and `home` (the whole suite with `HOME` at an empty folder, on
  every supported Python). No pull request waits on it. When it fails it opens an issue
  titled "Nightly run failed", or comments on the one already open, and a green night closes it.

Tests marked `backend` never run in CI. Each job's summary gives the tests it ran, its time against
the lane's budget, and its tests over 10 seconds. Every lane runs one pytest worker per core of its
runner.

## Releasing

A release is a version bump (`pyproject.toml` and `__version__`) and a dated CHANGELOG entry,
`## X.Y.Z — YYYY-MM-DD`, merged through the gate like any change. Then a signed tag on that merge:

<!-- docs-check: skip: tags and publishes a release -->
```bash
git tag -s vX.Y.Z -m vX.Y.Z && git push origin vX.Y.Z
```

The tag runs `release.yml`: it checks that the tag, the version and the CHANGELOG agree and that no
commit names an assistant or a personal address (`.github/lanes/history.py`), builds the sdist and the wheel from the tagged tree, runs the packaging and hygiene tests on those two files,
and publishes them to PyPI by trusted publishing. Beside `build`, the same `tasks-check` job as
the gate's runs Tasks' Prove check on a labelled build of the tagged tree, and `clean-install`
installs the built wheel into a fresh environment outside the checkout, runs `poisson-prove` there,
writes the keyless demo with `init --demo --with-setup` and plans it with `sweep --dry-run`
(`.github/lanes/clean_install.py`). Then `testpypi` uploads the same two files to TestPyPI and
`testpypi-check` checks that TestPyPI serves them byte for byte and that the wheel it serves
passes the same clean install. `publish` waits for all of these: a red job stops the release.
Both uploads run in the `pypi` environment, so each waits for its reviewer's approval. Nothing slow
runs at a release.

"Run workflow" on `release.yml` runs every job but `publish`. On a branch the `pypi`
environment refuses the two upload jobs, which deploys only from tags, so `build`, `tasks-check`
and `clean-install` are what a branch can check before a tag.

## The docs are tested

Every command block in the README and under `docs/` runs, from a folder of its own, and must do
what its page shows: each block carries a mark in an HTML comment on the line before it
(`run`, `skip: REASON`, or `file NAME`), and a block with no mark fails. A page's shown output is
checked by its verdict word and its line labels, never by its counts, which change from one sweep
to the next. The docs check under `tests/` defines the marks in its docstring. When you change a
command's output or its help, run the docs tests and update the pages they name.

A block that needs an account is marked `skip` with a reason that names the account ("needs your
own AWS account", "needs a Modal sign-in"). What such a block quotes from a cloud sweep is still
checked: the docs tests run its commands on the fakes of the cloud and compare the lines the same
way. No docs test reaches a cloud, Modal or the real cluster software.

## Snapshots

A few tests compare a page of the dashboard whole against a snapshot under `tests/snapshots/`,
and a screen of the terminal app whole (its rows and each cell's colour role) against one under
`tests/__snapshots__/`. They are the one place output is pinned whole; everywhere else a test pins
facts. When a change to a page or a screen is meant, rewrite the snapshots with the one command
that does so and review the diff in the pull request:

<!-- docs-check: skip: rewrites the snapshots of a checkout -->
```bash
python -m pytest tests -k snapshot --update-snapshots
```

## Rules the code keeps

- The core imports no network library and no optional package: `modal`, `burla`, `openai` and the
  OpenTelemetry SDK live behind their extras, and a bare install runs every verb locally.
- Prove makes no network call of its own: no telemetry, no update check. `serve` binds 127.0.0.1
  only.
- A test pins a fact, never prose. A test is changed only by a commit that says why, never to make
  a change pass.
- Frozen tests are read-only. A test written before the code it checks is not edited, skipped or
  marked to fail so that a change passes; if one looks wrong, say so in the pull request.
- Every requirement has a floor that the slow floors test installs and runs; raise one only with
  the reason in the commit.

## Sending a change

Commits are signed and their messages follow Conventional Commits (`feat:`, `fix:`, `docs:`,
`test:`, `chore:`), each saying in plain words what changed and why. One pull request per change,
with the tests that pin it, the docs it moves, and the suites green.
