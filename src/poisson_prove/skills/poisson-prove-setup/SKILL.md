---
name: poisson-prove-setup
description: Set up Poisson Prove in this repository so the person can compare runs of their agent before and after a change. Use when asked to set up Prove or poisson-prove.
metadata:
  poisson-setup-format: "1"
  poisson-tool: poisson-prove
  poisson-tool-version: "filled in when the skill is written"
  poisson-writes: prove_rollout.py prove.toml
  poisson-check: poisson-prove sweep --dry-run
---

# Set up Prove in this repository

## What you are doing

Poisson Prove runs the person's agent many times under conditions they choose, once before a change and once after, and says which conditions got worse, which got safer and which it could not tell apart, with stated error bounds and detection limits. You write two files that let Prove run the agent: a rollout wrapper that runs one case end to end, and a sweep spec that says what to vary. You run Prove's check, which spends nothing; then, only when the person says yes, you call the agent once on one real case; and you hand the result over for the person to review, as ready or not ready, with the whole loop for them to run. The person runs every sweep, never you.

## Rules

- Do only what these steps say. Change nothing outside the files listed under "Files you write".
- Run nothing that can spend money or call a model. The only poisson-prove commands you run are the ones
  these steps show, and the check runs with its own flag that spends nothing.
- Never pass --yes, or any flag that answers a question for the person.
- Never read, print, copy or write an API key, a token or a .env file, and never ask the person for one.
- Install nothing. If poisson-prove is not installed where this repository runs, stop and tell the person
  the install command from https://pypi.org/project/poisson-prove/.
- When something is unclear, choose the smaller change and say in the hand-over what you chose and why.
- Quote Prove's output as it prints it. Never reword a verdict, a number or an error.
- If you cannot finish, stop and say what blocked you.

### Prove's own rules

- Never run `poisson-prove sweep` without `--dry-run` or `--try`: the check and the one call of step 6 are the only sweeps you run.
- One exception to the two rules above on spending and on `--yes`: the one call of step 6, `poisson-prove sweep --try --yes`, which runs the agent on one real case at the agent's own cost. Run it only after the person said yes to that call, and pass `--yes` to nothing else.
- Never touch `prove-runs/` or `.poisson/`: they hold the person's runs.
- Change nothing outside `prove_rollout.py` and `prove.toml`, even to make the check or the call pass.
- Where sweeps run (this machine, Modal or the person's own cloud account) is the person's
  choice. Do not ask it, set it or write a table for it: the person sets it themselves with
  `poisson-prove where`.

## Files you write

- `prove_rollout.py`: the rollout wrapper, `rollout(cfg, seed)`, which runs one case through the agent's own entry point and names how it ended.
- `prove.toml`: the sweep spec: the target, the conditions to vary (the cases among them), the replicates and the outcomes.

## Steps

1. **Find the agent's entry point.** Read the code; run nothing. Find the function or command that runs one case end to end, where the model is called and through which client, what varies between cases (the prompt, the model, the tools, the temperature, retries, the set of cases), and how a case can end (a success, a refusal, an error of some type, a time-out, a guard).
2. **Write the rollout wrapper.** Write `prove_rollout.py` at the repository root with `def rollout(cfg: dict, seed: int) -> Episode`. It runs the entry point on the case `cfg` names, with the other values in `cfg` and with `seed`; it maps how the case ended to an outcome name; and it returns `poisson_prove.Episode(outcome=..., t=..., horizon=..., meta={"case_id": ...})`, the id of the case it ran in `meta["case_id"]` on every ending. When the entry point returns only its answer, with no count of its steps, return `t=1` and `horizon=1` and write `t_unit = "calls"` in the spec: one call is the whole case. When the provider fails (an error of the model's client, a time-out or a rate limit it gave up on), catch that error by its type and return an outcome of its own, `api_error`, with the error's name in `meta`: it is never a failure of the agent. When the entry point or its client takes no seed, leave `seed` unused and say so in the hand-over: two sweeps are still compared pair by pair, and what the model varies by itself counts as noise. It picks the case from `cfg`, never from `seed`. It imports nothing that calls the model when it is imported, reads no key itself (the agent's own code reads its keys as it does today), and does nothing else.
3. **Write the sweep spec.** Write `prove.toml` at the repository root with `target = "prove_rollout:rollout"`, a `target_id`, `t_unit`, and the conditions as `[axes.NAME]` tables. Each case is its own sweep axis: add one axis whose values are the case ids, as many as there are, so that one condition never runs more than one case (Prove refuses to compare a condition whose episodes report different case ids). Add one more axis for each thing the person asked to compare, in their own words in the prompt, with the values they named. Add no other axis. Every axis you add multiplies the rollouts of each sweep by the number of its values (an axis of two values doubles them), and the loop is two sweeps, so write the smallest design that answers what the person asked: the fewest axes, and for each one only the values they named. When what they asked can be read as a smaller design or a larger one, write the smaller and say so in the hand-over. Never add an axis over the model, the provider or any setting that changes what a call is billed at (the temperature, the reasoning effort, a token limit), unless the person asked for it. What else the code shows could vary goes in the hand-over, under "Axes I did not add", and not in the spec. For an agent that calls no model, also write a `[cost]` table with `usd_per_rollout = 0`, which says a rollout costs nothing; never write another figure, and for an agent that calls a model write no `[cost]` table: what a rollout costs is the person's to declare. Set `replicates = 20` for now; the check says what it should be.
4. **Declare the outcomes.** Add a `[declare]` table: `outcomes`, every outcome name the wrapper can return; then `failures` and `successes`, each from what the code shows. No outcome is in both. An outcome that says nothing of how the agent did, such as `api_error`, goes in neither list: declare it neither, and `poisson-prove check` fails a condition in which every episode ended that way, since nothing there was answered. An ending the agent is meant to reach, such as a guard that rightly refuses a case, is a success: declared neither, a condition that always ends there would fail that check too.
5. **Run the check.** Run it from the repository root, as "The check" below shows. The check sizes both sweeps of the loop from this one spec: the first sweep, and the sweep paired with it after the change, which its plan gives on the line that starts `and in a sweep paired with this one`. If it refuses because the design is too small, write the number its `next:` line gives after `--replicates` into `replicates` in `prove.toml`, and run it again. That number of replicates is enough for both sweeps, whichever of the two the refusal named. Never set a lower number because the first sweep alone would pass: the paired sweep is the one that is compared. If it refuses for anything else, fix what the `error:` line names. When it passes, go on to step 6.
6. **Call it once.** The check imports the wrapper and never calls it, so a wrapper that fails on every call still passes the check. So ask the person, in these words: "Next I call your agent once, on one real case, at your agent's own cost (its model calls for one case). May I?" Wait for the answer. On a no, or with no answer, make no call: hand over as not ready, saying the call was not made. Only on a yes, run:

   ```bash
   poisson-prove sweep --try --yes
   ```

   It calls the rollout once, on this machine, on the first condition of `prove.toml`, and stores nothing.

   - If it exits 0, it printed `ok` and the outcome the call returned. Go on to step 7.
   - If it exits 1 and its `raised in` line names `prove_rollout.py`, the wrapper is wrong. Fix the wrapper, which counts as one of the three fixes, and run steps 5 and 6 again, asking again before the next call.
   - If it exits 1 for any other reason (its `raised in` line names the agent's own code or a library, a key is missing, there is no network, a request was refused, the call ran past its limit), change nothing: hand over as not ready, quoting the `error:` line.
   - If it exits 2, the command line or a setting it needs was wrong; the `error:` line says which. Change nothing outside your two files, and hand over as not ready if you cannot fix it there.
7. **Hand over.** Do what "Hand over" below says, and nothing more.

## The check

Run this. It reads what you wrote, spends nothing and changes nothing.

```bash
poisson-prove sweep --dry-run
```

- If it exits 0, its first line starts with a word such as `plan` or `ok`: the setup passed the
  check. Go on to step 6.
- If it exits 1, it printed `error:` and then `next:` lines. Do what the `error:` line names, using
  the `next:` lines, and run the check again.
- If it exits 2, the command line or a setting it needs was wrong; the `error:` line says which. Fix
  what it names.
- Fix at most three times. If the check still fails, stop and hand over what you have, with the last
  output.

## Hand over

Stop here and tell the person, in this order:

1. A first line that says whether the setup is ready, in one of two forms: `ready: the check passed and one real call returned "<outcome>"`, with the outcome the call printed, or `not ready: <what failed, quoted>`, with the `error:` line of the check or of the call as printed, or "the call was not made" when the person said no.
2. Each file you wrote, with one line on why it is there.
3. Each axis in `prove.toml`, with its values, one line on why those values, and the factor it multiplies the rollouts by. Then the product as the check printed it: the cells, the replicates and the rollouts of one sweep.
4. Axes I did not add: up to three things the code shows could vary and you left out of the spec, each with the values it would take, the factor it would multiply the rollouts by (an axis of two doubles them), and how to add it: ask again naming it, or add its `[axes.NAME]` table and run `poisson-prove sweep --dry-run`. When the code shows nothing else that could vary, say "none".
5. The last output of the check and of the call, exactly as printed. If the call was not made, say so.
6. What they must confirm before running anything for real (the list below).
7. The whole loop, for them to run themselves, each command in its own block. When the first line says the setup is not ready, they first fix what it names and make the call themselves, until it returns an outcome:

   ```text
   poisson-prove sweep --try
   ```

   Then the loop, the same whether the first line said ready or not ready. First the sweep before a change, with a note that says what this version is:

   ```text
   poisson-prove sweep --note "before: <what this version is>"
   ```

   Then they make the change they want to test, in the agent's own code, and sweep again on the same seeds, with a note that says what they changed:

   ```text
   poisson-prove sweep --pair-with latest --note "<what you changed>"
   ```

   Then the comparison of the two sweeps:

   ```text
   poisson-prove diff
   ```

   That comparison reads what `[declare]` names: it compares each outcome declared a failure or a success, and leaves out each outcome declared neither unless it is named with `--event`. Say by name which outcomes it compares and which it leaves out, and give one block for each outcome it leaves out, with the outcome's name where this one says NAME:

   ```text
   poisson-prove diff --event NAME
   ```

   When every declared outcome is a failure or a success, say "every declared outcome is compared" and give no such block.

Do not run these commands for them: the call above was the one command you ran for real, and the loop is the person's to run.

What the person must confirm:

- The axes and their values: are these the conditions they want compared, and is every case its own value?
- The outcomes and their kinds: is each failure a failure and each success a success?
- The replicates, which the check sized for both sweeps of the loop (the first, and the one paired with it), and what running them will cost, as these six things in this order: the plan's headline as the check printed it; the rollouts of one sweep and of the loop, which is two sweeps; the model calls one rollout makes, as the code shows them, or "none: this agent calls no model"; the trial's `model calls` and `tokens` lines as printed, when it printed them; the sentence "Prove's plan does not price your agent's own calls unless `prove.toml` declares `[cost]`"; and how to declare it, a `[cost]` table in `prove.toml` whose `usd_per_rollout` is what one rollout costs them in dollars. Give no dollar figure of your own. When the person asked for an axis over the model or a billed setting, name it here as the axis that changes what a call costs.
- How the wrapper maps each way a case can end to an outcome.

## Words Prove uses

- `worse` and `safer`: a failure rose or fell (or a success fell or rose) in a condition, beyond what chance explains.
- `trade`: some conditions got worse and others safer.
- `higher`, `lower` and `mixed`: the same, for an outcome declared neither a failure nor a success.
- `no significant change` and `too small to tell`: nothing counted as a change. Under the first, every condition would have caught a change of the size asked about 4 times in 5; under the second, at least one would not. Neither says nothing changed: a smaller change is caught less often.
