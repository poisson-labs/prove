# Change attribution

Several changes shipped together and the agent got worse. Which one did it? An attribution
answers for the replayed runs: it compares the agent with every change applied against the agent
with none, and then each change alone against the agent with none, on the same seeds.

This page says what an attribution computes, what its answer can and cannot be read as, and what
it assumes. It is a Python module, `poisson_prove.attribution`
([Python API](python.md#poisson_proveattribution)); this version has no command for it. The saved
result is described in [the artifact format](artifact-format.md#an-attribution-attributionjson-poisson-proveattribution1).

## The arms

A change set is the changes under question. Each change that is tested is a candidate. The plan,
written before the first run, names the candidates, the scenarios, the events and each event's
kind (`failure` or `success`), and gives every arm its pins.

- `all-before`: no candidate applied.
- `all-after`: every tested candidate applied.
- `only-<key>`: one candidate applied and every other as in `all-before`. With one tested
  candidate there is no such arm: `all-after` is that candidate's arm.

Every arm runs the same conditions on the same seeds, so a conversation in one arm has its
counterpart in every other, and each later arm is compared with `all-before` as matched pairs.

A run may hold conditions a comparison does not read: a scenario outside the plan, or one a
candidate does not reach. They are no row, what is wrong in them refuses nothing, and how long their
conversations could run moves nothing. Over the conditions it does read (the plan's for the gate,
those a candidate reaches for that candidate), a
comparison is refused when an arm has no conversation that ended, or neither has one that ended by
the comparison's horizon (`arm_empty`); when a condition ran more than one case, in one arm or over
the two (`mixed_cases`); when either arm was read in from another tool's results, which hold no
seeds, or matched conversations have different seeds, or none match at all (`not_paired`); and when
an arm lacks one of the conditions (`conditions_missing`). A candidate's refusal refuses the whole
attribution. The comparison's horizon is the shorter of the two runs', and a run's is the longest
any of its conversations carries in the conditions the comparison reads.

## What is computed

**A row** is one event in one condition, over the matched pairs of `all-before` and a later arm.
Of the pairs that differ, some had the event in the later arm only and some in `all-before` only.
The row's test is the paired test read one way at a time
(`poisson_prove.stats.one_sided_p`): a p for "the share rose" and a p for "the share fell".

**The gate** is `all-after` against `all-before`, one row for every condition of the plan and
every event. The rows that moved are the ones Holm's step-down counts over both directions of
every row (`poisson_prove.stats.holm_directional`) at the level `q`. The gate moved when at least
one row counts. A row that counts upward is `worse` for a failure and `safer` for a success, and
the reverse downward; the gate's word is `worse`, `safer`, or `trade` when rows count both ways.
A comparison counts its rows by the same rule: `diff` on `all-before` and `all-after` with the
paired test, the plan's events and kinds, and the level the gate was tested at counts the same
rows the same way, so when the gate moved it gives the gate's word, as long as three things hold.
The level is the plan's `q`, unless a sequence of attempts was declared, when the gate is tested
at `q` over the attempts planned. The two runs hold only the plan's scenarios: the gate reads
those alone, and `diff` reads every condition both runs hold. No condition has every episode
errored in either run: the gate keeps such a condition as a row with no pairs, which cannot count
and still counts in the family's size, where `diff` leaves it out as not comparable and so tests
the others at a less strict level.

**The candidates** are read only when the gate moved and two or more are tested. Each
candidate's own arm is compared with `all-before` over the conditions that candidate reaches.
All the candidates' rows together are one family, corrected the same way at `q`. A candidate is
**named** when one of its rows counts, and its word is read from its counting rows.

A candidate whose own arm was lost, stopped or spoiled has no word, and its rows stay in the
family with a p of 1, so no other row is tested more leniently because an arm went missing. A
candidate the plan could not test (one of its sides could not be built, or it runs outside the
replay) is in the result as not tested, with the state it was held at in every arm.

**When nothing counts** in a set of rows, the word is `no significant change` if every row could
have caught a change of the accepted size, and `too small to tell` if any could not.

**Explained.** The gate's word has one direction or, for `trade`, two. A direction is explained
when a named candidate's word is that direction or `trade`. For a direction that is not, the
result says that no single change explained it and blames nothing for it: the changes may act
only together, one may act alone by less than its row could catch, or the gate's own result may
be the error the level allows. The result lists each candidate's limit so the second can be
judged. No interaction is tested: an attribution measures each change alone and all of them
together, and never a combination in between.

## What the level bounds

The level `q` is a bound per change set checked, before any result is seen: of all the change
sets in which nothing changed, at most `q` have a change named. It is not a share of the changes
named. Once the gate has moved in a change set where nothing changed, a candidate is named more
often than `q`; the bound already counts that, because it is taken over every change set checked
and not over the ones whose gate moved.

Within a family, the chance that any row is counted in a direction it did not move in is at
most `q`.

The gate's rows and the candidates' rows are separate families, each corrected at `q`. Read
together as one table, the two can carry up to 2q.

From the second attempt on the same change set, the bound covers that attempt alone: `k`
attempts carry up to `k` times `q` between them, and the result says so. A sequence of attempts
declared in the plan before the first one is tested at `q` split over the sequence, and the
bound is then the sequence's.

## What it assumes

No code can check these; they are what the bound rests on.

1. Within each pair, if the candidate does nothing in that condition, the two runs of the pair
   have the same distribution either way round. Drift between the time `all-before` ran and the
   time a later arm ran, which the pins do not hold still, breaks this.
2. The pairs of a condition are independent across the replicates. State shared between
   replicates breaks this.
3. Every candidate tested as its own arm is pinnable on its own and valid on its own. Changes
   that only work together belong in one candidate before an attribution runs; an attribution
   cannot see that two changes are coupled.

Which scenarios run is part of the plan. Any dropping of scenarios, for cost or otherwise, is
fixed before a result is seen.

## The limits

Every row carries a limit each way: the smallest change its test would catch 4 times in 5 (at
the plan's power), if this condition alone changed, from where all-before was. It is an estimate:
it is computed at the share `all-before` showed in that row, which is itself one draw.

A candidate's row also carries its **naming limit**: the smallest change that both the row's
test and the gate's test would catch at that power, since a change is named only when both do.
The naming limit assumes that no other change in the change set offsets this one in `all-after`.
Where another candidate moves the same row the other way, `all-after` moves by less, the gate
seldom moves, and the candidate is named far less often than the power says, even well above its
limit.

The naming limit is never below the row's own limit, and where the row's own test has no limit one
way the naming limit has none that way either, for the row's own reason. The "nothing counts" word
of a candidate is read from its naming limits, and the gate's from its rows' own limits.

The naming limit is computed on the replicates that ended in all three arms. When the ones that had
the event in `all-before` are missing from `all-after`, those that are left have no room for a fall,
though the row's own pairs do. A row whose own limits say it could not tell the accepted change could
not tell it, whatever its naming limits say.

## The flags and the interval

Each row has a flag and an interval. Neither is read for any word.

- **The flag** is Benjamini and Hochberg's rule over the family's two-sided p-values at `q`. It
  rests on that rule's usual bound on the share of false flags, which is not shown in full for
  rows that share an arm, as every row of an attribution shares `all-before`.
- **The interval** is Tango's score interval on the row's matched pairs, at a level set by how
  many rows of its family are flagged, so that it covers the false coverage-statement rate over
  the flagged rows and not all rows at once. It never decides a word, and at the edge it can
  disagree with one: a row can count while its interval includes zero.

## From counts

`decide` computes the whole decision from counts alone, which is also how the method's error
rates are checked by simulation. `gate` and `attribute` read the counts from a store and call it.

<!-- docs-check: run -->
```python
from poisson_prove.attribution import Candidate, Counts, decide


def row(scenario, n01, n10):
    return Counts(
        event="failed", config_hash=scenario, config={"scenario": scenario}, scenario=scenario,
        pairs=24, n01=n01, n10=n10, events_before=n10,
    )


decision = decide(
    [row("refund", 21, 0), row("search", 0, 0)],
    [
        Candidate(key="pricing", n_rows=2, rows=[row("refund", 22, 0), row("search", 0, 0)]),
        Candidate(key="cache", n_rows=2, rows=[row("refund", 0, 0), row("search", 0, 0)]),
    ],
    kinds={"failed": "failure"}, q=0.05, power=0.8, accepted_change=0.2,
)
print(decision.gate["moved"], decision.gate["word"], decision.explained["worse"])
for entry in decision.candidates:
    print(entry["key"], entry["named"], entry["word"], entry["rows"][0]["naming_rise"])
```

Here the gate moved (`worse`), `pricing` is named `worse`, and `cache` reads `too small to tell`:
at 24 pairs its rows would have caught a change of 0.2 less than 4 times in 5.

## What an attribution does not say

- It says nothing about why the agent moved outside the replayed runs. Every statement that
  names a change is about those runs.
- It does not rank the named changes beyond their counts.
- It does not speak for a candidate that was not tested, or for a combination of changes other
  than all of them together.
