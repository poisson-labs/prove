"""An agent kept in single files is told once what a cloud account needs, and following it works.

The bundle a worker gets carries package folders. For a target in ``prove_rollout.py`` beside
``support_bot.py`` the plan used to say "add them to [cloud] packages", and with them added,
"not an installed package folder": two errors that sent the reader in a circle. The last test does
what the message says, with the files it names, and the dry run passes.

On the fakes of ``rb_cloud_support.py``: no account is touched, and a dry run starts nothing.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from rb_cloud_support import CloudWorld, Pool, cloud_table, world

_N = itertools.count()
REPO = Path(__file__).resolve().parents[1]
BOT = """
from {prompts} import SYSTEM


def answer(ticket):
    return SYSTEM + ticket
"""
ROLLOUT = """
from poisson_prove.episode import Episode
from {bot} import answer


def rollout(cfg, seed):
    answer(cfg["cell"])
    return Episode(outcome="survived", t=1.0, horizon=1.0)
"""


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool()
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            (tmp_path / "agent").mkdir()
            monkeypatch.syspath_prepend(str(tmp_path / "agent"))
            yield made
    finally:
        pool.stop()


@pytest.fixture
def files(w: CloudWorld) -> list[str]:
    """The three modules, in the agent's folder: the rollout, the bot, the bot's prompts."""
    n = next(_N)
    rollout, bot, prompts = f"sf_rollout_{n}", f"sf_bot_{n}", f"sf_prompts_{n}"
    folder = w.root / "agent"
    (folder / f"{prompts}.py").write_text('SYSTEM = "Answer the ticket."\n', encoding="utf-8")
    (folder / f"{bot}.py").write_text(BOT.format(prompts=prompts), encoding="utf-8")
    (folder / f"{rollout}.py").write_text(ROLLOUT.format(bot=bot), encoding="utf-8")
    return [rollout, bot, prompts]


def refusal(w: CloudWorld, target: str, packages: list[str] | None) -> str:
    w.write_spec(table=cloud_table(packages=packages))
    done = w.sweep("--dry-run", target=target)
    assert done.code == 1 and len(done.errors) == 1, done
    assert w.heads() == [] and w.ledger() == [], done
    return done.errors[0]


def says_what_to_do(error: str) -> bool:
    return all(words in error for words in ("folder", "__init__.py", "[cloud] packages"))


def test_the_first_refusal_names_the_files_and_what_to_do(w: CloudWorld, files: list[str]) -> None:
    rollout, bot, _ = files
    error = refusal(w, f"{rollout}:rollout", None)
    assert f"{rollout}.py" in error and f"{bot}.py" in error, error
    assert says_what_to_do(error) and "add them to" not in error, error


def test_a_single_file_listed_in_packages_is_told_the_same(w: CloudWorld, files: list[str]) -> None:
    rollout, bot, _ = files
    error = refusal(w, f"{rollout}:rollout", [bot, rollout])
    assert f"{bot}.py" in error and says_what_to_do(error), error


def test_a_package_folder_the_bundle_lacks_is_still_to_be_added(w: CloudWorld, files: list[str]) -> None:
    rollout, _, _ = files
    extra = f"sf_pkg_{next(_N)}"
    (w.root / "agent" / extra).mkdir()
    (w.root / "agent" / extra / "__init__.py").write_text("", encoding="utf-8")
    path = w.root / "agent" / f"{rollout}.py"
    path.write_text(f"import {extra}\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    error = refusal(w, f"{rollout}:rollout", None)
    assert f"does not carry {extra}, which the target needs; add it to [cloud] packages" in error
    assert f"{rollout}.py" in error and f"{extra}.py" not in error and says_what_to_do(error), error


def test_a_name_that_is_nowhere_is_still_said_not_to_be_a_package(w: CloudWorld, files: list[str]) -> None:
    error = refusal(w, f"{files[0]}:rollout", ["sf_not_there"])
    assert "sf_not_there" in error and "is not an installed package folder" in error, error


def test_doing_what_the_message_says_passes_the_dry_run(w: CloudWorld, files: list[str]) -> None:
    rollout, bot, prompts = files
    error = refusal(w, f"{rollout}:rollout", None)
    assert "and any file they import" in error, error
    named = [*re.findall(r"(sf_\w+)\.py", error), prompts]
    assert sorted(named) == sorted(files), error
    package = f"sf_agent_{next(_N)}"
    folder = w.root / "agent" / package
    folder.mkdir()
    (folder / "__init__.py").write_text("", encoding="utf-8")
    for name in named:
        text = (w.root / "agent" / f"{name}.py").read_text(encoding="utf-8")
        (folder / f"{name}.py").write_text(text.replace("from sf_", f"from {package}.sf_"), encoding="utf-8")
        (w.root / "agent" / f"{name}.py").unlink()
    w.write_spec(table=cloud_table(packages=[package]))
    done = w.sweep("--dry-run", target=f"{package}.{rollout}:rollout")
    assert done.code == 0, done


@pytest.mark.parametrize("page", ["docs/backends.md", "docs/sweep-spec.md"])
def test_the_pages_say_a_single_file_cannot_go(page: str) -> None:
    text = " ".join((REPO / page).read_text(encoding="utf-8").split())
    assert re.search(r"single `?\.py`? file[^.]*(`\.py`)?[^.]*`__init__\.py`", text), page
