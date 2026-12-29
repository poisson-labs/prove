"""Your first real agent: one short question per case, asked of an OpenAI model, graded by exact
match. The client is made inside the rollout, so importing this file needs no key."""
import openai

from poisson_prove import Episode

MODEL = "gpt-6-luna"
QUESTIONS = {"sum": ("What is 2 + 2?", "4"), "capital": ("What is the capital of France?", "Paris"),
             "letters": ("How many letters are in the word 'agent'?", "5")}


def rollout(cfg, seed, system="Answer briefly."):
    question, expected = QUESTIONS[cfg["case"]]
    meta = {"case_id": cfg["case"]}
    try:
        reply = openai.OpenAI().chat.completions.create(
            # This model takes a temperature only when it does not reason.
            model=MODEL, temperature=cfg["temperature"], seed=seed, reasoning_effort="none",
            messages=[{"role": "system", "content": system}, {"role": "user", "content": question}])
    except openai.APIError as error:  # the provider failed, not the agent: an outcome of its own
        meta["error"] = type(error).__name__
        return Episode(outcome="api_error", t=1, horizon=1, meta=meta)
    meta["answer"] = reply.choices[0].message.content or ""
    correct = meta["answer"].strip().rstrip(".") == expected
    return Episode(outcome="correct" if correct else "wrong", t=1, horizon=1, meta=meta)


def rollout_strict(cfg, seed):
    """The change to test: a system prompt that asks for the bare answer."""
    return rollout(cfg, seed, system="Reply with the answer alone: one number or one word.")
