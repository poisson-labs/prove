# `poisson-prove runs`

Lists every run in the store, newest first, with its number, name, id, status, backend, target and
row counts, so the next command can name a run. Any of the three works wherever a command takes a
run: the name (`"mock-agent 2026-10-26 a"`), the id, or the number (`#1` is the newest complete
run). So do `latest` and `previous`, the two newest complete runs, and `latest:TARGET`, the newest
complete run of one target. A partial run has no number and is never `latest`; name it by its name
or id. The date in a name Prove gives is the day the run started in UTC, so an evening's sweep in New
York carries the next day's date. On a command line a number is typed in quotes, `"#1"`, as Prove prints it in a command: a
shell reads a bare `#` as the start of a comment, and drops the rest of the line.

<!-- docs-check: setup quickstart -->

## Help

<!-- docs-check: run -->
```console
$ poisson-prove runs --help
usage: poisson-prove runs [-h] [--json] [--baseline] [--store PATH] [--plain]
                          [--debug]

List every run in the store with its status, backend, target and row counts,
so the next command can name one.

options:
  -h, --help    show this help message and exit
  --json        print the list as one JSON document instead of text
  --baseline    with --json, give each complete run that declares a failure or
                a success its baseline: per condition, the smallest change a
                paired comparison of the same size would catch (computed from
                the stored rows, so slower on a large store)
  --store PATH  the store folder (default: $POISSON_PROVE_STORE when set, else
                ./prove-runs)
  --plain       print plain text, as a pipe gets it, on a terminal too
                (default: pretty on a terminal, plain otherwise)
  --debug       also print the traceback of an unexpected failure

examples:
  poisson-prove runs
  poisson-prove runs --json
  poisson-prove runs --json --baseline
```

## Options

- `--json` prints the list as one JSON document, `poisson-prove.runs/1`, each run with its
  `run_id`, `run_name`, status and counts, and its `note` when it has one. The keys a tool may rely on are in [What stays the same](../stability.md).
  From 0.6.0 each run also has its `run_salt` (two sweeps with one salt give the same seed to the
  same condition and replicate; an imported run holds no seeds, whatever its salt), its `target` (the rollout it called, as `module:function`, or
  null when it recorded none), its `tally` (the six counts of its rows: `rows`,
  `with_outcome`, `no_outcome`, `timed_out`, `infra`, `other`) and its `outcomes`: how many
  stored conversations ended in each outcome (`by_name`, the declared outcomes first, a count of
  0 included), and the sums over the declared failures and successes (`failures`, `successes`,
  null when the run declares none of that kind). A finished baseline's resolved count is
  `outcomes.by_name`'s count for its success, out of `tally`'s `rows`.
- A run swept by 0.6.0 or later also has its `cost`: the rate its spec's `[cost]` table declared
  when the run was opened (`agent_usd_per_rollout`, `agent_basis`), times the conversations the
  run holds now (`rollouts`, `agent_usd`), beside the opening plan's compute estimate
  (`compute_usd`, 0 on this machine) and their sum (`total_usd`, a number only when both parts
  are). It is a declared rate times a count and an estimate of compute, not a bill. A run made
  before 0.6.0 has no `cost`.
- `--baseline`, with `--json`, adds `baseline` to each complete run that declares a failure or a
  success and holds a conversation with an outcome: per event and condition, the rate, and
  `mde_rise` and `mde_fall`, the smallest change a paired comparison of this size would catch
  in this scenario; a smaller real change could go unflagged. It says nothing of how far a
  scenario's rate varies from one run to the next. It is exact for a sweep paired with the run
  and as large in each condition; once a comparison exists, its own figures are the ones to
  read. The figure is computed from the stored rows each time, so `runs --json --baseline` takes
  longer than `runs --json` on a large store, and `runs --json` without it gives no `baseline`.
  Without `--json`, `--baseline` is refused.
- `--store PATH` lists another store than `./prove-runs` (or `$POISSON_PROVE_STORE`); `--plain`
  prints plain text on a terminal too; `--debug` adds the traceback of an unexpected failure.

## Examples

The example's two runs:

<!-- docs-check: run -->
```console
$ poisson-prove runs
ok  2 runs in prove-runs
#  name                     id                     status    backend  target      rows   rows without an outcome  created
1  mock-agent 2026-10-26 b  20261026T144648Z-0eef  complete  local    mock-agent  1,746  0                        2026-10-26T14:46:48Z
2  mock-agent 2026-10-26 a  20261026T144646Z-ba84  complete  local    mock-agent  1,746  0                        2026-10-26T14:46:46Z
```

`rows without an outcome` counts the episodes that errored, those stopped at `--episode-timeout`
included; `inspect` shows them by their error. A complete run in which every episode errored is
shown as `stopped`, as the sweep showed it; `runs --json` and the run's manifest keep `complete`,
with `rows` and `no_outcome` carrying the fact. When a listed run has a note (`sweep --note`), the
table gains a last column, `note`, with `-` for a run that has none. The same list as JSON:

<!-- docs-check: run -->
```console
$ poisson-prove runs --json
{
  "schema": "poisson-prove.runs/1",
  "verdict": "ok",
  "store": "prove-runs",
  "runs": [{"run_id": "20261026T144648Z-0eef", "run_name": "mock-agent 2026-10-26 b", "status": "complete"}]
  …
}
```

A store that does not exist is refused, with the command that would make one: here the sweep of this
folder's `prove.toml`, and in a folder with none a form to fill in, `sweep SPEC.toml --target
pkg.module:rollout`.

<!-- docs-check: run -->
```console
$ poisson-prove --store nowhere runs  # exits 1
error: no store at nowhere. …
  next: poisson-prove --store nowhere sweep
```

## Exit codes

- `0`: the list was printed; an empty store is listed as empty.
- `1`: refused: no store at that path, a path that is a file or that you may not open, or a store
  this version cannot read.
- `2`: the command line is wrong.
- `3`: an unexpected failure; `--debug` prints its traceback.
- `130`: interrupted with Ctrl-C.

## What it writes

Nothing.
