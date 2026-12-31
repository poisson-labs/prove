# What the statistics claim

Prove compares two runs of the same sweep and says, per condition, whether a failure became more
or less common, and how large a change it would have caught where it saw none. This page says in
plain words what each number and each verdict word means, and what Prove never claims.

## The pieces

**A condition** is one combination of the sweep's axis values, such as task `refund` at tool
failure rate 0.55. Each condition runs the same number of episodes, its replicates, in each run.
Prove compares a condition in one run with the same condition in the other, never across
conditions.

**An event** is an outcome being counted, such as `timeout`. A comparison reads the events you
name with `--event`, or else the failures and successes the runs declare, or, for runs that
declare none, every outcome but the most frequent one. Whether a rise of an event is
bad or good comes from the runs' `[declare]` table: a failure that rises is worse, a success
that rises is safer. An event with no declared kind is only said to go up or down.

**A rate** is the share of a condition's episodes that ended in the event by the comparison's
horizon, the most time an episode had. Every outcome present competes with the others: an
episode that ended in `violated` cannot also time out. Episodes that errored, with no outcome at
all, are left out of the rates and counted on their own (the coverage); when one run errored much
more than the other in a condition, the comparison says so.

**A test** asks, per condition and event, whether the two rates differ by more than chance would
explain. There are three, and the comparison names the one it used:

- the paired test (exact McNemar), for two runs that share their seeds (`--pair-with`): it
  compares each episode with its twin, and only the pairs that ended differently carry
  information, which makes it the stronger test when the runs agree on most episodes. It is the
  default for paired runs. [Pairing](pairing.md) explains when runs are paired;
- Fisher's exact test, for two runs treated as separate samples: the default otherwise;
- the log-rank test, on how soon the event happens rather than whether it does by the horizon
  (`--method logrank_bh`). It tests the event's own hazard, and says so when a competing outcome
  moved at the same time.

**q** is the false discovery rate, 0.05 by default. Many conditions times several events is many
tests, and some would come out significant by chance alone. Prove adjusts each p-value over the
whole family of condition-event pairs (Benjamini and Hochberg) and flags a pair when its adjusted
value is below q: of the pairs flagged, at most 5% on average are expected to be false alarms. That
guarantee is proven for tests that are independent or positively related; the events of one
condition compete with each other, so read it as close rather than exact.

A p-value that equals its level is not below it. A computer rounds both, so Prove reads a p-value
within a millionth of a millionth of the level's own size as equal to it. The flags, the verdict, the
limits, the fragility and the groups all read it so, and all from one p: 2 failures of 4 against 0 of
12 has a p of exactly 1 in 20, and at q 0.05 it is too small to tell.

**The verdict word** is stricter than the flags. It counts only the changes that also hold at the
family-wise level, where the chance of even one false alarm in the whole comparison is at most
5%. Each condition is tested twice, for a rise and for a fall, and Holm's procedure at q runs over
both tests of every condition, so a false alarm includes a change counted in the wrong direction,
and the bound holds however the conditions depend on each other; under the log-rank test it is
approximate, as the next paragraph says. The paired test gives the two p-values itself. Fisher's
test and the log-rank test give one two-sided p, and a condition takes half of it the way it moved
and one minus that half the other way; with runs of unequal size that half is not Fisher's own
one-sided p. A condition flagged but not counted is shown as such (`flagged only`), and a line that
counts flags says so where fewer count: `0 safer, 5 worse flagged (0 safer, 2 worse counted)`.

**Under the log-rank test the verdict's level is approximate.** The log-rank p comes from a normal
approximation. Halving it is close when the two runs have about as many episodes in a condition.
When one run has far more than the other and the event is rare in the smaller, the half is too
small on one side, the side that says the smaller run had the event sooner or more often, and the
verdict can count a change that is not there. A simulation with nothing changed, 18 conditions and
q 0.05 tried smaller runs of 10, 30 and 100 episodes, larger runs with 1, 2, 5, 10 and 40 times as
many, and 1 to 10 events expected in the smaller run (1 to 5 with 10 episodes there). The chance of
at least one false alarm was above 5% in every case tried where one run had 5, 10 or 40 times the
other's episodes and the event could happen at any step: between 0.057 and 0.18, the worst at 40 to
1 with 10 episodes in the smaller run and 1 event expected there. At 2 to 1 it was above 5% only
with 10 episodes in the smaller run and 3 to 5 events expected, up to 0.07. Where every episode
ends at the same step it was above 5% at 5 to 1 and beyond mostly with 5 events or fewer expected
in the smaller run, and also at 6 to 10 events in most cases tried with 100 episodes in the smaller
run; the worst there was 0.17. With runs of equal size it stayed within 5%, but for 10 against 10
with 5 events expected, at 0.057. So a condition compared under log-rank carries a caveat when its
larger run has 5 or more times the smaller run's episodes with an outcome, or when the smaller has
10 or fewer and the larger at least twice as many: `holm_one_sided_note` reads `approximate level`
in `--json`, and `diff` and `check` print a `log-rank level` line that names the condition. The
caveat changes no number, no verdict and no exit code: it says the level may not be the one
printed. It does not change whether a condition is counted: a condition inside that line carries it
whether it is counted or not. Not every condition that carries it is off: in the same simulation
some cases inside that line stayed within 5%. Not tried: smaller runs of under 10, 11 to 29, 31 to
99 or over 100 episodes; ratios between those named, or above 40 to 1; more than 10 events expected
in the smaller run (more than 5 with 10 episodes there), or fewer than 1. The paired test uses its
own exact one-sided tails. Fisher's test kept its printed promise in every case tried (60 cases
without censoring before the horizon, up to 40 to 1), though its halved value leans one way, toward
a rise in the smaller run, when the runs differ in size; cases with censoring before the horizon
were not tried.

**An interval on the change** comes with every condition, significant or not: a score interval
on the difference of the two rates (Miettinen and Nurminen's for separate samples, Tango's for
paired ones), at a level that keeps the flagged intervals' false coverage at q (Benjamini and
Yekutieli). Each condition's own share has a 95% Wilson interval, not adjusted.

**The detection limit** is the smallest change in a condition's rate the test would have flagged
4 times in 5 had that condition alone changed, from the rate it was at. Prove gives it per
direction, a rise and a fall, for every condition, and on every line that says nothing moved. A
condition whose rate was 0 has no room to fall, and one with too few episodes may have no limit at
all; both are said in words.

The limit is not a wall. A change of exactly that size is missed 1 time in 5, and a smaller one is
still caught, less often the smaller it is. In the designs measured, half the limit was caught 16 to
30 times in 100: 100 and 194 replicates, a true rate of 0.10 before the change, 1, 9 and 18 tests,
under the paired test and under the one for two separate samples; other designs were not measured.
So a condition with no flag may still have changed.

Before any comparison, `runs --json --baseline` gives a finished run's `baseline`: per condition,
the smallest rise and fall a comparison paired with it, and of the same size, would catch there.
It is a detection limit known before the second run, not a measure of how a rate varies between
runs; once the comparison exists, its own limits are the ones to read.

**The power gate** is the same limit computed before a sweep runs, at the worst base rate the
design could meet. If it is above the change you accept, `--max-mde`, 0.20 by default, `sweep`
refuses the design and names the replicates it needs. A first sweep is planned for the paired
comparison that follows it: it is read with the test for two separate samples and with the paired
test, with no credit for pairing, and passes only when both limits are within the change you
accept. A run records the change it accepted; the comparison uses it as its threshold.

The worst base rate is the one with the largest limit, over every base rate from 0 to 1. So the
gate's limit is the smallest change that would be caught from every base rate that leaves room for
it, and it does not depend on the change you accept. In a small design it can be larger than the
room the middle base rates have: at 20 replicates over 18 tests the paired test's limit is 0.661,
and from a base rate of 0.435 to 0.565 it would catch no change 4 times in 5, up or down.

An exact test's power does not rise evenly with the replicates: the counts the test rejects move
in whole steps, so the power saws up and down as replicates are added. With one condition and one
event, the test for two separate samples catches a change of 0.20 from every base rate 4 times
in 5 at 102 replicates, not at 103 to 107, and again from 108 on. So from 0.7.2 the gate passes a
number of replicates under that test only when that number and every larger one reach the power:
102 is refused, and 108 is the fewest it names. Larger numbers are read one by one until one
falls short or one clears the power by 0.75 / sqrt(N), twice the largest fall measured over
designs of 1 to 100 tests. The limit a design records is still its own, so a design refused this
way records a limit just under the change it accepted. The paired test showed no such gap in the
designs measured and is read at its own number.

**The fragility** is how many episodes would have to have ended differently for the verdict word to
change, and which word it would change to: from `worse` to `trade` says that something else would
have moved too, not that the change for the worse is in doubt. There the line gives a second number,
how many episodes would leave no change for the worse, and that one says how firm the bad news is:
`10 outcomes would change the word to "trade", 274 would leave no change for the worse`. Where the
two numbers are the same it says `as many would`. A small number means the word rests on a few
episodes. With one event compared, under Fisher's test or the paired test, it is the fewest there
are: every way the counts could have fallen is covered, one condition moving the other way included.
With two or more events, or under log-rank, the search does not cover everything. The line then says
that it may be fewer, that no set was found that would leave no change for the worse where that is
so, or, when the search found none at all, that it is not exhaustive.

## The verdict words

The first word of `diff`, `report`, `serve` and the dashboard is one of these.

- `worse`: at least one condition got significantly worse, and none got safer.
- `safer`: at least one condition got significantly safer, and none got worse.
- `trade`: at least one condition got worse and at least one got safer, in any events. One
  condition where one failure fell and another rose (a cell-level trade) counts as both.
- `no significant change`: no change counted at the family-wise level, and every condition that
  did not count could have caught a change of the threshold you accepted, 4 times in 5. The line
  says the largest limit it read. A condition flagged only at the false discovery rate can still be
  there; the `flagged only` line says so.
- `too small to tell`: no change counted at the family-wise level, and at least one condition would
  have caught a change of the threshold less than 4 times in 5. It is not a pass: a change that
  matters to you could well have been missed.
  [When it says too small to tell](../recipes/when-it-says-too-small-to-tell.md) says what to
  change.

When an event's kind is not declared, the words say only which way the rates went:

- `higher`: at least one condition's rate rose significantly, and none fell.
- `lower`: at least one fell, and none rose.
- `mixed`: some rose and some fell.

`check` adds its own two words, `passed` and `failed`, from the rule `--fail-on` gives; it also
fails when a condition's episodes all errored in one of the runs, when the second run lacks a
condition of the first, or when the paired test finds no replicate of a condition with an outcome in
both runs. The comparison's word is on its `comparison` line.

## What Prove never claims

- **Causation.** Prove compares two runs. That the change you made caused the difference is your
  reading, and it holds only as far as nothing else differed between the runs: the model's
  version, the provider's load, the data. Paired runs share their seeds, not the world.
- **Conditions you did not sweep.** A verdict is about the conditions in the grid. Nothing is
  said about a task, a rate or a model that was not an axis value.
- **Cells it did not run.** A condition that one run has and the other lacks is listed in the
  coverage and compared with nothing. `check` fails on one the second run lacks; one the second run
  adds it names as not compared, and fails on only when none of its episodes has an outcome or the
  first run is partial.
- **What an outcome means.** Prove counts labels; whether `crashed` meant your agent or your
  provider is decided by your rollout. [Defining outcomes](../defining-outcomes.md) is about
  exactly this.
- **No change.** `no significant change` says a change as large as the threshold would have been
  caught 4 times in 5 in every condition, and none was; a smaller change, or a missed one, can
  still be there.
- **Error rates after peeking.** The error bounds hold for a comparison read once. A partial run
  carries a note saying so, and so does a run resumed with more replicates after a comparison of it
  was read on this machine: Prove keeps the list of comparisons it has printed in
  `~/.cache/poisson-prove/compared.jsonl`, so a comparison read on another machine, or in CI, is
  not known to it.

[The layered report](the-layered-report.md) covers the tests that sit above the conditions: the
omnibus, the fault lines and the bound, which `diff --full` prints.
