"""The release workflow's rehearsal and its clean install: ``release.yml`` as parsed, and the two
scripts it runs (``.github/lanes/clean_install.py`` and ``.github/lanes/index_check.py``) on
made-up inputs.

**What is pinned.** A tag's push builds, installs the built wheel in a clean environment, uploads to
TestPyPI, checks what TestPyPI serves, and only then publishes; a run started by hand runs the same
jobs and never publishes. The tag check runs on a tag alone, and the clean install runs from the
files ``build`` made, outside the checkout. Whether the jobs really pass on a hosted runner is the
workflow's own run, not something a test here can see.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
LANES = ROOT / ".github" / "lanes"
ORDER = ["build", "tasks-check", "clean-install", "testpypi", "testpypi-check", "publish"]


def release() -> dict[str, Any]:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))


def jobs() -> dict[str, Any]:
    return release()["jobs"]


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"_release_{name}", LANES / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def runs(job: str) -> str:
    return "\n".join(s.get("run", "") for s in jobs()[job]["steps"])


# ---------- the workflow ----------


def test_the_release_has_these_jobs_and_no_other() -> None:
    assert list(jobs()) == ORDER


def test_a_run_started_by_hand_runs_every_job_but_publish() -> None:
    assert "workflow_dispatch" in release()[True], "YAML reads the key `on` as True"
    for name, spec in jobs().items():
        assert spec.get("if") == ("github.event_name == 'push'" if name == "publish" else None), name


def test_the_rehearsal_waits_for_the_checks_and_publish_waits_for_the_rehearsal() -> None:
    needs = {name: spec.get("needs") for name, spec in jobs().items()}
    assert needs == {
        "build": None,
        "tasks-check": None,
        "clean-install": "build",
        "testpypi": ["build", "tasks-check", "clean-install"],
        "testpypi-check": "testpypi",
        "publish": ["build", "tasks-check", "clean-install", "testpypi", "testpypi-check"],
    }


def test_the_tag_is_checked_on_a_tag_and_only_there() -> None:
    steps = [s for s in jobs()["build"]["steps"] if "release_check.py" in s.get("run", "")]
    assert len(steps) == 1 and steps[0]["if"] == "github.ref_type == 'tag'"
    history = [s for s in jobs()["build"]["steps"] if "history.py" in s.get("run", "")]
    assert len(history) == 1 and "if" not in history[0], "the history check runs on a branch too"


def test_the_clean_install_runs_the_script_on_the_built_wheel_outside_the_checkout() -> None:
    body = runs("clean-install")
    assert 'clean_install.py --wheel "$(ls dist/poisson_prove-*.whl)"' in body
    assert '--work "$RUNNER_TEMP/' in body, "a folder outside the checkout"
    uses = [s["uses"].split("@")[0] for s in jobs()["clean-install"]["steps"] if "uses" in s]
    assert uses == ["actions/checkout", "actions/setup-python", "actions/download-artifact"]
    assert "python -m build" not in body, "it installs the files build made; it builds none"


def test_the_rehearsal_checks_the_index_serves_the_built_files_and_installs_the_wheel_it_serves() -> None:
    step = [s for s in jobs()["testpypi-check"]["steps"] if "index_check.py" in s.get("run", "")][0]
    body = step["run"]
    assert step["shell"] == "bash", "bash with pipefail: a failed check is not hidden by the tee after it"
    assert body.index("index_check.py testpypi dist") < body.index("pip download") < body.index("clean_install.py")
    assert "--no-deps --only-binary :all:" in body and "--index-url https://test.pypi.org/simple/" in body
    assert "pypi.org/simple" not in body.replace("https://test.pypi.org/simple/", ""), "dependencies come from PyPI"


# ---------- clean_install.py ----------


def test_the_declared_version_is_the_one_in_the_package_text() -> None:
    clean = script("clean_install")
    assert clean.declared_version('"""Doc."""\n__version__ = "0.6.0"\n__all__ = []\n') == "0.6.0"
    with pytest.raises(AssertionError):
        clean.declared_version("version = '0.6.0'\n")


def test_the_package_files_leave_out_byte_code(tmp_path: Path) -> None:
    clean = script("clean_install")
    pkg = tmp_path / "poisson_prove"
    (pkg / "__pycache__").mkdir(parents=True)
    (pkg / "sub").mkdir()
    for name in ("__init__.py", "sub/data.json", "__pycache__/x.cpython-311.pyc", "stray.pyc"):
        (pkg / name).write_text("x")
    assert clean.package_files(pkg) == {"poisson_prove/__init__.py", "poisson_prove/sub/data.json"}


def test_a_command_runs_with_no_credential_and_a_home_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    clean = script("clean_install")
    for name, value in {"OPENAI_API_KEY": "a", "GITHUB_TOKEN": "b", "AWS_SECRET_ACCESS_KEY": "c", "DB_PASSWORD": "d",
                        "PYTHONPATH": "/checkout", "VIRTUAL_ENV": "/venv", "UV_PYTHON": "3.12", "KEEP": "yes"}.items():
        monkeypatch.setenv(name, value)
    env = clean.clean_env(tmp_path / "home", tmp_path / "venv" / "bin")
    assert env["KEEP"] == "yes" and env["HOME"] == str(tmp_path / "home") and env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["PATH"].startswith(str(tmp_path / "venv" / "bin") + os.pathsep)
    assert not [k for k in env if k in {"OPENAI_API_KEY", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "DB_PASSWORD", "PYTHONPATH", "VIRTUAL_ENV", "UV_PYTHON"}]


def test_the_clean_install_refuses_a_work_folder_inside_the_checkout(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    clean = script("clean_install")
    monkeypatch.setattr(sys, "argv", ["clean_install.py", "--wheel", "w.whl", "--work", str(ROOT / "scratch-work")])
    assert clean.main() == 1
    assert "outside the checkout" in capsys.readouterr().out
    assert not (ROOT / "scratch-work").exists()


# ---------- index_check.py ----------


def test_the_index_must_serve_exactly_the_built_files(tmp_path: Path) -> None:
    check = script("index_check")
    (tmp_path / "a.whl").write_bytes(b"wheel")
    (tmp_path / "a.tar.gz").write_bytes(b"sdist")
    want = check.built(tmp_path)
    assert set(want) == {"a.whl", "a.tar.gz"} and all(len(d) == 64 for d in want.values())
    assert check.problems(want, dict(want), "u") == []
    assert check.problems(want, {"a.whl": want["a.whl"]}, "u") != [], "a file missing"
    assert check.problems(want, {**want, "b.whl": "0" * 64}, "u") != [], "a file more"
    assert check.problems(want, {**want, "a.whl": "0" * 64}, "u") != [], "a file with other bytes"


def test_the_index_check_takes_an_index_a_folder_and_a_version(capsys: pytest.CaptureFixture[str]) -> None:
    check = script("index_check")
    assert check.main(["pypi", "dist"]) == 2 and check.main(["elsewhere", "dist", "0.6.0"]) == 2
    assert "python .github/lanes/index_check.py INDEX DIR VERSION" in capsys.readouterr().err
    assert set(check.INDEXES) == {"pypi", "testpypi"}
