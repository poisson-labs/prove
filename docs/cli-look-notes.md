# Prove's notes on the command-line look

`cli-look.md`, beside this file, is the page every Poisson Labs tool keeps byte for byte. This
file is Prove's own: each place where `poisson-prove` differs from that page, and each example of
a rule in Prove's own commands, one dated line each.

- 2026-11-23: rule 10, a declared rate. Prove prints what a sweep spec declares one rollout costs
  as written (`800 rollouts at $0.0274 each`), so the count times the rate gives the amount
  printed beside it. The amount itself is printed by rule 10's dollars.
- 2026-12-08: rule 1, a shared verb. `poisson-prove where` says where sweeps run: this machine,
  Modal, or your own cloud account. Another tool's `where` may mean something else; the two are
  not the same verb.
- 2026-12-08: rule 9 and the exit codes. When the one call of `sweep --try` was made and did not
  end in an Episode the sweep can store, the command exits 1, and under `--json` prints a `failed`
  document. That call may have been paid for, so this exit 1 does not mean that nothing was spent
  ([stability](stability.md#the-exit-codes)). It moves to exit 3 in a later breaking release.
- 2026-12-08: rule 9. Only two endings of exit 1 print a document under `--json`: the power
  gate's refusal (`refused`) and the `sweep --try` ending above (`failed`). Every other exit 1 of
  `sweep`, `diff`, `check` and `runs` leaves stdout empty, with the reason on stderr; each gains
  its document in that same breaking release. (0.7.1 and before for `sweep`: see 2026-12-16.)
- 2026-12-11: rule 9 and the exit codes. Every exit 1 of `init`, `report`, `paired`, `serve`,
  `inspect`, `ui` and `where` under `--json` leaves stdout empty too, with the reason on stderr:
  none of them prints a refusal document yet. And under `--json` an exit 3 (a sweep that failed after
  work started, an unexpected failure of any verb, and `where` when a cloud stop could not be
  confirmed) leaves stdout empty, where `cli-look.md` has exit 3 print the verb's document
  ([stability](stability.md#the-exit-codes)). Each gains its document in the breaking release
  above. (0.7.1 and before for `sweep`: see 2026-12-16.)
- 2026-12-11: rule 9 and the question. `sweep --try` with stdin not a terminal and no `--yes`
  prints its plan (the `try` and `cost` lines, without `--json`) and exits 2, where a paid sweep
  prints its plan and exits 1. Declining `Call it? [y/N]` prints `stopped` and exits 0, where
  declining a sweep's `Proceed? [y/N]` exits 1.
- 2026-12-11: rule 4, `next:` lines. Some refusals print a `next:` line that is advice, not a
  command: `next: sweep fewer conditions: ...` when a sweep is over its `--max-cost` or cannot
  catch the change asked, and `next: the traceback is in ~/.cache/poisson-prove/errors.log` after
  an unexpected failure. When a cloud provider's sign-in is missing, the `next:` line is that
  provider's own command (`aws login`, `aws sso login`, `modal setup`), not Prove's.
- 2026-12-11: rule 13, a settings file in `next:`. Two `next:` commands left out a settings file
  the command was given: `sweep <file> --backend burla` suggested `poisson-prove where cloud`, and
  `sweep <file> --try` with an option `--try` does not take (such as `--dry-run`) suggested
  `poisson-prove sweep --try`. From 0.7.5 both carry the file, and rule 13 has no exception.
- 2026-12-16: rule 9 and the exit codes, from 0.7.2. Under `--json` a refused `sweep --dry-run`
  prints its document on stdout whatever the reason, and a `sweep` that exits 3 prints its document.
  Still without one: every other exit 1 of `sweep` but the two of 2026-12-08, every exit 1 of the
  other verbs, and their exit 3.
- 2026-12-21: rule 4, an unexpected failure of a sweep. Once the sweep's run was written, the
  `error:` line ends with the run's id after the log path, `the details are in <log path> (run
  "<id>")`, as the line of an error Prove names after work started does, and stdout's `failed`
  line and the `next:` line that resumes the run come before it
  ([stability](stability.md#the-exit-codes)).
- 2026-12-27: rule 16, one result in two renderings. With no `--limit`, `inspect` on a terminal
  shows the first three episodes, the count of the rest and the command that prints them all, where
  a pipe, `--plain` and `--json` print every one: a run of thousands of episodes scrolled the way to
  reproduce one off the screen ([inspect](commands/inspect.md)).
- 2026-12-28: rule 16, a name in the ASCII fallback. Only Prove's own characters are replaced: ` · `,
  ` → `, ` × ` and ` – ` between spaces, `…` and `±`. A name that holds one of them, or any other
  character outside ASCII, is printed as it is where the stream can carry it (cp1252 has the en
  dash). Where it cannot, a sentence or a table shows the escape, `plan\u2013a.toml`, and a command to
  copy has it in a form sh, bash and zsh read back as the same name,
  `"plan$(printf '\342\200\223')a.toml"`.
