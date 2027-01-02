"""What a cloud sweep says when the cluster software on this machine is in a bad state.

- The file the software keeps about an account's coordinator (``head.json``) cannot be read: the
  refusal names it and the command that moves it aside. Prove leaves it where it is.
- Stopping the coordinator raises: Prove keeps the coordinator's log all the same.
- The software does not import: the refusal says so in the error's own words, on one line and with
  no value of a variable. "Not installed" is said only when it is not installed.

No cloud and no network: the fakes of ``rb_cloud_support``, and the pinned software itself, in a
process of its own, where it is installed.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rb_cloud_support import (
    ACCOUNT,
    PIN,
    REGION,
    SRC,
    CloudWorld,
    Done,
    Pool,
    cloud_module,
    cloud_table,
    world,
)

HEAD = str(SRC / "_cloud_head.py")
INSTALL = 'next: pip install "poisson-prove[cloud]"'
UNSET = "next: unset BURLA_ENVIRONMENT and BURLA_BACKEND_URL where this shell sets them"
DAMAGED = (
    "the file the cluster software keeps about its coordinator is damaged, so no cluster can start: "
)
NOT_IMPORTED = "the cloud extra is installed, but its cluster software does not import: "
WHERE = f"where  your AWS account, {REGION}, 1 × m7i.2xlarge; not ready: "


@pytest.fixture(scope="module")
def pool() -> Iterator[Pool]:
    shared = Pool(1)
    yield shared
    shared.stop()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[CloudWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        made.write_spec(table=cloud_table())
        yield made


def head_file(w: CloudWorld, account: str = ACCOUNT) -> Path:
    folder = w.state / "clusters" / f"aws-{account}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "head.json"


def started_nothing(w: CloudWorld) -> None:
    assert w.heads() == [] and w.routes() == [], w.routes()
    assert w.ledger() == [] and w.runs() == []
    assert {s["argv"][1] for s in w.software_starts()} <= {"probe"}, w.software_starts()


# ---------- the software's own file is damaged ----------


@pytest.mark.parametrize(
    "held",
    [b'{"url": "http://127', b"", "caf\xe9".encode("latin-1"), b"[]", b"null", b'{"head_pid": "12"}'],
    ids=["cut-short", "empty", "not-utf-8", "a-list", "null", "pid-not-a-number"],
)
def test_a_damaged_file_is_named_with_what_to_do_and_is_left_where_it_is(
    w: CloudWorld, held: bytes
) -> None:
    path = head_file(w)
    path.write_bytes(held)
    for done in (w.sweep("--dry-run", yes=False), w.sweep()):
        assert done.code == 1, done
        assert done.errors == [f"error: {DAMAGED}{path}"], done
        assert done.nexts == [f"next: mv {shlex.quote(str(path))} {shlex.quote(f'{path}.damaged')}"]
    where = w.run("where")
    assert where.code == 0 and where.out.splitlines()[0] == f"{WHERE}{DAMAGED}{path}", where
    assert where.nexts == done.nexts, where
    assert path.read_bytes() == held
    started_nothing(w)
    # The command it gives is enough.
    subprocess.run(shlex.split(done.nexts[0].removeprefix("next: ")), check=True)
    again = w.sweep()
    assert again.code == 0, again


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
def test_a_file_that_may_not_be_read_is_named_too(w: CloudWorld) -> None:
    path = head_file(w)
    path.write_text("{}", encoding="utf-8")
    path.chmod(0)
    try:
        done = w.sweep()
    finally:
        path.chmod(0o600)
    assert done.code == 1 and done.errors == [f"error: {DAMAGED}{path}"], done


def test_the_damaged_file_of_another_account_stops_nothing(w: CloudWorld) -> None:
    head_file(w, "999999999999").write_text("{", encoding="utf-8")
    done = w.sweep()
    assert done.code == 0, done


def _record(w: CloudWorld, **fields: Any) -> None:
    folder = w.xdg / "poisson-prove" / "cloud"
    folder.mkdir(parents=True, exist_ok=True)
    now = time.time()
    body = {"state": "ready", "pid": None, "run_id": "r1", "ledger": str(w.root / "ledger.jsonl"),
            "started_at": now, "last_alive": now, "booted_at": now, "nodes": 1, "region": "us-west-2",
            "coordinator": None, "cluster_id": None, **fields}
    (folder / f"aws-{ACCOUNT}.json").write_text(json.dumps(body), encoding="utf-8")


def test_nodes_an_earlier_sweep_left_are_not_hidden_by_the_damaged_file(w: CloudWorld) -> None:
    path = head_file(w)
    path.write_text("{", encoding="utf-8")
    _record(w)
    done = w.sweep()
    assert done.code == 1, done
    assert done.errors == [
        f"error: {DAMAGED}{path}; an earlier sweep's nodes may still be running in us-west-2, and "
        "the next cloud sweep sees to them once the file is moved"
    ], done
    _record(w, state="stopped", stopped_at=time.time())
    assert w.sweep().errors == [f"error: {DAMAGED}{path}"]


def test_while_another_sweep_runs_its_damaged_file_is_not_offered_for_moving(w: CloudWorld) -> None:
    """That sweep stops its coordinator by the file, so the one thing said is that it is running."""
    head_file(w).write_text("{", encoding="utf-8")
    other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(600)"])
    try:
        time.sleep(1.1)  # a process's start is told to the second
        _record(w, pid=other.pid)
        done = w.sweep()
    finally:
        other.kill()
        other.wait()
    assert done.code == 1, done
    (error,) = done.errors
    assert "another sweep is running" in error and str(other.pid) in error, done
    assert " mv " not in done.out + done.err, done


@pytest.mark.parametrize("verb", ["find", "start"])
def test_the_launcher_answers_when_the_file_is_damaged_after_the_check(w: CloudWorld, verb: str) -> None:
    path = head_file(w)
    path.write_text("{", encoding="utf-8")
    software = cloud_module()._Software("aws", ACCOUNT, REGION, w.root / "software.log")  # noqa: SLF001
    with pytest.raises(cloud_module()._SoftwareError) as raised:  # noqa: SLF001
        software.head(verb, "aws", ACCOUNT)
    assert raised.value.code == "HEAD_UNREACHABLE"
    assert raised.value.message.startswith(f"{path} cannot be read: JSONDecodeError: ")
    assert w.heads() == []
    log = (w.root / "software.log").read_text(encoding="utf-8")
    assert str(path) in log and "Traceback" not in log, log


# ---------- stopping the coordinator raises ----------


def test_a_stop_that_raises_keeps_the_coordinators_log_and_says_why_in_proves(w: CloudWorld) -> None:
    w.script_cluster(head_stop_fails=True)
    done = w.sweep()
    assert done.code == 0, done
    (pid,) = w.alive_heads()
    assert f"did not stop (process {pid})" in done.notes[-1], done
    logs = w.xdg / "poisson-prove" / "cloud"
    source = w.state / "clusters" / f"aws-{ACCOUNT}" / "head.log"
    assert (logs / f"aws-{ACCOUNT}.head.log").read_bytes() == source.read_bytes()
    said = (logs / f"aws-{ACCOUNT}.log").read_text(encoding="utf-8")
    assert "PermissionError: psutil.AccessDenied" in said and "Traceback" not in said, said


# ---------- the software does not import ----------


def broken(w: CloudWorld, monkeypatch: pytest.MonkeyPatch, source: str) -> None:
    """The launcher, run where importing the cluster software runs ``source``."""
    package = w.root / "broken" / "burla"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text(source, encoding="utf-8")
    code = (
        "import runpy, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "sys.argv = sys.argv[2:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    argv = [sys.executable, "-I", "-c", code, str(package.parent), HEAD]
    monkeypatch.setattr(cloud_module(), "_head_argv", lambda: list(argv))


def refused(w: CloudWorld) -> tuple[str, list[str]]:
    """What a dry run, a sweep and ``where`` say, the same in each: the reason and the next."""
    dry, sweep, where = w.sweep("--dry-run", yes=False), w.sweep(), w.run("where")
    assert (dry.code, sweep.code, where.code) == (1, 1, 0), (dry, sweep, where)
    (error,) = sweep.errors
    assert dry.errors == [error] and dry.nexts == sweep.nexts == where.nexts, (dry, sweep, where)
    said = error.removeprefix("error: ")
    assert where.out.splitlines()[0] == WHERE + said, where
    assert "not installed" not in _all(dry, sweep, where)
    started_nothing(w)
    return said, sweep.nexts


def _all(*done: Done) -> str:
    return "".join(d.out + d.err for d in done)


def test_an_import_that_raises_is_told_in_its_own_words(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken(w, monkeypatch, "raise RuntimeError('only from a source checkout.')\n")
    assert refused(w) == (f"{NOT_IMPORTED}RuntimeError: only from a source checkout.", [UNSET])


def test_the_value_of_a_variable_in_its_words_is_given_by_the_variables_name(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = "https://someone:planted-pass@x.example"
    monkeypatch.setenv("BURLA_BACKEND_URL", value)
    monkeypatch.setenv("SOME_OTHER_KEY", "planted-other-key-value")
    broken(
        w,
        monkeypatch,
        "import os\n"
        "raise ValueError('no ' + os.environ['BURLA_BACKEND_URL'] + '\\n  and \\x1b[31m'\n"
        "                 + os.environ['SOME_OTHER_KEY'])\n",
    )
    said, nexts = refused(w)
    assert said == f"{NOT_IMPORTED}ValueError: no <BURLA_BACKEND_URL>; and \\u001b[31m<SOME_OTHER_KEY>"
    assert nexts == [UNSET]


def test_a_package_the_software_needs_and_lacks_is_named_and_installing_is_the_next(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken(w, monkeypatch, "import deco65_not_there\n")
    said, nexts = refused(w)
    assert said == f"{NOT_IMPORTED}ModuleNotFoundError: No module named 'deco65_not_there'"
    assert nexts == [INSTALL]


def test_a_name_the_software_cannot_import_is_not_called_a_missing_extra(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken(w, monkeypatch, "raise ImportError('wrong architecture')\n")
    assert refused(w) == (f"{NOT_IMPORTED}ImportError: wrong architecture", [])


def test_an_import_that_ends_the_process_is_told_as_one_that_raises(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken(w, monkeypatch, "raise SystemExit('not on this machine')\n")
    assert refused(w) == (f"{NOT_IMPORTED}SystemExit: not on this machine", [])


def test_a_check_that_does_not_answer_is_not_a_missing_extra(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOME_OTHER_KEY", "planted-other-key-value")
    broken(
        w,
        monkeypatch,
        "import os, sys\n"
        "print('first', file=sys.stderr)\n"
        "print('last ' + os.environ['SOME_OTHER_KEY'], file=sys.stderr, flush=True)\n"
        "os._exit(7)\n",
    )
    said, nexts = refused(w)
    assert said == "the cloud extra could not be checked: it ended with code 7: last <SOME_OTHER_KEY>"
    assert nexts == []


def test_a_check_that_hangs_or_cannot_start_is_not_a_missing_extra(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    from poisson_prove import _where_checks

    monkeypatch.setattr(_where_checks, "_PROBE_S", 1.0)
    broken(w, monkeypatch, "import time\ntime.sleep(600)\n")
    assert refused(w) == ("the cloud extra could not be checked: no answer in 1 s", [])
    monkeypatch.setattr(cloud_module(), "_head_argv", lambda: [str(w.root / "no-such-python")])
    said, nexts = refused(w)
    assert said.startswith("the cloud extra could not be checked: FileNotFoundError: "), said
    assert nexts == []


@pytest.mark.parametrize(
    ("name", "value"),
    [("BURLA_ENVIRONMENT", "test"), ("BURLA_ENVIRONMENT", "staging"),
     ("BURLA_BACKEND_URL", "https://planted.example")],
)
def test_the_pinned_softwares_own_refusals_read_so(
    w: CloudWorld, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """The software itself, at the pin, in a process of its own. Importing it connects to nothing."""
    if not _installed_at_the_pin():
        pytest.skip("the cloud extra is not installed")
    monkeypatch.setattr(cloud_module(), "_head_argv", lambda: [sys.executable, "-I", HEAD])
    monkeypatch.setenv(name, value)
    said, nexts = refused(w)
    assert said.startswith((f"{NOT_IMPORTED}RuntimeError: ", f"{NOT_IMPORTED}ValueError: ")), said
    assert "planted.example" not in said
    assert nexts == [UNSET]


def _installed_at_the_pin() -> bool:
    """Asked in a process of its own: the test world makes a ``burla`` findable in this one."""
    code = "import importlib.metadata as m; print(m.version('burla'))"
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    return done.stdout.strip() == PIN
