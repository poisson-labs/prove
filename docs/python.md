# Python API

Prove's public Python surface: what a rollout imports, what reads runs from a store, and the
statistics its comparisons are computed with. Everything listed here is in its module's
`__all__`, has a docstring and type annotations, and changes only with a CHANGELOG entry.
Everything else is private, whatever its spelling.

The examples run from a folder whose `./prove-runs` holds a pair of runs, as the quickstart
leaves it (`poisson-prove init --example`, then its two sweeps).

<!-- docs-check: setup quickstart -->

## `poisson_prove`

What a rollout needs.

- `Episode`: one episode's ending, its time and its horizon, with optional `meta`; `confidence`
  is optional.
- `EpisodeValidationError`: an `Episode` that cannot be one.
- `Rollout`: the shape of a rollout, a function `(cfg, seed) -> Episode`.
- `record`: record a traced step inside a rollout.
- `step`: name a step of a rollout, for the trace.
- `__version__`: the installed version of Prove, as a string.

<!-- docs-check: run -->
```python
from poisson_prove import Episode, Rollout, __version__, record, step

def rollout(cfg, seed):
    return Episode(outcome="completed", t=3.0, horizon=20.0)

print(__version__, rollout({"task_id": "search"}, 0).outcome)
```

## `poisson_prove.compare`

Compare two runs from Python, getting the result objects the command line prints.

- `diff`: compare two runs; the result's `to_json()` is what `poisson-prove diff --json`
  prints, under the comparison's own schema.
- `check`: a gate over two runs; the result's `to_json()` is what `poisson-prove check --json`
  prints, under the check's own schema.
- `runs`: every run in a store, newest first, named and numbered.
- `resolve`: the id of the run a word names: `latest`, `previous`, `#1`, a name or an id.
- `Comparison`: the result of `diff`: `verdict`, `sentence`, `method`, `method_chosen`, `rows`,
  `verdict_limit`, `fragility`, `peeking`, `errors_differ` and the rest of its JSON.
- `CheckResult`: the result of `check`, with `passed`, `fail_on` and `failed_for`, why it failed: a
  tuple of `change`, `no_outcome`, `no_pairs` and `no_answers`, as [`check`](commands/check.md) says
  them, empty when it passed. The conditions with no answers are in `to_json()["no_answers"]`, for a
  `Comparison` too, and the key is there only when there is one.
- `RunInfo`: one run of `runs`, with `run_id` and `run_name`.
- `Refusal`: what every function raises when it refuses; its text is the command line's sentence.

A `Comparison`, and so a `CheckResult`, builds its document and its tree the first time something
reads them. Get its JSON with `to_json()`: `json.dumps` on the result, or on its `payload` before
anything has read it, is not supported. It pickles whether or not it has been read, building
itself in full first, and the unpickled copy is equal to it.

<!-- docs-check: run -->
```python
from poisson_prove import compare

result = compare.diff("prove-runs")
print(result.verdict, result.method, result.method_chosen)
for row in result.rows[:3]:
    print(row["event"], row["config"], row["delta"], row["ci_lo"], row["ci_hi"])
```

<!-- docs-check: run -->
```python
from poisson_prove import compare

gate = compare.check("prove-runs", "previous", "latest", events=["violated"], fail_on="any")
print(gate.verdict, gate.passed)
```

<!-- docs-check: run -->
```python
from poisson_prove import compare

for run in compare.runs("prove-runs"):
    print(run.run_name, run.run_id)
print(compare.resolve("prove-runs", "latest"))
try:
    compare.resolve("prove-runs", "no run has this name")
except compare.Refusal as refused:
    print("refused:", refused)
```

## `poisson_prove.stats`

The statistics Prove's comparisons are computed with: the same numbers, given the same counts or
times.

- `wilson`: the Wilson score interval on k events in n trials at the level asked for.
- `WilsonInterval`: what `wilson` returns: `lo`, `hi`, `level`, `z` and `method`.
- `WILSON_LEVEL`: the level of every share's interval a surface shows, 0.95 unless changed.
- `POWER`: the power every detection limit is stated at, 0.8, said as "caught 4 times in 5".
- `DEFAULT_Q`: the level a comparison is read at when `--q` is not given, 0.05: the false
  discovery rate of the flags and the family-wise level of the verdict. `diff`, `check` and
  `compare.diff` use this same value.
- `kaplan_meier`: the Kaplan-Meier survival curve, with Greenwood's variance.
- `KMCurve`: what `kaplan_meier` returns: the event times, survival, variance and counts.
- `aalen_johansen`: each event's cumulative incidence when several events compete.
- `CIFCurve`: what `aalen_johansen` returns: the event times and each event's incidence.
- `bh`: Benjamini and Hochberg's adjusted p-values, the flags' rule.
- `holm`: Holm's step-down adjusted p-values, a cell's `q_holm`.
- `holm_directional`: Holm's step-down over both one-sided p-values of every row, the rule a
  comparison's verdict and an attribution count rows by.
- `interval_rd`: Miettinen and Nurminen's score interval on a change between two samples.
- `interval_rd_paired`: Tango's score interval on a change over matched pairs.
- `mde_two_proportion`: the smallest rise a normal-approximation test would catch.
- `fisher_test`: Fisher's exact test on two separate samples.
- `mcnemar_test`: the paired test on matched pairs (exact McNemar).
- `one_sided_p`: the paired test read one way at a time: a p for a rise and a p for a fall.
- `logrank_test`: the two-sample log-rank test of the cause-specific hazard.

What these functions refuse, they refuse with `ValueError`, so one `except ValueError` catches every
refusal. Refused are:

- by `bh`, `holm` and `holm_directional`, a p-value that is not a number from 0 to 1, read as it is
  given: a `Decimal` just above 1 is refused, though it is 1 as a float, and so is a complex number;
- by `kaplan_meier`, `aalen_johansen` and `logrank_test`, a time that is not finite, and times and
  endings that are not one-dimensional and of one length;
- by `mde_two_proportion`, an `alpha` or a `power` that is not between 0 and 1;
- by `fisher_test`, a sample of size 0;
- by the `at` of a `kaplan_meier` or `aalen_johansen` curve, a time that is not a number (an
  infinite time is one, and is answered);
- by the functions of counts, a count that is not a whole number, one below 0 or over its sample,
  and a level or a share outside its range. A whole number held in a float, `2.0`, is a count, and
  so is one in any of NumPy's types: each is read as a plain number before anything is worked out. A
  `Decimal` or a `Fraction` just under 2 is not one, though it is 2 as a float.

The adjusted p-values of `bh`, `holm` and `holm_directional` do not depend on `q`: it says the level
they are read at, and each takes 0.05 when none is given. A value that equals the level but for
rounding is not below it: Prove counts one as below only when it is under the level by more than
1e-12 of the level's size.

<!-- docs-check: run -->
```python
import numpy as np
from poisson_prove import stats

print(stats.wilson(3, 20), stats.wilson(3, 20, level=0.9).z, stats.WILSON_LEVEL, stats.POWER, stats.DEFAULT_Q)
print(stats.fisher_test(11, 30, 2, 30), stats.mcnemar_test(9, 0))
t_a, t_b = np.array([1.0, 2.0, 3.0, 4.0]), np.array([2.0, 3.0, 5.0, 6.0])
seen = np.array([True, True, False, True])
print(stats.logrank_test(t_a, seen, t_b, seen))
p = np.array([0.001, 0.02, 0.04, 0.3])
print(stats.bh(p, 0.05), stats.holm(p, 0.05))
rise, fall = stats.one_sided_p(9, 1)
print(rise, fall, stats.holm_directional(np.array([rise, 0.5]), np.array([fall, 0.5]), 0.05))
print(stats.interval_rd(11, 30, 2, 30, alpha=0.05), stats.interval_rd_paired(9, 0, 30, alpha=0.05))
print(stats.mde_two_proportion(0.3, 194, 194, alpha=0.05, power=0.8))
curve = stats.kaplan_meier(t_a, seen)
ended = np.array(["violated", "timeout", "completed", "violated"], dtype=object)
incidence = stats.aalen_johansen(t_a, ended, ["violated", "timeout"])
print(curve.survival, incidence.cif["violated"])
```

## `poisson_prove.attribution`

Which single changes of a change set moved the agent in replayed runs.
[Change attribution](attribution.md) says what is computed and what it assumes;
[the artifact format](artifact-format.md#an-attribution-attributionjson-poisson-proveattribution1)
gives every key of the plan and of the saved result.

- `read_plan`: the plan as an attribution reads it, or the refusal of a plan that cannot be used.
  Opens no store.
- `gate`: whether the agent moved with every tested change applied, and the word. Saves no
  result; like a comparison it adds the runs it read to `~/.cache/poisson-prove/compared.jsonl`,
  so a partial run it read and that is resumed later is marked as resumed after a comparison.
- `attribute`: compute the attribution from the arms that ended and save it. It adds the runs it
  read to the same record.
- `decide`: the whole decision from counts alone; `gate` and `attribute` call it.
- `stage_inputs`: the level and the power a plan's stage is tested at, from its budget.
- `combine_readings`: one candidate's word under two readings of the same runs, combined.
- `Counts`: one row's counts over the matched pairs of two arms.
- `Candidate`: one tested change, with its rows when its own arm ended whole.
- `Decision`: what `decide` returns: the two families' sizes, the gate, the candidates, which
  directions are explained, and the statements.
- `GateAnswer`: what `gate` returns: `moved` and `word`.
- `Attributed`: what `attribute` returns: the saved result's `id`, the gate's answer, and each
  candidate's key, word and reason.
- `Refused`: what all three return for a plan or runs that cannot be judged: `reason` and `detail`.
- `Reading`: what `combine_readings` returns.
- `PLAN_FORMAT`: the schema string of the plan as `read_plan` returns it.
- `RESULT_FORMAT`: the schema string every saved attribution's result carries first.
- `REFUSALS`: the closed list of reasons a `Refused` can carry, in the order they are checked.
- `STATEMENTS`: the closed list of codes a result's statements are taken from, in a result's order.
- `SENTENCES`: the one-line sentence of a result for each case, as templates keyed by the case.

`gate`, `attribute` and `read_plan` answer a plan or runs they cannot judge with a `Refused`;
they raise only the store's own errors (a run the store does not hold, a newer format, a store
that cannot be written). A `q` so small that a row's level comes out as zero (`q` over a family's
rows underflows) cannot be told from the plan alone, since a family's size is the runs'
conditions times the events: `read_plan` reads it, and `gate` and `attribute` refuse it
(`plan_invalid`, `q`) once they have read the runs.

`decide` and `stage_inputs` are given numbers and not a plan, and refuse those that cannot be with
`ValueError`: a level or a power that is not between 0 and 1, an accepted change that is not above 0
and at most 1, attempts that are not a whole number of one or more, a candidate of no rows, and
counts no two arms could have given, such as more pairs that lost the event than had it before.

<!-- docs-check: run -->
```python
from poisson_prove.attribution import (
    PLAN_FORMAT, REFUSALS, RESULT_FORMAT, SENTENCES, STATEMENTS,
    Candidate, Counts, combine_readings, decide, read_plan, stage_inputs,
)


def row(scenario, n01, n10):
    return Counts(
        event="failed", config_hash=scenario, config={"scenario": scenario}, scenario=scenario,
        pairs=24, n01=n01, n10=n10, events_before=n10,
    )


decision = decide(
    [row("refund", 21, 0), row("search", 0, 0)],
    [Candidate(key="pricing", n_rows=2, rows=[row("refund", 22, 0), row("search", 0, 0)]),
     Candidate(key="cache", n_rows=2, rows=[row("refund", 0, 0), row("search", 0, 0)])],
    kinds={"failed": "failure"}, q=0.05, power=0.8, accepted_change=0.2,
)
print(decision.gate["word"], [(entry["key"], entry["word"]) for entry in decision.candidates])
print([statement["code"] for statement in decision.statements])
print(stage_inputs({"q": "0.05", "power": "0.8", "stages": 1, "range": None, "attempts_planned": 1}, 0))
print(read_plan({"change_set": "set-1"}), combine_readings("trade", "worse"))
print(PLAN_FORMAT, RESULT_FORMAT, len(REFUSALS), len(STATEMENTS), sorted(SENTENCES))
```

## `poisson_prove.store`

Reading runs from Python.

- `Store`: a folder of runs; reads and writes them.
- `RunManifest`: a run's manifest: its id, target, salt, axes, status, its `name` and `note`
  when the sweep was given them, and what it recorded.
- `EpisodeRecord`: one stored episode.
- `RunTally`: how a run's rows divide into rows with an outcome and rows without one.
- `config_hash`: the digest of a condition, the key every stored row carries.
- `Store.append(run_id, records)`: add rows to a run as one new part. Two writers may append to
  one run at the same moment, from two processes or two `Store` objects: each part's name is
  taken once, no part is replaced, and of two writers appending the same
  `(config_hash, replicate_index)` one is refused with `DuplicateEpisode`.
- `StoreError`: a store that cannot be read or written as asked.
- `SchemaMismatch`: a run written in a schema this Prove does not read.

### Reading a run

A tool reads stored conversations with four calls. They are part of what
[stays the same](stability.md#the-python-names).

- `Store(root)`: the store folder at `root`. Opening it writes nothing; reading leaves it as it was.
- `Store.runs()`: the ids of the runs in the store, as a list of strings.
- `Store.manifest(run_id)`: the run's `RunManifest`. Its fields: `run_id`, `target_id`,
  `t_unit`, `run_salt`, `axis_types`, `backend`, `environment`, `retain_traces_for`, `status`,
  `created_at`, `poisson_prove_version`, `schema_version`, `declared`, `name` and `note`. Inside
  `environment`, `import_path` is the target the sweep ran, as `module:function`, and
  `sweep.replicates` (`environment["sweep"]["replicates"]`) its replicates. `declared` is the
  run's declaration or `None`. A declaration has `outcomes`, `failures`, `successes`, `steps` and
  `gates`, each a tuple of strings: the outcomes the target can end in, which of them are
  failures and which successes, the steps it expects to take and the gates it expects to pass.
  These five names keep. Inside `environment`, `capture` is there for a run swept with
  `[capture]`: `capture["active"]` is true or false, whether traces were recorded, and
  `capture["reason"]` is a string or `None`, why not; its wording is not promised. A reader reads
  a run's manifest through `Store.manifest`. The file `<store>/<run>/manifest.json` is Prove's
  own; its keys as a file are not promised. Two runs of a pair share one `run_salt`.
- `Store.read(run_id, *, meta=True, keys=None, trace=None)`: the run's rows as a pandas
  DataFrame, one row per conversation, sorted by `config_hash` and then `replicate_index`, with
  the fourteen columns below. `meta=False` leaves out `meta` and `backend_meta`. `keys`, a set of
  `(config_hash, replicate_index)` pairs, reads only those rows. `trace` says how much of a stored
  trace comes back: `trace="full"` (the default with `meta=True`) puts it in `meta["trace"]`;
  `"envelope"` gives the spans without what each step observed, in a column of its own named
  `trace`; `"none"` gives no trace.

Get plain dicts with `to_dict("records")`: one dict per row, with `None`, never NaN, where the
table says `None`. Reading rows needs pandas, which Poisson Prove requires; no extra is needed.

| Column | Type | Null |
|---|---|---|
| `run_id` | `str` | never |
| `config_hash` | `str`, 16 hex characters | never |
| `config` | `dict`, each axis name to its value | never |
| `seed` | `int` | never |
| `replicate_index` | `int` | never |
| `outcome` | `str` | `None` for a row that errored |
| `t` | `float` | NaN for a row with no time |
| `horizon` | `float` | NaN when none |
| `confidence` | `float` | NaN when none |
| `meta` | `dict`; with `trace="full"`, `meta["trace"]` is the stored trace where the row has one | never |
| `error` | `str` | `None` for a row with an outcome |
| `wall_time` | `float` | never |
| `backend_meta` | `dict` | never |
| `case_id` | `str` | `None` when the rollout named no case |

A stored trace, as a dict, has `spans`, a list in the order the rollout recorded them. Each span
has `span_id`, `parent_id`, `kind`, `name`, `start_ns`, `end_ns`, `input`, `output`, `tokens`,
`confidence`, `error`, `code`, `attrs`, `operation`, `step_name`, `outcome`, `outcome_by`,
`attempt`, `gate`, `truncated` and `bytes_original`, the fields of `poisson_prove.trace.Span`.
Times are nanoseconds. An outermost span that Prove records opens on the machine's wall clock, and
the spans inside it are timed from there by a clock that is never set, so each lies inside its
parent even when the wall clock is changed while they run.

Where the facts a tool usually wants are in a row:

| The fact | Where it is in a row |
|---|---|
| the scenario, or any other axis value | `config["<axis name>"]`; no column is named for an axis |
| the seed | `seed` |
| the replicate | `replicate_index` |
| how it ended | `outcome`, a string, or `None` for a row that errored; then `error` says why |
| the step it ended at | `t`, in the unit the manifest's `t_unit` names; `horizon` beside it |
| the tools called | the spans of kind `tool` in `meta["trace"]["spans"]`, in stored order |
| who decided an outcome | a span's `outcome_by`, one of `OUTCOME_BY`, beside that span's `outcome` |
| whether steps were recorded at all | `"trace" in meta`: a row with no stored trace has no such key, which is not the same as a trace with no `tool` span |

`outcome_by` belongs to a span. Prove does not say which span decided the conversation's
outcome.

<!-- docs-check: run -->
```python
from poisson_prove import compare
from poisson_prove.store import Store

store = Store("prove-runs")
run_id = compare.resolve("prove-runs", "latest")
manifest = store.manifest(run_id)
print(manifest.run_salt, manifest.environment["import_path"], manifest.t_unit)
rows = store.read(run_id).to_dict("records")
first = rows[0]
print(len(rows), first["config"], first["seed"], first["replicate_index"], first["outcome"], first["t"])
tools = [span["name"] for span in first["meta"].get("trace", {}).get("spans", []) if span["kind"] == "tool"]
print("trace" in first["meta"], tools)
```

## `poisson_prove.trace`

Building and reading traces. Its names, as its `__all__` lists them: `Span`, `Trace`,
`Declaration`, `SpanHandle`, `Collector`, `collect`, `record`, `step`, `from_otel`,
`from_litellm`, `merge`, `split`, `assemble`, `finalize`, `truncate_observations`,
`TraceValidationError`, and these constants:

- `SCHEMA`: the schema string every stored trace carries.
- `KINDS`: the kinds a span may have: `llm`, `tool`, `retrieval`, `db`, `http`, `agent` and `other`.
- `CONTENT_KEYS`: the span keys that hold captured content, dropped when content is not kept.
- `OBSERVATION_KEYS`: the span keys that hold what a step observed, stored apart from the envelope.
- `OBSERVATION_ROUTING_BYTES`: the size over which an attribute is stored as an observation.
- `TRUNCATED_KEY`: the key a cut observation's wrapper carries.
- `LOGPROBS_KEY`: the attribute that holds a model call's token log-probabilities.
- `GATE`: how a span came to be a gate, `("emitted", "declared")`: marked by the target's own
  instrumentation, or named as one by the sweep's manifest.
- `OUTCOME_BY`: who judged a span's `outcome`: `code`, `llm`, `self` or `human`.
- `SOURCES`: the places a trace can come from, such as `record` and `otel`.
- `DROP_REASONS`: the reasons a span can be left out of a stored trace.
- `ATTRIBUTE_ALIASES`: the map from other tools' attribute names to Prove's.
- `ALIAS_MAP_VERSION`: the version of that map, recorded with each trace.
- `OTEL_KIND_MAP`: the map from OpenTelemetry span kinds to Prove's kinds.
- `OTEL_SEMCONV_VERSION`: the OpenTelemetry semantic conventions version the map follows.

## `poisson_prove.steps`

- `declaration_check`: a run's declared steps, outcomes and gates against its stored spans.
- `DeclarationCheck`: what `declaration_check` returns.

## `poisson_prove.chaos`

Fault injection inside a rollout: `ChaosError`, `ChaosSpec`, `ChaosStatus`, `FaultRecord`,
`fault_names`, `position`, `install` and `injecting`.

## `poisson_prove.otel`

Stamping spans in a traced agent (needs the `agent` extra).

- `episode`: stamp every span opened inside it with the run and episode.
- `EpisodeStamper`: the span processor that does the stamping.
- `RUN_ID_KEY`: the attribute that carries the run's id on a stamped span.
- `EPISODE_KEY`: the attribute that carries the episode's id on a stamped span.

## `poisson_prove.examples.mock_agent`

The keyless example: `rollout`, a mock tool-using agent, and `rollout_patched`, the same agent
retrying a failed call once.

## `poisson_prove.plain`

The labels the serve page and the dashboard put on a comparison. Two constants are public;
`build_summary`, which writes the page's opening sentences, is private and may change in any
release.

- `CONFIDENCE_THRESHOLDS`: pairs of an upper bound and a label, bounds ascending: a cell's `q`
  strictly below a bound takes that label, first match wins, and a `q` at or above the last bound
  has no label. Today `((0.001, "very sure"), (0.01, "sure"), (0.05, "fairly sure"))`.
- `TOO_SMALL_TO_TELL`: the detection limit, as a fraction, at or above which the absence of a
  finding is labelled "too small to tell". Today 0.5.

A value of either constant, and of `stats.DEFAULT_Q`, changes only with a `Changed` entry in the
CHANGELOG.

<!-- docs-check: run -->
```python
from poisson_prove.plain import CONFIDENCE_THRESHOLDS, TOO_SMALL_TO_TELL

q = 0.004
print(next((label for bound, label in CONFIDENCE_THRESHOLDS if q < bound), None), TOO_SMALL_TO_TELL)
```

## Private modules

These are private and may change in any release, but for the names [What stays the same](stability.md#the-python-names) promises in them (`plan` in `executor`, `SweepSpec` in `sampler`, `UnpairedAnalysis` in `diff`): `executor`, `executor_modal`, `executor_cloud`,
`sampler`, `diff`, `tree`, `report`, `viewer`, `paired`, `capture`, `chaos_catalog`,
`survival` (its functions are public through `stats`), `cli`, `_compat`, `_resolve`,
`_cloud_submit`, `_cloud_head`, `_cloud_record`, `_prices_cloud`, `_where`, `_where_checks`, and
`core`, the core every face sits on.
