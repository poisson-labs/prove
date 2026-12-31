# The sweep spec

A sweep spec is a TOML file, `prove.toml` by default, that says what to run, under which
conditions, and how many times each. `poisson-prove init --example` writes a working one, and
`poisson-prove init --target pkg.module:rollout` a commented template. This page is every key and
table it can hold. Every key is checked when the spec is read, before anything is imported or
run: a key the spec does not have is refused with its line and the nearest key it does have.

A whole spec, with the optional tables:

<!-- docs-check: run -->
~~~toml
target = "my_rollout:rollout"
target_id = "support-bot"
t_unit = "steps"
replicates = 200
retain_traces_for = ["unresolved", "timeout"]

[axes.ticket]
type = "categorical"
values = ["refund", "password", "shipping"]

[axes.temperature]
type = "continuous"
values = [0.0, 0.7]

[declare]
outcomes = ["resolved", "unresolved", "timeout"]
failures = ["unresolved", "timeout"]
successes = ["resolved"]

[capture]
instrument = ["openai"]
content = false
max_observation_bytes = 16384
~~~

## The top level

| key | type | default | what it is |
|---|---|---|---|
| `target` | string, `module:function` | no default; `--target` gives it on the command line | the rollout, imported with the spec's folder first on the import path. A `--target` wins over it. |
| `target_id` | string | no default, required | the name the runs go by: a run is named by it, the date and a letter |
| `t_unit` | string | no default, required | the unit an episode's `t` and `horizon` are counted in: `steps`, `tool_calls`, `seconds` |
| `replicates` | integer, 1 or more | no default, required | episodes per condition; `--replicates` overrides it for one run |
| `retain_traces_for` | list of outcome names | every trace is kept | keep the stored trace only of episodes that ended in one of these outcomes (an errored episode always keeps its trace) |
| `[axes.<name>]` | table, one per axis | at least one is required | a condition is one value of every axis; the grid is every combination |
| `scenarios` | array of tables, each headed by the table name in double brackets | none | conditions added to the grid as written, one table each, with any keys |
| `[declare]` | table | none | what the run expects: its outcomes and their kinds, its steps and gates |
| `[cost]` | table | none | what one rollout costs at your agent's own providers, as you declare it; without it the plan does not price your agent's calls |
| `[capture]` | table | no capture | store the OpenTelemetry spans of a traced agent with each episode |
| `[chaos]` | table | no faults | inject a fault into the target's HTTP calls |
| `[modal]` | table | Modal's defaults below | how a `--backend modal` sweep runs |
| `[cloud]` | table | required for `--backend cloud` | how a `--backend cloud` sweep runs on your own cloud account |

A spec has no `name` and no `note`: a run is named on the command line with `sweep --name`, and
what changed for it is recorded with `sweep --note`.

## `[axes.<name>]`

One table per axis, in the order the conditions are listed. The grid is every combination of the
axes' values, the last axis varying fastest; the cases your agent runs are one axis, so a
condition runs one case ([Your own agent](your-own-agent.md#one-case-per-condition) says why).

| key | type | default | what it is |
|---|---|---|---|
| `type` | `"categorical"` or `"continuous"` | no default, required | `continuous` for numbers whose order means something (a rate, a temperature), `categorical` for anything else |
| `values` | non-empty list | no default, required | the axis's values, passed to the rollout as they are written (`5` stays an integer) |

Every table, page and line names a condition by its axes' values, `lr 0.0001 · n 10,000`. A number is
printed to three decimals, or whole where three would not read back as it, so no two numbers on an
axis share a name.

## `scenarios`

Each `scenarios` table is one more condition, with whatever keys it holds, added after the
grid. A scenario equal to a grid condition is run once. Use it for a few hand-picked conditions
the grid does not have:

<!-- docs-check: run -->
~~~toml
[[scenarios]]
ticket = "refund"
temperature = 1.2
~~~

## `[declare]`

What the run expects of itself, recorded in its manifest. It is not part of what makes two
sweeps the same sweep, so a run that declares and one that does not still share their seeds when
paired.

| key | type | default | what it is |
|---|---|---|---|
| `outcomes` | list of names | none | every outcome the rollout can return; `diff` refuses two runs that declare different outcomes |
| `failures` | list of outcome names | none | outcomes that count against the agent: a rise of one is `worse` |
| `successes` | list of outcome names | none | outcomes that count for it: a rise of one is `safer` |
| `steps` | list of step names | none | the steps the agent is expected to run, checked against its trace |
| `gates` | list of step names, among `steps` | none | the steps that are checks the agent's control flow consults |

Refused: a name in both `failures` and `successes`; a failure or success that is not among
`outcomes`, when `outcomes` is given; a gate that is not among `steps`; a name listed twice; and a
table that declares nothing. Without `failures` or `successes` a comparison says `higher` and `lower` for
an outcome, never `worse` and `safer`, and the plan says so. What `steps` and `gates` report is in
[What a declaration checks](what-a-declaration-checks.md).

## `[cost]`

What one rollout costs at your agent's own providers, as you declare it. Prove cannot see what
your agent spends and holds no price of any model, so the plan prices your agent's own calls only
by this figure. Without the table the plan says they are not priced, and a sweep on this machine
shows no dollar figure.

| key | type | default | what it is |
|---|---|---|---|
| `usd_per_rollout` | number, 0 or more | no default, required when the table is present | what one rollout costs, in dollars, as you measured or reckon it |
| `basis` | one line of 1 to 200 characters | none | where the figure came from; the plan prints it back beside the figure |

<!-- docs-check: run -->
```toml
[cost]
usd_per_rollout = 0.0016
basis = "costliest conversation measured on Haiku 5.5, 2026-11-21"
```

- **What the plan does with it.** It multiplies `usd_per_rollout` by the rollouts the command
  will run and prints the product, the count, the rate as you wrote it and the words
  `declared in prove.toml`, with the `basis` when you gave one:
  `~$2.43 of your agent's own calls (1,520 rollouts at $0.0016 each, declared in prove.toml: …)`.
  The figure is yours; Prove multiplies and says whose it is. It is the same on this machine,
  Modal and a cloud account, where it follows the compute estimate. On a cloud account the plan also
  counts the rehearsal's calls, at most two, and says so:
  `~$2.80 of your agent's own calls (1,746 rollouts and up to 2 rehearsal calls at $0.0016 each, declared in prove.toml: …)`.
  A finished run's cost does not count them. `sweep --try` gives the figure for its one rollout.
- **Declare the costliest condition.** One figure prices every rollout alike. When conditions
  differ in price (a model axis you asked for, a longer case), declare what the costliest one
  costs, so the product is an upper bound.
- **`usd_per_rollout = 0`** declares that a rollout costs nothing, for an agent that calls no
  model. It is the only way a plan reads `$0`, and the plan says it is declared. The spec
  `init --example` writes and the demo's declare it.
- **From the trial's tokens to a figure.** When your rollout returns a trace, `sweep --try` prints
  the model calls of one rollout and their tokens. Look up your provider's prices and multiply:
  4,812 tokens in at $1.00 a million and 391 out at $5.00 a million are
  4,812 × 0.000001 + 391 × 0.000005 = $0.0068, so `usd_per_rollout = 0.0068`. Those prices are an
  example, and the trial ran one condition; use your provider's, and the costliest condition's
  tokens. Prove does not do this multiplication, since it would need a price list that goes out
  of date.
- **What the cap holds.** With `[cost]` declared, `--max-cost` (and `max_cost` under `[modal]` or
  `[cloud]`) holds the compute estimate plus the declared calls; on this machine, where compute is
  nothing, `--max-cost` holds the declared calls alone. Without `[cost]` the cap holds compute
  only, and on this machine it is refused for having nothing to hold.

Any other key, a figure that is negative, not finite, in quotes or `true`, and a `basis` that is
empty, longer than 200 characters or more than one line are refused before anything runs, naming
the key. Like `[declare]`, the table is not part of the sweep's identity: a spec that gains it
still pairs with the runs made before. A run opened by 0.6.0 or later records the figure in its
manifest as `environment.cost`, apart from the identity
([artifact format](artifact-format.md)); a run made before records none. Prove 0.4.0 and earlier
refuse a spec that has a `[cost]` table.

## `[capture]`

Turns on OpenTelemetry capture for a traced agent: the instrumentors you name are switched on in
the process that runs the rollout, and each episode's spans are stored with it. It needs the
`agent` extra, `pip install "poisson-prove[agent]"`: without it a sweep on this machine and its
`--dry-run` go on, name the extra and record no spans.

| key | type | default | what it is |
|---|---|---|---|
| `instrument` | list of names | `[]` | instrumentors to switch on, by the name they register under OpenTelemetry's `opentelemetry_instrumentor` entry points (`openai` for `opentelemetry-instrumentation-openai-v2`); empty for an agent that makes its own spans. A name that is not installed is not refused: the run goes on without capture, and its manifest says so |
| `content` | `true` or `false` | `false` | whether prompts and completions are stored; with `false` they never leave the process |
| `max_observation_bytes` | integer, 1 or more, or `"none"` | no default, required | the largest single value (one prompt, one tool result) stored whole; a larger one is stored as its head, its tail and its length. `"none"` stores every value whole |
| `max_spans` | integer, 1 or more | no limit | the most spans one episode keeps: the earliest-started, so the root survives |

[What capture stores](what-capture-stores.md) says exactly what each setting keeps.

## `[chaos]`

Injects a fault into the target's HTTP calls, so you can measure how the agent copes. It needs no
extra package: it hooks the `httpx` client the target's model client uses.
[Fault injection](fault-injection.md) lists every fault.

| key | type | default | what it is |
|---|---|---|---|
| `fault` | a fault's name | `"none"` | which fault to inject; an unknown name is refused when the sweep is planned |
| `rate` | number from 0 to 1 | `1.0` | the share of eligible calls that get the fault |
| `steps` | list of step names | every step | inject only inside these steps |

Like `[declare]`, it is not part of the sweep's identity: a faulted run and a clean one paired with
it share their seeds.

## `[modal]`

How a sweep on Modal runs. A spec that holds this table runs there unless `--backend` says
otherwise, and `poisson-prove where modal` writes it. Every key is optional; the command line's
`--concurrency`, `--infra-retries`, `--max-cost`, `--est-seconds`, `--app-name`, `--batch-size`,
`--episode-timeout` and `--max-rollouts` override it for one run. A number that is not finite
(`nan`, `inf`) is refused.
[Backends](backends.md#modal) says what a Modal sweep needs.

| key | type | default | what it is |
|---|---|---|---|
| `concurrency` | integer | `16` | containers at once |
| `batch_size` | integer | `64` | episodes per call to a container |
| `episode_timeout` | seconds, or none | `300` | the limit on one episode inside a container |
| `infra_retries` | integer | `2` | retries of a batch that failed for an infrastructure reason |
| `max_rollouts` | integer, or none | no limit | stop after this many and leave the run partial |
| `max_cost` | dollars, or none | no cap | refuse before anything starts when the estimate is above it, or when there is no estimate to hold against it. It holds the compute estimate, plus your agent's calls when `[cost]` declares them; without `[cost]` the plan says `compute only` beside it |
| `est_seconds_per_episode` | seconds, or none | no estimate | the time one episode takes, for the cost estimate |
| `app_name` | string | `"poisson-prove"` | the Modal app's name |
| `secrets` | list of names | none | Modal secrets mounted on the function, by name; Prove never reads their values |

## `[modal.<image>]`

The container image, a table under `[modal]`. The section named `image`, `[modal.image]`, is used
unless `--image SECTION` names another, so one spec can hold several images. A value of another
type than its key takes is refused when the sweep is planned: `pip = "openai"` is, and
`pip = ["openai"]` is the list it takes.

| key | type | default | what it is |
|---|---|---|---|
| `python` | version string | `"3.11"` | the image's Python |
| `pip` | list of requirements | none | packages to install, your agent's dependencies among them |
| `apt` | list of packages | none | system packages |
| `dockerfile` | path | none | build from this Dockerfile instead |
| `local_packages` | list of package names | none | local packages shipped into the image (Prove itself always is), looked for in the spec's folder first; `dockerfile` excludes `pip` and `apt` |
| `gpu` | a GPU type, or none | no GPU | the GPU to attach, such as `"A10G"` |

## `[cloud]`

How a sweep on your own cloud account runs: the cluster Prove starts there and stops when the
sweep ends. `poisson-prove where cloud` writes this table, and a spec that holds it runs there
unless `--backend` says otherwise. The first eight keys are required: there is no default for a
cap or a cluster. [Backends](backends.md#your-cloud-account) says what it needs.

| key | type | default | what it is |
|---|---|---|---|
| `provider` | `"aws"` | no default, required | the cloud (Google Cloud and Azure are refused as not yet supported) |
| `region` | string | no default, required | where the nodes start, from Prove's price table |
| `machine_type` | string | no default, required | the nodes' machine type, from Prove's price table |
| `nodes` | integer | no default, required | how many nodes Prove starts |
| `ledger` | path | no default, required | the spend ledger, checked before the run starts and written as it goes; the launcher's log goes beside it (`cloud-ledger.launcher.log` for `cloud-ledger.jsonl`), and can be deleted between sweeps |
| `stop_cost` | dollars | no default, required | the spend at which the job is stopped |
| `max_cost` | dollars, at least `stop_cost` | no default, required | the estimate above which the sweep is refused before it starts: the ledger so far plus this run's compute estimate, plus your agent's calls when `[cost]` declares them; without `[cost]` the plan says `compute only` beside it |
| `est_seconds_per_episode` | seconds | no default, required | the time one episode takes, for the estimate |
| `max_vcpus` | integer | `nodes` × the machine's vCPUs | the ceiling: a plan whose nodes need more is refused |
| `slots_per_node` | integer | the machine's vCPUs ÷ `func_cpu` | episodes run at once on a node |
| `image` | string | `python:3.<this machine's minor>` | the container the rollouts run in; its Python must be this machine's |
| `idle_minutes` | minutes, 2 to 60 | `5` | billed idle time in the estimate, and the nodes' own idle stop |
| `boot_minutes` | minutes | `5.0` | billed time to boot the cluster, in the estimate |
| `usd_per_node_hour` | dollars | Prove's price table | the price of a node for an hour, given with `price_asof` |
| `price_asof` | string | Prove's price table | where and when that price was read, given with `usd_per_node_hour` |
| `disk_gb` | integer, 10 to 2,000 | `20` | each node's disk, to which the cluster software adds the machine's RAM; priced at that size |
| `packages` | list of package names | none | local packages shipped to the workers, beside Prove itself; each is a package folder, so a single `.py` file goes into a folder with an `__init__.py` first |
| `func_cpu` | integer | `1` | CPUs per worker |
| `func_ram` | gigabytes | `4` | memory per worker |
| `batch_size` | integer | `256` | episodes per worker call |
| `episode_timeout` | seconds, or none | no limit | the limit on one episode |
| `infra_retries` | integer | `2` | retries of a batch that failed for an infrastructure reason |
| `max_rollouts` | integer, or none | no limit | stop after this many and leave the run partial |
| `pass_env` | list of variable names | none | environment variables sent from this machine to each worker, such as a provider's key. Prove records the names and writes the values nowhere itself; what your agent returns or puts in an error is kept in the run, and what it prints in the launcher's log beside the ledger and in the cluster software's own history on this machine. A name that is not set here is refused |
| `rehearsal` | `"run"`, `"compare"` or `"off"` | `"run"` | what Prove does with the first rollout once the sweep is confirmed and before a node starts |

`stop_cost` holds while the nodes start as it does while the job runs: a sweep whose spend reaches it
then is stopped there, with no rollout run, and can be resumed once the stop is raised.

### The price table

Prove carries a dated table of AWS prices, as it carries Modal's, so a spec needs no price. Each
figure is dollars for one node for one hour: the on-demand price of the machine, plus its public
IPv4 address, plus its disk at the size the cluster software boots it with `disk_gb` unset, 20 GB
plus the machine's RAM (a gp3 volume with 4,000 IOPS and 1,000 MiB/s). They were read from AWS's
price list, which needs no account, on 2026-11-09; the `m7i.2xlarge` row for `us-east-2` was
first read on 2026-11-06 and keeps that date. The plan names the date of the row it uses and the
disk size it priced.

| machine type | vCPUs | disk | `us-east-1` | `us-east-2` | `us-west-2` | `eu-west-1` | `eu-central-1` |
|---|---|---|---|---|---|---|---|
| `m7i.large` | 2 | 28 GB | $0.1637 | $0.1637 | $0.1637 | $0.1810 | $0.1947 |
| `m7i.xlarge` | 4 | 36 GB | $0.2653 | $0.2653 | $0.2653 | $0.2943 | $0.3165 |
| `m7i.2xlarge` | 8 | 52 GB | $0.4687 | $0.4687 | $0.4687 | $0.5209 | $0.5601 |
| `m7i.4xlarge` | 16 | 84 GB | $0.8754 | $0.8754 | $0.8754 | $0.9742 | $1.0472 |
| `m7i.8xlarge` | 32 | 148 GB | $1.6888 | $1.6888 | $1.6888 | $1.8807 | $2.0216 |
| `m7i.16xlarge` | 64 | 276 GB | $3.3156 | $3.3156 | $3.3156 | $3.6937 | $3.9703 |

When the spec sets `disk_gb`, each node boots `disk_gb` plus its RAM (never less than 20 GB), and
the plan prices the disk at that size at the same rates: `disk_gb = 500` on `m7i.2xlarge` in
`us-east-2` is a 532 GB disk and $0.5213 a node-hour. Prove gives the cluster software the disk on
every sweep, 20 when the spec leaves `disk_gb` unset, since the software keeps its settings on
your account from one sweep to the next: a `disk_gb` an earlier sweep set is not kept.

A region or a machine type outside the table is refused, naming the ones the table has, unless
the spec gives `usd_per_node_hour` and `price_asof` together. The estimate is compute only: what
your agent spends at its model provider is on that provider's bill, and the plan prices it only
when [`[cost]`](#cost) declares it.

### A 0.2 spec's `[burla]` table

`[burla]` is now `[cloud]`, and Prove starts and stops the cluster itself. A spec that still
holds a `[burla]` table is refused, whichever backend it is swept on, naming the move:

<!-- docs-check: run -->
~~~bash
poisson-prove init --example --out old.toml
printf '\n[burla]\nhead_url = "http://127.0.0.1:5001"\n' >> old.toml
~~~

<!-- docs-check: run -->
~~~console
$ poisson-prove sweep old.toml --dry-run  # exits 1
error: old.toml, line 30: [burla] is now [cloud]; rename the table, delete head_url, and add provider and region (Prove now starts the cluster on your cloud account and stops it after)
  next: poisson-prove where cloud --spec old.toml
~~~

`poisson-prove where cloud --spec old.toml` makes the move in place: it renames the table, keeps
every key that carries over, deletes `head_url` (Prove runs the coordinator now) and adds `provider` and
`region`. [Its page](commands/where.md) shows it.

## The mistakes it refuses

Every mistake is refused with exit 1 before anything runs, naming what to fix. Here is a
misspelt key, made by renaming `t_unit` in the example spec:

<!-- docs-check: run -->
~~~bash
poisson-prove init --example --out good.toml
sed 's/^t_unit =/t_units =/' good.toml > typo.toml
~~~

<!-- docs-check: run -->
~~~console
$ poisson-prove sweep typo.toml --dry-run  # exits 1
error: typo.toml, line 10: "t_units" is not a key or table a sweep spec has; the nearest known key is "t_unit"
~~~

The others, each in one line: a required key missing (`target_id`, `t_unit`, `replicates`); no
`[axes.<name>]` table; an axis without `type` or `values`, or with a type other than the two; an
unknown key inside any table; a value of the wrong type or out of range (`replicates = 0`, a
`[chaos]` `rate` of 2); a `[capture]` table without `max_observation_bytes`; a `target` that is not
`module:function`, cannot be imported, or cannot be called with `(cfg, seed)`; and a design too small
to detect the change you accept, which names the replicates it needs.
