"""What a cloud sweep sends of this machine, and what its plan says of it.

- the passed variables go through the relay with the code, and the ``Traffic:`` line says so
- a ``.env`` file stays here by whatever road the package leads to it: a link under another name,
  a link to a link, a folder of that name
- an import that only a type checker follows is not one the bundle has to carry

On the fakes of ``rb_cloud_support.py``: no account is touched.
"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

import pytest
from rb_cloud_support import CloudWorld
from test_cla_cloud_live_agents import (
    OK,
    ROOT,
    agent,
    document,
    flat,
    package,
    plan_line,
    refusal,
    sent,
    sweep,
    w,  # noqa: F401 - a fixture
)

from poisson_prove import _agent_code

RELAY = (
    "between this machine and the nodes through Burla's relay (the cluster software Prove uses); "
    "the store stays on this machine"
)


# ---------- the relay ----------


def test_the_plan_says_the_passed_variables_go_through_the_relay(w: CloudWorld) -> None:  # noqa: F811
    a = agent(w)
    done = sweep(w, a, "--dry-run")
    assert plan_line(done, "Traffic:") == f"Traffic: your code, its inputs and its results go {RELAY}"
    done = sweep(w, a, "--dry-run", pass_env=["LA_KEY"])
    assert plan_line(done, "Traffic:") == (
        f"Traffic: your code, its inputs, the variables it is passed and its results go {RELAY}"
    )


def test_the_page_says_it_where_it_says_what_leaves_this_machine() -> None:
    page = flat((ROOT / "docs" / "backends.md").read_text(encoding="utf-8"))
    section = page.split("### What leaves this machine")[1].split("### ")[0]
    assert "So do the variables `pass_env` names, with their values" in section, section


def test_the_page_says_what_is_sent_of_an_aws_sign_in() -> None:
    page = flat((ROOT / "docs" / "backends.md").read_text(encoding="utf-8"))
    section = page.split("### What leaves this machine")[1].split("### ")[0]
    (item,) = [part for part in section.split(" - ") if "sign-in, the last part of its ARN" in part]
    assert item.startswith("The first time an AWS account is used from this machine") and "burla_credentials.json" in item


# ---------- .env files ----------


def link(at: Path, to: str | Path) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.symlink_to(to)


def left_out(line: str) -> list[str]:
    said = line.partition(" · left out: ")[2].partition(" (name its variables")[0]
    return said.split(", ") if said else []


def also_sent(line: str) -> list[str]:
    said = line.partition(" · also sent, not .py: ")[2].partition(" · ")[0]
    return said.split(", ") if said else []


def test_a_link_that_leads_to_an_env_file_stays_here(w: CloudWorld) -> None:  # noqa: F811
    a = agent(w, files={"sub/__init__.py": ""})
    n, outside = a.name, w.root / "outside"
    outside.mkdir()
    (outside / ".env").write_text("K=secret\n", encoding="utf-8")
    (outside / ".env.prod").write_text("K=secret\n", encoding="utf-8")
    (outside / "plain.txt").write_text("K=secret\n", encoding="utf-8")
    (outside / "kept").mkdir()
    (outside / "kept" / "prod").write_text("K=secret\n", encoding="utf-8")
    link(outside / "middle", ".env")
    link(outside / "named" / ".env", "../plain.txt")
    link(outside / "folder" / ".env", "../kept")
    link(a.folder / "env_link", outside / ".env")
    link(a.folder / "cfg.py", outside / ".env.prod")
    link(a.folder / "sub" / "twice.py", outside / "middle")
    link(a.folder / "through", outside / "named" / ".env")
    link(a.folder / "inside_one", outside / "folder" / ".env" / "prod")
    link(a.folder / ".env", outside / "plain.txt")
    done = sweep(w, a, "--dry-run")
    assert done.code == 0, done
    assert sorted(sent(n)) == [f"{n}/__init__.py", f"{n}/sub/__init__.py"]
    line = plan_line(done, "Bundle:")
    assert left_out(line) == sorted(
        f"{n}/{name}" for name in (".env", "cfg.py", "env_link", "inside_one", "sub/twice.py", "through")
    ), line
    assert also_sent(line) == [], line


def test_a_link_that_leads_round_to_itself_is_not_followed_for_ever(tmp_path: Path) -> None:
    from poisson_prove import executor_cloud as ec

    link(tmp_path / "a", "b")
    link(tmp_path / "b", "a")
    assert not ec._leads_to_env(tmp_path / "a", tmp_path)


def test_a_folder_named_env_stays_here_whole_and_is_named_once(w: CloudWorld) -> None:  # noqa: F811
    a = agent(w, files={
        ".env/prod": "K=secret\n", ".env/more/deep.py": "K = 1\n", "sub/__init__.py": "",
        "sub/.env.d/one": "K=secret\n", "sub/.env.d/two": "K=secret\n", "environment/x.py": "X = 1\n",
    })
    n = a.name
    done = sweep(w, a, "--dry-run")
    assert sorted(sent(n)) == [f"{n}/__init__.py", f"{n}/environment/x.py", f"{n}/sub/__init__.py"]
    assert left_out(plan_line(done, "Bundle:")) == [f"{n}/.env/", f"{n}/sub/.env.d/"], done


def test_a_package_under_a_folder_named_env_is_sent(w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """An environment is often kept in a folder of that name, with packages in it."""
    here = w.root / ".env" / "lib"
    folder = here / "la_in_env"
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text("X = 1\n", encoding="utf-8")
    link(folder / "again.py", "__init__.py")
    link(folder / "whole.py", folder / "__init__.py")
    monkeypatch.syspath_prepend(str(here))
    assert sorted(sent("la_in_env")) == ["la_in_env/__init__.py", "la_in_env/again.py", "la_in_env/whole.py"]


def test_a_link_out_of_the_package_is_sent_and_named_by_what_it_leads_to(w: CloudWorld) -> None:  # noqa: F811
    a = agent(w)
    outside = w.root / "outside"
    outside.mkdir()
    (outside / "keys.toml").write_text("k = 1\n", encoding="utf-8")
    (outside / "code.py").write_text("X = 1\n", encoding="utf-8")
    link(a.folder / "settings.py", outside / "keys.toml")
    link(a.folder / "tools.py", outside / "code.py")
    done = sweep(w, a, "--dry-run")
    n = a.name
    assert sorted(sent(n)) == [f"{n}/__init__.py", f"{n}/settings.py", f"{n}/tools.py"]
    assert also_sent(plan_line(done, "Bundle:")) == [f"{n}/settings.py"], done
    doc = document(w.sweep("--dry-run", "--json", target=a.target))
    assert doc["plan"]["cloud"]["bundle_other_files"] == [f"{n}/settings.py"]


def test_a_linked_folder_is_not_sent(w: CloudWorld) -> None:  # noqa: F811
    a = agent(w)
    outside = w.root / "outside"
    outside.mkdir()
    (outside / "x.py").write_text("X = 1\n", encoding="utf-8")
    link(a.folder / "linked", outside)
    assert sorted(sent(a.name)) == [f"{a.name}/__init__.py"]


def test_a_files_name_is_printed_as_its_escape(w: CloudWorld) -> None:  # noqa: F811
    a = agent(w, files={"re\x1b[31md.txt": "x\n", ".env.\x1b[31m": "x\n"})
    line = plan_line(sweep(w, a, "--dry-run"), "Bundle:")
    assert also_sent(line) == [f"{a.name}/re\\u001b[31md.txt"], line
    assert left_out(line) == [f"{a.name}/.env.\\u001b[31m"], line


# ---------- imports for a type checker ----------

#: A module's first lines and the test of its block, for each way to say that only a type checker
#: reads the block.
NEVER_RUN = {
    "the name": ("from typing import TYPE_CHECKING", "TYPE_CHECKING"),
    "the module's": ("import typing", "typing.TYPE_CHECKING"),
    "the name, as another": ("from typing import TYPE_CHECKING as checking", "checking"),
    "the module's, as another": ("import typing as t", "t.TYPE_CHECKING"),
    "all of typing": ("from typing import *", "TYPE_CHECKING"),
    "the module's own false": ("TYPE_CHECKING = False", "TYPE_CHECKING"),
    "the module's own false, with its type": ("TYPE_CHECKING: bool = False", "TYPE_CHECKING"),
}


def needs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> _agent_code.Needs:
    """What a target needs whose helper module is ``text``; ``tc_types`` and ``tc_real`` are local
    packages."""
    name = f"tc_agent_{abs(hash(text))}_{os.getpid()}"
    for folder, files in {
        name: {"__init__.py": f"from {name} import helper\n", "helper.py": text},
        "tc_types": {"__init__.py": ""}, "tc_real": {"__init__.py": ""},
    }.items():
        for file, body in files.items():
            path = tmp_path / folder / file
            path.parent.mkdir(exist_ok=True)
            path.write_text(body, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    found = _agent_code.read(f"{name}:rollout")
    return _agent_code.Needs(found.packages - {name}, found.variables)


@pytest.mark.parametrize("how", NEVER_RUN)
def test_a_block_for_a_type_checker_needs_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str) -> None:
    first, test = NEVER_RUN[how]
    text = (f"import os\n{first}\nif {test}:\n    import tc_types\n    X = os.environ['TC_NEVER']\n"
            "else:\n    import tc_real\n    Y = os.environ['TC_ELSE']\n")
    assert needs(tmp_path, monkeypatch, text) == _agent_code.Needs(frozenset({"tc_real"}), frozenset({"TC_ELSE"}))


@pytest.mark.parametrize("text", [
    "import os\nTYPE_CHECKING = os.name\nif TYPE_CHECKING:\n    import tc_types\n",
    "TYPE_CHECKING = False\nTYPE_CHECKING = True\nif TYPE_CHECKING:\n    import tc_types\n",
    "from typing import TYPE_CHECKING\nif not TYPE_CHECKING:\n    import tc_types\n",
    "from typing import TYPE_CHECKING\nif TYPE_CHECKING or len('a'):\n    import tc_types\n",
    "import types as typing\nif typing.TYPE_CHECKING:\n    import tc_types\n",
], ids=["a name of its own", "set twice", "not", "or", "another module"])
def test_a_block_that_may_run_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    assert needs(tmp_path, monkeypatch, text).packages == {"tc_types"}


@pytest.mark.parametrize("where", ["the target's module", "a helper"])
def test_a_sweep_whose_types_alone_are_not_listed_is_not_refused(w: CloudWorld, where: str) -> None:  # noqa: F811
    types = f"la_types_{where.count(' ')}_{os.getpid()}"
    package(w, types, {"__init__.py": "class Thing:\n    pass\n"})
    block = f"from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import {types}\n"
    a = agent(w, OK, top=block) if where.startswith("the") else agent(
        w, OK, top="from . import helper\n", files={"helper.py": textwrap.dedent(block)})
    done = sweep(w, a, "--dry-run")
    assert done.code == 0, refusal(done)
