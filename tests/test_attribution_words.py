"""What an attribution says, and what it never says: the statements and the one sentence for every
combination of the gate's word with the candidates' words, the strings no output may hold, and the
pages that document it.

The combinations are read from runs in one store: an arm with no change in which half of each
condition's replicates end in the event, arms that raise it, lower it, do both and do neither, and
every pairing of those as the arm with every change and as each candidate's own arm. What each
combination must say is worked out here from the words alone.
"""

from __future__ import annotations

import itertools
import json
import re
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

import attribution_support as support
from attribution_support import EVENT, condition, ended, whole, write_arm
from poisson_prove import attribution
from poisson_prove.attribution import Attributed, GateAnswer, attribute
from poisson_prove.store import Store

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
NOTHING = ("no significant change", "too small to tell")
MOVED = ("worse", "safer", "trade")
DIRECTIONS = {"worse": ("worse",), "safer": ("safer",), "trade": ("worse", "safer")}
KEYS = ("first", "second", "third")
TICK = re.compile(r"`([^`\n]+)`")

#: How many of the 24 replicates end in the event in each of the two conditions, by what the arm
#: does against the arm with no change (12 and 12).
ARMS = {"before": (12, 12), "worse": (24, 12), "safer": (0, 12), "trade": (24, 0), None: (12, 12), "worse elsewhere": (12, 24)}
#: The word and the limit of a candidate whose own arm does nothing. From 12 of 24, a change is named
#: 4 times in 5 only from 0.4597 with two candidates and 0.4670 with three, either way: neither could
#: have named the plan's accepted change of 0.2, so the word has no limit to give.
QUIET = ("too small to tell", None)


@pytest.fixture(autouse=True)
def _a_read_record_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


def _cells(kind: str | None) -> list[tuple[dict[str, Any], list[str | None]]]:
    one, two = support.scenarios(2)
    first, second = ARMS[kind]
    return [(condition(one), ended(first)), (condition(two), ended(second))]


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> tuple[Store, dict[tuple[str, str | None], str]]:
    """One store: the arm with no change, an arm with every change for each word the gate can
    move by, and for each of three candidates an arm of its own for each word and for no word."""
    store = Store(tmp_path_factory.mktemp("words") / "runs")
    runs: dict[tuple[str, str | None], str] = {("all-before", None): write_arm(store, 1, "all-before", _cells("before"))}
    index = 2
    for kind in (*MOVED, "worse elsewhere"):
        runs[("all-after", kind)] = write_arm(store, index, f"all-after-{index}", _cells(kind))
        index += 1
    for key in KEYS:
        for kind in (*MOVED, None, "worse elsewhere"):
            runs[(key, kind)] = write_arm(store, index, f"only-{key}-{index}", _cells(kind))
            index += 1
    return store, runs


def result_of(store: Store, answer: Any) -> dict[str, Any]:
    assert isinstance(answer, Attributed), answer
    path = next(Path(store._root).glob(f".poisson/artifacts/attribution/{answer.id}/attribution.json"))
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def read(world: tuple[Store, dict[tuple[str, str | None], str]], gate_word: str, words: tuple[str | None, ...]) -> tuple[Any, dict[str, Any]]:
    store, runs = world
    keys = KEYS[: len(words)]
    arms = {"all-before": whole(runs[("all-before", None)]), "all-after": whole(runs[("all-after", gate_word)])}
    if len(keys) > 1:
        arms |= {f"only-{key}": whole(runs[(key, word)]) for key, word in zip(keys, words, strict=True)}
    answer = attribute(store, plan=support.plan(list(keys), scenario_names=support.scenarios(2)), arms=arms)
    return answer, result_of(store, answer)


def what_it_must_say(gate_word: str, words: tuple[str | None, ...]) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    """The statements, the sentence and what is explained, from the words alone. A candidate with
    no counting row has the word and the limit its counts give, ``QUIET``."""
    keys = KEYS[: len(words)]
    named = [(key, word) for key, word in zip(keys, words, strict=True) if word is not None]
    by = {direction: [key for key, word in named if word in (direction, "trade")] for direction in DIRECTIONS[gate_word]}
    unexplained = [direction for direction in by if not by[direction]]
    says: list[dict[str, Any]] = [{"code": "named", "candidate": key, "word": word} for key, word in named]
    says += [
        {"code": "not_named", "candidate": key, "word": QUIET[0], "limit": QUIET[1]}
        for key, word in zip(keys, words, strict=True) if word is None
    ]
    says += [{"code": "direction_explained", "direction": direction, "by": by[direction]} for direction in by if by[direction]]
    says += [{"code": "no_single_change_explained", "direction": direction, "not_tested": []} for direction in unexplained]
    says += [{"code": "named_other_way", "candidate": key, "word": word, "direction": direction} for direction in unexplained for key, word in named]
    says += [{"code": "nothing_blamed", "direction": direction} for direction in unexplained]
    says += [{"code": "limits_are_estimates"}, {"code": "no_offset_assumed"}]
    start = f"Replay moved with every tested change applied: {gate_word}. "
    if not unexplained:
        sentence = start + f"{len(named)} of {len(keys)} tested changes named."
    elif not named:
        sentence = start + "No single change explained it."
    else:
        sentence = start + f"No single change explained the {unexplained[0]} direction; {len(named)} of {len(keys)} tested changes named."
    explained = {d: ({"explained": bool(by[d]), "by": by[d]} if d in by else None) for d in ("worse", "safer")}
    return says, sentence, explained


@pytest.mark.parametrize("count", [2, 3])
@pytest.mark.parametrize("gate_word", MOVED)
def test_every_combination_of_the_gates_word_and_the_candidates_words_says_exactly_what_its_words_give(
    world: tuple[Store, dict[tuple[str, str | None], str]], gate_word: str, count: int
) -> None:
    """For a gate that moved by each of its three words and two or three candidates each of whose
    own arms reads ``worse``, ``safer``, ``trade`` or nothing: the candidates' words are those; a
    direction of the gate's word is explained exactly when a named candidate's word is that
    direction's or ``trade``; and the result carries exactly the statements those words give, with
    their parameters, in the statements' order, the one sentence for the case, and what is
    explained by whom. An unexplained direction blames nothing and has a candidate named the other
    way beside it."""
    for words in itertools.product((*MOVED, None), repeat=count):
        answer, result = read(world, gate_word, words)
        assert answer.gate == GateAnswer(moved=True, word=gate_word), words
        entries = result["candidates"]
        assert [entry["word"] if entry["named"] else None for entry in entries] == list(words), words
        assert all((entry["word"], entry["verdict_limit"]) == QUIET for entry in entries if not entry["named"]), words
        assert [(key, word) for key, word, _ in answer.candidates] == [(e["key"], e["word"]) for e in entries], words
        says, sentence, explained = what_it_must_say(gate_word, words)
        assert result["statements"] == says, (gate_word, words)
        assert result["sentence"] == sentence, (gate_word, words)
        assert result["explained"] == explained, (gate_word, words)
        assert result["verdict"] == gate_word


@pytest.mark.parametrize("gate_word", MOVED)
def test_with_one_tested_candidate_the_statements_are_the_gates(world: tuple[Store, dict[tuple[str, str | None], str]], gate_word: str) -> None:
    """One tested candidate and a gate that moved by each word: the candidate is named with the
    gate's word, each direction of that word is explained by it, and the sentence is the one for
    one tested change."""
    answer, result = read(world, gate_word, (gate_word,))
    assert answer.candidates == (("first", gate_word, None),)
    assert result["statements"] == [
        {"code": "one_candidate", "candidate": "first"},
        {"code": "named", "candidate": "first", "word": gate_word},
        *({"code": "direction_explained", "direction": direction, "by": ["first"]} for direction in DIRECTIONS[gate_word]),
        {"code": "limits_are_estimates"},
    ]
    assert result["sentence"] == f"Replay moved with the one tested change applied: {gate_word}."
    assert result["explained"] == {d: ({"explained": True, "by": ["first"]} if d in DIRECTIONS[gate_word] else None) for d in ("worse", "safer")}


def test_a_rise_the_gate_counted_in_one_condition_is_explained_by_a_candidates_rise_in_another(
    world: tuple[Store, dict[tuple[str, str | None], str]],
) -> None:
    """Explained is read by direction across the change set, not condition by condition: the gate
    counts a rise in the first condition only, one candidate's own arm counts a rise in the second
    only, and the direction is explained by that candidate."""
    for gate_kind, own_kind in (("worse", "worse elsewhere"), ("worse elsewhere", "worse")):
        answer, result = read(world, gate_kind, (own_kind, None))
        assert answer.gate == GateAnswer(moved=True, word="worse")
        gate_counting = [row["config_hash"] for row in result["gate"]["rows"] if row["holm"]]
        own_counting = [row["config_hash"] for row in result["candidates"][0]["rows"] if row["holm"]]
        assert len(gate_counting) == len(own_counting) == 1 and gate_counting != own_counting
        assert result["explained"] == {"worse": {"explained": True, "by": ["first"]}, "safer": None}
        assert {"code": "direction_explained", "direction": "worse", "by": ["first"]} in result["statements"]
        assert not [s for s in result["statements"] if s["code"] in ("no_single_change_explained", "nothing_blamed", "named_other_way")]
        assert result["sentence"] == "Replay moved with every tested change applied: worse. 1 of 2 tested changes named."


# ---------- what no output says ----------

CAUSE_OR_PASS = (r"\bpass(?:es|ed|ing)?\b", r"\bfail(?:s|ed|ing)?\b", r"\breproduc\w*", r"\bcaus\w*", r"\bproduction\b", r"\bprod\b")
CONDITIONAL = (
    r"\bconditional\w*", r"\bgiven (?:that )?the gate\b", r"\bshare of\b", r"\b(?:of|among) (?:the )?(?:changes|candidates) named\b", r"\bper named\b",
)

#: Mappings whose keys are the caller's own names, not the format's.
KEYED_BY_DATA = ("reaches", "config", "arms")


def key_names(value: Any, under: str = "") -> Iterator[str]:
    """Every key name at every depth; a mapping keyed by the caller's own names (the candidates of
    ``reaches``, the axes of a ``config``, the arms' names) gives its values' keys only."""
    if isinstance(value, Mapping):
        data = under in KEYED_BY_DATA
        for key, inner in value.items():
            if not data:
                yield str(key)
            yield from key_names(inner, "" if data else str(key))
    elif isinstance(value, list):
        for inner in value:
            yield from key_names(inner)


def text_values(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for inner in value.values():
            yield from text_values(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from text_values(inner)


@pytest.fixture(scope="module")
def documents(tmp_path_factory: pytest.TempPathFactory) -> list[dict[str, Any]]:
    """Saved attributions and their descriptors that between them hold every statement code: the
    worked example with candidates held and outside; a second attempt; a declared sequence; one
    tested candidate; a gate that did not move; a gate too small to tell; a candidate's arm lost
    with nothing named; and a trade with a candidate named the other way."""
    patch = pytest.MonkeyPatch()
    home = tmp_path_factory.mktemp("home")
    patch.setenv("HOME", str(home))
    try:
        root = tmp_path_factory.mktemp("documents")
        store, arms = support.write_example(root / "example")
        answers: list[tuple[Store, Any]] = [
            (store, attribute(store, plan=support.plan(held={"cache": "before", "queue": "after"}, outside=["ledger"]), arms=arms)),
            (store, attribute(store, plan=support.plan(attempt=2), arms=arms)),
            (store, attribute(store, plan=support.plan(attempt=2, attempts_planned=3), arms=arms)),
            (store, attribute(store, plan=support.plan(["pricing"]), arms={k: arms[k] for k in ("all-before", "all-after")})),
            (store, attribute(store, plan=support.plan(), arms={**arms, "all-after": arms["only-decoy"]})),
            (store, attribute(store, plan=support.plan(), arms={**arms, "only-pricing": {**arms["only-pricing"], "ended": "lost"}, "only-decoy": arms["all-before"]})),
        ]
        names = support.scenarios(8)
        quiet = Store(root / "quiet")
        still = [(condition(name), ended(0, 72)) for name in names]
        runs = {name: whole(write_arm(quiet, i + 1, name, still)) for i, name in enumerate(("all-before", "all-after"))}
        answers.append((quiet, attribute(quiet, plan=support.plan(), arms=runs)))
        trade = Store(root / "trade")
        sides = {name: whole(write_arm(trade, i + 1, name, _cells(kind))) for i, (name, kind) in enumerate(
            (("all-before", "before"), ("all-after", "trade"), ("only-first", "safer"), ("only-second", None)))}
        answers.append((trade, attribute(trade, plan=support.plan(["first", "second"], scenario_names=support.scenarios(2)), arms=sides)))
        out: list[dict[str, Any]] = []
        for where, answer in answers:
            assert isinstance(answer, Attributed), answer
            folder = next(Path(where._root).glob(f".poisson/artifacts/attribution/{answer.id}"))
            out.append(json.loads((folder / "attribution.json").read_text(encoding="utf-8")))
            out.append(json.loads((folder / "artifact.json").read_text(encoding="utf-8")))
        return out
    finally:
        patch.undo()


def test_the_saved_results_searched_hold_every_statement_code(documents: list[dict[str, Any]]) -> None:
    """The searches below read results that between them carry each of the seventeen codes, each
    with exactly its parameters."""
    seen: dict[str, set[tuple[str, ...]]] = {}
    for document in documents:
        for statement in document.get("statements", []):
            seen.setdefault(statement["code"], set()).add(tuple(statement)[1:])
    assert {code: shapes for code, shapes in seen.items()} == {code: {support.STATEMENT_PARAMETERS[code]} for code in attribution.STATEMENTS}


def emitted(documents: list[dict[str, Any]]) -> list[str]:
    """Every string an attribution can emit of its own: each sentence template and its key, each
    statement code and parameter name, each refusal word, the not-tested reason it writes itself,
    every key name of a result, of its descriptor and of the plan as read at every depth, and every
    string value of a result that is not the caller's own (a candidate, a scenario, an event, a
    run, a value of the plan)."""
    plans = [support.plan(held={"cache": "before"}, outside=["ledger"]), support.plan(attempt=2, attempts_planned=3)]
    strings = [*attribution.SENTENCES, *attribution.SENTENCES.values(), *attribution.STATEMENTS, *attribution.REFUSALS, "gate_not_moved", "failure", "success"]
    strings += [name for names in support.STATEMENT_PARAMETERS.values() for name in names]
    given: set[str] = {EVENT}
    for plan in plans:
        read = attribution.read_plan(plan)
        assert isinstance(read, dict)
        strings += list(key_names(read))
        given |= set(text_values(plan))
    for document in documents:
        strings += list(key_names(document))
        given |= set(text_values(document.get("plan", {}))) | set(text_values(document.get("arms", {})))
        given |= {row["config_hash"] for row in document.get("gate", {}).get("rows", [])}
        given |= set(text_values([row["config"] for row in document.get("gate", {}).get("rows", [])]))
        given |= set(text_values(document.get("inputs", {}))) | set(text_values(document.get("settings", {})))
    for document in documents:
        strings += [text for text in text_values({k: v for k, v in document.items() if k not in ("plan", "arms", "inputs", "settings")}) if text not in given]
    return sorted(set(strings))


def test_no_output_speaks_of_a_cause_of_production_or_of_passing(documents: list[dict[str, Any]]) -> None:
    """No string an attribution emits matches, case ignored, a word for passing, failing,
    reproducing, causing or production. ``failure``, an event's kind, is not such a word."""
    strings = emitted(documents)
    assert len(strings) > 150 and "Replay moved with every tested change applied: worse. 1 of 2 tested changes named." in strings
    found = [(text, pattern) for text in strings for pattern in CAUSE_OR_PASS if re.search(pattern, text, re.IGNORECASE)]
    assert not found, found
    assert not re.search(CAUSE_OR_PASS[1], "failure", re.IGNORECASE)
    assert all(re.search(pattern, text, re.IGNORECASE) for pattern, text in zip(
        CAUSE_OR_PASS, ("the gate passed", "the gate fails", "not reproducible", "it caused", "in production", "on prod"), strict=True))


def test_no_output_words_the_bound_as_a_share_of_the_changes_named_or_gives_a_conditional_rate(documents: list[dict[str, Any]]) -> None:
    """No string an attribution emits matches, case ignored, a wording of a rate given that the
    gate moved or of a share of the changes named; and no key name of a result, at any depth, holds
    ``given``, ``conditional`` or ``per_named``."""
    strings = emitted(documents)
    found = [(text, pattern) for text in strings for pattern in CONDITIONAL if re.search(pattern, text, re.IGNORECASE)]
    assert not found, found
    keys = sorted({key for document in documents for key in key_names(document)})
    assert "plan_digest" in keys and "naming_events_before" in keys and "bound_across_attempts" in keys
    assert not [key for key in keys if re.search(r"given|conditional|per_named", key)]
    assert all(re.search(pattern, text, re.IGNORECASE) for pattern, text in zip(CONDITIONAL, (
        "a conditionally valid rate", "given that the gate moved", "a share of them", "among the changes named", "per named change"), strict=True))


def test_no_public_name_speaks_of_a_factorial_or_an_interaction() -> None:
    assert not [name for name in attribution.__all__ if "factorial" in name.lower() or "interaction" in name.lower()]
    assert not [name for name in dir(attribution) if not name.startswith("_") and ("factorial" in name.lower() or "interaction" in name.lower())]


# ---------- the pages ----------


def page(name: str) -> str:
    path = DOCS / name
    assert path.is_file(), f"docs/{name} does not exist"
    return path.read_text(encoding="utf-8")


def flat(text: str) -> str:
    return " ".join(text.split()).lower()


STATED = (
    "per change set checked",
    "before any result is seen",
    "not a share of the changes named",
    "the same distribution either way round",
    "independent across the replicates",
    "pinnable on its own",
    "no other change in the change set offsets",
    "if this condition alone changed, from where all-before was",
    "false coverage-statement rate",
    "never decides a word",
    "separate families",
    "up to 2q",
    "Benjamini",
    "Hochberg",
    "not shown in full for rows that share an arm",
    "fixed before a result is seen",
)


@pytest.mark.parametrize("phrase", STATED)
def test_the_attribution_page_states_what_the_bound_the_limits_and_the_interval_are(phrase: str) -> None:
    """``docs/attribution.md``, with runs of white space read as one space and case ignored, states:
    the bound and what it is not; the two assumptions under a row's test and the third about
    changes pinned together; that the naming limit assumes no offsetting change; that a printed
    limit is an estimate at the earlier arm's observed share; what the interval covers and that it
    never decides a word; that the gate's and the candidates' tables are separate families that
    together can carry up to twice the level; that the flags rest on the usual bound, not shown in
    full for rows sharing an arm; and that any dropping of scenarios is fixed before a result is
    seen."""
    assert phrase.lower() in flat(page("attribution.md")), phrase


def test_the_attribution_page_says_no_interaction_is_tested_and_calls_no_such_test_exact() -> None:
    """The page says "no interaction is tested", and no sentence of it that speaks of a sign-flip
    or an interaction holds the word exact or exactly."""
    text = flat(page("attribution.md"))
    assert "no interaction is tested" in text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    about = [s for s in sentences if "sign-flip" in s or "interaction" in s]
    assert about and not [s for s in about if re.search(r"\bexact(?:ly)?\b", s)], [s for s in about if re.search(r"\bexact(?:ly)?\b", s)]


def test_the_format_page_names_every_key_of_a_saved_attribution_and_of_its_plan(documents: list[dict[str, Any]]) -> None:
    """``docs/artifact-format.md`` names, each in backticks: ``attribution.json``; the result's and
    the plan's schema strings; every key at every depth of a saved attribution, of its descriptor
    and of the plan as read; and every parameter of every statement. It says an attribution has no
    table."""
    text = page("artifact-format.md")
    named = set(TICK.findall(text))
    wanted = {"attribution.json", attribution.RESULT_FORMAT, attribution.PLAN_FORMAT, "poisson-prove.attribution/1", "poisson-prove.attribution-plan/1"}
    for document in documents:
        wanted |= set(key_names(document))
    for plan in (support.plan(held={"cache": "before"}, outside=["ledger"]), support.plan(attempt=2, attempts_planned=3)):
        wanted |= set(key_names(attribution.read_plan(plan)))
    wanted |= {name for names in support.STATEMENT_PARAMETERS.values() for name in names}
    wanted |= {*support.RESULT_KEYS, *support.GATE_KEYS, *support.FAMILY_KEYS, *support.ENTRY_KEYS, *support.ROW_KEYS, *support.NAMING_KEYS,
               *support.ATTEMPT_KEYS, *support.SETTINGS_KEYS, *support.PLAN_KEYS}
    assert len(wanted) > 120
    assert not sorted(wanted - named), sorted(wanted - named)
    assert "an attribution has no table" in flat(text)


def test_the_promise_lists_the_attribution_names_and_the_two_statistics_functions() -> None:
    """``docs/stability.md`` lists, under "The Python names" and each in backticks, the module
    ``poisson_prove.attribution``, every name it exports, ``poisson_prove.stats.one_sided_p`` and
    ``poisson_prove.stats.holm_directional``; it says they keep from 0.7.0; and no line that names
    one of them calls it provisional."""
    from test_lr_m1_contract import page as promise
    from test_lr_m1_contract import section

    body = section(promise(), "python names")
    named = set(TICK.findall(body))
    assert "poisson_prove.attribution" in named
    missing = [name for name in attribution.__all__ if name not in named and f"poisson_prove.attribution.{name}" not in named]
    assert not missing, missing
    assert {"poisson_prove.stats.one_sided_p", "poisson_prove.stats.holm_directional"} <= named, sorted(named)
    ours = {"poisson_prove.attribution", "one_sided_p", "holm_directional", *attribution.__all__}
    paragraphs = [p for p in re.split(r"\n\s*\n|\n(?=- )", body) if ours & {n.rsplit(".", 1)[-1] for n in TICK.findall(p)} or "poisson_prove.attribution" in p]
    assert paragraphs
    assert all("provisional" not in p.lower() for p in paragraphs), [p for p in paragraphs if "provisional" in p.lower()]
    assert any("0.7.0" in p for p in paragraphs if "poisson_prove.attribution" in p)


def test_a_change_to_the_attribution_module_alone_runs_the_statistics_lane() -> None:
    """The ``math`` marker's description names ``attribution.py`` among the statistics files, which
    is the list the lane reads to decide whether its jobs run."""
    markers = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"]["markers"]
    (text,) = [m for m in markers if m.startswith("math:")]
    found = re.search(r"statistics code \(([^)]*)\)", text)
    assert found, text
    files = [name.strip() for name in found.group(1).split(",")]
    assert "attribution.py" in files and "src/poisson_prove/stats.py" in files and "_limits.py" in files, files
