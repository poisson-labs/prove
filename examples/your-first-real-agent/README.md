# Your first real agent

A small agent that calls a real model: three short questions, each its own case, asked at two
temperatures and graded by exact match. It shows the whole loop on something that costs a few
cents: sweep it, change its prompt, sweep again on the same seeds, and compare.

- `agent.py` is the agent and its rollout, in about twenty lines of code. The OpenAI client is made
  inside the rollout, so importing the file needs no key. Each episode keeps the model's answer. A
  failed API call is an outcome of its own, `api_error`, never counted as a wrong answer, and its
  episode keeps the error's name. It still competes with the other endings: if one run hit more API
  errors, fewer of its episodes could end `wrong`, so before you trust a fall in `wrong`, compare the
  API errors too, with `poisson-prove diff --event api_error`.
- `prove.toml` is the sweep spec: the questions as one axis, the temperature as another, 200
  replicates each, and which outcomes count against the agent.

## Check it, with no key

Install Prove with the `agent` extra, which brings the OpenAI client, then check the setup. The
check imports the rollout, checks it takes `(cfg, seed)`, prints the plan and runs nothing:

<!-- docs-check: run -->
```bash
pip install "poisson-prove[agent]"
```

<!-- docs-check: run -->
```console
$ poisson-prove sweep --dry-run
plan  1,200 rollouts of first-real-agent: 6 cells x 200 replicates on local, your agent's own calls not priced
  target  agent:rollout (imports, takes cfg and seed)
  outcomes  failures: wrong; successes: correct; neither: api_error
…
```

The plan gives no dollar figure: this machine adds nothing, and your agent's own calls are not
priced, since the spec declares no `[cost]`. The model calls are on your OpenAI bill: 1,200 short
requests per sweep to `gpt-6-luna`. They run one at a time, each starting when the one before it has
ended, so a sweep takes as long as all its calls together. On 2026-12-29 a call took about a second
and each sweep below about 19 minutes, and the two together cost about a cent.

## Run it, with your key

With `OPENAI_API_KEY` set in your environment, sweep the agent, then the stricter prompt in
`rollout_strict` on the same seeds, and compare:

<!-- docs-check: skip: needs a model key, OPENAI_API_KEY -->
```bash
poisson-prove sweep --yes
poisson-prove sweep --yes --target agent:rollout_strict --pair-with latest
poisson-prove diff
```

The first line of `diff` is the verdict: `safer` if the strict prompt left fewer answers wrong
somewhere and worse nowhere, `worse` the other way, and `no significant change` or
`too small to tell` if nothing moved. A model does not promise the same answer for the same
`seed`, so twins can differ for reasons of the model's own; the comparison counts that as noise.

On 2026-12-29 the first prompt left 27 of 1,200 answers wrong, all of them to the letters question at
temperature 1.0, where the model wrote `5 letters.` and the grading asks for `5`. The strict prompt
left none, and `diff` said `safer`. Read the answers that were marked wrong before you believe a
count of them:

<!-- docs-check: skip: needs a model key, OPENAI_API_KEY -->
```bash
poisson-prove inspect previous --event wrong --limit 3
```

If the model answered no call, because your key was refused or the model is no longer served, the
sweep says so in a note when it ends, `diff` says it beside its word, and
`poisson-prove check --event wrong` fails. The `meta:` line of an episode has the error's name:

<!-- docs-check: skip: needs a run in which a call failed -->
```bash
poisson-prove inspect latest --event api_error --limit 1
```

## Make it yours

Replace the questions with your own cases, the grading with your own, and the model call with your
agent's; keep the case on its own axis and its id in `meta`. [Your own agent](https://github.com/poisson-labs/prove/blob/main/docs/your-own-agent.md)
says why, and [Defining outcomes](https://github.com/poisson-labs/prove/blob/main/docs/defining-outcomes.md)
says how to choose outcomes that measure the agent and not the provider.
