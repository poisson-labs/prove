"""The files ``docs/recipes/in-ci.md`` gives a repository, run as GitHub runs them.

People copy the page's three files, so what is run here is the page's own text, never a copy: each
file is read out of the page, and a job's steps run in their order, each ``run`` line under ``bash
-e`` as a GitHub runner runs it, in a checkout fetched one commit deep.

**What stands in for GitHub** (``run_job``): the checkout is a real merge made by git, as
``refs/pull/N/merge`` is; ``actions/cache`` is a folder a key names, and a key with no exact match
takes the newest one it is the start of, as GitHub's does; ``gh`` and ``pip`` are small programs on
the ``PATH``. ``gh pr comment`` keeps a pull request's comments in a file and edits the last one the
posting account made. ``pip`` installs nothing, and refuses ``-e`` in a folder with no project file.
An expression the runner does not know fails the test, so a workflow cannot come to use one that is
not looked at here.

**What is held.**

- The baseline is the run of the main the checkout merged the pull request into, however far main has
  moved since the pull request was opened. A change for the worse fails on a main that improved, and
  a harmless one passes on a main that got worse.
- On any checkout but a merge of two the job stops and names no baseline, and a commit's message can
  neither add a parent nor hide one.
- The page's files alone give main a green first run.
- Each way a job ends leaves one comment, edited by the next push, and none holds an error's text.
- A pass says what size of rise it would have caught, at the level the gate counts at.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml

from conftest import blas_thread_cap, shared

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "docs" / "recipes" / "in-ci.md").read_text(encoding="utf-8")
FILES = dict(re.findall(r"<!-- docs-check: file (\S+) -->\n```\w+\n(.*?)```", PAGE, re.S))
BASELINE, GATE, SCRIPT = ".github/workflows/prove-baseline.yml", ".github/workflows/prove.yml", "make_comment.py"
BOT = "github-actions[bot]"

GH = f'''#!{sys.executable}
import json, os, sys
args = sys.argv[1:]
assert args[:2] == ["pr", "comment"] and os.environ["GH_TOKEN"], args
path = os.environ["FAKE_COMMENTS"]
comments = json.load(open(path)) if os.path.exists(path) else []
body = open(args[args.index("--body-file") + 1], encoding="utf-8").read()
mine = [c for c in comments if c["by"] == "{BOT}"]
if "--edit-last" in args and mine:
    mine[-1]["body"] = body
elif "--edit-last" in args and "--create-if-none" not in args:
    sys.exit("no comments found for current user")
else:
    comments.append({{"by": "{BOT}", "body": body}})
json.dump(comments, open(path, "w"))
'''
PIP = f'''#!{sys.executable}
import os, sys
args = sys.argv[1:]
assert args[0] == "install" and "poisson-prove" in args, args
if "-e" in args and not (os.path.exists("pyproject.toml") or os.path.exists("setup.py")):
    sys.exit("ERROR: . does not appear to be a Python project: neither 'setup.py' nor 'pyproject.toml' found.")
'''


def environment(home: Path) -> dict[str, str]:
    """What a command here is given: the install under test, a home of its own, and git with no
    settings of the person running the tests."""
    return {
        "PATH": f"{home / 'bin'}:{Path(sys.executable).parent}:{os.environ['PATH']}",
        "HOME": str(home),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in (("NAME", "a"), ("EMAIL", "a@example.invalid"))},
        **blas_thread_cap(),
    }


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=folder, env=environment(folder), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, (args, done.stderr)
    return done.stdout.strip()


def commit(repo: Path, message: str, **files: Callable[[str], str] | str) -> str:
    """One commit on the branch checked out: each file, its dots written as ``__``, given whole or
    as the change to make to it."""
    for name, new in files.items():
        path = repo / name.replace("__", ".")
        path.write_text(new if isinstance(new, str) else changed(path.read_text(encoding="utf-8"), new), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def changed(text: str, change: Callable[[str], str]) -> str:
    new = change(text)
    assert new != text, "the change found nothing to change"
    return new


def merged(repo: Path, main: str, *branches: str, message: str = "Merge") -> str:
    """The commit GitHub checks out for a pull request: ``main`` with the branch merged into it."""
    git(repo, "checkout", "-q", "--detach", main)
    git(repo, "merge", "-q", "--no-ff", "-m", message, *branches)
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", f"refs/checkouts/{sha}", sha)
    return sha


def checkout(repo: Path, sha: str, folder: Path) -> Path:
    """``sha`` alone, fetched one commit deep, as ``actions/checkout`` fetches it."""
    folder.mkdir(parents=True)
    git(folder, "init", "-q")
    git(repo, "update-ref", f"refs/checkouts/{sha}", sha)
    git(folder, "fetch", "-q", "--depth", "1", f"file://{repo}", f"refs/checkouts/{sha}")
    git(folder, "checkout", "-q", "FETCH_HEAD")
    assert git(folder, "rev-parse", "--is-shallow-repository") == "true"
    return folder


@dataclass
class Job:
    """One run of a workflow's job."""

    steps: dict[str, dict[str, Any]] = field(default_factory=dict)
    log: str = ""
    green: bool = True
    summary: str = ""

    def outcome(self, step: str) -> str:
        return str(self.steps[step]["outcome"])


def run_job(workflow: str, folder: Path, cache: Path, github: Mapping[str, Any], *, comments: Path | None = None) -> Job:
    """The one job of ``workflow``, the page's text or a changed one, in the checkout ``folder``."""
    (job,) = yaml.safe_load(workflow)["jobs"].values()
    ran, home = Job(), folder.parent / f"{folder.name}-home"
    (home / "bin").mkdir(parents=True)
    for name, program in (("gh", GH), ("pip", PIP)):
        (home / "bin" / name).write_text(program, encoding="utf-8")
        (home / "bin" / name).chmod(0o755)

    def value(text: str) -> str:
        def one(match: re.Match[str]) -> str:
            name = match.group(1)
            if name == "toJSON(steps)":
                return json.dumps(ran.steps)
            output = re.fullmatch(r"steps\.(\w+)\.outputs\.(\w+)", name)
            if output:
                return str(ran.steps[output.group(1)]["outputs"].get(output.group(2), ""))
            assert name in github, f"the workflow uses an expression this runner does not know: {name}"
            return str(github[name])

        return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", one, text)

    def wanted(condition: str | None) -> bool:
        if condition is None:
            return ran.green
        parts = condition.removeprefix("${{").removesuffix("}}").strip().split(" && ")

        def holds(part: str) -> bool:
            if part == "!cancelled()":
                return True
            one, equals, other = part.partition(" == ")
            for name in (one, other) if equals else (part.removeprefix("!"),):
                assert name in github, f"the workflow uses an expression this runner does not know: {part}"
            if equals:
                return bool(github[one] == github[other])
            return bool(github[part]) if part in github else not github[part.removeprefix("!")]

        return all([holds(part) for part in parts])

    for n, step in enumerate(job["steps"]):
        outcome, outputs = "success", {}
        with_ = {key: value(str(given)) for key, given in step.get("with", {}).items()}  # True for a YAML true
        uses = step.get("uses", "").partition("@")[0]
        if not wanted(step.get("if")):
            outcome = "skipped"
        elif uses in ("actions/checkout", "actions/setup-python"):
            assert "ref" not in with_, "the page's gate reads the checkout GitHub makes by default"
        elif uses == "actions/cache/save":
            if not (cache / with_["key"]).exists():
                shutil.copytree(folder / with_["path"], cache / with_["key"])
        elif uses == "actions/cache/restore":
            assert set(with_) <= {"path", "key", "fail-on-cache-miss"}, with_
            found = sorted((key for key in cache.iterdir() if key.name.startswith(with_["key"])), key=lambda key: key.stat().st_mtime)
            found = [key for key in found if key.name == with_["key"]] or found
            if found:
                shutil.copytree(found[-1], folder / with_["path"], dirs_exist_ok=True)
                ran.log += f"restored {found[-1].name}\n"
            elif with_.get("fail-on-cache-miss") == "True":
                outcome = "failure"
        else:
            assert not uses, uses
            (home / f"{n}.sh").write_text(value(step["run"]), encoding="utf-8")
            told, summary = home / f"{n}.output", home / f"{n}.summary"
            told.touch(), summary.touch()
            env = {**environment(home), "GITHUB_OUTPUT": str(told), "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_REPOSITORY": "you/agent",
                   "FAKE_COMMENTS": str(comments or home / "comments.json"), **{key: value(str(given)) for key, given in step.get("env", {}).items()}}
            done = subprocess.run(["bash", "-e", str(home / f"{n}.sh")], cwd=folder, env=env, capture_output=True, text=True, timeout=120)
            ran.log += done.stdout + done.stderr
            ran.summary += summary.read_text(encoding="utf-8")
            outputs = dict(line.split("=", 1) for line in told.read_text(encoding="utf-8").splitlines())
            outputs = {**outputs, "exit": str(done.returncode)} if step.get("id") == "check" else outputs
            outcome = "success" if done.returncode == 0 else "failure"
        ran.green = ran.green and outcome != "failure"
        if step.get("id"):
            ran.steps[step["id"]] = {"outcome": outcome, "conclusion": outcome, "outputs": outputs}
    return ran


# ---------- the repository: one main that moves, and the pull requests opened before it did ----------


@dataclass(frozen=True)
class World:
    repo: Path
    cache: Path
    mains: dict[str, str]
    #: each pull request's branch, all opened on the first main
    pulls: tuple[str, ...]


def _build(folder: Path) -> World:
    repo, cache = folder / "repo", folder / "cache"
    repo.mkdir(), cache.mkdir()
    git(repo, "init", "-q", "-b", "main")
    made = subprocess.run([str(Path(sys.executable).parent / "poisson-prove"), "init", "--demo", "--with-setup"], cwd=repo,
                          env=environment(folder), capture_output=True, text=True, timeout=120)
    assert made.returncode == 0, made.stderr
    for name, text in FILES.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    opened_on = commit(repo, "the agent, its spec and the page's files", __gitignore="prove-runs/\n")
    pulls: dict[str, dict[str, Callable[[str], str] | str]] = {
        "refunds-worse": {"support_bot__py": lambda text: text.replace('"refund": 0.30', '"refund": 0.45')},
        "harmless": {"lookup__py": "TABLE = {}\n"},
        "crash": {"support_bot__py": lambda text: text.replace("steps=steps)", "token_sk_live_123=steps)")},
    }
    for branch, files in pulls.items():
        git(repo, "checkout", "-q", "-b", branch, opened_on)
        commit(repo, branch, **files)
    moves: dict[str, dict[str, Callable[[str], str] | str]] = {
        "improved": {"prompts__py": lambda text: text.replace("refunding.", "refunding. Think step by step.")},
        "worse": {"support_bot__py": lambda text: text.replace('"password": 0.10', '"password": 0.35')},
    }
    mains = {"opened on": opened_on}
    for name, files in moves.items():
        git(repo, "checkout", "-q", "-b", f"main-{name}", opened_on)
        mains[name] = commit(repo, f"main {name}", **files)
        baseline(repo, cache, mains[name], folder / f"job-{name}")
    baseline(repo, cache, opened_on, folder / "job-opened-on")
    return World(repo, cache, mains, tuple(pulls))


def baseline(repo: Path, cache: Path, sha: str, folder: Path) -> Job:
    ran = run_job(FILES[BASELINE], checkout(repo, sha, folder), cache, {"github.sha": sha})
    assert ran.green, ran.log
    return ran


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    """Three mains, each with its baseline stored by the page's own workflow; read, never written."""
    built: World = shared(tmp_path_factory, "ci-recipe-world", _build)
    return built


def head_repo(source: str | None, *, is_a_fork: bool) -> dict[str, Any]:
    """What GitHub says of the repository a pull request comes from: its name, and whether it is a
    fork of any other. A deleted one is null, and an expression reads its fields as null."""
    head = "github.event.pull_request.head.repo"
    return {f"{head}.full_name": source, f"{head}.fork": None if source is None else is_a_fork}


def gate(world: World, pull: str, main: str, folder: Path, *, cache: Path | None = None, comments: Path | None = None,
         source: str | None = "you/agent", is_a_fork: bool = False) -> Job:
    """The page's gate on the pull request from the repository ``source`` into ``you/agent``, as
    GitHub runs it once main is at ``main``."""
    repo = folder.parent / f"{folder.name}-repo"
    git(folder.parent, "clone", "-q", "--no-local", str(world.repo), str(repo))
    sha = merged(repo, world.mains[main], f"origin/{pull}")
    github = {
        "github.sha": sha, "github.ref": "refs/pull/7/merge", "github.token": "a-token", "github.server_url": "https://github.com",
        "github.repository": "you/agent", "github.run_id": 11, "job.check_run_id": 22, "github.event.pull_request.number": 7,
        "github.event.pull_request.base.sha": world.mains["opened on"], **head_repo(source, is_a_fork=is_a_fork),
    }
    return run_job(FILES[GATE], checkout(repo, sha, folder), cache or world.cache, github, comments=comments)


def comment_of(path: Path) -> str:
    (one,) = json.loads(path.read_text(encoding="utf-8"))
    assert one["by"] == BOT
    return str(one["body"])


# ---------- the main a pull request is compared with ----------


def base_step(folder: Path) -> tuple[int, str]:
    """The page's ``base`` step alone, in ``folder``: its exit code and what it wrote for later steps."""
    (step,) = [s for s in yaml.safe_load(FILES[GATE])["jobs"]["prove"]["steps"] if s.get("id") == "base"]
    told, script = folder.parent / "output", folder.parent / "base.sh"
    told.write_text("", encoding="utf-8")
    script.write_text(step["run"], encoding="utf-8")
    done = subprocess.run(["bash", "-e", str(script)], cwd=folder, env={**environment(folder.parent), "GITHUB_OUTPUT": str(told)},
                          capture_output=True, text=True, timeout=60)
    return done.returncode, told.read_text(encoding="utf-8")


@pytest.fixture
def small(tmp_path: Path) -> tuple[Path, str]:
    """A repository whose main moved after two branches were cut, and the main it moved to."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    opened_on = commit(repo, "opened on", a="1")
    for branch in ("one", "two"):
        git(repo, "checkout", "-q", "-b", branch, opened_on)
        commit(repo, branch, **{branch: branch})
    git(repo, "checkout", "-q", "main")
    return repo, commit(repo, "main moved", b="2")


@pytest.mark.parametrize("message", ["Merge one into main", f"Merge one\n\nparent {'0' * 40}\nparent {'1' * 40}"], ids=["plain", "a message with parent lines"])
def test_the_base_is_the_main_the_checkout_merged_into(small: tuple[Path, str], tmp_path: Path, message: str) -> None:
    repo, today = small
    folder = checkout(repo, merged(repo, today, "one", message=message), tmp_path / "work")
    assert base_step(folder) == (0, f"sha={today}\n")


@pytest.mark.parametrize("what", ["an ordinary commit", "an ordinary commit whose message has a parent line", "a merge of three", "an empty repository"])
def test_the_base_step_stops_on_any_checkout_but_a_merge_of_two(small: tuple[Path, str], tmp_path: Path, what: str) -> None:
    repo, today = small
    if what == "an empty repository":
        folder = tmp_path / "work"
        folder.mkdir()
        git(folder, "init", "-q")
    elif what == "a merge of three":
        folder = checkout(repo, merged(repo, today, "one", "two"), tmp_path / "work")
        assert git(folder, "cat-file", "-p", "HEAD").count("\nparent ") == 3
    else:
        message = f"a change\n\nparent {'0' * 40}" if "message" in what else "a change"
        folder = checkout(repo, commit(repo, message, c="3"), tmp_path / "work")
    assert base_step(folder) == (1, "")


@pytest.mark.parametrize("pull,main,code,counted", [("refunds-worse", "improved", 4, "worse"), ("harmless", "worse", 0, None)],
                         ids=["a change for the worse, main improved since", "a harmless change, main worse since"])
def test_a_pull_request_is_compared_with_the_main_it_goes_into(world: World, tmp_path: Path, pull: str, main: str, code: int, counted: str | None) -> None:
    ran = gate(world, pull, main, tmp_path / "work", comments=tmp_path / "comments.json")
    assert ran.steps["check"]["outputs"]["exit"] == str(code), ran.log
    assert ran.green == (code == 0)
    assert f"restored prove-baseline-{world.mains[main]}\n" in ran.log
    comment = comment_of(tmp_path / "comments.json")
    assert world.mains[main][:7] in comment and world.mains["opened on"][:7] not in comment
    rows = [line.rstrip(" |").rpartition("| ")[2] for line in comment.splitlines() if line.startswith(("| unresolved", "| timeout"))]
    assert set(rows) == ({counted} if counted else set()), comment


# ---------- one comment, however a job ends ----------


def test_main_gets_a_baseline_from_the_pages_files_alone(world: World) -> None:
    assert sorted(key.name for key in world.cache.iterdir()) == sorted(f"prove-baseline-{sha}" for sha in world.mains.values())
    assert not (world.repo / "pyproject.toml").exists()


def test_a_sweep_that_stops_leaves_a_comment_without_the_errors_text(world: World, tmp_path: Path) -> None:
    ran = gate(world, "crash", "opened on", tmp_path / "work", comments=tmp_path / "comments.json")
    assert (ran.green, ran.outcome("sweep"), ran.outcome("check")) == (False, "failure", "skipped")
    comment = comment_of(tmp_path / "comments.json")
    assert "nothing was compared" in comment and "poisson-prove sweep" in comment
    assert "https://github.com/you/agent/actions/runs/11/job/22" in comment
    assert not re.search(r"sk_live|TypeError|keyword", comment + ran.summary), comment
    # The command the comment sends a reader to: the last line of the same sweep shows the error.
    home = environment(tmp_path)
    swept = subprocess.run(["poisson-prove", "sweep", "--yes"], cwd=tmp_path / "work", env=home, capture_output=True, text=True, timeout=120)
    said = swept.stdout.splitlines()[-1].strip()
    assert said.startswith("next: poisson-prove "), said
    shown = subprocess.run(["bash", "-c", said.removeprefix("next: ")], cwd=tmp_path / "work", env=home, capture_output=True, text=True, timeout=120)
    assert shown.returncode == 0 and "sk_live" in shown.stdout, shown.stdout + shown.stderr


def test_a_missing_baseline_leaves_a_comment_and_the_same_merge_passes_once_it_is_stored(world: World, tmp_path: Path) -> None:
    cache, comments = tmp_path / "cache", tmp_path / "comments.json"
    shutil.copytree(world.cache / f"prove-baseline-{world.mains['opened on']}", cache / f"prove-baseline-{world.mains['opened on']}")
    ran = gate(world, "harmless", "worse", tmp_path / "first", cache=cache, comments=comments)
    assert (ran.green, ran.outcome("baseline"), ran.outcome("sweep")) == (False, "failure", "skipped")
    comment = comment_of(comments)
    assert "nothing was compared" in comment and world.mains["worse"][:7] in comment and "prove-baseline" in comment
    shutil.copytree(world.cache / f"prove-baseline-{world.mains['worse']}", cache / f"prove-baseline-{world.mains['worse']}")
    again = gate(world, "harmless", "worse", tmp_path / "second", cache=cache, comments=comments)
    assert again.green, again.log
    assert "Prove: passed" in comment_of(comments)


def test_a_job_that_never_reached_the_sweep_says_so(world: World, tmp_path: Path) -> None:
    """An install that fails must not leave the comment of the push before it standing."""
    (tmp_path / "comments.json").write_text(json.dumps([{"by": BOT, "body": "**Prove: passed**"}]), encoding="utf-8")
    broken = changed(FILES[GATE], lambda text: text.replace("pip install poisson-prove", "pip install poisson-prove -e ."))
    folder = checkout(world.repo, world.mains["worse"], tmp_path / "work")
    github = {"github.token": "a-token", "github.server_url": "https://github.com", "github.repository": "you/agent",
              "github.run_id": 11, "job.check_run_id": 22, "github.event.pull_request.number": 7, **head_repo("you/agent", is_a_fork=False)}
    ran = run_job(broken, folder, world.cache, github, comments=tmp_path / "comments.json")
    assert (ran.green, ran.outcome("base"), ran.outcome("check")) == (False, "skipped", "skipped")
    assert "nothing was compared" in comment_of(tmp_path / "comments.json")


@pytest.mark.parametrize("source", ["someone/agent", None], ids=["a fork", "a fork deleted since"])
def test_a_fork_has_its_comment_on_the_summary_page_only(world: World, tmp_path: Path, source: str | None) -> None:
    ran = gate(world, "harmless", "opened on", tmp_path / "work", comments=tmp_path / "comments.json", source=source, is_a_fork=True)
    assert ran.green and "Prove: passed" in ran.summary
    assert not (tmp_path / "comments.json").exists()


def test_a_repository_that_is_itself_a_fork_has_its_own_pull_requests_comments(world: World, tmp_path: Path) -> None:
    ran = gate(world, "harmless", "opened on", tmp_path / "work", comments=tmp_path / "comments.json", is_a_fork=True)
    assert ran.green and "Prove: passed" in comment_of(tmp_path / "comments.json")


def test_a_newer_push_stops_the_job_of_the_one_before() -> None:
    """Two jobs of one pull request would edit one comment, and the older could be the last to."""
    (group,) = re.findall(r"^  group: (.+)$", FILES[GATE], re.M)
    assert "${{ github.ref }}" in group and yaml.safe_load(FILES[GATE])["concurrency"]["cancel-in-progress"] is True


# ---------- what a pass could have missed ----------

#: Words of the statistics, which the person who wrote the change need not know.
STATISTICS = re.compile(r"mcnemar|fisher|holm|bonferroni|paired|p-value|\bq\b|\bmde\b|detection|family|significan|confidence|power|alpha|null", re.I)


@pytest.fixture
def passed(world: World, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """``check --json`` on two runs of the same agent, a copy the test may change."""

    def build(folder: Path) -> dict[str, Any]:
        ran = gate(world, "harmless", "opened on", folder / "work")
        assert ran.green, ran.log
        document: dict[str, Any] = json.loads((folder / "work" / "check.json").read_text(encoding="utf-8"))
        return document

    document: dict[str, Any] = json.loads(json.dumps(shared(tmp_path_factory, "ci-recipe-passed", build)))
    return document


def said_of(document: Mapping[str, Any], folder: Path) -> str:
    """The comment ``make_comment.py`` makes of a document, run by hand, with nothing of a job's around it."""
    (folder / SCRIPT).write_text(FILES[SCRIPT], encoding="utf-8")
    (folder / "check.json").write_text(json.dumps(document), encoding="utf-8")
    done = subprocess.run([sys.executable, SCRIPT, "check.json"], cwd=folder, env=environment(folder), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


def limits(document: Mapping[str, Any], *sizes: float | None) -> None:
    """Give every condition a limit the gate counts at, the sizes in turn, and a flag's limit well under it."""
    cells = [cell for event in document["by_event"].values() for cell in event["cells"]]
    for n, cell in enumerate(cells):
        size = sizes[n % len(sizes)]
        cell.update(mde_rise_verdict=size, mde_rise=None if size is None else size / 2, mde_fall_verdict=0.9, mde_fall=0.9,
                    mde_rise_note="none detectable" if size is None else None, mde_fall_note=None)


def test_a_pass_says_in_plain_words_what_it_could_have_missed(passed: dict[str, Any], tmp_path: Path) -> None:
    said = said_of(passed, tmp_path)
    assert said.startswith("**Prove: passed**\n\nNo condition counted as worse."), said
    sizes = [cell["mde_rise_verdict"] for event in passed["by_event"].values() for cell in event["cells"]]
    low, high = (int(n) for n in re.search(r"(\d+) to (\d+) percentage points", said).groups())  # type: ignore[union-attr]
    assert low - 1 < 100 * min(sizes) <= low and high - 1 < 100 * max(sizes) <= high, (said, sizes)
    assert "4 times in 5" in said and "smaller" in said
    assert not STATISTICS.search(said), said


def test_a_size_is_rounded_up_and_given_once_when_the_conditions_agree(passed: dict[str, Any], tmp_path: Path) -> None:
    limits(passed, 0.1201)
    said = said_of(passed, tmp_path)
    assert "13 percentage points" in said and " to " not in said.partition("percentage points")[0], said
    limits(passed, 0.07)
    assert " 7 percentage points" in said_of(passed, tmp_path), "0.07 is 7 points, not 8"


def test_a_condition_in_which_no_rise_is_caught_is_named(passed: dict[str, Any], tmp_path: Path) -> None:
    limits(passed, 0.2, *[0.1] * 10, None)
    (blind,) = [(event, cell["config"]) for event, e in passed["by_event"].items() for cell in e["cells"] if cell["mde_rise_verdict"] is None]
    said = said_of(passed, tmp_path)
    assert "10 to 20 percentage points" in said
    where = f"{blind[0]} in " + " · ".join(f"{axis} {value}" for axis, value in blind[1].items())
    assert re.search(rf"No change for the worse[^.]*for: {re.escape(where)}\.\n", said), said


def test_a_pass_that_could_catch_nothing_gives_no_size(passed: dict[str, Any], tmp_path: Path) -> None:
    limits(passed, None)
    said = said_of(passed, tmp_path)
    assert "however large" in said and "percentage points" not in said, said
    assert not STATISTICS.search(said), said


def cells_of(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [cell for event in document["by_event"].values() for cell in event["cells"]]


@pytest.mark.parametrize("kind,way", [("failure", "rise"), ("success", "fall")])
def test_a_condition_that_cannot_get_worse_is_not_said_to_be_missed(passed: dict[str, Any], tmp_path: Path, kind: str, way: str) -> None:
    """One that fails every time already has no room for a change for the worse, so none is missed
    there. One where a change could come and none is caught is still named, and it alone."""
    limits(passed, 0.1)
    for event in passed["by_event"].values():
        event["kind"] = kind
    full, blind = cells_of(passed)[:2]
    full.update({f"mde_{way}_verdict": None, f"mde_{way}": None, f"mde_{way}_note": "no room"})
    assert "however large" not in said_of(passed, tmp_path)
    blind.update({f"mde_{way}_verdict": None, f"mde_{way}": None, f"mde_{way}_note": "none detectable"})
    (line,) = re.findall(r"No change for the worse, however large.*", said_of(passed, tmp_path))
    assert line.count(" in ") - line.count(" in 5") == 1, line
    assert " · ".join(f"{axis} {value}" for axis, value in blind["config"].items()) in line, line


def test_an_event_that_is_a_success_is_judged_by_its_fall(passed: dict[str, Any], tmp_path: Path) -> None:
    limits(passed, 0.1)
    for event in passed["by_event"].values():
        event["kind"] = "success"
    cells_of(passed)[0].update(mde_fall_verdict=None, mde_fall=None, mde_fall_note="none detectable")
    said = said_of(passed, tmp_path)
    assert "90 percentage points" in said and "however large" in said
    assert not re.search(r"\brises?\b", said), said


def test_a_document_without_the_gates_own_limit_gives_the_flags(passed: dict[str, Any], tmp_path: Path) -> None:
    limits(passed, 0.3)
    for event in passed["by_event"].values():
        for cell in event["cells"]:
            del cell["mde_rise_verdict"]
    assert "15 percentage points" in said_of(passed, tmp_path)


def test_the_sentence_loses_its_method_and_nothing_else(passed: dict[str, Any], tmp_path: Path) -> None:
    """The check's sentence ends in the method in brackets, which the comment leaves out; what it says
    of a condition that was not compared, or was flagged and not counted, stays."""
    whole = passed["sentence"]
    assert whole.endswith(" (paired test on shared seeds)")
    assert whole.removesuffix(" (paired test on shared seeds)") + "\n" in said_of(passed, tmp_path)
    added = "; not compared, which does not fail the gate: only the second run has ticket new (beta)"
    passed["sentence"] = whole.replace(" (paired", f"{added} (paired")
    assert f"{added}\n" in said_of(passed, tmp_path)
