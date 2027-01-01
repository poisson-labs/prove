"""An agent that calls a live model, on a cloud account.

A sweep names the variables its agent needs (``[cloud] pass_env``) and Prove sends their values to
the workers. Before a node starts the first rollout runs on this machine as a worker would run it,
and again as this machine would only when that gave no Episode (``[cloud] rehearsal``). The plan
says what is sent and what is not, and prices the rehearsal's calls. A record whose process number
another program has by now is of a sweep that ended.

Everything runs on the fakes of ``rb_cloud_support.py``: no cloud, no model, no key. The values are
planted strings. Each agent writes one file a call, which says where it ran (this machine's view,
the worker's view of the rehearsal, or a worker) and which variables it had, so calls are counted
by view and never inferred.

What the tests fix that a reader might wonder at:

- A refusal is held by its words in their order. The command line joins a refusal's lines with
  ``; `` and spells a quoted value its own way, as it does for every refusal, and the text of the
  error has its lines as written: ``refusal`` and ``words`` read both the same.
- The rehearsal's limit of 600 seconds is met either by a stand-in for the call that raises what a
  call past its limit raises, or by lowering ``_REHEARSAL_LIMIT_S``.
- A worker here is a process that serves every job of its pool, so a variable one sweep sets is
  there for the next. Each test has a pool of its own.
- ``ps`` is found on ``PATH``: a test that needs a start time that cannot be read puts its own there.
"""

from __future__ import annotations

import calendar
import collections
import contextlib
import gzip
import hashlib
import importlib
import io
import itertools
import json
import os
import py_compile
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import textwrap
import time
import tomllib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import poisson_prove.executor_cloud as ec
import rb_cloud_support
from poisson_prove import _look, cli
from poisson_prove.store import Store
from rb_cloud_support import (
    ACCOUNT,
    PRICE,
    SITE_PACKAGES,
    CloudWorld,
    Done,
    Pool,
    alive,
    cloud_table,
    wait_for,
    world,
)
from test_lr_m1_contract import SWEEP, page_rows

ROOT = Path(__file__).resolve().parents[1]
_N = itertools.count()
KEY = "planted-key-5e1c7a90d2"
OTHER = "planted-other-93b7f1c4"
MODES = ("run", "compare", "off")
#: What a worker's own variables are, whatever this machine holds.
WORKERS_OWN = ("PATH", "HOME", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "BURLA_IN_WORKER",
               "BURLA_PRIVATE", "DISABLE_BURLA_TELEMETRY", "UV_CACHE_DIR", "UV_LINK_MODE")

HEAD = """\
import json, os, random, subprocess, sys, time, uuid

from poisson_prove.episode import Episode

CALLS, KNOB = {calls!r}, {knob!r}
VIEW = ("rehearsal" if "poisson-prove-rehearsal-" in __file__ else
        "worker" if "poisson-prove-bundle-" in __file__ else "here")


def knob():
    with open(KNOB) as fh:
        return fh.read()


def called():
    path = os.path.join(CALLS, uuid.uuid4().hex)
    with open(path + ".part", "w") as fh:
        json.dump({{"view": VIEW, "names": sorted(os.environ), "pid": os.getpid()}}, fh)
    os.replace(path + ".part", path)


"""
OK = 'return Episode(outcome="survived", t=1.0, horizon=10.0)\n'
KEYED = 'key = os.environ["LA_KEY"]\n' + OK


@dataclass
class Agent:
    name: str
    folder: Path
    calls: Path
    knob: Path

    @property
    def target(self) -> str:
        return f"{self.name}:rollout"

    def made(self) -> list[dict[str, Any]]:
        return [json.loads(p.read_text()) for p in self.calls.iterdir() if p.suffix != ".part"]

    def views(self) -> dict[str, int]:
        return dict(collections.Counter(call["view"] for call in self.made()))

    @property
    def count(self) -> int:
        return len(self.made())

    def forget(self) -> None:
        for p in self.calls.iterdir():
            p.unlink()


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudWorld]:
    pool = Pool(1)
    try:
        with world(tmp_path, monkeypatch, pool) as made:
            monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
            monkeypatch.setenv("LA_KEY", KEY)
            monkeypatch.setenv("LA_OTHER", OTHER)
            yield made
    finally:
        pool.stop()


def package(w: CloudWorld, name: str, files: Mapping[str, str]) -> Path:
    folder = w.root / "pkgs" / name
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder


def agent(w: CloudWorld, body: str = OK, *, top: str = "", files: Mapping[str, str] | None = None) -> Agent:
    """An agent in a package of its own name: this process keeps an imported one."""
    name = f"la_agent_{next(_N)}"
    calls, knob = w.root / f"calls-{name}", w.root / f"knob-{name}"
    calls.mkdir()
    knob.write_text("", encoding="utf-8")
    source = (HEAD.format(calls=str(calls), knob=str(knob)) + top
              + "\n\ndef rollout(cfg, seed):\n    called()\n" + textwrap.indent(body, "    "))
    return Agent(name, package(w, name, {"__init__.py": source, **(files or {})}), calls, knob)


def write(w: CloudWorld, a: Agent, *, extra: str = "", spec: Mapping[str, Any] | None = None, **table: Any) -> None:
    table.setdefault("packages", [a.name])
    w.write_spec(table=cloud_table(**table), extra=extra, **(spec or {}))


def sweep(w: CloudWorld, a: Agent, *args: str, extra: str = "", spec: Mapping[str, Any] | None = None,
          **table: Any) -> Done:
    """The spec written anew, four rollouts in batches of two unless told otherwise, and swept."""
    write(w, a, extra=extra, spec=spec, **table)
    return w.sweep(*args, target=a.target)


def cost(rate: float | str, basis: str | None = None) -> str:
    return f"\n[cost]\nusd_per_rollout = {rate}\n" + ("" if basis is None else f'basis = "{basis}"\n')


def rows(w: CloudWorld) -> Any:
    (run,) = w.runs()
    return Store(w.store).read(str(run["run_id"]))


def error_block(done: Done) -> list[str]:
    """The refusal: its ``error:`` line and what follows it on stderr, up to the ``next:`` lines."""
    lines = done.err.splitlines()
    at = next((i for i, line in enumerate(lines) if line.startswith("error:")), len(lines))
    return list(itertools.takewhile(lambda line: not line.strip().startswith("next:"), lines[at:]))


def words(*lines: str) -> str:
    return _look.one_line(_look.plain_words("\n".join(lines)))


def refusal(done: Done) -> str:
    return words(*error_block(done))


def document(done: Done) -> dict[str, Any]:
    """The ``--json`` document of a command that was not refused."""
    assert error_block(done) == [], done
    loaded: dict[str, Any] = json.loads(done.out)
    return loaded


def rehearsed(done: Done) -> list[str]:
    return [line.strip() for line in done.err.splitlines() if line.strip().startswith("rehearsed")]


def plan_line(done: Done, label: str) -> str:
    (line,) = [line.strip() for line in done.out.splitlines() if line.strip().startswith(label)]
    return line


def nothing_started(w: CloudWorld, runs: int = 0) -> None:
    assert w.heads() == [] and w.instances() == [], (w.heads(), w.instances())
    assert "cluster start" not in w.timeline() and "job" not in w.timeline(), w.timeline()
    assert w.ledger() == [] and len(w.runs()) == runs, (w.ledger(), w.runs())


def went_on(done: Done) -> None:
    assert error_block(done) == [] and done.code == 0, done


def errors_log(w: CloudWorld) -> str:
    path = w.home / ".cache" / "poisson-prove" / "errors.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def past_the_limit(w: CloudWorld, view: str) -> None:
    """The rehearsal's call in ``view`` runs past its limit, without waiting for it."""
    real = ec._session.run

    def run(argv: list[str], **kwargs: Any) -> Any:
        if ec._REHEARSAL in argv and ("-I" in argv) == (view == "rehearsal"):
            raise subprocess.TimeoutExpired(argv, 600)
        return real(argv, **kwargs)

    w.mp.setattr(ec._session, "run", run)


# ---------- the variables ----------


def test_a_key_read_in_the_rollout_reaches_every_worker(w: CloudWorld) -> None:
    a = agent(w, KEYED)
    done = sweep(w, a, pass_env=["LA_KEY"])
    went_on(done)
    stored = rows(w)
    assert len(stored) == 4 and stored["outcome"].tolist() == ["survived"] * 4, stored


def test_a_key_read_at_import_reaches_the_plan_and_every_worker(w: CloudWorld) -> None:
    a = agent(w, OK, top='KEY = os.environ["LA_KEY"]\n')
    dry = sweep(w, a, "--dry-run", pass_env=["LA_KEY"])
    assert dry.code == 0 and a.count == 0, dry
    went_on(w.sweep(target=a.target))
    assert rows(w)["outcome"].tolist() == ["survived"] * 4


@pytest.mark.parametrize("how", ["a batch in its own interpreter", "an episode in its own process"])
def test_a_key_reaches_a_rollout_that_runs_in_another_process_of_the_worker(w: CloudWorld, how: str) -> None:
    a = agent(w, KEYED)
    own = how.startswith("a batch")
    done = sweep(w, a, pass_env=["LA_KEY"], extra='\n[chaos]\nfault = "none"\nrate = 1.0\nsteps = []\n' if own else "",
                 episode_timeout=None if own else 60.0)
    went_on(done)
    assert rows(w)["outcome"].tolist() == ["survived"] * 4


def test_a_worker_holds_the_named_variable_and_none_of_the_others_set_here(w: CloudWorld) -> None:
    a = agent(w)
    here = set(os.environ)
    went_on(sweep(w, a, rehearsal="run"))
    before = {call["view"]: set(call["names"]) for call in a.made()}
    a.forget()
    went_on(sweep(w, a, pass_env=["LA_KEY"]))
    assert set(a.views()) == {"rehearsal", "worker"}, a.views()
    for call in a.made():
        names = set(call["names"])
        assert "LA_KEY" in names, call
        assert (names & here) - {"LA_KEY"} <= before[call["view"]], call
        assert "LA_OTHER" not in names, call


def test_the_value_is_in_nothing_prove_prints_starts_or_writes(w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = w.root / "temporary"
    folder.mkdir()
    monkeypatch.setenv("TMPDIR", str(folder))
    monkeypatch.setattr(tempfile, "tempdir", None)
    a = agent(w, 'key = os.environ["LA_KEY"]\n'
                 'if knob() == "never ends" and VIEW != "worker":\n    time.sleep(600)\n'
                 'if knob() == "raises" or (knob() == "raises there" and VIEW != "here"):\n'
                 '    raise RuntimeError("no")\n' + OK)
    started: list[str] = []
    real = subprocess.Popen.__init__

    def start(self: Any, args: Any, *rest: Any, **kwargs: Any) -> None:
        started.append(repr(args))
        real(self, args, *rest, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", start)
    said: list[Done] = []

    def go(*args: str, mode: str = "", code: int = 0) -> None:
        a.knob.write_text(mode, encoding="utf-8")
        done = sweep(w, a, *args, pass_env=["LA_KEY"])
        assert done.code == code, done
        said.append(done)

    go("--dry-run")
    go("--dry-run", "--json")
    go()
    go("--json")
    go(mode="raises there", code=1)
    go(mode="raises", code=3)
    go("--max-rollouts", "2", code=3)
    go("--resume")
    go("--debug", mode="raises there", code=1)
    with monkeypatch.context() as short:
        short.setattr(ec, "_REHEARSAL_LIMIT_S", 5)
        go(mode="never ends", code=1)
    assert "took over 5 s" in said[-1].err, said[-1]
    assert KEY not in "".join(done.out + done.err for done in said)
    assert started and KEY not in "".join(started)
    assert KEY not in json.dumps([entry["argv"] for entry in w.software_starts() + w.aws_calls()])
    # The stand-in for the cloud's own tool logs its whole environment, which is this machine's.
    log = w.bin / "aws-calls.jsonl"
    held = [p for p in w.root.rglob("*") if p.is_file() and p != log and KEY.encode() in p.read_bytes()]
    assert held == []


def test_the_names_are_recorded_as_listed(w: CloudWorld) -> None:
    a = agent(w)
    names = ["LA_OTHER", "LA_KEY"]
    dry = sweep(w, a, "--dry-run", "--json", pass_env=names)
    assert document(dry)["plan"]["cloud"]["pass_env"] == names
    went_on(w.sweep(target=a.target))
    (run,) = w.runs()
    assert w.manifest(run["run_id"])["environment"]["cloud"]["pass_env"] == names


UNSET = ("error: [cloud] pass_env, entry 2, is not the name of a variable set on this machine; set it, or take the "
         "entry out of the list")
EMPTY = ("error: [cloud] pass_env names LA_EMPTY, which is set to nothing on this machine; set it, or take the name "
         "out of the list")


@pytest.mark.parametrize(("name", "line"), [("LA_NOT_SET", UNSET), ("LA_EMPTY", EMPTY)], ids=["unset", "empty"])
def test_a_listed_name_with_no_value_here_is_refused_by_the_plan(w: CloudWorld, name: str, line: str) -> None:
    w.mp.setenv("LA_EMPTY", "")
    a = agent(w)
    dry = sweep(w, a, "--dry-run", "--json", pass_env=["LA_KEY", name])
    assert dry.code == 1 and json.loads(dry.out)["reason"] == "setup", dry
    for done in (dry, w.sweep("--dry-run", target=a.target), w.sweep(target=a.target)):
        assert done.code == 1 and refusal(done) == words(line), done
    assert a.count == 0
    nothing_started(w)
    here = w.sweep(target=a.target, backend="local")
    assert here.code == 0 and "pass_env" not in here.out + here.err, here


LIST_LINE = 'error: [cloud] in prove.toml: pass_env must be a list of variable names, such as ["OPENAI_API_KEY"]'
SHAPE_LINE = ("error: [cloud] in prove.toml: pass_env, entry {}, is not a variable's name: letters, digits and _, not "
              "starting with a digit")
MALFORMED = {
    "a bare string": ("zqKx93wPLANTED", ["zqKx93wPLANTED"], LIST_LINE),
    "a hyphen": (["LA_KEY", "zqKx-93wPLANTED"], ["zqKx-93wPLANTED"], SHAPE_LINE.format(2)),
    "an equals sign": (["zqKx93wPLANTED=1"], ["zqKx93wPLANTED"], SHAPE_LINE.format(1)),
    "a digit first": (["9zqKx93wPLANTED"], ["zqKx93wPLANTED"], SHAPE_LINE.format(1)),
    "a number": ([730914628], ["730914628", "730,914,628"], SHAPE_LINE.format(1)),
    "empty": (["LA_KEY", ""], [], SHAPE_LINE.format(2)),
    "a key's shape": (["LA_KEY", "hf_zqKx93wPLANTED"], ["zqKx93wPLANTED"], UNSET),
    "another key's shape": (["LA_KEY", "sk_live_zqKx93wPLANTED"], ["zqKx93wPLANTED"], UNSET),
    "twice": (["zqKx93wPLANTED", "LA_KEY", "zqKx93wPLANTED"], ["zqKx93wPLANTED"],
              "error: [cloud] in prove.toml: pass_env, entry 3, repeats entry 1"),
}


@pytest.mark.parametrize("case", MALFORMED)
def test_an_entry_that_may_be_a_pasted_key_is_refused_by_its_place_and_never_repeated(w: CloudWorld, case: str) -> None:
    value, texts, line = MALFORMED[case]
    a = agent(w)
    for flags in (["--dry-run"], ["--dry-run", "--json"]):
        done = sweep(w, a, *flags, pass_env=value)
        assert done.code == 1 and refusal(done) == words(line), done
        for text in texts:
            assert text not in done.out + done.err + errors_log(w), (text, done)
    assert a.count == 0


PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
RESERVED = ("PATH", "HOME", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "SSL_CERT_DIR", "TMPDIR", "TEMP",
            "TMP", "VIRTUAL_ENV", *PROXIES, *(name.lower() for name in PROXIES), "PYTHONPATH", "LD_LIBRARY_PATH",
            "DYLD_LIBRARY_PATH", "BURLA_PRIVATE", "DISABLE_BURLA_TELEMETRY", "UV_CACHE_DIR")
WHY = "it changes how the worker itself runs"


@pytest.mark.parametrize("name", RESERVED)
def test_a_name_that_changes_how_the_worker_runs_is_refused(w: CloudWorld, name: str) -> None:
    a = agent(w)
    write(w, a, pass_env=[name])
    with pytest.MonkeyPatch.context() as env:
        if name not in os.environ:
            env.setenv(name, "x")
        done = w.sweep("--dry-run", target=a.target)
    assert done.code == 1, done
    assert done.errors == [f"error: [cloud] in prove.toml: pass_env names {name}, which Prove does not send: {WHY}"], done
    with pytest.MonkeyPatch.context() as env:
        env.delenv(name, raising=False)
        done = w.sweep("--dry-run", target=a.target)
    assert done.code == 1, done
    assert done.errors == [f"error: [cloud] in prove.toml: pass_env, entry 1, is a name Prove does not send: {WHY}"], done


def test_a_cloud_credential_and_a_name_that_only_starts_like_path_can_be_named(w: CloudWorld) -> None:
    w.mp.setenv("PATHWAY", "north")
    done = sweep(w, agent(w), "--dry-run", pass_env=["AWS_SECRET_ACCESS_KEY", "PATHWAY"])
    assert done.code == 0, done


def test_the_passed_value_wins_over_the_workers_own(w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    real = subprocess.Popen

    def with_a_value(argv: Any, *rest: Any, **kwargs: Any) -> Any:
        return real(argv, *rest, **{**kwargs, "env": {"LA_KEY": "the image's own"}})

    with monkeypatch.context() as patched:
        patched.setattr(rb_cloud_support.subprocess, "Popen", with_a_value)
        pool = Pool(1)
    try:
        w.use_pool(pool)
        a = agent(w, 'return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"is": os.environ["LA_KEY"]})\n')
        went_on(sweep(w, a, pass_env=["LA_KEY"]))
        assert [meta["is"] for meta in rows(w)["meta"]] == [KEY] * 4
    finally:
        pool.stop()


def test_a_refused_rehearsal_masks_the_value_and_a_stored_row_does_not(w: CloudWorld) -> None:
    body = 'text = "refused for " + os.environ["LA_KEY"]\nif {when}:\n    raise RuntimeError(text)\n' + OK
    done = sweep(w, agent(w, body.format(when='VIEW == "rehearsal"')), pass_env=["LA_KEY"])
    assert done.code == 1 and "refused for <LA_KEY>" in done.err and KEY not in done.out + done.err, done
    assert w.runs() == []
    a = agent(w, body.format(when='VIEW == "worker" and cfg["cell"] == "b"'))
    sweep(w, a, pass_env=["LA_KEY"])
    texts = [text for text in rows(w)["error"].tolist() if text]
    assert len(texts) == 2 and all(text.rstrip().endswith(f"RuntimeError: refused for {KEY}") for text in texts), texts


#: Where the value shows, the agent that shows it there, and the text it is part of.
SHOWN = {
    "the plan's import": ('if VIEW != "here" or "poisson-prove-" in __file__:\n    raise RuntimeError("bad " + os.environ["LA_KEY"])\n',
                          OK, "bad "),
    "the worker's line": ("", 'if VIEW == "rehearsal":\n    raise RuntimeError("bad " + os.environ["LA_KEY"])\n' + OK, "worker: RuntimeError: bad "),
    "this machine's line": ("", 'raise (RuntimeError if VIEW == "rehearsal" else ValueError)("bad " + os.environ["LA_KEY"])\n',
                            "here:   ValueError: bad "),
    "a process that ended": ("", 'print("bad " + os.environ["LA_KEY"], file=sys.stderr, flush=True)\nos._exit(7)\n', "bad "),
    "the outcome": ("", 'return Episode(outcome="said " + os.environ["LA_KEY"], t=1.0, horizon=10.0)\n', "outcome said "),
}


@pytest.mark.parametrize("where", SHOWN)
def test_a_passed_value_is_shown_as_its_name_wherever_the_plan_or_the_rehearsal_prints_it(w: CloudWorld, where: str) -> None:
    top, body, before = SHOWN[where]
    w.mp.setenv("LA_KEY", "zq93-kx71-PL")  # 12 characters
    done = sweep(w, agent(w, body, top=top), pass_env=["LA_KEY"])
    said = "\n".join(rehearsed(done) or error_block(done))
    assert f"{before}<LA_KEY>" in said and "zq93-kx71-PL" not in said, done


@pytest.mark.parametrize(("value", "masked"), [("zq93-kx7", True), ("zq93-kx", False)], ids=["eight", "seven"])
def test_a_value_is_masked_from_eight_characters(w: CloudWorld, value: str, masked: bool) -> None:
    w.mp.setenv("LA_KEY", value)
    top, body, before = SHOWN["the worker's line"]
    done = sweep(w, agent(w, body, top=top), pass_env=["LA_KEY"])
    assert done.code == 1 and f"{before}{'<LA_KEY>' if masked else value}" in done.err, done
    assert (value in done.err) != masked, done


#: Half of the value, then as much as is kept of a long stderr but for the other half.
CUT = f"sys.stderr.write('x' * 5000 + os.environ['LA_KEY'] + 'y' * {4000 - len(KEY) // 2})\nsys.stderr.flush()\nos._exit(7)\n"
AS_A_WORKER = 'if VIEW != "here" or "poisson-prove-" in __file__:\n'
BAD = '"bad " + os.environ["LA_KEY"]'
#: Where else the value shows: the mode, the agent's top and body, and the text it is part of.
SHOWN_TOO = {
    "the second line of the plan's import error": ("run", AS_A_WORKER + f'    raise RuntimeError("first\\n" + {BAD})\n', OK, "bad <LA_KEY>"),
    "the plan's import, where its stderr is cut": ("run", AS_A_WORKER + textwrap.indent(CUT, "    "), OK, "<LA_KEY>yyy"),
    "the host the plan's import asks for": ("run", AS_A_WORKER + '    import socket\n    socket.create_connection((os.environ["LA_KEY"], 443))\n', OK, "<LA_KEY>"),
    "a process that ended, where its stderr is cut": ("run", "", CUT, "<LA_KEY>yyy"),
    "an exit as a worker": ("run", "", f"sys.exit({BAD})\n", "does not run in the worker's view: SystemExit: bad <LA_KEY>"),
    "an exit here": ("compare", "", f'if VIEW == "here":\n    sys.exit({BAD})\n' + OK, "does not run in this machine's view: SystemExit: bad <LA_KEY>"),
    "the worker's line, when the call here ends its code": (
        "run", "", f'if VIEW == "here":\n    sys.exit(1)\nraise RuntimeError({BAD})\n', "worker: RuntimeError: bad <LA_KEY>"),
    "the worker's line, when the process here ends": (
        "run", "", f'if VIEW == "here":\n    os._exit(7)\nraise RuntimeError({BAD})\n', "worker: RuntimeError: bad <LA_KEY>"),
    "the worker's line, when the call here never ends": ("run", "", f"raise RuntimeError({BAD})\n", "worker: RuntimeError: bad <LA_KEY>"),
    "two errors, compared": ("compare", "", f'raise RuntimeError(VIEW + " " + {BAD})\n', "RuntimeError: here bad <LA_KEY>"),
    "the second line of an error, compared": ("compare", "", f'raise RuntimeError("first\\n" + VIEW + " " + {BAD})\n', "here bad <LA_KEY>"),
    "a difference in meta": (
        "compare", "", f'return Episode(outcome="survived", t=1.0, horizon=10.0, meta={{"view": VIEW, os.environ["LA_KEY"]: [{BAD}]}})\n', "bad <LA_KEY>"),
    "a meta that cannot be stored": (
        "run", "", 'return Episode(outcome="survived", t=1.0, horizon=10.0, meta={os.environ["LA_KEY"]: object() if VIEW == "rehearsal" else 1})\n',
        "worker: MetaNotSerializable: "),
    "equal outcomes": ("compare", "", 'return Episode(outcome="said " + os.environ["LA_KEY"], t=1.0, horizon=10.0)\n', "outcome said <LA_KEY>"),
}


@pytest.mark.parametrize("where", SHOWN_TOO)
def test_a_passed_value_is_masked_whole_wherever_a_text_is_cut_joined_or_compared(w: CloudWorld, where: str) -> None:
    mode, top, body, shown = SHOWN_TOO[where]
    if where.endswith("never ends"):
        past_the_limit(w, "here")
    done = sweep(w, agent(w, body, top=top), pass_env=["LA_KEY"], rehearsal=mode)
    said = "\n".join(rehearsed(done) or error_block(done))
    assert shown in said, done
    if where in ("a difference in meta", "two errors, compared"):
        assert refusal(done).startswith(words(DIFFERS)), done
    # A sweep that goes on counts its outcomes by name, as the agent returned them.
    everywhere = said if done.code == 0 else done.out + done.err + errors_log(w)
    assert KEY not in everywhere and KEY[len(KEY) // 2:] not in everywhere, done


@pytest.mark.parametrize("mode", ["run", "compare"])
@pytest.mark.parametrize("value", ["pla'nted\"5e1c7a90d2", "pla\\nted\\5e1c7a90d2", "planted-line-one\n5e1c7a90d2\n"], ids=["quotes", "backslashes", "lines"])
def test_a_value_prove_would_spell_another_way_is_masked(w: CloudWorld, value: str, mode: str) -> None:
    w.mp.setenv("LA_KEY", value)
    body = f'raise (TypeError if VIEW == "here" else ValueError)({BAD})\n' if mode == "run" else SHOWN_TOO["a difference in meta"][2]
    done = sweep(w, agent(w, body), pass_env=["LA_KEY"], rehearsal=mode)
    assert done.code == 1 and "bad <LA_KEY>" in done.err and "5e1c7a90d2" not in done.out + done.err, done


@pytest.mark.parametrize("names", [["LA_KEY", "LA_LONG"], ["LA_LONG", "LA_KEY"]], ids=["the short one first", "the long one first"])
@pytest.mark.parametrize("where", ["the first import", "the plan's import", "the rehearsal"])
def test_a_value_inside_another_leaves_nothing_of_either(w: CloudWorld, where: str, names: list[str]) -> None:
    w.mp.setenv("LA_LONG", f"{KEY}-and-the-rest")
    line = 'raise RuntimeError("bad " + os.environ["LA_LONG"] + " and " + os.environ["LA_KEY"])\n'
    top = {"the first import": line, "the plan's import": AS_A_WORKER + "    " + line}.get(where, "")
    done = sweep(w, agent(w, OK if top else line.replace("raise RuntimeError", 'raise (TypeError if VIEW == "here" else ValueError)'), top=top), pass_env=names)
    assert done.code == 1 and "bad <LA_LONG> and <LA_KEY>" in done.err, done
    assert KEY not in done.err + errors_log(w) and "-and-the-rest" not in done.err + errors_log(w), done


#: What the target's module does as it is first imported on this machine, what stderr says of it,
#: and what the errors log holds.
FIRST: dict[str, tuple[str, str | None, str | None]] = {
    "an error": (f"raise RuntimeError({BAD})\n", "bad <LA_KEY>", "bad <LA_KEY>"),
    "an error of two lines": (f'raise RuntimeError("first\\n" + {BAD})\n', "bad <LA_KEY>", "bad <LA_KEY>"),
    "an error with a cause": (f'try:\n    raise KeyError({BAD})\nexcept KeyError as exc:\n    raise RuntimeError("no") from exc\n', None, "bad <LA_KEY>"),
    "its last words": (f"print({BAD}, file=sys.stderr, flush=True)\nos._exit(7)\n", None, "bad <LA_KEY>"),
    "a host": ('import socket\nsocket.create_connection((os.environ["LA_KEY"], 443))\n', "tried to connect to <LA_KEY>", None),
    "a function's name": ('globals()[os.environ["LA_KEY"]] = lambda cfg, seed: None\n', "<LA_KEY>", None),
}
#: A sweep imports the target in its own process, which would end there or connect, and does not
#: list what a module holds.
BY_THE_PLAN_ALONE = ("its last words", "a host", "a function's name")


@pytest.mark.parametrize(("does", "flags"), [
    pytest.param(does, flags, id=f"{does}-{' '.join(flags) or 'the sweep'}")
    for does in FIRST for flags in (("--dry-run", "--json"), ("--dry-run",), ("--debug",), ())
    if "--dry-run" in flags or does not in BY_THE_PLAN_ALONE
])
def test_a_passed_value_is_masked_in_what_the_first_import_says(w: CloudWorld, does: str, flags: tuple[str, ...]) -> None:
    top, said, logged = FIRST[does]
    a = agent(w, top=top)
    write(w, a, pass_env=["LA_KEY"])
    done = w.sweep(*flags, target=f"{a.name}:nothing" if does == "a function's name" else a.target)
    assert done.code == 1 and a.count == 0, done
    assert said is None or said in done.err, done
    assert logged is None or logged in errors_log(w), (done, errors_log(w))
    assert KEY not in done.out + done.err + errors_log(w), done
    nothing_started(w)


@pytest.mark.parametrize("flags", [(), ("--debug",)], ids=["", "debug"])
def test_a_passed_value_is_masked_when_the_first_import_ends_the_command(w: CloudWorld, flags: tuple[str, ...]) -> None:
    done = sweep(w, agent(w, top=f"sys.exit({BAD})\n"), *flags, pass_env=["LA_KEY"])
    assert done.code != 0 and "bad <LA_KEY>" in errors_log(w), (done, errors_log(w))
    assert KEY not in done.out + done.err + errors_log(w), done
    if flags:
        assert "bad <LA_KEY>" in done.err, done


def test_only_a_sweep_on_the_cloud_reads_the_list(w: CloudWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    a = agent(w)
    write(w, a, pass_env=["LA_NOT_SET"], extra=MODAL)
    findable(w, "modal", "99.0")
    here, modal = w.sweep(target=a.target, backend="local"), w.sweep("--dry-run", target=a.target, backend="modal")
    for done in (here, modal):
        assert done.code == 0, done
        assert "pass_env" not in done.out + done.err and "LA_NOT_SET" not in done.out + done.err, done
    assert a.views() == {"here": 4}


# ---------- the rehearsal ----------


def test_a_live_agent_whose_every_reply_differs_runs_with_one_call_more(w: CloudWorld) -> None:
    a = agent(w, 'return Episode(outcome=random.choice(["yes", "no"]), t=1.0, horizon=10.0, meta={"reply": random.random()})\n')
    went_on(sweep(w, a))
    assert a.views() == {"rehearsal": 1, "worker": 4}


HINT = "  a worker gets none of this machine's variables but those named in [cloud] pass_env"
DIFFERS = "error: job 0 differs between this machine and the worker's view:"


def test_an_error_as_a_worker_and_an_episode_here_is_refused_in_these_words(w: CloudWorld) -> None:
    a = agent(w, KEYED)
    done = sweep(w, a)
    assert done.code == 1 and a.views() == {"rehearsal": 1, "here": 1}, (done, a.views())
    assert refusal(done) == words(DIFFERS, "  here:   an Episode, outcome survived", "  worker: KeyError: 'LA_KEY'", HINT), done
    nothing_started(w)


@pytest.mark.parametrize("text", ['"id " + uuid.uuid4().hex', '"first\\nid " + uuid.uuid4().hex'], ids=["one line", "several"])
def test_two_errors_of_one_class_are_the_same_whatever_they_say(w: CloudWorld, text: str) -> None:
    a = agent(w, f'if VIEW != "worker":\n    raise RuntimeError({text})\n' + OK)
    went_on(sweep(w, a))
    assert a.views() == {"rehearsal": 1, "here": 1, "worker": 4}


@pytest.mark.parametrize("text", ["boom", "boom\\nthe same last line"], ids=["one line", "several"])
def test_two_errors_of_two_classes_differ_whatever_they_say(w: CloudWorld, text: str) -> None:
    a = agent(w, f'raise (TypeError if VIEW == "rehearsal" else ValueError)("{text}")\n')
    done = sweep(w, a)
    assert done.code == 1 and refusal(done).startswith(words(DIFFERS)), done
    assert a.views() == {"rehearsal": 1, "here": 1}
    nothing_started(w)


def test_an_episode_timeout_is_not_a_timeout_error_the_agent_raised(w: CloudWorld) -> None:
    a = agent(w, 'if VIEW == "rehearsal":\n    time.sleep(60)\nraise TimeoutError("timeout")\n')
    done = sweep(w, a, episode_timeout=3.0)
    assert done.code == 1 and refusal(done).startswith(words(DIFFERS)), done
    nothing_started(w)


@pytest.mark.parametrize(("body", "opening", "calls"), [
    ("sys.exit(1)\n", "error: job 0 does not run in the worker's view", 1),
    ("os._exit(7)\n", "error: the rehearsal of job 0 in the worker's view failed to run:", 1),
    (OK, "error: the rehearsal of job 0 in the worker's view took over 600 s", 0),
], ids=["sys.exit", "os._exit", "the limit"])
def test_a_first_call_that_gives_no_result_is_refused_with_no_second_call(w: CloudWorld, body: str, opening: str, calls: int) -> None:
    a = agent(w, body)
    if not calls:
        past_the_limit(w, "rehearsal")
    done = sweep(w, a, "--json")
    assert done.code == 1 and done.out == "" and refusal(done).startswith(words(opening)), done
    assert a.views() == ({"rehearsal": 1} if calls else {})
    nothing_started(w)


#: Under ``compare``: what the agent does, whether the sweep goes on, its calls before a node
#: starts, how the refusal opens, and a view whose call runs past the limit.
COMPARED = {
    "equal Episodes": (OK, {"here": 1, "rehearsal": 1}, None),
    "a difference in meta": ('return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"view": VIEW})\n', {"here": 1, "rehearsal": 1}, DIFFERS),
    "one class, two last lines": ("raise RuntimeError(VIEW)\n", {"here": 1, "rehearsal": 1}, DIFFERS),
    "an error in one view": ('if VIEW != "here":\n    raise RuntimeError("no")\n' + OK, {"here": 1, "rehearsal": 1}, DIFFERS),
    "sys.exit here": ("sys.exit(1)\n", {"here": 1}, "error: job 0 does not run in this machine's view"),
    "os._exit here": ("os._exit(7)\n", {"here": 1}, "error: the rehearsal of job 0 in this machine's view failed to run:"),
    "the limit here": (OK, {}, "error: the rehearsal of job 0 in this machine's view took over 600 s"),
    "sys.exit as a worker": ('if VIEW != "here":\n    sys.exit(1)\n' + OK, {"here": 1, "rehearsal": 1}, "error: job 0 does not run in the worker's view"),
}


@pytest.mark.parametrize("case", COMPARED)
def test_compare_runs_both_views_and_refuses_any_difference(w: CloudWorld, case: str) -> None:
    body, calls, opening = COMPARED[case]
    a = agent(w, body)
    if case == "the limit here":
        past_the_limit(w, "here")
    done = sweep(w, a, rehearsal="compare")
    if opening is None:
        went_on(done)
        assert a.views() == {**calls, "worker": 4}
        return
    assert done.code == 1 and refusal(done).startswith(words(opening)), done
    assert a.views() == calls
    if opening is DIFFERS:
        assert re.fullmatch(re.escape(words(DIFFERS)) + r"; here:   .+; worker: .+", refusal(done)), done
        assert words(HINT) not in refusal(done), done
    nothing_started(w)


def test_this_machines_view_runs_the_file_on_disk_and_not_a_copy_python_kept(w: CloudWorld) -> None:
    """The bundle holds the file as it is; Python's compiled copy of it may be of the one before."""
    a = agent(w, 'return Episode(outcome="old", t=1.0, horizon=10.0)\n')
    path = a.folder / "__init__.py"
    os.utime(path, (1_781_000_000, 1_781_000_000))
    py_compile.compile(str(path))
    path.write_text(path.read_text(encoding="utf-8").replace('"old"', '"new"'), encoding="utf-8")
    os.utime(path, (1_781_000_000, 1_781_000_000))
    went_on(sweep(w, a, rehearsal="compare"))
    assert set(rows(w)["outcome"]) == {"new"} and a.views()["here"] == 1, a.views()


def test_off_makes_no_call_before_the_nodes(w: CloudWorld) -> None:
    a = agent(w)
    went_on(sweep(w, a, rehearsal="off"))
    assert a.views() == {"worker": 4}
    failing = agent(w, 'raise RuntimeError("boom")\n')
    done = sweep(w, failing, rehearsal="off", spec={"replicates": 4})
    assert done.code == 3 and set(failing.views()) == {"worker"}, (done, failing.views())
    assert "every rollout of the first batch had no outcome" in done.out, done


@pytest.mark.parametrize("mode", MODES)
def test_a_plan_a_refused_plan_and_a_no_call_nothing(w: CloudWorld, mode: str) -> None:
    a = agent(w)
    assert sweep(w, a, "--dry-run", rehearsal=mode).code == 0
    assert sweep(w, a, rehearsal=mode, stop_cost=0.001, max_cost=0.001).code == 1
    write(w, a, rehearsal=mode)
    out, err = io.StringIO(), io.StringIO()
    argv = w.argv("sweep", w.spec.name, "--target", a.target, "--backend", "cloud", "--max-mde", "1")
    assert cli.main(argv, stdout=out, stderr=err, stdin=Terminal("n\n")) == 1 and "Proceed?" in err.getvalue(), err.getvalue()
    assert a.count == 0
    nothing_started(w)


def snapshot(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_a_resume_that_is_refused_at_its_rehearsal_leaves_the_run_as_it_was(w: CloudWorld) -> None:
    """It asks for more replicates than the run records, which a resume that goes on writes down."""
    a = agent(w, 'if knob() == "all" or VIEW != "here":\n    raise RuntimeError("no")\n' + OK)
    a.knob.write_text("all", encoding="utf-8")
    first = sweep(w, a, "--max-rollouts", "2")
    (run,) = w.runs()
    assert int(run["rows"]) == 2 and rows(w)["outcome"].isna().all(), first
    a.knob.write_text("", encoding="utf-8")
    a.forget()
    folder, timeline = w.store / str(run["run_id"]), w.timeline()
    before = snapshot(folder)
    done = w.sweep("--resume", "--replicates", "3", "--json", target=a.target)
    assert done.code == 1 and done.out == "" and refusal(done).startswith(words(DIFFERS)), done
    assert snapshot(folder) == before and w.timeline() == timeline
    assert a.views() == {"rehearsal": 1, "here": 1}


@pytest.mark.parametrize("call", ["first", "second"])
def test_a_stop_signal_during_the_rehearsal_ends_the_call_and_what_it_started(w: CloudWorld, call: str) -> None:
    held = w.root / "held"
    a = agent(w, f'if len(os.listdir(CALLS)) == 1 and {call == "second"}:\n    raise RuntimeError("first")\n'
                 'child = subprocess.Popen(["sleep", "600"])\n'
                 f'with open({str(held)!r} + ".part", "w") as fh:\n    fh.write(f"{{os.getpid()}} {{child.pid}}")\n'
                 f'os.replace({str(held)!r} + ".part", {str(held)!r})\ntime.sleep(600)\n')
    write(w, a)
    config = w.config

    def with_the_package() -> Path:
        path = config()
        body = json.loads(path.read_text(encoding="utf-8"))
        body["syspath"].insert(0, str(w.root / "pkgs"))
        path.write_text(json.dumps(body), encoding="utf-8")
        return path

    w.mp.setattr(w, "config", with_the_package)
    proc = w.spawn("--json", target=a.target)
    pids: list[int] = []
    try:
        wait_for(lambda: held.exists() or proc.poll() is not None, 120, "the call to hold")
        assert proc.poll() is None, proc.communicate(timeout=10)
        pids = [int(word) for word in held.read_text(encoding="utf-8").split()]
        os.kill(proc.pid, signal.SIGTERM)
        out, err = proc.communicate(timeout=60)
        assert proc.returncode == 130, (proc.returncode, out, err)
        for pid in pids:
            wait_for(lambda pid=pid: not alive(pid), 10, "what the rehearsal started to end")
        assert a.count == (1 if call == "first" else 2)
        nothing_started(w)
    finally:
        for pid in [proc.pid, *pids]:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        proc.wait(timeout=30)


@pytest.mark.parametrize("value", ["sometimes", True, 1])
def test_a_rehearsal_that_is_none_of_the_three_is_refused(w: CloudWorld, value: Any) -> None:
    done = sweep(w, agent(w), "--dry-run", rehearsal=value)
    assert done.code == 1, done
    assert done.errors == ['error: [cloud] in prove.toml: rehearsal must be "run", "compare" or "off"'], done


# ---------- the kinds of agent, and their calls by view ----------


@dataclass
class Planted:
    """An agent with one thing wrong, or nothing, and what the rehearsal makes of it."""

    body: str = OK
    top: str = ""
    files: Mapping[str, str] | None = None
    #: The local package it needs and the sweep does not list.
    unlisted: str | None = None
    installed: bool = False
    code: int = 0
    #: Its calls before a node starts: as a worker, and as this machine.
    calls: tuple[int, int] = (1, 0)


def planted(lib: str) -> dict[str, Planted]:
    api_error = 'if "LA_KEY" not in os.environ:\n    return Episode(outcome="api_error", t=0.0, horizon=10.0)\n' + OK
    return {
        "the same every time": Planted(),
        "imports an unlisted package at the call": Planted(f"import {lib}\n" + OK, unlisted=lib, code=1, calls=(0, 0)),
        "a helper imports an unlisted package at the call": Planted(
            "from .helper import go\ngo()\n" + OK, files={"helper.py": f"def go():\n    import {lib}\n"}, unlisted=lib, code=1, calls=(0, 0)),
        "a helper imports an unlisted package at its top": Planted(
            top="from .helper import X\n", files={"helper.py": f"from {lib} import X\n"}, unlisted=lib, code=1, calls=(0, 0)),
        "reads a file outside its package": Planted('open("prompts.txt").read()\n' + OK, code=1, calls=(1, 1)),
        "reads a key at import": Planted(top='KEY = os.environ["LA_KEY"]\n', code=1, calls=(0, 0)),
        "reads a key, and raises without it": Planted(KEYED, code=1, calls=(1, 1)),
        "turns a missing key into an outcome": Planted(api_error),
        "keeps a setting that has a default": Planted(
            'return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"m": os.environ.get("LA_OTHER", "a default")})\n'),
        "reads a setting that shows nowhere": Planted('os.environ.get("LA_OTHER", "a default")\n' + OK),
        "a local package hides an installed one": Planted(
            "from .helper import v\nv()\n" + OK, files={"helper.py": f"def v():\n    import {lib}\n    return {lib}.X\n"},
            unlisted=lib, installed=True, code=1, calls=(0, 0)),
        "keeps a live reply": Planted('return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"reply": random.random()})\n'),
        "raises the same everywhere": Planted('raise RuntimeError("boom")\n', code=3, calls=(1, 1)),
        "holds a .env file": Planted(files={".env": "LA_KEY=in-the-package\n"}),
    }


@contextlib.contextmanager
def plant(w: CloudWorld, case: str) -> Iterator[tuple[Agent, Planted]]:
    lib = f"la_lib_{next(_N)}_{os.getpid()}"
    one = planted(lib)[case]
    if one.unlisted:
        package(w, lib, {"__init__.py": "X = 1\n"})
    (w.root / "prompts.txt").write_text("be nice\n", encoding="utf-8")
    installed = Path(SITE_PACKAGES) / f"{lib}.py"
    if one.installed:
        installed.write_text("X = 2\n", encoding="utf-8")
    try:
        yield agent(w, one.body, top=one.top, files=one.files), one
    finally:
        installed.unlink(missing_ok=True)


@pytest.mark.parametrize("case", planted("x"))
def test_the_calls_before_a_node_starts_are_counted_by_view_and_held_by_the_plans_count(w: CloudWorld, case: str) -> None:
    with plant(w, case) as (a, one):
        dry = sweep(w, a, "--dry-run", "--json")
        assert a.count == 0, dry
        done = w.sweep(target=a.target)
        assert done.code == one.code, done
        views = a.views()
        assert (views.get("rehearsal", 0), views.get("here", 0)) == one.calls, views
        if dry.code == 0:
            assert a.count <= 4 + json.loads(dry.out)["plan"]["cloud"]["rehearsal_calls"], views
        if one.calls == (0, 0):
            # Refused by the plan, before anything is called.
            assert dry.code == 1 and views == {}, dry
        if one.code == 1:
            nothing_started(w)


@pytest.mark.parametrize("case", ["the same every time", "reads a file outside its package", "reads a key, and raises without it",
                                  "turns a missing key into an outcome", "keeps a setting that has a default", "keeps a live reply",
                                  "raises the same everywhere"])
def test_under_compare_there_is_one_call_in_each_view(w: CloudWorld, case: str) -> None:
    with plant(w, case) as (a, _):
        done = sweep(w, a, rehearsal="compare")
        views = a.views()
        assert (views.get("rehearsal"), views.get("here")) == (1, 1), (views, done)


@pytest.mark.parametrize("case", ["a helper imports an unlisted package at the call", "a local package hides an installed one"])
def test_a_local_package_a_helper_needs_is_refused_by_the_dry_run(w: CloudWorld, case: str) -> None:
    with plant(w, case) as (a, _):
        done = sweep(w, a, "--dry-run")
        (lib,) = [p.name for p in (w.root / "pkgs").iterdir() if p.name.startswith("la_lib_")]
        assert done.code == 1 and len(done.errors) == 1, done
        assert done.errors[0].startswith(f"error: the bundle does not carry {lib}"), done
        assert a.count == 0


def test_every_row_was_made_by_a_worker(w: CloudWorld) -> None:
    a = agent(w, 'return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"file": __file__})\n')
    went_on(sweep(w, a))
    stored = rows(w)
    assert len(stored) == 4
    for meta, made in zip(stored["meta"], stored["backend_meta"], strict=True):
        assert "poisson-prove-bundle-" in meta["file"] and "poisson-prove-rehearsal-" not in meta["file"], meta
        assert "infra_attempt" in made, made


def said_there_and_here(there: str, here: str) -> str:
    """A rollout that does one thing in the rehearsal's worker's view, another as this machine, and
    gives an Episode on a worker."""
    return (f'if VIEW == "rehearsal":\n{textwrap.indent(there, "    ")}'
            f'if VIEW == "here":\n{textwrap.indent(here, "    ")}' + OK)


NO, SLOW = 'raise RuntimeError("no")\n', "time.sleep(60)\n"
IN_TIME, NO_SAID = "no result within the episode timeout (3 s)", "RuntimeError: no"
#: What the first call gives, what the second gives, the episode timeout, the calls in each view, and
#: what is printed: the ``rehearsed`` line, or the refusal's lines, the last of them a beginning.
OUTCOMES: dict[str, tuple[str, str, float | None, tuple[int, int], str | list[str]]] = {
    "an Episode": (OK, OK, None, (1, 0), "job 0 ran as a worker would run it: outcome survived · 1 call, not stored"),
    "the call ends its code": ("sys.exit(1)\n", OK, None, (1, 0), ["error: job 0 does not run in the worker's view: "]),
    "its process ends": ("os._exit(7)\n", OK, None, (1, 0), ["error: the rehearsal of job 0 in the worker's view failed to run:"]),
    "an error, then an Episode": (NO, OK, None, (1, 1), [DIFFERS, "  here:   an Episode, outcome survived", f"  worker: {NO_SAID}", HINT]),
    "a timeout, then an Episode": (SLOW, OK, 3.0, (1, 1), [DIFFERS, "  here:   an Episode, outcome survived", f"  worker: {IN_TIME}", HINT]),
    "one error in both": (NO, NO, None, (1, 1), "job 0 gave the same error in both views: RuntimeError · 2 calls, not stored"),
    "two errors": (NO, 'raise ValueError("no")\n', None, (1, 1), [DIFFERS, "  here:   ValueError: no", f"  worker: {NO_SAID}", HINT]),
    "a timeout in both": (SLOW, SLOW, 3.0, (1, 1), "job 0 ran past its episode timeout in both views · 2 calls, not stored"),
    "an error, then a timeout": (NO, SLOW, 3.0, (1, 1), [DIFFERS, f"  here:   {IN_TIME}", f"  worker: {NO_SAID}", HINT]),
    "a timeout, then an error": (SLOW, NO, 3.0, (1, 1), [DIFFERS, f"  here:   {NO_SAID}", f"  worker: {IN_TIME}", HINT]),
    "an error, then the call ends its code": (NO, "sys.exit(1)\n", None, (1, 1), ["error: job 0 does not run in this machine's view: ", f"  worker: {NO_SAID}"]),
    "an error, then its process ends": (NO, 'print("its last words", file=sys.stderr, flush=True)\nos._exit(7)\n', None, (1, 1),
                                        ["error: the rehearsal of job 0 in this machine's view failed to run:", f"  worker: {NO_SAID}", "its last words"]),
}


def check_printed(done: Done, printed: str | list[str]) -> None:
    if isinstance(printed, str):
        went_on(done)
        assert rehearsed(done) == [f"rehearsed  {printed}"], done
        return
    assert done.code == 1 and rehearsed(done) == [], done
    said, at = refusal(done), 0
    if printed[0] == DIFFERS:
        assert said == words(*printed), done
        return
    assert said.startswith(words(printed[0])), done
    for part in printed[1:]:
        at = said.find(words(part), at + 1)
        assert at > 0, (part, done)


@pytest.mark.parametrize("case", OUTCOMES)
def test_what_the_two_calls_give_decides_the_sweep(w: CloudWorld, case: str) -> None:
    there, here, timeout, calls, printed = OUTCOMES[case]
    a = agent(w, said_there_and_here(there, here))
    done = sweep(w, a, episode_timeout=timeout)
    check_printed(done, printed)
    views = a.views()
    assert (views.get("rehearsal", 0), views.get("here", 0)) == calls, views
    if done.code:
        nothing_started(w)


def test_a_first_call_whose_fault_cannot_be_planted_is_refused_with_no_second_call(w: CloudWorld) -> None:
    """The agent counts its attempts from 0, which no fault can be planted at."""
    a = agent(w, 'from poisson_prove import chaos\nwith chaos.position("solve", 0):\n    pass\n' + OK, top="import httpx\n")
    done = sweep(w, a, extra='\n[chaos]\nfault = "llm_empty_single"\nrate = 1.0\nsteps = ["solve"]\n')
    check_printed(done, ["error: job 0 does not run in the worker's view: "])
    assert a.views() == {"rehearsal": 1}
    nothing_started(w)


@pytest.mark.parametrize("view", ["rehearsal", "here"])
def test_a_call_past_the_limit_is_refused_naming_its_view(w: CloudWorld, view: str) -> None:
    a = agent(w, said_there_and_here(NO, OK))
    past_the_limit(w, view)
    named = "the worker's view" if view == "rehearsal" else "this machine's view"
    check_printed(sweep(w, a), [f"error: the rehearsal of job 0 in {named} took over 600 s", *([] if view == "rehearsal" else [f"  worker: {NO_SAID}"])])
    assert a.views() == ({} if view == "rehearsal" else {"rehearsal": 1})
    nothing_started(w)


@pytest.mark.parametrize("view", ["rehearsal", "here"])
def test_a_call_that_ends_before_the_rollout_is_not_counted_as_one(w: CloudWorld, view: str) -> None:
    flag = w.root / "first-call-made"
    top = ('if VIEW == "rehearsal":\n    raise ImportError("gone by now")\n' if view == "rehearsal"
           else f'if VIEW == "here" and os.path.exists({str(flag)!r}):\n    raise ImportError("gone by now")\n')
    a = agent(w, f'open({str(flag)!r}, "w").close()\n' + NO, top=top)
    done = sweep(w, a)
    if view == "rehearsal":
        check_printed(done, ["error: job 0 does not run in the worker's view: "])
        assert a.views() == {}
    else:
        check_printed(done, ["error: job 0 does not run in this machine's view: "])
        assert f"worker: {NO_SAID}" in refusal(done), done
        assert a.views() == {"rehearsal": 1}
    nothing_started(w)


@pytest.mark.parametrize(("limit", "timeout"), [(120, 3.0), (12, 100.0)], ids=["the episode timeout", "the limit"])
def test_whichever_ends_the_call_names_it(w: CloudWorld, limit: int, timeout: float) -> None:
    w.set_constant("_REHEARSAL_LIMIT_S", limit)
    a = agent(w, 'if VIEW != "worker":\n    time.sleep(90)\n' + OK)
    done = sweep(w, a, episode_timeout=timeout)
    check_printed(done, "job 0 ran past its episode timeout in both views · 2 calls, not stored" if timeout < limit
                  else ["error: the rehearsal of job 0 in the worker's view took over 12 s"])


ERRORS = "class AuthError(Exception):\n    pass\n\n\nclass Quota(Exception):\n    pass\n"
GROUP = 'raise ExceptionGroup("{}", [{}])\n'
#: What the first call raises, what the second does, and the name both are said by, or the two lines
#: that tell them apart. ``PKG`` is the agent's own package.
CLASSES: dict[str, tuple[str, str, str | tuple[str, str]]] = {
    "a built-in": ('raise KeyError("a")\n', 'raise KeyError("b")\n', "KeyError"),
    "a package's own under an alias": ('raise Nope("a")\n', 'raise Nope("b")\n', "PKG.errors.AuthError"),
    "no message": ("raise RuntimeError()\n", OK, ("an Episode, outcome survived", "RuntimeError")),
    "only the cause differs": ('raise RuntimeError("a") from KeyError("x")\n', 'raise RuntimeError("a") from ValueError("x")\n', "RuntimeError"),
    "only the outer class differs": ('raise RuntimeError("a") from KeyError("x")\n', 'raise TypeError("a") from KeyError("x")\n', ("TypeError: a", "RuntimeError: a")),
    "groups of the same classes, one nested": (
        GROUP.format("a", 'Nope("x"), ValueError("y"), ValueError("z")'),
        GROUP.format("b", 'ExceptionGroup("c", [ValueError("q")]), Nope("r")'), "ExceptionGroup of ValueError, PKG.errors.AuthError"),
    "groups of other classes": (GROUP.format("a", 'ValueError("x")'), GROUP.format("a", 'KeyError("x")'),
                                ("ExceptionGroup of KeyError: a (1 sub-exception)", "ExceptionGroup of ValueError: a (1 sub-exception)")),
    "not an Episode": ('return {"a": 1}\n', 'return {"b": 2}\n', "returned dict, not an Episode"),
    "a message that looks like a class": ('raise RuntimeError("a\\nValueError: x")\n', 'raise RuntimeError("b\\nKeyError: y")\n', "RuntimeError"),
    "an Episode that cannot be stored": ('return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"x": object()})\n',
                                         'return Episode(outcome="survived", t=1.0, horizon=10.0, meta={"x": {1, 2}})\n', "MetaNotSerializable"),
}


@pytest.mark.parametrize("case", CLASSES)
def test_an_error_is_known_by_the_class_that_left_the_rollout(w: CloudWorld, case: str) -> None:
    there, here, said = CLASSES[case]
    a = agent(w, said_there_and_here(there, here), top="from .errors import AuthError as Nope\n", files={"errors.py": ERRORS})
    done = sweep(w, a)
    if isinstance(said, str):
        check_printed(done, f"job 0 gave the same error in both views: {said.replace('PKG', a.name)} · 2 calls, not stored")
    else:
        check_printed(done, [DIFFERS, f"  here:   {said[0]}", f"  worker: {said[1]}", HINT])


def test_a_process_that_ended_is_known_by_its_exit_code(w: CloudWorld) -> None:
    done = sweep(w, agent(w, said_there_and_here("os._exit(7)\n", "os._exit(8)\n")), episode_timeout=60.0)
    check_printed(done, [DIFFERS, "  here:   its process ended with exit code 8", "  worker: its process ended with exit code 7", HINT])


@pytest.mark.parametrize(("body", "ends"), [
    ('raise RuntimeError("a\\nValueError: x")\n', "RuntimeError: a\nValueError: x"),
    ('raise RuntimeError("a") from KeyError("x")\n', "RuntimeError: a"),
], ids=["several lines", "chained"])
def test_a_stored_error_is_the_text_a_sweep_on_this_machine_stores(w: CloudWorld, body: str, ends: str) -> None:
    """The way the class comes back from the rehearsal is the rehearsal's alone."""
    a = agent(w, body)

    def stored(run_id: str) -> str:
        texts = {re.sub(r'File ".*?"', "File", str(text)) for text in Store(w.store).read(run_id)["error"]}
        (text,) = texts
        return text

    assert sweep(w, a).code == 3
    (cloud,) = w.runs()
    here = w.sweep(target=a.target, backend="local")
    (local,) = [run for run in w.runs() if run["run_id"] != cloud["run_id"]]
    text = stored(str(cloud["run_id"]))
    assert text.startswith("Traceback (most recent call last):") or "Traceback (most recent call last):" in text, (text, here)
    assert text == stored(str(local["run_id"])) and text.rstrip().endswith(ends), text


# ---------- what a passed rehearsal says ----------

RAN = "rehearsed  job 0 ran as a worker would run it: outcome survived · 1 call, not stored"
#: The agent, the mode, the episode timeout, and the line.
SAID = {
    "ran": (OK, "run", None, RAN),
    "a swallowed failure": ('return Episode(outcome="api_error", t=1.0, horizon=10.0)\n', "run", None,
                            "rehearsed  job 0 ran as a worker would run it: outcome api_error · 1 call, not stored"),
    "an error under run": (said_there_and_here(NO, NO), "run", None, "rehearsed  job 0 gave the same error in both views: RuntimeError · 2 calls, not stored"),
    "an error under compare": (said_there_and_here(NO, NO), "compare", None,
                               "rehearsed  job 0 gave the same error in both views: RuntimeError · 2 calls, not stored"),
    "a timeout under run": (said_there_and_here(SLOW, SLOW), "run", 3.0, "rehearsed  job 0 ran past its episode timeout in both views · 2 calls, not stored"),
    "a timeout under compare": (said_there_and_here(SLOW, SLOW), "compare", 3.0,
                                "rehearsed  job 0 ran past its episode timeout in both views · 2 calls, not stored"),
    "equal": (OK, "compare", None, "rehearsed  job 0 gave equal results in both views: outcome survived · 2 calls, not stored"),
    "off": (OK, "off", None, None),
}


@pytest.mark.parametrize("case", SAID)
def test_a_rehearsal_that_passes_is_said_in_one_line_before_the_nodes_start(w: CloudWorld, case: str) -> None:
    body, mode, timeout, line = SAID[case]
    done = sweep(w, agent(w, body), "--json", rehearsal=mode, episode_timeout=timeout)
    went_on(done)
    assert rehearsed(done) == ([] if line is None else [line]), done
    assert json.loads(done.out)["verdict"] == "done" and "rehearsed" not in done.out, done
    if line is not None:
        lines = [text.strip() for text in done.err.splitlines()]
        assert lines.index(line) < next(i for i, text in enumerate(lines) if text.startswith("starting")), done


# ---------- resumes ----------


def partial(w: CloudWorld, a: Agent, **table: Any) -> str:
    """A run of four that stopped after two, and the calls so far forgotten."""
    sweep(w, a, "--max-rollouts", "2", **table)
    (run,) = w.runs()
    assert int(run["rows"]) == 2, run
    a.forget()
    return str(run["run_id"])


@pytest.mark.parametrize("mode", MODES)
def test_a_run_that_holds_a_workers_outcome_is_resumed_with_no_rehearsal(w: CloudWorld, mode: str) -> None:
    a = agent(w)
    partial(w, a, extra=cost(0.25))
    dry = document(sweep(w, a, "--resume", "--dry-run", "--json", rehearsal=mode, extra=cost(0.25)))
    assert dry["plan"]["cloud"]["rehearsal_calls"] == 0 and dry["cost"]["agent_usd"] == pytest.approx(2 * 0.25), dry
    done = w.sweep("--resume", target=a.target)
    went_on(done)
    assert a.views() == {"worker": 2} and rehearsed(done) == [], done


@pytest.mark.parametrize("held", ["errors", "no row"])
@pytest.mark.parametrize("mode", ["run", "compare"])
def test_a_run_that_holds_no_workers_outcome_is_rehearsed_when_it_is_resumed(w: CloudWorld, mode: str, held: str) -> None:
    a = agent(w, 'if knob() == "all":\n    raise RuntimeError("no")\n' + OK)
    if held == "errors":
        a.knob.write_text("all", encoding="utf-8")
        partial(w, a, extra=cost(0.25))
        a.knob.write_text("", encoding="utf-8")
        left = 2
    else:
        partial(w, a, extra=cost(0.25))
        (run,) = w.runs()
        for part in (w.store / str(run["run_id"])).rglob("*.parquet"):
            part.unlink()
        left = 4
    dry = document(sweep(w, a, "--resume", "--dry-run", "--json", rehearsal=mode, extra=cost(0.25)))
    assert dry["plan"]["cloud"]["rehearsal_calls"] == 2 and dry["cost"]["agent_usd"] == pytest.approx((left + 2) * 0.25), dry
    done = w.sweep("--resume", target=a.target)
    assert len(rehearsed(done)) == 1, done
    assert a.views() == {"rehearsal": 1, "worker": left, **({"here": 1} if mode == "compare" else {})}, a.views()


def on_modal(w: CloudWorld) -> None:
    """Modal's part of a sweep, done in this process: the batches go through the function its
    workers run, and Prove stores what comes back as it does Modal's."""
    findable(w, "modal", "99.0")
    modal = importlib.import_module("poisson_prove.executor_modal")

    class Here:
        def __init__(self, import_path: str) -> None:
            self.import_path = import_path

        def __call__(self, batches: Any) -> Iterator[tuple[int, Any]]:
            for k, jobs in enumerate(batches):
                yield k, modal.worker_batch([tuple(job) for job in jobs], self.import_path, None)

    def run_modal(p: Any, target: Any, store: Any, *, options: Any, on_progress: Any = None, on_start: Any = None) -> Any:
        mapper: Any = Here(target.import_path)
        if on_start is not None:
            mapper = modal._telling(mapper, on_start)
        return modal.run_with_mapper(p, mapper, store, options=options, image=target.image, on_progress=on_progress)

    w.mp.setattr(modal, "run_modal", run_modal)


#: The parts a run was made in, two rollouts each: where, and whether they gave an outcome; and
#: whether a cloud worker is known to have answered.
MADE_BY: dict[str, tuple[list[tuple[str, str]], bool]] = {
    "this machine": ([("local", "outcomes")], False),
    "Modal": ([("modal", "outcomes")], False),
    "the cloud, errors": ([("cloud", "errors")], False),
    "the cloud, errors, then this machine": ([("cloud", "errors"), ("local", "outcomes")], False),
    "the cloud, errors, then Modal": ([("cloud", "errors"), ("modal", "outcomes")], False),
    "Modal, then the cloud, errors": ([("modal", "outcomes"), ("cloud", "errors")], False),
    # Which of its rows a cloud worker made, the run does not say.
    "the cloud, then Modal": ([("cloud", "outcomes"), ("modal", "outcomes")], False),
    "the cloud": ([("cloud", "outcomes")], True),
    "this machine, then the cloud": ([("local", "outcomes"), ("cloud", "outcomes")], True),
    "the cloud, then this machine": ([("cloud", "outcomes"), ("local", "outcomes")], True),
}
BY_TURNS = {"replicates": 3}  # six rollouts


def made_by(w: CloudWorld, parts: Sequence[tuple[str, str]], **table: Any) -> Agent:
    """A run of six stored in these parts, and its agent's calls so far forgotten."""
    on_modal(w)
    a = agent(w, 'if knob() == "errors":\n    raise RuntimeError("no")\n' + OK)
    for at, (backend, gives) in enumerate(parts, 1):
        a.knob.write_text(gives, encoding="utf-8")
        write(w, a, spec=BY_TURNS, **table)
        done = w.sweep(*(["--resume"] if at > 1 else []), "--max-rollouts", "2", target=a.target, backend=backend)
        assert [int(run["rows"]) for run in w.runs()] == [2 * at], (backend, done)
    held = rows(w)["outcome"].notna().sum()
    assert held == 2 * sum(gives == "outcomes" for _, gives in parts), rows(w)
    a.knob.write_text("", encoding="utf-8")
    a.forget()
    return a


@pytest.mark.parametrize(("case", "mode"), [
    *itertools.product(("this machine", "Modal", "the cloud"), MODES),
    *((case, "run") for case in MADE_BY if case not in ("this machine", "Modal", "the cloud")),
])
def test_only_a_run_a_cloud_worker_answered_is_resumed_with_no_rehearsal(w: CloudWorld, case: str, mode: str) -> None:
    parts, answered = MADE_BY[case]
    table: dict[str, Any] = {"rehearsal": mode, "max_cost": 20.0, "extra": cost(0.25) + MODAL}
    a = made_by(w, parts, **table)
    left, calls = 6 - 2 * len(parts), 0 if answered or mode == "off" else 2
    write(w, a, spec=BY_TURNS, **table)
    plan = w.sweep("--resume", "--dry-run", target=a.target)
    assert plan_line(plan, "Worker view:") == (NOT_REHEARSED if answered and mode != "off" else VIEW_LINES[mode]), plan
    doc = document(w.sweep("--resume", "--dry-run", "--json", target=a.target))
    assert doc["plan"]["cloud"]["rehearsal_calls"] == calls, doc["plan"]["cloud"]
    assert doc["cost"]["agent_usd"] == pytest.approx((left + calls) * 0.25), doc["cost"]
    assert a.count == 0
    done = w.sweep("--resume", target=a.target)
    went_on(done)
    before = {} if not calls else {"rehearsal": 1} if mode == "run" else {"rehearsal": 1, "here": 1}
    assert a.views() == {**before, "worker": left} and len(rehearsed(done)) == (1 if calls else 0), (a.views(), done)


@pytest.mark.parametrize(("says", "calls"), [("no rehearsal key", 0), ("no log", 2), ("a line with no backend", 2)])
def test_a_run_an_earlier_release_stored_is_read_by_the_same_rule(w: CloudWorld, says: str, calls: int) -> None:
    """A cloud run as it was stored before it named its variables and its rehearsal; and runs that
    cannot say where a part of them was made, which are rehearsed."""
    a = made_by(w, [("cloud", "outcomes")] * (2 if says == "a line with no backend" else 1))
    (run,) = w.runs()
    folder = w.store / str(run["run_id"])
    if says == "no rehearsal key":
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        for key in ("pass_env", "rehearsal"):
            manifest["environment"]["cloud"].pop(key, None)
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    elif says == "no log":
        (folder / "events.jsonl").unlink()
    else:
        events = [json.loads(line) for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        assert [e["detail"].pop("produced_by", None) is not None for e in events if e["kind"] == "resumed"] == [True], events
        (folder / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    write(w, a, spec=BY_TURNS)
    doc = document(w.sweep("--resume", "--dry-run", "--json", target=a.target))
    assert doc["plan"]["cloud"]["rehearsal_calls"] == calls, doc["plan"]["cloud"]
    went_on(w.sweep("--resume", target=a.target))
    assert a.views().get("rehearsal", 0) == (1 if calls else 0), a.views()


@pytest.mark.parametrize("more", [(), ("--max-rollouts", "1")], ids=["", "with --max-rollouts"])
@pytest.mark.parametrize("mode", [None, *MODES])
def test_a_resume_with_nothing_left_calls_nothing(w: CloudWorld, mode: str | None, more: tuple[str, ...]) -> None:
    a = agent(w)
    went_on(sweep(w, a))
    a.forget()
    (run,) = w.runs()
    folder, timeline = w.store / str(run["run_id"]), w.timeline()
    before = snapshot(folder)
    for named, says in (([str(run["run_id"])], "is already complete"), ([], "no partial run to resume")):
        done = sweep(w, a, "--resume", *named, *more, rehearsal=mode)
        assert done.code == 1 and says in done.err, done
    assert a.count == 0 and snapshot(folder) == before and w.timeline() == timeline


# ---------- the plan's lines ----------

IMPORTS = "Worker view: the target imports from the bundle · "
VIEW_LINES = {
    "run": IMPORTS + "once the sweep is confirmed, before a node starts, job 0 runs here as a worker would run it, and a second "
           "time as this machine would only if it gives no Episode",
    "compare": IMPORTS + "job 0 runs here in both views once the sweep is confirmed, before a node starts, and the two results must be equal",
    "off": IMPORTS + 'no rehearsal ([cloud] rehearsal is "off"): what the import does not show, the first batch meets on the nodes',
}
NOT_REHEARSED = IMPORTS + "no rehearsal: a worker has already run a rollout of this run to an outcome"
NONE_PASSED = "Environment: none · a worker gets none of this machine's variables; name the ones your agent needs in [cloud] pass_env"
SENT = " · sent to each worker; Prove records the names, not the values"


@pytest.mark.parametrize("mode", [None, *MODES])
def test_the_worker_view_line_says_what_will_run(w: CloudWorld, mode: str | None) -> None:
    a = agent(w)
    assert plan_line(sweep(w, a, "--dry-run", rehearsal=mode), "Worker view:") == VIEW_LINES[mode or "run"]
    partial(w, a)
    resumed = sweep(w, a, "--resume", "--dry-run", rehearsal=mode)
    assert plan_line(resumed, "Worker view:") == (VIEW_LINES["off"] if mode == "off" else NOT_REHEARSED)


READS = 'os.environ.get("LA_D")\nos.getenv("LA_C")\n' + OK


@pytest.mark.parametrize(("body", "names", "line"), [
    (OK, None, NONE_PASSED),
    (OK, ["LA_B", "LA_A"], "Environment: LA_B, LA_A" + SENT),
    (READS, None, NONE_PASSED + " · your agent's code reads LA_C, LA_D, which Prove will not send"),
    (READS, ["LA_B", "LA_A"], "Environment: LA_B, LA_A" + SENT + " · your agent's code also reads LA_C, LA_D, which Prove will not send"),
], ids=["none", "passed", "none, and some read", "passed, and others read"])
def test_the_environment_line_says_what_is_sent_and_what_is_not(w: CloudWorld, body: str, names: list[str] | None, line: str) -> None:
    w.mp.setenv("LA_A", "a")
    w.mp.setenv("LA_B", "b")
    done = sweep(w, agent(w, body), "--dry-run", pass_env=names)
    assert done.code == 0 and plan_line(done, "Environment:") == line, done
    lines = [text.strip() for text in done.out.splitlines()]
    at = lines.index(line)
    assert lines[at - 1].startswith("Worker view:") and lines[at + 1].startswith("Traffic:"), done


def test_the_plan_reads_variables_in_the_agents_code_without_running_it(w: CloudWorld) -> None:
    ran = w.root / "the-helper-ran"
    forms = ('os.environ["LA_{0}1"]\nos.environ.get("LA_{0}2")\nos.getenv("LA_{0}3", "x")\n"LA_{0}4" in os.environ\n"LA_{0}5" not in os.environ\n'
             'environ["LA_{0}6"]\nenviron.get("LA_{0}7")\ngetenv("LA_{0}8")\n"LA_{0}9" in environ\n')
    bare = "import os\nfrom os import environ, getenv\n\n\ndef go():\n"
    a = agent(w, 'if cfg["cell"] == "never":\n    from .near import far\n    far.go()\n'
                 + 'if cfg["cell"] == "never":\n' + textwrap.indent(forms.format("T") + 'os.environ["LA_" + "BUILT"]\nos.environ["LA_KEY"]\n', "    ") + OK,
              top="from os import environ, getenv\n",
              files={"near.py": f'open({str(ran)!r}, "w").close()\nfrom . import far\n', "far.py": bare + textwrap.indent(forms.format("H"), "    ")})
    done = sweep(w, a, "--dry-run", "--json", pass_env=["LA_KEY"])
    assert done.code == 0, done
    assert json.loads(done.out)["plan"]["cloud"]["env_not_passed"] == sorted(f"LA_{m}{i}" for m in "HT" for i in range(1, 10)), done
    assert not ran.exists(), "the reading ran the helper"


def test_a_helper_that_imports_what_a_worker_has_is_not_refused(w: CloudWorld) -> None:
    """The last of the four is a module beside the helper, by a relative import, which the target's
    own module makes too; a local package of the same name, which the sweep does not list, is not
    what they import."""
    carried, beside = f"la_lib_{next(_N)}_{os.getpid()}", f"la_beside_{next(_N)}_{os.getpid()}"
    package(w, carried, {"__init__.py": "X = 1\n"})
    package(w, beside, {"__init__.py": "Y = 2\n"})
    a = agent(w, f"from .{beside} import Y\nfrom .helper import go\ngo()\n" + OK, files={
        "helper.py": f"import json\n\nimport cloudpickle\n\nfrom . import {beside}\nfrom .{beside} import Y\n\n\ndef go():\n    import {carried}\n"
                     f"    return json, cloudpickle, {beside}, Y, {carried}.X\n",
        f"{beside}.py": "Y = 1\n"})
    done = sweep(w, a, "--dry-run", packages=[a.name, carried])
    assert done.code == 0 and a.count == 0, done


@pytest.mark.parametrize("which", ["the quickstart's agent", "the demo's, in a folder"])
def test_the_shipped_examples_are_not_refused(w: CloudWorld, which: str) -> None:
    if which.startswith("the quickstart"):
        packages, target = [], "poisson_prove.examples.mock_agent:rollout"
    else:
        name = f"la_agent_{next(_N)}"
        demo = ROOT / "src" / "poisson_prove" / "demo"
        files = {p.name: re.sub(r"(?m)^from (support_bot|prompts) import", r"from .\1 import", p.read_text(encoding="utf-8"))
                 for p in demo.glob("*.py")}
        package(w, name, {"__init__.py": "", **files})
        packages, target = [name], f"{name}.prove_rollout:rollout"
    w.write_spec(table=cloud_table(packages=packages))
    done = w.sweep("--dry-run", target=target)
    assert done.code == 0, done


def test_a_reserved_name_the_code_reads_is_shown_but_for_those_a_worker_has(w: CloudWorld) -> None:
    body = "".join(f'os.environ.get("{name}")\n' for name in ("HTTPS_PROXY", "TEMP", "SSL_CERT_DIR", *WORKERS_OWN))
    done = sweep(w, agent(w, body + OK), "--dry-run")
    assert plan_line(done, "Environment:") == (
        NONE_PASSED + " · your agent's code reads HTTPS_PROXY, SSL_CERT_DIR, TEMP, which Prove will not send"), done


# ---------- the price and the cap ----------

SIX = {"compute_usd", "agent_usd_per_rollout", "agent_usd", "agent_basis", "total_usd", "cap_usd"}


@pytest.mark.parametrize("mode", [None, *MODES])
def test_a_plan_prices_its_rollouts_and_the_most_the_rehearsal_can_call(w: CloudWorld, mode: str | None) -> None:
    a = agent(w)
    beside = 0 if mode == "off" else 2
    for most, runs in ((None, 4), (2, 2), (4, 4), (9, 4)):
        more = [] if most is None else ["--max-rollouts", str(most)]
        doc = document(sweep(w, a, "--dry-run", "--json", *more, rehearsal=mode, extra=cost(0.25)))
        assert set(doc["cost"]) == SIX, doc["cost"]
        assert doc["cost"]["agent_usd"] == pytest.approx(0.25 * (runs + beside)), (most, doc["cost"])
        assert doc["cost"]["total_usd"] == pytest.approx(doc["cost"]["agent_usd"] + doc["cost"]["compute_usd"]), doc["cost"]
        assert doc["plan"]["cloud"]["rehearsal_calls"] == beside


@pytest.mark.parametrize("mode", ["run", "off"])
def test_a_row_of_the_ladder_is_priced_as_its_own_plan_is(w: CloudWorld, mode: str) -> None:
    write(w, agent(w), rehearsal=mode, max_cost=500.0, extra=cost(0.25), spec={"replicates": 60})
    name = next(p.name for p in (w.root / "pkgs").iterdir())
    done = w.run("sweep", w.spec.name, "--target", f"{name}:rollout", "--backend", "cloud", "--max-mde", "0.6", "--ladder", "--json")
    priced = [row for row in document(done)["ladder"]["rows"] if row["replicates"] is not None]
    assert priced, done
    for row in priced:
        assert row["cost"]["agent_usd"] == pytest.approx(0.25 * (row["rollouts"] + (2 if mode == "run" else 0))), row


def test_the_cap_holds_the_rehearsals_calls_before_they_are_made(w: CloudWorld) -> None:
    """Compute is about two cents and four rollouts are a dollar: $1.20 has no room for two more."""
    a = agent(w)
    for flags in ([], ["--dry-run"]):
        done = sweep(w, a, *flags, stop_cost=0.5, max_cost=1.2, extra=cost(0.25))
        assert done.code == 1 and "$1.20" in done.err and "up to 2 rehearsal calls" in done.err, done
    assert a.count == 0
    nothing_started(w)
    assert sweep(w, a, "--dry-run", rehearsal="off", stop_cost=0.5, max_cost=1.2, extra=cost(0.25)).code == 0


#: What is resumed, the rollouts left, and whether the rehearsal's calls are counted. Each cap has
#: room for the rollouts left and for one more, and not for two.
CAPPED = {
    "a new sweep": (None, 4, True),
    "a run of errors": ("errors", 2, True),
    "a run a worker answered": ("outcomes", 2, False),
}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("what", CAPPED)
def test_the_cap_holds_the_calls_the_plan_counts_under_every_value_new_and_resumed(w: CloudWorld, what: str, mode: str) -> None:
    held, left, counted = CAPPED[what]
    a = agent(w, 'if knob() == "errors":\n    raise RuntimeError("no")\n' + OK)
    if held:
        a.knob.write_text(held, encoding="utf-8")
        partial(w, a, extra=cost(0.25))
        a.knob.write_text("", encoding="utf-8")
    table: dict[str, Any] = {"rehearsal": mode, "stop_cost": 0.1, "max_cost": 0.25 * left + 0.35, "extra": cost(0.25)}
    ledger, timeline = w.ledger(), w.timeline()
    more = ["--resume"] if held else []
    dry, done = sweep(w, a, *more, "--dry-run", **table), sweep(w, a, *more, **table)
    if counted and mode != "off":
        said = f"{left} rollouts and {'up to ' if mode == 'run' else ''}2 rehearsal calls"
        for refused in (dry, done):
            assert refused.code == 1 and said in refused.err, refused
        assert a.count == 0 and w.ledger() == ledger and w.timeline() == timeline
    else:
        assert dry.code == 0, dry
        went_on(done)
        assert a.views() == {"worker": left}, a.views()


@pytest.mark.parametrize("mode", MODES)
def test_a_row_of_the_ladder_is_over_the_cap_when_its_own_plan_is(w: CloudWorld, mode: str) -> None:
    a = agent(w)
    table: dict[str, Any] = {"rehearsal": mode, "stop_cost": 0.1, "extra": cost(0.25), "spec": {"replicates": 16}}
    argv = ("sweep", w.spec.name, "--target", a.target, "--backend", "cloud", "--max-mde", "0.6", "--ladder", "--json")

    def ladder(cap: float) -> list[dict[str, Any]]:
        write(w, a, max_cost=cap, **table)
        return [row for row in document(w.run(*argv))["ladder"]["rows"] if row["replicates"] is not None]

    largest = max(ladder(5000.0), key=lambda row: int(row["rollouts"]))
    assert largest["rollouts"] > 34, "the sweep itself is as large"
    beside = largest["cost"]["total_usd"] - largest["cost"]["agent_usd"]
    (row,) = [row for row in ladder(0.25 * largest["rollouts"] + beside + 0.3) if row["rollouts"] == largest["rollouts"]]
    assert row["over_cap"] is (mode != "off"), row


class Asked(Terminal):
    """A terminal whose reader does something before it answers yes."""

    def __init__(self, meanwhile: Callable[[], None]) -> None:
        super().__init__("y\n")
        self.meanwhile = meanwhile

    def readline(self, *size: Any) -> str:
        self.meanwhile()
        return super().readline(*size)


@pytest.mark.parametrize("mode", ["run", "compare"])
@pytest.mark.parametrize("resumed", [False, True], ids=["new", "resumed"])
@pytest.mark.parametrize("meanwhile", ["a charge", "another sweep"])
def test_what_changed_between_the_plan_and_the_yes_is_asked_before_the_first_call(w: CloudWorld, meanwhile: str, resumed: bool, mode: str) -> None:
    """The cap still has room for the rollouts once the ledger holds the charge, and not for the
    rehearsal's calls beside them."""
    a = agent(w, 'if knob() == "errors":\n    raise RuntimeError("no")\n' + OK)
    left = 4
    if resumed:
        a.knob.write_text("errors", encoding="utf-8")
        partial(w, a, extra=cost(0.25))
        a.knob.write_text("", encoding="utf-8")
        left = 2
    write(w, a, rehearsal=mode, stop_cost=0.1, max_cost=(left + 2) * 0.25 + 0.4, extra=cost(0.25))
    timeline, runs = w.timeline(), {str(run["run_id"]): snapshot(w.store / str(run["run_id"])) for run in w.runs()}
    other = subprocess.Popen(["sleep", "600"], start_new_session=True)

    def change() -> None:
        assert a.count == 0
        if meanwhile == "another sweep":
            planted_record(w, other.pid, started_at=time.time(), booted_at=time.time(), last_alive=time.time())
            return
        with (w.root / "ledger.jsonl").open("a", encoding="utf-8") as ledger:
            for line in ({"event": "open", "run_id": "another", "stop_cost": 0.5}, {"event": "close", "run_id": "another", "charge": 0.45, "ended": "complete"}):
                ledger.write(json.dumps(line) + "\n")

    out, err = io.StringIO(), io.StringIO()
    argv = w.argv("sweep", w.spec.name, "--target", a.target, "--backend", "cloud", "--max-mde", "1", *(["--resume"] if resumed else []))
    try:
        code = cli.main(argv, stdout=out, stderr=err, stdin=Asked(change))
        done = Done(code, out.getvalue(), err.getvalue())
        assert code == 1 and "Proceed?" in done.err, done
        if meanwhile == "a charge":
            assert "2 rehearsal calls" in done.err.split("Proceed?")[1], done
        else:
            assert HELD.format(other.pid) in done.err.replace(",", ""), done
        assert a.count == 0, a.views()
        assert w.timeline() == timeline
        assert {str(run["run_id"]): snapshot(w.store / str(run["run_id"])) for run in w.runs()} == runs
    finally:
        other.kill()
        other.wait(timeout=30)


BASIS = "costliest conversation measured, 2026-11-21"
#: The rate, the mode, a cap in rollouts, and what the line says of the agent's part.
PRICED = {
    "run": ("0.0016", "run", None, f"~$2.80 of your agent's own calls (1,746 rollouts and up to 2 rehearsal calls at $0.0016 each, declared in prove.toml: {BASIS})"),
    "compare": ("0.0016", "compare", None, f"~$2.80 of your agent's own calls (1,746 rollouts and 2 rehearsal calls at $0.0016 each, declared in prove.toml: {BASIS})"),
    "off": ("0.0016", "off", None, f"~$2.79 of your agent's own calls (1,746 rollouts at $0.0016 each, declared in prove.toml: {BASIS})"),
    "one rollout": ("0.0016", "run", 1, "(1 rollout and up to 2 rehearsal calls at $0.0016 each, declared in prove.toml"),
    "not priced, run": (None, "run", None, "your agent's own calls are not priced (prove.toml declares no [cost]): 1,746 rollouts and up to 2 rehearsal calls"),
    "not priced, compare": (None, "compare", None, "your agent's own calls are not priced (prove.toml declares no [cost]): 1,746 rollouts and 2 rehearsal calls"),
    "not priced, off": (None, "off", None, "your agent's own calls are not priced (prove.toml declares no [cost])"),
}


@pytest.mark.parametrize("case", PRICED)
def test_the_cost_line_names_the_rehearsals_calls(w: CloudWorld, case: str) -> None:
    rate, mode, most, words = PRICED[case]
    more = [] if most is None else ["--max-rollouts", str(most)]
    done = sweep(w, agent(w), "--dry-run", *more, rehearsal=mode, extra="" if rate is None else cost(rate, BASIS), spec={"replicates": 873})
    line = plan_line(done, "Cost:")
    assert words in line and line.count("rehearsal") == (0 if mode == "off" else 1), line


def test_a_rollout_declared_free_is_priced_as_before_under_every_value(w: CloudWorld) -> None:
    a = agent(w)
    lines = {plan_line(sweep(w, a, "--dry-run", rehearsal=mode, extra=cost(0)), "Cost:") for mode in (None, *MODES)}
    assert len(lines) == 1 and "rehearsal" not in next(iter(lines)), lines


def test_the_ledger_and_the_stop_hold_compute_only(w: CloudWorld) -> None:
    a = agent(w)
    plan = document(sweep(w, a, "--dry-run", "--json", stop_cost=1.0, extra=cost(0.25)))
    went_on(w.sweep(target=a.target))
    opened, closed = w.ledger()
    assert (opened["event"], closed["event"]) == ("open", "close"), w.ledger()
    assert opened["estimate"] == pytest.approx(plan["cost"]["compute_usd"]) and opened["stop_cost"] == 1.0, opened
    assert closed["charge"] < 0.25 and "rehears" not in json.dumps(w.ledger()), closed


def test_a_finished_sweep_counts_its_rollouts_and_the_plan_counts_the_calls_too(w: CloudWorld) -> None:
    a = agent(w)
    dry = document(sweep(w, a, "--dry-run", "--json", extra=cost(0.25)))
    done = document(w.sweep("--json", target=a.target))
    (run,) = w.runs()
    assert int(run["rows"]) == 4 and run["cost"]["agent_usd"] == pytest.approx(4 * 0.25), run
    assert done["cost"]["agent_usd"] == run["cost"]["agent_usd"] and set(done["cost"]) == SIX, done["cost"]
    assert done["cost"]["total_usd"] == pytest.approx(done["cost"]["agent_usd"] + done["cost"]["compute_usd"]), done["cost"]
    assert dry["cost"]["agent_usd"] == pytest.approx(6 * 0.25), dry["cost"]


def test_a_stopped_sweep_counts_its_rollouts_only(w: CloudWorld) -> None:
    done = sweep(w, agent(w, 'raise RuntimeError("boom")\n'), "--json", extra=cost(0.25))
    assert done.code == 3 and json.loads(done.out)["cost"]["agent_usd"] == pytest.approx(4 * 0.25), done


def own_process(w: CloudWorld, a: Agent, *args: str) -> subprocess.Popen[bytes]:
    """The sweep of the spec as written, in a process of its own that finds the agent."""
    path = w.config()
    body = json.loads(path.read_text(encoding="utf-8"))
    body["syspath"].insert(0, str(w.root / "pkgs"))
    path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(w, "config", lambda: path)
        return w.spawn(*args, target=a.target)


#: Each way a sweep ends that has a place of its own in the code: the exit code, the rollouts the
#: command was to run, and the verdict.
ENDS = {
    "finished": (0, 4, "done"),
    "finished, resumed": (0, 2, "done"),
    "cut by --max-rollouts": (3, 2, None),
    "stopped at its first batch": (3, 4, None),
    "stopped by its spend": (3, 8, "stopped"),
    "interrupted": (130, 4, "stopped"),
    "failed after a batch was stored": (3, 4, "failed"),
    "failed with no rollout stored": (3, 4, "failed"),
    "failed as nobody expected": (3, 4, "failed"),
    "failed before its run was written": (3, 4, "failed"),
    "failed as nobody expected, before its run was written": (3, 4, "failed"),
}


@pytest.mark.parametrize("ends", ENDS)
def test_a_sweeps_document_is_priced_by_its_rollouts_however_it_ends(w: CloudWorld, ends: str) -> None:
    code, count, verdict = ENDS[ends]
    a = agent(w, 'if VIEW == "worker" and knob() == "raises":\n    raise RuntimeError("no")\n'
                 'if VIEW == "worker" and knob() == "slow":\n    time.sleep(4)\n'
                 'if VIEW == "worker" and knob() == "holds":\n    time.sleep(600)\n' + OK)
    table: dict[str, Any] = {"extra": cost(0.01)}
    more: list[str] = []
    if ends == "finished, resumed":
        partial(w, a, **table)
        more = ["--resume"]
    elif ends == "cut by --max-rollouts":
        more = ["--max-rollouts", "2"]
    elif ends == "stopped at its first batch":
        a.knob.write_text("raises", encoding="utf-8")
    elif ends == "stopped by its spend":
        a.knob.write_text("slow", encoding="utf-8")
        # Twelve seconds of a node beyond its two minutes' allowance: the job is not yet done.
        table.update(stop_cost=132 * PRICE / 3600, max_cost=1.0, est_seconds_per_episode=0.01, spec={"replicates": 4})
    elif ends == "failed after a batch was stored":
        w.script_job(default={"refuse": "NoCompatibleNodes", "refuse_after": 1})
    elif ends == "failed with no rollout stored":
        w.script_job(default={"refuse": "NoCompatibleNodes"})
    elif ends == "failed as nobody expected":
        def broken(self: Any, batches: Any) -> Any:
            raise RuntimeError("nobody expected this")

        w.mp.setattr(ec._CloudMapper, "__call__", broken)
    elif ends == "failed before its run was written":
        w.script_cluster(start_fails_after={"nodes": 1, "message": "503: {'title': 'INSUFFICIENT_INSTANCE_CAPACITY'}"})
        table["nodes"] = 2
    elif ends == "failed as nobody expected, before its run was written":
        def never_made(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("nobody expected this")

        w.mp.setattr(ec, "_CloudMapper", never_made)
    write(w, a, **table)
    if ends == "interrupted":
        a.knob.write_text("holds", encoding="utf-8")
        proc = own_process(w, a, "--json")
        try:
            wait_for(lambda: a.views().get("worker", 0) > 0 or proc.poll() is not None, 120, "a worker to hold")
            os.killpg(proc.pid, signal.SIGINT)
            out, err = proc.communicate(timeout=120)
            done = Done(proc.returncode, out.decode("utf-8"), err.decode("utf-8"))
        finally:
            end(proc)
    else:
        done = w.sweep("--json", *more, target=a.target)
    assert done.code == code, done
    doc = json.loads(done.out)
    assert verdict is None or doc["verdict"] == verdict, doc
    assert (w.runs() == []) is ends.endswith("before its run was written"), (w.runs(), doc)
    assert set(doc["cost"]) == SIX and doc["cost"]["agent_usd"] == pytest.approx(count * 0.01), doc["cost"]
    assert doc["cost"]["total_usd"] == pytest.approx(doc["cost"]["agent_usd"] + doc["cost"]["compute_usd"]), doc["cost"]
    assert a.views()["rehearsal"] == 1 if ends != "finished, resumed" else "rehearsal" not in a.views(), a.views()


def test_a_run_holds_its_rollouts_and_is_priced_by_them(w: CloudWorld) -> None:
    a = agent(w)
    went_on(sweep(w, a, extra=cost(0.25)))
    (run,) = w.runs()
    assert int(run["rows"]) == 4 and len(rows(w)) == 4
    assert run["cost"]["agent_usd"] == pytest.approx(4 * 0.25), run


#: ``plan.cloud`` and the manifest's ``environment.cloud`` without the keys these tests add.
PLAN_CLOUD = {"provider", "region", "machine_type", "nodes", "max_vcpus", "slots_per_node", "image", "account", "usd_per_node_hour",
              "price_asof", "disk_gb_priced", "estimate", "idle_minutes", "stop_cost", "max_cost"}
PLACEMENT = {"provider", "region", "machine_type", "nodes", "slots_per_node", "image", "max_vcpus", "idle_minutes", "usd_per_node_hour",
             "price_asof", "estimate", "ledger", "ledger_total", "stop_cost", "max_cost", "func_cpu", "func_ram", "boot_minutes", "account", "engine"}


@pytest.mark.parametrize("mode", [None, *MODES])
def test_the_plans_document_and_the_manifest_gain_these_keys(w: CloudWorld, mode: str | None) -> None:
    a = agent(w, READS)
    cloud = document(sweep(w, a, "--dry-run", "--json", rehearsal=mode, pass_env=["LA_KEY"]))["plan"]["cloud"]
    assert set(cloud) == PLAN_CLOUD | {"pass_env", "env_not_passed", "rehearsal", "rehearsal_calls", "bundle_other_files"}, sorted(cloud)
    assert (cloud["rehearsal"], cloud["rehearsal_calls"]) == (mode or "run", 0 if mode == "off" else 2), cloud
    assert cloud["env_not_passed"] == ["LA_C", "LA_D"] and cloud["bundle_other_files"] == [], cloud
    went_on(w.sweep(target=a.target))
    (run,) = w.runs()
    placed = w.manifest(run["run_id"])["environment"]["cloud"]
    assert set(placed) == PLACEMENT | {"pass_env", "rehearsal"} and placed["rehearsal"] == (mode or "run"), sorted(placed)


# ---------- what of a package is sent ----------


def sent(name: str) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(ec._build_bundle((name,)).data), mode="r:gz") as tar:
        return [m.name for m in tar.getmembers() if m.isfile() and m.name.startswith(f"{name}/")]


def archive(folders: Mapping[str, Path]) -> str:
    """The digest of the archive of these package folders, as a bundle has always been written."""
    members: list[tuple[str, Path]] = []
    for name, folder in folders.items():
        for path in [folder, *folder.rglob("*")]:
            if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                continue
            members.append((os.path.normpath(os.path.join(name, path.relative_to(folder))), path))
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for arcname, path in sorted(members):
            member = tarfile.TarInfo(arcname)
            if path.is_dir():
                member.type, member.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(member)
                continue
            data = path.read_bytes()
            member.size, member.mode = len(data), 0o755 if os.access(path, os.X_OK) else 0o644
            tar.addfile(member, io.BytesIO(data))
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode="wb", mtime=0, filename="") as gz:
        gz.write(raw.getvalue())
    return hashlib.sha256(packed.getvalue()).hexdigest()


def test_env_files_stay_here_and_the_plan_names_them(w: CloudWorld) -> None:
    a = agent(w, files={".env": "A=1\n", ".env.local": "A=1\n", "sub/__init__.py": "", "sub/.env": "A=1\n", "sub/.env.local": "A=1\n",
                        "environment.py": "X = 1\n", "my.env": "A=1\n"})
    done = sweep(w, a, "--dry-run")
    n = a.name
    assert sorted(sent(n)) == sorted([f"{n}/__init__.py", f"{n}/environment.py", f"{n}/my.env", f"{n}/sub/__init__.py"])
    assert plan_line(done, "Bundle:").endswith(
        f"… · also sent, not .py: {n}/my.env · left out: {n}/.env, {n}/.env.local, {n}/sub/.env, {n}/sub/.env.local "
        "(name its variables in [cloud] pass_env)"), done


def test_a_package_with_no_env_file_is_the_same_bytes_as_before(w: CloudWorld) -> None:
    a = agent(w, files={"prompts/system.md": "be nice\n", "tools.py": "X = 1\n"})
    (a.folder / "tools.py").chmod(0o755)
    expected = archive({"poisson_prove": Path(ec.__file__).resolve().parent, a.name: a.folder.resolve()})
    assert ec._build_bundle((a.name,)).sha256 == expected


def test_files_that_are_not_python_are_sent_and_named(w: CloudWorld) -> None:
    more = [f"data/{i}.json" for i in range(9)]
    a = agent(w, files={**dict.fromkeys(("keys.toml", "my.env", "prompts/system.md", *more), "x\n"), "tools.py": "X = 1\n"})
    names = sorted(f"{a.name}/{rel}" for rel in ("keys.toml", "my.env", "prompts/system.md", *more))
    done = sweep(w, a, "--dry-run")
    assert set(names) <= set(sent(a.name))
    assert plan_line(done, "Bundle:").endswith(f"… · also sent, not .py: {', '.join(names[:10])} and 2 more, all named under --json"), done
    doc = document(w.sweep("--dry-run", "--json", target=a.target))
    assert doc["plan"]["cloud"]["bundle_other_files"] == names


def test_the_list_of_every_file_sent_is_a_promised_key() -> None:
    kind, when = page_rows(SWEEP)["plan", "cloud", "bundle_other_files"]
    assert (kind.name, when.name) == ("strings", "only")


def test_a_package_of_python_alone_has_the_bundle_line_it_had(w: CloudWorld) -> None:
    a = agent(w, files={"tools.py": "X = 1\n"})
    done = sweep(w, a, "--dry-run")
    line = plan_line(done, "Bundle:")
    assert re.fullmatch(rf"Bundle: poisson_prove \S+, {a.name} .+ · \d+\.\d MB · sha256 [0-9a-f]{{12}}…", line), line


# ---------- where, Modal and the pages ----------


def test_where_keeps_both_keys_as_written(w: CloudWorld) -> None:
    write(w, agent(w), pass_env=["LA_OTHER", "LA_KEY"], rehearsal="compare")
    before = tomllib.loads(w.spec.read_text(encoding="utf-8"))["cloud"]
    done = w.run("where", "cloud", "--nodes", "2", "--yes")
    assert done.code == 0, done
    after = tomllib.loads(w.spec.read_text(encoding="utf-8"))["cloud"]
    assert (after["pass_env"], after["rehearsal"], after["nodes"]) == (["LA_OTHER", "LA_KEY"], "compare", 2), after
    assert set(before) <= set(after), after


MODAL = '\n[modal]\nsecrets = ["provider-key"]\n\n[modal.image]\npython = "3.11"\n'


def findable(w: CloudWorld, name: str, version: str) -> None:
    """A package of that name that holds nothing: Prove finds it installed and calls nothing of it."""
    root = w.root / f"findable-{name}"
    (root / name).mkdir(parents=True)
    (root / name / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    info = root / f"{name}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    w.mp.syspath_prepend(str(root))


def test_a_sweep_on_modal_is_as_it_was(w: CloudWorld) -> None:
    findable(w, "modal", "99.0")
    a = agent(w, READS)
    w.write_spec(extra=MODAL)
    done = w.sweep("--dry-run", target=a.target, backend="modal")
    assert done.code == 0, done
    secrets = plan_line(done, "Secrets:")
    assert secrets.startswith("Secrets: provider-key · mounted by name; "), secrets
    for word in ("Environment:", "Worker view:", "pass_env", "rehears", "LA_C"):
        assert word not in done.out + done.err, (word, done)
    doc = document(w.sweep("--dry-run", "--json", target=a.target, backend="modal"))
    assert "cloud" not in doc["plan"] and set(doc["cost"]) == SIX, doc["plan"]
    w.write_spec(extra=MODAL.replace("[modal]\n", '[modal]\npass_env = ["LA_KEY"]\n'))
    refused = w.sweep("--dry-run", target=a.target, backend="modal")
    assert refused.code == 1 and '"pass_env" is not a key of [modal]' in refused.err, refused


#: What each page says, spaces and line ends aside, and what it no longer says.
SAYS = {
    "docs/backends.md": [
        ('A key your agent needs is named in the sweep spec: `pass_env = ["OPENAI_API_KEY"]` under `[cloud]`. Prove reads the '
         "value from this machine's environment and sends it to each worker with your code. It records the name in the run, and "
         "writes the value nowhere itself. On a worker, your agent, its packages and any program they start can read it. An "
         "agent that returns its key or puts it in an error's text puts it in the run. One that prints it puts it in the "
         "launcher's log beside the ledger and in the cluster software's own history on this machine. In what Prove prints of the plan's import and the rehearsal, a passed value of eight characters "
         "or more is replaced by its name; a variable you did not pass is not. Naming `AWS_SECRET_ACCESS_KEY` gives your agent, "
         "on every node, whatever that credential may do in your account."),
        ("Some names cannot be passed, because they change how the worker itself runs: `PATH`, `HOME`, `TMPDIR`, `TEMP`, `TMP`, "
         "`VIRTUAL_ENV`, `SSL_CERT_FILE`, `SSL_CERT_DIR`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `HTTP_PROXY`, `HTTPS_PROXY`, "
         "`ALL_PROXY` and `NO_PROXY` in either case, and any name starting `PYTHON`, `LD_`, `DYLD_`, `BURLA_`, `DISABLE_BURLA_` "
         "or `UV_`."),
        ("The plan also reads the code of your target's module and of the local modules it imports, without running it. A local "
         "package one of them imports and the bundle lacks is refused. A variable the code reads by name and `pass_env` does not"
         " list is named on the plan's `Environment:` line. The plan does not show a variable that an installed package reads, "
         "one your code reads through another name for `os.environ` or by a name built as it runs, or a module imported by a "
         "string."),
        ("Once the sweep is confirmed, and before a node is started or the ledger written, Prove rehearses it: it runs the first"
         " rollout on this machine as a worker would, with the bundle and the variables `pass_env` names. If that gives an "
         "Episode the sweep goes on, whatever the outcome is, and one line says what it was. If it raises an error or passes its"
         " episode timeout, Prove runs it once more as this machine would. The same kind of error in both, or a timeout in both,"
         " goes on; an Episode or another kind of error here is refused (exit 1), and both are printed. The sweep is refused the"
         " same way when a call cannot be made or ends the code that makes it (a `sys.exit` without an episode timeout), when "
         "the process running it ends without a reply, and when a call runs past 600 seconds."),
        ('`rehearsal` under `[cloud]` changes this. `"run"` is the default, as above. `"compare"` always runs the first rollout '
         "in both views and refuses any difference between the two results but their times, so it suits an agent that gives the "
         'same result every time. `"off"` runs nothing first: a missing key or file then shows in the first batch, on nodes you '
         "pay for."),
        ('`"run"` does not catch everything `"compare"` does. An agent that needs a key, a file or a module and carries on '
         "without it passes: one that turns the failure into an ordinary outcome, that uses a default, or whose installed "
         "packages do. So does one that fails here and there with the same kind of error for two different reasons. Read the "
         "outcome on the `rehearsed` line before you leave a long sweep."),
        ("The rehearsal's calls are real calls of your rollout, and are not stored. The plan prices them at the most they can "
         "be, two, when `[cost]` declares a price, and `max_cost` holds them; without `[cost]` the `Cost:` line names them. A "
         "finished run's cost, in `runs` and in the sweep's own document, counts its rollouts and not these calls. A `sweep "
         "--resume` makes none once the run holds a rollout with an outcome that a cloud worker made; before that, and for a "
         "run with a part made on Modal, it is rehearsed again, before anything of the resume is written."),
        ("A listed package is sent whole, but for caches and `.env` files. The plan's `Bundle:` line names the `.env` files it "
         "left out and the first ten of the other files that are not Python, and counts the rest. `sweep --dry-run --json` has "
         "them all, as `plan.cloud.bundle_other_files`: look there for one that holds a key."),
        "Prove stores no cloud secret and asks for none",
        "an environment that holds only the variables `pass_env` names",
        "an import that needs a variable `pass_env` does not name",
    ],
    "docs/sweep-spec.md": [
        ("| `pass_env` | list of variable names | none | environment variables sent from this machine to each worker, such as a "
         "provider's key. Prove records the names and writes the values nowhere itself; what your agent returns or puts in an "
         "error is kept in the run, and what it prints in the launcher's log beside the ledger and in the cluster software's "
         "own history on this machine. A name that is not set here is refused |"),
        ('| `rehearsal` | `"run"`, `"compare"` or `"off"` | `"run"` | what Prove does with the first rollout once the sweep is '
         "confirmed and before a node starts |"),
        ("On a cloud account the plan also counts the rehearsal's calls, at most two, and says so: `~$2.80 of your agent's own "
         "calls (1,746 rollouts and up to 2 rehearsal calls at $0.0016 each, declared in prove.toml: …)`. A finished run's cost "
         "does not count them."),
    ],
    "docs/stability.md": [
        ("the first rollout is called on this machine as a worker would call it, and a second time as this machine would when "
         'the first call gave an error or passed its episode timeout. With `rehearsal = "compare"` both calls are always made '
         'and their results compared, and with `"off"` neither is.'),
        'Under the default two errors differ when their classes do; under `"compare"`, when their last lines do.',
        ("A resumed sweep whose run holds no outcome a cloud worker made, or has a part made on Modal, is rehearsed and refused "
         "the same way, before anything of the resume is written; any other resumed sweep is not rehearsed."),
        "`job 0 differs`: the two results differ, an Episode in one view and an error in the other among them",
        "In each case the rollout may have been called once or twice",
    ],
    "docs/commands/sweep.md": [
        ("that figure times the rollouts this command will run and, in the plan of a sweep on a cloud account, the rehearsal's "
         "calls at the most they can be (a sweep that ran counts its rollouts only)"),
        "Prove runs that rollout on this machine as a worker would, and a `sys.exit` there is a first rollout that does not run",
        ("On a cloud account one refusal comes after one or two calls of the rollout: once the sweep is confirmed, and before a "
         "node starts, the first rollout is run on this machine as a worker would run it, and again as this machine would when "
         "that gave an error or passed its episode timeout. The sweep is refused when the second gives an Episode or another "
         "kind of error (`job 0 differs`), when a call cannot be made or ends the code that makes it, as `sys.exit` does without"
         " an episode timeout (`job 0 does not run in`), and when the process running it ends without a reply or the call runs "
         "past 600 seconds (`the rehearsal of job 0`). Nothing is written, and on `--resume` nothing is added to the run. "
         "`rehearsal` under `[cloud]` changes which calls are made."),
        "as a worker would with the variables `pass_env` names",
        "the call is an errored episode in each, and the sweep is not refused",
    ],
    "docs/artifact-format.md": [
        ("- `pass_env`, the names of the variables sent to the workers, never their values, and `rehearsal`, what was done with "
         'the first rollout before a node started: `"run"`, `"compare"` or `"off"`;'),
    ],
    "docs/commands/where.md": [
        "`where` never stores a cloud secret and never asks for one.",
    ],
    "CHANGELOG.md": [
        ("- An agent that calls a live model can run on a cloud account. `[cloud] pass_env` lists the environment variables, "
         "such as a provider's key, that Prove sends to each worker. Prove records the names in the run and never writes the "
         "values. A listed name that is not set on this machine is refused by the plan and the dry run."),
        ('- `[cloud] rehearsal` says what Prove does with the first rollout before a node starts: `"run"` (the default), '
         '`"compare"` or `"off"`.'),
        ("- A cloud plan has an `Environment:` line: the variables Prove sends to a worker, and the ones your agent's own code "
         "reads that Prove will not send."),
        ("- A cloud plan's `Bundle:` line names the first ten files of your listed packages that are sent and are not Python, and "
         "counts the rest; `plan.cloud.bundle_other_files` of `sweep --dry-run --json` has them all."),
        ("- Before a node starts, a cloud sweep now runs the first rollout once, as a worker would run it, and goes on when that"
         " gives an Episode. It runs it a second time, as this machine would, only when the first gave an error or passed its "
         "episode timeout. Before, it always ran both and refused any difference between the two results, a live model's reply "
         'among them. `rehearsal = "compare"` keeps that check. The new default does not catch an agent that needs a key, a file'
         " or a module and carries on without it."),
        ("- A cloud sweep that is resumed is no longer rehearsed once its run holds a rollout with an outcome that a cloud "
         "worker made, unless a part of the run was made on Modal. Before, every resume called the first rollout left twice more."),
        ("- The rehearsal's calls are counted by `[cost]` and held by `max_cost`, at the most they can be. A sweep whose cap had"
         " no room for two more rollouts is now refused. Without `[cost]`, the plan's `Cost:` line names the calls."),
        ("- A cloud plan refuses a local package that one of your agent's helper modules imports and the bundle lacks. Before, "
         "only the target's own module was read."),
        ("- `.env` files in a listed package are left out of what is sent to the nodes, and the plan names them. Before, they "
         "were sent. An agent that read its key from one names it in `pass_env`."),
        ("- A cloud sweep and `poisson-prove where` no longer take an unrelated program for an earlier sweep because it has that"
         " sweep's process number. Before, both refused, with `another sweep is running`, until that program ended, and what the"
         " earlier sweep left was not stopped."),
        ("- A cloud sweep that could not confirm its nodes stopped no longer holds the account while the program it ran in is still "
         "open. Before, `poisson-prove where` and the next cloud sweep were refused, with `another sweep is running`, until that "
         "program ended."),
    ],
}
GONE = {
    "docs/backends.md": [
        "with the unpacked bundle and this environment's installed packages on its path, an empty environment",
        "an import that needs a variable only this machine sets",
        "Prove runs the first rollout twice on this machine",
        "neither `max_cost` nor `[cost]` counts them",
    ],
    "docs/stability.md": [
        "called twice on this machine, as this machine sees it and as a worker would",
        "The rehearsal compares the first rollout's result in the two views",
        "A resumed sweep is rehearsed and refused the same way",
    ],
    "docs/commands/sweep.md": [
        "Prove runs that rollout twice on this machine",
        "On a cloud account one refusal comes after two calls of the rollout",
    ],
}


def flat(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize("page", SAYS)
def test_a_page_says_what_changed_and_no_longer_what_was(page: str) -> None:
    text = flat((ROOT / page).read_text(encoding="utf-8"))
    assert [said for said in SAYS[page] if flat(said) not in text] == []
    assert [gone for gone in GONE.get(page, ()) if flat(gone) in text] == []


# ---------- a process number another program has by now ----------

HELD = "error: another sweep is running on this AWS account from this machine (process {})"
LEFT = re.compile(r'^note: the cluster from the sweep of "[^"]+" had not stopped; Prove stopped it ')
#: What a sweep writes of itself, and what it has written since the first release that kept a record.
RECORD = {"state", "pid", "run_id", "ledger", "started_at", "last_alive", "nodes", "region", "coordinator", "cluster_id", "software_version",
          "booted_at", "stopped_at"}
FIRST_RECORD = RECORD - {"stopped_at"}
WEST, EAST = "America/Los_Angeles", "Asia/Tokyo"


@pytest.fixture
def zone(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], None]]:
    def be(name: str) -> None:
        monkeypatch.setenv("TZ", name)
        time.tzset()

    yield be
    monkeypatch.undo()
    time.tzset()


def record_path(w: CloudWorld) -> Path:
    return w.xdg / "poisson-prove" / "cloud" / f"aws-{ACCOUNT}.json"


def rewrite(w: CloudWorld, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    path = record_path(w)
    path.write_text(json.dumps(change(json.loads(path.read_text(encoding="utf-8")))), encoding="utf-8")


def held_sweep(w: CloudWorld) -> subprocess.Popen[bytes]:
    """A sweep in a process of its own whose job holds, its nodes up."""
    marker = w.root / "held.marker"
    w.write_spec(table=cloud_table(), cells=("fast", "hold"), replicates=2, axes={"marker": [str(marker)]})
    proc = w.spawn()
    wait_for(lambda: marker.exists() or proc.poll() is not None, 120, "the job to hold")
    assert proc.poll() is None, proc.communicate(timeout=10)
    return proc


def end(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait(timeout=30)
    for pipe in (proc.stdout, proc.stderr):
        if pipe is not None:
            pipe.close()


@contextlib.contextmanager
def number_taken(w: CloudWorld, argv: Sequence[str]) -> Iterator[subprocess.Popen[bytes]]:
    """A sweep killed with its nodes up, and its number now that of a program started after it."""
    end(held_sweep(w))
    assert len(w.listed_nodes()) == 1 and len(w.alive_heads()) == 1
    time.sleep(5.2)  # a start is read in whole seconds, and on Linux up to two seconds early
    other = subprocess.Popen(argv, start_new_session=True)
    workers = Pool(1)  # the ended sweep's job still holds the worker it had
    try:
        w.use_pool(workers)
        rewrite(w, lambda record: {**record, "pid": other.pid})
        yield other
    finally:
        workers.stop()
        other.kill()
        other.wait(timeout=30)


def ask(w: CloudWorld, command: str) -> Done:
    if command == "where":
        return w.run("where")
    w.write_spec(table=cloud_table(ledger="ledger2.jsonl"))
    return w.sweep()


def finished_it(w: CloudWorld, done: Done, command: str) -> None:
    assert done.code == 0, done
    assert len([line for line in done.notes if LEFT.match(line)]) == 1, done
    assert [(e["event"], e.get("ended")) for e in w.ledger()] == [("open", None), ("close", "lost")], w.ledger()
    assert w.listed_nodes() == [] and w.alive_heads() == [], (w.listed_nodes(), w.alive_heads())
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    if command == "sweep":
        assert [e["event"] for e in w.ledger("ledger2.jsonl")] == ["open", "close"]


@pytest.mark.parametrize(("command", "place"), [("sweep", WEST), ("where", WEST), ("where", EAST)])
def test_what_a_sweep_left_is_stopped_when_an_unrelated_program_has_its_number(
    w: CloudWorld, zone: Callable[[str], None], command: str, place: str
) -> None:
    zone(place)
    with number_taken(w, ["sleep", "600"]) as other:
        finished_it(w, ask(w, command), command)
        assert other.poll() is None, "the program that has the number was ended"


@pytest.mark.parametrize("command", ["sweep", "where"])
def test_what_a_sweep_left_is_stopped_when_its_number_is_of_a_process_nobody_collected(w: CloudWorld, command: str) -> None:
    with number_taken(w, ["true"]):
        finished_it(w, ask(w, command), command)


def refused_and_untouched(w: CloudWorld, pid: int) -> None:
    def touched() -> tuple[list[str], int, list[dict[str, Any]]]:
        # A live sweep asks after its own cluster as it runs: what stops or starts one is held.
        return [name for name in w.timeline() if name != "status"], len(w.heads()), w.ledger()

    before = touched()
    spec = w.spec.read_text(encoding="utf-8")
    for command in ("where", "sweep"):
        done = ask(w, command)
        # The process number is shown with or without a comma between its thousands.
        assert done.code == 1 and [line.replace(",", "") for line in done.errors] == [HELD.format(pid)], (command, done)
        w.spec.write_text(spec, encoding="utf-8")
    assert touched() == before
    assert w.ledger("ledger2.jsonl") == []


@pytest.mark.parametrize("place", [WEST, EAST])
def test_a_live_sweep_is_never_taken_over(w: CloudWorld, zone: Callable[[str], None], place: str) -> None:
    """As it runs, after this machine slept, after its clock was set back, and as it stops."""
    zone(place)
    w.script_cluster(stop_s=60)
    proc = held_sweep(w)
    real = time.time
    try:
        refused_and_untouched(w, proc.pid)
        with pytest.MonkeyPatch.context() as clock:
            clock.setattr(time, "time", lambda: real() + 8 * 3600)
            refused_and_untouched(w, proc.pid)
        with pytest.MonkeyPatch.context() as clock:
            clock.setattr(time, "time", lambda: real() - 3000)
            rewrite(w, lambda record: {**record, "last_alive": record["started_at"] - 3600})
            refused_and_untouched(w, proc.pid)
        os.killpg(proc.pid, signal.SIGINT)
        wait_for(lambda: (w.record() or {}).get("state") == "stopping" and "cluster stop" in w.timeline(), 60, "the stop to begin")
        refused_and_untouched(w, proc.pid)
        assert proc.poll() is None
    finally:
        end(proc)


#: Stand-ins for ``ps``: one that fails, one that says nothing, one whose answer is no time.
UNREADABLE = {"not there": None, "fails": "exit 1", "says nothing": "exit 0", "says no time": "echo 'S    at some point'"}


def planted_record(w: CloudWorld, pid: int, **times: float) -> None:
    path = record_path(w)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "state": "running", "pid": pid, "run_id": "earlier", "ledger": str(w.root / "ledger.jsonl"), "nodes": 1, "region": "us-east-2",
        "coordinator": None, "cluster_id": None, "software_version": "1.8.4", **times}), encoding="utf-8")


@pytest.mark.parametrize("how", [*UNREADABLE, "no time in the record"])
def test_a_start_that_cannot_be_told_from_the_sweeps_is_refused(w: CloudWorld, how: str) -> None:
    script = UNREADABLE.get(how)
    if script is not None:
        (w.bin / "ps").write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        (w.bin / "ps").chmod(0o755)
    elif how == "not there":
        w.mp.setenv("PATH", str(w.bin))
        assert shutil.which("ps") is None
    other = subprocess.Popen(["/bin/sleep", "600"], start_new_session=True)
    old = time.time() - 3 * 86400
    w.write_spec(table=cloud_table())
    try:
        planted_record(w, other.pid, **({} if how == "no time in the record" else {"started_at": old, "booted_at": old, "last_alive": old}))
        refused_and_untouched(w, other.pid)
        assert other.poll() is None
    finally:
        other.kill()
        other.wait(timeout=30)


def test_the_record_gains_nothing_and_an_older_one_is_read_by_the_same_rule(w: CloudWorld) -> None:
    def older(record: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in record.items() if key in FIRST_RECORD}

    proc = held_sweep(w)
    try:
        assert set(w.record() or {}) == RECORD - {"stopped_at"}, w.record()
        rewrite(w, older)
        refused_and_untouched(w, proc.pid)
    finally:
        end(proc)
    time.sleep(5.2)
    other = subprocess.Popen(["sleep", "600"], start_new_session=True)
    try:
        rewrite(w, lambda record: {**older(record), "pid": other.pid})
        finished_it(w, ask(w, "where"), "where")
    finally:
        other.kill()
        other.wait(timeout=30)


#: The process the knob names lives on once its sweep is over, as a notebook's or a dashboard's does.
LIVES_ON = """\
import atexit


def live_on():
    if knob() == str(os.getpid()):
        open(KNOB + ".over", "w").close()
        time.sleep(600)


atexit.register(live_on)
"""


def lives_on(w: CloudWorld, **table: Any) -> tuple[subprocess.Popen[bytes], Path]:
    """A sweep whose process lives on, and the file that says the sweep is over."""
    a = agent(w, top=LIVES_ON)
    write(w, a, **table)
    proc = own_process(w, a)
    a.knob.write_text(str(proc.pid), encoding="utf-8")
    return proc, Path(f"{a.knob}.over")


#: Each way a sweep ends with its record not stopped: what the cluster does, and the signals sent
#: once the stop has begun.
NOT_CONFIRMED: dict[str, tuple[dict[str, Any], int]] = {
    "a node still listed": ({"stop_leaves": 1}, 0),
    "the stop answered with an error": ({"stop_fails": {"code": "PROVIDER_ERROR", "message": "terminate refused"}, "stop_leaves": 1}, 0),
    "a coordinator that will not stop": ({"head_stop_fails": True}, 0),
    "left during the stop": ({"stop_s": 60}, 2),
    "a node the cloud still shows": ({"start_hangs": True, "launch_in_flight": {"nodes": 1}}, 0),
}


@pytest.mark.parametrize("command", ["where", "sweep"])
@pytest.mark.parametrize("how", NOT_CONFIRMED)
def test_a_sweep_whose_stop_was_not_confirmed_is_finished_while_its_process_lives_on(w: CloudWorld, how: str, command: str) -> None:
    script, presses = NOT_CONFIRMED[how]
    w.set_constant("_STOP_POLL_S", 3.0)
    w.script_cluster(**script)
    in_flight = "launch_in_flight" in script
    if in_flight:
        w.set_constant("_CLOUD_WAIT_S", 1.0)
        w.aws_state(ec2_denied=["terminate-instances"])
    proc, over = lives_on(w, nodes=2 if in_flight else 1)
    try:
        if in_flight:  # stopped as it starts, with a node on its way that the software never listed
            wait_for(lambda: sum(n["status"] == "BOOTING" for n in w.cluster()["nodes"]) == 2 or proc.poll() is not None, 120, "the nodes to boot")
            os.killpg(proc.pid, signal.SIGINT)
        for press in range(presses):
            wait_for(lambda: "cluster stop" in w.timeline() or proc.poll() is not None, 120, "the stop to begin")
            os.killpg(proc.pid, signal.SIGINT)
            time.sleep(1.0 if press == 0 else 0.0)
        wait_for(lambda: over.exists() or proc.poll() is not None, 120, "the sweep to end")
        assert proc.poll() is None, proc.communicate(timeout=10)
        left = w.record()
        assert left is not None and left["state"] == "stopping", left
        w.script_cluster()
        w.aws_state(ec2_denied=[])
        done = ask(w, command)
        assert done.code == 0, done
        record = w.record()
        assert record is not None and record["state"] == "stopped", record
        assert w.listed_nodes() == [] and w.alive_heads() == [] and w.not_terminated() == [], (w.listed_nodes(), w.alive_heads(), w.instances())
        assert proc.poll() is None, "the process the sweep ran in was ended"
        assert set(left) == RECORD - {"stopped_at"} and left["pid"] is None, left
    finally:
        end(proc)


def test_a_sweep_keeps_the_account_until_its_stop_is_over(w: CloudWorld) -> None:
    """The nodes stay listed, so the stop is asked after until its time is up; both commands are
    refused all the while, and the first after it is not."""
    w.set_constant("_STOP_POLL_S", 12.0)
    w.script_cluster(stop_leaves=1)
    proc, over = lives_on(w)
    try:
        wait_for(lambda: (w.record() or {}).get("state") == "stopping" and "cluster stop" in w.timeline(), 120, "the stop to begin")
        refused_and_untouched(w, proc.pid)
        assert not over.exists(), "the stop was over before both commands had asked"
        wait_for(over.exists, 60, "the sweep to end")
        w.script_cluster()
        assert ask(w, "where").code == 0
    finally:
        end(proc)


def refused_as_it_goes_on(w: CloudWorld, pid: int) -> None:
    """Both commands are refused and stop nothing of a sweep that starts more meanwhile."""
    spec = w.spec.read_text(encoding="utf-8")
    for command in ("where", "sweep"):
        done = ask(w, command)
        assert done.code == 1 and [line.replace(",", "") for line in done.errors] == [HELD.format(pid)], (command, done)
        w.spec.write_text(spec, encoding="utf-8")
    assert not {"cluster stop", "coordinator stop"} & set(w.timeline()), w.timeline()
    assert [e["event"] for e in w.ledger()] == ["open"] and w.ledger("ledger2.jsonl") == [], w.ledger()


@pytest.mark.parametrize("back", [3600, 60], ids=["an hour", "a minute"])
def test_a_clock_set_back_before_the_record_is_written_does_not_give_the_account_away(w: CloudWorld, back: int) -> None:
    """The clock goes back between the start of the sweep's process and its first record: the
    record, by that clock, is of a sweep older than its own process. Asked while the nodes start,
    as the job begins, and after the record was renewed."""
    a = agent(w, 'if VIEW == "worker":\n    time.sleep(600)\n' + OK,
              top=f'if VIEW == "here":\n    real = time.time\n    time.time = lambda: real() - {back}\n')
    write(w, a)
    w.script_cluster(boot_s=5)
    w.set_constant("_ALIVE_S", 9.0)
    proc = own_process(w, a)

    def state() -> dict[str, Any]:
        return w.record() or {}

    def ready(what: Callable[[], bool], said: str) -> None:
        wait_for(lambda: what() or proc.poll() is not None, 120, said)
        assert proc.poll() is None, proc.communicate(timeout=10)

    try:
        ready(lambda: "cluster start" in w.timeline(), "the nodes to start")
        first = state()
        assert first["state"] == "starting" and first["started_at"] < time.time() - back + 60, first
        refused_as_it_goes_on(w, proc.pid)
        ready(lambda: state().get("state") == "running" and a.views().get("worker", 0) > 0, "the job to begin")
        running = record_path(w).stat().st_mtime_ns
        refused_as_it_goes_on(w, proc.pid)
        ready(lambda: record_path(w).stat().st_mtime_ns != running, "the record to be renewed")
        refused_as_it_goes_on(w, proc.pid)
    finally:
        end(proc)


def started_at(pid: int) -> int:
    """When a process started, as ``ps`` says it: in whole seconds."""
    said = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, check=True,
                          env={"PATH": os.environ["PATH"], "LC_ALL": "C", "TZ": "UTC"}).stdout
    return calendar.timegm(time.strptime(said.strip(), "%a %b %d %H:%M:%S %Y"))


@contextlib.contextmanager
def another_program(w: CloudWorld) -> Iterator[tuple[subprocess.Popen[bytes], int]]:
    """A program that is no sweep, and when it started. The spec is of a cloud sweep."""
    w.write_spec(table=cloud_table())
    other = subprocess.Popen(["sleep", "600"], start_new_session=True)
    try:
        yield other, started_at(other.pid)
        assert other.poll() is None, "the program that has the number was ended"
    finally:
        other.kill()
        other.wait(timeout=30)


def not_refused(w: CloudWorld) -> None:
    done = ask(w, "where")
    assert done.code == 0 and done.errors == [], done


@pytest.mark.parametrize("last", ["started_at", "booted_at", "last_alive"])
def test_a_start_is_later_than_the_record_from_three_seconds_on(w: CloudWorld, last: str) -> None:
    """A start is read in whole seconds, and the record's clock a moment apart from it."""
    with another_program(w) as (other, start):
        times = dict.fromkeys(("started_at", "booted_at", "last_alive"), start - 86400.0)
        for after in (1, 2):
            planted_record(w, other.pid, **{**times, last: float(start - after)})
            refused_and_untouched(w, other.pid)
        planted_record(w, other.pid, **{**times, last: float(start - 3)})
        not_refused(w)


@pytest.mark.parametrize("moved", ["started_at", "booted_at", "last_alive"])
@pytest.mark.parametrize("by", [-3600, 3600], ids=["back", "forward"])
def test_a_live_sweep_is_refused_whichever_of_its_times_a_clock_moved(w: CloudWorld, moved: str, by: int) -> None:
    """One time of the record was written by a clock an hour out, the others by a right one; or
    that one alone was written by the right one."""
    with another_program(w) as (sweep_, start):
        times = dict.fromkeys(("started_at", "booted_at", "last_alive"), float(start + 1))
        planted_record(w, sweep_.pid, **{**times, moved: times[moved] + by})
        refused_and_untouched(w, sweep_.pid)
        if by < 0:
            planted_record(w, sweep_.pid, **{**{name: at + by for name, at in times.items()}, moved: times[moved]})
            refused_and_untouched(w, sweep_.pid)


#: ``ps`` on a machine set to French, as macOS and Linux print it, whichever languages are
#: installed where the tests run: only an environment that asks for C gets the English names.
FRENCH_PS = """\
#!/bin/sh
case "${LC_ALL:-${LC_TIME:-${LANG:-C}}}" in
C | POSIX | C.*) exec env LC_ALL=C @PS@ "$@" ;;
esac
LC_ALL=C @PS@ "$@" | sed -E \\
  -e 's/(Mon|Tue|Wed|Thu|Fri|Sat|Sun) +(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) +([0-9]+)/\\1. \\3 \\2./' \\
  -e 's/Mon\\./lun./;s/Tue\\./mar./;s/Wed\\./mer./;s/Thu\\./jeu./;s/Fri\\./ven./;s/Sat\\./sam./;s/Sun\\./dim./' \\
  -e 's/Jan\\./janv./;s/Feb\\./fevr./;s/Mar\\./mars/;s/Apr\\./avr./;s/May\\./mai/;s/Jun\\./juin/' \\
  -e 's/Jul\\./juil./;s/Aug\\./aout/;s/Sep\\./sept./;s/Oct\\./oct./;s/Nov\\./nov./;s/Dec\\./dec./'
"""


@pytest.mark.parametrize("place", [WEST, EAST])
@pytest.mark.parametrize("language", ["LC_ALL", "LC_TIME", "LANG"])
def test_a_start_is_read_whatever_language_and_time_zone_are_set_here(
    w: CloudWorld, zone: Callable[[str], None], language: str, place: str
) -> None:
    real = shutil.which("ps")
    assert real is not None
    (w.bin / "ps").write_text(FRENCH_PS.replace("@PS@", real), encoding="utf-8")
    (w.bin / "ps").chmod(0o755)
    for name in ("LC_ALL", "LC_TIME", "LANG"):
        w.mp.delenv(name, raising=False)
    w.mp.setenv(language, "fr_FR.UTF-8")
    zone(place)
    said = subprocess.run(["ps", "-o", "lstart=", "-p", str(os.getpid())], capture_output=True, text=True, check=True).stdout
    assert re.match(r"[a-z]{3}\. \d+ [a-z]{3}", said.strip()), said
    with another_program(w) as (other, start):
        for hours in (0, 6, 12):
            at = float(start - hours * 3600)
            planted_record(w, other.pid, started_at=at - 60, booted_at=at - 60, last_alive=at)
            if hours == 0:
                refused_and_untouched(w, other.pid)
            else:
                not_refused(w)
