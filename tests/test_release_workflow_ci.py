"""The release workflow's rehearsal, its clean install and its publish: ``release.yml`` as parsed,
the two scripts it runs (``.github/lanes/clean_install.py`` and ``.github/lanes/index_check.py``) on
made-up inputs, and ``pypi-ready``'s own shell steps on a made-up tag and a made-up ``gh``.

**What is pinned.** A tag's push builds, installs the built wheel in a clean environment, uploads to
TestPyPI, checks what TestPyPI serves, and stops: no job of that run publishes to PyPI. A run started
by hand on the tag, with the version typed in, publishes the files that push built, after
``pypi-ready`` found the push's run passed and TestPyPI serving those files. A run started by hand on
a branch builds and checks, and uploads nothing. The tag check runs on a tag alone, and the clean
install runs from the files ``build`` made, outside the checkout. Whether the jobs really pass on a
hosted runner is the workflow's own run, not something a test here can see.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
LANES = ROOT / ".github" / "lanes"
ORDER = ["build", "tasks-check", "clean-install", "testpypi", "testpypi-check", "pypi-ready", "publish"]
ON_A_PUSH = "github.event_name == 'push'"
BY_HAND = "github.event_name == 'workflow_dispatch'"
#: A tag's push, or a run started by hand on a branch; not one started by hand on a tag.
BEFORE_A_TAG_OR_ON_ITS_PUSH = "github.event_name == 'push' || github.ref_type == 'branch'"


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


def test_a_push_never_publishes_to_pypi_and_a_run_started_by_hand_never_uploads_to_testpypi() -> None:
    assert "workflow_dispatch" in release()[True], "YAML reads the key `on` as True"
    assert {name: spec.get("if") for name, spec in jobs().items()} == {
        "build": BEFORE_A_TAG_OR_ON_ITS_PUSH,
        "tasks-check": BEFORE_A_TAG_OR_ON_ITS_PUSH,
        "clean-install": None,  # skipped with build, which it needs
        "testpypi": ON_A_PUSH,
        "testpypi-check": None,  # skipped with testpypi, which it needs
        "pypi-ready": BY_HAND,
        "publish": BY_HAND,
    }


def test_the_version_is_typed_to_start_the_run_by_hand() -> None:
    inputs = release()[True]["workflow_dispatch"]["inputs"]
    assert list(inputs) == ["version"]
    assert inputs["version"]["required"] is True and inputs["version"]["type"] == "string"
    assert "default" not in inputs["version"], "typed, never filled in"


def test_the_rehearsal_waits_for_the_checks_and_publish_waits_for_pypi_ready() -> None:
    needs = {name: spec.get("needs") for name, spec in jobs().items()}
    assert needs == {
        "build": None,
        "tasks-check": None,
        "clean-install": "build",
        "testpypi": ["build", "tasks-check", "clean-install"],
        "testpypi-check": "testpypi",
        "pypi-ready": None,
        "publish": "pypi-ready",
    }


def test_only_publish_sends_files_to_pypi_and_it_sends_the_ones_pypi_ready_checked() -> None:
    uploads = {name: s.get("with", {}).get("repository-url") for name, spec in jobs().items() for s in spec["steps"]
               if s.get("uses", "").startswith("pypa/gh-action-pypi-publish@")}
    assert uploads == {"testpypi": "https://test.pypi.org/legacy/", "publish": None}, "no address means PyPI"
    ready = jobs()["pypi-ready"]["steps"]
    uses = [s.get("uses", "").split("@")[0] or s["name"] for s in ready]
    assert uses == ["The run is on the tag of the version typed", "actions/checkout", "actions/setup-python",
                    "The newest run of this tag's push passed", "actions/download-artifact",
                    "TestPyPI serves the files that run built", "actions/upload-artifact"]
    taken, checked, kept = ready[-3:]
    assert taken["with"] == {"name": "dist", "path": "dist/", "run-id": "${{ steps.tag-run.outputs.id }}",
                             "github-token": "${{ github.token }}"}, "the files the tag's run built"
    assert 'index_check.py testpypi dist "$VERSION"' in checked["run"]
    assert checked["shell"] == "bash", "bash with pipefail: a failed check is not hidden by the tee after it"
    assert kept["with"]["name"] == "dist" and kept["with"]["path"] == "dist/"
    (given, _) = jobs()["publish"]["steps"]
    assert given["with"] == {"name": "dist", "path": "dist/"}, "this run's own artifact, the files just checked"
    assert not any("if" in s or "continue-on-error" in s for s in ready), "no check of pypi-ready can be passed over"


# ---------- pypi-ready's own steps, run ----------


def shell_step(name: str, env: dict[str, str], folder: Path, gh: str | None = None) -> tuple[int, str, str]:
    """Run ``pypi-ready``'s step ``name`` as GitHub does. Returns (exit code, printed, outputs).

    ``gh``, when given, is what a made-up ``gh`` prints; it also keeps the arguments it was given."""
    (step,) = [s for s in jobs()["pypi-ready"]["steps"] if s.get("name") == name]
    tools = folder / "bin"
    tools.mkdir()
    if gh is not None:
        (tools / "gh").write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{folder}/asked'\nprintf '%s\\n' '{gh}'\n")
        (tools / "gh").chmod(0o755)
    for kept in ("outputs", "summary"):
        (folder / kept).write_text("")
    done = subprocess.run(["bash", "-e", "-c", step["run"]], capture_output=True, text=True, timeout=60, cwd=folder, env={
        "PATH": f"{tools}:/usr/bin:/bin", "GITHUB_OUTPUT": str(folder / "outputs"), "GITHUB_STEP_SUMMARY": str(folder / "summary"),
        "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "poisson-labs/prove", **env})
    return done.returncode, done.stdout + done.stderr, (folder / "outputs").read_text()


@pytest.mark.parametrize(("kind", "ref", "typed", "passes"), [
    ("tag", "v0.7.3", "0.7.3", True),
    ("tag", "v0.7.3", "0.7.2", False),
    ("tag", "v0.7.3", "v0.7.3", False),
    ("branch", "main", "0.7.3", False),
    ("branch", "v0.7.3", "0.7.3", False),
    ("tag", "v0.7.3", "", False),
], ids=["the-tag", "another-version", "typed-with-its-v", "a-branch", "a-branch-named-as-the-tag", "nothing-typed"])
def test_pypi_ready_takes_only_a_run_on_the_tag_of_the_version_typed(kind: str, ref: str, typed: str, passes: bool, tmp_path: Path) -> None:
    code, said, _ = shell_step("The run is on the tag of the version typed",
                               {"GITHUB_REF_TYPE": kind, "GITHUB_REF_NAME": ref, "VERSION": typed}, tmp_path)
    assert code == (0 if passes else 1), said
    assert passes or (kind in said and ref in said), said


@pytest.mark.parametrize(("newest", "passes"), [
    ("49970648344 completed success", True),
    ("49970648344 completed failure", False),
    ("49970648344 completed cancelled", False),
    ("49970648344 in_progress null", False),
    ("", False),
], ids=["passed", "failed", "cancelled", "still-running", "no-run"])
def test_pypi_ready_needs_the_tags_own_run_to_have_passed(newest: str, passes: bool, tmp_path: Path) -> None:
    sha = "c5e0cbab9f46a41e4c5caa1921d71d3aee2d9f23"
    code, said, outputs = shell_step("The newest run of this tag's push passed",
                                     {"GITHUB_REF_NAME": "v0.7.3", "GITHUB_SHA": sha, "GH_TOKEN": "made-up"}, tmp_path, gh=newest)
    assert code == (0 if passes else 1), said
    assert outputs == ("id=49970648344\n" if passes else ""), "no files are taken from a run that did not pass"
    asked = (tmp_path / "asked").read_text().splitlines()
    given = dict(zip(asked, asked[1:], strict=False))
    assert asked[:2] == ["run", "list"] and given["--workflow"] == "release.yml"
    assert (given["--event"], given["--branch"], given["--commit"]) == ("push", "v0.7.3", sha), "a push of this tag, on this very commit"
    assert given["--jq"].startswith("sort_by(.number) | last |"), "the newest run, never an older one that passed"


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


@pytest.mark.parametrize(("late", "passes"), [(0, True), (3, True), (24, True), (25, False)],
                         ids=["listed-at-once", "listed-late", "listed-at-the-last-try", "never-listed"])
def test_the_rehearsal_waits_for_pip_to_be_given_the_version_and_fails_if_it_never_is(late: int, passes: bool, tmp_path: Path) -> None:
    """The step as bash runs it, with a made-up ``python`` whose ``pip download`` fails ``late`` times
    and a ``sleep`` that only keeps what it was asked for."""
    (step,) = [s for s in jobs()["testpypi-check"]["steps"] if "pip download" in s.get("run", "")]
    tools, wheels = tmp_path / "bin", tmp_path / "from-test"
    tools.mkdir()
    (tools / "python").write_text(f"""#!/bin/bash
echo "$*" >> '{tmp_path}/ran'
case "$*" in
  -c*) echo 9.9.9 ;;
  *"pip download"*)
    [ "$(grep -c 'pip download' '{tmp_path}/ran')" -gt {late} ] || exit 1
    mkdir -p '{wheels}'; touch '{wheels}/poisson_prove-9.9.9-py3-none-any.whl' ;;
esac
""")
    (tools / "sleep").write_text(f"#!/bin/sh\necho \"$1\" >> '{tmp_path}/slept'\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], capture_output=True, text=True,
                          timeout=60, cwd=tmp_path, env={"PATH": f"{tools}:/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path),
                                                         "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")})
    assert done.returncode == (0 if passes else 1), done.stdout + done.stderr
    ran = (tmp_path / "ran").read_text().splitlines()
    slept = (tmp_path / "slept").read_text().split() if (tmp_path / "slept").exists() else []
    assert sum("pip download" in line for line in ran) == min(late + 1, 25)
    assert slept == ["30"] * min(late, 24), "twelve minutes at most, inside the job's thirty"
    assert ("clean_install.py" in ran[-1]) is passes, "the wheel is installed once pip has it, and never without it"
    assert passes or "::error::pip did not get poisson-prove 9.9.9 from TestPyPI" in done.stdout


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
