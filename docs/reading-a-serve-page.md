# Reading a serve page

`poisson-prove serve A B --event NAME --x AXIS` builds one page for one stored pair and holds it on a
loopback port until Ctrl-C ([`serve`](commands/serve.md) has its options). The page is a snapshot:
nothing on it is fetched, and it does not change while it is open. Fourteen sections, in page order. Each says what it answers and what it cannot.

## Summary

The answer in plain words. First the verdict word, the same one `diff` prints (`trade`, `worse`,
`safer`, `no significant change`, `too small to tell`, or the kindless `higher`, `lower`,
`mixed`), with the lines under it: the verdict rule, what the detection limits mean, how the
intervals are computed, and how many outcomes would change the word (and, where those would leave a
change for the worse, how many would leave none). Then whether either run
stopped early, whether two named outcomes are exact complements of each other, and per outcome how
many conditions got worse, how many got safer and how many were not flagged (these count flags;
where some of them do not count for the verdict, the line ends with how many are sure enough to); the conditions that
got worse and then those that got safer, each before and after (under the paired test, the shares of
the matched pairs, whose difference is the change), the largest change first and at most `--top-n` of
each; and the least sensitive condition the run did not call a change,
which is the detection limit "0 worse" rests on (with `--fix`, the least sensitive of the
conditions the page shows). When the runs errored at different rates in a
condition, or a run was resumed after a comparison was read, a line says so. Whether a change
should ship is not something the page knows. Every sentence is a field of `serve --json`.

## Events

The outcomes the comparison is over, and where they came from: `--event`, or, when none was given, the
failures and successes the runs declare.

## Omnibus

Whether anything changed at all, across the whole family of conditions, before any single condition
is named. Its p is bounded by the number of permutations and says so.

## Result

The headline count per outcome and the test that produced it, named as `diff` names it; the
`headline` of `serve --json` keeps the estimators' names. The count is of flagged conditions;
where fewer count for the verdict it gives both numbers, `flagged` and `counted`. When the two runs share their seeds
and the test treats them as separate samples, a line says so. When two outcomes are exact
complements the line says so; when one outcome fell where another rose, the line counts where.

## Honesty

How large a change the run would catch, and how often: the worst-powered condition it called
unchanged, the worst-powered overall, the intervals, and the bound the whole procedure controls at. It cannot say a condition is
safe.

## Not verified

What this page cannot confirm about the two runs: what an outcome label means, how a run's status
was decided, what its creation time stands for when it was imported, and what the target did with
a seed. Each item says whether it is a limit of the instrument.

## Fault lines

Which grouping of conditions the layered report admitted and which groups moved. It cannot say why.

## Cells

The conditions the layered report rejected inside each rejecting group. It cannot say a condition
outside a rejecting group is unchanged.

## Heatmap

Every condition on the two axes, coloured by its change: green for the better way and red for the
worse one, or, for an outcome declared neither a failure nor a success, orange where it rose and
blue where it fell. A condition called `higher` or `lower` has the colour of that word, whichever
way its share went. Click a cell to open it below. Text inside the figure is not a click target.

## Cell

One condition's own numbers, chosen from the picker or by clicking. Every value is a field. `rate_a`
and `rate_b` are over every episode with an outcome; where the paired test compared other shares,
those of the matched pairs, `share_a` and `share_b` are under them. `MDE` is the smallest rise and the
smallest fall the condition would have been flagged for, or why there is none; one number is both.

## Holes

The conditions the two runs do not share, how many of each cause, and where each is.

## Worst cells

The largest rises per outcome, as a table. Its two columns before the change are the shares the test
compared: `rate_a` and `rate_b`, or `share_a` and `share_b` where the matched pairs' are not the
rates.

## Run pair

The two runs' identity and tallies as stored, and the sign convention. `status` here is what the
writing process recorded; the page does not re-derive it.

## Provenance

The parameters of the comparison and the version that produced it.
