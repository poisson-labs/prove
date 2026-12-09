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
  its document in that same breaking release.
