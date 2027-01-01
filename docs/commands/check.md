# `poisson-prove check`

The comparison `diff` makes, as a gate: it reads the events you name and exits 0 when the
comparison passes and 4 when it fails, so a pipeline can stop on a change for the worse. It never
infers its events: a gate whose meaning changed when a new outcome appeared would not be a gate.

The gate also fails when a condition is lost: its episodes all errored in one of the runs or in
both, or only the first run has it. There is nothing to compare there, so a change that stops the
agent from running at all would otherwise pass. A condition only the second
run has, with an outcome in at least one episode, is not lost: the first line names it as not
compared, and the gate can pass when it has an answer (below). It does count as lost when the first
run is partial, because that run may have stopped before it reached the condition.

And it fails when a condition it compares has no answers in one of the runs or in both, or when a
condition only the second run has has none in that run. An answer is an episode that ended in an
outcome the run declares a failure or a success. When a provider refuses every call, an agent that
catches the error ends each episode in an outcome such as `api_error`, declared neither: nothing
moved between two such runs, and nothing was measured either. The gate asks this only of a run whose
`[declare]` table names at least one failure and at least one success, since with one of the two
nothing says which other endings are answers, and only when it reads an outcome that run declares a
failure or a success: `check --event api_error --fail-on higher` is not failed by it. The paired test
reads only the replicates that have an outcome in both runs, so under it a condition whose matched
pairs hold no answer in a run fails too, though the run had one elsewhere.

<!-- docs-check: setup quickstart -->

## Help

<!-- docs-check: run -->
```console
$ poisson-prove check --help
usage: poisson-prove check [-h] --event NAME
                           [--method {fisher_bh,mcnemar_bh,logrank_bh}]
                           [--q Q] [--fail-on {worse,any,higher,lower}]
                           [--json] [--save] [--store PATH] [--plain]
                           [--debug]
                           [RUN ...]

Gate on a comparison of two runs over the events you name: passed exits 0 and
failed exits 4, so a pipeline can stop on a change for the worse.

positional arguments:
  RUN                   the baseline and the candidate (default: previous and
                        latest)

options:
  -h, --help            show this help message and exit
  --event NAME          an outcome that counts as the event; repeatable
                        (required: a gate never infers its events; omitted:
                        lists the events the runs carry; no default)
  --method {fisher_bh,mcnemar_bh,logrank_bh}
                        the per-condition test: fisher_bh treats the two runs
                        as separate samples, mcnemar_bh pairs them on their
                        shared seeds, logrank_bh is time to the event
                        (default: mcnemar_bh for runs paired at sweep time,
                        else fisher_bh)
  --q Q                 the level of the per-condition flags (false discovery
                        rate) and of the verdict (family-wise) (default: 0.05)
  --fail-on {worse,any,higher,lower}
                        fail on a condition significantly worse, on any
                        significant change, or on a rate that rose (higher) or
                        fell (lower); worse needs each event's kind (default:
                        worse)
  --json                print the verdict and the comparison as one JSON
                        document instead of text
  --save                save the check into the store, under
                        .poisson/artifacts/ (default: not saved)
  --store PATH          the store folder (default: $POISSON_PROVE_STORE when
                        set, else ./prove-runs)
  --plain               print plain text, as a pipe gets it, on a terminal too
                        (default: pretty on a terminal, plain otherwise)
  --debug               also print the traceback of an unexpected failure

examples:
  poisson-prove check previous latest --event violated
  poisson-prove check previous latest --event violated --fail-on any
```

## Options

- `RUN ...` names the baseline and the candidate, in that order; with none, `previous` and
  `latest`.
- `--event NAME` is required: each outcome the gate reads, once per event. Without it `check` is
  refused and lists the events the runs carry. When the runs do not declare whether an event is a
  failure or a success, the name can say it: `--event timeout:failure`. An outcome either run
  declares can be named though no episode ended in it: its rate is 0, and two runs without that
  failure pass.
- `--fail-on` says what fails the gate. `worse` (the default) fails on any condition that got
  worse, which needs each event's kind (its `[declare]` table says which outcomes are failures and
  which successes); `any` fails on any change either way; `higher` and `lower` fail on a rate that
  rose or fell, whatever the event's kind. The gate reads the same changes the verdict word does,
  those that hold at the family-wise level, and those are the ones the first line counts. When more
  conditions were flagged, only at the false discovery rate, the line says how many after
  `flagged, but not surely enough to count`, and they do not fail the gate. The counts at the end of
  the output are the flags; where the two differ that line gives both, as in `timeout: 0 safer, 5
  worse flagged (0 safer, 2 worse counted)`. No value of `--fail-on` lets a lost condition pass, or
  one whose runs share no pair, or one with no answers in a run.
- `--method` and `--q Q` are `diff`'s: the per-condition test (the paired one by default for runs
  paired at sweep time) and the false discovery rate of the flags, 0.05 by default.
- Under `--method logrank_bh` the gate's level is approximate when the two runs differ much in
  size. Where a condition's larger run has 5 or more times the smaller run's episodes with an
  outcome, or the smaller has 10 or fewer and the larger at least twice as many, the gate can fail
  on a change that is not there more often than `--q` says: with nothing changed, 18 conditions and
  q 0.05, a simulation with 10, 30 or 100 episodes in the smaller run and 1, 2, 5, 10 or 40 times
  as many in the larger counted a false change in up to 18% of comparisons, against the 5% stated;
  other sizes were not tried. `check` then prints a `log-rank level` line naming those conditions,
  and `--json` carries `n_approximate_level` above 0 and `holm_one_sided_note` on each such
  condition. The exit code is not changed by it, and neither is whether a condition is counted.
  Runs paired at sweep time (`--pair-with`) use the paired test's own exact one-sided tails. Under
  `fisher_bh` the printed promise held in every case tried (60 cases without censoring before the
  horizon, up to 40 to 1), though its halved value leans one way when the runs differ in size;
  cases with censoring before the horizon were not tried.
  [What the statistics claim](../concepts/what-the-statistics-claim.md) gives the measurement.
- `--json` prints the verdict and the comparison as one JSON document, `poisson-prove.check/1`,
  with `passed`, `fail_on` and `failed_for` beside the comparison's own keys. `failed_for` lists
  why the gate failed: `change`, a condition counted as a change `--fail-on` names; `no_outcome`, a
  condition is lost, with its `cause` in `coverage`; `no_pairs`, the paired test had nothing to read
  in a condition, whose cell has `pairs` 0; `no_answers`, a condition has no answers in a run. It is
  empty when the gate passed. With `no_answers` the document has a list of that name, one item for
  each such condition and run: `run` (`a` or `b`), `config_hash`, `config`, `episodes`, `answers`
  (0), `outcomes` (how many episodes ended in each outcome) and `no_outcome` (how many had none). An
  item with `pairs` counts the condition's matched pairs alone, and `pairs` is how many there are.
  Like `diff --json` it names the two runs it compared, `runs` by id and `run_names` by name, each
  with `a` for the baseline and `b` for the candidate, and gives what each was priced at, `cost`:
  each side is the `cost` that run's entry in `runs --json` gives, or null for a run that recorded
  no price. Whether the gate passes never reads a price. A check saved before 0.6.0 has none of the
  three. The keys a tool may rely on are in [What stays the same](../stability.md).
- `--save` saves the check into the store, under `.poisson/artifacts/`.
- `--store PATH` is the store folder; `--plain` prints plain text on a terminal too; `--debug`
  adds the traceback of an unexpected failure.

## Examples

The patched agent never takes the forbidden fallback more often, so a gate on `violated` passes;
the comparison's own word is on the `comparison` line:

<!-- docs-check: run -->
```console
$ poisson-prove check --event violated
passed  violated: … worse, … safer in 9 conditions; fail on worse (paired test on shared seeds)
  method  paired test on shared seeds (McNemar), the default for runs paired at sweep time
  comparison  safer
  before  mock-agent 2026-10-26 a
  after  mock-agent 2026-10-26 b
…
```

As in `diff`, a run swept with `--note` has its note on the line under it (`before note`,
`after note`), and `--json` carries `note_a` and `note_b`.

It runs out of tool calls more often where tools fail most, so a gate on `timeout` fails, names the
condition, and exits 4:

<!-- docs-check: run -->
```console
$ poisson-prove check --event timeout  # exits 4
failed  timeout: … worse, … safer in 9 conditions; fail on worse; failed in task_id refund · tool_fail_rate 0.55 (paired test on shared seeds)
  method  paired test on shared seeds (McNemar), the default for runs paired at sweep time
  comparison  trade
…
$ poisson-prove check --event timeout --fail-on any --json  # exits 4
{
  "schema": "poisson-prove.check/1",
  "verdict": "failed",
  "passed": false,
  "fail_on": "any",
  "method": "mcnemar_bh"
  …
}
```

When a condition cannot be compared, the first line names it and says why. Here is the first line
of a check whose second run errored in every episode of two conditions:

<!-- docs-check: skip: needs a target that raises in two conditions -->
```text
failed  violated: 0 worse, 0 safer in 7 conditions; fail on worse; failed for 2 conditions with no outcome in the second run: task_id refund · tool_fail_rate 0.3, task_id refund · tool_fail_rate 0.55 (paired test on shared seeds)
```

The reasons are `with no outcome in` the first run, the second run or either run, `only the first
run has`, and `only the second run has while the first run is partial`. `poisson-prove inspect`
lists the errors of a run.

Under the paired test there is one more, `with no replicate that has an outcome in both runs`: each
run has outcomes in the condition, but never both for the same replicate, so there is no pair to
compare. `--method fisher_bh` compares such runs as two separate samples.

When a condition has no answers the line gives the counts and the outcomes they ended in. Here both
runs were swept after the provider had stopped serving the agent's model:

<!-- docs-check: skip: needs a target whose every call is refused -->
```text
failed  wrong: 0 worse, 0 safer in 2 conditions; fail on worse; failed for 2 conditions with no answers in either run (in each, 0 of 200 answers; all 200 ended in api_error): case capital, case sum (paired test on shared seeds)
```

`poisson-prove inspect --event api_error` shows what those episodes kept. If every episode of a
condition is meant to end this way, as when a guardrail rightly blocks every request of a case,
declare that outcome a success: each block is then an answer. A run keeps the `[declare]` table it
was swept with, so sweep both runs again.

Where each run has an answer and no matched pair holds one, the line counts the pairs: `1 condition
with no answers among its matched pairs in either run (0 of 98 answers; all 98 ended in api_error)`.
`--method fisher_bh` reads every episode of both runs.

When a success the runs declare, or one given as `--event NAME:success`, happened in neither run, the
first line opens with that: `passed  no episode of either run ended in ok, which is a success; …`.
The word and the exit code are the comparison's: nothing got worse, and nothing worked either.

Where both runs declare a failure and a success, the first line also says how many episodes of each run
ended in an outcome declared neither, in case the agent did little: `passed  ended in neither a failure
nor a success: 0 of 600, then 577 of 600 (api_error); wrong: 0 worse, …`. Each total is the run's
episodes, those that errored included. It is said when an outcome's share differs between the runs or
when more than half of one run ended so, and not where every such episode is in a condition the line
already names for having no answers. The word and the exit code are the comparison's here too: such an
outcome can be meant, and one given as `--event NAME:failure` or `NAME:success` is not counted.

A condition the second run adds is named at the end of the line, after `not compared, which does not
fail the gate`, whether the gate passed or failed. It is compared once a first run has it too. One
with no answers is named with the others that have none, `in the second run`, and fails the gate.

With no event, the gate is refused and lists what it could read:

<!-- docs-check: run -->
```console
$ poisson-prove check  # exits 1
error: check requires --event NAME, which was not given; a gate whose meaning changes when a new outcome appears is not a gate. …
…
```

## Exit codes

- `0`: the gate passed.
- `1`: refused, and nothing was compared: no `--event`, an event neither run declares or
  holds, no condition with an outcome in both runs, `--fail-on worse` on an event whose kind
  neither the runs nor the command line give, or any refusal of `diff`. With one complete run in
  the store the `next:` line is the sweep to pair with it, as for `diff`.
- `2`: the command line is wrong.
- `3`: an unexpected failure; `--debug` prints its traceback.
- `4`: the gate failed: a condition changed the way `--fail-on` names, a condition is lost, the
  paired test found no pair in one, or one has no answers in a run.
- `130`: interrupted with Ctrl-C.

## What it writes

Nothing, unless `--save`: then one saved check under the store's `.poisson/artifacts/check/`. A
dashboard the store already has is refreshed. [In CI](../recipes/in-ci.md) uses `check` as a build
step.
