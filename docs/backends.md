# Backends

A backend is where a sweep's rollouts run. There are three: this machine (`local`), parallel
containers on Modal (`modal`), or a cluster in your cloud account (`cloud`), which Prove starts
and stops. Whichever runs them, the episodes land in the same local store, as the same rows, and
every other command reads them the same way. The plan always says where the sweep will run and
what it will cost before anything starts.

<!-- docs-check: setup quickstart -->

## Choosing where a sweep runs

A spec says where its sweeps run by the table it holds: a `[cloud]` table means your cloud
account, a `[modal]` table means Modal, and neither means this machine. `poisson-prove sweep` runs
there. `poisson-prove where` says which it is and whether it is ready:

<!-- docs-check: run -->
```console
$ poisson-prove where
where  this machine
  next: poisson-prove sweep
```

`poisson-prove where local`, `poisson-prove where modal` and `poisson-prove where cloud` change it,
by writing the table into `./prove.toml` or taking it out. [Its page](commands/where.md) has the
options. `poisson-prove init` asks the same question when it writes a spec in a terminal, and the
terminal app has a page for it, behind `w`.

`--backend` on `sweep` overrides the spec for one run. A spec that holds both tables does not say
where it runs, so a sweep of it with no `--backend` is refused, with exit 1, before anything
starts.

## Local

`--backend local` runs every rollout in Prove's own process, one after another, on this machine.
It is where a spec with neither table runs. It needs nothing beyond `pip install poisson-prove`,
and this machine adds nothing to what a sweep costs. What your agent itself spends, the plan
prices only when the spec declares it: with no `[cost]` table the plan reads `your agent's own
calls are not priced (prove.toml declares no [cost]); this machine adds nothing`, and with one it
multiplies the declared figure by the rollouts ([The sweep spec](sweep-spec.md#cost)). The
example's spec declares that a rollout costs nothing, so its plan, below, reads `$0`.

One after another means that a sweep takes as long as all its rollouts together: 200 calls of 3
seconds are about 10 minutes. The plan says so on its `order` line, and the counter gives the time
left (`46/200 · about 7 min 42 s left`), worked out from the rollouts that have ended.

`--episode-timeout S` limits one episode to `S` seconds: each episode then runs in a child process,
and one past the limit is stopped and stored with no outcome, as an error of kind `episode_timeout`, with
the trace it had so far. Without it an episode that hangs holds up the sweep. `nan` and `inf` are
no limit, so either is refused when the sweep is planned.

A rollout that raises is stored as an errored episode either way, and the sweep goes on. So is one
whose `meta` cannot be stored as JSON (a `datetime`, a set, an object of your own), here and on
every other backend: the episode's error names the key, and `inspect --event MetaNotSerializable`
finds it. Text that is not valid Unicode, such as half of an emoji or a file name that was not UTF-8,
costs only its own episode too: an error that holds it is stored with the character written out, as
`\udcff`, and an outcome that holds it is stored as an error of kind `UnicodeEncodeError` that says
so. In `meta` such text is stored as it is, except in `case_id`, where the episode is an error of kind
`MetaNotSerializable`.

<!-- docs-check: run -->
```console
$ poisson-prove sweep --dry-run --episode-timeout 30
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on local, $0
…
```

## Modal

`--backend modal` runs the rollouts in parallel containers on [Modal](https://modal.com), on your
own account: Prove builds the image, sends the episodes in batches, retries a batch that fails for
an infrastructure reason, and writes the rows to your local store as they come back. It needs the
`modal` extra and a Modal account set up on this machine (`modal setup` signs you in):

<!-- docs-check: run -->
```bash
pip install "poisson-prove[modal]"
```

The `[modal]` table of the spec says how it runs, and a `[modal.image]` table what the containers
hold: the Python, the packages your agent needs (`pip`), system packages (`apt`), or a
`dockerfile`. Your rollout's module is imported inside the container, not on this machine. What
is checked here is only that its package is found: for `--target pkg.agent:rollout` the plan
imports `pkg/__init__.py` to find `pkg.agent`, in a process of its own, with the network blocked
and a 30-second limit, and with nothing it prints shown, as `--dry-run` imports a local target.
That holds for a sweep as for its dry run. Whatever that import raises, the sweep is refused as a
local target's import is (exit 1, reason `target`, in the same words, with the traceback in the
errors log); so is an import that tries to connect, runs past the limit, or ends its process
(`sys.exit`, `os._exit`). An `ImportError` there is taken as the package not being installed here
and is left to the container. A top-level module (`--target agent:rollout`) is only looked for
here, never imported, so an error at its import shows only in the container, as errored rollouts.
Keys your agent
needs reach it as Modal secrets, named in `secrets`: Prove mounts them by name and never reads
their values. Every key of both tables is on [The sweep spec](sweep-spec.md#modal).

<!-- docs-check: run -->
```toml
[modal]
concurrency = 32
est_seconds_per_episode = 4.0
max_cost = 5.0
secrets = ["openai"]

[modal.image]
python = "3.11"
pip = ["openai>=2.20"]
```

This machine and the containers must run the same version of Prove. Prove sends this machine's
copy of itself to the container, so they do unless the image installs a `poisson-prove` of its own
(in its Dockerfile, or under `pip` in `[modal.image]`) that the container imports first. Each
batch carries this machine's version, and a container at another version refuses it: the sweep
ends with one `error:` line that names both versions and says to take `poisson-prove` out of the
image or pin it to this machine's version (exit 3; no conversation is stored, and nothing is tried
again). A container older than 0.7.2 does not report its version, and the line says so. Before
0.7.2 such a container answered each batch with a traceback, stored as an errored conversation
for every one in the batch, for example `capture payload has unknown field(s)` under a
`[capture]` table with `max_observation_bytes = "none"`.

A Modal sweep first checks that this machine is signed in to Modal. The check asks Modal's own
client whether a sign-in is there; it does not read the token and never shows it. A machine that
is not signed in is refused before anything starts, with the one command that fixes it:

<!-- docs-check: skip: needs the modal extra, on a machine not yet signed in to Modal -->
```console
$ poisson-prove where modal --yes
where  Modal; this machine is not signed in
  wrote  [modal] into prove.toml
  next: modal setup
$ poisson-prove sweep --dry-run  # exits 1
error: this machine is not signed in to Modal
  next: modal setup
```

The plan prints the cost estimate: Modal's compute for the containers, from Modal's prices of
2026-09-03, which Prove carries and names on every plan. It covers compute only, not model tokens:
what your agent spends at its model provider is on that provider's bill. Without
`est_seconds_per_episode` there is no estimate and the plan says so. The agent's part follows the
compute part on the same line. With no `[cost]` table it is `· your agent's own calls are not
priced (prove.toml declares no [cost])`. With a figure declared it is `+ ~$2.79 of your agent's
own calls (1,746 rollouts at $0.0016 each, declared in prove.toml)`, then `= ` and the sum when
the compute part is a figure. The example's spec declares that a rollout costs nothing, which
the line below says.

With `max_cost` (or `--max-cost`) a sweep whose estimate is above it is refused before anything
starts, and so is one with a cap and no estimate to hold against it. The cap holds everything the
plan priced: the compute estimate, plus your agent's calls when `[cost]` declares them, and the
refusal names each part. With no `[cost]` it holds compute alone, as it always did, and the cost
line says so beside the cap: `cap $3.00 (compute only)`.

<!-- docs-check: skip: needs a Modal sign-in on this machine -->
```console
$ poisson-prove sweep --backend modal --dry-run
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on modal, unknown (no estimate; Modal's 2026-09-03 prices, which cover compute, not model tokens) · your agent's own calls: $0 (prove.toml declares that a rollout costs nothing)
…
  Cost: unknown (no estimate; Modal's 2026-09-03 prices, which cover compute, not model tokens) · your agent's own calls: $0 (prove.toml declares that a rollout costs nothing)
…
```

Episodes that hit an infrastructure failure after their retries are recorded as such, apart from
your agent's own errors. When no rollout of the first batch to come back has an outcome, the sweep
stops there, with exit 3, and does not pay for the rest. A sweep stopped part way by
`--max-rollouts` or Ctrl-C is resumed with `sweep --resume`, as a local one is. `--max-rollouts N`
runs `N` rollouts and no more, here and on a cloud account: the last batch is cut to what is left
of `N`, and the plan prices `N` rollouts. When a run stopped with every rollout stored, a resume, here
and on a cloud account, starts nothing there: this machine marks the run complete.

A number in the `[modal]` table, or given for it on the command line, must be finite: `max_cost`,
`est_seconds_per_episode` and `episode_timeout` set to `nan` or `inf` are refused when the sweep
is planned, as the `[cloud]` table's are. A cap that is not a number could not refuse anything.

## Your cloud account

`--backend cloud` runs the rollouts on a cluster in your own cloud account. Prove starts the nodes,
runs the sweep on them, and stops them when the sweep ends, however it ends: done, failed, stopped
early, or interrupted. This release offers AWS. Google Cloud and Azure are shown as not yet
supported, and a spec that names one is refused. It is not available on Windows: there a cloud
sweep is refused before anything else, whether `--backend` or the spec chooses the cloud.

<!-- docs-check: skip: needs your own AWS account -->
```bash
pip install "poisson-prove[cloud]"
aws login
```

The extra installs the cluster software Prove uses, pinned to exactly one version, and
`botocore[crt]>=1.42.39`, which a sign-in made by `aws login` needs. The AWS CLI is not a Python
package: install it yourself, and Prove names it when it is missing.

The `[cloud]` and `[all]` extras cannot share an environment with `poisson-labs` today: the
cluster software they pin requires `requests==2.32.4`, below the version `poisson-labs` needs.
Install them in an environment of their own.

`poisson-prove where cloud` writes the `[cloud]` table and checks that this machine is ready.
The plan then names the account (masked to its first and last four digits), the nodes and what
they cost, and who carries your code:

<!-- docs-check: skip: needs your own AWS account -->
```console
$ poisson-prove sweep --dry-run
plan  1,746 rollouts of mock-agent: 9 cells x 194 replicates on your AWS account, ~$0.45 this run (4 × m7i.2xlarge at $0.4687/node-hour, Prove's AWS prices for us-east-2 of 2026-11-06, each node's disk priced at 52 GB) · ledger cloud-ledger.jsonl $0 so far · stop $2.00 · cap $3.00 · your agent's own calls: $0 (prove.toml declares that a rollout costs nothing)
…
  Backend: cloud · AWS · target: mock-agent · t_unit: tool_calls
  Account: AWS 1234…9012, signed in with the AWS CLI
  Cluster: Prove starts 4 × m7i.2xlarge in us-east-2 (8 vCPU each, 32 in all, ceiling 32) running python:3.11, and stops them when the sweep ends · 8 slots each · 32 at once · if this machine stops first, the nodes stop themselves within 5 min · this machine is kept from idle sleep while they run
…
  Environment: none · a worker gets none of this machine's variables; name the ones your agent needs in [cloud] pass_env
  Traffic: your code, its inputs and its results go between this machine and the nodes through Burla's relay (the cluster software Prove uses); the store stays on this machine
  Cost: ~$0.45 this run (4 × m7i.2xlarge at $0.4687/node-hour, Prove's AWS prices for us-east-2 of 2026-11-06, each node's disk priced at 52 GB) · ledger cloud-ledger.jsonl $0 so far · stop $2.00 · cap $3.00 · your agent's own calls: $0 (prove.toml declares that a rollout costs nothing)
…
  next: poisson-prove sweep
```

The mock agent calls no model. [An agent that calls a live model](#an-agent-that-calls-a-live-model)
has what yours needs beside this.

### The table

These keys are required: `provider`, `region`, `machine_type`, `nodes`, `ledger` (a JSON-lines
file of what has been spent, checked before anything starts and written as the job goes),
`stop_cost` (the spend at which Prove stops the job itself), `max_cost` (the estimate above which
the sweep is refused) and `est_seconds_per_episode`. `max_cost` holds the ledger so far and this
run's compute estimate, plus your agent's calls when the spec declares them under `[cost]`; with
no `[cost]` the cost line says `compute only` beside the cap and that your agent's own calls are
not priced. `stop_cost` and the ledger are compute only either way: Prove cannot see your agent's
spend as it happens. The price comes from Prove's own AWS price
table unless `usd_per_node_hour` and `price_asof` are given together.
[The sweep spec](sweep-spec.md#cloud) has the optional keys and the price table.

A sweep writes a second file beside the ledger: the launcher's log, the ledger's name with its last
suffix changed to `.launcher.log`, so `cloud-ledger.launcher.log` beside `cloud-ledger.jsonl`. It
holds what the cluster software printed while the jobs ran. Prove only adds to it, and you can
delete it between sweeps. Two ledgers whose names differ only after the last dot share one log.

This is the table `poisson-prove where cloud --yes` writes:

<!-- docs-check: run -->
```toml
[cloud]
provider = "aws"
region = "us-east-2"
machine_type = "m7i.2xlarge"
nodes = 4
max_vcpus = 32
ledger = "cloud-ledger.jsonl"
stop_cost = 2.0
max_cost = 3.0
est_seconds_per_episode = 1.0
```

### An agent that calls a live model

From 0.8.0 an agent that calls a model can run here. Its sweep file says three things the mock
agent's does not: the package folder your agent's code is in, the name of the variable that holds its
key, and what one rollout costs at your provider.

<!-- docs-check: run -->
```toml
[cloud]
provider = "aws"
region = "us-east-2"
machine_type = "m7i.2xlarge"
nodes = 1
ledger = "cloud-ledger.jsonl"
stop_cost = 2.0
max_cost = 3.0
est_seconds_per_episode = 20.0
packages = ["my_agent"]
pass_env = ["OPENAI_API_KEY"]

[cost]
usd_per_rollout = 0.002
basis = "ten conversations, measured 2026-12-30"
```

`est_seconds_per_episode` is how long one of your conversations takes, and the compute estimate rests
on it. Set the key in the shell you sweep from, then read the plan, which calls nothing. Its
`Environment:` line names what is sent and what your code reads that is not, its `Bundle:` line the
files that go, and its `Cost:` line both prices:

<!-- docs-check: skip: needs your own AWS account -->
```console
$ poisson-prove sweep --dry-run
…
  Cluster: Prove starts 1 × m7i.2xlarge in us-east-2 (8 vCPU each, 8 in all, ceiling 8) running python:3.11, and stops them when the sweep ends · 8 slots each · 8 at once · if this machine stops first, the nodes stop themselves within 5 min · this machine is kept from idle sleep while they run
…
  Environment: OPENAI_API_KEY · sent to each worker; Prove records the names, not the values · your agent's code also reads SUPPORT_MODEL, which Prove will not send
…
  Cost: ~$0.74 this run (1 × m7i.2xlarge at $0.4687/node-hour, Prove's AWS prices for us-east-2 of 2026-11-06, each node's disk priced at 52 GB) · ledger cloud-ledger.jsonl $0 so far · stop $2.00 · cap $3.00 + ~$0.80 of your agent's own calls (400 rollouts and up to 2 rehearsal calls at $0.002 each, declared in prove.toml: ten conversations, measured 2026-12-30) = ~$1.55
…
  next: poisson-prove sweep
```

The `Cluster:` line says how many rollouts run at once. When that is more than your provider's rate
limit takes, lower `nodes` or `slots_per_node`.

The plan's `Traffic:` line is the one shown above with `the variables it is passed` added to what goes
between this machine and the nodes.

Once you confirm the sweep, and before a node starts, Prove calls your agent once on this machine, with
the real key, and prints what it gave:

<!-- docs-check: skip: needs your own AWS account -->
```console
rehearsed  job 0 ran as a worker would run it: outcome resolved · 1 call, not stored
```

Read the outcome on that line. An agent that catches a failed call and returns an outcome such as
`api_error` goes on, and so would every rollout after it. A call that raises the same error here and as
a worker goes on too, and the sweep stops after its first batch when nothing in it had an outcome. A
variable `pass_env` names that is not set here, or is set to nothing, is refused by the plan. What can
read the key, and what else the rehearsal does not catch, is under the next heading; who carries the
key is under [What leaves this machine](#what-leaves-this-machine).

### What is checked before anything starts

Before a cloud sweep starts anything Prove checks, in this order: the extra, the AWS CLI, that
this machine is signed in (a read-only `aws sts get-caller-identity`), the region and machine type
against its price table, the image's Python against this machine's, the vCPU ceiling and the
account's vCPU quota. Each refusal is one `error:` line with the one command that fixes it, and
every install line Prove prints for this backend is `pip install "poisson-prove[cloud]"`. The
sign-in check reads which AWS profile is active from `AWS_PROFILE` (or `AWS_DEFAULT_PROFILE`) and
`AWS_CONFIG_FILE`, to name `aws sso login` for an SSO profile; it never reads a credential.
Prove stores no cloud secret and asks for none: it reaches your account only through the AWS
CLI's own sign-in on this machine. An account's spend limit with its early controls on (such as
"Stop new resource launches") can stop new launches after a heavy day of sweeps; Prove then says
that a policy on the account, such as a spend limit, does not allow starting instances.

A key your agent needs is named in the sweep spec: `pass_env = ["OPENAI_API_KEY"]` under `[cloud]`.
Prove reads the value from this machine's environment and sends it to each worker with your code. It
records the name in the run, and writes the value nowhere itself. On a worker, your agent, its
packages and any program they start can read it. An agent that returns its key or puts it in an
error's text puts it in the run. One that prints it puts it in the launcher's log beside the ledger
and in the cluster software's own history on this machine. In what Prove prints of the plan's import
and the rehearsal, a passed value of eight characters or more is replaced by its name; a variable
you did not pass is not. Naming `AWS_SECRET_ACCESS_KEY` gives your agent, on every node, whatever
that credential may do in your account.

In a trial on AWS, no file on the disk of a worker's container held a passed value while the agent
ran.

The plan also builds the bundle a worker would get and imports your rollout from it the way a worker
would: in an interpreter of its own, with the unpacked bundle and this environment's installed
packages on its path, an environment that holds only the variables `pass_env` names, and connections
that leave this machine refused. It checks a call with `(cfg, seed)` fits the rollout and does not
call it, so a dry run, a refused sweep and a sweep declined at its question call nothing. A module
the bundle lacks, an import that needs a variable `pass_env` does not name, and an import that tries
to connect are refused there (exit 1, reason `target`).

The plan also reads the code of your target's module and of the local modules it imports, without
running it. A local package one of them imports and the bundle lacks is refused. A variable the code
reads by name and `pass_env` does not list is named on the plan's `Environment:` line. The plan does
not show a variable that an installed package reads, one your code reads through another name for
`os.environ` or by a name built as it runs, or a module imported by a string. A block under
`if TYPE_CHECKING:` never runs, so what it imports or reads does not count.

The bundle carries package folders. An agent kept in a single `.py` file, or in a few beside each
other, cannot go as it is: put the files in one folder with an `__init__.py`, import them by the
folder's name (`my_agent.support_bot`), and list the folder in `packages`. A plan that needs a
single file is refused and names it (exit 1).

A sweep without `--dry-run` imports the target's module once before that check, in Prove's own
process, as a sweep on this machine does: with this machine's environment and with the network
open. Code the module runs when it is imported has run there before the check in a worker's
view, the cap, the power check and the question. Under `--dry-run` that first import has the
network blocked too.

Once the sweep is confirmed, and before a node is started or the ledger written, Prove rehearses it:
it runs the first rollout on this machine as a worker would, with the bundle and the variables
`pass_env` names. If that gives an Episode the sweep goes on, whatever the outcome is, and one line
says what it was. If it raises an error or passes its episode timeout, Prove runs it once more as
this machine would. The same kind of error in both, or a timeout in both, goes on; an Episode or
another kind of error here is refused (exit 1), and both are printed. The sweep is refused the same
way when a call cannot be made or ends the code that makes it (a `sys.exit` without an episode
timeout), when the process running it ends without a reply, and when a call runs past 600 seconds.

`rehearsal` under `[cloud]` changes this. `"run"` is the default, as above. `"compare"` always runs
the first rollout in both views and refuses any difference between the two results but their times,
so it suits an agent that gives the same result every time. `"off"` runs nothing first: a missing
key or file then shows in the first batch, on nodes you pay for.

`"run"` does not catch everything `"compare"` does. An agent that needs a key, a file or a module
and carries on without it passes: one that turns the failure into an ordinary outcome, that uses a
default, or whose installed packages do. So does one that fails here and there with the same kind of
error for two different reasons. Read the outcome on the `rehearsed` line before you leave a long
sweep.

The rehearsal's calls are real calls of your rollout, and are not stored. The plan prices them at
the most they can be, two, when `[cost]` declares a price, and `max_cost` holds them; without
`[cost]` the `Cost:` line names them. A finished run's cost, in `runs` and in the sweep's own
document, counts its rollouts and not these calls. A `sweep --resume` makes none once the run holds
a rollout with an outcome that a cloud worker made; before that, and for a run with a part made on
Modal, it is rehearsed again, before anything of the resume is written.

### What Prove starts and stops

A cloud sweep goes in this order. Prove starts the cluster software's coordinator on this machine.
It starts the nodes in your account and waits until they are ready. It runs the sweep. Then it
stops the nodes and the coordinator, and the result says how long the nodes were up and what the
ledger was charged. A sweep that stopped early, failed or was interrupted once its nodes had
started says so too, in the same `cluster` line, or the same `cluster` object with `--json`. Two
endings have no such line: a stop Prove could not confirm, and one left with a third Ctrl-C.

The stop does not take the cluster software's word alone. Once the coordinator has stopped, Prove
reads the instances the cluster software tagged as its nodes in the sweep's region, launched since
the sweep began (a read-only `aws ec2 describe-instances`). A node still running there, such as
one whose launch was on its way when an interrupt stopped the boot, is terminated with
`aws ec2 terminate-instances`, and one `note:` line names it. Prove then waits, up to 2 minutes,
until every node of the sweep is terminated, since a node still shutting down counts against the
account's vCPU quota and would refuse a sweep started right after. Those two calls are the only
ones Prove makes to your instances, and it terminates only instances launched while its own sweep
ran. A node of another cluster of the same software, launched in the same account and region while
a Prove sweep runs, would be ended as Prove's, because the cluster software tags every cluster's
nodes alike and names every cluster the same unless its environment gives it a name of its own;
Prove does refuse to start a sweep while another coordinator runs for your account, so only a
cluster started after the sweep began could meet this. The `stopped` line counts the nodes that
started.

The stop happens on every ending: the sweep is done, it failed, it stopped early (the spend
reached `stop_cost`, or no rollout of the first batch had an outcome), or it was interrupted.
`stop_cost` holds from the moment nodes are asked for: a start that reaches it, answering or not,
ends there with no rollout run, and the run is kept to resume. When the boot and idle allowances
alone reach it, no node is asked for. An interrupt is Ctrl-C, and on a cloud sweep SIGTERM and
SIGHUP too (a `kill`, a closed terminal): each stops the cluster, keeps what ran, and exits 130. A
second Ctrl-C while the cluster is stopping does not leave; Prove says so once. A third leaves at
once, and what is left is found later, as below. A signal that comes while a batch that came back
is being written waits until it is stored, and one that comes after the last batch changes
nothing: the sweep is done. A sweep started from Python on the main thread does the same for each
of the three signals whose handler is still Python's own (`SIG_DFL`, or for SIGINT the default
that raises `KeyboardInterrupt`), so a caller who installed none has the cluster stopped first, as
on the command line; it then raises the interrupt. That holds too for a sweep started while the
caller is handling a `KeyboardInterrupt` of its own. Python sets signal handlers on the main
thread only: a sweep started on another thread takes none, so there a SIGTERM ends the process at
once and the nodes stop themselves, and a Ctrl-C reaches the main thread, not the sweep. To stop
such a sweep, pass `cancel=` to `core.start`, which works from any thread. A handler the caller
installed stays in place for the sweep, as does one it installs for a signal while the sweep runs:
a Ctrl-C that such a handler turns into `KeyboardInterrupt` interrupts wherever it lands, the
cluster's stop included, and a signal it answers some other way does not stop the sweep. One
exception: while Prove starts one of the cluster software's processes, the three handlers are held
for that moment and put back when it has started; one signal that comes then is delivered to its
handler at that point, and a second in the same moment is only noted by Prove. A signal the
process was started ignoring stays ignored, as SIGINT is in a sweep a script starts in the
background (`poisson-prove sweep --yes &`); `stop_cost` and a `kill` stop that sweep as any other.

Prove never changes or stops a coordinator or nodes it did not start. When it finds either running
for your account, the sweep is refused before anything starts, exit 1. A `sweep --resume` refused at
its start, on a cloud account or on Modal, exits 1 too, and leaves the run and its log as they were.
So does one stopped with Ctrl-C before it asked for a machine, or before Modal was sent its first
rollout, exit 130. A cloud resume whose spend stop comes before any machine is asked for is not such
a refusal: it exits 3, as a new sweep does, and adds its lines to the run's log. A sweep that ends
before it asked for a machine is charged nothing: its line in the ledger closes at 0. Once one is
asked for, the line keeps the boot and the idle allowance in full, though the cloud may have
launched none, as when your account may not launch a node: the ledger reads high, never low. When
the cloud shows a node launched for the sweep, work started, and it exits 3 with the `cluster` line,
whether or not the cluster software listed it.

While the nodes run, this machine is kept from idle sleep. A closed lid still puts it to sleep.

### If this machine stops first

Two bounds hold when Prove cannot stop the nodes itself:

- Prove is killed or crashes, and the coordinator lives: the job ends, the nodes go idle, and they
  stop themselves after `idle_minutes`, 5 by default.
- The coordinator is gone too, the machine sleeps, or the network is lost: the nodes cannot reach
  the coordinator and shut themselves down after 3 minutes.

So the nodes stop themselves within `idle_minutes` or 3 minutes, whichever is longer, and the
plan's `Cluster` line names that bound. `idle_minutes` cannot be set below 2.

The next cloud sweep, or `poisson-prove where`, finds what was left: it stops any node still
listed, closes the run's ledger line if it is still open, with a charge that is an upper bound,
and says so in one `note:` line. It also reads the account's instances again for the last sweep,
from its start to its stop, and terminates any node of it still running, with its own `note:`. The
nodes are stopped before the ledger is read. When the ledger then cannot be read or written, the
`error:` line names the file and what is wrong with it: `where` exits 3, and a sweep is refused,
exit 1. Mend the file and run `poisson-prove where`, which closes the line if it is still open.
When Prove cannot confirm that the nodes stopped, it exits 3, says they may still be running, and
names `poisson-prove where` as the next command.

`where` looks for what was left only on the account its spec names. When the sweep's spec is not
`./prove.toml`, name it: `poisson-prove where --spec SPEC`, as the lines Prove prints here do.

What Prove started is recorded under `$XDG_STATE_HOME/poisson-prove/cloud/` (`~/.local/state` when
the variable is unset), beside the cluster software's log.

### What leaves this machine

The cluster software is Burla, and the extra pins it to the one version Prove runs
(`burla==1.8.4`). Burla's licence is not an open source licence: it is the Functional Source
License, which does not permit a competing use, and each version becomes Apache-2.0 two years
after it is made available. Prove's own licence, MIT, covers Prove and not the extra's packages;
the `NOTICE` file quotes Burla's terms. On a cloud sweep:

- Prove registers your cloud account with Burla's service by a proof that you own the account.
  There is no sign-in to that service, no password and no key.
- The first time an AWS account is used from this machine, or when another was used since, the
  cluster software also sends that service the name at the end of your AWS sign-in, the last part of
  its ARN, which can be your email address, and keeps what it gets back in a credentials file of its
  own, `burla_credentials.json`.
- Your code, its inputs and its results go between this machine and the nodes through Burla's
  relay. So do the variables `pass_env` names, with their values. The plan's `Traffic` line says the
  same before every cloud sweep.
- The coordinator on this machine fetches a licence key from that service when it starts.
- Prove turns the software's telemetry off, on this machine and on the nodes.

The nodes fetch their container image from Docker Hub and your packages from PyPI. Prove ships its
own code and your local packages to the workers as one bundle, and the plan names it with its
digest. A listed package is sent whole, but for caches and `.env` files. The plan's `Bundle:` line
names the `.env` files it left out and the first ten of the other files that are not Python, and
counts the rest. `sweep --dry-run --json` has them all, as `plan.cloud.bundle_other_files`: look
there for one that holds a key. A `.env` file is one named `.env` or starting `.env.`; a link that
leads to one, and a whole folder so named, are left out too. A link to any other file is sent as the
file it leads to, and a linked folder is not sent. The cluster software pins every distribution your
environment installed from an index and installs those pins on each node from the index: a Prove
installed from PyPI is reinstalled there at the same version, so a version that is not on PyPI
cannot be installed on the workers. An editable checkout of Prove is shipped in the bundle, not
installed. Either way the bundle goes first on each worker's path, so the code that runs your
rollouts is the Prove on this machine.

Some names cannot be passed, because they change how the worker itself runs: `PATH`, `HOME`,
`TMPDIR`, `TEMP`, `TMP`, `VIRTUAL_ENV`, `SSL_CERT_FILE`, `SSL_CERT_DIR`, `REQUESTS_CA_BUNDLE`,
`CURL_CA_BUNDLE`, `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY` in either case, and any
name starting `PYTHON`, `LD_`, `DYLD_`, `BURLA_`, `DISABLE_BURLA_` or `UV_`.

The store stays on this machine. Prove itself sends nothing to Poisson Labs or anyone else.

## Threads in a worker

A Modal container or a worker on a cloud node runs your rollout's BLAS, the linear algebra numpy
and SciPy call, on one thread. A run's workers share machines, and OpenBLAS, which numpy and SciPy
use on Linux and on macOS below numpy 2.0, otherwise starts a thread on every core in each worker.
If a worker's environment sets `OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS`, `MKL_NUM_THREADS` or
`BLIS_NUM_THREADS`, for example through your Dockerfile, Prove leaves that count alone. A local
sweep runs one episode at a time and sets no count.

## What a backend never changes

The rows. A sweep's seeds come from its run salt, not from where it ran, so a local run and a
Modal run of the same spec paired with `--pair-with` are compared episode by episode like any
other pair. The store is always on this machine.

What leaves the machine is up to the backend you choose. Locally, nothing but your agent's own
calls. On Modal, your rollout's code, the image you declare and each batch's conditions and seeds
go to your Modal account, and the rows come back. On your cloud account, Prove's bundle of your
code, the same inputs and the variables you pass go to the nodes through the cluster software's
relay: [What leaves this machine](#what-leaves-this-machine) says who carries them. Prove itself
sends nothing to Poisson Labs or anyone else.
