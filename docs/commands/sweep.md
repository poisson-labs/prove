# `poisson-prove sweep`

Runs every condition of a sweep spec, a number of replicates each, and stores every episode as a
run. It prints the plan first: what will run, where, what Prove prices of it and what it does
not, and the smallest change in a condition's failure rate the design
would catch 4 times in 5. A design too small for the change you accept is
refused before anything runs. On a terminal it then asks `[y/N]`; piped or in CI it needs
`--yes`.

A sweep that is not paired with an earlier one is planned twice over: as it stands, and as the
first half of the pair that `--pair-with` makes of it later. The plan gives both readings and
passes only when both do, so the sweep you pair with it, on the same spec and replicates, is
never refused for its size. Both readings are planned for the worst base rate and with no credit
for pairing, so the plan needs no pilot run: nothing is estimated from earlier data.

The plan prices the compute a backend bills, which is nothing on this machine, and your agent's
own calls only when the spec declares what a rollout costs under `[cost]`; with nothing declared
it says they are not priced ([What the plan prices](#what-the-plan-prices) below).

Where the rollouts run is the spec's to say: this machine, Modal or your own cloud account.
`poisson-prove where` shows and changes it, and `--backend` overrides it for one run. This machine
runs one rollout at a time, and the plan's `order` line says so. While the sweep runs, the counter
gives the time left, worked out from the rollouts that have ended (`46/200 · about 7 min 42 s left`).

With `--try` it runs no sweep: it calls the rollout once, for real, on this machine, says how the
call ended and stores nothing. That is the way to find a rollout that fails on every call before a
sweep spends anything on it ([The trial call](#the-trial-call---try) below).

<!-- docs-check: setup quickstart -->

## Help

<!-- docs-check: run -->
```console
$ poisson-prove sweep --help
usage: poisson-prove sweep [-h] [--target pkg.module:rollout] [--replicates N]
                           [--backend {local,modal,cloud}]
                           [--salt HEX | --pair-with RUN | --resume [RUN]]
                           [--name TEXT] [--note TEXT] [--episode-timeout S]
                           [--max-rollouts N] [--batch-size N]
                           [--max-mde FRACTION] [--dry-run] [--ladder] [--try]
                           [--config JSON] [--seed N] [--yes] [--json]
                           [--concurrency N] [--infra-retries N]
                           [--max-cost USD] [--est-seconds S]
                           [--app-name NAME] [--image SECTION] [--store PATH]
                           [--plain] [--debug]
                           [SPEC.toml]

Run every condition of a sweep spec, N replicates each, on the local machine or a
remote backend. The plan is printed first, with its cost estimate, and the sweep
starts only after a yes. With --try, call the rollout once instead, on this
machine, and say how it ended; nothing is stored.

positional arguments:
  SPEC.toml             the sweep spec: the target, the axes, the replicates
                        (default: ./prove.toml)

options:
  -h, --help            show this help message and exit
  --target pkg.module:rollout
                        import path of the rollout function; wins over the
                        spec's target (default: the spec's target)
  --replicates N        replicates per condition for this run, recorded in its
                        manifest (default: the spec's replicates; on --resume,
                        never fewer than the run's)
  --backend {local,modal,cloud}
                        where the rollouts run: local (this machine), modal,
                        or cloud (your own cloud account; Prove starts the
                        cluster and stops it after) (default: where the spec
                        says, see the where verb; local when it says nothing)
  --salt HEX            the run salt seeds are derived from (default: a fresh
                        one)
  --pair-with RUN       inherit that run's salt, so the two runs share their
                        seeds (default: none)
  --resume [RUN]        continue that partial run where it stopped; alone, the
                        latest partial run; written after SPEC.toml when a
                        spec is given, so the spec is not read as the run
                        (default: none)
  --name TEXT           the name the new run goes by (default: computed)
  --note TEXT           what changed for this run, one line of at most 200
                        characters, shown beside it wherever a comparison
                        shows it (default: none)
  --episode-timeout S   seconds an episode may take before it is recorded as
                        timed out (default: no limit; with --try, 300)
  --max-rollouts N      stop after N rollouts and leave the run partial
                        (default: run them all)
  --batch-size N        rows written to the store at a time (default: 64)
  --max-mde FRACTION    the largest minimum detectable effect you accept for
                        this design (default: 0.200)
  --dry-run             print the plan and stop; nothing is run or written
  --ladder              print the plan with what it takes to catch the change
                        you accept, one and a half times it and half of it:
                        the replicates, the price and the command of each;
                        nothing is run or written
  --try                 call the rollout once, for real, on this machine, on
                        the spec's first condition, and say how it ended;
                        nothing is stored (default: run the sweep)
  --config JSON         with --try, the condition to call the rollout on, a
                        JSON object, or @PATH to read it from a file; a named
                        case is one call, not sized by the power check
                        (default: the spec's first condition)
  --seed N              with --try, the seed to call the rollout with, 0 to
                        9223372036854775807; a named case is one call, not
                        sized by the power check (default: the seed replicate
                        0 of the condition gets under the salt)
  --yes                 skip the question after the plan, or with --try the
                        question before the call
  --json                print the plan and the result as one JSON document
                        instead of text
  --store PATH          the store folder (default: $POISSON_PROVE_STORE when
                        set, else ./prove-runs)
  --plain               print plain text, as a pipe gets it, on a terminal too
                        (default: pretty on a terminal, plain otherwise)
  --debug               also print the traceback of an unexpected failure

remote backends (override the [modal] table; --infra-retries, --max-cost and --est-seconds also override [cloud]; --max-cost holds a sweep on this machine too):
  --concurrency N       containers at once (default: the table's)
  --infra-retries N     retries per batch (default: the table's)
  --max-cost USD        refuse before anything starts when what the plan
                        priced is above this: the compute estimate, and your
                        agent's own calls when [cost] declares them (default:
                        no cap)
  --est-seconds S       seconds per episode, for the estimate (default: the
                        table's)
  --app-name NAME       the Modal app name (default: the table's)
  --image SECTION       the [modal.SECTION] image table to build from
                        (default: image)

examples:
  poisson-prove sweep
  poisson-prove sweep --try
  poisson-prove sweep --target my_agent:rollout_patched --pair-with latest --yes
  poisson-prove sweep other.toml --target my_agent:rollout --replicates 300
```

## Options

- `SPEC.toml` is the sweep spec, `./prove.toml` when none is named. [The sweep spec](../sweep-spec.md)
  has every key.
- `--target pkg.module:rollout` runs another rollout than the spec's `target`: the usual way to
  sweep a changed agent against the same spec.
- `--replicates N` overrides the spec's replicates for this run; the manifest records what ran.
- `--backend` chooses where the rollouts run for this run: `local` (this machine), `modal` or
  `cloud` (your own cloud account; Prove starts the cluster and stops it after). Without it the
  sweep runs where the spec says: a `[cloud]` table means your cloud account, a `[modal]` table
  Modal, neither this machine. [`poisson-prove where`](where.md) writes that table. A spec holding
  both tables is refused unless `--backend` is given. See [Backends](../backends.md).
- `--salt HEX` sets the run salt every seed is derived from; two runs with one salt share their
  seeds. `--pair-with RUN` takes another run's salt, which is how you pair a run with an earlier
  one: `--pair-with latest`. A run [imported from another tool](../concepts/pairing.md) holds no
  seeds, and a run another tool wrote can hold seeds that are not the ones its salt gives: a sweep
  paired with either is refused before anything runs. `latest` is the newest complete run, those
  included: when it is one, the sweep is refused rather than paired with an older run, and the
  `next:` line names the last sweep of the same target. An earlier run that a resume grew counts
  with the replicates the resume added. `--resume [RUN]` continues a partial
  run where it stopped, with its salt and its replicates; alone, the latest partial run. A resume
  runs no fewer replicates than the run was asked for, whatever the spec gives: a spec or a
  `--replicates` that gives more grows the run, and a `--replicates` that gives fewer is refused.
  A partial run that already holds every rollout, as when a sweep was stopped between its last
  rollout and its end, is marked complete on this machine, exit 0, whatever its backend: no rollout
  runs, no machine starts and nothing is charged. Only one of the three may be given.
- `--name TEXT` names the run. Without it the run is named by its target, the date and a letter,
  such as `mock-agent 2026-10-26 a`; every verb accepts the name in place of the run's id.
- `--note TEXT` records what changed for this run, such as `--note "retry each tool call once"`,
  in the run's manifest. `diff`, `check` and `report` show each run's note under that run, and
  `runs`, `inspect`, the dashboard and the terminal app show it with the run. A note is one line
  of 1 to 200 characters once the spaces at its ends are trimmed, with no tab or other control
  character and no invisible format character (Unicode category Cf: the characters that reverse
  or isolate the direction of text, the direction marks, the zero width space and the like);
  the zero width joiner inside an emoji and the zero width non-joiner of Persian and the Indic
  scripts are kept. One that is not is refused before anything is written. A note may begin with a dash,
  written `--note=-TEXT`. A resume keeps the note the run was opened with, and `--resume` with
  `--note` is refused.
- `--episode-timeout S` stops an episode that runs longer than `S` seconds and stores it with no
  outcome, as an error of kind `episode_timeout`; `--event episode_timeout` reaches those episodes
  (as `--event timeout` does in a run whose agent has no `timeout` outcome of its own). On the local
  backend each episode then runs in a child process that can be stopped. That process runs in a
  session of its own, which Prove ends with everything the episode started, at a timeout and
  when the sweep is stopped; a terminal's Ctrl-C reaches Prove and not the episode. One that ends
  without reporting (killed, or a crash in native code) is stored as one errored episode and the
  sweep goes on. With `--try` it is how long the one call may take, 300 s when it is not given.
- `--max-rollouts N` stops after `N` rollouts and leaves the run partial, to resume later. On
  every backend the sweep runs `N` rollouts and no more: on Modal and a cloud account the last
  batch is cut to what is left of `N`. The plan's cost is for those `N`: the compute estimate
  and, with `[cost]`, your agent's calls.
- `--batch-size N` is how many rows are written to the store at a time; a stopped run keeps every
  whole batch.
- `--max-mde FRACTION` is the largest smallest-detectable-change you accept, 0.200 by default: the
  plan refuses a design whose worst condition could not catch a change that size 4 times in 5,
  in this sweep or, for a sweep paired with nothing, in the sweep paired with it afterwards.
  From 0.7.2 a number of replicates passes only when every larger number would too: the power of
  the test for two separate samples saws up and down as replicates are added, so a few numbers
  reach it just below one that does not (102 for one condition and one event at 0.200, where 103
  to 107 fall short). Such a number is refused, and the refusal says which larger number falls
  short and offers the fewest replicates from which every number passes (108 there). A partial
  run planned at such a number by an earlier version is refused on `--resume` the same way;
  resume it with the `--max-mde` the refusal offers. See
  [the power gate](../concepts/what-the-statistics-claim.md).
- `--dry-run` prints the plan and stops. When the plan passes, its last line is the sweep to run, as
  you typed it (`next` under `--json`). It checks the spec, imports the rollout in a process of
  its own with the network blocked, and checks that a call with `(cfg, seed)` fits it, without
  making the call. The two are passed by position, so the parameters can have any names, but a
  first parameter named `seed` is refused: it would be given the config. On
  Modal the rollout's module is imported only in the container; the package it sits in is
  imported here the same way, by the sweep as by its dry run. On a cloud account the plan also
  imports the rollout from the bundle it would send, as a worker would with the variables
  `pass_env` names (see
  [Backends](../backends.md#what-is-checked-before-anything-starts)), and does not call it
  either: a dry run, a sweep that is refused and a sweep declined at its question call nothing.
  On this machine a spec with `[capture]` is not refused when the `agent` extra is not installed: the
  sweep runs without spans, and its plan, its dry run's plan and its `done` line say so and name
  the extra to install. Before 0.7.5 the dry run was refused, exit 1.
- `--ladder` prints the plan, as `--dry-run` does, with what it takes to catch the change you
  accept, one and a half times it and half of it: the replicates of each, its price and the command
  to run it. Nothing is run. See [The ladder](#the-ladder---ladder).
- `--try` calls the rollout once, for real, on this machine, on the spec's first condition, and
  says how the call ended. It stores nothing. See [The trial call](#the-trial-call---try).
- `--config JSON` and `--seed N`, with `--try`, name the one case to call: the condition, as a
  JSON object (or `--config @PATH`, the object read from a file), and the seed. Either may be
  given alone. A named case is one call, not a sweep's design, so the power check does not size
  it. See [A named case](#a-named-case---config-and---seed).
- `--yes` skips the question after the plan, and with `--try` the question before the call.
- `--json` prints the plan and the result as one JSON document on stdout, and nothing else
  there: what the target writes to stdout goes to stderr (see "What the target prints, with
  `--json`" below). The keys a tool may rely on are in [What stays the same](../stability.md).
  From 0.6.0 a sweep the power gate refuses prints one too, with verdict `refused` and the numbers
  the refusal is about (see [the refusal's document](#the-refusals-document-with---json)), and a
  `--try` whose call was made and failed prints one with verdict `failed` and a `call` object (see
  [A call that was made and failed](#a-call-that-was-made-and-failed-with---json)). From 0.7.2 a
  `--dry-run` that is refused for any reason prints one with verdict `refused` and its `reason`,
  and a sweep that exits 3 prints one (see [Exit codes](#exit-codes)). Every other refusal leaves
  stdout empty.
  From 0.6.0 a plan's document, a finished sweep's and a stopped one's have the run's `run_salt`;
  a finished or stopped sweep's also has `outcomes`, how many of the kept conversations ended in
  each outcome, as `runs --json` gives it, and a finished sweep of a complete run that declares a
  failure or a success has `baseline`, as `runs --json --baseline` gives it: per condition, the
  smallest change a paired comparison of this size would catch.
- With `--json` the document also has `target_file`: the full path, with symbolic links
  resolved, of the file the target's module is loaded from on this machine when the sweep is
  planned, or null when the module has no source file. It is printed and never stored: no
  manifest, event line, saved result or page of the store holds it, since a store is shared and a
  full path names your folders. A resume prints it again for its own segment.
- `--concurrency N`, `--infra-retries N`, `--max-cost USD`, `--est-seconds S`, `--app-name NAME`
  and `--image SECTION` override the `[modal]` table for one run; `--infra-retries`, `--max-cost`
  and `--est-seconds` also override `[cloud]`.
- `--max-cost USD` holds everything the plan priced, on every backend, and refuses a sweep whose
  estimate is above it before anything starts. On this machine that is your agent's own calls as
  `[cost]` declares them, so a spec with no `[cost]` gives it nothing to hold and is refused. On
  Modal and a cloud account it holds the compute estimate plus the declared calls (and, on a
  cloud account, the ledger so far); with no `[cost]` it holds compute alone, and the cost line
  says `compute only` beside the cap. See [What the plan prices](#what-the-plan-prices).
- `--store PATH` is the store folder, `./prove-runs` unless `$POISSON_PROVE_STORE` says otherwise.
  A sweep makes the folder when it is not there. A path no run could be written into is refused
  while the sweep is planned, exit 1, by the sweep, `--dry-run` and `--try` alike, with one
  `error:` line that names the path: a file, a path under a file, a folder you may not enter or a
  path under one, a folder whose files you may not list or in which you may not create any, or a
  path not there yet under a folder you may not create one in. The permission checks read the
  folder's mode and write nothing; on Windows, and as root, they pass, and a folder that then
  cannot be written stops the sweep at its start, exit 3.
- `--plain` prints plain text on a terminal too; `--debug` adds the traceback of an unexpected
  failure.

## Examples

`--dry-run` shows the plan and runs nothing:

<!-- docs-check: run -->
```console
$ poisson-prove sweep --dry-run
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0
  target  poisson_prove.examples.mock_agent:rollout (imports, takes cfg and seed)
  outcomes  failures: timeout, violated
…
  smallest rise one condition alone would be flagged for  0.199 at its worst base rate, 0.385 (Fisher, q 0.05 over 18 tests, 4 times in 5; the most accepted by default is 0.200)
  and in a sweep paired with this one  0.200 at its worst base rate, 0.395 (paired test on shared seeds, McNemar, q 0.05 over 18 tests, 4 times in 5; planned for the worst base rate and with no credit for pairing, so it needs no pilot run)
  next: poisson-prove sweep
```

The worst base rate is the one with the largest limit, so the number holds from every other: it is
the smallest change that would be flagged from every base rate that leaves room for it. It is the
design's own, whatever `--max-mde` says. A small design can print a limit that the base rates in the
middle leave no room for; from some of those it would flag no change at all.

The first of the two lines reads this sweep beside another one on separate seeds (Fisher's test);
the second reads it beside the sweep you will pair with it on the same seeds (the paired test).
The paired reading counts on no agreement between the two runs of a pair, so a pair that agrees
more than chance, as runs on shared seeds usually do, can only catch more than the plan says.

The example's plan reads `$0` because its spec declares that a rollout costs nothing
(`usd_per_rollout = 0` under `[cost]`): the mock agent calls no model. That declaration is the
only way a plan reads `$0`.

Twenty replicates per condition are too few to catch a change of 0.20, so the plan is refused,
naming the reading that failed (the paired one when both do), with the two ways out: the fewest
replicates that pass both readings, or the smallest larger change that admits both:

<!-- docs-check: run -->
```console
$ poisson-prove sweep --replicates 20 --dry-run  # exits 1
plan  180 rollouts of mock-agent: 9 cells x 20 replicates on local, $0
…
error: underpowered design: a sweep paired with this one would flag a change of 0.661 at its worst base rate, 0.165, and the most accepted by default is 0.200
  next: poisson-prove sweep --replicates 194 --dry-run
  next: poisson-prove sweep --replicates 20 --dry-run --max-mde 0.662
```

A paired sweep is read with the paired test alone, its pairs the smaller of the two runs'
replicates. When the earlier run is the short one, more replicates of the new sweep cannot help,
and the refusal says so. Here the baseline was swept at 100 replicates under a larger accepted
change, and the sweep paired with it asks for the default 0.20:

<!-- docs-check: run -->
```console
$ poisson-prove sweep --yes --replicates 100 --max-mde 0.3 --name short-baseline
plan  900 rollouts of mock-agent: 9 cells x 100 replicates on local, $0
…
done  900 rollouts in run "short-baseline" (complete) in … s
…
$ poisson-prove sweep --pair-with short-baseline --dry-run  # exits 1
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0
…
error: underpowered design: run "short-baseline" has 100 replicates, and a sweep paired with it needs 194 on both sides; sweep a new baseline at 194, then your change with --pair-with latest --replicates 194
  next: poisson-prove sweep --dry-run --replicates 194
  next: poisson-prove sweep --pair-with short-baseline --dry-run --max-mde 0.281
```

The first way out is a new baseline at the size that passes, typed with no `--pair-with`; sweep
it, then sweep your change paired with it. It sweeps the agent the earlier run called, which that
run recorded: a `--target`, a `--name` and a `--note` typed for the change are left out, and
`--target` names the earlier run's own where the sweep file does not. The second keeps the pair as
it stands and accepts the larger change it can catch. Neither is refused for its size when typed.

### The refusal's document, with `--json`

With `--json`, either refusal also prints one document on stdout, verdict `refused`, so a tool
reads the numbers as fields instead of from the `next:` lines' text. The `error:` and `next:`
lines still go to stderr, in text, and the exit code is still 1. The first refusal above, with
`--json`, prints (the plan's and the readings' objects cut short here):

<!-- docs-check: run -->
```json
{
  "schema": "poisson-prove.sweep/1",
  "verdict": "refused",
  "sentence": "underpowered design: a sweep paired with this one would flag a change of 0.661 at its worst base rate, 0.165, and the most accepted by default is 0.200",
  "reason": "underpowered",
  "reading": "mcnemar",
  "mde": 0.6611,
  "accepted": 0.2,
  "replicates": 20,
  "replicates_needed": 194,
  "offered": 0.662,
  "most_conditions": null,
  "earlier_run": null,
  "earlier_run_name": null,
  "earlier_replicates": null,
  "run_salt": "b12207bf1ab6b6f9",
  "target_file": "/…/poisson_prove/examples/mock_agent.py",
  "plan": {"rollouts": 180, "cells": 9, "replicates": 20, "backend": "local", "target": "poisson_prove.examples.mock_agent:rollout", "cost": "…", "lines": ["…"]},
  "cost": {"compute_usd": 0.0, "agent_usd_per_rollout": 0.0, "agent_usd": 0.0, "agent_basis": null, "total_usd": 0.0, "cap_usd": null},
  "design_mde": {"mde": 0.6245, "test": "fisher", "flaggable": true, "…": "…"},
  "design_paired": {"mde": 0.6611, "test": "mcnemar", "flaggable": true, "…": "…"},
  "next": [
    "poisson-prove sweep --replicates 194 --dry-run --json",
    "poisson-prove sweep --replicates 20 --dry-run --json --max-mde 0.662"
  ]
}
```

- `replicates_needed` is the `--replicates` the first `next:` command carries, and `offered` the
  `--max-mde` the second carries, the same characters; a sweep that uses either is not refused
  again. `reading` names the reading that failed (the paired one when both do), and `mde` is the
  change it would flag at its worst base rate.
- When the earlier run of `--pair-with` is the short side, as in the second refusal above,
  `earlier_run` and `earlier_run_name` are that run's id and name, `earlier_replicates` the
  replicates it recorded, and `replicates_needed` the size of a new baseline. They are null in
  every other refusal: that is how a tool tells a baseline too short from a sweep too small.
- When no lone condition can be flagged at all, `mde` and `offered` are null and
  `most_conditions` says how many conditions could each be flagged alone at these replicates.
- The document carries `run_salt`, `target_file`, `plan`, `cost` and `design_mde` as a plan's
  document does (and `design_paired`, in a sweep neither paired nor resumed), and no `run_id` or
  `run_name`: no run exists, and none is made. Nothing is written.

The keys and when each is null are listed in [What stays the same](../stability.md). With
`--dry-run --json` every other refusal that exits 1 prints a `refused` document too, with another
`reason` and none of the keys above that are the gate's reading. Without `--dry-run` the power
gate's is the one refusal that prints a document; every other leaves stdout empty. Without `--json`
no refusal prints one.

A sweep stopped short keeps what it ran, exits 3 and says how to go on:

<!-- docs-check: run -->
```console
$ poisson-prove sweep --yes --max-rollouts 100 --name stopped-early  # exits 3
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0
…
stopped  100 of 1,746 rollouts kept in run "stopped-early" (partial) in … s
…
  next: poisson-prove sweep --resume
$ poisson-prove sweep --resume --yes
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0
…
  Resuming "stopped-early": 100 stored, 1,646 to run
…
done  1,746 rollouts in run "stopped-early" (complete) in … s
```

The `--resume` line has what you typed of the target, the replicates and the store, of where the
sweep ran and under which cap (`--backend`, `--max-cost` and the other remote options), and of how
long an episode may take (`--episode-timeout`), so the rest runs in the same place with the same
limits. A run records neither its cap nor that limit: a `sweep --resume` typed without them goes by
the sweep file. The cap is held to the rollouts that are left. One that was enough for the first of
them only, with `--max-rollouts`, refuses the rest before anything runs, and the refusal says what
the rest is estimated to cost.

A complete sweep of your own agent that is paired with nothing ends by saying what comes next:
change your agent, then sweep it again on the same seeds. Its `next:` is that second sweep,
paired with this one by the run's name, on the spec, `--target`, `--replicates`, `--max-mde` and
`--store` you typed. It also runs where this one ran, under the same cap, with the same limit on
an episode: a `--backend`, a `--max-cost`, the other remote options (`--concurrency`,
`--infra-retries`, `--est-seconds`, `--app-name`, `--image`) and an `--episode-timeout` are in it
when you typed them. What the sweep file sets is not repeated. A sweep file whose name begins with
`-` stands last in these commands, after a bare `--`, and an option's value that begins with `-` is
in one word with the option, as in `--store=-kept`.
Here on the demo agent `init --demo --with-setup` writes:

<!-- docs-check: run -->
```console
$ poisson-prove init --demo --with-setup --repo support-bot
ok  wrote the demo agent, a support bot that needs no key (5 files)
…
$ cd support-bot
$ poisson-prove sweep --yes
plan  1,164 rollouts of support-bot: 6 cells x 194 replicates on local, $0
…
done  1,164 rollouts in run "support-bot 2026-11-18 a" (complete) in … s
…
  then  change your agent; the next sweep runs it on the same seeds
  next: poisson-prove sweep --pair-with "support-bot 2026-11-18 a"
$ cd ..
```

A sweep paired with an earlier one ends with `next: poisson-prove diff`. When neither run declares a
failure or a success, and one outcome is all there is or two are tied for the most frequent, `diff`
cannot tell which to compare, so the line names one (`diff --event resolved`) and a `then` line says
what a `[declare]` table would add. A sweep of the packaged example ends with the sweep of its
patched twin, as in the quickstart, with the options above that you typed, `--target` aside. A sweep
that `--resume` finishes ends as it would have had it not stopped, with the target and the size its
run was asked for; the backend, the cap, the other remote options and the `--episode-timeout` are
the ones typed with `--resume`.

When a condition has no answers, as [`check`](check.md) counts them, the first `next:` line is
`inspect` instead, of what most of its episodes ended in:
`next: poisson-prove inspect latest --event api_error --limit 3`. Look there before you sweep again: a
run whose every call was refused has nothing to compare. The other lines follow it as they would have.

A spec that holds both a `[modal]` and a `[cloud]` table does not say where it runs. Swept with
no `--backend` it is refused, in one line that names both tables and what keeps one:

<!-- docs-check: run -->
```bash
poisson-prove init --example --out both.toml
printf '\n[modal]\n\n[cloud]\nprovider = "aws"\n' >> both.toml
```

<!-- docs-check: run -->
```console
$ poisson-prove sweep both.toml --dry-run  # exits 1
error: both.toml holds both [cloud] and [modal], so it does not say where its sweeps run; give --backend, or keep one table with poisson-prove where --spec both.toml cloud, modal or local
```

On your own cloud account (here after `poisson-prove where cloud` wrote the spec's `[cloud]`
table), the sweep starts the cluster, runs, and stops the cluster before it prints the result.
The cluster's four lines go to stderr with the progress; the result's `cluster` line says what
ran, for how long, when it stopped and what the ledger was charged:

<!-- docs-check: skip: needs your own AWS account -->
```console
$ poisson-prove sweep --yes
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on your AWS account, ~$0.45 this run (4 × m7i.2xlarge at $0.4687/node-hour, Prove's AWS prices for us-east-2 of 2026-11-06, each node's disk priced at 52 GB) · ledger cloud-ledger.jsonl $0 so far · stop $2.00 · cap $3.00 · your agent's own calls: $0 (prove.toml declares that a rollout costs nothing)
…
starting  4 × m7i.2xlarge in us-east-2  0 of 4 ready · 35 s
ready  4 nodes · 32 vCPU · 1 min 12 s
stopping  the cluster
stopped  4 nodes, up 2 min 3 s
done  1,746 rollouts in run "mock-agent 2026-11-11 a" (complete) in 48.6 s
…
  cluster  4 × m7i.2xlarge up 2 min 3 s, stopped 23:00:45Z · ledger $0.38
…
```

The times and the charge are an example: nodes take about a minute to be ready. On a terminal the
`starting` line is one live line that counts the nodes as they come up; piped, it is printed once.
The ledger's charge counts the boot and the idle allowance on top of the time the nodes were up,
so it is an upper bound on what the cloud bills. A sweep that stops early, fails or is interrupted
after its nodes started prints the `cluster` line too, under its `stopped` or `failed` line; with
`--json` it is the document's `cluster` object. [Backends](../backends.md#your-cloud-account)
says what Prove starts and stops, and what happens if this machine stops first.

The plan as JSON, for a script:

<!-- docs-check: run -->
```console
$ poisson-prove sweep --dry-run --json
{
  "schema": "poisson-prove.sweep/1",
  "verdict": "plan",
  "sentence": "1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0",
  "plan": {"rollouts": 1746, "cells": 9, "replicates": 194, "backend": "local"},
  "cost": {"compute_usd": 0.0, "agent_usd_per_rollout": 0.0, "agent_usd": 0.0, "agent_basis": null, "total_usd": 0.0, "cap_usd": null},
  "design_mde": {"mde": 0.1991, "base_rate": 0.385, "direction": "rise", "test": "fisher"},
  "design_paired": {"mde": 0.1998, "base_rate": 0.395, "direction": "rise", "test": "mcnemar"}
  …
}
```

The `cost` object says what the plan priced, in dollars: `compute_usd`, the backend's estimate (0 on
this machine, null on Modal when there is no estimate); `agent_usd_per_rollout`, `agent_usd` and
`agent_basis`, the figure `[cost]` declares, that figure times the rollouts this command will run
and, in the plan of a sweep on a cloud account, the rehearsal's calls at the most they can be (a
sweep that ran counts its rollouts only), and the declaration's `basis` (each null when nothing is
declared); `total_usd`, the two parts together, a number only when both are; and `cap_usd`, the cap
that holds them, or null. `plan.cost` stays the cost line's own words, as text.

## What the plan prices

Prove prices two things, and says which it did.

**The compute a backend bills.** This machine adds nothing. Modal's and a cloud account's
estimates are in [Backends](../backends.md).

**Your agent's own calls**, at its own providers: the model calls and anything else a rollout
pays for. Prove cannot see these and holds no price of any model, so it prices them only by a
figure you declare. With nothing declared the plan says so, and on this machine it gives no
dollar figure at all:

<!-- docs-check: file unpriced.toml -->
```toml
target = "poisson_prove.examples.mock_agent:rollout"
target_id = "airline-triage-agent"
t_unit = "tool_calls"
replicates = 194

[axes.task_id]
type = "categorical"
values = ["search", "checkout", "refund"]

[declare]
failures = ["timeout", "violated"]
```

<!-- docs-check: run -->
```console
$ poisson-prove sweep unpriced.toml --dry-run
plan  582 rollouts of airline-triage-agent: 3 cells x 194 replicates on local, your agent's own calls not priced
…
  Cost: your agent's own calls are not priced (unpriced.toml declares no [cost]); this machine adds nothing
…
```

The line is the same for every agent whose spec has no `[cost]`, one that calls no model among
them: Prove does not guess which kind of agent it has. To have the plan price your agent's calls,
declare what one rollout costs, as you measured or reckon it, in a `[cost]` table
([The sweep spec](../sweep-spec.md#cost)):

<!-- docs-check: file priced.toml -->
```toml
target = "poisson_prove.examples.mock_agent:rollout"
target_id = "airline-triage-agent"
t_unit = "tool_calls"
replicates = 194

[axes.task_id]
type = "categorical"
values = ["search", "checkout", "refund"]

[declare]
failures = ["timeout", "violated"]

[cost]
usd_per_rollout = 0.0016
basis = "costliest conversation measured on Haiku 5.5, 2026-11-21"
```

The plan multiplies the figure by the rollouts this command will run (those left, on `--resume`;
`--replicates` and `--max-rollouts` as typed), and says whose figure it is, the rate as the spec
writes it:

<!-- docs-check: run -->
```console
$ poisson-prove sweep priced.toml --dry-run
plan  582 rollouts of airline-triage-agent: 3 cells x 194 replicates on local, ~$0.93 of your agent's own calls
…
  Cost: ~$0.93 of your agent's own calls (582 rollouts at $0.0016 each, declared in priced.toml: costliest conversation measured on Haiku 5.5, 2026-11-21); this machine adds nothing
…
```

`usd_per_rollout = 0` declares that a rollout costs nothing, and the plan then reads `$0` and
says it is declared. The spec `init --example` writes and the demo's declare it. A paired sweep
is priced as the first one is, and so is each row of [`--ladder`](#the-ladder---ladder), at its own
number of rollouts.

**`--max-cost` holds everything the plan priced**, on every backend. On this machine, with
`[cost]` declared, an estimate above the cap is refused before anything runs. The first `next:`
is the same sweep with the smallest cap that admits the estimate; the other way down is fewer
conditions, since the replicates are what the design needs:

<!-- docs-check: run -->
```console
$ poisson-prove sweep priced.toml --dry-run --max-cost 0.50  # exits 1
plan  582 rollouts of airline-triage-agent: 3 cells x 194 replicates on local, ~$0.93 of your agent's own calls
…
error: this sweep's estimate, ~$0.93 of your agent's own calls (582 rollouts at $0.0016 each, declared in priced.toml), is over --max-cost $0.50
  next: poisson-prove sweep priced.toml --dry-run --max-cost 0.94
  next: sweep fewer conditions: each one is 194 rollouts, ~$0.31 at the declared rate
```

An estimate at or under the cap passes, and the cost line then ends `· cap $0.94`. The other
cases:

| where | `[cost]` | what `--max-cost` holds |
|---|---|---|
| this machine | declared | your agent's declared calls |
| this machine | not declared | nothing, so the cap is refused: `--max-cost has nothing to hold on this machine`, with the two lines to add as its `next:` |
| Modal, a cloud account | declared | the compute estimate plus your agent's declared calls (on a cloud account, plus the ledger so far); the refusal names each part |
| Modal, a cloud account | not declared | the compute estimate alone, as before, and the cost line says `compute only` beside the cap |

A cloud account's `stop_cost` and its ledger stay compute only: Prove cannot see your agent's
spend as it happens.

## The ladder, `--ladder`

A plan answers for one size of change: the one you accept, 0.200 unless `--max-mde` says another.
To see what a larger or a smaller change would take before you choose one, add `--ladder`. It
prints the plan, as `--dry-run` does, with three sizes under its first line, and runs nothing:

<!-- docs-check: run -->
```console
$ poisson-prove sweep --ladder
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0
ladder  what it takes to catch each size of change in an outcome's rate; yours is 0.200 (the default)
  change  replicates  one sweep           in all
  0.300   89          801 rollouts, $0    2 sweeps, $0
  0.200   194         1,746 rollouts, $0  2 sweeps, $0
  0.100   758         6,822 rollouts, $0  2 sweeps, $0
  pick 0.300  poisson-prove sweep --replicates 89 --max-mde 0.3
  pick 0.200  poisson-prove sweep --replicates 194 --max-mde 0.2
  pick 0.100  poisson-prove sweep --replicates 758 --max-mde 0.1
  sweeps  a comparison is two: the pick line now, then your change; the first prints the second's command when it ends
  catch  flagged at least 4 times in 5 when one condition's rate alone changes by that much; a smaller change can go unseen
  target  poisson_prove.examples.mock_agent:rollout (imports, takes cfg and seed)
…
```

A change of 0.200 is a condition whose failures go from 10% of its runs to 30%, or from 30% to 10%.
The middle row is the size you accept, the first is one and a half times it and the last is half of
it. Each row says:

- `replicates`: the fewest runs of each condition that would catch a change of that size. It is the
  number a design too small is told to use, from the same check. A small change is harder to tell
  from chance, so it takes more runs: here half the size takes about four times as many.
- `one sweep`: what one sweep of that many replicates runs, and its price, worked out as
  [the plan's](#what-the-plan-prices) is.
- `in all`: the price of the whole comparison, which is two sweeps, your agent as it is now and then
  your change.

To take a row, copy its `pick` line. It is the command you typed at that row's size, and it runs
the first of the two sweeps, after the question any sweep asks. When it ends it prints the command
of the second.

With a price declared, the rows have it. `priced.toml`, from the section above, asks for 194
replicates, and three conditions need only 161 to catch 0.200:

<!-- docs-check: run -->
```console
$ poisson-prove sweep priced.toml --ladder
plan  582 rollouts of airline-triage-agent: 3 cells x 194 replicates on local, ~$0.93 of your agent's own calls
ladder  what it takes to catch each size of change in an outcome's rate; yours is 0.200 (the default)
  change  replicates  one sweep               in all
  0.300   74          222 rollouts, ~$0.36    2 sweeps, ~$0.71
  0.200   161         483 rollouts, ~$0.77    2 sweeps, ~$1.55
  0.100   625         1,875 rollouts, ~$3.00  2 sweeps, ~$6.00
  pick 0.300  poisson-prove sweep priced.toml --replicates 74 --max-mde 0.3
  pick 0.200  poisson-prove sweep priced.toml --replicates 161 --max-mde 0.2
  pick 0.100  poisson-prove sweep priced.toml --replicates 625 --max-mde 0.1
…
```

With no price declared a row reads `not priced`, and `in all` gives the rollouts of both sweeps.

Under a cap (`--max-cost`, or the sweep file's) one more column, `over your cap`, marks each row
that does not fit. `one sweep` is a row whose first sweep Prove would refuse, so it has no `pick`
line. `both sweeps` is a row whose first sweep fits and whose two together do not: it keeps its
`pick` line, because Prove holds each sweep to the cap as it starts and never the two together. On
a cloud account, what the ledger already holds counts in both.

A design too small for the change you accept is refused as it is without `--ladder`, exit 1. The
ladder stands above the refusal, and its row for your size has the number the first `next:` line has:

<!-- docs-check: run -->
```console
$ poisson-prove sweep --replicates 20 --ladder  # exits 1
plan  180 rollouts of mock-agent: 9 cells x 20 replicates on local, $0
ladder  what it takes to catch each size of change in an outcome's rate; yours is 0.200 (the default)
  change  replicates  one sweep           in all
  0.300   89          801 rollouts, $0    2 sweeps, $0
  0.200   194         1,746 rollouts, $0  2 sweeps, $0
  0.100   758         6,822 rollouts, $0  2 sweeps, $0
  pick 0.300  poisson-prove sweep --replicates 89 --max-mde 0.3
  pick 0.200  poisson-prove sweep --replicates 194 --max-mde 0.2
  pick 0.100  poisson-prove sweep --replicates 758 --max-mde 0.1
…
error: underpowered design: a sweep paired with this one would flag a change of 0.661 at its worst base rate, 0.165, and the most accepted by default is 0.200
  next: poisson-prove sweep --replicates 194 --dry-run
  next: poisson-prove sweep --replicates 20 --dry-run --max-mde 0.662
```

A sweep whose estimate is over its cap is refused under its ladder in the same way. Any other
refusal prints no ladder, and neither does a cap on Modal that has no estimate to hold.

With `--pair-with`, a row is one sweep where the earlier run has enough replicates for that size,
and two where it has too few. The `pick` line of a row of two sweeps your agent again as a new
baseline, so it must be your agent as it was before the change. The `sweeps` line says which rows
are which.

The row for half your size is worked out up to 1,000 replicates. Past that it reads `over 1,000`,
and a `beyond` line gives the option that asks for it. A size of 1 or more has no row, and neither
has one that prints as 0.000 or the same as yours; a `left out` line names it.

`--ladder` is refused, exit 2, with `--try`, `--resume` or `--max-rollouts`, since none of them
runs a whole design. A sweep file whose `[modal]` or `[cloud]` table sets `max_rollouts` is refused
too, exit 1, when the sweep runs there. With `--json` the plan's document has one more key,
`ladder`: the rows as numbers, each with its command ([What stays the same](../stability.md)).

## The trial call, `--try`

`poisson-prove sweep --try` calls the spec's rollout once, for real, and stores nothing. A
`--dry-run` imports the rollout and never calls it, so a rollout that fails on every call passes
it; one real call finds that before a sweep runs a thousand of them.

1. It reads and checks the spec as `--dry-run` does: the same refusals, with the same `error:`
   lines and exit codes, a design too small among them. Nothing is called when the check refuses.
2. It says what the call is, on a `try` line (the target, the spec's first condition, the first
   value of every axis as the spec writes them, the seed, and "on this machine") and a `cost`
   line, which follows what the spec declares under `[cost]`: with nothing declared, that the
   call spends your agent's own calls for one case; with a figure, that figure for the one
   rollout; with `usd_per_rollout = 0`, that it costs nothing. The seed comes from a fresh salt each time, unless `--salt` gives one.
3. On a terminal it asks `Call it? [y/N]` on stderr, and only `y` or `yes` makes the call; a no
   calls nothing, writes nothing and exits 0. Piped or in CI it needs `--yes`, and without it the
   command line is wrong: exit 2, with `--yes` on the `error:` line.
4. It makes the call in a process of its own, with the network allowed, since the call is your
   agent's real one. The call may take `--episode-timeout` seconds, 300 s when that is not given;
   a call that runs longer is ended, with everything it started.
5. It says how the call ended, and exits 0 for a call that returned an Episode the sweep could
   store, whatever its outcome: a declared failure is a good call too.

The call always runs on this machine. On a spec set to Modal or your cloud account it says so in
a `note:` line, and nothing of Modal's or the cluster's is checked, started or called, so your
agent's keys must be set on this machine for the trial.

<!-- docs-check: run -->
```console
$ poisson-prove sweep --try --yes
try  one call of poisson_prove.examples.mock_agent:rollout on task_id search · tool_fail_rate 0, seed 3783313349, on this machine
  cost  nothing: prove.toml declares that a rollout costs nothing; Prove stores nothing
ok  the rollout ran once and returned "completed" in 0.0 s
  condition  task_id search · tool_fail_rate 0
  seed  3783313349
  outcome  completed (declared neither a failure nor a success)
  t  8 of 20 tool_calls
  model calls  none in the trace this call returned
  next: poisson-prove sweep
```

The result's lines are the condition and the seed the call ran on, the outcome with the kind the
spec declares for it (a failure, a success or neither), `t` beside the horizon in the spec's
unit, what the call shows of its model calls, `case_id` when the Episode carries one in `meta`,
and `printed` when the rollout wrote to its stdout. Its `next:` is the sweep itself, on the spec, the target and the store you
typed, with the size, the backend, the cap and the `--episode-timeout` you typed.

**The model calls of the one call** are counted from the trace the rollout returned in
`meta["trace"]`, when it returned one ([Traces](../concepts/traces.md)). The mock agent's trace
holds tool steps and no model call, so its line says none. A rollout whose trace has `llm` spans
gets up to three lines after `t`:

<!-- docs-check: skip: the lines of a rollout that returns a trace with model calls, which the example's does not -->
```text
  model calls  7 in this call (the llm spans of the trace it returned)
  tokens  4,812 in, 391 out (recorded on 7 of 7 model calls)
  at a sweep's size  3,568 rollouts like this one would make about 24,976 model calls; other conditions can differ
```

`model calls` is the number of `llm` spans. `tokens` sums the tokens those spans carry, and says
on how many of them tokens were recorded; it is left out when none carries any. `at a sweep's
size` is the same count times the rollouts the sweep would run. When the call returned no trace
the one line is `model calls  not counted: this call returned no trace`, and when the trace is
one Prove cannot read it is `not counted` too; the call is still a good one. No line gives
dollars from tokens: Prove holds no price of a model, so the only dollar figure for your agent's
calls is the one `[cost]` declares. A plain trial does not apply a `[capture]` table, so an
agent whose calls are recorded only by capture is `not counted` there, and a sweep's stored
traces hold its calls; a named case applies it, as a sweep does (see
[A named case](#a-named-case---config-and---seed)). Nothing is stored to remember the count.

**What the rollout prints goes to stderr, never to stdout**, with `--json` or without, however it
is written: a `print` in the rollout or when the target is imported, a write to
`sys.stdout.buffer`, `os.write(1, ...)`, a program the rollout starts. It arrives as it is
written, each line once. The `printed` line counts the lines written to stdout (a last line with
no newline among them), not what the rollout wrote to its own stderr, which is passed on too.

**A call that does not end in an Episode the sweep could store** exits 1. Stdout keeps the `try`
lines and gains no `ok` line. Stderr gets one `error:` line, then for a raise the file and line it
was raised in (`raised in`), the line of the target's own module that called it when that is
another line (`called from`), and where the whole traceback was appended (`traceback`); then one
`next:` line, the trial again. A file under the spec's folder is shown by its path from there.
`--debug` prints the traceback too.

<!-- docs-check: file broken_rollout.py -->
```python
from poisson_prove import Episode


def rollout(cfg, seed):
    task = cfg["task"]  # the spec's axis is task_id: this raises on every call
    return Episode(outcome="success", t=1, horizon=20, meta={"case_id": task})
```

<!-- docs-check: run -->
```console
$ poisson-prove sweep --dry-run --target broken_rollout:rollout
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0
…
$ poisson-prove sweep --try --yes --target broken_rollout:rollout  # exits 1
try  one call of broken_rollout:rollout on task_id search · tool_fail_rate 0, seed 3849055552, on this machine
  cost  nothing: prove.toml declares that a rollout costs nothing; Prove stores nothing
error: the rollout raised KeyError: "task"
  raised in  broken_rollout.py:5
  traceback  ~/.cache/poisson-prove/errors.log
  next: poisson-prove sweep --try --target broken_rollout:rollout
```

The endings that exit 1, each with its `error:` line:

| the call | the `error:` line says |
|---|---|
| raised, in the rollout or while the target was imported | the exception's type and message, with the `raised in` and `called from` lines |
| ran past its limit | `the rollout ran past 300 s and was ended`, with the limit that applied |
| returned something that is not an Episode | the type it returned |
| returned an outcome `[declare]` does not list | the outcome, and the outcomes the table lists |
| returned an Episode a sweep could not store: a `meta` that is not JSON, or an outcome or a `case_id` that is not valid Unicode | what could not be stored, in the words a sweep stores with its errored episode |
| ended its own process before it returned | the exit code |

With `--json`, a good call prints one `poisson-prove.sweep/1` document, verdict `ok`, with a `try`
object: `condition`, `seed`, `outcome`, `t`, `horizon`, `meta` (all of it: the packaged example's
also holds the steps it recorded, left out below), `seconds`, `printed` (the count of lines),
`model_calls` (the count of `llm` spans, or null when the call returned no trace Prove can read)
and `tokens` (`input`, `output` and `calls_with_tokens`, or null when no `llm` span carries
tokens).
A failed call prints the `failed` document below instead, with the same exit code and the same
lines on stderr.

<!-- docs-check: run -->
```console
$ poisson-prove sweep --try --yes --json
{
  "schema": "poisson-prove.sweep/1",
  "verdict": "ok",
  "sentence": "the rollout ran once and returned \"completed\" in 0.0 s",
  "try": {
    "condition": {"task_id": "search", "tool_fail_rate": 0.0},
    "seed": 4088004625,
    "outcome": "completed",
    "t": 8.0,
    "horizon": 20.0,
    "meta": {"task_id": "search"},
    "seconds": 0.0004,
    "printed": 0,
    "model_calls": 0,
    "tokens": null,
    "in_spec": true
  },
  "next": ["poisson-prove sweep"]
}
```

From 0.6.0 the `try` object also has `in_spec`, whether the condition called is one of the spec's;
a plain trial's always is.

`--try` goes with the spec, `--target`, `--replicates`, `--max-mde`, `--salt`,
`--episode-timeout`, `--yes`, `--json` and `--store`, and with `--config` and `--seed`, which
name the one case to call ([A named case](#a-named-case---config-and---seed) below). With `--dry-run`, `--resume` or
`--pair-with` it is a wrong command line (exit 2): the first contradicts it, and the other two
name a stored run for a call that stores nothing. `--name` and `--note` are checked as a sweep
checks them and change nothing about the one call. On a spec or `--backend` set to Modal or a
cloud account, the remote backends' own options are not read; on this machine they are refused
as for a local sweep, exit 1 (the table below).
`--max-rollouts`, `--batch-size` and `--episode-timeout` are not checked there as a sweep checks
them: `--batch-size 0` and `--max-rollouts 0`, which a sweep refuses, are taken, and an
`--episode-timeout` of 0 or less is the call's limit as given, so a call that is not over at once
ends as a `timeout` where a sweep is refused (exit 1). `--max-cost` holds a sweep's
estimate, so the one call is made whatever the cap is, with or without `[cost]` in the spec, and
a `note:` line says so. No trial applies the spec's `[chaos]` fault. A plain trial calls the
rollout with no `[capture]` recording; a named case records it as the sweep does. A spec with a
`[capture]` table needs the `agent` extra installed for either, and is refused without it.

### A call that was made and failed, with `--json`

Exit 1 from a trial means one of two things: the setup was refused before anything of the call
ran, or the call was made and did not end in an Episode the sweep could store, which may have
spent your agent's calls. With `--json` the second prints one document on stdout, verdict
`failed`, so a program tells them apart without reading text; a refusal before the call leaves
stdout empty (but for the power check's, which prints `refused`). The `error:` line, its frames
and the `next:` line still go to stderr, the same as without `--json`, and the exit code is still
1. For a named case whose rollout raised:

<!-- docs-check: run -->
```json
{
  "schema": "poisson-prove.sweep/1",
  "verdict": "failed",
  "sentence": "the rollout raised KeyError: \"task\"",
  "call": {
    "condition": {"task_id": "refund", "tool_fail_rate": 0.55},
    "seed": 7,
    "in_spec": true,
    "ended": "raised",
    "during": "call",
    "outcome": null,
    "seconds": 0.0387,
    "printed": 0
  },
  "next": [
    "poisson-prove sweep --try --target broken_rollout:rollout --config \"{\\\"task_id\\\":\\\"refund\\\",\\\"tool_fail_rate\\\":0.55}\" --seed 7"
  ]
}
```

The `call` object says how the call ended, on which case and seed:

| Key | What it is |
|---|---|
| `call.condition`, `call.seed`, `call.in_spec` | the case and the seed the call was made with, as a good call's `try` object gives them; with `--config` alone, the seed the call used |
| `call.ended` | `raised` (in the rollout, or while the call's own process imported the target), `timeout` (it ran past its limit and was ended), `exited` (its process ended itself before returning), `not_an_episode` (it returned something else), `unstorable` (an Episode a sweep could not store: its `meta` is not JSON, or its outcome or its `case_id` is not valid Unicode), `undeclared_outcome` (an outcome `[declare]` does not list). The list may gain a word |
| `call.during` | for `raised` and `timeout`, `import` or `call`: whether the call's own process was importing the target or running the rollout; null for the others |
| `call.outcome` | for `undeclared_outcome`, the outcome the rollout returned; null for the others |
| `call.seconds` | how long the call's process ran |
| `call.printed` | the lines the rollout wrote to its stdout |

The document has no `try` object. Nothing else about a failed call changes: nothing is stored, a
raise's traceback goes to the errors log, and the text without `--json` is as it was. So under
`--json`, `ok` is a good call, `failed` with exit 1 a call that was made and failed, `refused` a
design the power check refused, `stopped` a no at the question or a Ctrl-C, and an empty stdout
with exit 1 a setup refused before the call. `failed` with exit 3 is an unexpected failure of Prove
itself, and has no `call`.

### A named case: `--config` and `--seed`

A trial given `--config`, `--seed` or both is a *named case*: one conversation, called by its
condition and seed, as a stored conversation was called. A trial given neither is the plain trial
above.

<!-- docs-check: run -->
```console
$ poisson-prove sweep --try --config '{"task_id": "refund", "tool_fail_rate": 0.55}' --seed 7 --yes
try  one call of poisson_prove.examples.mock_agent:rollout on task_id refund · tool_fail_rate 0.55, seed 7, on this machine
  cost  nothing: prove.toml declares that a rollout costs nothing; Prove stores nothing
ok  the rollout ran once and returned "violated" in 0.0 s
  condition  task_id refund · tool_fail_rate 0.55
  seed  7
  case  named on the command line; one of the spec's conditions
  outcome  violated (a failure)
  t  3 of 20 tool_calls
  model calls  none in the trace this call returned
  next: poisson-prove sweep --dry-run
```

**Which case and which seed.** With `--config C` the case is `C`; without it, the spec's first
condition, as for a plain trial. With `--seed N` the seed is `N`; without it, the seed replicate 0
of that case gets under the salt (`--salt`, or a fresh one). So `--config C --salt S` is the call
replicate 0 of `C` received in a run swept with `--salt S`, whether or not `C` is one of the spec's
conditions. `--seed` with `--salt` is a wrong command line.

**`--config`** takes one JSON object, as `inspect --json`'s `reproduce` and `Store.read` give a
condition under `config`. It is read as strict JSON: `NaN`, `Infinity` and `-Infinity` are
refused, so is a number a 64-bit float cannot hold (`1e400`, or an integer of 400 digits), a key
given twice in one object, and anything that is not an object. `--config @PATH` reads the object
from the file at `PATH`, as UTF-8, for a config longer than a command line takes (about 128 KB for
one argument on Linux, 32,767 characters for a whole command line on Windows); a file that cannot
be read is a wrong command line. The rollout's `cfg` is the object as Python's `json` reads it,
with nothing changed to the spec's axis types: `1` is an `int` even on an axis of floats, `true` a
`bool`, `null` `None`, nested objects and arrays as they are, keys in the order given.

**`--seed`** takes a whole number from 0 to 9223372036854775807 (2^63 - 1), in decimal digits with
no sign, no space, no underscore and no leading zero; anything else, `-1` included, is a wrong
command line. The rollout gets it as an `int`. Every seed Prove derives is below 2^32; a reader
whose JSON numbers are 64-bit floats (JavaScript, `jq`) reads a seed above 2^53 inexactly, so such
a reader keeps it as text.

Given twice, the last `--config` or `--seed` is the one used, as for every option of `sweep`.

**`in_spec`.** The `try` object's `in_spec` is true when the case is one of the spec's conditions,
compared as the store compares conditions (`config_hash`): numbers as floats (`1` and `1.0` are one
value), a boolean apart from a number (`{"flag": 1}` and `{"flag": true}` differ), key order not
counted. A case with a key the conditions lack, or lacking one they have, is not one of them. A
case that is not is called all the same. In text, a named case has a `case` line under `seed`
saying which it is.

**A named case is not sized.** The power check is not asked: one named conversation is not a
sweep's design, so a spec the check refuses can still be called this way, and no `note:` about the
design is printed. A plain trial is sized, because it stands for the first call of the sweep the
spec describes, and on a design the check refuses it is refused as the sweep would be. So
`sweep --try --salt S` on a spec of one condition at one replicate is refused, and
`sweep --try --config <that condition> --salt S` makes the same call.

**`[capture]` on a named case.** A named case installs the spec's `[capture]` table in the call's
own process and records the one call as a sweep records each of its calls, so its `try` object
holds `meta["trace"]`, `model_calls` counts the trace's `llm` spans and `tokens` their tokens. The
ids in that trace name no run and no episode. A plain trial installs nothing, as before. No trial
applies `[chaos]`.

**Where the rest of a pinned call is.** A named case's `try` object has no `target_file` and no
price. Both are in `sweep --dry-run --json` of the same spec and target, without `--try`,
`--config` and `--seed`: `target_file`, and `cost.agent_usd_per_rollout`, the price of one call as
`[cost]` declares it. On a spec of one condition at one replicate add `--max-mde 1`, or the power
check refuses the dry run.

**What follows the call.** A good call's `next:` is the sweep's dry run, on the spec, the target and
the store you typed, with the backend, the cap, the other remote options and the
`--episode-timeout` you typed. A cap is left out where that sweep has nothing for it to hold: on this
machine, for a spec with no `[cost]`. A failed call's `next:` is the same call again: `--config` as
given and `--seed` with the seed the call used, so the line, run with `--yes`, calls the same case.

**The options beside it**, with a plain trial and with a named case:

| Option | Plain trial | Named case |
|---|---|---|
| `--dry-run`, `--resume`, `--pair-with` | wrong command line (exit 2) | the same |
| `--salt` | the seed's salt | the seed's salt without `--seed`; with `--seed`, exit 2 |
| `--replicates`, `--max-mde` | read by the power check | exit 2: they size a sweep, and a named case is not sized |
| `--max-cost` | not held, with a `note:`, whether or not the spec declares `[cost]` | the same |
| `--max-rollouts` | read by the `at a sweep's size` line; on a design the check refuses, also by the refusal's priced lines | read by the `at a sweep's size` line |
| `--name`, `--note` | checked as a sweep checks them, and not used | the same |
| `--batch-size` | taken, and not used | the same |
| `--episode-timeout` | the call's time limit; not checked as a sweep checks it, so with 0 or less a call that is not over at once ends as a `timeout` | the same |
| `--target`, `--yes`, `--json`, `--store`, `--plain`, `--debug` | as for a sweep | the same |
| `--backend` and the remote options | on a spec set to Modal or a cloud account, the call is on this machine with a `note:`, and the remote options are not read; on this machine, a remote option is refused as it is for a local sweep (exit 1) | the same |
| `--config`, `--seed` without `--try` | wrong command line (exit 2) | |

**The order of the checks.** The first that applies is the one you see:

1. The command line: every wrong command line above, before the spec is read, with nothing
   imported and nothing on stdout.
2. The spec and the target, as `--dry-run` checks them: each refusal exits 1, with nothing on
   stdout; a target whose import raises is refused here, before the question. A spec that names
   no target, run without `--target`, is a wrong command line (exit 2).
3. The power check, for a plain trial only: exit 1, and with `--json` the refusal's document.
4. Off a terminal without `--yes`: exit 2, naming `--yes`.
5. The question; a no exits 0, a Ctrl-C 130.
6. The call, and how it ended.

Without `--json`, the `try` and `cost` lines are printed before steps 4 to 6, so they stay on
stdout when the call is not made or fails. With `--json`, stdout holds nothing after a wrong
command line or a refusal other than the power check's, the `stopped` document after a no or a
Ctrl-C, and the `failed` document after a call that was made and failed (step 6 only).

## What the target prints, with `--json`

With `--json`, stdout holds the one document and nothing else, whatever the target does.
Everything the target writes to stdout goes to stderr instead, once, as it is written: a `print`
in the rollout or at import, a write to `sys.stdout.buffer`, `os.write(1, ...)`, the C library, a
program the target starts, an `atexit` hook, and all of these under `--episode-timeout` too.
Nothing is dropped while stderr is read, and the exit code is the one the sweep would have had
without `--json`. When stderr's reader has gone, see [the exit codes](#exit-codes).
Two refusals print a document, with verdict `refused` and exit 1: the power gate's (see [the
refusal's document](#the-refusals-document-with---json)) and, from 0.7.2, any refusal of a
`--dry-run`; any other leaves stdout empty. A `--try` whose call was made and failed prints the
`failed` document, exit 1 (see [A call that was made and
failed](#a-call-that-was-made-and-failed-with---json)), and a sweep that stopped or failed after
work started prints its document, exit 3.

For a caller, three things follow:

- Read both streams. A caller that pipes stdout and stderr and reads only stdout can hang on a
  target that prints a lot, because stderr's pipe fills: 200 kB a rollout is enough.
  `subprocess.run(capture_output=True)` reads both and does not hang.
- Look for the line that starts `error: `, not for stderr's first line, which can be the
  target's text. The target's lines sit among the progress lines, and text the target left
  without a newline at its end sits in front of whatever stderr gets next.
- The target sees stderr as its stdout. With stdout piped and stderr a terminal,
  `sys.stdout.isatty()` is true in the target, so a framework may draw there.

A target that calls `sys.exit` never ends the command with its own code. What it does depends on
where it runs:

- In the sweep's own process it ends the sweep with exit 3 and one `error: ` line that names the
  errors log, with `--json` or without: at import, on this machine and on a cloud account, and in
  a rollout on this machine without `--episode-timeout`.
- In a rollout's own process it is an errored row and the sweep goes on: on this machine with
  `--episode-timeout`, and on Modal and on a cloud account. Where those run without an episode
  timeout, which is a cloud account's default, it ends its whole batch, which is tried again and
  then stored as errored rows. On Modal a target that is a top-level module (`agent:rollout`) is
  imported only in the container, so a call at its import ends its batch the same way.
- Under `--dry-run` and `--try` an import that calls it is refused, exit 1: the target's on this
  machine and on a cloud account. On Modal the package the target sits in is imported here to find
  the target (for `pkg.agent:rollout`, `pkg/__init__.py`), in a process of its own for a sweep as
  for its dry run, so a call there refuses both, exit 1. A top-level Modal target is not imported
  here, so its dry run passes. On a cloud account a confirmed sweep whose first rollout calls it is
  refused too, exit 1: the plan runs nothing, but once the sweep is confirmed, and before a node
  starts, Prove runs that rollout on this machine as a worker would, and a `sys.exit` there is a
  first rollout that does not run (the `error:` line starts `job 0 does not run in`); with an
  episode timeout (`--episode-timeout`, or `episode_timeout` in `[cloud]`) that rollout runs in a
  process of its own in both views, the call is an errored episode in each, and the sweep is not
  refused. With `--try`, a call that calls it was made and failed, exit 1.

Without `--json` nothing moves in a sweep: the target's text stays on stdout, around Prove's own
lines. (`--try` is the exception: there the rollout's text goes to stderr either way.)
`--dry-run` shows nothing of what the import writes, with `--json` or without, because the check
is not a run. On Modal and on a cloud account, what a rollout writes stays with the worker, in
Modal's logs or the cluster's. On a cloud account what the target's import writes in the sweep's
own process, and on Modal what the Modal client writes there, goes to stderr as above; on Modal
the package the target sits in is imported in a process of its own, and nothing it writes is
shown.

## How the episodes ended

A sweep that ran to its end counts its episodes by the outcome they ended in, on the `outcomes` line,
with the declared outcomes none ended in at 0. Episodes that raised or timed out have no outcome, and
the `errors` line counts them by the error's name, the class of the exception, the commonest first.
The last `next:` line shows three of the commonest. A sweep stopped by `--max-rollouts` or from the
terminal app has the `errors` line too. One ended by Ctrl-C, by `stop_cost` or by an error of its
own has not: `poisson-prove inspect` with the run's name lists its errors.

<!-- docs-check: skip: needs a target that raises -->
```text
done  400 rollouts in run "agent 2026-12-29 b" (complete) in 0.9 s
  outcomes  api_error 0 · correct 247 · wrong 139
  episodes with an outcome  386
  episodes with no outcome  14
  errors  TimeoutError 10 · ConnectionError 4
  …
  next: poisson-prove inspect "agent 2026-12-29 b" --event TimeoutError --limit 3
```

One such episode alone is named with its condition and its replicate:
`errors  TimeoutError 1 (case sum, replicate 6)`.

When a condition has no answers, as [`check`](check.md) counts them, a note on stderr says so, and the
sweep still exits 0. Here the provider refused every call and the agent ended each episode in
`api_error`:

<!-- docs-check: skip: needs a target whose every call is refused -->
```text
note: 2 conditions with no answers (in each, 0 of 200 answers; all 200 ended in api_error): case capital, case sum
done  400 rollouts in run "agent 2026-12-29 a" (complete) in 1.3 s
  outcomes  api_error 400 · correct 0 · wrong 0
  …
```

A gate over that run fails, so look at what the episodes kept first, with the first `next:` line,
`poisson-prove inspect latest --event api_error --limit 3`. Where such a condition's episodes ended
mostly in an error, that line names the error, and it is not given twice.

When more than half of a run's episodes ended in an outcome it declares neither a failure nor a
success, a note says how many: `note: ended in neither a failure nor a success: 577 of 600
(api_error)`. The sweep still exits 0, and the note above stands for it where every such episode is in
a condition with no answers.

## When the first batch has no outcome

A Modal or cloud sweep whose first batch has no outcome in any rollout stops there. Every rollout
of that batch raised, timed out, or failed for an infrastructure reason after its retries, so the
rest would only cost money to say the same. The first batch is the first to come back, of at
least 32 rows (or a whole batch, when batches are smaller). The sweep cancels what is in flight,
keeps every batch that already came back, stops the cluster on a cloud account, and leaves the run
partial. It prints `stopped  every rollout of the first batch had no outcome, so the sweep stopped
after …`, the commonest error, one `next:` line that inspects three of the errored episodes, and
an `error:` line, and exits 3. There is no resume line: resuming would run the same broken target.
A first batch with one outcome in it does not stop the sweep, and errors in later batches never
do. A local sweep is not stopped this way. It runs to the end, and when every rollout errored it
prints `stopped  every rollout errored in run …`, the commonest error in the first line of its own
words, and the same kind of `next:` line, and exits 3. An error's text can hold whatever your agent
put in it; it is printed there and is not in the `--json` document.

## Exit codes

- `0`: the sweep ran to the end and the run is complete; with `--dry-run`, the plan was printed.
  With `--try`, the one call returned an Episode the sweep could store, or the answer at the
  question was no and nothing was called.
- `1`: refused before anything ran, and nothing was written: the store's path is a file, is under
  one, cannot be opened or cannot be written, the spec or the rollout is wrong, the target's import
  raised an error (on Modal, the import of the package the target sits in: the target's own module
  is imported only in the container), an option is out of range (but for the two under `2`), the run
  `--pair-with` names was imported from another tool or holds seeds of its own, the design is
  underpowered, the backend's extra is missing, the estimate is above `--max-cost` (or, on this
  machine, `--max-cost` was given and the spec declares no `[cost]`), a faulted sweep's agent on
  this machine has loaded no client library, a resume on Modal or a cloud account is refused at its
  start, or on this machine because another process completed its run meanwhile, which leaves the
  run as it was, or the question cannot be asked (piped, without `--yes`). Declining the question
  also writes nothing. On a cloud account one refusal comes after one or two calls of the rollout:
  once the sweep is confirmed, and before a node starts, the first rollout is run on this machine as
  a worker would run it, and again as this machine would when that gave an error or passed its
  episode timeout. The sweep is refused when the second gives an Episode or another kind of error
  (`job 0 differs`), when a call cannot be made or ends the code that makes it, as `sys.exit` does
  without an episode timeout (`job 0 does not run in`), and when the process running it ends without
  a reply or the call runs past 600 seconds (`the rehearsal of job 0`). Nothing is written, and on
  `--resume` nothing is added to the run. `rehearsal` under `[cloud]` changes which calls are made.
  A cloud sweep refused later, once Prove has asked for a machine, as when no node could be
  launched, leaves its charge in the spend ledger, the boot and the idle allowance, though no
  machine ran; one refused before that is charged nothing. With `--try`, also a call that was made
  and did not end in an Episode the sweep could store: it raised, ran past its limit, returned
  something else or an outcome `[declare]` does not list, or ended its own process. With `--json`, a
  sweep the power gate refuses also prints its document on stdout, verdict `refused`, and a trial's
  call that was made and failed prints one with verdict `failed`, which is how a program tells the
  two meanings of 1 apart; the exit code is 1 as before. With `--json`, every `--dry-run` that is
  refused prints a document, verdict `refused`, whose `reason` says what the refusal is about:
  `store`, `spec`, `option`, `run`, `target`, `setup`, `cost`, or `underpowered` for the power gate.
  The same refusal of a sweep that is not a dry run prints nothing on stdout, the power gate's
  excepted.
- `2`: the command line is wrong, such as `--pair-with` and `--resume` together, `--replicates`
  below 1, or on this machine a `--max-cost` below 0 or not finite. With `--try`,
  also `--dry-run`, `--resume` or `--pair-with` beside it, and a stdin that is not a terminal
  without `--yes`. With a named case, also a `--config` that is not one strict JSON object or a
  file that cannot be read, a `--seed` that is not a whole number from 0 to 2^63 - 1, `--seed`
  with `--salt`, and `--replicates` or `--max-mde`. `--config` or `--seed` without `--try` is
  one too.
- `3`: stopped or failed after work started: `--max-rollouts` reached (resume it), every rollout
  errored (the run is stored complete; `inspect` shows the errors), on Modal or a cloud account
  the first batch had no outcome in any rollout (the run is partial), or on a cloud account the
  spend reached `stop_cost`, while the nodes started or while the job ran, the cluster failed to
  start after the cloud had launched a node, or Prove could not confirm the nodes stopped. Also a
  target that called `sys.exit` in the sweep's own process
  (see [What the target prints](#what-the-target-prints-with---json)),
  with `--json` or without, and any unexpected failure. With `--json` each of these prints one document: its verdict is `stopped` for a stop and
  `failed` for an error after work started, `stopped_by` says which case it is (`max_rollouts`,
  `first_batch_errored`, `stop_cost`, `error`, or null when every rollout errored), and it names the
  run and counts the rows kept once the run was written. Without `--json` the verdict line's first
  word is the same, `failed` for an error and `stopped` for a stop, followed by its `next:` lines,
  the command that resumes a partial run among them. The one `error:` line on stderr ends with the
  run's id once the run was written; for an unexpected failure it also names the errors log. An
  unexpected failure before the run is written prints only its `error:` line, which names the errors
  log and no run; on a cloud account whose nodes had started it prints the `failed` and `cluster`
  lines too.
- `130`: interrupted; what ran is kept and the run is partial, to resume, and the run records
  that it was interrupted. On macOS and Linux a sweep takes three signals this way wherever it
  runs, on this machine, on Modal and on a cloud account: Ctrl-C (SIGINT), a `kill` (SIGTERM)
  and a closed terminal (SIGHUP). The conversations that had finished are written first; the one
  in flight is not kept, and a resume runs it again. A sweep with nothing left to run when the
  signal comes ends as it would have, with exit 0. With `--try` or `--dry-run`, a signal at the
  question, during the call or during the check ends the process Prove started, and nothing is
  written. On a cloud account the cluster is stopped first, then the sweep exits 130. With
  `--json` the document says `stopped_by` `interrupt` and, in `signal`, which signal came first.
  The code is 130 even when the output pipe is closed, as when the sweep is piped into a program
  that has already exited.

Every code is the one the sweep would have had with its output read. When the program reading
stdout or stderr has gone (`| head`), what would have been printed there is dropped, the sweep
runs to the end it would have had, every rollout included, and the code is that ending's: 0 for a
complete run, 1 for a refusal, 3 for a stop or a failure. Nothing is said about the closed pipe.
That is what Prove itself prints. What the target prints to a stream whose reader has gone
(stdout without `--json`, stderr with it) may be dropped or may raise `BrokenPipeError` in the
target, as in any program: once Prove has found the reader gone the target's prints are dropped
too, and before that one that raises is an errored episode in a rollout and a failed import at
import. For everything Prove writes, the code stays one of those listed here. What the target
writes to such a stream while Python shuts down (its exit hooks, logging handlers,
multiprocessing finalizers) can end the process with Python's own code 120, as in any Python
program.
[The promise page](../stability.md#the-exit-codes) says what is not checked on Windows.

## What it writes

One run in the store: a folder named by the run's id under `./prove-runs` (or `--store`) holding
`manifest.json` (the spec, the salt, the backend, the design and the status), `events.jsonl` (the
run's progress, line by line) and `episodes/`, the episodes as Parquet. A dashboard the store
already has is refreshed. `--dry-run` writes nothing. The layout is in
[The artifact format](../artifact-format.md).

`--try` stores nothing: no run, no store folder, no ledger line, nothing under `.poisson/`, and
no byte code beside your files. The one thing it can write is the traceback of a call that
raised, appended to `~/.cache/poisson-prove/errors.log`, the log an unexpected failure goes to.

A cloud sweep also appends to the spend ledger the `[cloud]` table names, and keeps a record of
what it started, and whether it has stopped it, under `$XDG_STATE_HOME/poisson-prove/cloud/`
(`~/.local/state` when the variable is unset). `sweep` never writes the spec.
