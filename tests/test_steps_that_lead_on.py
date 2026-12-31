"""The steps a person takes first, each of which leads to the next one that works.

Every command is a process of its own in a folder of its own, as a person runs it, and every ``next:``
command is run as printed.

- **The first block.** The README's commands, pasted into bash at a terminal in one go, end in the
  comparison: no question takes the next line as its answer. With a ``prove.toml`` in the folder, a
  verb with no store to read names the sweep of that spec, not a form to fill in.
- **One complete run.** A comparison of the two newest runs names the sweep that makes the second, word
  for word what the first run's own sweep printed. Not for an imported run, which holds no seeds to
  share, nor in a folder without the run's spec; a run in which every episode errored is inspected.
- **The demo's two set-up files** are added beside the demo's own files while those are as shipped. A
  file somebody changed is replaced only with ``--force``.
- **Capture without its extra.** A dry run answers as the sweep does: it goes on, and names what to
  install.
- **A sweep in which every rollout errored** prints the error's own words at the terminal, and not in
  its document.
- **The saved heat map** has a number axis in the order of its numbers.
"""

from __future__ import annotations

import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product
from pathlib import Path

import pytest

from conftest import blas_thread_cap
from pf6_support import Session, drive
from poisson_prove import _look, core
from poisson_prove.store import EpisodeRecord, RunManifest, Store, config_hash
from poisson_prove.trace import Declaration
from shell_support import as_read

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(sys.executable).parent
MOCK = "poisson_prove.examples.mock_agent"


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str

    @property
    def nexts(self) -> list[str]:
        return re.findall(r"^  next: (.*)$", self.out + "\n" + self.err, flags=re.M)


def environment(home: Path, **extra: str) -> dict[str, str]:
    home.mkdir(exist_ok=True)
    return {
        "PATH": f"{SCRIPTS}:/usr/bin:/bin", "HOME": str(home), "LANG": "en_US.UTF-8", "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1", "COLUMNS": "200", **blas_thread_cap(), **extra,
    }


def prove(folder: Path, *argv: str, **extra: str) -> Result:
    done = subprocess.run(["poisson-prove", *argv], cwd=folder, env=environment(folder.parent / "home", **extra),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    return Result(done.returncode, done.stdout, done.stderr)


def follow(folder: Path, command: str, *more: str) -> Result:
    words = as_read(command)
    assert words[0] == "poisson-prove", command
    return prove(folder, *words[1:], *more)


def ok(result: Result) -> Result:
    assert result.code == 0, (result.out, result.err)
    return result


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    made = tmp_path / "work"
    made.mkdir()
    return made


def change(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, (path, old)
    path.write_text(text.replace(old, new), encoding="utf-8")


# ---------- the first block ----------


def paste(folder: Path, lines: Sequence[str]) -> str:
    """What a terminal shows when ``lines`` are pasted into an interactive bash in one write."""
    near, far = pty.openpty()
    shell = subprocess.Popen(["/bin/bash", "--norc", "--noprofile", "-i"], cwd=folder, stdin=far, stdout=far, stderr=far, start_new_session=True,
                             env=environment(folder.parent / "home", TERM="xterm", PS1="$ "))
    os.close(far)
    seen = b""
    try:
        os.write(near, "\n".join([*lines, "echo pasted-$((40 + 2))", ""]).encode())
        until = time.monotonic() + 240
        while b"pasted-42" not in seen and time.monotonic() < until:
            if select.select([near], [], [], 1)[0]:
                seen += os.read(near, 65536)
    finally:
        shell.kill()
        shell.wait()
        os.close(near)
    return seen.decode("utf-8", "replace")


def test_the_readmes_first_block_pasted_into_bash_ends_in_the_comparison(folder: Path) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = [line.strip() for line in re.findall(r"^    poisson-prove .*$", readme.partition("\n## ")[0], flags=re.M)]
    assert [line.split()[1] for line in block] == ["init", "sweep", "sweep", "diff"]
    shown = paste(folder, block)
    assert "pasted-42" in shown and "error:" not in shown, shown
    runs = json.loads(ok(prove(folder, "runs", "--json")).out)["runs"]
    assert [run["status"] for run in runs] == ["complete", "complete"], shown
    assert "trade" in shown.rpartition("poisson-prove diff")[2], shown


def test_with_a_spec_here_a_verb_with_no_store_names_the_sweep_of_it(folder: Path) -> None:
    form = "sweep SPEC.toml --target pkg.module:rollout"
    assert prove(folder, "diff").nexts[0] == f"poisson-prove --store prove-runs {form}"
    ok(prove(folder, "init", "--demo", "--with-setup"))
    assert prove(folder, "diff").nexts[0] == "poisson-prove sweep"
    assert prove(folder, "diff", POISSON_PROVE_STORE="kept").nexts[0] == "poisson-prove sweep"
    assert prove(folder, "--store", "prove-runs", "diff", POISSON_PROVE_STORE="kept").nexts[0] == "poisson-prove --store prove-runs sweep"
    elsewhere = prove(folder, "--store", "my runs", "runs")
    assert elsewhere.code == 1 and elsewhere.nexts[0] == 'poisson-prove --store "my runs" sweep', elsewhere
    ok(follow(folder, elsewhere.nexts[0], "--yes"))
    assert len(Store(folder / "my runs").runs()) == 1


# ---------- one complete run ----------


@pytest.mark.parametrize("sweep", [
    [],
    ["--store", "kept here"],
    ["mine.toml", "--target", "prove_rollout:rollout", "--replicates", "100", "--max-mde", "0.4"],
], ids=["the plain sweep", "a store of its own", "a spec, a target and a size of its own"])
def test_with_one_run_the_next_step_is_the_sweep_its_own_sweep_printed(folder: Path, sweep: list[str]) -> None:
    ok(prove(folder, "init", "--demo", "--with-setup"))
    if "mine.toml" in sweep:
        (folder / "prove.toml").rename(folder / "mine.toml")
        change(folder / "mine.toml", 'target = "prove_rollout:rollout"\n', "")
    printed = ok(prove(folder, "sweep", *sweep, "--yes")).nexts
    store = sweep if sweep[:1] == ["--store"] else []
    axes = [name for name, axis in tomllib.loads((folder / ("mine.toml" if "mine.toml" in sweep else "prove.toml")).read_text(encoding="utf-8"))["axes"].items()][:2]
    reports = [["report"], ["report", "--x", axes[0]], ["report", "--x", axes[0], "--y", axes[1]]]
    for verb in (["diff"], ["check"], ["check", "--event", "unresolved"], ["diff", "--json"], *reports):
        refused = prove(folder, *verb, *store)
        assert refused.code == 1 and refused.out == "", refused
        assert "the store holds one" in refused.err and refused.nexts == printed, (verb, refused)
    assert offered_by_the_app(folder, sweep[1] if store else None) == [printed[0]] * 2
    ok(follow(folder, printed[0], "--yes"))
    assert ok(prove(folder, "diff", *store)).out.startswith("no significant change  ")


def offered_by_the_app(folder: Path, store: str | None) -> list[str]:
    """The commands the terminal app's home, and then its compare screen, print as ``next``."""

    async def look(session: Session) -> list[str]:
        screens = [await session.wait_title("home")]
        await session.press("c")
        screens.append(await session.wait_title("compare"))
        return [" ".join(re.findall(r"^  next +(poisson-prove .*?) *$", screen.text(), flags=re.M)) for screen in screens]

    _, shown = drive(look, cwd=folder, store=store, size=(200, 40))
    return list(shown)


def test_after_the_packaged_example_the_next_step_is_its_patched_twin(folder: Path) -> None:
    ok(prove(folder, "init", "--example"))
    printed = ok(prove(folder, "sweep", "--yes")).nexts
    refused = prove(folder, "diff")
    assert refused.nexts == printed == [f"poisson-prove sweep --target {MOCK}:rollout_patched --pair-with latest"]
    assert "change your agent" not in refused.err


def write_run(root: Path, run_id: str, outcomes: Sequence[str | None], *, configs: Sequence[dict[str, object]] = ({"case": "a"},), backend: str = "local") -> None:
    store = Store(root)
    declared = Declaration(outcomes=("fail", "ok"), failures=("fail",), successes=("ok",))
    store.create_run(RunManifest(run_id=run_id, target_id="target", t_unit="steps", run_salt="salt", axis_types={}, backend=backend,
                                 environment={}, created_at=f"2026-10-20T10:0{run_id[-1]}:00Z", declared=declared))
    store.append(run_id, [
        EpisodeRecord(run_id=run_id, config_hash=config_hash(config), config=config, seed=n, replicate_index=n, outcome=outcome,
                      t=None if outcome is None else 5.0, horizon=None if outcome is None else 10.0,
                      error="KeyError: 'x'" if outcome is None else None, confidence=None, meta={}, wall_time=0.01, backend_meta={})
        for config in configs for n, outcome in enumerate(outcomes)
    ])
    store.mark_complete(run_id)


def test_no_paired_sweep_is_offered_where_it_would_not_run(folder: Path) -> None:
    ok(prove(folder, "init", "--demo", "--with-setup"))
    listing = ["poisson-prove --store kept runs"]
    write_run(folder / "kept", "run-1", ["fail", "ok"], backend="import:junit")
    assert prove(folder, "--store", "kept", "diff").nexts == listing, "an imported run"
    assert offered_by_the_app(folder, "kept") == ["poisson-prove sweep --store kept"] * 2, "an imported run"
    ok(prove(folder, "sweep", "--yes"))
    shutil.copytree(folder / "prove-runs", folder / "carried")
    (manifest,) = (folder / "carried").glob("*/manifest.json")
    carried = json.loads(manifest.read_text(encoding="utf-8"))
    manifest.write_text(json.dumps(carried | {"backend": "import:junit"}), encoding="utf-8")
    assert prove(folder, "--store", "carried", "diff").nexts == ["poisson-prove --store carried runs"], "an import that records a spec and a target"
    away = folder / "away"
    away.mkdir()
    assert prove(away, "--store", "../prove-runs", "diff").nexts == ["poisson-prove --store ../prove-runs runs"], "no spec here"
    change(folder / "prove.toml", 't_unit = "steps"', 't_unit = "seconds"')
    assert prove(folder, "check").nexts == ["poisson-prove --store prove-runs runs"], "a spec whose runs cannot be paired with it"


@pytest.mark.parametrize("word", ["latest", "previous", "latest:prove_rollout", "#1", "baseline"])
def test_a_sweep_to_pair_with_a_run_names_the_first_sweep_where_there_is_none(folder: Path, word: str) -> None:
    ok(prove(folder, "init", "--demo", "--with-setup"))
    typed = ["sweep", "--replicates", "100", "--max-mde", "0.4"]
    for store, more in (([], []), ([], ["--dry-run"]), (["--store", "kept here"], [])):
        refused = prove(folder, *store, *typed, "--pair-with", word, *more)
        assert refused.code == 1 and refused.nexts == [_look.command("poisson-prove", *store, *typed, *more)], refused
    with_equals = prove(folder, *typed, f"--pair-with={word}")
    assert with_equals.nexts == [_look.command("poisson-prove", *typed)], with_equals
    ok(follow(folder, with_equals.nexts[0], "--yes"))
    if word == "baseline":
        assert prove(folder, *typed, "--pair-with", word).nexts == ["poisson-prove --store prove-runs runs"], "a store with a run to list"


def test_a_plan_made_in_python_names_the_first_sweep_too(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ok(prove(folder, "init", "--demo", "--with-setup"))
    monkeypatch.chdir(folder)
    with pytest.raises(core.Refusal) as refused:
        core.plan(core.read_spec("prove.toml"), store=core.open_store("prove-runs"), overrides={"pair_with": "latest"})
    assert refused.value.next == ["poisson-prove sweep"]


def test_the_app_pairs_with_the_run_that_has_outcomes_beside_one_that_has_none(folder: Path) -> None:
    """A run whose every episode errored is stored as complete and shown as stopped."""
    ok(prove(folder, "init", "--demo", "--with-setup"))
    printed = ok(prove(folder, "sweep", "--yes")).nexts
    write_run(folder / "prove-runs", "run-1", [None, None])
    assert offered_by_the_app(folder, None) == [printed[0]] * 2


def test_one_run_in_which_every_episode_errored_is_inspected(folder: Path) -> None:
    ok(prove(folder, "init", "--demo", "--with-setup"))
    change(folder / "support_bot.py", "steps=steps)", "turns=steps)")
    assert prove(folder, "sweep", "--yes").code == 3
    refused = prove(folder, "diff")
    (inspect,) = refused.nexts
    assert refused.code == 1 and "every episode errored" in refused.err and " inspect " in inspect, refused
    assert "turns" in ok(follow(folder, inspect)).out


# ---------- the demo's set-up files ----------

DEMO = ("support_bot.py", "prompts.py", "demo.md")
SETUP = ("prove_rollout.py", "prove.toml")


@pytest.mark.parametrize("into", [[], ["--repo", "bot"]], ids=["here", "another folder"])
def test_the_demos_set_up_files_are_added_beside_its_unchanged_files(folder: Path, into: list[str]) -> None:
    at = folder / into[-1] if into else folder
    ok(prove(folder, "init", "--demo", *into))
    before = {name: (at / name).stat().st_mtime_ns for name in DEMO}
    added = ok(prove(folder, "init", "--demo", "--with-setup", *into, "--json"))
    assert [Path(path).name for path in json.loads(added.out)["wrote"]] == list(SETUP)
    assert {name: (at / name).stat().st_mtime_ns for name in DEMO} == before
    ok(prove(folder, "sweep", *([f"{into[-1]}/prove.toml"] if into else []), "--yes"))
    again = prove(folder, "init", "--demo", "--with-setup", *into)
    assert again.code == 1 and all(name in again.err for name in (*DEMO, *SETUP)), again


@pytest.mark.parametrize("how", ["edited", "a link to a file as shipped"])
def test_a_demo_file_somebody_changed_is_replaced_only_with_force(folder: Path, how: str) -> None:
    ok(prove(folder, "init", "--demo"))
    prompts = folder / "prompts.py"
    if how == "edited":
        prompts.write_text(prompts.read_text(encoding="utf-8") + "# mine\n", encoding="utf-8")
    else:
        prompts.rename(folder / "kept.py")
        prompts.symlink_to("kept.py")
    before = prompts.read_bytes()
    refused = prove(folder, "init", "--demo", "--with-setup")
    assert refused.code == 1 and "prompts.py" in refused.err and "only with --force" in refused.err, refused
    assert prompts.read_bytes() == before and prompts.is_symlink() == (how != "edited")
    assert not any((folder / name).exists() for name in SETUP)
    ok(follow(folder, refused.nexts[0]))
    assert b"# mine" not in prompts.read_bytes() and not prompts.is_symlink() and (folder / "prove.toml").exists()


# ---------- capture without its extra ----------

INSTALL = 'pip install "poisson-prove[agent]"'


@pytest.mark.parametrize("instrument", ["[]", '["openai"]'], ids=["no instrumentor named", "an instrumentor named"])
def test_without_the_agent_extra_a_dry_run_answers_as_the_sweep_does(folder: Path, instrument: str) -> None:
    """A package named ``opentelemetry`` that cannot be imported stands for one that is not there."""
    (folder.parent / "without" / "opentelemetry").mkdir(parents=True)
    (folder.parent / "without" / "opentelemetry" / "__init__.py").write_text("raise ModuleNotFoundError('No module named opentelemetry')\n", encoding="utf-8")
    without = {"PYTHONPATH": str(folder.parent / "without")}
    ok(prove(folder, "init", "--demo", "--with-setup"))
    plain = ok(prove(folder, "sweep", "--dry-run", **without))
    assert "[agent]" not in plain.out + plain.err
    with (folder / "prove.toml").open("a", encoding="utf-8") as spec:
        spec.write(f"\n[capture]\ninstrument = {instrument}\nmax_observation_bytes = 1024\n")
    dry, swept = ok(prove(folder, "sweep", "--dry-run", **without)), ok(prove(folder, "sweep", "--yes", **without))
    said = [[line for line in result.out.splitlines() if line.startswith("  capture  ")] for result in (dry, swept)]
    assert said[0] == said[1] and len(said[0]) == 1 and INSTALL in said[0][0], said
    assert ("openai" in said[0][0]) == ("openai" in instrument)
    (done,) = [line for line in swept.out.splitlines() if line.startswith("done  ")]
    assert INSTALL in done and "no spans" in done, done
    assert json.loads(ok(prove(folder, "sweep", "--dry-run", "--json", **without)).out)["verdict"] == "plan"


# ---------- a sweep in which every rollout errored ----------


def test_a_sweep_in_which_every_rollout_errored_prints_the_errors_own_words(folder: Path) -> None:
    """Most rollouts raise a KeyError, each with its own message, and the rest one ValueError, whose
    line is then the commonest line but not the commonest error."""
    ok(prove(folder, "init", "--demo", "--with-setup"))
    (folder / "prove_rollout.py").write_text(
        "def rollout(cfg, seed):\n    if seed % 3:\n        raise KeyError(f'order-{seed}')\n    raise ValueError('no stock')\n", encoding="utf-8")
    text = prove(folder, "sweep", "--yes")
    lines = text.out.splitlines()
    at = next(n for n, line in enumerate(lines) if line.startswith("stopped  every rollout errored"))
    assert text.code == 3 and lines[at].endswith("commonest KeyError"), text
    assert re.fullmatch(r"  the commonest error  KeyError: 'order-\d+' \(\d+ of 1,164\)", lines[at + 1]), lines[at:]
    assert lines[-1] == "  next: poisson-prove inspect latest --event KeyError --limit 3"
    document = prove(folder, "sweep", "--yes", "--json")
    assert document.code == 3 and json.loads(document.out)["verdict"] == "stopped" and "order-" not in document.out


# ---------- the saved heat map ----------


def labels(svg: str, anchor: str) -> list[str]:
    """An axis' labels in the order the picture gives them: the first axis left to right, the second
    from the bottom up."""
    found = re.findall(rf'<text x="([\d.]+)" y="([\d.]+)" class="dimt" text-anchor="{anchor}">([^<]*)</text>', svg)
    top = min(float(y) for _, y, _ in found)
    if anchor == "middle":
        return [label for _, label in sorted((float(x), label) for x, y, label in found if float(y) == top)]
    return [label for _, label in sorted((-float(y), label) for _, y, label in found)]


def saved_chart(folder: Path, kind: str, configs: Sequence[dict[str, object]]) -> Path:
    if not (folder / "kept").exists():
        for run_id in ("run-1", "run-2"):
            write_run(folder / "kept", run_id, ["fail", "ok"] * 5, configs=configs)
        ok(prove(folder, "--store", "kept", "diff", "--save"))
    (path,) = (folder / "kept").glob(f".poisson/artifacts/comparison/*/charts/{kind}-fail.svg")
    return path


def heatmap(folder: Path, configs: Sequence[dict[str, object]]) -> str:
    return saved_chart(folder, "heatmap", configs).read_text(encoding="utf-8")


NUMBERS = [10, 0.55, 2, 0.3, 0]


def test_the_saved_heat_map_has_a_number_axis_in_the_order_of_its_numbers(folder: Path) -> None:
    svg = heatmap(folder, [{"load": load, "gain": gain} for load, gain in product(NUMBERS, NUMBERS)])
    assert labels(svg, "middle") == labels(svg, "end") == ["0", "0.3", "0.55", "2", "10"]


def test_an_axis_of_words_is_in_the_order_of_its_letters_whatever_is_missing(folder: Path) -> None:
    """The first case ran at one rate only, so its conditions alone do not give the rates' order."""
    configs: list[dict[str, object]] = [{"case": "a", "rate": 10}, *({"case": case, "rate": rate} for case in "cb" for rate in NUMBERS)]
    svg = heatmap(folder, configs)
    assert labels(svg, "middle") == ["a", "b", "c"] and labels(svg, "end") == ["0", "0.3", "0.55", "2", "10"]


def test_one_axis_of_many_numbers_wraps_in_their_order(folder: Path) -> None:
    loads = [30, 4, 100, 0.5, 2, 10, 7, 1]
    svg = heatmap(folder, [{"load": load} for load in loads])
    shown = [float(text) for text in re.findall(r'class="dimt">([\d.]+)</text>', svg)]
    assert shown == sorted(loads), shown


@pytest.mark.parametrize("kind", ["differences", "limits"])
def test_the_saved_charts_of_differences_and_limits_list_the_conditions_in_that_order_too(folder: Path, kind: str) -> None:
    configs = [{"case": case, "load": load} for case in "ba" for load in NUMBERS]
    wanted = [f"case {case} · load {load}" for case in "ab" for load in ("0", "0.3", "0.55", "2", "10")]
    chart = saved_chart(folder, kind, configs)
    rows = [text for text in re.findall(r">([^<>]*)</text>", chart.read_text(encoding="utf-8")) if text.startswith("case ")]
    data = json.loads(chart.with_suffix(".json").read_text(encoding="utf-8"))
    assert rows == [row[data["columns"].index("condition")] for row in data["rows"]] == wanted
