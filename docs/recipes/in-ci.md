# In CI

Make a change to the agent fail the build when it makes the agent fail more often. `check` is the
gate: it compares the baseline run with the candidate over the events you name and exits 4 when a
condition counted as worse, is lost, as when the agent now crashes in all its episodes, has no
episode that can be paired, or has no answers, as when the provider refused every call; otherwise it
exits 0. This page gives every file a GitHub repository needs beside your agent and its `prove.toml`:
a comment script and two workflows.

<!-- docs-check: setup quickstart -->

## The gate

On the example's two runs, a gate on time-outs fails, because the patch runs out of tool calls
more often where tools fail most. The exit code is 4:

<!-- docs-check: run -->
```console
$ poisson-prove check --event timeout  # exits 4
failed  timeout: … worse, … safer in 9 conditions; fail on worse; failed in task_id refund · tool_fail_rate 0.55 (paired test on shared seeds)
  method  paired test on shared seeds (McNemar), the default for runs paired at sweep time
  comparison  trade
…
```

Exit codes mean one thing each, so a CI step can tell them apart: 0 passed, 4 failed, 1 refused
(nothing was compared, such as an event neither run declares or holds), 2 a wrong command line, 3 an
unexpected failure.

## A comment for the pull request

`--json` prints the same result as one document. `make_comment.py`, at the root of your repository,
turns it into the comment: the verdict, its sentence, and the conditions that counted, each with the
share of either run's episodes that ended in the event (under the paired test, of the matched pairs).
A pass says what size of change it would have caught, and a job that compared nothing what to do.
No comment repeats an error's own text: GitHub hides secrets in a job's log, and not in a comment.

<!-- docs-check: file make_comment.py -->
```python
import json
import math
import os
import sys
from pathlib import Path


def name(cell):
    return " · ".join(f"{axis} {value}" for axis, value in cell["config"].items())


def could_miss(events):
    """The change for the worse a pass would have caught 4 times in 5, in points, and where it catches none."""
    points, blind = set(), []
    for event, e in events.items():
        key = "mde_fall" if e["kind"] == "success" else "mde_rise"
        for cell in e["cells"]:
            size = cell.get(f"{key}_verdict", cell[key])
            if size is not None:
                points.add(math.ceil(round(size * 100, 6)))
            elif cell.get(f"{key}_note") != "no room":  # where every episode failed already, nothing can get worse
                blind.append(f"{event} in {name(cell)}")
    if points:
        size = f"{min(points)} to {max(points)}" if len(points) > 1 else f"{min(points)}"
        which = ", depending on the condition," if len(points) > 1 else ""
        yield f"This check would catch one condition failing {size} percentage points more often{which} 4 times in 5. A smaller change can pass."
    if blind:
        yield f"No change for the worse, however large, is caught 4 times in 5 for: {'; '.join(blind)}."


path = sys.argv[1]
steps = json.loads(os.environ.get("STEPS", "{}"))
ended = {step: result["outcome"] for step, result in steps.items()}
main = "main at " + steps.get("base", {}).get("outputs", {}).get("sha", "")[:7]
if ended.get("baseline") == "failure":
    print(f"**Prove: nothing was compared**\n\nThe run of {main}, which this pull request is compared with, is not stored. "
          "If that commit's `prove-baseline` job is still running, wait for it; if not, re-run it. Then re-run this job.")
elif ended.get("sweep") == "failure":
    print("**Prove: nothing was compared**\n\nThe sweep stopped. The usual cause is a change that makes the agent raise an error "
          "in every run. On your machine `poisson-prove sweep --yes` stops the same way, and its last line is the command that shows the error.")
elif ended.get("check") == "skipped":
    print("**Prove: nothing was compared**\n\nThe job stopped before the sweep.")
elif not (text := Path(path).read_text(encoding="utf-8")).strip():
    print(f"**Prove: refused**\n\nThe check compared nothing, so {path} is empty. The job's log says why.")
else:
    result = json.loads(text)
    print(f"**Prove: {result['verdict']}**\n")
    if result["passed"] and result["fail_on"] in ("worse", "any"):
        print("No condition counted as worse.", *could_miss(result["by_event"]), end="\n\n")
    print(result["sentence"].rsplit(" (", 1)[0] + (f"; compared with {main}" if steps else ""))
    counted = [(event, cell) for event, e in result["by_event"].items() for cell in e["cells"] if cell.get("holm_one_sided", cell["holm"])]
    if counted:
        print("\n| event | condition | before | after | change |\n|---|---|---|---|---|")
    for event, cell in counted:
        # The shares the test compared, so the change is their difference.
        before, after = ("–" if s is None else f"{s['value']:.0%}" for s in (cell["share_a"], cell["share_b"]))
        print(f"| {event} | {name(cell)} | {before} | {after} | {cell['verdict']} |")
if "LOG" in os.environ:
    print(f"\n[The job's log]({os.environ['LOG']})")
```

The failing gate, a passing one and a refused one:

<!-- docs-check: run -->
```console
$ poisson-prove check --event timeout --json > check.json  # exits 4
$ python make_comment.py check.json
**Prove: failed**
timeout: … worse, … safer in 9 conditions; fail on worse; failed in task_id refund · tool_fail_rate 0.55
| event | condition | before | after | change |
…
$ poisson-prove check --event violated --json > check.json
$ python make_comment.py check.json
**Prove: passed**
No condition counted as worse. This check would catch one condition failing … to … percentage points more often, depending on the condition, 4 times in 5. A smaller change can pass.
violated: … worse, … safer in 9 conditions; fail on worse
…
$ poisson-prove check --event unresolved --json > check.json  # exits 1
…
$ python make_comment.py check.json
**Prove: refused**
…
```

## The workflows

In CI the sweep runs piped, so it needs `--yes`. Two files go in `.github/workflows/`. Keep
`prove-runs/` out of git, or `--pair-with latest` could take a committed run for the baseline:

<!-- docs-check: run -->
```bash
mkdir -p .github/workflows
echo "prove-runs/" >> .gitignore
```

The baseline is the run of your main branch. `prove-baseline.yml` sweeps on every push to main and
keeps the store in GitHub's cache under that commit:

<!-- docs-check: file .github/workflows/prove-baseline.yml -->
```yaml
name: prove-baseline
on:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  baseline:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-python@5fda3b95a4ea91299a34e894583c3862153e4b97 # v7.0.0
        with:
          python-version: "3.12"
      - run: pip install poisson-prove
      - run: poisson-prove sweep --yes
      - uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0
        with:
          path: prove-runs
          key: prove-baseline-${{ github.sha }}
```

`prove.yml` restores the baseline of the main the pull request is merged into, sweeps the pull
request's code paired with it, gates, and comments:

<!-- docs-check: file .github/workflows/prove.yml -->
```yaml
name: prove
on: pull_request
permissions:
  contents: read
  pull-requests: write
concurrency:
  group: prove-${{ github.ref }}
  cancel-in-progress: true
jobs:
  prove:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-python@5fda3b95a4ea91299a34e894583c3862153e4b97 # v7.0.0
        with:
          python-version: "3.12"
      - run: pip install poisson-prove
      - id: base
        run: |
          set -- $(git cat-file -p HEAD | sed -n '/^$/q; s/^parent //p')
          if [ $# -ne 2 ]; then echo "::error::not the pull request's merge commit: $# parents, expected 2"; exit 1; fi
          echo "sha=$1" >> "$GITHUB_OUTPUT"
      - id: baseline
        uses: actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6.1.0
        with:
          path: prove-runs
          key: prove-baseline-${{ steps.base.outputs.sha }}
          fail-on-cache-miss: true
      - id: sweep
        run: poisson-prove sweep --yes --pair-with latest
      - id: check
        run: poisson-prove check --event unresolved --event timeout --json > check.json
      - if: ${{ !cancelled() }}
        run: python make_comment.py check.json > comment.md && cat comment.md >> "$GITHUB_STEP_SUMMARY"
        env:
          LOG: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}/job/${{ job.check_run_id }}
          STEPS: ${{ toJSON(steps) }}
      - if: ${{ !cancelled() && github.event.pull_request.head.repo.full_name == github.repository }}
        run: gh pr comment "$PR" --repo "$GITHUB_REPOSITORY" --body-file comment.md --edit-last --create-if-none
        env:
          GH_TOKEN: ${{ github.token }}
          PR: ${{ github.event.pull_request.number }}
```

**The events are yours.** `unresolved` and `timeout` are the support bot's, from
[Your own agent](../your-own-agent.md): name the failures your own spec's `[declare]` table lists. On
the quickstart's runs `unresolved` is refused with exit 1.

**So is the install line.** The sweep imports your agent from the checkout, which need not be a
package. Add what the agent imports in both files, as `-r requirements.txt`, or `-e .` where there is
a `pyproject.toml`. A model key goes in the CI's secrets, as for any test that calls the model.

Merge the files to main first: no pull request can pass before main has a baseline. What the steps do:

- `base` finds the main to compare with. GitHub's checkout merges the pull request into main, and that
  main is the merge's first parent. `pull_request.base.sha` can still name the main the pull request
  was opened on, and would count everyone's merges since as its change. On any checkout but such a
  merge the step stops the job.
- `check` is the gate: its exit 4 fails the job. A sweep that stopped fails it too, and so does a
  baseline that is not stored: main's job for that commit is still running, or failed, or GitHub
  removed its cache, unused for seven days. Wait for that job or re-run it, then re-run this one: a
  re-run checks out the same merge. After 30 days GitHub re-runs nothing: push to main, then update
  the pull request's branch.
- The comment goes on the run's summary page and on the pull request, but for a fork's, whose token is
  read-only. A new push edits it. `--edit-last` takes the last comment of `github-actions[bot]`,
  whichever workflow wrote it, and can overwrite another one's: where another workflow comments too,
  drop `--edit-last --create-if-none`, and each push adds a comment instead.

**A pull request that passed keeps its green mark when main moves:** its job sees a new merge only
after a push or GitHub's *Update branch* button, and no step can change that. To let in only what
passed against today's main, require the `prove` check and turn on *Require branches to be up to date
before merging* in main's branch protection.

Keep the spec, the target and the replicates the same on both sides, or the two runs will not
have the same conditions to compare. The gate fails on a condition only the baseline has, and names
it, so a pull request that renames or removes a condition fails until the baseline has the same
ones: sweep both sides with the new spec in the pull request's own job.

A pull request that adds a condition passes if nothing else fails the gate. The first line names the
new condition as not compared, and it is compared from the next baseline on; with no outcome in any
of its episodes, the gate fails. More conditions need more replicates on both sides: when the baseline
has too few, `sweep` refuses with exit 1 and says how many it needs. Sweep the baseline with more than
its own conditions need to leave room.

A baseline swept while the provider refused every call has [no answers](../commands/check.md), and
every pull request compared with it fails until main is swept again.

## What this does not tell you

That nothing got worse. `passed` says no condition counted as worse, and the comment what size of
change in one condition would have been caught 4 times in 5. Runs too small to see much pass too:
where `diff` says [`too small to tell`](when-it-says-too-small-to-tell.md), go by that size.

Nor whether main's run is still a fair baseline. A model's answers drift with its version and its
provider's load, so a baseline swept weeks ago differs from today's run in more than your change.
Re-sweep the baseline when the model or the provider changes, and when in doubt run both sides in
the same job.
