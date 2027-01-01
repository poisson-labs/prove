# Changelog

All notable changes to Poisson Prove are written here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/).

## 0.8.0 — 2027-01-01

### What can turn a build red

Read these before you upgrade a gate in CI or a script that runs `sweep`.

- **The first line of `check` and of `diff` can be longer.** It now opens with what the verdict alone
  does not say: that a success happened in neither run, how many episodes ended in neither a failure
  nor a success, and, for `diff`, which conditions have no outcome in a run. The `sentence` of `--json`
  is the same line. A script that reads the words after `passed` or `failed` there can miss them; one
  that reads the verdict's word, the exit code, or `verdict` and `passed` in `--json` is not affected.
- **An agent that takes one argument through its decorator is refused, exit 1**, by the sweep and its
  `--dry-run`, though the function under the decorator takes two. The dry run passed, and the sweep
  stored a run of `TypeError` alone.
- **`--pair-with` refuses, exit 1, before anything is spent, a run that holds other seeds than its salt
  gives**, as one another tool wrote can. Every rollout ran, and the `diff` it named next then refused
  the pair. The `next:` line is the sweep that can be compared with it. Two runs of such a tool still
  pair in `diff`.
- **Some input is now refused, or no longer is.** `report` of one run refuses, exit 1,
  `--event NAME:failure` for an outcome the run declares a success, and the other way round, as a
  comparison does. `inspect --where` with an unquoted word that no condition has ends exit 0 with
  `no rows`, where it was refused, exit 1. And `poisson_prove.stats` and `poisson_prove.attribution`
  refuse, with `ValueError`, a count or a p-value that is only a valid one once it is rounded, such as
  `Decimal("1.99999999999999999")` as a count or a `Fraction` just above 1 as a p-value, and a complex
  number.
- **A `sweep --resume` refused at its start exits 1 where it exited 3**, and leaves the run and its log
  as they were: when another process completed the run in the meantime, and on Modal when the image or
  the app's start is refused. It had added lines to the log, and could write the larger size it had
  been asked for.
- A cloud plan refuses a local package that one of your agent's helper modules imports and the
  bundle lacks. Before, only the target's own module was read. What is imported under
  `if TYPE_CHECKING:` does not count, in the target's own module too, where it did.
- The rehearsal's calls are counted by `[cost]` and held by `max_cost`, at the most they can be. A
  sweep whose cap had no room for two more rollouts is now refused. Without `[cost]`, the plan's
  `Cost:` line names the calls.
- `.env` files in a listed package are left out of what is sent to the nodes, and the plan names
  them. Before, they were sent. An agent that read its key from one names it in `pass_env`. A link
  that leads to such a file, and a whole folder named `.env` or starting `.env.`, are left out too.
- **`check` now fails, exit 4, when the matched pairs of a condition hold no answers in one of the
  runs.** The paired test reads only the replicates that have an outcome in both runs. Where each
  run's few answers fell on replicates that errored in the other run, it compared pairs that all
  ended in an outcome such as `api_error`, and `check` passed. `failed_for` holds `no_answers`, and
  the line counts the pairs: `1 condition with no answers among its matched pairs in either run (0 of
  98 answers; all 98 ended in api_error)`. In `--json` such an item of `no_answers` has a new key,
  `pairs`. It is rare: both runs must be nearly without answers.
- **A gate can turn green: a p-value that equals its level no longer counts as below it.** Rounding
  put some of them below, so a comparison could read `worse` or `safer`, and `check` fail, on a
  p-value of exactly 0.05: 2 failures of 4 against 0 of 12 read `safer`. Of the 28 tables of up to 40
  episodes a run whose p-value is exactly 0.05, four did and 24 read `too small to tell`; now all 28
  do. The flags, the verdict, the limits, the fault lines and an attribution all read a level this
  way. No gate that passed fails by it.

### Added

- An agent that calls a live model can run on a cloud account. `[cloud] pass_env` lists the
  environment variables, such as a provider's key, that Prove sends to each worker. Prove records
  the names in the run and never writes the values. A listed name that is not set on this machine is
  refused by the plan and the dry run. So are one set to nothing and one that changes how the worker
  itself runs, such as `PATH`. In what Prove prints of the import and the rehearsal, a passed value of
  eight characters or more is replaced by its name.
- `[cloud] rehearsal` says what Prove does with the first rollout before a node starts: `"run"` (the
  default), `"compare"` or `"off"`. One `rehearsed` line on stderr says what the first rollout gave,
  before the nodes start, and a run's manifest records the setting, `rehearsal` under
  `environment.cloud`, beside the names in `pass_env`.
- A cloud plan has an `Environment:` line: the variables Prove sends to a worker, and the ones your
  agent's own code reads that Prove will not send.
- A cloud plan's `Bundle:` line names the first ten files of your listed packages that are sent and
  are not Python, and counts the rest; `plan.cloud.bundle_other_files` of `sweep --dry-run --json` has
  them all.
- A cloud plan's `Traffic:` line says that the variables you pass go through Burla's relay too.
- The `plan.cloud` object of `sweep --json` has what those lines say: `pass_env`, `env_not_passed`,
  `rehearsal`, `rehearsal_calls` and `bundle_other_files`.
- A `sweep --dry-run` that passes ends with a `next:` line, the sweep to run as you typed it. Its
  document has the command in `next`, which was empty.
- `inspect --json` gives each episode's `meta`, all that the rollout kept there, its trace with it. The
  document grows with what your agent keeps, and can hold what your customers wrote, as the screen's
  `meta:` line can. Its `next` has the command of the `next:` line; it was empty.
- `inspect` says how to record an agent's steps, on a `steps` line, when an episode it prints has none.
- `core.episodes` takes `event=None`, for the episodes that errored, and the terminal app opens them for
  a condition whose every episode errored, each with its error. It opened an empty list of an outcome
  called `None`.

### Changed

- The first line of `check` and `diff` says what a comparison of failures leaves out. The verdict's word
  and the exit code are what they were.
  - How many episodes of each run ended in an outcome declared neither a failure nor a success: `ended
    in neither a failure nor a success: 0 of 600, then 577 of 600 (api_error)`. A gate on wrong
    answers passed, and read as good news, when the provider had refused nearly every call of the
    second run. It is said when the runs differ in it or it is more than half of one, where both
    declare a failure and a success. `report` and `serve` say it too, and the end of a sweep says its
    own run's when it is more than half.
  - That a declared success happened in neither run: `no episode of either run ended in ok, which is a
    success`. `no significant change` alone read as if all were well. `report` and `serve` say it too.
  - In `diff`, `report` and `serve`, which conditions have no outcome in a run, every episode having
    errored, as `check` says. `diff` said it lower down.
- The figures of `report` and `serve` paint an outcome declared neither a failure nor a success orange
  where it rose and blue where it fell, the dashboard's own colours, and a condition called `higher`
  or `lower` in the colour of that word, whichever way its share went. It was red where the share rose
  and green where it fell, though every word beside it says only `higher` and `lower`. The figures of
  runs that declare nothing all change colour. In a report of one run the share of such an outcome now
  runs from neutral to blue, where it ran to red.
- Before a node starts, a cloud sweep now runs the first rollout once, as a worker would run it, and
  goes on when that gives an Episode. It runs it a second time, as this machine would, only when the
  first gave an error or passed its episode timeout. Before, it always ran both and refused any
  difference between the two results, a live model's reply among them. `rehearsal = "compare"` keeps
  that check. The new default does not catch an agent that needs a key, a file or a module and
  carries on without it.
- A cloud sweep that is resumed is no longer rehearsed once its run holds a rollout with an outcome
  that a cloud worker made, unless a part of the run was made on Modal. Before, every resume called
  the first rollout left twice more.
- `import poisson_prove` loads its modules when a name is first asked for. The names are the same.
- Saved comparison ids change at this minor: an id hashes the tool's major and minor version, so the
  same comparison saved again under 0.8.0 gets a new id and stands beside the old one. Comparisons
  saved by 0.7.x stay readable.

### Fixed

What a sweep runs, and what it costs:

- A sweep runs your agent as its files are on disk. After an edit that kept a file's size, made in the
  same second as the version before it, or an older file put back with its old time, a sweep, a
  `--dry-run`, a `--try` or a cloud sweep's rehearsal could run the version before: Python took the
  compiled copy it had kept for the new file. The change was then compared with itself. Prove no longer
  reads or leaves a compiled copy of your own modules. Installed packages load as they did.
- A sweep paired with a run that a resume grew reads what that run holds. The power gate, `--ladder`
  and the run's page read the number it was started with, so a baseline of 120 replicates started as 3
  was refused as too small, and the ladder priced a new baseline you already had.
- `sweep --resume`, on Modal or a cloud account, of a run that holds every rollout and was only not
  marked complete, marks it complete on this machine, exit 0, as it does for a local run. It called the
  first rollout again, started machines and charged the ledger for them, with nothing left to run.
- A `sweep --resume`, on a cloud account or on Modal, of a run that another process has completed since
  it was planned is refused, exit 1, before your agent is called, a machine or an app is started or
  the ledger is written. On a cloud account it called the first rollout, started a machine and charged
  the ledger for it. Where the run is completed later than that, the sweep stops its machines and ends
  exit 3. In both cases the finished run's manifest and log stay as they were; the resume wrote its
  larger size and its own lines into them.
- Ctrl-C on a `sweep --resume`, on a cloud account before its first machine is asked for or on Modal
  before its first rollout is sent, exits 130 and leaves the run and its log as they were. It wrote the
  larger size the run had been asked for and three lines of log.
- A cloud sweep that ends before it asked for a machine closes its line in the spend ledger at 0. It was
  charged the boot and the idle allowance, which count against `max_cost`, though nothing was billed.
  Once a machine is asked for, the charge is what it was. A sweep whose spend stop comes before any
  machine says that none was asked for and nothing is charged.
- A cloud sweep and `poisson-prove where` no longer take an unrelated program for an earlier sweep
  because it has that sweep's process number. Before, both refused, with `another sweep is running`,
  until that program ended, and what the earlier sweep left was not stopped.
- A cloud sweep that could not confirm its nodes stopped no longer holds the account while the
  program it ran in is still open. Before, `poisson-prove where` and the next cloud sweep were
  refused, with `another sweep is running`, until that program ended.
- A second cloud sweep started in the same program as one that is still running, as two threads of a
  notebook or a server can, is refused, and so is `where` there: `another sweep is running on this
  AWS account in this same program`. Before, the second took the first for one that had ended,
  stopped its nodes and closed its line in the spend ledger.

What a comparison says:

- The flips the fragility names always change the word. The verdict and the fragility worked Fisher's
  p-value out in two ways that could disagree at the level, so 2 failures of 2 against 5 of 23 named
  one flip that changed nothing, then 17 where one was enough. Both now read one p-value, so the last
  digits of `p_min` under Fisher's test can differ from 0.7.7's, in `--json` too.
- A report of one run keeps the kind given with `--event NAME:success` or `--event NAME:failure`. It
  dropped the kind and painted a success toward red.
- Under `--method logrank_bh` a condition can be worse, and red, though its share fell, and the legend
  of `report` and `serve` had no red. It now shows each colour a condition is painted in, and the
  picture of one axis has a key, `better` and `worse`, or `lower` and `higher` for an outcome declared
  neither a failure nor a success.
- The `MDE` column of `report.md`, `receipt.html` and `serve`, the cells `serve` shows and the `cells:`
  lines of `diff --full` give the rise and the fall: `rise 0.105, fall: none detectable`. They said
  `none detectable` alone where only one of the two had no limit.
- The first screen of `serve` names each condition that got better, as it names each that got worse,
  so a `trade` gives both sides; `serve --json` has them as `summary.events[].better`. A fall is
  `a fall of 32.0 percentage points` and no longer `a fall of -32.0`. When no `--event` was given,
  the page says that the events are the failures and successes the runs declared; it said they were
  given. The method is said once, under the title.
- `diff --full`, `report.md`, `heatmap.svg`, `receipt.html` and the page of `serve` name the test as
  `diff` does, `(paired test on shared seeds (McNemar); flags by Benjamini-Hochberg, q 0.05 over 18
  tests)`. They held the functions' own names, `(aalen_johansen + mcnemar_bh, …)`. `headline` in
  `--json` is as it was.
- In an attribution, a candidate's row whose pairs are too few for the gate's level, whatever the
  change, has `naming_rise_note` and `naming_fall_note` `cannot be flagged`. They said `none
  detectable`, which is said of a level that can be reached, and by no change often enough.
- `poisson_prove.attribution.decide` takes counts in NumPy's unsigned types: a row's `delta` read
  214748364.4 where it was -0.4. The word was right.

What a command prints:

- `report` with its axes and one complete run in the store says what `diff` and plain `report` say, and
  its `next:` line is the sweep to pair with that run. It said that `previous` is the second newest
  run, and pointed at `runs`.
- `sweep` with no spec named, in a folder without a `prove.toml`, names the sweep specs of other names
  that are there, and its `next:` lines are your command on each. It offered only `init`.
- `--max-cost` refused on this machine for an agent with no declared price now gives the two lines to
  add to the sweep file: `[cost]` and `usd_per_rollout`.
- `inspect --where request=cancel` works without quotes inside it, as `report --fix` does. A value that
  reads as text and as a number, or as `true` or `false`, matches each that the run holds: `size="1"`
  found nothing where `size` is the number 1.
- `inspect` leaves out the lines `declared steps: none`, `gates never reached: none` and the like for a
  kind the run declared none of.
- What an agent wrote stays on its line in five more places: the outcomes the `inferred:` line leaves
  out, the ones a refusal lists after `Present:`, the plan's `outcomes` line, what the agent's file
  raised as it was imported, and the terminal app's list of episodes. A line break or a terminal code
  there is written as its escape. `--json` keeps the text as it is.
- Ctrl-C as `poisson-prove` starts gives the one line and exit 130 at the moments that still printed a
  traceback, and `--version` ends quietly. Once a command has written something, the line no longer
  says that nothing was written.
- A process's number is printed as digits alone, `process 91625`. From 1,000 up it was printed with
  a separator, `process 91,625`, which `kill` and `ps` do not take.
- The page on backends says what the cluster software sends of your AWS sign-in the first time an account
  is used, and the credentials file it keeps.

## 0.7.7 — 2026-12-30

### What can turn a build red

Read these before you upgrade a gate in CI.

- **`check` now fails, exit 4, when a condition it compares has no answers in one of the runs or in
  both, or when a condition only the second run has has none in that run.** An answer is an episode
  that ended in an outcome its run declares a failure or a success. When a provider refused every
  call and the agent ended each episode in an outcome such as `api_error`, declared neither, `check`
  passed and `diff` said `no significant change`. `failed_for` holds `no_answers`, `--fail-on` does
  not change it, and the line and `--json` give the run, the condition, the counts and the outcomes
  they ended in. It is read only for a run whose `[declare]` table names at least one failure and at
  least one success, one of them an outcome the gate reads. A gate on the undeclared outcome itself,
  `check --event api_error --fail-on higher`, is not failed by it, and a condition only the second
  run has passes as before when one of its episodes is an answer. If every episode of a condition is
  meant to end that way, as when a guardrail blocks every request of a case, declare that outcome a
  success and sweep both runs again. `poisson_prove.compare.check` does the same from Python.
- Four endings of a command exit 1 where they exited 3, because nothing ran: a store you may not
  enter, or one under such a folder, a store whose files you may not list, a `sweep --resume` on
  Modal or a cloud account that is refused at its start, and a faulted sweep on this machine whose
  agent has loaded no client library. Under `--json` such a sweep prints nothing on stdout, as every
  refused sweep that is not a dry run does but one the power gate refuses; it printed a `failed`
  document. From Python, `core.start` raises `core.Refusal` for the last two, where it raised
  `core.Stopped` for the resume and `ChaosError` for the fault.
  ([#136](https://github.com/poisson-labs/prove/issues/136),
  [#142](https://github.com/poisson-labs/prove/issues/142),
  [#178](https://github.com/poisson-labs/prove/issues/178))
- A cloud sweep that failed to start exits 3 where it could exit 1, when the cloud shows an instance
  launched for it that the cluster software does not list: it was billed. It prints the `cluster`
  line with what the ledger was charged, and the log of a resumed run says it was interrupted.
- `KMCurve.at` and `CIFCurve.at` raise `ValueError` for a time that is not a number. They gave the
  curve's last value. An infinite time still answers.
- A script that reads the printed text, or takes the first command in `next`, meets new lines: a plan
  for this machine has an `order` line, the counter has the time left beside it
  (`46/200 · about 7 min 42 s left`), the end of a sweep has an `outcomes` line and may have an
  `errors` line, and its first `next:` line is `inspect` when a condition has no answers. The first
  line of `diff` names such conditions before its counts, and so does the document's `sentence`.
  `inspect` prints a `meta:` line under an episode.

### Added

- `diff`, `report`, `serve`, the dashboard and the terminal app name the conditions with no answers
  beside the comparison's word, and `diff --json`, `check --json` and `report --json` list them as
  `no_answers`, a new and optional key. In a report of one run an item has no `run`. The word, the
  shares and the tests are unchanged.
- The end of a sweep counts its episodes by outcome, on an `outcomes` line, and a note says which
  conditions have no answers.
- A sweep that ends with a condition that has no answers now says first how to look at it:
  `next: poisson-prove inspect latest --event api_error --limit 3`, with what most of those episodes
  ended in, an outcome or an error's name. The line that pairs the next sweep with the run, or
  compares it, comes after. `sweep --json` gives the same commands in `next`.
- The end of a sweep names the errors behind the episodes with no outcome, on an `errors` line, with
  the condition and replicate when there is one alone, and the `inspect` command for the commonest.
  So does one stopped by `--max-rollouts` or from the terminal app. `inspect` with no `--event`
  lists the errors beside the events.
- The plan for a sweep on this machine says that one rollout runs at a time, on an `order` line, and
  the counter gives the time left, in the terminal app too.
- `inspect` prints what an episode kept in `meta`, cut at 500 characters.

### Changed

- The example in `examples/your-first-real-agent` and the pages call `gpt-6-luna`: OpenAI stops
  serving `gpt-4.1-mini` on 2027-01-14. An episode of the example keeps the model's answer, and the
  error's name when the call failed.
- The setup skill says what to return for an agent that answers in one call, for a provider that
  failed and for a model that takes no seed, and what declaring an outcome neither does to `check`.

### Fixed

- `report` and `serve` paint a declared success by its verdict: what got better is green and what got
  worse is red, as for a failure. A report of one run runs a success's share toward green. They were
  the other way round, so a success in a report you kept has the opposite colours. The words and the
  numbers beside them were right and have not changed.
- `report` and `serve` paint a condition the comparison calls `worse` red and one it calls `safer`
  green, whichever way its share moved. Under `--method logrank_bh`, which reads when each episode
  ended, a failure that came sooner in fewer episodes was called `worse` and painted green.
- An error is named by its class whatever its message holds. The name was read from the last line of
  the stored text, so a message of several lines could give a word of the message, or no name. A run
  you already have can show another name for such an error, and `inspect --event` takes the new one.
- A sweep resumed to its end in which every rollout errored names its own run in the `inspect`
  command. It said `latest`, which is another run when a newer one is complete.
- The name of an outcome or an error with a line break, or with a character a terminal acts on, is
  written as its escape in the lines `inspect` prints, and a `next:` line that holds one is one
  line, which bash and zsh read back as the name. `--json` and the store keep the name as it is.
- `mcnemar_test`, `one_sided_p`, `interval_rd`, `interval_rd_paired`, `mde_two_proportion` and
  `wilson` read each count as a plain number first. A count in a narrow NumPy type could wrap round:
  `mcnemar_test(np.uint8(2), 3)` gave a difference of 255.
- A resume refused at its start on Modal or a cloud account leaves the run and its log as they were.
  ([#142](https://github.com/poisson-labs/prove/issues/142))
- A store path that is a file is said to be one, and no sweep into it is offered.
  ([#177](https://github.com/poisson-labs/prove/issues/177))
- Ctrl-C says what is on disk: after `init` or `where` wrote the sweep file the line names it, and
  while the command is still loading it prints one line and exits 130, not a traceback.
- A faulted sweep with no client library loaded says why on the `error:` line, with what to do next.
  ([#136](https://github.com/poisson-labs/prove/issues/136))
- `inspect` printed a replay that could not run, `from your_module import rollout`, for a run that
  records no rollout to import, such as one that Tasks exported. It says there is none, and where
  the episode can be opened when the run holds that. The dashboard and the terminal app show none
  either.
- The example's page sent the reader to a line that `diff` does not print. It gives the command,
  `poisson-prove diff --event api_error`.
- The quickstart's second `init` carries `--runs-on local`: typed as it was shown, it asked a question
  the page does not show.
- A sweep file with the name of an option, typed after `--`, stays in the next command.
- An editable install's module keeps its state when the swept folder has a file of its name, and a
  package Modal's client imported to send is not lent to the next folder's agent.
- `chaos.injecting` raises its refusal also when the block ends in another error.

## 0.7.6 — 2026-12-29

### What can turn a build red

Read these before you upgrade a gate in CI.

- **A sweep with a fault that cannot be applied now stops, exit 3, in two cases where it could end
  complete, exit 0:** under `--episode-timeout`, and where `position()` is given an `attempt` below
  1 at a step the fault is meant for, also when your agent catches the error. The conversations it
  was meant for were stored as errors, as timed out, or as good ones with no fault in them.
- `poisson_prove.stats` and `poisson_prove.attribution` raise `ValueError` for a number that cannot
  be, where they returned an answer: a p-value outside 0 to 1, a time that is not finite, a count
  that is not a whole number, a sample of nobody, a level or a power outside its range. The range of
  a p-value is exact, so one that rounding left just above 1 is refused too. A candidate in an
  attribution can also read `too small to tell` where it read `no significant change`.
- An agent that imports a helper only another folder has is refused when one process sweeps both
  folders, as it is when its folder is swept alone. It ran on the other folder's helper.
- `--episode-timeout nan` and `inf`, and a value of the wrong type in `[modal.image]` or in
  `[cloud] packages`, such as `pip = "openai"`, are refused when the sweep is planned, exit 1. So
  are a batch size or a rollout limit that is not a whole number, and a timeout that is not a
  number, given from Python: `batch_size=4.0` ran before.
- `sweep --try` refuses, exit 1, a `meta` whose dictionary has a key that is not text, since a sweep
  does not store it. It exited 0.
- A script that reads the printed text, or a document's `sentence`, and not the keys of `--json`,
  meets other words: a count of one takes a singular (`in 1 condition`), `check` and `report` name
  the method as `diff` does, `diff` prints its `intervals` line only with `--full` and `check` does
  not print one, a run's number is quoted in a command (`inspect "#2"`), and a long axis value is
  printed whole.

Each is given in full below.

### Added

- `sweep --ladder` prints what the change you accept, a larger one and a smaller one would each take
  to catch: the replicates, the price of one sweep and of the whole comparison, and the command.
  Nothing is run. `sweep --ladder --json` carries the same as `ladder`, a new and optional key within
  `poisson-prove.sweep/1`.

### Changed

- A sweep starts faster. The plan's detection limits are worked out without importing
  `scipy.stats`, and for every base rate at once: on an Apple silicon Mac a dry run of the
  quickstart takes about 0.5 s where it took 1.5 s, and a refused design is answered about four
  times sooner. A finished sweep's baseline figure no longer imports it either. A count above
  5,000 replicates a side is worked out as before; a design that passes Fisher's test is also
  checked at larger counts than its own, so one of 5,000 a side imports it still. No limit changes.
  ([#185](https://github.com/poisson-labs/prove/issues/185))
- The report `poisson-prove report` writes puts the answer first: the heat map and the tables stand
  right under the verdict, and the omnibus, the fault lines, the cells and the bound follow them, in
  `receipt.html` and in `report.md`. No number left either.
- `inspect` on a terminal, with no `--limit`, prints the first three episodes, how many more there
  are and the command that prints them all. A pipe, `--plain`, `--json` and a typed `--limit` still
  get every episode asked for.
- The `fragility` line names the word its outcomes would change the verdict to, and says episodes of
  the before run and the after run where it said runs of A and B. Where those outcomes would still
  leave a change for the worse, it also says how many would leave none.
- `report` and `check` name the method under their counts as `diff` does, and no longer by the
  estimators' own names.
- `diff` says how the intervals are computed only with `--full`, which prints them. `check`, which
  prints none, no longer says it.
- With no `--max-mde`, a plan and a refusal say that 0.200 is the most accepted by default, not that
  you accept it. `diff --full` says the same of `--max-group-mde`.
- The conditions tables of the dashboard and of the terminal app, and a saved comparison's charts of
  differences and limits, are in the order of the axes' values.
- A run's number is printed in quotes in a command, `inspect "#2"`: a shell reads a bare `#2` as a
  comment.
- `poisson_prove.stats.holm_directional` takes the default `q` of 0.05 that `holm` and `bh` have.

### Fixed

- The commands Prove prints for you to run next do what the one you typed did:
  - The next sweep, a stopped sweep's `--resume` and the sweep offered after `--try` keep the
    `--backend`, the `--max-cost`, the other options of where a sweep runs, and the
    `--episode-timeout` that were typed. They left them out, so the second sweep of a pair, or the
    rest of a stopped one, could run somewhere else, with no cap or no limit.
    ([#254](https://github.com/poisson-labs/prove/issues/254))
  - `sweep --pair-with` a run that is too short offers a new baseline of the agent that run swept. It
    offered the changed agent, with the change's `--name` and `--note`.
  - A file, store, target, image, outcome or axis whose name begins with `-`, `#` or `=`, or holds a
    space, a `$` or a backquote, is written so that sh, bash and zsh read it back. A pasted
    `--resume` line for `#plan.toml` ran the default file, with no cap.
  - A command typed with a bare `--` is offered again with its new options before it, where they are
    read.
  - `report` and `serve` without `--x` offer a command that keeps the axes you typed, and none when
    every axis is already placed.
  - The command `inspect` prints to replay an episode names the sweep file by its path from the
    folder you are in. When the file, or the target's module, is not found from there, a line says
    so.
  - `sweep --pair-with` on a store with no run names the first sweep to run. The terminal app's home
    and compare screens, with one complete run, name the sweep that pairs with it.
- A script or the terminal app that sweeps two folders runs each folder's own agent, on this
  machine, on Modal and on a cloud account, also when both sweeps are planned before either starts.
  The second sweep ran the first folder's `agent.py` and stored its answers under the second one's
  name. A Modal sweep finds `local_packages` in the spec's folder first.
- An edited module in a folder with no `__init__.py` is read again by the next sweep in the same
  process. ([#146](https://github.com/poisson-labs/prove/issues/146))
- A fault that cannot be applied stops a sweep under `--episode-timeout`, on every backend, as it
  did without one: exit 3, the run partial. So does a `position()` whose `attempt` is below 1, at a
  step the fault is meant for, whether your agent catches the error or not.
- A rollout whose `meta` cannot be stored is one errored row that names the key, and the sweep goes
  on. It lost up to 64 finished rollouts and ended the sweep.
  ([#129](https://github.com/poisson-labs/prove/issues/129))
- The same holds for an outcome or a `case_id` that is not valid Unicode. An error's text that holds
  such a character is stored with it written out.
- A `meta` that is plain JSON but cannot be sent between processes, such as a `defaultdict` made with
  a lambda, is stored under `--episode-timeout` and on a cloud account too.
- So is an outcome of a text type of your agent's own, as the text it is. One of a class made inside
  the rollout was stored as an error under `--episode-timeout`, and one of a class only the
  container has could not be read on this machine.
- `sweep --try` takes NumPy numbers and arrays in `meta`, as a sweep does. It refused them.
- A script that points `sys.stdout` elsewhere while it sweeps with a timeout no longer prints its
  earlier output once more for each rollout.
- `poisson_prove.stats` refuses a number that cannot be, where it returned a wrong answer. `bh`,
  `holm` and `holm_directional` refuse a p-value that is not a number from 0 to 1: one NaN made every
  value of `bh` NaN, so nothing was flagged. `logrank_test`, `kaplan_meier` and `aalen_johansen`
  refuse a time that is not finite, an infinite one included, and times and endings that are not
  flat arrays of one length: a run whose times were all NaN gave a p-value of 1.
  `mde_two_proportion` refuses an `alpha` or a `power` that is not between 0 and 1. `fisher_test`
  refuses a sample of size 0. A count that is not a whole number is refused by `wilson`,
  `one_sided_p`, `mcnemar_test`, `fisher_test`, `mde_two_proportion`, `interval_rd` and
  `interval_rd_paired`: `fisher_test` read 2.7 as 2, and `one_sided_p(2.5, 3)` gave `(1.0, 1.0)`. A
  whole number held in a float, `2.0`, still answers, and `mcnemar_test` now takes one on every
  supported SciPy: with 1.10 and 1.17 it ended in a `TypeError`. Every refusal can be caught as
  `ValueError`; some were errors of private modules. No comparison is refused that was answered.
  ([#120](https://github.com/poisson-labs/prove/issues/120),
  [#121](https://github.com/poisson-labs/prove/issues/121),
  [#122](https://github.com/poisson-labs/prove/issues/122),
  [#124](https://github.com/poisson-labs/prove/issues/124))
- `poisson_prove.attribution.decide` and `stage_inputs` refuse, with `ValueError`, a level, a power
  or an accepted change outside its range, counts no two arms could have given, and a candidate of
  no rows. `decide` with an accepted change of NaN said `no significant change`. `gate` and
  `attribute` already checked their plan and are not affected.
  ([#123](https://github.com/poisson-labs/prove/issues/123))
- A candidate's row in an attribution shows its own test's reason where that test has no limit. It
  could say `no room`, from the replicates that ended in all three arms, where its own test had room
  and could catch nothing. `could_tell` is no longer true where the row's own limits say no, and a
  candidate that read `no significant change` on such a row now reads `too small to tell`.
  ([#117](https://github.com/poisson-labs/prove/issues/117))
- A table prints one detection limit for the rise and the fall only where both print the same.
  0.1004 and 0.1006 printed as `0.100`; they print as `rise 0.100, fall 0.101`.
  ([#119](https://github.com/poisson-labs/prove/issues/119))
- Two conditions of one run whose numbers differ never print the same name. An axis value too long
  for three decimals is printed whole, `lr 0.0001` and `lr 0.0002` where both read `lr 0.000`, in the
  tables, `check`'s lines, the report, the charts and the pages. A computed value can be long: 1/3 is
  `0.3333333333333333`.
- A condition goes by one name everywhere: `check`'s line printed `n 10000` beside the table's
  `n 10,000`, and the pages printed `yes` and `none` for `True` and `None`.
- Where the output is not UTF-8, a name that holds a dash, an arrow or another character outside
  ASCII is no longer printed as another name. A file `none–a.toml`, with an en dash, was printed as
  `none-a.toml`, in the `next:` command too. It is printed as it is where the output can carry it,
  and otherwise as `none\u2013a.toml`, or in a command in a form a shell reads back as the same name.
- A name with a letter such as `ü`, printed to an ASCII stdout, no longer ends the command with an
  unexpected failure and exit 3.
- A count of one is followed by a singular: `in 1 condition`, `Sweep: 1 axis`.
- `diff --full` and the report say that the paired test compares the matched pairs' shares. They
  said the rates.
- The report's heat map was drawn wider than its frame and stretched to the page: the legend, the
  axis's name and long names were cut. It is whole, at its own size, on the page `serve` opens too.
  A one-run report's legend reads 0.000 to 1.000, as its cells do, and the middle of a comparison's
  reads `0.000`.
- On a comparison's page `verdict` stands beside `change` and is in view on a laptop, the
  threshold's label is whole in the limits charts, and the caption speaks of an interval only where
  one is printed. At 80 columns the terminal app's conditions screen does the same. A comparison
  saved by an earlier version keeps the charts it was saved with; save it again to draw them anew.
- The `diff` example in `docs/your-own-agent.md` left out the outcome its spec declares a success.

## 0.7.5 — 2026-12-27

### What can turn a build red

Read these before you upgrade a gate in CI.

- **The CI recipe compared a pull request with an old main. If you copied `prove.yml` from
  `docs/recipes/in-ci.md`, change it, whichever version you run.** It took the baseline of
  `github.event.pull_request.base.sha`, which can stay at the commit the pull request was opened
  on, so a change for the worse could pass once main had improved, and a harmless one could fail
  once main had got worse. Add this step before the restore, and make the restore's key
  `prove-baseline-${{ steps.base.outputs.sha }}`:

  ```yaml
  - id: base
    run: |
      set -- $(git cat-file -p HEAD | sed -n '/^$/q; s/^parent //p')
      if [ $# -ne 2 ]; then echo "::error::not the pull request's merge commit: $# parents, expected 2"; exit 1; fi
      echo "sha=$1" >> "$GITHUB_OUTPUT"
  ```

  The files on the page work with 0.7.4 too. Taken whole, they also need no `pyproject.toml`, keep
  one comment on a pull request, leave a comment when nothing was compared and in a repository that
  is itself a fork, and say how large a change for the worse a pass would have caught.
  ([#246](https://github.com/poisson-labs/prove/pull/246))
- `check` now fails, exit 4, on a condition with nothing to compare: every episode errored in one
  of the runs or in both, only the first run has it, or the paired test found no replicate with an
  outcome in both runs. It passed before.
- `sweep --pair-with` a run imported from another tool is refused, exit 1. So is
  `--pair-with latest` when the newest run is an import.
- `diff` and `check` no longer pair two imported runs. They are compared as two separate samples,
  so the verdict and the gate's exit code can differ. `--method mcnemar_bh`, `diff --methods all`
  and `report --methods all` on them exit 1.
- A sweep whose rollout cannot be called exits 1, before anything runs. It exited 3.
- Also new: `--max-cost inf` on this machine exits 2, a fault that cannot be applied ends a sweep on
  Modal or a cloud account with exit 3, and `where` on a sweep file it cannot read exits 1 where it
  exited 3.

Each is given in full below.

### Added

- `docs/stability.md` promises more. The `cluster` object of a cloud sweep's document is in its
  table. So is `poisson_prove.trace.Declaration`, what a run declares. And it says what the paired
  test does with a pair that has no outcome on one side: the pair is in neither the shares nor the
  tests, and `diff` says how many episodes ended with none. All three were so before.
- `docs/artifact-format.md` documents `max_mde_accepted`, a key a tool that writes its own runs may
  set in a manifest's `environment`.
- `docs/your-own-agent.md` says when one condition may hold many fixed jobs.

### Changed

- `check` fails, with exit 4, when a condition's episodes all errored in one of the runs or in both,
  or when only the first run has it, and names every such condition on its first line. Before, a
  gate passed when a change crashed some of its conditions, because only the others were compared.
  A condition only the second run has is named as not compared and does not fail the gate, unless
  none of its episodes has an outcome or the first run is partial. No value of `--fail-on` lets a
  lost condition pass. ([#214](https://github.com/poisson-labs/prove/issues/214))
- `check` also fails when the paired test finds a condition whose two runs share no replicate with
  an outcome in both. It passed before, whatever had happened there. `--method fisher_bh` compares
  such runs as two separate samples.
  ([#224](https://github.com/poisson-labs/prove/issues/224))
- `check --json` gains `failed_for`, every reason the gate failed: `change`, a condition counted as
  a change `--fail-on` names; `no_outcome`, a lost condition; `no_pairs`, a condition with no pair
  to read. It is empty when the gate passed. The Python `check` result has it too.
  ([#214](https://github.com/poisson-labs/prove/issues/214),
  [#224](https://github.com/poisson-labs/prove/issues/224))
- `check`'s first line, and `sentence` in its JSON, count the changes the gate read, those that hold
  at the family-wise level. How many more were flagged is said after them.
  ([#220](https://github.com/poisson-labs/prove/issues/220))
- Every other line and table that counts flagged conditions says so where fewer of them count for
  the verdict: `fail: 0 safer, 5 worse flagged (0 safer, 2 worse counted)`. That is `headline` in
  the JSON, the report, `serve`, the dashboard, the terminal app and the `--methods all` table.
  ([#220](https://github.com/poisson-labs/prove/issues/220))
- Two runs read in from another tool's table are compared as two separate samples, with Fisher's
  test, whatever order their rows are in. They were paired by row order, so the same rows in
  another order could turn `check` from exit 4 to exit 0. `seed_identity_match` is false for them.
  `--method mcnemar_bh`, `diff --methods all` and `report --methods all` stop with exit 1 on two
  such runs. A saved comparison keeps the result it was saved with until it is run again.
  ([#239](https://github.com/poisson-labs/prove/issues/239))
- The `fragility`, `errors` and `competing` lines under a verdict name a condition as the tables
  do, `task_id refund · tool_fail_rate 0.55`. They put a comma between its axes.
- `sweep --pair-with` refuses a run imported from another tool, with exit 1, before anything is
  spent. Its rows hold no seeds, so the paired test the plan promised could never run.
  `--pair-with latest` is refused too when the newest run is an import, and names the last sweep
  that can be paired with. ([#244](https://github.com/poisson-labs/prove/issues/244))
- A rollout's two parameters can have any names, as Prove passes them by position. `sweep
  --dry-run` used to refuse `def rollout(config, seed)`, which the sweep ran. A rollout that a call
  with two values does not fit, or whose first parameter is named `seed`, is now refused by the
  sweep too, exit 1, before anything runs; it used to store a run of `TypeError`s and exit 3.
  ([#232](https://github.com/poisson-labs/prove/issues/232))
- `poisson_prove.attribution` reads only the conditions its question is about. `gate` and
  `attribute` checked seeds, cases and the horizon in every condition the runs held, so one outside
  the plan's scenarios, or one a candidate does not reach, could refuse the attribution as
  `not_paired` or `mixed_cases`, or change its answer when it ran with another horizon. An arm in
  which no conversation ended in the conditions read is now refused with `arm_empty`, and one that
  shares no replicate there with `not_paired`, also when the run holds other conditions that are
  fine; both read `too small to tell`, and for a candidate's own arm this refuses the attribution.
  An arm that ran none of the conditions is `conditions_missing`, also when the other arm did not
  run what it did. An imported arm is refused as `not_paired`: two of them were paired by the order
  of their rows. ([#116](https://github.com/poisson-labs/prove/issues/116),
  [#242](https://github.com/poisson-labs/prove/issues/242),
  [#243](https://github.com/poisson-labs/prove/issues/243))
- A paired sweep whose runs declare no failure or success, with one outcome or a tie, ends on
  `diff --event NAME` and says what a `[declare]` table would add. The `diff` it printed before was
  refused. ([#229](https://github.com/poisson-labs/prove/issues/229))
- `sweep --dry-run`, on this machine, of a spec with `[capture]` where the `agent` extra is not
  installed exits 0 and prints its plan, as the sweep does. It exited 1. The plan and the sweep's
  `done` line name the extra and how to install it. `--try` is still refused.
- `init --demo --with-setup` beside the demo's own files, unchanged, adds the two files that are
  missing. It was refused. A file you changed is still replaced only with `--force`.
- The `cluster` line and object count the nodes that started, as the `stopped` line does, not the
  nodes asked for. ([#204](https://github.com/poisson-labs/prove/issues/204))

### Fixed

- An agent that changes a list or a table in its config in place, such as one that appends its reply
  to `messages`, no longer changes what later rollouts start from. Every rollout now gets its own
  full copy of its condition, on this machine, on Modal and on a cloud account. Before, unless the
  sweep set an episode timeout, later rollouts of the condition on this machine, and later rollouts
  of the same batch on Modal or a cloud account, started from the changed list. On this machine the
  stored condition and its `config_hash` changed too, and the sweep ended with exit 0 and wrong
  rows, or with exit 3 and `duplicate (config_hash, replicate_index)`. Earlier runs of such an agent
  may hold wrong rows: sweep again rather than resume them.
  ([#190](https://github.com/poisson-labs/prove/issues/190))
- `check`, `diff`, `report` and `serve` now take an outcome a run declares when no episode ended in
  it, at a rate of 0. Before, `check A B --event failed` was refused when neither run had failed, so
  two flawless versions stopped a pipeline. `report` on one run without its first declared failure
  no longer stops with an error. A name no run declares or holds is still refused.
  ([#215](https://github.com/poisson-labs/prove/issues/215))
- `diff` and `report` name every condition they did not compare, with the reason, those that errored
  in both runs included. ([#223](https://github.com/poisson-labs/prove/issues/223))
- `report`, `serve`, `diff --save` and `check --save` no longer stop with a `TypeError` on a
  condition whose runs share no pair. ([#224](https://github.com/poisson-labs/prove/issues/224))
- Under the paired test the serve page, the report and the CI recipe's comment show the matched
  pairs' shares, whose difference is the change beside them. `rate_a` and `rate_b` are still each
  run's rate over every episode. The report's columns are named `share_a` and `share_b` where the
  two differ. If you copied `make_comment.py`, copy it again.
  ([#221](https://github.com/poisson-labs/prove/issues/221))
- The detection limit is no longer worded as if a smaller change could not be seen: it is caught 4
  times in 5, and a smaller one less often.
  ([#222](https://github.com/poisson-labs/prove/issues/222))
- The detection limit in a sweep's plan and in a refusal is now the largest over every base rate,
  and "its worst base rate" is the one it is at. The limit was read at the base rate where the
  change you accept is caught least often, which could give a number that was too small: 0.007 for
  one condition of 1,100 replicates, where it is 0.060; 0.064 for the quickstart with `--max-mde
  1`, where it is 0.199; and 0.568 for a refused sweep of 20 replicates over 18 tests, where it is
  0.661. The limit no longer depends on `--max-mde`. `design_mde` and `design_paired` in `sweep
  --json` change with it: `mde` is null only when no lone condition can be flagged, and `direction`
  is always `rise`. Which sweeps are refused does not change, nor what a refusal offers, and no
  verdict of `diff` or `check` does. A run already stored keeps the limit it recorded; a dry run of
  the same spec prints the right one. ([#209](https://github.com/poisson-labs/prove/issues/209))
- `fragility` is the fewest outcomes that would change the word, with one event under Fisher's test
  or the paired test. It could be too large, or none, and still say the search was exhaustive. With
  two or more events no episode is named twice, and under log-rank or with several events a search
  that finds none now says it is not exhaustive.
  ([#113](https://github.com/poisson-labs/prove/issues/113))
- A grouping is no longer refused as `underpowered` because a compared event starts at or near 100%:
  a group with no rise to catch is judged by the smallest fall it would show.
  ([#114](https://github.com/poisson-labs/prove/issues/114))
- `mde_moves_with` is null in a condition whose episodes all ended in one of three or more compared
  events, where it named one of the others and its limits were too small. Under the paired test it
  reads the matched pairs only, and is null where there are none.
  ([#115](https://github.com/poisson-labs/prove/issues/115))
- `stop_cost` holds while a cloud sweep's nodes start. A start that reaches it ends as the job's own
  spend stop does, exit 3, and the run can be resumed. With the boot and idle allowances already at
  the stop, no node is started. ([#201](https://github.com/poisson-labs/prove/issues/201))
- A cloud sweep that a script starts in the background (`poisson-prove sweep --yes &`) holds
  `stop_cost` when the spend reaches it before the job has begun. It used to run on for up to a
  minute, or to its end with `done` and exit 0. A `kill` that comes then ends it at once too.
  ([#217](https://github.com/poisson-labs/prove/issues/217))
- `poisson-prove where` and the next cloud sweep stop the nodes an earlier sweep left before they
  read its spend ledger. A ledger with a line cut short, or that could not be opened, used to leave
  the nodes up. `where` then names the file and what is wrong with it and exits 3; a sweep is
  refused, exit 1. ([#200](https://github.com/poisson-labs/prove/issues/200))
- After a coordinator restart that failed, the next `where` or cloud sweep stops that coordinator
  and the nodes. It used to refuse, calling it one Prove did not start.
  ([#205](https://github.com/poisson-labs/prove/issues/205))
- A caller's own time limit that ends a cloud sweep no longer leaves one of the cluster software's
  commands running. ([#202](https://github.com/poisson-labs/prove/issues/202),
  [#203](https://github.com/poisson-labs/prove/issues/203))
- A cloud sweep that reaches `stop_cost`, fails or is interrupted after its nodes started prints the
  `cluster` line, and carries the `cluster` object with `--json`, as a finished one does.
  ([#204](https://github.com/poisson-labs/prove/issues/204))
- A cloud launcher that cannot start leaves no file open.
  ([#233](https://github.com/poisson-labs/prove/issues/233))
- A cloud sweep is refused on Windows also when the spec, not `--backend`, chooses the cloud.
  ([#195](https://github.com/poisson-labs/prove/issues/195))
- An agent kept in single files is told how to reach a cloud account: put the files in one package
  folder. ([#197](https://github.com/poisson-labs/prove/issues/197))
- A fault that cannot be applied ends a sweep on Modal and a cloud account, exit 3, as on this
  machine. It was run again and stored as an infrastructure failure.
  ([#194](https://github.com/poisson-labs/prove/issues/194))
- A refusal or a stop over money on Modal and a cloud account prints small amounts as the plan does,
  not as `$0`. ([#192](https://github.com/poisson-labs/prove/issues/192))
- `--max-cost inf` on this machine is refused, exit 2, as `nan` is.
  ([#193](https://github.com/poisson-labs/prove/issues/193))
- `where` reads the spec back before it writes it, and refuses, naming the line, a `[modal]` or
  `[cloud]` table in a form it does not change. It could leave a file that no longer parsed.
  ([#196](https://github.com/poisson-labs/prove/issues/196))
- `where` on a spec that is not TOML or cannot be read says so and exits 1. It used to fail as an
  unexpected error, exit 3. ([#231](https://github.com/poisson-labs/prove/issues/231))
- The pages give `--max-cost`'s exit code under `where` (2) and name the launcher's log a cloud
  sweep writes beside its ledger. ([#198](https://github.com/poisson-labs/prove/issues/198),
  [#199](https://github.com/poisson-labs/prove/issues/199))
- The `next:` command after a sweep of the example carries the `--replicates` and `--max-mde` you
  typed, and runs. ([#227](https://github.com/poisson-labs/prove/issues/227))
- `next:` commands keep the spec, the target and the `--store` you typed: after a `[burla]` refusal,
  `diff`, `runs --baseline`, `--try`, a resumed sweep, and in the terminal app. When a cloud sweep
  could not check for nodes left running, its message now gives `poisson-prove where --spec SPEC`
  for a spec other than `./prove.toml`; a bare `where` did not look at that account.
  ([#228](https://github.com/poisson-labs/prove/issues/228))
- A refusal that sends you to a docs page gives its address on the site, not a file pip does not
  install. ([#230](https://github.com/poisson-labs/prove/issues/230))
- With `prove.toml` in the folder, "no store" is followed by `poisson-prove sweep`, not by a form to
  fill in.
- `diff`, `check`, `report` and `serve` on a store with one complete run name the sweep to pair with
  it. They pointed at `runs`.
- A sweep in which every rollout errored prints the commonest error in its own words.
- A sweep in the terminal app that reaches `stop_cost`, or fails on an error Prove names, says what
  the command line says: `stopped` or `failed`, the rollouts kept, the `cluster` line and the
  command that resumes the run. It used to say "an unexpected failure".
  ([#218](https://github.com/poisson-labs/prove/issues/218))
- The terminal app says what an unexpected failure kept and how to resume the run, and stays open
  when a target calls `sys.exit`. ([#234](https://github.com/poisson-labs/prove/issues/234),
  [#235](https://github.com/poisson-labs/prove/issues/235))
- A saved comparison's heat map, and its table, have number axes in the order of the numbers.
- A span recorded inside another stays inside it when the machine's clock is changed between the
  two. ([#237](https://github.com/poisson-labs/prove/issues/237))
- The README's first block runs when it is pasted whole: `init --example --runs-on local` asks
  nothing. The question took the next line as its answer.
- Four pages said what no longer holds: the line a `[burla]` table is refused at, the `agent` extra
  a `[capture]` table needs, which `next:` lines are whole commands, and that a paired replay's
  declaration takes a run's name as well as its id.

## 0.7.4 — 2026-12-23

### Added

- Under `--method logrank_bh`, a condition whose two runs differ much in size now says that the
  level its verdict was counted at is approximate. The line: the larger run has 5 or more times
  the smaller run's episodes with an outcome, or the smaller has 10 or fewer and the larger at
  least twice as many. `diff` and `check` print a `log-rank level` line naming each such
  condition; `report`, `serve` and a saved comparison carry the same line. In `diff --json` and
  `check --json` each such condition's cells carry `holm_one_sided_note` with `approximate level`
  (null on every other cell), and the comparison carries `n_approximate_level`, the count of those
  cells. Both keys are new and optional within `poisson-prove.diff/1` and `poisson-prove.check/1`.
  No number, verdict word or exit code changes.

### Changed

- `docs/concepts/what-the-statistics-claim.md` and the `check` page now say that the log-rank
  verdict's level is approximate when the runs differ much in size, with the measured worst case:
  with nothing changed, 18 conditions and q 0.05, at least one false alarm in up to 18% of
  comparisons against the 5% stated. They name the sizes the measurement tried and those it did
  not, and say that Fisher's printed promise held in every case tried and that the paired test
  uses exact one-sided tails. No caveat is added to Fisher or paired rows.
- A confirmed sweep on a cloud account runs the first rollout twice on this machine, once in each
  view, after the confirmation and before a node starts; a difference is refused with exit 1. The
  plan's `Worker view:` line says so. These two calls are real calls, are not stored, and are not
  counted by `max_cost` or `[cost]`. An error the rollout raises counts as a result. A call that
  cannot be made in one of the views or ends the code that makes it (a `sys.exit` without an
  episode timeout), whose process ends without a reply, or that runs past 600 seconds is
  refused the same way, exit 1. On `sweep --resume` the two
  calls come before anything of the resume is written, so a refusal there adds nothing to the
  run or its log. ([#175](https://github.com/poisson-labs/prove/issues/175))
- `ALIAS_MAP_VERSION` is `"2"`: the vendor kind tables gained `mlflow.spanType`. A trace stamped
  `"1"` stored MLflow's spans as `other`. Runs already stored are not rewritten.
- The docs say that a group's limit (`group MDE`, held against `--max-group-mde`) is an upper
  bound, cautious by about 40% on the designs measured: a change of the printed size was counted
  about 99% of the time, not 80%, and a change about 0.7 of it 80% of the time. No printed number,
  label or code changes.
- The README and the quickstart say before the install line that Prove needs Python 3.11 or
  later, and to check with `python3 --version`.
  ([#139](https://github.com/poisson-labs/prove/issues/139))
- `docs/backends.md` says that Burla, the cluster software the `cloud` extra installs, is under
  the Functional Source License, which is not an open source licence. `NOTICE` has said so since
  0.7.2.
- Commands start faster. `scipy.stats` and `pandas` are imported where a command uses them, not at
  the start of every command: on an Apple silicon Mac importing the command's module takes about
  0.2 s where it took 0.75 s, and a sweep reaches its first rollout about 0.2 s sooner. `diff`,
  `check` and a sweep's plan use scipy and still load it. No number, printed line, document or
  exit code changes. ([#182](https://github.com/poisson-labs/prove/issues/182))
- `poisson-prove runs` and `runs --json` no longer load pandas: they read the columns they count
  without pyarrow's dataset module. `runs --baseline` still reads the rows and loads pandas.
  With the line above, `runs --json` takes about 0.2 s where it took 0.85 s on
  the same Mac. The listing prints the same document.
  ([#184](https://github.com/poisson-labs/prove/issues/184))

### Fixed

- `sweep --max-rollouts N` on Modal and a cloud account runs N rollouts and no more. It ran whole
  batches past N (up to 63 on Modal's default batch, 255 on the cloud's), none of them in the
  estimate or under `max_cost`, and ended complete when N fell inside the last batch. The run now
  ends partial with `stopped_by` `max_rollouts` and exit 3, as on this machine, and the compute
  estimate prices the rollouts that will run.
  ([#173](https://github.com/poisson-labs/prove/issues/173))
- A `[modal]` number that is not finite is refused when the sweep is planned: `max_cost`,
  `est_seconds_per_episode` and `episode_timeout` set to `nan` or `inf`, in the spec or on the
  command line. `--est-seconds nan` used to pass a `--max-cost` cap. `where --max-cost inf` exits 2
  instead of crashing. ([#172](https://github.com/poisson-labs/prove/issues/172))
- Planning a sweep on a cloud account no longer calls the rollout. The plan ran the first rollout
  twice on this machine, with this machine's environment and network, under `--dry-run`, before
  the cap and the power check, and before the question. It now imports the rollout from the
  bundle as a worker would, with the network blocked, and checks it takes `(cfg, seed)`. A cloud
  sweep without `--dry-run` still imports the target's module in Prove's own process before that
  check, with this machine's environment and network, as a sweep on this machine does.
  ([#175](https://github.com/poisson-labs/prove/issues/175))
- A cloud sweep no longer refuses a rollout that keeps a trace: the comparison of the first
  rollout between this machine and a worker's view leaves out span ids, times and the file the
  code was loaded from. ([#175](https://github.com/poisson-labs/prove/issues/175))
- `where` no longer says Modal is `signed in, ready` on a machine without the `modal` extra. It
  says not ready and gives the install line.
  ([#174](https://github.com/poisson-labs/prove/issues/174))
- A command whose output pipe is closed, as in `poisson-prove check ... | head -1`, exits with the
  code it would have had: a failed check 4, a refusal 1, a wrong command line 2, a stopped or
  failed sweep 3. It exited 0 before, whatever the result, unless it was interrupted. What would
  have been printed to the closed stream is dropped and the command runs to its end: a sweep whose
  stderr reader had gone used to end at its first line, often before any rollout ran, and exit 0.
  That holds for what Prove prints. What a target prints to a stream whose reader has gone may
  be dropped or may raise `BrokenPipeError` in the target, as in any program. The exit codes stay
  in the closed list for everything Prove writes; what a target writes to a stream whose reader
  has gone while Python shuts down (its exit hooks, logging handlers, multiprocessing
  finalizers) can end the process with Python's own code 120, as in any Python program.
  A `BrokenPipeError` from anywhere else is an unexpected failure, exit 3.
  ([#144](https://github.com/poisson-labs/prove/issues/144))
- A sweep that fails on an unexpected error, a target that calls `sys.exit` among them, prints
  `failed  N of M rollouts kept in run "..." (partial)` and the `next:` command that resumes it
  without `--json` too, once its run was written, and its `error:` line ends with the run's id
  after the errors log, with `--json` or without. Before, only the `--json` document named the run
  and what was kept. ([#145](https://github.com/poisson-labs/prove/issues/145))
- `sweep --store PATH` with `PATH` an existing file, a path under a file, or a folder that cannot
  be written (or, for a store not made yet, the nearest folder above it) is refused while the
  sweep is planned: exit 1, nothing written, one `error:` line that names the path, reason `store`
  in a dry run's document, from `--dry-run`, `--try` and the sweep alike. Before, the dry run
  printed the plan and the sweep ended as an unexpected failure, exit 3 (`NotADirectoryError` or
  `PermissionError`), before any rollout was called. The two permission checks read the folder's
  mode and write nothing; on Windows and as root they pass.
  ([#141](https://github.com/poisson-labs/prove/issues/141))
- A stop signal (Ctrl-C, SIGTERM or SIGHUP) that came in the instant Prove was waiting on the
  process of `sweep --dry-run`'s import check or of `sweep --try`'s call no longer hangs the
  command. It printed nothing and did not exit, and a further signal was only noted; it now exits
  130 with its stop document, as a stop at any other moment does.
  ([#157](https://github.com/poisson-labs/prove/issues/157))
- A dashboard rebuild keeps Trace's pages. `poisson-prove ui`, and the refresh `sweep`,
  `diff --save` and `check --save` do, replaced `.poisson/ui/` whole, so pages Trace had written
  into `.poisson/ui/trace/` on the same store were deleted. The folder is now left as it was, a
  store without one gets none, and a build that fails or is stopped part-way loses nothing in it.
  `docs/stability.md` and `docs/artifact-format.md` name the folder as kept and not Prove's to
  write; nothing else under `ui/` that Prove did not build is kept.
  ([#165](https://github.com/poisson-labs/prove/issues/165))
- A span MLflow exports in its default form now keeps its token counts. MLflow writes a model
  call's counts as JSON text in `mlflow.chat.tokenUsage` and no `gen_ai.usage.*` attribute, and
  `from_otel` read only the latter, so those spans, and every span `[capture]` took from an app
  traced with MLflow, were stored with no `tokens`. `from_otel` now reads `input_tokens` and
  `output_tokens` from that text. A `gen_ai.usage.*` count on the same span is read first. Text
  that is not a JSON object, or a count that is not a whole number of zero or more, gives no
  count. The attribute stays in `attrs`.
  ([#164](https://github.com/poisson-labs/prove/issues/164))
- A span MLflow exports in its default form is now stored as what it is. MLflow says a span's
  type in `mlflow.spanType` and writes no `gen_ai.operation.name`, and `from_otel` read a kind
  from the latter and from OpenInference's and Traceloop's kind attributes only, so every such
  span, and every span `[capture]` took from an app traced with MLflow, was stored as `other`:
  `sweep --try` reported no model calls, and a reader that sums tokens over the `llm` spans of a
  stored run read none. `from_otel` now reads `mlflow.spanType` after the other two: `CHAT_MODEL`
  and `LLM` are `llm`, `TOOL` is `tool`, `RETRIEVER`, `EMBEDDING` and `RERANKER` are `retrieval`,
  `AGENT`, `CHAIN`, `WORKFLOW` and `TASK` are `agent`, and any other type leaves the span as it
  was. The type is also the span's `operation` when no other convention names one. The attribute
  stays in `attrs`. ([#166](https://github.com/poisson-labs/prove/issues/166))
- With `[capture]`'s `content = false`, a model call traced by MLflow no longer stores its prompt
  and answer: `mlflow.spanInputs` and `mlflow.spanOutputs` are dropped from a span stored as
  `llm`, as OpenInference's `input.value` and `output.value` are. Every other span keeps them.
  ([#167](https://github.com/poisson-labs/prove/issues/167))
- The cloud plan's `Bundle:` line prints a commit id and the bundle's digest as they are. One
  made of digits only was printed as a count, with thousands separators and without its leading
  zeros (`sha256 923,490,847,653…`, `(1,234,567)`); about 1 line in 25 was affected, nearly all
  through the commit id. The bundle and its recorded digest were never wrong.

## 0.7.3 — 2026-12-16

### Fixed

- On Modal, a target in a package whose `__init__.py` raises when it is imported is refused: exit
  1, nothing written, reason `target` in a dry run's document, in the words a local target's
  import gets, with the traceback in the errors log, with `--dry-run` and without. Finding the
  target on this machine (for `--target pkg.agent:rollout`, finding `pkg.agent`) imports the
  package. That import now runs in a process of its own, for a sweep as for its dry run, as
  `--dry-run` imports a local target: with the network blocked, a 30-second limit, and nothing it
  prints shown, so an import that tries to connect, runs past the limit, or ends its process
  (`sys.exit`, `os._exit`) is refused the same way. Before, the sweep's own process imported it:
  most errors ended the sweep and its dry run as an unexpected failure, exit 3, a `ValueError`
  was taken as the package not being found and the sweep went on, and what it printed was shown.
  An `ImportError` there is still taken as the package not being installed here and left to the
  container.
- A cloud sweep started from Python on the main thread whose caller installed no signal handler
  has the cluster stopped first again on Ctrl-C, SIGTERM or SIGHUP, as on the command line and as
  before 0.7.2: the rows that had come back are kept, the run is left partial, and the interrupt
  is raised once the cluster has stopped. That holds too for a sweep started while the caller is
  handling a `KeyboardInterrupt`. Prove takes a signal whose handler is still Python's default as
  well as where the command line's handlers are on, and leaves the handlers the caller installed
  in place, during the sweep and after it, one it installs while the sweep runs included. While
  one of the cluster software's processes starts, the three handlers are held for that moment, as
  in 0.7.2: one signal then is delivered once it has started, and a second in the same moment is
  only noted by Prove. In 0.7.2 such a SIGTERM ended the process at once and the nodes stopped
  themselves. Python sets handlers on the main thread only, so a sweep started on another thread
  takes none and is as in 0.7.2; `cancel=` stops it from any thread.
- On a cloud account, a first Ctrl-C, SIGTERM or SIGHUP that came while a batch that came back
  was being written interrupted the sweep once the batch was stored, as it should, but a second
  before the cluster's stop began was then only noted, with no word that the cluster was
  stopping, so a third did not leave. That interrupt now counts as the stop begun, as one that interrupts
  at once does: a second says once that the cluster is stopping, and a third leaves at once. This
  came in 0.7.2.
- docs/commands/sweep.md: what `sys.exit` does on Modal, where a top-level target is imported only
  in the container and the package of a target in one is imported here, and on a cloud account
  with an episode timeout, where the plan's run of the first conversation records it as an errored
  episode on both sides and does not refuse the sweep. `--max-rollouts`, `--batch-size` and
  `--episode-timeout` under `--try` are not checked as a sweep checks them; the page said they
  were read as a sweep reads them.
- docs/stability.md, docs/commands/sweep.md and docs/backends.md say that a `sweep --resume` on
  Modal or a cloud account that is refused at its start, such as by another sweep running on the
  account, exits 3 with verdict `failed` and adds `resumed`, `progress` and `interrupted` lines to
  the run's `events.jsonl`, where the pages said every such refusal exits 1 with nothing written.
  A new sweep refused there still exits 1 with nothing written.

### Corrections to the 0.7.2 entry

- It said a sweep whose target raises an error when it is imported is refused whatever the error.
  On Modal that holds from 0.7.3 for the package the target sits in, which is imported here; a
  top-level Modal target is imported only in the container, so its import errors show there as
  errored rollouts, and its dry run passes.
- It said the Python API's cloud sweep installs no signal handler, so a caller without one got
  Python's own. From 0.7.3 a signal still at Python's default is Prove's during a cloud sweep
  started on the main thread, as above; a caller's own handlers stay, as 0.7.2 made true, but for
  the moment a cluster software process starts.
- It said that on exit 3 stderr's `error:` line ends with the run's id for an error Prove names.
  It does so once the run was written; a cloud sweep that fails on a named error before then,
  such as a cluster that failed to start after a node was started, names no run there.
- What it said `docs/stability.md` states of each exit 3 included that a `sweep --try` of a named
  case (`--config` or `--seed`) that fails on an unexpected error has neither `design_mde` nor
  `design_paired`. Its document carries both, the reading of the spec's own design, with the
  plan's other keys; the page now says so.
- It said `--max-rollouts`, `--batch-size` and `--episode-timeout` under their least value are
  refused when the sweep is planned, and not under `--try`. docs/commands/sweep.md still said
  `--try` read them as a sweep does; it now says they are not checked there.

## 0.7.2 — 2026-12-15

### Added

- `sweep` handles SIGTERM as it handles Ctrl-C, on this machine and on Modal as on a cloud account:
  it writes every conversation that had finished, ends the run's `events.jsonl` with `interrupted`,
  and exits 130; `sweep --resume` continues it. Before, the process died of the signal and up to 63
  finished conversations were lost. A closed terminal (SIGHUP) ends a sweep the same way. A signal
  the sweep was started ignoring, such as SIGHUP under `nohup`, is left ignored. The handlers are
  the command line's, for the whole of `sweep`, a `--dry-run` and a `--try` included; a caller of
  the Python API keeps its own. This holds on macOS and Linux.
- Under `--json`, every `sweep` that exits 3 prints one `poisson-prove.sweep/1` document with
  `stopped_by`, which now also says `stop_cost`, `error` or `interrupt`. Once the run was written,
  the document has the run's id and name and the rows kept, and so has the document of a sweep
  interrupted then; a sweep that failed before that names no run. The verdict is `stopped` for a
  stop and `failed` for an error after work started. Stdout was empty before for a sweep that
  failed on an error and for a cloud sweep that reached `stop_cost`. The exit codes are unchanged,
  and so is stderr: the one `error:` line, which ends with the run's id for an error Prove names
  and names the errors log for an unexpected failure. What the error says to run first is in the
  document's `next`, ahead of the resume.
- `signal` in a stopped sweep's document names the signal: `SIGINT`, `SIGTERM` or `SIGHUP`, the
  first that came.
- `sweep --dry-run --json` that is refused prints a document, verdict `refused`, with `reason`
  saying what the refusal is about: `store`, `spec`, `option`, `run`, `target`, `setup`, `cost`, or
  `underpowered` as before. Stdout was empty before for every refusal but the power gate's; the
  exit code is 1 as it always was. A refusal for cost on this machine or on Modal carries the
  plan's keys; no refused document names a run.
- `docs/stability.md` now promises: `sweep --backend` (`local`, `modal`, `cloud`) and `sweep
  --resume`; `serve`'s `--json`, `--store`, `--event`, `--x` and `--method`;
  `poisson_prove.Episode`; `poisson_prove.diff.UnpairedAnalysis` as a warning category; the names
  `outcomes`, `failures`, `successes`, `steps`, `gates` of a manifest's `declared`, and `active`
  and `reason` of its `environment["capture"]`; and the keys of `poisson-prove.viewpair/7` that its
  new table names.
- `docs/stability.md` states what each exit 3 of `sweep` means, by `stopped_by`, and what a stop
  signal keeps and a SIGKILL loses.
- `docs/stability.md` says what one stop signal cannot do: a signal that arrives in the instant
  before a rollout enters a blocking call is acted on when that call returns, or at once if a
  second signal follows. Python runs a signal's handler only between instructions, so this holds
  for any Python program; the stop tests now hold it by force and no longer hang on it.
- `NOTICE` lists what Prove depends on, not only what it includes: each package every install
  brings and each one the `modal`, `cloud` and `agent` extras add, with its project, its licence
  quoted from the project's own licence file and that file's address, the versions Prove asks for
  and the version the licence was read from. It says where a licence could not be confirmed.

### Changed

- A sweep that fails after work started on an error Prove names prints `failed` on the terminal
  where it printed `stopped`; a sweep stopped at a limit or by a person still prints `stopped`. An
  unexpected failure, a target that calls `sys.exit` among them, still prints only its `error:`
  line there.
- In `poisson-prove.sweep/1`, `call` is there when the verdict is `failed` with `--try`. A sweep
  that failed after work started also prints `failed`, with `stopped_by` `error` and no `call`.
- In a `refused` document the keys of the power gate's reading (`reading`, `mde`, `accepted`,
  `replicates`, `replicates_needed`, `offered`, `most_conditions`, `earlier_run`,
  `earlier_run_name`, `earlier_replicates`) are there only when `reason` is `underpowered`, and the
  plan's keys only when the plan was made before the refusal. Every `refused` document 0.6.0 to
  0.7.1 printed was the power gate's, so no document that was printed changes.
- The conversation in flight when a sweep is stopped is never stored, also when its rollout caught
  the interrupt and returned or turned it into an error of its own; `--resume` runs it again.
- Under `--episode-timeout` on this machine each conversation runs in a session of its own, and
  Prove ends it together with every process it started, at a timeout and at a stop. A terminal's
  Ctrl-C reaches Prove and no longer the rollout itself.
- A sweep interrupted under `--json` before it wrote anything prints `stopped_by`, and `signal`
  when a signal caused it, beside the four keys it printed.
- A value of the `[modal]` table itself of the wrong type or under its least value, and
  `--batch-size`, `--max-rollouts` or `--episode-timeout` under its least value, are refused when
  the sweep is planned, so `sweep --dry-run` refuses them with exit 1 and the sweep itself refuses
  them before its question. Before, a dry run passed or failed with exit 3 and the sweep refused
  them at its start. Not checked there: the types in `[modal.image]`, a number that is not finite
  (`nan`, `inf`), and those three options under `--try`.
- The Python API's cloud sweep installs no signal handler. `poisson_prove.core.start` on a cloud
  account put handlers of its own on SIGINT, SIGTERM and SIGHUP while it ran; they are now the
  command line's alone, so a caller's own handlers stay. A caller with none gets Python's: a Ctrl-C
  interrupts wherever it lands, and a SIGTERM ends the process and leaves the nodes to stop
  themselves.
- `docs/stability.md`: a run's manifest is read through `Store.manifest`; the keys of
  `manifest.json` as a file are not promised. `http.method` and `http.url` are not read as signs of
  an `http` step. A reader's filter on `UnpairedAnalysis` applies to a direct call of
  `poisson_prove.diff.multi_diff`; the command line and `poisson_prove.core` show the warning as a
  note.
- In the terminal app, a `kill` or a closed terminal during a sweep on this machine or on Modal
  stops it as Ctrl-C does there: when the conversation in flight ends. An app started with SIGHUP
  ignored is not stopped by a closed terminal.
- On a cloud account the plan's rehearsal of the first job runs in a session of its own, as the
  plan's other processes do, so a stop of the sweep ends it with whatever the rollout started.

### Fixed

- `[chaos]` reaches a client built on `httpx2`, which is what openai 3 sends through. The fault
  hooks covered only `httpx`, so a faulted sweep of an agent on openai 3's own client ran with
  nothing injected and exited 0 when the process had `httpx` loaded as well, and stopped with an
  unexpected failure that named only `httpx` when it had not. The hooks now go on `httpx` and on
  `httpx2`, the sync and the async client of each, whichever the process has loaded, and on one
  loaded after the sweep started at the next `position()`. A process that has loaded neither when
  the sweep starts is still stopped (exit 3), and the line in the errors log names both.
  `docs/fault-injection.md` lists the clients a fault reaches; `"openai<3"` is no longer needed to
  use `[chaos]`. ([#71](https://github.com/poisson-labs/prove/issues/71))
- A Modal sweep whose container runs another version of Prove is refused with one `error:` line that
  names both versions and what to change in the image (exit 3, no conversation stored, nothing tried
  again; the run is there, partial, with none). This happens when the image installs a
  `poisson-prove` of its own that the container imports ahead of the copy this machine sends.
  Before, the container read each batch by its own version's rules: it answered with a traceback
  that was retried and then stored as an errored conversation for every one in the batch (`capture
  payload has unknown field(s)` for a `[capture]` table with `max_observation_bytes = "none"`), or
  ran unnoticed where the two versions happened to agree. A container older than 0.7.2 cannot say
  its version, and the line says it is older.
  ([#134](https://github.com/poisson-labs/prove/issues/134))
- The setup skill (`poisson-prove init --agent`) says three things it left unsaid. Step 5: the
  check sizes both sweeps of the loop, the first and the one paired with it, and its replicates
  are never lowered because the first alone would pass. Step 3: each axis multiplies the rollouts
  of both sweeps, so the skill writes the smallest design that answers what was asked, and the
  hand-over gives each axis with its factor. The hand-over: the comparison leaves out an outcome
  declared neither a failure nor a success unless it is named with `--event`. Only the skill's
  text and `docs/setup-with-your-agent.md` change; a skill already written into a repository
  keeps its text until `init --agent --force` replaces it. ([#135](https://github.com/poisson-labs/prove/issues/135))
- Two writers appending to one run at the same moment no longer lose rows. `Store.append` named
  its part one past the highest it had read and renamed a shared temporary file into place, so
  two writers (two processes, or two `Store` objects, such as a sweep and a `--resume` of the
  same run) could pick one name, and the second replaced the first writer's part after its
  append had returned. Each append now writes a temporary file of its own
  (`episodes/append-<pid>-<random>.parquet.tmp`) and takes the part's name with a hard link,
  which fails when the name is taken; the writer then reads the run again and takes the next
  name. No part is replaced, and the duplicate check holds across writers: of two appending one
  `(config_hash, replicate_index)`, one gets `DuplicateEpisode`. On a folder with no hard links
  (exFAT, some network shares) a writer holds `episodes/append.lock` while it names its part,
  and an append that finds it held for ten seconds is refused and names the file. A part is in
  place whole or not at all, as before; a `.tmp` file a killed writer left is never read, and a
  later append removes one over an hour old whose process is gone. Rows, the schema and the
  part names one writer gives are unchanged, and so is every stored run.
- A condition read back from the store is the condition the sweep passed. Every number came
  back as a float, so a sweep that passed `3` got `3.0` from `Store.read`, `inspect --json`'s
  `reproduce`, the Python line and the `sweep --try --config` line `inspect` prints, and the
  call made from a stored config passed the rollout a `float` where the sweep passed an `int`.
  A row's condition is now read from the conditions its run's manifest holds
  (`environment["sweep"]["configs"]`), which every sweep since 0.1.0 has written as passed, so
  this holds for runs already stored. Nothing written changes: the `config` column still holds
  every number as a float and `config_hash` is as it was. What changes for a reader: a whole
  number in a condition is an `int`, and text built from it reads `3` where it read `3.0`
  (`inspect`'s config line, a report's and a tree's condition labels, a saved comparison's
  `condition` text). A row whose condition the manifest does not list, as in a run another
  tool wrote, reads as before, and so does a reader of the Parquet parts themselves.
- A second sweep in one process runs the agent's code as it is on disk. A sweep keeps the
  modules it imported, so in the terminal app, or from Python with two sweeps in one process,
  "sweep, edit the agent, sweep again" ran the first sweep's code twice and the comparison read
  `no significant change`, while the second run's manifest recorded the edited file's digest.
  Before a sweep imports its target it now checks the modules loaded from the spec's folder
  against their files; when one changed since the last sweep, every module from that folder is
  imported again, and what those modules held in memory starts over. With no change nothing is
  imported again. Installed packages, Prove's own modules and `__main__` are never imported
  again. Not covered: a folder with no `__init__.py`, whose modules stay as first loaded when they
  are imported as `from folder import module`. A typed command is a process of its own and was not
  affected.
- Two ways a note got past the note rule are closed. A note may no longer hold an invisible
  format character (Unicode category Cf), such as U+202E, which shows `gnp.exe` as `exe.png` on
  a terminal, the other characters that reverse or isolate the direction of text, the direction
  marks and the zero width space; the zero width joiner (inside an emoji) and the zero width
  non-joiner (Persian, the Indic scripts) are kept. `sweep --note` refuses such a note, and one
  already stored reads as no note on every face, its manifest left as it is. And a saved
  comparison's or check's `note_a` and `note_b` are read back by the same rule, so a note
  written into the saved file by another tool that the rule refuses is in no result.
- The `verdict rule` line under a comparison's verdict gives the count Holm's step-down ran over.
  The verdict has counted a condition over a rise and a fall of every row since 0.7.0, twice as
  many tests as there are rows, and the line still gave the number of rows: with 18 rows it said
  "Holm, q 0.05 over 18 tests" and now says "Holm, q 0.05 over 36 one-sided tests, a rise and a
  fall for each of the 18 rows". Only the line changed, on every face that prints it (`diff`,
  `check`, `report.md`, the page and the terminal app); no verdict, count or key did. The line's
  second half, the flags' false discovery rate over the rows, was right and is as it was.
- The README's opening no longer reads a detection limit as a bound on the change. It said Prove
  tells you whether failures "did not move by more than it could have detected"; a limit is the
  smallest change Prove would have counted 4 times in 5 had that condition alone changed, and a
  condition that did not count can still have moved by more. The opening now says that, in the
  words `docs/concepts/what-the-statistics-claim.md` uses.
- An event's `max_mde_unchanged` reads every condition that did not move. It was the largest
  limit among the unchanged conditions whose `mde` is a number, so two kinds of condition were
  left out of a number read as "the largest change the unchanged conditions could have hidden". A
  condition with no limit in either direction (too small to flag at all, say) could have hidden
  any change: with one, the value is now null, `max_mde_unchanged_cell` names the first of them,
  and the new key `n_unchanged_without_limit` (in `by_event.<event>` of `diff --json`, `check
  --json` and `comparison.json`, always present) counts them, which tells this null from the null
  of an event whose every condition moved. A condition with a limit one way only (at 1 failure in
  100 a rise has a limit and no fall could be caught; its `mde` is null) now enters with the
  larger of that limit and the room of the way it cannot catch, the most it could have hidden: in
  one stored quickstart pair of 100 replicates `timeout` reads 0.183 where 0.7.1 gave 0.123. When
  the condition with the largest number has a limit on a fall only, the report's and the page's
  line say it could see no rise and name no count of rises. An event whose unchanged conditions
  all have an `mde` is unchanged, and so are the verdict, the flags and `max_mde`. A reader that
  took null to mean "every condition moved" should read the count first.
- A comparison of two runs whose horizons differ no longer turns a budget outcome into a change.
  An outcome a run gives when an episode reaches its budget, a timeout say, is stamped at the
  run's own horizon. Both runs were read up to and including the shorter horizon, so the run with
  the shorter budget kept those outcomes while the other run's same episodes were still running
  at that time: one agent run twice on the same seeds, with a budget of 20 steps and then 30,
  read `safer` on `timeout`. When the horizons differ, an episode that reached the shorter one
  now counts as still running there in both runs; the same two runs read `no significant
  change`. Such a comparison says so in a `horizons` line under the verdict, its `cut` line
  counts the rows that reached the horizon as well, and `diff --json`, `check --json` and
  `comparison.json` carry the two new keys `horizon_a` and `horizon_b`, each run's own horizon,
  present only then. The tree and the attribution of the Python package cut the same way. Every
  count, share, p-value, limit and the verdict of a comparison across different horizons can
  differ from 0.7.1's, and a reader that recounts `n01` and `n10` from `conversations.pairs`
  counts an ending on `horizon` only in a document without `horizon_a`. A comparison of two runs
  with one horizon is unchanged.
- The power gate passes a number of replicates only when every larger number passes too. The
  power of the test for two separate samples is not monotone in the replicates: it saws up and
  down as they are added. With one condition and one event at the default `--max-mde` 0.200 it
  reaches 4 times in 5 at 102 replicates (0.8008), not at 103 to 107 (0.7749 at 103), and again
  from 108. The gate passed 102 and refused 103, so adding a replicate could get a passing design
  refused, and the replicates a refusal offered were not always the fewest. Under that test a
  number of replicates is now refused when a larger one falls short: the refusal says which, and
  `replicates_needed` is the fewest from which every number passes (108 there, from any smaller
  number). What changes: a sweep at one of those few numbers (102 there; 188 with 18 tests; 199
  with 27; 238 and 239 with 100; 404 to 408 for one test at `--max-mde 0.1`) is refused where
  0.7.1 planned it, and a partial run planned at one is refused on `--resume` until it is given
  the `--max-mde` the refusal offers. What does not: each number's own reading, so `design_mde`
  and the refusal's `mde` are the exact limit of the replicates asked for, and in such a refusal
  that limit is just under the accepted change; the paired test's reading, which showed no such
  gap; every design that passed with all larger ones; and no key is added, renamed or removed.
  The read of the larger numbers ends at every power under 1: it stops at a number that falls
  short, or at one whose worst power clears the target by a margin, or by 19 parts in 20 of what
  the target leaves to 1 where the margin would ask for a power above 1. Every command asks for
  4 times in 5, where that changes no answer; the private `_limits.design` now refuses a power
  that is not above 0 and below 1 with `ValueError`.
- `serve --fix` and `report --fix` state the limits of the slice they show. Under each event the
  page and the report print the least sensitive condition among those that did not move, and
  `serve --json` carries it as `summary.events[].limit` and `panels[].mde_unchanged`. With
  `--fix` they show only the conditions that hold a key at one value, but the line was taken from
  the whole comparison's `max_mde_unchanged` and the condition that has it. When that condition
  was outside the slice, 0.7.1 gave its number to a condition of the slice: "could only have seen
  a rise of 45pp or more" of a condition whose own limit is 12 points. The line is now read over
  the conditions shown, by `max_mde_unchanged`'s rule: when one of them has no limit in either
  direction it is named with its reason and the number is null; otherwise the number is the
  largest change one of them could have hidden, a condition with a limit one way only entering
  with the larger of that limit and the room of the way it cannot catch. The second line of the
  block, "Worst-powered cell overall", is read over the conditions shown too, and "All N compared
  conditions moved significantly" counts them and is said only when every one of them moved.
  What changes: those lines and the two `--json` blocks, under `--fix`, when the condition they
  were taken from is outside the slice. What does not: a page or report without `--fix`, every
  condition's own limits and verdict, the comparison's verdict, and `max_mde_unchanged` in
  `diff --json`, `check --json` and `comparison.json`; no key is added, renamed or removed.
- The summary line of `serve` names the way its limit is about. It said the least sensitive
  unchanged condition "could only have seen a rise of N or more" of every condition with a limit,
  also where N is the condition's limit for a fall: a condition whose share in the baseline is
  above one half, or one with no room to rise. It now says "a fall of N or more" there, as the
  line under the event's table already did. With or without `--fix`; the number, the condition
  named and the label are unchanged.
- A span attribute under the prefix the earlier private builds used is stored as the same key
  under `poisson_prove.` on every span, not only on one imported from OpenTelemetry. On a span
  made with `record()`, or in a trace a rollout returns, the log-probabilities key under that
  prefix stayed in the stored envelope, where `poisson_prove.logprobs` is stored with the
  observation bodies; it is now stored with them too, and the run and episode stamps under that
  prefix stay in the envelope whatever their size, as `poisson_prove.run_id` and
  `poisson_prove.episode` do. The key keeps the name it was given.
- `sweep --resume` runs no fewer replicates than the run was asked for. It planned with the number
  the spec gives, so a run started with more `--replicates` than its spec gives, stopped, and
  resumed without `--replicates` was marked complete with uneven conditions: started with
  `--replicates 10` over a spec that says 4 and stopped after 12 rollouts, a plain `sweep --resume`
  ran 2 more and left 10 rows in one condition and 4 in the other. A resume now runs at least the
  number the run recorded: the one it was started with (`environment["sweep"]["replicates"]`) or,
  for a run an earlier resume grew, the number that resume was asked for. A resume that grows a run
  now records that number before it runs anything (`environment["replicates_asked"]`), so a stop, an
  error or a refusal during it does not lose the number; for a run an earlier version grew, it is
  the largest a resume recorded at its end (`environment["resumes"]`) and never fewer than the
  replicates already stored. A spec or a `--replicates` that gives more still
  grows the run, as before; a `--replicates` that gives fewer is refused, exit 1, before the target
  is imported, and the refusal's `next:` line is the same command without it. A run whose manifest
  records no replicates resumes with the spec's, as before. The `next:` line a stopped sweep prints
  already carried the run's `--replicates`, so a resume typed from it was right.
  `poisson_prove.executor.plan` with `resume=` refuses a spec that gives fewer replicates than the
  run's, as it refuses one with another target.
- The line a stopped or failed `sweep --resume` ends with counts what is kept against the whole
  run. It counted against the rollouts that resume had left, so it could say `13 of 12 rollouts
  kept`.
- A sweep whose target raises an error when it is imported is refused, whatever the error: exit 1,
  nothing written, in the words `sweep --dry-run` uses, with the traceback in the errors log. A
  `SyntaxError`, a `KeyError` or a `NameError` there ended the sweep as an unexpected failure, exit
  3, where the dry run refused it. A target that calls `sys.exit` at import still ends the sweep
  with exit 3.
- On a cloud account, a stop signal that came while a batch was being written lost that batch, and
  one that came after the last batch had finished ended a finished sweep as interrupted, exit 130.
  The batch is now stored before the stop, and the finished sweep ends `done`, exit 0.
- A Ctrl-C taken just after a batch was written could end the sweep with a duplicate-row error and
  exit 3; it now ends as an interrupt. A write that failed is no longer tried a second time, so the
  error reported is the first one.
- A second Ctrl-C during the stop could lose the rows being written. It now waits until the rows
  and the run's `interrupted` line are written.
- An interrupted sweep could say "nothing was written" when its run and rows were in the store,
  also when the Ctrl-C came after the last conversation had finished; a sweep that had finished now
  ends `done`.
- A rollout that caught the interrupt kept the sweep running to its end.
- A sweep ended by SIGTERM during `--dry-run` or `--try` left the process it had started running. A
  stop signal that arrived while such a process, a rollout's process or the capture check was being
  started could be dropped or leave that process running; all three signals are now held until the
  process can be ended.
- Under `--episode-timeout`, a conversation whose process died without reporting failed the whole
  sweep; it is now one errored row. A Ctrl-C that reached that process first could be stored as an
  errored row.
- Under `--episode-timeout` with `[capture]`, a capture check whose process ignored SIGTERM raised
  an error; it is now ended with SIGKILL.
- On a cloud account, a sweep started with SIGHUP ignored (`nohup`) was stopped by SIGHUP.
- A sweep that failed unexpectedly after its run was written left the run's `events.jsonl` with no
  closing line; it now ends with `interrupted` carrying the error, as a failure Prove names does.
- In the terminal app, a stop during a sweep's last conversation left with exit 130 beside a
  complete run; the app now shows the run as done. A sweep the app stopped counts every stored row
  in its `interrupted` line, as the command line's does.
- A cloud sweep whose spend reached `stop_cost` before its job had started is reported as the
  spend stop it is. The launcher could be interrupted before it was ready to report, and the
  sweep then said the cluster had refused the run. The cluster was stopped either way.

## 0.7.1 — 2026-12-11

### Added

- Promises for the Python names other tools read, on `docs/stability.md` under "The Python
  names". They keep under the page's rule: within `/1` a name only gains, and none is renamed,
  removed or changes its meaning.
  - Ten names of `poisson_prove.stats`: `wilson`, `WilsonInterval`, `fisher_test`,
    `interval_rd`, `mde_two_proportion`, `holm`, `kaplan_meier`, `KMCurve`, `POWER` and
    `WILSON_LEVEL`, with what each call takes by place and by keyword and what it gives: among
    them that `holm` and `kaplan_meier` take tuples of plain Python values, and that
    `mde_two_proportion` gives `NaN` at a share of 1 and exactly `1.0 - p_a` when even the largest
    rise would not be caught.
  - The store's write path: `Store.create_run`, `append`, `mark_complete`, `count`, `runs` and
    `tally`, `EpisodeRecord` with `from_episode` and `errored`, `StoreError`, `RunManifest` and
    `RunTally`; `sampler.SweepSpec`; `chaos.position`; `trace.from_otel` and `trace.KINDS`.
    `executor.plan` has a weaker promise: it stays where it is, and a move or rename is warned of
    one release before it lands. `sampler` and `executor` stay private modules apart from these
    two names (`docs/python.md`).
  - What a stored span holds: its twelve fields and their types; that `Store.read(run,
    meta=False, trace="envelope")` gives each row's envelope in a last column, `trace`, and that
    the envelope is the full trace less each span's `input` and `output` and the attributes routed
    out of it; which attribute keys are read into a field, which are routed out (and a value over
    8,192 bytes, and a cut value's wrapper), and what else stays in `attrs` or is left out of it,
    case by case: the older spellings an import reads, a span made with `record()`, `error.type`
    on a span without an error status, the import's own two attributes and what `[capture]` drops
    with `content = false` (`docs/stability.md`, "Stored spans"). The keys routed out are a closed
    list within `/1`. The keys read into a field are an open list: a later release may read more,
    and a key it starts to read into a field is also kept in `attrs`, so no reader loses an
    attribute it saw. An imported span with an error status has as its `error` its status message
    when it has one, else its `error.type`, else `STATUS_CODE_ERROR`, as in 0.7.0. An envelope
    stored by a build before 0.1.0 comes back from the envelope read as it was stored.
  - The page bundle a report links (`style.css` and `ui.js` in `poisson_prove/_ui_bundle`), and
    that a saved table's nine key columns come first and extra columns may follow them.

### Changed

- `poisson-prove --version` and `python -m poisson_prove --version` answer before the command's
  own modules load: numpy, pandas, pyarrow and scipy are no longer imported to print the version
  line, so the first `--version` after an install is fast. The line is unchanged. The console
  script now starts in `poisson_prove._start:main`, which hands every other command to
  `poisson_prove.cli:main`.

### Fixed

- A comparison or an attribution read at a level above 0.5 (`--q 0.8`, say) could count a
  condition whose share fell as a rise: above 0.5 both of a condition's one-sided adjusted values
  can be below the level, and the rise was looked at first. A `diff` could then say `worse` while
  the cell's own direction was `lower`, and `check --fail-on worse` passed. A condition now counts
  once, in the direction of its smaller one-sided p-value, in `diff`, `check` and an
  attribution's rows. Below 0.5 nothing changes.
- `poisson_prove.attribution.read_plan` refuses, as `gate` and `attribute` now do, plans 0.7.0
  could not judge. In 0.7.0 a budget of more than one stage or of none, and a plan with no event,
  made `gate` and `attribute` raise `ValueError`, and a `q` outside 0 to 1 made both raise
  `DiffError`. Now a budget of fewer than one stage is `plan_invalid` with `plan_budget`; more
  than one stage, or a stage other than 0, on the `flat` mode, and the `bisection` mode, are
  `mode_not_built`; another mode is `plan_invalid` with `mode`; no event and a `q` outside 0 to 1
  are `plan_invalid` with the key. An event named twice was answered in 0.7.0 (or refused
  `event_kind_conflict` when its two kinds differ), and a tested change named twice was refused
  `pins_not_isolated`; both are now `plan_invalid`, with `events` and `tested`. A candidate the
  plan did not test that it also tests, names twice, gives a key that is not text, or holds
  other than `before`, `after` or null is `plan_invalid` with `not_tested`. It also refuses a
  `power` outside 0 to 1 and an `accepted_change` of 0 or less or over 1 (`plan_invalid`), which
  were read and gave a word at a power or a change that means nothing. `gate` and `attribute`
  refuse a `q` so small that a row's level over the runs' family comes out as zero (`plan_invalid`,
  `q`), on which they raised `DiffError`. A pin list that gives its `arm`, null included, must name
  its own arm, and one that gives its `candidate` as text must name its own (`pins_not_isolated`);
  a null `candidate` names none. So two `only-<key>` arms' lists swapped whole are refused when
  they give their `arm` or their `candidate`.
- `poisson_prove.trace.from_otel` handed JSON text (`str` or `bytes`) returned an empty trace and
  said nothing, as a string iterates as its characters. It now raises `TypeError`, saying to parse
  the text first; a parsed payload, an OTLP/JSON mapping or a list of span mappings, is read as
  before.
- `gate`'s docstring and `docs/python.md` said it saves nothing. It saves no result, but like a
  comparison it adds the runs it read to `~/.cache/poisson-prove/compared.jsonl`, as `attribute`
  does on every call.
- `docs/stability.md`, `docs/artifact-format.md`, `docs/attribution.md` and
  `docs/cli-look-notes.md` corrected where they said more or less than the code does: which keys
  of a comparison and a check can differ from 0.6.0's for the same two runs; `verdict_limit` and
  `n_verdict_only`; which keys of an attribution's plan are required, checked or kept as given,
  when `no_offset_assumed` and `gate_blind` are stated, and an unnamed run's `run_name` in its
  `peeking`; when `diff` on an attribution's two gate runs gives the gate's word; what a
  `sweep --try` exit 1 says about whether the rollout was called; and the places Prove's printed
  lines and exit codes differ from the shared command-line rules.

### Corrections to the 0.7.0 entry

- It said `verdict_limit` does not change from 0.6.0's. It can: it is read over the conditions
  the verdict does not count, and a condition that counted in 0.6.0 may not count now.
- It said a condition that counts does so in the direction it did in 0.6.0. Above a level of 0.5,
  0.7.0 could count a condition that fell as a rise; 0.7.1 fixes that (above).
- It said `diff` on an attribution's two gate runs counts the conditions the gate counts. That
  holds when `diff` is read at the level the gate was tested at (the plan's `q` over the attempts
  planned when a sequence was declared), the two runs hold only the plan's scenarios, and no
  condition of the plan has every episode errored in either run.
- Under the log-rank test a condition's one-sided p-values are taken the way its hazards moved,
  which can differ from the way its share at the horizon moved.
- Besides `check --fail-on`, `check` without it, `compare.check` and `compare.diff` follow the
  new rule, so a check's `passed`, its `verdict`, its sentence and its exit code (0 where 0.6.0
  gave 4) can differ for the same two runs, as can a comparison's `comparison_verdict`,
  `sentence`, `fragility_note` and the cells and summary of `serve --json`. A saved check's table
  also gains the metric `q_holm_one_sided`. For a comparison saved before 0.7.0 the dashboard and
  the terminal app show `q_holm` alone, as it has no other value; the terminal app shows Holm's
  value on a condition's own screen, not in its conditions table.
- It said adding attribution changes no existing command or saved result. `gate` saves nothing
  and `attribute` saves only its own result, but both add the runs they read to the record
  comparisons keep, so a partial run an
  attribution read and that is resumed later is marked as resumed after a comparison, and later
  comparisons of it carry that `peeking` mark. This is by design: an attribution reads the run's
  results as a comparison does. It also said `docs/artifact-format.md` gives every key; the plan's
  nested values and the result's `arms` entries are kept as the writer and the caller gave them,
  so a key added there is kept too.

## 0.7.0 — 2026-12-09

### Changed

- A comparison's verdict word counts conditions by Holm's step-down over both directions of every
  condition: each condition is tested for a rise and for a fall apart, and the step-down runs
  over all of those tests. This is the rule an attribution's gate counts by: `diff` on the gate's
  two runs, under the paired test with the gate's events, their kinds and its `q`, counts the
  same conditions the same way, so when the gate moved it gives the gate's word. A comparison can
  now read `worse` where 0.6.0
  read `trade` (or `safer`, or one direction word where it read `mixed`): 0.6.0 ran the step-down
  over the two-sided tests, which bounds the chance of counting a condition that did not move,
  but bounds the chance of a word in the wrong direction only when the tests are independent.
  Over both directions that chance is at most `q` however the tests depend on each other.
  Whether anything counts does not change, so neither do the two nothing-moved words, the
  detection limits or `verdict_limit`; no condition counts that did not count in 0.6.0, and one
  that counts does so in the direction it did. `verdict_rule` reads `holm-one-sided`. Each cell's
  `q_holm` and `holm` keep their 0.6.0 meaning (Holm over the two-sided p-values), and each cell
  gains three keys for what the verdict reads: `q_holm_one_sided`, `holm_one_sided` and
  `holm_one_sided_direction`. Under the paired test the one-sided p-values are the test's own;
  under Fisher's test and the log-rank test they are half the two-sided p the way the condition
  moved and one minus that half the other way. What describes the verdict follows it:
  `check --fail-on`, the counts `n_holm_higher`, `n_holm_lower`, `n_holm_worse` and
  `n_holm_safer`, `n_flagged_only`, and `fragility` with `fragility_flips`, which can differ from
  0.6.0's for the same two runs. The dashboard and the terminal app show the Holm value the
  verdict read with the two-sided one beside it, and the saved comparison's table gains the
  metric `q_holm_one_sided`.

### Added

- Change attribution, from Python: `poisson_prove.attribution` says which single changes of a
  change set moved the agent in replayed runs. A gate compares the runs with every change applied
  against the runs with none. When it moved and two or more changes are tested, each change's own
  runs are compared with the runs with none, and a change is named when one of its rows counts;
  with one change tested, the gate is that change's test. A change set in which nothing changed
  names a change at most `q` of the time. `docs/attribution.md` says what is computed and what it
  assumes. There is no command for it in this version, and adding it changes no existing command
  or saved result.
- Two functions in `poisson_prove.stats`: `one_sided_p`, the paired test read one way at a time,
  and `holm_directional`, Holm's step-down over both directions of every row.
- A new kind of saved result, `attribution`, under `.poisson/artifacts/attribution/<id>/`: its
  descriptor and `attribution.json` (`poisson-prove.attribution/1`), with no table and no chart.
  `docs/artifact-format.md` gives every key. `runs`, `diff`, `check`, `report`, `serve`, the
  dashboard and the terminal app pass over it.
- `poisson_prove.attribution`'s names and the two `stats` functions are among the Python names
  that keep (`docs/stability.md`).

## 0.6.0 — 2026-12-06

### Added

- `docs/stability.md` says what a tool that reads Poisson Prove can rely on: the keys of
  `diff --json`, `check --json`, `sweep --json` and `runs --json`, which only ever gain optional
  keys until a `/2`; the verdict words; the exit codes; the first two words of `--version`; and
  that `diff --json`, `check --json` and `runs --json` print the same bytes for the same store and
  command on one machine.
- `Store.read`, `Store.manifest` and their columns and fields are documented as the public way to
  read stored conversations from Python, and `poisson_prove.plain.CONFIDENCE_THRESHOLDS`,
  `poisson_prove.plain.TOO_SMALL_TO_TELL` and `poisson_prove.stats.DEFAULT_Q` are public.
- `runs --json` gives each run's `run_salt`, `target`, `tally`, `outcomes` (how many
  conversations ended in each outcome) and, for a run swept by this version on, `cost`. With
  `--baseline` (`runs --json --baseline`) it also gives, for a complete run that declares failures
  or successes and holds at least one conversation with an outcome, `baseline`: the smallest rise
  and fall a paired comparison of the same size would catch in each condition. `sweep --json`
  gives `run_salt` and `target_file` (the file the rollout was loaded from; printed, never
  stored) in a plan, a refusal, a finished sweep and one stopped after work started; `outcomes`
  in a finished or stopped sweep; and `baseline` in a finished sweep whose run is complete,
  declares failures or successes and holds an outcome. `sweep --try` prints none of the four.
- `diff --json` and `check --json` name the two runs they compared (`runs`, `run_names`) and give
  what each was priced at (`cost`). So do the `comparison.json` and `check.json` this version
  saves, and `compare.diff` and `compare.check` from Python. `diff --json --conversations` lists
  every conversation with its outcome in each run, matched by seed; it is null when the two runs
  do not share their seeds (`seed_identity_match` false).
- `sweep --try --config JSON --seed N` calls the rollout once on the condition and seed you give,
  as a stored conversation was called, and is not sized by the power check; either option may be
  given alone. `--config @PATH` reads the object from a file. `sweep --try --json`'s `try` object
  gains `in_spec`, whether the condition is one of the spec's. With a named case the trial also
  prints a `case` line, and after a good call its `next:` is `poisson-prove sweep --dry-run` (with
  the spec, target and store typed) rather than the sweep itself. `inspect` prints that command
  for the first episode it shows, when the run recorded its target, as a `next:` line under its
  two Python lines; `inspect --json` does not print it.
- `poisson_prove.store.config_hash` is named among the Python names a tool can rely on: a
  condition's cell key, the value a stored row carries as `config_hash`.

### Changed

- `sweep --try` with `--config` or `--seed` records the call as the spec's `[capture]` table
  says, as a sweep does, so its `try` object holds the trace and counts the model calls. A `--try`
  with neither is as before.
- With `--json`, a `sweep --try` whose call was made and did not end in an Episode the sweep could
  store now prints one document on stdout, with verdict `failed` and a `call` object saying how it
  ended. The `error:` and `next:` lines and exit 1 are as before. A tool that took an empty stdout
  to mean the call failed should read the exit code.
- Without `--json`, a target that calls `sys.exit` during a sweep (at import or in a rollout) no
  longer ends Prove with the target's own exit code: the sweep exits 3 with one `error:` line
  naming the errors log, as it already did with `--json`.
- With `--json`, a sweep the power check refuses now prints one document on stdout, with verdict
  `refused` and the numbers the refusal is about (`replicates_needed`, `offered`, and
  `earlier_run` when the run you paired with is the short one). The `error:` and `next:` lines
  and exit 1 are as before. A tool that took an empty stdout to mean refused should read the
  exit code.
- A new run's manifest records what its opening plan priced it at (`environment.cost`): the rate
  and basis its spec's `[cost]` declared, each null when the spec has none, and the plan's compute
  estimate. It is written on every new run; the artifact format is 1.3. Runs made before are read
  as they are.
- `poisson_prove.plain` is no longer listed as private; `build_summary` is, and has left its
  `__all__`.

### Fixed

- `inspect`'s second Python line writes the config as Python (`True`, `False`, `None`, strings in
  double quotes), so it runs for a config with a boolean or a null; 0.5.0 wrote it as JSON, and
  the line raised `NameError` when run.
- `diff --json`, `diff --full`, `diff --save`, `diff` with a tree option (`--by`, `--depth`,
  `--permutations`, `--seed`, `--max-group-mde`), a two-run `report` and `serve` under the paired
  test no longer exit 3 with a `ZeroDivisionError` when a condition both runs hold has no
  replicate in common; 0.5.0 had the crash. The tree keeps that condition as one of its units with
  no matched pairs and a change of 0.0, the change its cell under the paired test already printed.
- A sweep the power check refuses because no change its worst base rate leaves room for reaches
  the power there (a lone condition can still be flagged) says so in words; 0.5.0 printed "a change
  of nan" on its `error:` line. Under `--json` the refusal's `mde` is null.
- A local sweep run from Python (`core.start` or `core.resume`, the executor, or `cli.main` in
  your own process) no longer leaves the `[chaos]` fault armed when it returns. The arm was kept
  for the life of the process, so a second sweep there with another fault, or none, ran as the
  first one's arm and recorded its fault, and `httpx` stayed patched after the sweep, after a
  Ctrl-C too. The sweep now disarms what it armed on every way out.
- A Ctrl-C that lands while Prove is starting a process in a session of its own (the cloud
  check's probe, an AWS CLI read, the cluster launcher and CLI, a trial call, the target's import
  check) no longer leaves that process running. The interrupt is held until the process is
  started, the process is killed, and then the interrupt goes on as before. On a busy machine the
  window was wide enough for the cloud check's Ctrl-C test to find its probe still running.

## 0.5.0 — 2026-11-27

### Added

- `poisson-prove init --demo` writes a small support bot that needs no key and no network, to set
  Prove up on and try the whole loop with; `--with-setup` also writes the two files a coding agent
  would. The README and docs link `examples/your-first-real-agent/`, a small agent on a real
  model, and say what it needs: an OpenAI API key, the `agent` extra and a network (#3).
- `poisson-prove sweep --try` calls the rollout once, on this machine, and says how it ended; it
  stores nothing (#5). It checks the spec as `--dry-run` does, asks before the call (`--yes`
  answers it), and exits 1 with the file and line of a raise when the call does not end in an
  Episode a sweep could store. What the rollout prints goes to stderr.
- `poisson-prove sweep --try` says how many model calls the one call made, and their tokens, when
  your rollout returns a trace, and what that count comes to at the sweep's size. With no trace it
  says `not counted`. In `--json` the `try` object gains `model_calls` and `tokens`. Nothing is
  stored, and no line turns tokens into dollars: Prove carries no price list.

### Changed

- The plan no longer prints `$0 (local)`. A sweep on this machine says your agent's own calls are
  not priced, and Modal's and the cloud's lines say the same beside their compute estimate.
  Declare what a rollout costs under `[cost]` in the sweep spec (`usd_per_rollout`, with an
  optional `basis`) and the plan multiplies it out, the rate printed as you wrote it;
  `usd_per_rollout = 0` says the agent costs nothing, which the example and the demo now declare,
  so their plans still read `$0`. In `--json` the plan gains a `cost` object (`compute_usd`,
  `agent_usd_per_rollout`, `agent_usd`, `agent_basis`, `total_usd`, `cap_usd`), and the
  `sentence` of a plan on this machine changes with its first line. Prove 0.4.0 and earlier
  refuse a spec that has a `[cost]` table, so a spec `init --example` writes with 0.5.0 needs
  0.5.0 to read it.
- `--max-cost` holds everything the plan priced, on every backend: on this machine it is accepted
  when `[cost]` is declared, and refused when it is not, since there is nothing for it to hold;
  with `[cost]` on Modal or a cloud account it holds the compute estimate plus your agent's
  declared calls, and without `[cost]` it holds compute alone, as before, and the plan says
  `compute only` beside the cap.
- The setup skill writes your cases as the one axis, and another axis only for what you asked to
  compare; it lists the others it saw and what each would multiply the rollouts by. Its hand-over
  says the plan does not price your agent's calls, and which outcomes `diff` leaves out.
  `init --agent` prints one more line: to compare more than your cases, add it to the prompt in
  your own words.
- `diff` and `report` name the outcomes they left out, on the `inferred:` line, when no event was
  given: the outcomes the runs declare or hold that are neither a failure nor a success.
  `diff --json` gains `left_out`.

- The setup skill `init --agent` writes now asks before calling your agent once with
  `sweep --try`, hands over as ready or not ready, and gives you the whole loop: the sweep
  before, the change, the sweep after on the same seeds with `--pair-with`, and `diff` (#5).
  `init --agent --repo DIR` says where to open your coding agent when `DIR` is another folder.
- After a complete sweep of your own agent, `next:` is the sweep that pairs with it, naming the
  run, after a `then` line that says to change your agent first.
- A sweep that is not paired with an earlier one is now sized for the paired sweep that follows
  it: its plan gives both readings and refuses a design either cannot pass, so `sweep --pair-with`
  on the same spec and replicates is never refused for its size (#6). A paired sweep whose earlier
  run is too small says so and offers a new baseline at the size that passes. In `--json`, the
  plan of a sweep paired with nothing carries the paired reading as `design_paired`, beside
  `design_mde` and with the same keys.
- The `agent` and `all` extras allow openai 3 (`openai>=2.20,<4`). `[chaos]` does not reach an
  openai 3 client yet: openai 3 sends through `httpx2`, and Prove hooks only `httpx`, so a faulted
  run on an openai 3 client is not faulted. Install `"openai<3"` beside the `agent` extra to use
  `[chaos]` (#71).

### Removed

- The `[burla]` install extra. 0.3.0 kept it as another name for `[cloud]` until 0.4.0, and 0.4.0
  still shipped it; it is gone in 0.5.0. Install with `pip install "poisson-prove[cloud]"`. An
  install made with `[burla]` now has no cluster software, and the first cloud sweep says to
  install `[cloud]`.

### Fixed

- The terminal app no longer hangs on a store path more than twice as long as the window is wide.
  The header's span for the store started before the row, and the app sat at full CPU on its first
  screen; every release since 0.1.0 had it. A store too long for the room the header's title
  leaves is now cut in the middle with `…`, and the screen below prints it whole.

## 0.4.0 — 2026-11-16

### Added

- **`sweep --note TEXT` records what changed for a run**, such as
  `--note "retry each tool call once"`, and every place that shows a comparison's before and after
  shows each run's note with it: `diff` and `check` print `before note` and `after note` under the
  runs' lines, `report` writes them into `report.md` and `receipt.html`, `runs` gains a last
  `note` column, `inspect` prints the note under its first line, and the dashboard and the
  terminal app show it on the run and on the comparison. In `--json` the notes are `note_a` and
  `note_b` on a comparison and `note` on a run. A note is one line of 1 to 200 characters with no
  tab or other control character; one that is not is refused before anything is written. A
  resume keeps the run's note, and `--resume` with `--note` is refused. A note another writer
  stored that `sweep` would have refused reads as no note, so no command prints a line break or a
  terminal escape sequence from one. A run with no note prints exactly what it printed in 0.3,
  JSON included (#4).
- The artifact format's 1.2: the run manifest's optional key `note`, and the optional keys
  `note_a` and `note_b` of a comparison and a check. A reader that does not know them ignores
  them.

### Fixed

- Appending one row at a time to a large run no longer reads every earlier part on each append.
  A `Store` now reads each part of a run once and after that only the parts that are new, so the
  cost of an append no longer grows with the run, and a run stored row by row no longer costs the
  square of its rows. Duplicates are refused as before, and the rows, the schema and the part
  names on disk are unchanged (#33).

## 0.3.0 — 2026-11-13

### Changed

- **Sweeps run on your own cloud account with `--backend cloud`**, and Prove now starts the
  cluster, sets its shape, and stops it when the sweep ends, on success, on failure and on Ctrl-C.
  `--backend burla` and the `[burla]` table are replaced: `--backend burla` is refused with the new
  name, a spec with `[burla]` is refused naming the move, and `poisson-prove where cloud` rewrites
  the table. Install with `pip install "poisson-prove[cloud]"`; `[burla]` installs the same until 0.4.0.
- A cloud sweep's stop reads your account as well as the cluster software. Once the software has
  stopped, Prove reads the instances tagged as the sweep's nodes (`aws ec2 describe-instances`),
  terminates any still running, such as one whose launch was on its way when Ctrl-C stopped the
  boot, and waits up to 2 minutes until every node is terminated, so a sweep started right after
  is not refused on the account's vCPU quota. The `stopped` line counts the nodes that started.
- A cloud start that your account refused before any instance launched exits 1, with nothing
  started, even when the cluster software lists the refused nodes as booting: Prove goes by what
  the account shows. A start refused after a node launched still exits 3, once that node is stopped.
- When a policy on your AWS account refuses the launch, such as a spend limit with its early
  control "Stop new resource launches" on, Prove says that a policy on the account does not allow
  starting instances, and to check the account's spend limit or ask its administrator, rather
  than to sign in again. A start refused on the vCPU quota says whether the quota is too small for
  the nodes asked, or is in use, most likely by the last cluster still stopping.
- The plan prices each node's disk at the size it boots with, 20 GB or the spec's `disk_gb`, plus
  the machine's memory, and names that size ("each node's disk priced at 52 GB";
  `plan.cloud.disk_gb_priced` in `--json`). Every cloud sweep sends its disk size, so a size kept
  from an earlier sweep on the same account is not the one that boots.
- The `[cloud]` extra installs `botocore[crt]>=1.42.39`, which a sign-in made by `aws login` needs.
- **A spec runs where its table says.** `poisson-prove sweep` with no `--backend` now runs on
  your cloud account when the spec holds a `[cloud]` table and on Modal when it holds a `[modal]`
  table. In 0.2 it ran on this machine unless `--backend` was given, so a spec with a `[modal]`
  table that you swept with no `--backend` now plans on Modal. It still names the cost and asks
  before anything runs. `--backend local` runs it on this machine as before, and a spec that holds
  both tables is refused until `--backend` or `poisson-prove where` says which.
- A Modal or cloud sweep whose first batch has no outcome in any rollout stops there (#11).
- An interrupted command exits 130 even when its output pipe is closed, and the run records
  that it was interrupted (#12).

### Added

- `poisson-prove where`, a new verb, and where a sweep runs as part of setting up: `where` shows
  it or changes it, `init` asks in a terminal (`--runs-on` answers on the command line), and the
  terminal app has a page for it, behind `w`. The verb's page is `docs/commands/where.md`.
- The run manifest's `produced_by` (the artifact format's 1.1) (#17).

### Fixed

- A Ctrl-C that lands while a rollout's own process is starting, under `--episode-timeout`, or
  while the capture probe's process is starting, stops the sweep and exits 130. Before, it could
  be lost, and the sweep ran on until that process ended.

## 0.2.2 — 2026-11-08

A release of the docs alone: the package's code is the same as 0.2.1's.

### Added

- A new page, `docs/what-a-declaration-checks.md`: what a `[declare]` table records, stamps and
  prints, and what `never reached` means and does not. It held the second half of
  `docs/what-capture-stores.md` before, and the sweep spec now links to it for what `steps` and
  `gates` report.

### Changed

- `docs/recipes/in-ci.md` gives every file a GitHub repository needs to gate its pull requests on
  Prove. `make_comment.py` is given in full: it reads the `check --json` file named on its command
  line and prints the comment, and an empty file, which a refused check leaves, gets a comment
  that says so. The main branch's workflow, `prove-baseline.yml`, is given in full beside the pull
  request's, `prove.yml`, which now also posts the comment. Every action in both is pinned to a
  full commit SHA. One line says that `unresolved` and `timeout` are the support bot's events, an
  example: on the quickstart's runs `unresolved` is refused with exit 1, so name your own.
- `docs/artifact-format.md` and `docs/what-capture-stores.md` are in short sections under headings
  you can jump by, with lists and tables where a paragraph listed, and an example of each stored
  format a paragraph describes, from a real run. No fact was cut.

## 0.2.1 — 2026-11-05

### Fixed

- With `--json`, stdout is the one JSON document whatever the target writes (#28). Before, a
  target that printed put its text in stdout beside the document and the sweep still exited 0, so
  a caller got success and a document it could not parse. Now everything the target writes to
  stdout goes to stderr instead, once, as it is written: a `print` in the rollout or at import, a
  write to `sys.stdout.buffer`, `os.write(1, ...)`, the C library, a program the target starts,
  an `atexit` hook, and all of these under `--episode-timeout`. The same holds for
  `ui --open --json`, whose browser inherits stdout, and for what the Modal client or a Burla
  sweep's own process writes. The document, the exit codes and everything without `--json` are
  as they were.
- What that means for a caller of `sweep --json`: read both streams, because a caller that pipes
  stdout and stderr and reads only stdout can hang on a target that prints a lot (200 kB a
  rollout is enough; `subprocess.run(capture_output=True)` reads both); look for the line that
  starts `error: `, not stderr's first line, which can be the target's text; and with stderr a
  terminal the target sees `sys.stdout.isatty()` true, so a framework may draw there.
- A target that calls `sys.exit`, at import or in a rollout, no longer ends `sweep --json` with
  exit 0 and an empty stdout: the sweep exits 3 with one `error: ` line. Without `--json` it ends
  the process as before.
- A target that closes its stdout no longer costs `sweep --json` its document.
- `main()` called in the caller's own process with `--json` and no `stdout=` leaves file
  descriptor 1 pointing at stderr for the rest of that process, so a host script that prints
  afterwards prints to stderr; Prove's own output from later calls still goes to the process's
  real stdout. A caller that passes `stdout=` or uses `contextlib.redirect_stdout` is untouched.
- Under `--episode-timeout`, text a rollout printed and had not yet flushed is no longer lost
  when the episode's process is ended. This holds without `--json` too, where it was lost in some
  runs.
- On Burla, a rollout that writes to stdout through the file descriptor (a flushed `print`,
  `os.write`, a child process, or any `print` under `--episode-timeout`) no longer fails the
  sweep with an `UnpicklingError`, with or without `--json`. What a rollout writes stays with the
  worker.
- The dashboard no longer cuts a chart off at its panel's edge (#31). On the comparison page the
  heatmaps' last column was cut at 1,280, 1,440 and 1,920 wide, and on a phone the differences
  and limits charts and the charts on a condition's page were cut too. A chart now leaves room
  for its own padding inside its panel; a chart in a panel wider than the chart is drawn as
  before.

## 0.2.0 — 2026-11-04

### Changed

- `diff` reads in plain words by default: the verdict block, then one table of the conditions in
  the order of their axis values, each with its change and the smallest rise and fall it could
  have detected, and what the comparison left out, in words. The machine sections (the per-event
  tables by hash, the coverage table, the omnibus, the fault lines and the bound) moved behind
  `--full`, which prints what `diff` printed before. A tool that read them from the text passes
  `--full` or reads `--json`, which did not change.
- Saved comparison ids change at this minor: an id hashes the tool's major and minor version, so
  the same comparison saved again under 0.2.0 gets a new id. Comparisons saved by 0.1.x stay
  readable.
- `inspect` prints identical errors as one traceback with a count of the episodes that have it,
  each listed episode on a line of its own under it; an error none of the listed episodes has is
  counted in one line. `--json` is unchanged.
- The dashboard's comparison page shows its heatmaps on the first screen, between the verdict's
  detail lines and what the verdict rests on; the differences and limits charts stay after the
  conditions.
- The `limits` line of `diff`, `check`, `report`, the dashboard and the terminal app counts the
  rows with no limit by direction, so a row with no limit on its fall is not said to have none on
  its rise; "no change of any size" is said only of a row with no limit either way.
- The look file gains the banner section the Poisson Labs tools share, and its static UI's type
  rule lets labels (table headers, detail labels, captions) take the system's sans.

## 0.1.3 — 2026-11-04

### Fixed

- When every rollout of a sweep errored, the sweep's `next:` line suggests `inspect` with
  `--limit 3`, so the first look shows three of the failing episodes rather than every one.
- `diff`, `report` and `check` of a run in which every episode errored name that run in plain
  words and suggest `inspect` of its commonest error with `--limit 3`, one line per such run, in
  place of an error about the event set. `report` writes nothing for it.
- `report` ends with a `next:` line, `poisson-prove ui`, on the store that was typed, so the chain
  of `next:` lines has no dead end; `--json` carries the same command.
- `runs`, the dashboard and the terminal app show a complete run in which every episode errored as
  `stopped`, as the sweep did. Its manifest and `runs --json` keep `complete`, with `rows` and
  `no_outcome` carrying the fact; a partial run stays `partial`. The app's comparison screen takes
  complete runs, so it no longer offers such a run.

### Changed

- Before a release, and on every pull request, CI runs Poisson Tasks' own Prove check against
  Prove built from the tree: the check from Tasks' latest release, unedited, on a wheel built under
  a version the package index cannot hold, so the check cannot quietly test the release already
  out. A red check stops the release.

## 0.1.2 — 2026-10-31

### Fixed

- `prove ui` prints its address as soon as the viewer is listening. It no longer waits on a reverse
  lookup of its own host name, which took 35 seconds on some machines, among them GitHub's hosted
  macOS runners.

## 0.1.1 — 2026-10-30

Prove's Burla backend now runs on Burla 1.8.4, the first Burla client with private mode, in which
a cluster in your own cloud account never contacts Burla's servers.

### Changed

- The `[burla]` extra pins exactly Burla 1.8.4, in place of 1.8.2. The backend is still
  experimental.
- The plan's `Traffic` line says that code, inputs and results go through Burla's relay unless the
  cluster's head runs in private mode (`BURLA_PRIVATE=True`), and directly between your machine
  and the nodes when it does. Burla 1.8.4 no longer has the `DISABLE_BURLA_RELAY` switch the line
  used to name.
- When no node is running, the error also says how to start a cluster in private mode: through
  the coordinator's localhost API, `POST /v1/settings`, then `POST /v1/management/cluster/start`.
- Prove neither sets nor checks private mode. Its Burla client is private when the environment
  Prove runs in sets `BURLA_PRIVATE=True`.

## 0.1.0 — 2026-10-29

The first public release. Prove tells you whether a change to an AI agent really changed how often
it fails. It replays the same cases before and after the change, on the same seeds, compares the
two runs condition by condition, and gives a verdict with stated error bounds and detection
limits. Python 3.11 to 3.14, on macOS and Linux.

### Verbs

- `poisson-prove init` writes `prove.toml`, a sweep spec to edit; `init --example` writes the
  keyless example; `init --agent` writes a skill and a prompt for your own coding agent, which sets
  Prove up in your repository for you to review. Prove itself makes no model call.
- `poisson-prove sweep` prints the plan, its cost and the smallest change one condition alone would
  be flagged for, refuses a design too small for the change you accept and names the replicates
  that would do, then runs the sweep on this machine, on Modal or on Burla. A stopped sweep resumes
  where it stopped, and `--pair-with` gives a sweep an earlier run's seeds.
- `poisson-prove diff` compares two stored runs condition by condition, per outcome, and names the
  method it used.
- `poisson-prove report` writes `report.md`, `heatmap.svg` and `receipt.html` for two runs, or one,
  and saves the comparison.
- `poisson-prove paired` checks that a declaration's arms replayed the same requests, then writes
  its files.
- `poisson-prove check` gates on a comparison: passed exits 0, failed exits 4.
- `poisson-prove serve` serves a read-only page comparing two runs on a loopback port, and saves
  the comparison.
- `poisson-prove inspect` prints the episodes behind an outcome, with a snippet to reproduce one.
- `poisson-prove runs` lists the runs in the store, by name and id.
- `poisson-prove ui` builds the dashboard: static pages over the store, opened from disk.
- `poisson-prove` with no verb, on a terminal, opens the terminal app over the store.

### Concepts

- The verdict is one word for the whole comparison: `safer`, `worse`, `trade` (some conditions
  safer and at least one worse), `no significant change` (no change counted, and every condition
  could have caught one of the size you accepted) or `too small to tell` (no change counted, and at
  least one condition could not have).
- A condition's flag is held to a false discovery rate (Benjamini-Hochberg); the verdict counts
  only the changes that also hold at the family-wise level (Holm).
- Every condition that did not move says how large a change it would have caught 4 times in 5,
  computed for the test the comparison used, or that it could not have caught one at all.
- Runs paired at sweep time share their seeds and are compared with the paired test (McNemar) by
  default; every output names the method it used.
- Every episode is stored in Parquet with its seed, outcome, time and trace. Runs go by readable
  names, and `latest` and `previous` stand for the two newest.
- Runs and saved comparisons are written in a documented artifact format, which the dashboard and
  the terminal app read.
- The layered report: one omnibus test over every condition, the fault lines that group them, and
  the conditions under each.
- Fault injection through a `[chaos]` table, and capture of an agent's trace through OpenTelemetry.
- A Modal or Burla worker runs the rollout's BLAS on one thread unless its environment sets a
  thread count; `threadpoolctl` is a core requirement for this.
- The Python API (`poisson_prove`) gives the same comparisons the command line prints.
- The packaged example needs no key: a mock agent and a patched version of it, swept on the same
  seeds, whose comparison reads `trade`.

### Install

- `pip install poisson-prove`. The extras are `[modal]` (Modal 1.0.0 or later), `[burla]`
  (exactly Burla 1.8.2; the backend is experimental), `[agent]` (OpenTelemetry capture and the
  OpenAI client), and `[all]`.
- Prove sends nothing anywhere beyond the backend you choose: no telemetry, no analytics, no update
  check. `serve` binds to 127.0.0.1 only.

### Renamed

- This is the first public release. Earlier private builds were called proofload; stores they
  wrote are read unchanged.
