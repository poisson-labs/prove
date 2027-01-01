# `poisson-prove inspect`

Prints the episodes of one run that ended in an outcome, or in an error of a kind: each with its
condition, its seed and, when the run stored one, its trace, step by step. It ends with a snippet
that reproduces the first of them: the rollout, called with that condition and that seed, as two
lines of Python and as the command that makes the same call. It is the one verb that prints what a
rollout put in `meta`, on a `meta:` line of JSON: the answer an agent kept, or the name of the error
behind an `api_error`. A long one is cut and says its length; `--json` and the run's stored episodes
have it whole, with the episode's trace. What an agent kept there can be a customer's own words, on
the screen and in the document. Identical errors print as one traceback with a count of the episodes
that have it, each of them on a line of its own under it, with no `meta:` line.

<!-- docs-check: setup quickstart -->

## Help

<!-- docs-check: run -->
```console
$ poisson-prove inspect --help
usage: poisson-prove inspect [-h] --event NAME [--where KEY=VALUE] [--limit N]
                             [--json] [--store PATH] [--plain] [--debug]
                             [RUN]

Print the episodes of a run that ended in an event, or in an error of a kind,
each with its config and seed, then a snippet that reproduces one of them.

positional arguments:
  RUN                the run to inspect (default: latest)

options:
  -h, --help         show this help message and exit
  --event NAME       required: the outcome, or the error kind, to show
                     (omitted: lists the outcomes and the errors the run
                     carries; no default)
  --where KEY=VALUE  keep only episodes whose config has this value;
                     repeatable (default: all)
  --limit N          show at most N episodes (default: all; on a terminal, the
                     first 3)
  --json             print the episodes as one JSON document instead of text
  --store PATH       the store folder (default: $POISSON_PROVE_STORE when set,
                     else ./prove-runs)
  --plain            print plain text, as a pipe gets it, on a terminal too
                     (default: pretty on a terminal, plain otherwise)
  --debug            also print the traceback of an unexpected failure

examples:
  poisson-prove inspect latest --event violated
  poisson-prove inspect latest --event timeout --limit 5
```

An episode whose rollout recorded no steps has none to show. A `steps` line above the snippet then says
how to record them: `poisson_prove.step`, or a `[capture]` table for an agent on OpenTelemetry
([Traces](../concepts/traces.md)). For a run that declared steps, outcomes or gates, lines at the top
hold them [against what it did](../what-a-declaration-checks.md); a kind the run declared none of has
no line there, unless the run did something the declaration would have named.

## Options

- `RUN` is the run to read, `latest` when none is named; a name, an id or `#N` from `runs` works.
- `--event NAME` is required: an outcome (`timeout`), or the kind of error an errored episode
  stored (`TimeoutError`), the class of the exception that left the rollout. An episode another tool
  stored with neither an outcome nor an error is under `unknown`. Without it the refusal lists the
  outcomes the run carries and the errors its episodes stored, the commonest first.
- `--where KEY=VALUE` keeps only the episodes whose condition has that value; repeat it to narrow
  further. Quotes around the value change nothing, as with `report --fix`: `--where task_id=refund`
  and `--where 'task_id="refund"'` are the same. A value that reads both as text and as a number, or
  as `true` or `false`, keeps the episodes of each reading the run holds: `--where size=1` keeps a
  `size` of the number 1 and one of the text `1`. Between quotes the value is the characters as they
  stand, and, where they are also a TOML string that reads otherwise, that too: `"C:\new"` is the path
  and the text with a line break in it.
- `--limit N` prints at most `N` episodes; `N` is 1 or more. Without it, a terminal shows the first
  three, then one line with how many more there are and the command that prints them all; a pipe,
  `--plain` and `--json` print every one. The first line counts them all either way. A count under a
  traceback is of
  every episode with that error, listed or not; an error none of the listed episodes has is
  counted in one line.
- `--json` prints the episodes and the snippet's parts as one JSON document,
  `poisson-prove.inspect/1`. From 0.8.0 each episode has its `meta`, all that the rollout kept there,
  so the document grows with it (`--limit N` holds it small) and can hold what your customers wrote.
  Its `next` is the command of the `next:` line.

A run swept with `--note` has its note on a `note` line directly under the first line, and as
`note` in the JSON document.
- `--store PATH` is the store folder; `--plain` prints plain text on a terminal too; `--debug`
  adds the traceback of an unexpected failure.

## Examples

One episode of the patched agent that took the forbidden fallback on a refund: its condition, its
seed, its trace (each tool call, with the failed ones marked `ToolError`), and how to run it again:

<!-- docs-check: run -->
```console
$ poisson-prove inspect latest --event violated --where 'task_id="refund"' --limit 1
ok  1 of … episodes with outcome or error "violated" in run "mock-agent 2026-10-26 b"
config_hash: …
config: …
seed: …
replicate_index: …
t: …
…
# reproduce one episode
from poisson_prove.examples.mock_agent import rollout_patched
…
```

The snippet's last three lines call the first listed episode again. The first two are Python: the
import, and the call with the config written as a Python literal (`True`, `False` and `None` where
the stored JSON has `true`, `false` and `null`, strings in double quotes, keys sorted), so they run
as they are pasted. The third is the `next:` line, the same call made by Prove:

<!-- docs-check: skip: the config and seed are the first listed episode's, which differ from run to run -->
```text
# reproduce one episode
from poisson_prove.examples.mock_agent import rollout_patched
rollout_patched({"task_id": "refund", "tool_fail_rate": 0.3}, seed=1181467602)
  next: poisson-prove sweep --try --target poisson_prove.examples.mock_agent:rollout_patched --config "{\"task_id\":\"refund\",\"tool_fail_rate\":0.3}" --seed 1181467602
```

The `next:` line is `poisson-prove sweep --try` with the spec when the run was swept from a spec
file other than a `prove.toml` in this folder, `--target` with the run's own target, so a
run swept with `--target` is called on that target, `--config` with the episode's config, `--seed`
with its seed, and `--store` when you typed one. It has no `--yes` and no `--json`: it is for you
at a terminal, and asks before the call. Its config is compact JSON with every character outside
ASCII written as a `\u` escape, and each word is quoted for a POSIX shell (double quotes, with
`"`, `\`, `$` and the backquote escaped, and `!` written outside them) where it needs it, as in
every command Prove prints: a word that opens with `#` or `=` is one that does. A line break or
another character that is not printable, which an outcome's name can hold, is written by its bytes,
`$'\012'`, which bash and zsh read. On Windows, run it from a POSIX shell such as Git Bash or WSL.
The line is never broken on a terminal.

Run it from the folder you ran `inspect` in. A run records its spec's file name and the file's
SHA-256, not its folder, so `inspect` looks for that file in this folder and then beside the store,
and names it by its path from here (`example-store/sweep.toml`). When it is in neither, a `first`
line above `next:` says which file to go to. The same line says when Python does not find the
target's module from here: the run records the module's name and not its folder, so put that folder
on `PYTHONPATH`.

<!-- docs-check: run -->
```bash
eval "$(poisson-prove inspect latest --event violated --limit 1 | sed -n 's/^  next: //p') --yes"
```

When `inspect` lists no episode it prints none of the three lines. When the first listed episode
ended in an error, all three are printed: calling it again is how you see its error.

A run that recorded no target has no rollout to call: one Tasks or Trace made from records of its own,
or one swept from Python with a function that has no name to import. In place of the three lines
`inspect` says so, and where the first listed episode can be opened when the run holds that:

<!-- docs-check: skip: the run is one that poisson-tasks made from a desk's records -->
```text
  replay  none: this run records no rollout to import
  opened at  episodes/depth-d2-1/1.json in harbor-1, the folder poisson-tasks made this run from
```

### What the two lines and the command promise

A rollout is a function `rollout(cfg, seed) -> Episode`. Importing its module with the spec's
folder first on Python's import path, and calling it with a stored conversation's `config` and
`seed`, passes the rollout what the sweep passed it, and
`poisson-prove sweep --try --config … --seed …` is that call made by Prove, in a process of its
own. `python -c` and an interactive
Python started in the spec's folder have it first on the path; a script run from elsewhere puts
its own folder first, so it runs `sys.path.insert(0, "<the spec's folder>")` before the import.

- The four values are `inspect --json`'s `reproduce` (`module`, `function`, `config`, `seed`; for a
  run that recorded no target, `module` is `your_module`, which is no module to import), and the same
  values are in `runs --json`'s `target` and a `Store.read` row's `config` and
  `seed`. [What stays the same](../stability.md#one-conversation) names their keys and types.
- A stored config comes back as the sweep passed it: a sweep that passed `3` gets `3` back
  from `Store.read`, `inspect --json` and these lines, so the call made from a stored config
  passes the rollout what the sweep did. Before 0.7.2 every number came back as a float, `3` as
  `3.0`. A row another tool appended, whose condition the run's manifest does not list, still
  does.
- The working directory is not part of the call: the sweep, the trial and the two lines each run
  in the directory they were started in, and Prove sets none. A rollout that opens a file by a
  relative path behaves the same only when started in the same directory.
- No trial and neither of the two lines applies the spec's `[chaos]`, so a conversation a sweep
  stored under injected faults is not called again by its config and seed alone.
- On a spec with `[capture]`, the sweep and the command call the rollout with Prove's recorder
  installed (an OpenTelemetry tracer provider, and the instrumentors the table names); the two
  lines install nothing, since they are a function call in your own process. The arguments are
  the same either way, but a rollout whose outcome depends on a tracer being installed (one that
  reads its own spans to decide it) ends the same way under the two lines only if you install one
  first. Prove offers no public call for that.
- `reproduce.module` is a module's name, not a file: the two lines and the command run only where
  that module can be imported, and Prove records no path to it.
- What Prove promises is the arguments. Whether the conversation ends the same way is the
  rollout's doing: a rollout that calls a live model is not replayed by its seed alone.

The same, as JSON, on a time-out:

<!-- docs-check: run -->
```console
$ poisson-prove inspect latest --event timeout --limit 1 --json
{
  "schema": "poisson-prove.inspect/1",
  "verdict": "ok",
  "run_name": "mock-agent 2026-10-26 b",
  "event": "timeout",
  "episodes": [{"config": {"task_id": "refund"}, "seed": 2226271928, "outcome": "timeout", "error": null}],
  "reproduce": {"module": "poisson_prove.examples.mock_agent", "function": "rollout_patched"}
  …
}
```

With no event, the refusal lists what the run carries: its events, and by name the errors its
episodes stored when it has any (`events: resolved, violated; errors: ConnectionError, ValueError`).
A sweep that ended with such errors counts them by name and prints the `inspect` command for the
commonest.

<!-- docs-check: run -->
```console
$ poisson-prove inspect  # exits 1
error: inspect requires --event NAME, which was not given. …
…
```

## Exit codes

- `0`: the episodes were printed; none matching is a result too, said on the first line.
- `1`: refused: no `--event`, a run the store does not have, or a `--where` that is not `KEY=VALUE`.
- `2`: the command line is wrong.
- `3`: an unexpected failure; `--debug` prints its traceback.
- `130`: interrupted with Ctrl-C.

## What it writes

Nothing.
