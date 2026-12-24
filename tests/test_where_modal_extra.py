"""``where`` does not call Modal ready on a machine without the ``modal`` extra.

The sign-in check asked Modal's client for its token and took a client that could not be
imported as nothing to report, so a machine with no ``modal`` package read "signed in, ready"
and the next sweep refused for the missing extra.

The package is made absent in the child process (``sys.modules["modal"] = None``), so these
tests say the same on a machine that has the extra installed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import _where, _where_checks

NO_MODAL = 'import sys\nsys.modules["modal"] = None\n'
INSTALL = 'pip install "poisson-prove[modal]"'
NEEDS = 'the modal backend needs the "modal" extra, which is not installed'
SPEC = (
    'target = "pkg.mod:rollout"\ntarget_id = "w"\nt_unit = "steps"\nreplicates = 8\n\n'
    '[axes.cell]\ntype = "categorical"\nvalues = ["a", "b"]\n'
)


class Scene:
    def __init__(self, root: Path) -> None:
        self.work = root / "work"
        self.home = root / "home"
        self.work.mkdir()
        self.home.mkdir()
        self.spec = self.work / "prove.toml"
        self.spec.write_text(SPEC, encoding="utf-8")

    def prove(self, *argv: str) -> Any:
        import test_pf1_look as pf1

        return pf1.prove_with(NO_MODAL, list(argv), home=self.home, cwd=self.work)


@pytest.fixture
def scene(tmp_path: Path) -> Scene:
    return Scene(tmp_path)


def nexts(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip().startswith("next:")]


def test_where_modal_says_the_extra_is_missing_and_how_to_install_it(scene: Scene) -> None:
    done = scene.prove("where", "modal", "--yes")
    assert done.code == 0, done.err
    first = done.out.splitlines()[0]
    assert first == f"where  Modal; not ready: {NEEDS}", done.out
    assert "signed in" not in done.out, done.out
    assert nexts(done.out) == [f"next: {INSTALL}"], done.out


def test_bare_where_on_a_modal_spec_says_the_same(scene: Scene) -> None:
    scene.spec.write_text(SPEC + "\n[modal]\n", encoding="utf-8")
    done = scene.prove("where")
    assert done.code == 0, done.err
    assert done.out.splitlines()[0] == f"where  Modal; not ready: {NEEDS}", done.out
    assert nexts(done.out) == [f"next: {INSTALL}"], done.out


def test_the_document_is_not_ready_and_its_next_installs_the_extra(scene: Scene) -> None:
    scene.spec.write_text(SPEC + "\n[modal]\n", encoding="utf-8")
    done = scene.prove("where", "--json")
    assert done.code == 0, done.err
    doc = json.loads(done.out)
    assert doc["ready"] is False, doc
    assert doc["sentence"] == f"Modal; not ready: {NEEDS}", doc
    assert doc["next"] == [INSTALL], doc
    assert doc["checks"] == [{"label": "not ready", "value": NEEDS, "ok": False, "next": INSTALL}]


def test_what_where_says_is_what_the_sweep_then_says(scene: Scene) -> None:
    scene.spec.write_text(SPEC + "\n[modal]\n", encoding="utf-8")
    where = scene.prove("where")
    sweep = scene.prove("sweep", "--dry-run")
    assert sweep.code == 1 and NEEDS in sweep.err and INSTALL in sweep.err, sweep.err
    assert NEEDS in where.out and INSTALL in where.out


def test_the_check_refuses_a_missing_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "modal", None)
    monkeypatch.setitem(sys.modules, "modal.config", None)
    with pytest.raises(Exception) as refused:
        _where_checks.check_modal()
    assert str(refused.value) == NEEDS and list(refused.value.nexts) == [INSTALL]
    ready = _where.ready("modal")
    assert [(c.label, c.ok, c.next) for c in ready.checks] == [("not ready", False, INSTALL)]


class _Config:
    def __init__(self, token: str | None) -> None:
        self.token = token

    def get(self, key: str) -> str | None:
        return self.token if key == "token_id" else None


def _install(monkeypatch: pytest.MonkeyPatch, token: str | None) -> None:
    import types

    package = types.ModuleType("modal")
    config = types.ModuleType("modal.config")
    config.config = _Config(token)  # type: ignore[attr-defined]
    package.config = config  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "modal", package)
    monkeypatch.setitem(sys.modules, "modal.config", config)


def test_a_client_with_no_token_is_still_worded_as_not_signed_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, None)
    checks = list(_where.ready("modal").checks)
    assert [(c.label, c.ok, c.next) for c in checks] == [("signed in", False, "modal setup")]
    assert _where.sentence("modal", {}, checks) == "Modal; this machine is not signed in"


def test_a_client_with_a_token_is_still_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, "ak-test-token-id")
    checks = list(_where.ready("modal").checks)
    assert [(c.label, c.value, c.ok) for c in checks] == [("signed in", "Modal", True)]
    assert _where.sentence("modal", {}, checks) == "Modal; signed in, ready"
