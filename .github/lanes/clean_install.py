"""The clean-install check: the wheel built from this tree, installed into a fresh environment
outside the checkout, runs its command and the keyless demo.

    python .github/lanes/clean_install.py --wheel dist/poisson_prove-*.whl --work WORK

WORK is a folder outside the checkout (CI uses the runner's temporary folder). The script makes a
fresh virtual environment there, installs the wheel into it with pip (its requirements come from
PyPI), and checks, from empty folders that each have a HOME of their own and no variable that names
a key, a token, a secret or a password:

  * every file under src/poisson_prove that is not byte code is in the wheel, by the same path;
  * ``pip check`` finds the installed requirements consistent;
  * every file the wheel carries under the package is installed, and the package is imported from
    the fresh environment, not from the checkout;
  * ``poisson-prove --version`` exits 0 and prints one line, to stdout alone, that starts with the
    version this tree declares; ``python -m poisson_prove --version`` prints the same line;
  * ``poisson-prove --help`` exits 0 and names the command;
  * ``poisson-prove bogus``, a word that is no verb, exits 2 with an ``error:`` line on stderr and
    nothing on stdout;
  * ``poisson-prove init --demo --with-setup`` writes the demo's five files and nothing else;
  * ``poisson-prove sweep --dry-run`` in that folder exits 0, prints the demo's plan, and writes
    nothing.

Prints one ``ok  `` or ``FAIL`` line per check, writes WORK/results.json, and exits 0 only when
every check held.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src" / "poisson_prove"
#: The files ``init --demo --with-setup`` writes, and nothing else.
DEMO_FILES = {"support_bot.py", "prompts.py", "demo.md", "prove_rollout.py", "prove.toml"}
#: The plan line the demo's dry run opens with: three tickets at two temperatures, 194 each.
DEMO_PLAN = "plan  1,164 rollouts of support-bot: 6 cells x 194 replicates on local, $0"
#: A variable whose name says it holds a credential.
SECRET_NAME = re.compile(r"key|token|secret|passw", re.IGNORECASE)


def declared_version(init: str) -> str:
    """The version ``poisson_prove/__init__.py`` declares, from its text."""
    found = re.search(r'^__version__ = "([^"]+)"', init, re.MULTILINE)
    assert found, "src/poisson_prove/__init__.py declares no __version__"
    return found.group(1)


def package_files(root: Path) -> set[str]:
    """Every file under the package folder that is not byte code, as ``poisson_prove/...``."""
    return {
        str(p.relative_to(root.parent))
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    }


def clean_env(home: Path, path_first: Path | None = None) -> dict[str, str]:
    """The environment a command runs in: the runner's own, less every variable that names a
    credential and every one that steers Python, with HOME at ``home``."""
    env = {k: v for k, v in os.environ.items()
           if not SECRET_NAME.search(k) and not k.startswith(("PYTHON", "VIRTUAL_ENV", "UV_"))}
    env["HOME"] = str(home)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if path_first is not None:
        env["PATH"] = f"{path_first}{os.pathsep}{env.get('PATH', '')}"
    return env


def listing(folder: Path) -> set[str]:
    """Every path under ``folder``, relative to it."""
    return {str(p.relative_to(folder)) for p in folder.rglob("*")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--wheel", required=True, help="the wheel built from this tree")
    ap.add_argument("--work", required=True, help="a folder outside the checkout to work in")
    args = ap.parse_args()
    wheel = Path(args.wheel).resolve()
    work = Path(args.work).resolve()
    if work == REPO or REPO in work.parents:
        print(f"FAIL the work folder must be outside the checkout: {work}")
        return 1
    work.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, object]] = []

    def check(ok: bool, what: str, detail: str = "") -> None:
        print(f"  {'ok  ' if ok else 'FAIL'} {what}" + ("" if ok or not detail else f"\n{detail}"),
              flush=True)
        results.append({"check": what, "ok": bool(ok)})

    def finish() -> int:
        (work / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        failed = [r["check"] for r in results if not r["ok"]]
        print(f"{len(results) - len(failed)} of {len(results)} checks held"
              + ("" if not failed else "; failed: " + "; ".join(map(str, failed))))
        return 1 if failed else 0

    def folder(name: str) -> tuple[Path, dict[str, str]]:
        """An empty folder of its own, and the environment of a command run in it."""
        where = work / name
        (where / "home").mkdir(parents=True)
        (where / "here").mkdir()
        return where / "here", clean_env(where / "home", work / "venv" / "bin")

    def run(
        command: list[str], where: Path, env: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(command, cwd=where, env=env, capture_output=True, text=True)

    declared = declared_version((SRC / "__init__.py").read_text(encoding="utf-8"))
    print(f"wheel      {wheel.name}")
    print(f"declared   {declared}")

    # 1. the wheel carries every file under the package
    with zipfile.ZipFile(wheel) as z:
        shipped = set(z.namelist())
    expected = package_files(SRC)
    missing = sorted(expected - shipped)
    check(not missing,
          f"the wheel carries every file under src/poisson_prove ({len(expected)} files)",
          "missing: " + ", ".join(missing))

    # 2. a fresh environment, the wheel installed into it
    venv = work / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    py = venv / "bin" / "python"
    where, env = folder("install")
    done = run([str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                str(wheel)], where, env)
    check(done.returncode == 0, "pip installs the wheel into a fresh environment",
          done.stdout + done.stderr)
    if done.returncode != 0:
        return finish()
    done = run([str(py), "-m", "pip", "check"], where, env)
    check(done.returncode == 0, "pip check finds the installed requirements consistent",
          done.stdout + done.stderr)

    # 3. the installed files are the wheel's, and the package is the environment's own
    done = run([str(py), "-c",
                "import json, pathlib, poisson_prove; "
                "p = pathlib.Path(poisson_prove.__file__).parent; "
                "print(json.dumps(sorted(str(f.relative_to(p.parent)) for f in p.rglob('*') "
                "if f.is_file() and '__pycache__' not in f.parts)))"], where, env)
    installed = set(json.loads(done.stdout)) if done.returncode == 0 else set()
    check(expected <= installed, "every file under the package is installed", done.stderr)
    done = run([str(py), "-c",
                "import sys, poisson_prove; print(poisson_prove.__file__); "
                "sys.exit(0 if poisson_prove.__file__.startswith(sys.prefix) else 1)"], where, env)
    check(done.returncode == 0,
          f"poisson_prove is imported from the fresh environment ({done.stdout.strip()})",
          done.stdout + done.stderr)

    # 4. the command, from an empty folder with its own HOME
    command = str(venv / "bin" / "poisson-prove")
    where, env = folder("command")
    version = run([command, "--version"], where, env)
    line = version.stdout.strip()
    print(f"           {line}")
    check(version.returncode == 0 and version.stdout.count("\n") == 1 and version.stderr == ""
          and line.startswith(f"poisson-prove {declared} ("),
          "poisson-prove --version exits 0 with one line that starts with the declared version",
          f"exit {version.returncode}\n{version.stdout}{version.stderr}")
    module = run([str(py), "-m", "poisson_prove", "--version"], where, env)
    check(module.returncode == 0 and module.stdout == version.stdout,
          "python -m poisson_prove --version prints the same line", module.stdout + module.stderr)
    done = run([command, "--help"], where, env)
    check(done.returncode == 0 and "poisson-prove" in done.stdout,
          "poisson-prove --help exits 0 and names the command",
          f"exit {done.returncode}\n{done.stderr}")
    done = run([command, "bogus"], where, env)
    check(done.returncode == 2 and done.stdout == "" and done.stderr.startswith("error:"),
          "poisson-prove bogus exits 2 with an error: line on stderr and nothing on stdout",
          f"exit {done.returncode}\n{done.stdout}{done.stderr}")
    check(listing(where) == set(), "the commands above write nothing into the folder they run in",
          ", ".join(sorted(listing(where))))

    # 5. the keyless demo: written, then planned with a dry run, which writes nothing
    where, env = folder("demo")
    done = run([command, "init", "--demo", "--with-setup"], where, env)
    check(done.returncode == 0 and listing(where) == DEMO_FILES,
          "poisson-prove init --demo --with-setup writes the demo's five files and nothing else",
          f"exit {done.returncode}\n{done.stdout}{done.stderr}\nfolder: {sorted(listing(where))}")
    before = listing(where)
    done = run([command, "sweep", "--dry-run"], where, env)
    check(done.returncode == 0 and done.stdout.startswith(DEMO_PLAN + "\n"),
          "poisson-prove sweep --dry-run on the demo exits 0 and prints the demo's plan",
          f"exit {done.returncode}\n{done.stdout}{done.stderr}")
    check(listing(where) == before, "the dry run writes nothing",
          ", ".join(sorted(listing(where) ^ before)))
    return finish()


if __name__ == "__main__":
    sys.exit(main())
