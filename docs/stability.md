# What stays the same

A tool that reads Poisson Prove runs its commands with `--json` and reads the document each one
prints, and it reads stored conversations from Python. This page says what such a tool can rely
on from one release to the next: the keys of the four documents, the words, the exit codes, the
version line, the same bytes, the options it passes, and the Python names. The tests read this
page's own tables and hold the commands to them, so the page and Prove cannot drift apart.

## The rule

Until a `/2` exists, `poisson-prove.diff/1`, `poisson-prove.check/1`, `poisson-prove.sweep/1` and
`poisson-prove.runs/1`, and the saved `poisson-prove.comparison/1` and `poisson-prove.check/1`,
only ever gain optional keys. No key is renamed or removed, and none changes its meaning or its
type. A reader ignores a key it does not know.

The rule covers every key the four documents print, named on this page or not. The keys named
below are the ones a tool is known to read; each has a contract test. A change that breaks the
rule is a new schema, `/2`, and the CHANGELOG says so.

A saved comparison is not the document its command printed. `diff --save`, `report` and `serve`
write `comparison.json` under its own schema, `poisson-prove.comparison/1`, and `check --save`
writes `check.json` under `poisson-prove.check/1`. Neither holds `saved` or `conversations`, and
under `--methods all` `comparison.json` holds the first method's comparison alone, flat. A saved
file holds the keys of the version that saved it and never gains one later. A document from an
older Prove may lack a key a newer one prints; a reader treats a missing optional key as absent.
[The artifact format](artifact-format.md) gives both files in full. The rows below say "from
0.5.0" or "from 0.6.0" where a key first appeared in that version.

From 0.7.0 a comparison's verdict counts conditions by Holm's step-down over both directions of
every condition, where 0.6.0 ran it over the two-sided tests. No key changed its meaning or its
type: a cell's `q_holm` and `holm` are Holm over the two-sided p-values, as before, and three
optional cell keys were added for what the verdict reads. The values a comparison of the same
two runs gives can differ from 0.6.0's in every key that follows what the verdict counts:
`verdict` can name one direction where it named two, and `comparison_verdict`, `sentence` and
`fragility_note` follow it; `verdict_rule` reads `holm-one-sided`; each event's `n_holm_higher`,
`n_holm_lower`, `n_holm_worse` and `n_holm_safer` count the conditions the verdict counts, so they
need not add up to the cells whose `holm` is true; `n_flagged_only` can differ; `verdict_limit`,
read over the conditions the verdict does not count, can be a number where it was null, a larger
number, or null where it was a number; and `fragility` and `fragility_flips` can differ. A check
of the same two runs reads the same conditions, with or without `--fail-on`, so its `passed`, its
`verdict` and its exit code can differ too: it can pass, and exit 0, where 0.6.0's failed with 4.

From 0.7.2 two values can differ from 0.7.1's, with no key renamed, removed or changed in type.
An event's `max_mde_unchanged` is null in one more case: when a condition that did not move has
no detection limit in either direction, since no number is then the largest limit of the
unchanged conditions. `max_mde_unchanged_cell` names the first such condition, and the new
`n_unchanged_without_limit` counts them, so a reader tells that null from the null of an event
whose every condition moved. And a condition that did not move and has a limit one way only (a
rate of 0.01 has a limit on a rise and none on a fall, and its `mde` is null) now enters the
number, with the larger of that limit and the room of the way it cannot catch: 0.7.1 left such a
condition out, so the number can be larger than 0.7.1's. And a comparison of two
runs whose horizons differ reads an episode that reached the shorter horizon as still running
there, in both runs, where 0.7.1 counted an ending on the shorter horizon: every count, share,
p-value, limit, `truncated` and the verdict of such a comparison can differ, and it carries the
two new keys `horizon_a` and `horizon_b`. A reader that recounts a cell's `n01` and `n10` from
`conversations.pairs` counts an ending on `horizon` only in a document without `horizon_a`. A
comparison of two runs with one horizon is unchanged.
A check of the same two runs follows the comparison in both cases.

From 0.7.5 a check fails, and exits 4, when a condition's episodes all errored in one of the runs or
in both, when only the first run has a condition, or when only the second run has one and the first
is partial, where 0.7.4's compared the other conditions and could pass; its `failed_for` holds
`no_outcome`, and `fail_on` does not change it. A condition the second run adds to a complete first
run, with an outcome in at least one episode, does not fail it. A check also fails, with `no_pairs`
in `failed_for`, when the paired test finds a condition whose two runs share no replicate with an
outcome in both, where 0.7.4's could pass. And an event that a run declares and no episode ended in
is compared, at a rate of 0, where 0.7.4 refused it with exit 1. The comparison itself is unchanged
in each case. A check's `sentence` counts the conditions that count for the verdict, and says after
them how many more were flagged; 0.7.4's counted every flagged one.

From 0.7.7 a check also fails, and exits 4, when a condition it compares has no answers in one of the
runs or in both, or when a condition only the second run has has none, where 0.7.6's could pass; its
`failed_for` holds `no_answers`, and `fail_on` does not change it. An answer is an episode that
ended in an outcome its run declares a failure or a success. The rule is read only for a run that
declares at least one of each, and only when an outcome compared is one that run declares a failure
or a success: a gate on `api_error`, declared neither, is not failed by it. The comparison's
`verdict`, shares, p-values and limits are unchanged; its `sentence` opens with those conditions,
and its document and the check's list them as `no_answers`.

From 0.8.0, under the paired test, a check also fails with `no_answers` when a condition's matched
pairs, the replicates with an outcome in both runs, hold no answer in one of the runs, where 0.7.7's
could pass because the run had an answer on another replicate. Such an item of `no_answers` has
`pairs`, and its counts are of the pairs. And the `sentence` of a comparison or a check says so when
a success happened in neither run, when the two runs differ in how many episodes ended in an outcome
declared neither a failure nor a success, or more than half of one did, and, for a comparison, when a
condition has no outcome in a run; the `verdict`, `passed` and the exit code are unchanged by that.

From 0.8.0 a p-value that equals its level is never below it. Rounding put some below, so a condition
could count, or be flagged, on a p-value of exactly `q`. Such a comparison of the same two runs can
now read `too small to tell` where it read `worse` or `safer`, and a check of it can pass, exit 0,
where it exited 4; none that passed fails. The cells' `verdict`, `direction`, `holm`, `flaggable` and
limits follow, and `fragility` and `fragility_flips` can differ, since they are now worked out from
the comparison's own p-values. Under Fisher's test the last digits of `p_min` can differ.

From 0.8.0 the document of a `sweep --dry-run` that passes has one command in `next`, the sweep to
run as it was typed; `next` was an empty list there. Under `--ladder` the commands are in
`ladder.rows`, and `next` stays as it was. From Python, `poisson_prove.core.episodes` takes
`event=None`, for the episodes that errored, which ended in no outcome. And the manifest of a run
made on a cloud account has two more keys under `environment["cloud"]`: `pass_env`, the names of the
variables sent to the workers, and `rehearsal`, one of `run`, `compare` and `off`. A run made before
0.8.0 has neither. The plan of a sweep on a cloud account lists, in `plan.cloud.bundle_other_files`,
the files it sends that are not Python; its `Bundle:` line names the first ten.

From 0.7.7 four endings exit 1 where 0.7.6 exited 3, since nothing ran in any of them: a store you
may not enter, or one under such a folder, a store whose files you may not list, a `sweep --resume`
on Modal or a cloud account that is refused at its start, and a sweep on this machine with a fault
whose agent has loaded no client library. Such a sweep leaves stdout empty under `--json`, as every
refusal of a sweep that is not a dry run does but the power gate's, where 0.7.6 printed a `failed`
document; a dry run refused for its store prints `refused`, with `reason` `store`. The resume adds
nothing to the run or its log, and from Python `poisson_prove.core.start` raises `Refusal` for it,
where 0.7.6 raised `Stopped`. The other way round, a cloud sweep that failed to start exits 3 where
0.7.6 could exit 1, when the cloud launched a node for it that the cluster software did not list.
And `poisson_prove.stats.KMCurve.at` and `poisson_prove.stats.CIFCurve.at` raise `ValueError` for a
time that is not a number, where 0.7.6 returned the curve's last value.

From 0.7.5 two runs imported from another tool are compared as two separate samples, by Fisher's
test unless `--method` names another, where 0.7.4 paired them by the place of their rows in the
file. For two such runs `method`, `seed_identity_match`, the p-values, the limits, the verdict and a
check's exit code can all differ, and `--method mcnemar_bh`, `diff --methods all` and
`report --methods all` are refused with exit 1.

From 0.7.5 four kinds of value can differ, with no key renamed, removed or changed in type, and no
verdict, exit code or condition's p-value moves. `fragility` can be smaller, or a number where it was null, and
`fragility_flips` with it, which no longer names one episode twice when two or more events are
compared; `fragility_note` has a second sentence, for a search that is not exhaustive and found
none. `mde_moves_with` is null in a condition whose episodes all ended in one of three or more
compared events, where it named one of the others, and that condition's limits and `flaggable`
follow it; under the paired test it can name an event where it was null, because an episode outside
the matched pairs no longer counts, and it is null in a condition with no matched pair, where it
could name the other event and double `mde_level`. And in the fault lines a group that could be told
nothing about a rise has the limit of a fall where its `mde` was 1, so a grouping that was refused
as `underpowered` can be the one used, and the groups, their p-values and what they reject follow.

From 0.7.5 a sweep whose `--pair-with` finds a run imported from another tool is refused with exit
1, for a dry run and a sweep alike. 0.7.4 planned it as a pair and ran it, and `diff` then refused
the two runs unless it was given an unpaired `--method`. And `poisson_prove.attribution` refuses an
imported arm as `not_paired`, where 0.7.4 paired two such arms by the place of their rows too. It
takes a comparison's horizon from the conditions the comparison reads, where 0.7.4 took it from
every condition the runs hold, so an answer can differ when a condition outside the plan, or one a
candidate does not reach, ran with another horizon.

From 0.7.5 two commands exit 0 where they exited 1. `sweep --dry-run`, on this machine, of a spec
with `[capture]` where the `agent` extra is not installed prints its plan, as the sweep itself does,
and the plan's `capture` line names the extra; 0.7.4 refused it with `reason` `setup`. `--try` of
such a spec is still refused. And `init --demo --with-setup` beside the demo's own three files,
unchanged, adds the two files that are missing, and `wrote` lists those two; 0.7.4 refused it.

From 0.7.5 a sweep refuses, with exit 1 and before anything runs, a rollout that a call with two
values by position does not fit, or whose first parameter is named `seed`. 0.7.4 ran it, stored an
error for every rollout and exited 3. Any other names for the two parameters are taken, by the dry
run too, which refused all but `cfg` and `seed`.

From 0.7.6 a sweep whose fault cannot be applied exits 3 under `--episode-timeout` too, and where
`position()` is given an attempt below 1 at a step the fault is meant for, whether the agent caught
the error or not: `stopped_by` is `error` and `status` is `partial`, where 0.7.5 stored errored or
good rows and could exit 0. A rollout whose `meta` cannot be stored is an errored row whose `error`
starts `MetaNotSerializable: `, and one whose outcome is not valid Unicode has one that starts
`UnicodeEncodeError: `, where 0.7.5 exited 3 and lost the batch the row was in. `call.ended` is
`unstorable` also for an outcome or a `case_id` that is not valid Unicode, where 0.7.5 answered `ok`
with `--json` and exited 3 without. And `sweep --try` answers `ok` for NumPy values in `meta` and
`unstorable` for a key that is not text, the other way round from 0.7.5.

From 0.7.6 `poisson_prove.attribution` answers `too small to tell` for a candidate, and false for a
row's `could_tell`, where the row's own test could not have caught the change accepted; 0.7.5 could
answer `no significant change` and true. `decide` and `stage_inputs`, and the functions of
`poisson_prove.stats`, refuse with `ValueError` numbers that cannot be, where 0.7.5 returned an
answer. No key is renamed, removed or changed in type.

## The named keys

How to read the tables. A type is JSON's. "Number or null" means null where Prove has no value,
never `NaN`. "Always" means in every document of that kind, and for a key inside an object,
whenever that object is there. "Only" means the key is there in the case named and absent
otherwise. "When `verdict` is" names the documents that always carry the key; in any other
document of that kind it is absent or has its type. A key written `.name` is a sibling of the key
before it; `<event>` stands for each key of `by_event`; a "cell" is each item of
`by_event.<event>.cells`; an "entry" is each item of `runs`.

`diff --methods all` nests one comparison under each method's name. At the top, once, are
`schema`, `verdict`, `sentence` and `next`, and beside the methods `threshold`, `threshold_source`,
`omnibus`, `tree`, `runs`, `run_names` and `cost`, with `conversations` under `--conversations`
and `saved` under `--save`. Every other key named here is under each method's name, and
`method_chosen` is in the first method's alone.

A command interrupted under `--json` before it wrote anything prints its schema with the verdict
`stopped` and no key but `schema`, `verdict`, `sentence`, `next` and, for `sweep`, `stopped_by`,
`signal` when a signal caused it, and `cluster` when nodes had been started, and exits 130. A
sweep interrupted after its run was written prints the keys of a stopped sweep. "Always" does not
reach the first of those documents. One stopped while Prove was still starting exits 130 with nothing
on stdout; its one line, `stopped  interrupted; nothing was written`, is on stderr. One stopped once
its document is printed can add the line `stopped  interrupted` on stderr, and exits 130.

### `poisson-prove.diff/1`

Printed by `poisson-prove diff --json`.

| Key | Type | Present |
|---|---|---|
| `schema` | the string `poisson-prove.diff/1` | always, first |
| `verdict` | one of `safer`, `worse`, `trade`, `no significant change`, `too small to tell`, `higher`, `lower`, `mixed` | always |
| `sentence` | string | always |
| `next` | list of strings | always, last |
| `method` | one of `fisher_bh`, `mcnemar_bh`, `logrank_bh` | always |
| `method_chosen` | string: `default` when Prove chose the method, `named` when `--method` named it | only in the comparison that ran first: in every document without `--methods all`, and under it in the first method's alone |
| `q` | number: the level the comparison was read at, 0.05 unless `--q` gave another | always |
| `seed_identity_match` | true or false, as defined below | always |
| `unpaired_analysis` | true or false, as defined below | always |
| `n_tests` | whole number | always |
| `n_approximate_level` | whole number: the cells whose `holm_one_sided_note` is not null | always; from 0.7.4 |
| `horizon_a`, `horizon_b` | number: the baseline's and the candidate's own horizon, in the runs' `t_unit`. The comparison's `horizon` is the smaller, and an episode that reached it counts as still running there in both runs | only when the two runs' horizons differ; from 0.7.2 |
| `events` | list of strings: the events compared, in the order compared | always |
| `left_out` | list of strings: the outcomes the comparison left out | only when an outcome was left out; from 0.5.0 |
| `no_answers` | list of objects: each condition, compared or only in the second run, in which no episode of a run ended in an outcome that run declares a failure or a success | only when there is one, and only for a run that declares at least one of each; from 0.7.7 |
| `no_answers[].run` | one of `a`, `b` | always, but in `report --json` of one run, whose items have no `run` |
| `no_answers[].config_hash`, `.config` | string, object | always |
| `no_answers[].episodes`, `.answers`, `.no_outcome` | whole number: the condition's episodes in that run, 0, and how many of them had no outcome; where the item has `pairs`, of its matched pairs alone | always |
| `no_answers[].pairs` | whole number: how many matched pairs the condition has | only under the paired test, for a condition whose run has an answer and whose matched pairs hold none; from 0.8.0 |
| `no_answers[].outcomes` | object: each outcome the episodes ended in to its count, the commonest first | always |
| `by_event` | object: one key per name in `events`, in that order | always |
| `by_event.<event>.kind` | one of `failure`, `success`, or null | always |
| `by_event.<event>.n_safer`, `.n_worse` | whole number, or null when `kind` is null | always |
| `by_event.<event>.n_unchanged`, `.n_higher`, `.n_lower` | whole number | always |
| `by_event.<event>.max_mde` | number or null | always |
| `by_event.<event>.max_mde_unchanged` | number or null: the largest detection limit over the conditions that did not move, a condition with a limit one way only counted (from 0.7.2) at the larger of that limit and the room of the way it cannot catch; null when every condition moved, and, from 0.7.2, when a condition that did not move has no limit in either direction | always |
| `by_event.<event>.n_unchanged_without_limit` | whole number: the conditions that did not move and have no detection limit in either direction; above 0 exactly when `max_mde_unchanged` is null for that reason | always; from 0.7.2 |
| `by_event.<event>.cells` | list: one item per condition both runs have, in the order of `config_hash` | always |
| cell `config` | object: each axis name to its value | always |
| cell `config_hash` | string: 16 hex characters | always |
| cell `verdict` | one of `worse`, `safer`, `higher`, `lower`, `unchanged` | always |
| cell `n_a`, `n_b`, `events_a`, `events_b` | whole number | always |
| cell `rate_a`, `rate_b` | number | always |
| cell `q`, `p` | number or null | always |
| cell `q_holm_one_sided` | number or null: Holm's adjusted value over both directions of every condition, the one the verdict reads | always; from 0.7.0 |
| cell `holm_one_sided` | true or false: whether the condition counts for the verdict | always; from 0.7.0 |
| cell `holm_one_sided_direction` | one of `higher`, `lower`, or null: the direction the condition counts in; null when it does not count | always; from 0.7.0 |
| cell `holm_one_sided_note` | string or null: a caveat on the level the condition was counted at; today `approximate level`, under `logrank_bh` for a condition whose two runs differ much in size; null when there is none | always; from 0.7.4 |
| cell `ci_lo`, `ci_hi`, `ci_level` | number or null | always |
| cell `mde`, `mde_rise`, `mde_fall` | number or null: a fraction, not points | always |
| cell `mde_rise_note`, `mde_fall_note` | string or null: today one of `no room`, `none detectable`, `cannot be flagged`, `no matched pairs` | always |
| `interval_level` | number | always |
| `runs` | object: the two runs compared, by id | always; from 0.6.0 |
| `runs.a`, `.b` | string: the run id of the baseline and of the candidate, as `runs --json` lists it | always |
| `run_names` | object: the two runs compared, by name | always; from 0.6.0 |
| `run_names.a`, `.b` | string: the name of the baseline and of the candidate | always |
| `cost` | object: what each run was priced at; the verdict never reads it | always; from 0.6.0 |
| `cost.a`, `.b` | object or null: the run's `cost` as its `runs --json` entry gives it; null for a run that recorded no price | always |
| `cost.<run>.agent_usd_per_rollout`, `.agent_usd`, `.compute_usd`, `.total_usd` | number or null | always |
| `cost.<run>.agent_basis` | string or null | always |
| `cost.<run>.rollouts` | whole number | always |
| `conversations` | object or null: every conversation either run holds; null exactly when `seed_identity_match` is false, as when the two runs do not share their seeds | only with `--conversations`; from 0.6.0 |
| `conversations.n_pairs`, `.n_changed`, `.n_only_a`, `.n_only_b` | whole number | always |
| `conversations.pairs` | list: one item per conversation, in the order of `config_hash` and then `replicate_index` | always |

The note words are an open list: a reader treats a word it does not know as "no figure, for a
reason given in words". `holm_one_sided_note`'s words are an open list too: a reader treats a word
it does not know as a caveat given in words.

Each item of `conversations.pairs` is one conversation: its `config_hash` (a string),
`replicate_index` and `seed` (whole numbers, the seed as stored), and `a` and `b`, one for each
run. A side is an object with the stored `outcome` (a string, or null for a conversation that
errored) and `t` (a number, or null), or null when that run holds no such conversation.
`n_pairs` counts the items with both sides, `n_changed` those of them whose two outcomes differ,
and `n_only_a` and `n_only_b` the items with one side. `conversations` is printed and never saved:
`diff --save --conversations` saves the comparison without it. With `--methods all`, `runs`,
`run_names`, `cost` and `conversations` are at the top of the document, beside the methods.

### `poisson-prove.check/1`

Printed by `poisson-prove check --json`.

| Key | Type | Present |
|---|---|---|
| `schema` | the string `poisson-prove.check/1` | always, first |
| `verdict` | one of `passed`, `failed` | always |
| `sentence` | string | always |
| `passed` | true or false | always |
| `fail_on` | one of `worse`, `any`, `higher`, `lower` | always |
| `failed_for` | list of strings: why the gate failed, `change` for a condition that counted as a change `fail_on` names and `no_outcome` for a condition whose episodes all errored in one of the runs or in both, that only the first run has, or that only the second run has while the first is partial, `no_pairs` for a condition in which the paired test found no replicate with an outcome in both runs, and, from 0.7.7, `no_answers` for a condition with no answers in a run or, from 0.8.0, in its matched pairs; empty when it passed. The list may gain a word within `/1` | always; from 0.7.5 |
| every `poisson-prove.diff/1` key above but `left_out` and `conversations` | as in `poisson-prove.diff/1` | as in `poisson-prove.diff/1` |

### `poisson-prove.sweep/1`

Printed by `poisson-prove sweep --json`, with and without `--dry-run`. One schema, told apart by
`verdict`: `plan` for a plan, `done` for a sweep that ran to its end, `stopped` for one that
stopped after work started and for a `sweep --try` whose question was answered no (exit 0, before
anything ran), `ok` for `sweep --try`, `refused` for a sweep the power gate refuses
(from 0.6.0; stdout was empty before, and the exit code is 1 as it always was) and, from 0.7.2,
for any `sweep --dry-run` that is refused, `failed` for a `sweep --try` whose call was made and
did not end in an Episode the sweep could store (from 0.6.0; stdout was empty before, and the
exit code is 1 as it always was) and, from 0.7.2, for a sweep that failed on an error after work
started (exit 3).

| Key | Type | Present |
|---|---|---|
| `schema` | the string `poisson-prove.sweep/1` | always, first |
| `verdict` | one of `plan`, `done`, `stopped`, `ok`, `refused`, `failed` | always |
| `sentence` | string | always |
| `next` | list of strings | always, last |
| `run_id`, `run_name` | string | when `verdict` is `plan` or `done`, and in a sweep stopped or failed after its run was written |
| `plan` | object | when `verdict` is `plan` or `done`, and in a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made, but for the documents named under the table |
| `plan.rollouts`, `.cells`, `.replicates` | whole number | always |
| `plan.backend` | one of `local`, `modal`, `cloud` | always |
| `plan.target` | string: the target as `module:function` | always |
| `plan.cost` | string: words, never to be parsed | always |
| `plan.lines` | list of strings: words, never to be parsed | always |
| `plan.cloud.bundle_other_files` | list of strings: every file of the spec's `[cloud] packages` that is sent to the nodes and is not Python, each as its package's name and its path in it | only when `plan.backend` is `cloud`; from 0.8.0 |
| `cost` | object | when `verdict` is `plan` or `done`, and in a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made, but for the documents named under the table; from 0.5.0 |
| `cost.compute_usd`, `.agent_usd_per_rollout`, `.agent_usd`, `.total_usd`, `.cap_usd` | number or null | always |
| `cost.agent_basis` | string or null | always |
| `design_mde` | object: the gate's reading of the design, as defined below | when `verdict` is `plan` or `done`, and in a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made, but for the documents named under the table |
| `design_mde.mde` | number or null: a fraction; null when no lone condition can be flagged, and before 0.7.5 also when no change the worst base rate left room for reached the power there | always |
| `design_mde.base_rate`, `.level`, `.q`, `.power` | number | always |
| `design_mde.direction` | one of `rise`, `fall` | always |
| `design_mde.test` | one of `fisher`, `mcnemar` | always |
| `design_mde.family`, `.conditions`, `.events` | whole number | always |
| `design_mde.flaggable` | true or false | always |
| `design_paired` | object: the keys of `design_mde`, for the paired reading | only in a sweep that is neither paired nor a resume, and then when `verdict` is `plan` or `done`, in a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made, but for the documents named under the table; from 0.5.0 |
| `ladder` | object: what the size of change accepted, one and a half times it and half of it would each take to catch | only under `--ladder`, and then when `verdict` is `plan`, and in a sweep refused as `underpowered` or because its estimate is over its cap; never where a cap on Modal has no estimate to hold; from 0.7.6 |
| `ladder.accepted` | number: the size of change accepted, to its last digit | always |
| `ladder.accepted_source` | one of `typed`, `default` | always |
| `ladder.power` | number: how often, at least, a change of a row's size would be flagged | always |
| `ladder.paired_with_replicates` | whole number or null: the replicates the earlier run recorded; null without `--pair-with`, and for a run that recorded none | always |
| `ladder.rows` | list: one item per size, the largest first | always |
| `status` | one of `partial`, `complete` | when `verdict` is `done`, and in a sweep stopped or failed after its run was written |
| `rows`, `with_outcome`, `no_outcome`, `timed_out` | whole number | when `verdict` is `done`, and in a sweep stopped or failed after its run was written |
| `wall_time_s` | number | when `verdict` is `done`, and in a sweep stopped or failed after its run was written |
| `stopped_by` | one of `max_rollouts`, `first_batch_errored`, `stop_cost`, `error`, `interrupt`, or null; the list may gain a word within `/1` | when `verdict` is `done`, and in a sweep stopped or failed after work started; `stop_cost`, `error` and `interrupt` from 0.7.2 |
| `signal` | one of `SIGINT`, `SIGTERM`, `SIGHUP`: the first stop signal that came | only when `stopped_by` is `interrupt` and a signal caused it; from 0.7.2 |
| `try` | object | when `verdict` is `ok` |
| `try.condition` | object | always |
| `try.seed` | whole number | always |
| `try.outcome` | string | always |
| `try.t`, `.horizon`, `.seconds` | number | always |
| `try.meta` | object | always |
| `try.printed` | whole number | always |
| `try.model_calls` | whole number or null | always |
| `try.tokens` | object or null | always |
| `try.in_spec` | true or false: whether the condition called is one of the spec's conditions | always; from 0.6.0 |
| `call` | object: how a trial's call that was made ended, when it did not end in an Episode the sweep could store | when `verdict` is `failed` with `--try`; from 0.6.0 |
| `call.condition` | object: the condition the call was made with | always |
| `call.seed` | whole number: the seed the call was made with | always |
| `call.in_spec` | true or false | always |
| `call.ended` | one of `raised`, `timeout`, `exited`, `not_an_episode`, `unstorable`, `undeclared_outcome`; the list may gain a word within `/1` | always |
| `call.during` | one of `import`, `call`, or null: for `raised` and `timeout`, whether the call's own process was importing the target or running the rollout; null for the others | always |
| `call.outcome` | string or null: for `undeclared_outcome`, the outcome the rollout returned | always |
| `call.seconds` | number | always |
| `call.printed` | whole number | always |
| `run_salt` | string: the salt the run's seeds are derived from | when `verdict` is `plan` or `done`, and in a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made, but for the documents named under the table; from 0.6.0 |
| `target_file` | string or null: the full path, links resolved, of the file the target's module is loaded from on this machine; null when it has no source file. Printed, never stored | when `verdict` is `plan` or `done`, and in a sweep refused after its plan was built (always when `reason` is `underpowered`), and in a sweep stopped or failed after its plan was made, but for the documents named under the table; from 0.6.0 |
| `reason` | one of `underpowered`, `store`, `spec`, `option`, `run`, `target`, `setup`, `cost`: which refusal this is; the list may gain a word within `/1` | when `verdict` is `refused`; `underpowered` from 0.6.0, the others from 0.7.2 |
| `reading` | one of `fisher`, `mcnemar`: the reading that failed, the paired one when both do | only when `reason` is `underpowered`; from 0.6.0 |
| `mde` | number or null: the change the failed reading would flag at its worst base rate; null when no lone condition can be flagged, and before 0.7.5 also when no change that base rate left room for reached the power there | only when `reason` is `underpowered`; from 0.6.0 |
| `accepted` | number: the change the sweep accepts (`--max-mde`, 0.2 when not given) | only when `reason` is `underpowered`; from 0.6.0 |
| `replicates` | whole number: the replicates the refused sweep asked for | only when `reason` is `underpowered`; from 0.6.0 |
| `replicates_needed` | whole number or null: the fewest replicates at which the design passes; when `earlier_run` is given, the size of a new baseline | only when `reason` is `underpowered`; from 0.6.0 |
| `offered` | number or null: the smallest `--max-mde` that admits the design as it stands, rounded up to three places, the number the `next:` command carries; null when no lone condition can be flagged | only when `reason` is `underpowered`; from 0.6.0 |
| `most_conditions` | whole number or null: when no lone condition can be flagged, how many conditions could each be flagged alone at these replicates | only when `reason` is `underpowered`; from 0.6.0 |
| `earlier_run`, `earlier_run_name` | string or null: under `--pair-with`, when the earlier run is the short side, its id and its name | only when `reason` is `underpowered`; from 0.6.0 |
| `earlier_replicates` | whole number or null: the replicates that run recorded | only when `reason` is `underpowered`; from 0.6.0 |
| `outcomes` | object: how the kept conversations ended, as in `poisson-prove.runs/1` | when `verdict` is `done`, and in a sweep stopped or failed after its run was written; from 0.6.0 |
| `outcomes.by_name` | object: each outcome's name to its count, declared ones first | always |
| `outcomes.successes`, `.failures` | whole number or null: null when the run declares none of that kind | always |
| `cluster` | object: the nodes a cloud sweep started and how long they were up | only for a sweep on a cloud account whose nodes started and were confirmed stopped; from 0.3.0, and from 0.7.5 also when it ended at `stop_cost`, on an error or on an interrupt |
| `cluster.provider`, `.region`, `.machine_type` | string | always |
| `cluster.nodes` | whole number: the nodes that started; before 0.7.5, the nodes asked for | always |
| `cluster.started`, `.stopped` | string: UTC, ending `Z` | always |
| `cluster.up_seconds` | number: the seconds between the two | always |
| `baseline` | object: as `runs --json --baseline` gives it for the run | only for a complete run that declares a failure or a success and holds an outcome, when `verdict` is `done`; from 0.6.0 |

`reason` says what a refusal is about, which is where its fix is; the exact cause is in
`sentence`. `underpowered`: the design, which the power gate refuses. `store`: the store cannot
be opened or read, or no run could be written into it: its path is a file or is under one, or
the folder (or, for a store not made yet, the nearest folder above it) is one you may not create
files in. `spec`: the sweep file. `option`: an option on the command line, `--max-cost`
on this machine with no `[cost]` in the sweep file included. `run`: the run named by `--resume` or
`--pair-with`. `target`: the rollout cannot be resolved, imported or called. `setup`: this machine
or the account, such as an extra that is not installed or a missing sign-in. `cost`: the estimate
is over the cap, a cap was given and no estimate is possible, or the record of what a cloud account
has spent cannot be read. A reader that meets a word it does not know treats the document as a
refusal and shows its `sentence`. A refused document names no run: it carries none of `run_id`,
`run_name`, `stopped_by`, `status` or `rows`.

Four kinds of document follow a plan without its keys (`plan`, `cost`, `run_salt`, `target_file`,
`design_mde` and `design_paired`): a dry run on a cloud account refused for `cost`; a `sweep --try`
whose question was answered no; a `sweep --try` whose call was made, its `ok` and its `failed` with
`call`; and a sweep interrupted before anything was written. A `sweep --try` of a named case
(`--config` or `--seed`) is one call, and the power gate does not read its design, but its plan
still carries one: when it fails on an unexpected error (exit 3) its document has all six, with
`design_mde` and `design_paired` the reading of the spec's own design.

Each item of `ladder.rows` is one size of change and what it takes to catch it: `accepted`, the
size (a number); `replicates`, the fewest of each condition that catch it, and `rollouts`, what one
sweep of them runs (whole numbers); `sweeps`, how many sweeps the comparison takes, 1 or 2, and
`rollouts_all_sweeps`, the rollouts of them all; `cost`, the price of one sweep, an object with the
keys of the plan's `cost` but `cap_usd`; `all_sweeps_usd`, the price of them all, null where
`cost.total_usd` is; `over_cap` and `all_sweeps_over_cap`, whether one sweep and all of them are
over the cap, null with no cap; `mde`, an object with the limit each reading gives at these
replicates, `fisher` (null in a row of one sweep, which is read with the paired test alone) and
`mcnemar`; `note`, a string or null; and `command`, the sweep to run, null where the cap would
refuse it. The row for half the size accepted has no count when it takes more than 1,000
replicates: `note` then says so, and every key but `accepted` and `note` is null.

An option out of range is refused in one of two ways. `--replicates` below 1, and on this machine a
`--max-cost` below 0 or not finite, are a wrong command line: exit 2, with stdout empty.
`--max-mde`, `--batch-size`, `--max-rollouts` and `--episode-timeout` out of range, and the options
of Modal and of a cloud account, `--max-cost` there included, are a refusal: exit 1, `reason`
`option` in a dry run's document. An `--episode-timeout` that is not finite is refused so from
0.7.6, as is a value of the wrong type in `[modal.image]` or in `[cloud] packages`, whose `reason`
is `spec`. `sweep --try` does not check `--batch-size`, `--max-rollouts` or `--episode-timeout`.

### `poisson-prove.runs/1`

Printed by `poisson-prove runs --json`.

| Key | Type | Present |
|---|---|---|
| `schema` | the string `poisson-prove.runs/1` | always, first |
| `verdict` | one of `ok` | always |
| `sentence`, `store` | string | always |
| `next` | list of strings | always, last |
| `runs` | list: newest first | always |
| entry `run_id`, `run_name` | string | always |
| entry `number` | whole number, or null for a partial run | always |
| entry `status` | one of `partial`, `complete` | always |
| entry `stopped_by` | string | only for a run whose manifest records why it stopped |
| entry `backend` | one of `local`, `modal`, `cloud`; for a run imported from another tool, `import:` and the tool's name | always |
| entry `target_id`, `t_unit` | string | always |
| entry `note` | string | only for a run with a note |
| entry `rows`, `no_outcome` | whole number | always |
| entry `created_at` | string: UTC, ending `Z` | always |
| entry `poisson_prove_version` | string | always |
| entry `run_salt` | string: two sweeps with one salt give the same seed to the same condition and replicate; an imported run holds no seeds, whatever its salt | always; from 0.6.0 |
| entry `target` | string or null: the rollout as `module:function`; null for a run that recorded none | always; from 0.6.0 |
| entry `tally` | object: the six counts of the run's rows | always; from 0.6.0 |
| entry `tally.rows`, `.with_outcome`, `.no_outcome`, `.timed_out`, `.infra`, `.other` | whole number | always |
| entry `outcomes` | object: how the stored conversations ended | always; from 0.6.0 |
| entry `outcomes.by_name` | object: each outcome's name to its count, declared ones first | always |
| entry `outcomes.successes`, `.failures` | whole number or null: null when the run declares none of that kind | always |
| entry `cost` | object: a declared rate times a count, and an estimate of compute; not a bill | only for a run that recorded what it was priced at (a run opened by 0.6.0 or later); from 0.6.0 |
| entry `cost.agent_usd_per_rollout`, `.agent_usd`, `.compute_usd`, `.total_usd` | number or null | always |
| entry `cost.agent_basis` | string or null | always |
| entry `cost.rollouts` | whole number: the conversations the run holds now | always |
| entry `baseline` | object: per condition, the smallest change a paired comparison of this size would catch | only with `--baseline`, for a complete run that declares a failure or a success and holds an outcome; from 0.6.0 |
| entry `baseline.events` | list of strings | always |
| entry `baseline.left_out` | list of strings | only when an outcome is left out |
| entry `baseline.horizon`, `.q`, `.power`, `.level` | number | always |
| entry `baseline.test` | one of `mcnemar` | always |
| entry `baseline.family` | whole number | always |
| entry `baseline.by_event` | object: one key per name in `events` | always |
| entry `baseline.by_event.<event>.kind` | one of `failure`, `success` | always |
| entry `baseline.by_event.<event>.cells` | list: one item per condition, in the order of `config_hash` | always |

`baseline` is given only when `runs --json --baseline` asks for it, as it is computed from every listed run's rows. Each item of its cells gives a condition's `config_hash`, `config`, `n` (the conversations with an outcome), `n_events` and `rate`, and `mde_rise` and `mde_fall` with their notes: the smallest change a paired comparison of this size would catch in this scenario; a smaller real change could go unflagged. A null figure's note says why: `no room`, `none detectable` or `cannot be flagged`. It says nothing of how far a scenario's rate varies from one run to the next.

### `poisson-prove.viewpair/7`

Printed by `poisson-prove serve RUN RUN --json`. Within `/7` the keys named below keep: none is
renamed or removed, and none changes its meaning or its type. Every other key of this document
may change in any release, and so may the dashboard page's own structure. A key that is null or
an empty list in one comparison is still there. Listed from 0.7.2.

`[]` is each item of a list and `<side>` is `a` and `b`. A name written `.name` stands beside the
key before it.

| Key | Type |
|---|---|
| `schema` | the string `poisson-prove.viewpair/7` |
| `headline` | string |
| `heatmap_svg` | string |
| `fence` | string |
| `summary` | object |
| `summary.partial` | object or null: null when both runs are complete |
| `summary.partial.line` | string |
| `summary.complement` | object or null: null when the compared events are not each other's complement |
| `summary.complement.line` | string or null: null when the comparison has no sentence of its own for the complement |
| `summary.pairing` | object |
| `summary.pairing.line` | string or null: null when there is nothing to say of how the runs were paired |
| `summary.pointer` | string |
| `summary.events` | list |
| `summary.events[].event` | string |
| `summary.events[].line` | string |
| `summary.events[].worse` | list |
| `summary.events[].worse[].line` | string |
| `summary.events[].worse[].where` | string |
| `summary.events[].worse[].config_hash` | string |
| `summary.events[].worse[].confidence` | string or null: the label of how sure, null below the level the labels start at |
| `summary.events[].better` | list, its items as those of `.worse`: the conditions that changed the other way; from 0.8.0 |
| `summary.events[].limit` | object |
| `summary.events[].limit.label` | string or null |
| `summary.events[].limit.line` | string |
| `summary.events[].limit.mde` | string or null: null when every compared condition moved, and when the unchanged condition has no finite figure |
| `summary.events[].limit.where` | string or null: null when every compared condition moved |
| `panels` | list |
| `panels[].event` | string |
| `panels[].caption` | string |
| `panels[].honesty` | string |
| `panels[].worst_header` | list of strings |
| `panels[].worst_rows` | list of lists of strings |
| `panels[].n_present` | whole number |
| `panels[].n_worse` | whole number or null: null for an event with no declared kind |
| `panels[].n_safer` | whole number or null: null for an event with no declared kind |
| `panels[].n_higher` | whole number |
| `panels[].n_lower` | whole number |
| `panels[].cells` | list |
| `panels[].cells[].coords` | string |
| `panels[].cells[].verdict` | one of `worse`, `safer`, `higher`, `lower`, `unchanged` |
| `panels[].cells[].config_hash` | string |
| `panels[].cells[].n_a`, `.n_b` | whole number |
| `panels[].cells[].events_a`, `.events_b` | whole number |
| `panels[].cells[].rate_a`, `.rate_b` | number |
| `panels[].cells[].delta` | number |
| `panels[].cells[].text` | object |
| `panels[].cells[].text.rate_a`, `.text.rate_b`, `.text.delta` | string |
| `diff` | object |
| `diff.n_tests` | whole number |
| `diff.method` | string |
| `diff.q` | number |
| `diff.seed_identity_match` | true or false |
| `pair` | object |
| `pair.<side>` | object |
| `pair.<side>.backend` | string |
| `pair.<side>.environment` | object |
| `pair.<side>.run_id` | string |
| `pair.<side>.tally` | object |
| `pair.<side>.tally.rows`, `.no_outcome` | whole number |
| `pair.<side>.environment.sweep` | object |
| `pair.<side>.environment.sweep.configs` | list of objects |
| `pair.<side>.environment.sweep.replicates` | whole number |
| `tree` | object |
| `tree.bound` | object |
| `tree.bound.bound`, `.q`, `.delta_star` | number |
| `tree.bound.depth`, `.depth_configured` | whole number |
| `tree.bound.text` | object |
| `tree.bound.text.bound`, `.text.q`, `.text.delta_star` | string |
| `tree.root` | object |
| `tree.root.headline` | string |
| `intervals` | object |
| `intervals.lines` | list of strings |
| `view` | object |
| `view.sign_convention` | string |
| `view.x_axis` | string |
| `view.y_axis` | string or null: null when the comparison has one free axis |

What is promised of a key that holds a sentence (`headline`, `fence`, every `line`, `caption`,
`honesty`, `summary.pointer`, `tree.root.headline`, and the items of `intervals.lines`,
`worst_header` and `worst_rows`) is that the key is there with its type, and what it is about.
Its wording is not, as for `sentence` everywhere on this page.

### Four names, and what they mean

`seed_identity_match` is true exactly when the two runs' manifests carry the same salt, neither run was imported from another tool (its `backend` starts with `import:`), at least one row of one run matched a row of the other at the same condition and replicate, inside the conditions both runs have, and every matched pair stores the same seed. It is false otherwise, never an error. Before 0.7.5 it was true for two imported runs, whose rows hold no seeds. It does not say that every conversation of one run has a twin in the other: conditions only one run has are counted in `dropped_a` and `dropped_b`, conditions that could not be compared in `n_not_comparable` and `coverage`, and a replicate one side lacks is simply not matched. A tool that needs "every conversation has its twin" reads those beside it.

`unpaired_analysis` is true exactly when `seed_identity_match` is true and the test that ran treated the two runs as separate samples.

Under the paired test a pair counts only when both of its episodes have an outcome. When one side has none, the pair is in neither the shares (`share_a`, `share_b` and their difference, `delta`) nor the tests, and `diff` prints how many episodes of each run ended with none. `rate_a` and `rate_b` are each run's own, over every episode of it that has an outcome.

`q` is the level the comparison was read at: the false discovery rate of the flags and the family-wise level of the verdict.

`design_mde` is the gate's reading of the design: the smallest change one condition alone would be flagged for, at its worst base rate, with the test, level, family and power it was computed at. Its `mde` is a fraction, not points. It is null when no lone condition can be flagged, with `flaggable` false; before 0.7.5 it was also null when a lone condition could be flagged (`flaggable` true) but no change the worst base rate left room for reached the power there. A sweep of one condition at one replicate is refused by the gate and prints no plan; given `--max-mde 1` it is planned, and its plan carries `design_mde` with `mde` null and `flaggable` false.

From 0.7.5 its `base_rate` is the base rate with the largest limit, so its `mde` is the smallest change that would be flagged from every base rate that leaves room for it, and does not depend on `--max-mde`. Before, `base_rate` was the one from which the accepted change was caught least often, among those with room for it, and the lowest of several that tied. The limit there could be too small: a design large enough to catch the accepted change from every base rate, and any design given `--max-mde 1`, recorded the limit at 0. A run keeps the `design_mde` it recorded: `report`, `serve` and the terminal app show an older run's as it was recorded. A dry run of the same spec, with the same `--replicates`, prints today's.

## The words

Each document's verdict words are a closed list. A word added to any list is a `/2` of that
document. A tool may refuse a word it does not know; it reads the exit code first. The lists are as
first published in 0.6.0: `refused` and `failed` joined `poisson-prove.sweep/1` in that release,
before the lists were closed, and are not a `/2`.

| Document | The closed list |
|---|---|
| `poisson-prove.diff/1` | `safer`, `worse`, `trade`, `no significant change`, `too small to tell`, `higher`, `lower`, `mixed` |
| `poisson-prove.check/1` | `passed`, `failed` |
| `poisson-prove.sweep/1` | `plan`, `done`, `stopped`, `ok`, `refused`, `failed` |
| `poisson-prove.runs/1` | `ok` |
| a cell of `poisson-prove.diff/1` or `poisson-prove.check/1` | `worse`, `safer`, `higher`, `lower`, `unchanged` |
| any of the four commands, interrupted under `--json` and exiting 130 | `stopped` |

## The exit codes

These four commands end in no other code, but for the one case of Python's own 120 described
below, and each code keeps its meaning within `/1`. With
`--json` or without, the code is the same, and it is the same whether or not anything reads the
output: when the program reading stdout or stderr has gone (`poisson-prove check ... | head -1`),
what would have been printed there is dropped, the command goes on to the end it would have had,
and it exits with that ending's code, nothing said about the closed pipe. A failed check still
exits 4 and a sweep whose reader has gone still runs every rollout. (0.7.3 and before exited 0
into a closed pipe, whatever the result, unless the command was interrupted; and a sweep whose
stderr reader had gone ended at its first line there, often before any rollout ran.)

That promise is about what Prove itself prints: it is dropped, and it never changes the ending
or its code. What the target prints is the target's own: a `print` to a stream whose reader
has gone (stdout, or stderr with `--json`) may be dropped or may raise `BrokenPipeError` in the
target, as in any program. Once Prove has found the reader gone it points standard output and
standard error at the null device wherever they were on that pipe, and from then on the
target's prints are dropped too; before that, one that raises is an error of the target's, with
the ending such an error has (in a rollout an errored episode, at import a target whose import
failed). For everything Prove writes, the command ends in a code of the table below. One case
is outside the table: what the target writes to a stream whose reader has gone while Python
shuts down (its exit hooks, logging handlers, multiprocessing finalizers) can end the process
with Python's own code for a last flush that failed, 120, as in any Python program. Where the
system has no `poll` (Windows), Prove does not ask whether a reader has
gone and learns it only when a write of its own fails, and standard output is not moved with
standard error; closed pipes are tested on Linux and macOS only.

| Command | `0` | `1` | `2` | `3` | `4` | `130` |
|---|---|---|---|---|---|---|
| `sweep` | the run is complete; with `--dry-run`, the plan was printed; with `--try`, the one call returned an Episode the sweep could store, or the answer at its question was no | refused before anything ran, with nothing written; with `--try`, also a call that was made and did not end in such an Episode, which under `--json` prints the `failed` document | the command line is wrong | stopped or failed after work started | never | interrupted: Ctrl-C, or on macOS and Linux a `kill` (SIGTERM) or a closed terminal (SIGHUP) |
| `diff` | the comparison was printed, whatever it says | refused, with nothing compared | the command line is wrong | an unexpected failure | never | interrupted |
| `check` | the gate passed | refused, with nothing compared | the command line is wrong | an unexpected failure | the gate failed | interrupted |
| `runs` | the list was printed | refused: there is no store, its path is a file or cannot be opened, or the store was written by a Prove this version is unable to open | the command line is wrong | an unexpected failure | never | interrupted |

Under `--json`, three endings of exit 1 print one document on stdout. Two are from 0.6.0: a sweep
the power gate refuses prints `refused` (`sweep --json`, `sweep --dry-run --json`, and `sweep --try
--json` without `--config` or `--seed`: a named case is one call, and the gate does not read it),
and a `sweep --try` whose call was made and did not end in an Episode the sweep could store
prints `failed`. The third is from 0.7.2: a `sweep --dry-run` that is refused, for any reason,
prints `refused` with its `reason`. Every other exit 1 of `sweep` outside a dry run, and of
`diff`, `check` or `runs`, and every exit 2 leave stdout empty under `--json`; the reason is on
stderr.

Two endings of exit 1 can follow a call of the rollout. One is that `failed` ending: the one call of
`sweep --try` was made, and a target that charges per call has charged for it. The other is a
confirmed sweep on a cloud account that is refused at its rehearsal: once the sweep is confirmed
(`--yes`, or yes at its question), and before a node starts, the first rollout is called on this
machine as a worker would call it, and a second time as this machine would when the first call gave
an error or passed its episode timeout. With `rehearsal = "compare"` both calls are always made and
their results compared, and with `"off"` neither is. The sweep is refused with exit 1 and nothing on
stdout in three cases, told apart by how the `error:` line on stderr starts. `job 0 differs`: the
two results differ, an Episode in one view and an error in the other among them. Under the default
two errors differ when their classes do; under `"compare"`, when their last lines do.
`job 0 does not run in`: in one of the views the call could not be made or ended the code that makes
it instead of giving a result, as a `sys.exit` in the first rollout does without an episode timeout.
`the rehearsal of job 0`: the process that ran the call in one of the views ended without a reply
(the line goes on `failed to run`), or the call ran past 600 seconds (the line goes on
`took over 600 s`). In each case the rollout may have been called once or twice. A resumed sweep
whose run holds no outcome a cloud worker made, or has a part made on Modal, is rehearsed and
refused the same way, before anything of the resume is written; any other resumed sweep is not
rehearsed. Planning a cloud sweep calls nothing: its dry run, any refusal before the confirmation
and a no at the question leave the rollout uncalled. `failed` is also printed when the call's own
process could not import the target (the import raised, ran out of time or ended the process),
before the rollout was called. The target is imported once before that, to check it, and one whose
import fails there is refused, with stdout empty. So a script must not retry `sweep --try` on exit 1
blindly. Under `--json` it can tell the cases apart first: `failed` with `call.during` `call` means
the rollout was called, and with `call.during` `import` that it was not; `failed` with `call.ended`
`exited` (its `during` null) does not say which. `refused`, or nothing on stdout, means the rollout
was not called, but for those refusals of a confirmed cloud sweep, whose `error:` line on stderr
starts `job 0 differs`, `the rehearsal of job 0` or `job 0 does not run in`. `failed` with exit 3 is
a sweep that failed after work started: it has `stopped_by` `error` and no `call`.

Not calling the rollout is not the same as spending nothing. A sweep on this machine or on a
cloud account, without `--dry-run` or `--try` (which import the target with the network
blocked), imports the target's module in Prove's own process, with this machine's environment
and network, before the power gate, `--max-cost` and its question, so code the module runs
when it is imported has run, and may have paid for a call, before any of them refuses. On a
cloud account that import also comes before the import in a worker's view, which blocks the
network.

A sweep's exit 3 and its exit 130 after work started print one document under `--json`. Its
verdict is `stopped` for a stop and `failed` for an error, and `stopped_by` says which case it
is. The words below may gain one within `/1`; a reader that meets a word it does not know reads
the exit code.

| `stopped_by` | Verdict | Exit | What happened | `status` |
|---|---|---|---|---|
| null | `done` | 0 | nothing stopped it | `complete` |
| null | `stopped` | 3 | every rollout errored: the sweep ran everything and kept no outcome; `with_outcome` is 0 | `complete` |
| `max_rollouts` | `stopped` | 3 | `--max-rollouts` was reached; on every backend the sweep ran that many rollouts and no more | `partial` |
| `first_batch_errored` | `stopped` | 3 | on Modal or a cloud account, the first batch had no outcome in any rollout | `partial` |
| `stop_cost` | `stopped` | 3 | on a cloud account, the spend reached the sweep file's `stop_cost`, while the nodes started (no rollout has run) or while the job ran; the cluster was stopped | `partial` |
| `error` | `failed` | 3 | the sweep failed after work started: an error Prove names on stderr, a target that ended the process, or an unexpected failure. `run_id` is there when the run was written. | `partial`, or absent with no run |
| `interrupt` | `stopped` | 130 | a person or a program stopped it: Ctrl-C, SIGTERM or SIGHUP, with `signal` naming which | `partial` |

For an error the one `error:` line is on stderr as before, and what the error says to run first is
in the document's `next`, ahead of the command that resumes the run. Once the run was written,
that line ends with the run's id, for an error Prove names and for an unexpected failure, a target
that ended the process among them, whose line also names the errors log, and without `--json`
stdout's last lines are `failed  N of M rollouts kept in run "..." (partial)` and the `next:`
command that resumes it, the document's `sentence` and `next`. Before the run is written an
unexpected failure's line names the errors log and no run, and without `--json` nothing on stdout
says `failed`, but for a cloud sweep whose nodes had started, which says they were stopped. (0.7.3
and before named no run for an unexpected failure, and said `failed` for it under `--json` only.)
An unexpected failure of `diff`, `check` or `runs` leaves stdout empty under `--json`; the reason
is on stderr.

On macOS and Linux a sweep that is sent SIGINT, SIGTERM or SIGHUP writes every conversation that
had finished, appends an `interrupted` line to the run's `events.jsonl`, and exits 130;
`sweep --resume` continues it. The conversation in flight is not kept, also when its rollout
caught the interrupt and returned. A sweep that had no conversation left to run when the signal
came ends as it would have: `done`, exit 0. A signal the sweep was started ignoring (SIGHUP under
`nohup`) is left ignored. A process that is sent SIGKILL writes nothing more: on this machine up
to 63 finished conversations are then lost. A signal that arrives in the instant before a rollout
enters a blocking call is acted on when that call returns, or at once if a second signal follows.
Under `--episode-timeout` on this machine each conversation runs in a session of its own, which
Prove ends with everything the conversation started; a terminal's Ctrl-C reaches Prove and not the
conversation.
On Windows only Ctrl-C is taken this way.

## The version line

`poisson-prove --version` prints one line on stdout and exits 0. Its first word is
`poisson-prove`. Its second is the installed version: the same string as the package's metadata
and as `poisson_prove.__version__`. What follows on the line, today `(Python X.Y.Z)`, may change.

## The same bytes

`poisson-prove diff --json` and `poisson-prove check --json` print the same bytes on stdout each
time they are run on the same store, with the same command line, by the same installed Prove with
the same installed dependencies, on the same machine, into a stdout of the same encoding. So does
`poisson-prove runs --json`.

Not promised: the same bytes across Prove versions, across numpy, scipy or pandas versions, or
across machines, where two documents are compared as values; nor for `poisson-prove sweep --json`,
whose plan carries a fresh run id. A stdout that is not UTF-8 gets the same document with `\u`
escapes. `--save` adds `saved` to the document, which is then the same from the second run on.

## The options a reader passes

These options keep their names and meanings within `/1`.

| Command | Options |
|---|---|
| `sweep`, `diff`, `check`, `runs` | `--json`, `--store`, `--plain` |
| `runs` | `--baseline` (with `--json`), from 0.6.0 |
| `sweep` | `SPEC.toml`, `--target`, `--replicates`, `--dry-run`, `--yes`, `--name`, `--note`, `--pair-with`, `--salt`, `--max-mde`, `--max-cost`, `--max-rollouts`, `--try` |
| `diff`, `check` | `RUN` (the two runs), `--event` (repeatable), `--method`, `--q` |
| `diff` | `--conversations` (with `--json`), from 0.6.0 |
| `sweep` | `--config` and `--seed` (with `--try`), from 0.6.0 |
| `check` | `--fail-on` |
| `sweep` | `--backend` and `--resume`, listed from 0.7.2 |
| `sweep` | `--ladder`, from 0.7.6 |
| `serve` | `RUN` (the two runs), `--json`, `--store`, `--event` (repeatable), `--x`, `--method`, listed from 0.7.2 |

`--backend` takes `local`, `modal` or `cloud`. No other value is promised.

`--resume [RUN]` continues a partial run where it stopped; alone, the latest partial run. A
resumed run keeps its name, its note and its salt, and runs no fewer replicates than the run has;
`--replicates` with a larger number grows the run. The larger number is recorded before anything
runs, so a resume after that one, however it ended, runs no fewer.

`--pair-with RUN` is the way to give a sweep an earlier run's seeds: the new run takes that run's
salt, so its conversations match the earlier run's condition by condition and replicate by
replicate. A run imported from another tool holds no seeds to give, and is refused.

## The Python names

These keep within the 0.x series the way a `/1` key does: their names, signatures, columns and
types only ever gain optional additions. [Python API](python.md#reading-a-run) gives each in full.

- `Store` (`poisson_prove.store.Store`): a store folder, read without changing it.
- `Store.read`: a run's rows as a pandas DataFrame, one row per conversation, with fourteen
  columns in this order: `run_id`, `config_hash`, `config`, `seed`, `replicate_index`,
  `outcome`, `t`, `horizon`, `confidence`, `meta`, `error`, `wall_time`, `backend_meta`,
  `case_id`.
- `Store.manifest`: the run's `RunManifest`, with its fields as `docs/python.md` lists them.
  `declared` is the run's declaration or `None`. A declaration has `outcomes`, `failures`,
  `successes`, `steps` and `gates`, each a tuple of strings: the outcomes the target can end in,
  which of them are failures and which successes, the steps it expects to take and the gates it
  expects to pass. These five names keep. Inside `environment`, `capture` is there for a run
  swept with `[capture]`: `capture["active"]` is true or false, whether traces were recorded, and
  `capture["reason"]` is a string or `None`, why not; its wording is not promised. A reader reads
  a run's manifest through `Store.manifest`. The file `<store>/<run>/manifest.json` is Prove's
  own; its keys as a file are not promised.
- `poisson_prove.trace.OUTCOME_BY`, and a span's `outcome` and `outcome_by`: who judged a span's
  outcome, beside the outcome it judged.
- `poisson_prove.plain.CONFIDENCE_THRESHOLDS`: the bounds and labels of "how sure".
- `poisson_prove.stats.DEFAULT_Q`: the level a comparison is read at when `--q` is not given.
- `poisson_prove.store.config_hash`: a condition's cell key, the value a stored row carries as
  `config_hash`, from 0.6.0. Numbers are hashed as floats, a boolean apart from a number, key order
  not counted.
- `poisson_prove.attribution`, from 0.7.0: `read_plan`, `gate`, `attribute`, `decide`,
  `stage_inputs` and `combine_readings`; the types `Counts`, `Candidate`, `Decision`, `GateAnswer`,
  `Attributed`, `Refused` and `Reading`; and the constants `PLAN_FORMAT`, `RESULT_FORMAT`,
  `REFUSALS`, `STATEMENTS` and `SENTENCES`. The two closed lists only gain entries, and a saved
  attribution's keys keep as [the artifact format](artifact-format.md) says a `/1` document does.
- `poisson_prove.stats.one_sided_p` and `poisson_prove.stats.holm_directional`, from 0.7.0: the
  paired test read one way at a time, and Holm's step-down over both directions of every row, whose
  `q` is 0.05 when none is given (from 0.7.6).

The values inside `CONFIDENCE_THRESHOLDS` and the value of `DEFAULT_Q` change only with a
`Changed` entry in the CHANGELOG.

### Promised names

From 0.7.1 these names keep under the same rule: within `/1` a name only gains, and none is
renamed or removed or changes its meaning. A name marked "warned" has a weaker promise: it stays
where it is, and a move or rename is warned of, with a deprecation warning, one release before it
lands. `sampler`, `executor` and `diff` are otherwise private modules.

| Name | Promise |
|---|---|
| `poisson_prove.stats.wilson` | kept |
| `poisson_prove.stats.WilsonInterval` | kept |
| `poisson_prove.stats.fisher_test` | kept |
| `poisson_prove.stats.interval_rd` | kept |
| `poisson_prove.stats.mde_two_proportion` | kept |
| `poisson_prove.stats.holm` | kept |
| `poisson_prove.stats.kaplan_meier` | kept |
| `poisson_prove.stats.KMCurve` | kept |
| `poisson_prove.stats.POWER` | kept |
| `poisson_prove.stats.WILSON_LEVEL` | kept |
| `poisson_prove.sampler.SweepSpec` | kept |
| `poisson_prove.store.EpisodeRecord` | kept |
| `poisson_prove.store.StoreError` | kept |
| `poisson_prove.store.RunManifest` | kept |
| `poisson_prove.store.RunTally` | kept |
| `poisson_prove.store.Store.create_run` | kept |
| `poisson_prove.store.Store.append` | kept |
| `poisson_prove.store.Store.mark_complete` | kept |
| `poisson_prove.store.Store.count` | kept |
| `poisson_prove.store.Store.runs` | kept |
| `poisson_prove.store.Store.tally` | kept |
| `poisson_prove.store.EpisodeRecord.from_episode` | kept |
| `poisson_prove.store.EpisodeRecord.errored` | kept |
| `poisson_prove.chaos.position` | kept |
| `poisson_prove.trace.from_otel` | kept |
| `poisson_prove.trace.KINDS` | kept |
| `poisson_prove.trace.Declaration` | kept |
| `poisson_prove.executor.plan` | warned: stays where it is; a move or rename is warned of one release before it lands |
| `poisson_prove.Episode` | kept |
| `poisson_prove.diff.UnpairedAnalysis` | kept as a warning category: a reader that calls `poisson_prove.diff.multi_diff` itself may filter on it (`warnings.simplefilter("error", UnpairedAnalysis)`). The command line and `poisson_prove.core` show it as a note whatever filter is set. The wording of its message is not promised |

### Calls

A bare name is given by place, a name with `=` by keyword.

| Call | Takes | Gives |
|---|---|---|
| `poisson_prove.stats.wilson(k, n, level=)` | whole numbers; `2.0` is one | a `WilsonInterval` with `lo`, `hi`, `level` and `method` |
| `poisson_prove.stats.fisher_test(events_a, n_a, events_b, n_b)` | whole numbers, the two sizes above 0; `2.0` is one | a pair whose second item is the two-sided p-value |
| `poisson_prove.stats.interval_rd(events_a, n_a, events_b, n_b, alpha=)` | whole numbers; `2.0` is one | a pair `(lo, hi)` on the share of b minus the share of a |
| `poisson_prove.stats.mde_two_proportion(p_a, n_a, n_b, alpha=, power=)` | a share, two whole sizes above 0, and an alpha and a power between 0 and 1 | a float: `NaN` at a share of 1; exactly `1.0 - p_a` when even the largest rise would not be caught |
| `poisson_prove.stats.holm(p, q)` | p-values from 0 to 1, a tuple of plain Python numbers among them | adjusted p-values, one per input, in the input's order |
| `poisson_prove.stats.kaplan_meier(t, observed)` | finite times and whether each ended in the event, one ending for each time, tuples of plain Python numbers and bools among them | a `KMCurve` |
| `poisson_prove.stats.KMCurve.at(t)` | one number, an infinite one included and `NaN` refused | a float |
| `poisson_prove.store.Store.create_run(manifest, produced_by=)` | a `RunManifest` and what made the run | the run opened, `partial` |
| `poisson_prove.chaos.position(name, attempt=)` | a step's name and its 1-based attempt | a block every call inside is keyed on |
| `poisson_prove.Episode(outcome, t, horizon, confidence=, meta=)` | an outcome's name, the time it ended at, the horizon, and optionally a confidence and a mapping | an `Episode`; raises `EpisodeValidationError` for one that cannot be |
| `poisson_prove.trace.Declaration(steps=, outcomes=, gates=, failures=, successes=)` | lists or tuples of names, at least one of them not empty | a `Declaration`, a run manifest's `declared`; raises `TraceValidationError` for one that cannot be |
| `poisson_prove.trace.from_otel(payload)` | an OpenTelemetry trace parsed from JSON: an OTLP/JSON mapping, or a list of span mappings. JSON text (`str` or `bytes`) is refused with `TypeError` | a `Trace` |

What a function of `poisson_prove.stats` refuses, it refuses with `ValueError`.

### Stored spans

`Store.read(run, meta=False, trace="envelope")` gives one further column, `trace`, last: each
row's envelope. The envelope is the full trace less its observation values: each span's `input`
and `output`, and the attributes routed out of it. Each stored span keeps these fields:

| Span field | Holds |
|---|---|
| `kind` | `str`: one of `KINDS` |
| `name` | `str`; for an imported span, its `gen_ai.tool.name`, else its `gen_ai.request.model`, else its own name |
| `parent_id` | `str` or `None` |
| `span_id` | `str` |
| `start_ns` | `int` |
| `end_ns` | `int` or `None` |
| `error` | `str` or `None`; for an imported span with an error status, the status message when it has one, ahead of `error.type`, else `error.type`, else `STATUS_CODE_ERROR`. When a message is given the `error.type` is not kept |
| `operation` | `str` or `None` |
| `step_name` | `str` or `None` |
| `attrs` | `dict` |
| `tokens` | `dict` or `None` |
| `attempt` | `int` or `None` |

What stays in `attrs`: every attribute but those below.

- The `field` rows apply to a span imported from OpenTelemetry (`from_otel`, and so every span
  `[capture]` stores): a key on a `field` row is read into that field and is not in `attrs`. A
  span made with `record()` keeps the `attrs` it was given as given, these keys among them; its
  fields come from `record()`'s own arguments.
- The `out` rows apply to every span: a key on an `out` row is in the full trace and not in the
  envelope, and so is a cut value's wrapper (a mapping whose one key is `poisson_prove.truncated`)
  and any other value over 8,192 bytes (`OBSERVATION_ROUTING_BYTES`), a string by its UTF-8 and
  anything else by its JSON. A key ending in `.` stands for every key under it and not for the bare
  key: a bare `gen_ai.prompt` stays unless its size routes it out.
- The two `stays` rows, the routing stamps, stay whatever their size.
- On every span, a key under the prefix the earlier private builds used is routed as the same key
  under `poisson_prove.`: `logprobs` is routed out, and the two routing stamps stay. A span made
  with `record()` keeps such a key under the name it was given.

So a short attribute such as `poisson.simulated_user`, `tool.name`, `graph.node.id` or
`agent.name` stays, unless the run's own `max_observation_bytes` cuts it.

On an imported span, also:

- An older spelling is read as the key it stands for, and is not in `attrs` under either name
  (the table below). A span that gives both spellings is read by the current one, and the older
  one is dropped.
- A key under the prefix the earlier private builds used is read as the same key under
  `poisson_prove.`, and then follows the table like any `poisson_prove.` key: `step_name`,
  `outcome`, `outcome_by`, `attempt` and `gate` are read into their fields, `logprobs` is routed
  out, and any other one stays in `attrs` under its `poisson_prove.` name unless its size routes
  it out. A span that gives both is read by the `poisson_prove.` one.
- `error.type` on a span without an error status sets no field: it is kept in `attrs` as
  `poisson_prove.error_type`. On a span with an error status it is read into `error` as that row
  says.
- `openinference.span.kind` of `GUARDRAIL`, in any case, sets `gate` to `emitted`.
- `mlflow.spanType`, the JSON text MLflow's own span form says a span's type in, is read into
  `kind` and `operation` after `openinference.span.kind` and `traceloop.span.kind`: `CHAT_MODEL`
  and `LLM` are `llm`, `TOOL` is `tool`, `RETRIEVER`, `EMBEDDING` and `RERANKER` are `retrieval`,
  `AGENT`, `CHAIN`, `WORKFLOW` and `TASK` are `agent`; any other type names no kind. The key stays
  in `attrs`.
- `mlflow.chat.tokenUsage`, the JSON text MLflow's own span form writes a model call's token
  counts in, is read into `tokens`: its `input_tokens` as `in` and its `output_tokens` as `out`,
  each only where the span gives no `gen_ai.usage.*` count for it. Text that is not a JSON object,
  or a count that is not a whole number of zero or more, gives no count. The key stays in `attrs`.
- The import adds two attributes of its own: `otel.trace_id`, the span's trace id when it has
  one, and `otel.status_code`, `OK`, `ERROR` or `UNSET`.
- With `[capture]`'s `content = false`, the default, the content keys are dropped before the
  import, so they are in neither the full trace nor the envelope: `gen_ai.input.messages`,
  `gen_ai.output.messages`, the bare keys `gen_ai.prompt`, `gen_ai.completion`,
  `traceloop.entity.input`, `traceloop.entity.output`, `llm.input_messages` and
  `llm.output_messages` with every key under each of them, and on a model call `input.value` and
  `output.value`, `mlflow.spanInputs` and `mlflow.spanOutputs` (`CONTENT_KEYS`;
  [What capture stores](what-capture-stores.md)).

| Older spelling | Read as |
|---|---|
| `code.filepath` | `code.file.path` |
| `code.function` | `code.function.name` |
| `code.lineno` | `code.line.number` |
| `gen_ai.usage.prompt_tokens` | `gen_ai.usage.input_tokens` |
| `gen_ai.usage.completion_tokens` | `gen_ai.usage.output_tokens` |
| `llm.usage.prompt_tokens` | `gen_ai.usage.input_tokens` |
| `llm.usage.completion_tokens` | `gen_ai.usage.output_tokens` |
| `llm.request.model` | `gen_ai.request.model` |
| `llm.request.type` | `gen_ai.operation.name` |
| `exception.type` | `error.type` |

An envelope stored by a build before 0.1.0, whose spans lack the later fields (`operation`,
`step_name`, `attempt` and others), comes back from `trace="envelope"` as it was stored; the full
read gives those fields as `None`. Every release from 0.1.0 on stores them.

The keys routed out are a closed list within `/1`: a key added to them is a `/2`. The keys read
into a field are an open list: a later release may read more of them, and a key lifted into a
field in a later release is also kept in `attrs`, so no reader loses an attribute it saw there.

| Key | Where it goes |
|---|---|
| `gen_ai.request.model` | field: `name`, when no tool name is given |
| `gen_ai.tool.name` | field: `name` |
| `gen_ai.usage.input_tokens` | field: `tokens` |
| `gen_ai.usage.output_tokens` | field: `tokens` |
| `gen_ai.operation.name` | field: `operation` and `kind` |
| `code.file.path` | field: `code` |
| `code.function.name` | field: `code` |
| `code.line.number` | field: `code` |
| `error.type` | field: `error` |
| `openinference.span.kind` | field: `kind` and `operation` |
| `traceloop.span.kind` | field: `kind` and `operation` |
| `graph.node.name` | field: `step_name` |
| `poisson_prove.step_name` | field: `step_name` |
| `poisson_prove.outcome` | field: `outcome` |
| `poisson_prove.outcome_by` | field: `outcome_by` |
| `poisson_prove.attempt` | field: `attempt` |
| `poisson_prove.gate` | field: `gate` |
| `gen_ai.input.messages` | out |
| `gen_ai.output.messages` | out |
| `gen_ai.tool.call.arguments` | out |
| `gen_ai.tool.call.result` | out |
| `traceloop.entity.input` | out |
| `traceloop.entity.output` | out |
| `input.value` | out |
| `output.value` | out |
| `poisson_prove.logprobs` | out |
| `gen_ai.prompt.` | out |
| `gen_ai.completion.` | out |
| `llm.input_messages.` | out |
| `llm.output_messages.` | out |
| `poisson_prove.run_id` | stays, whatever its size |
| `poisson_prove.episode` | stays, whatever its size |

`http.method` and `http.url` are not read as signs of an `http` step.

### Files and tables another tool reads

The page bundle a report links, `style.css` and `ui.js`, ships as package resources in
`poisson_prove/_ui_bundle`. A saved table (`poisson.table/1`) has its nine key columns first, in
the artifact format's order; extra columns may follow the nine key columns, and a reader ignores
a column it does not know.

`.poisson/ui/trace/` is kept across a dashboard rebuild and is not Prove's to write: it is the
folder Trace (`poisson-trace`) writes its pages in. `poisson-prove ui`, and the refresh every
command that writes a run or saves a comparison does, leave each file in it as it was, create
none in a store that has none, and lose nothing in it when a build fails or is stopped part-way.
No other file or folder under `.poisson/ui/` that Prove did not build is kept. [The dashboard's
place in the store](artifact-format.md#the-dashboards-place-in-the-store) has the rule in full.

## One conversation

A conversation a sweep stored can be called again by its condition and seed, alone, outside a
sweep. A rollout is a function `rollout(cfg, seed) -> Episode`, and these hold within `/1`:

- `poisson-prove sweep --try --config '{"task_id": "refund", "tool_fail_rate": 0.55}' --seed 2226271928`
  calls the rollout once with exactly that `cfg` and that `seed`, in a process of its own on this
  machine, with the spec's folder first on the import path, and stores nothing. `--config @PATH`
  reads the object from a file. It is not sized by the power check. `--json` prints its `try`
  object, whose keys are in the `poisson-prove.sweep/1` table above.
- Importing the rollout's module with the spec's folder first on Python's import path and calling
  `<function>(<config>, seed=<seed>)` passes the rollout what the sweep passed it, when its second
  parameter is named `seed`; the command above is that call made by Prove, whatever the names.
  `python -c` and an interactive Python started in the spec's
  folder have it first; a script run from elsewhere runs
  `sys.path.insert(0, "<the spec's folder>")` first.
- `inspect --json`'s `reproduce` gives the four values, `module`, `function`, `config` and
  `seed`, for the first listed episode, and each item of its `episodes` gives a listed episode's
  keys below. These keys keep within `/1`, though `inspect/1` is otherwise not one of the four
  documents. `inspect` prints the two Python lines, and the command as its `next:` line; from 0.8.0
  the document's `next` holds that command too.
- The same four values are in a `poisson-prove.runs/1` entry's `target` and a `Store.read` row's
  `config` and `seed`. From 0.7.2 the `config` is the condition as the sweep passed it, a whole
  number an `int`; 0.6.0 to 0.7.1 gave every number as a float.
- A condition's cell key is `poisson_prove.store.config_hash(config)`, the value a stored row
  carries as `config_hash`. A named case prints no `config_hash`; a caller that needs it for a
  case in no run calls the function.
- `reproduce.module` is a module's name, not a file: the two lines and the command run only where
  that module can be imported, and Prove records no path to it.
- On a spec with `[capture]`, a sweep and a named case call the rollout with Prove's recorder
  installed (an OpenTelemetry tracer provider, and the instrumentors the table names); a plain
  trial and the two lines call it with none. The two lines install nothing: they are a function
  call in the caller's own process. So the arguments are the same in all four, and a rollout whose
  result depends on a tracer being installed (one that reads its own spans to decide its outcome)
  ends the same way under the two lines only when the caller installs one first. Prove offers no
  public call for that.

| Key | Type | Present |
|---|---|---|
| `reproduce` | object: the first listed episode's call | always, unless no episode is listed |
| `reproduce.module`, `.function` | string | always |
| `reproduce.config` | object | always |
| `reproduce.seed` | whole number | always |

| Key | Type | Present |
|---|---|---|
| `episodes[].config_hash` | string: the condition's cell key | always |
| `episodes[].config` | object | always |
| `episodes[].seed`, `.replicate_index` | whole number | always |
| `episodes[].outcome` | string or null: null for an episode that ended in an error | always |
| `episodes[].t` | number or null | always |
| `episodes[].error` | string or null | always |
| `episodes[].meta` | object: what the rollout kept in `meta`, whole, its trace under `trace`; `{}` where it kept nothing. It can hold what your customers wrote | always; from 0.8.0 |

What is not promised, and why:

- A number in a row another tool appended comes back as a float. From 0.7.2 a condition a
  sweep passed is given back as it was passed, from `Store.read`, `reproduce` and the Python
  line: a `3` is `3` again and a `3.0` is `3.0`, in every run a sweep has stored since 0.1.0,
  read from the conditions the run's manifest holds (`environment["sweep"]["configs"]`). The
  `config` column itself holds every number as a float, the form the cell key is hashed from,
  and a row whose condition the manifest does not list is given back as the column holds it,
  `3` as `3.0`. A reader of the Parquet parts themselves sees the column.
- No trial and neither of the two lines applies the spec's `[chaos]`: a conversation a sweep
  stored under injected faults is not called again by its config and seed alone.
- The working directory is not part of the call. A sweep, a trial and the two lines each run in
  the directory they were started in, and Prove sets none, so a rollout that opens a file by a
  relative path behaves the same only when started in the same directory.
- What Prove promises is the arguments. Whether the conversation ends the same way is the
  rollout's doing: a rollout that calls a live model is not replayed by its seed alone.
- A seed above 2^53 is printed exactly; a reader whose JSON numbers are 64-bit floats (JavaScript,
  `jq`) reads it inexactly, so such a reader keeps it as text.
- The `next:` line is written for a POSIX shell, as every `next:` line Prove prints is.
- A config longer than a command line takes (about 128 KB for one argument on Linux) cannot be
  given on the command line; `--config @PATH` takes it from a file.

## What the promise does not cover

- The text a command prints without `--json`.
- The wording of `sentence`, `headline`, `trade_line`, `plan.cost` and `plan.lines`, and of every
  `note:` and `error:` line.
- The command text inside `next`.
- The keys of `serve --json` that the `poisson-prove.viewpair/7` table does not name, and the
  dashboard page's own structure.
- The keys of a run's `manifest.json` as a file: a manifest is read through `Store.manifest`.
- `inspect/1`, `report/1`, `where/1` and `init/1`, which keep the artifact format's rule (a key is
  added, never removed or renamed, within a version) and have no named table here, but for
  `inspect/1`'s `reproduce` and the keys of its `episodes` items, which [One
  conversation](#one-conversation) names.
- The order of keys inside an object.
- Any module [Python API](python.md#private-modules) lists as private.
