"""A sweep on the reader's own Google Cloud project.

Google Cloud differs from AWS in the places these tests hold:

- The cluster software keeps a project's coordinator in a folder named by the project's id alone;
  an AWS account's has a prefix.
- The project comes from ``gcloud``'s setting, which a reader can change in another terminal. It
  is read once a command and pinned for everything that command starts.
- There are two sign-ins: ``gcloud``'s own, and application default credentials, which the
  cluster software signs in with.
- A machine that stops is still there and its disk is still billed: only a deleted machine is
  gone, and a deleted machine is no longer listed at all.
- Nothing on a machine says which cluster made it. The cluster software writes each node's name
  down before it asks for the machine, so Prove asks it for the names and deletes those machines
  and no others.
- The first time a project is used the cluster software sends its maker an access token of the
  reader's sign-in. The plan says so.

Everything runs on the fakes of ``gcb_support.py``: no cloud, no cluster software, no network, no
sign-in. The fake ``gcloud`` (``bu_fixtures/cloud_bin/gcloud.py``) answers over the fake cluster's
machines (``bu_fixtures/fake_gce.py``); the fake cluster software scripts what its stop can miss.
Keys and tokens are planted strings.

What the tests fix that a reader might wonder at:

- Google Cloud is not in the list of clouds a release offers until it has been checked on a real
  project, so these tests add it to the list for their own world. The one test that reads the
  release's list holds it as it is today.
- ``gcloud``'s calls are compared by their words and flags, in any order and either spelling of a
  flag.
- A machine the cluster software is already deleting is waited for and not deleted a second time.
- A count of the sweep's nodes is the cluster software's own: the cloud cannot count machines
  that are gone.
- A machine's creation time is Google's clock and a sweep's window is this machine's, so a name
  the cluster software recorded says whose a machine is, and the window does not. The window is
  read only for machines of unknown name, and there it reaches ten minutes further each way.
- A read of the cloud that fails is not an answer. The tests make one fail the times they name.
"""

from __future__ import annotations

import ast
import importlib.metadata
import json
import os
import re
import signal
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from poisson_prove import _prices_cloud

from gcb_support import (
    MACHINE,
    MASKED,
    NODES_ROUTE,
    OTHER_PROJECT,
    PRICE,
    PRICE_DATE,
    PROJECT,
    READER,
    REGION,
    ROUTES,
    TABLE_REGIONS,
    TYPES,
    ZONE,
    GoogleWorld,
    gcp_table,
    released,
    secrets_in,
    world,
)
from rb_cloud_support import CLOUD_BIN, FIXTURES, PIN, SRC, Done, Pool, alive, cloud_module, this_minor, wait_for
from pf6_support import Session, drive, says
from test_rb_cloud_life import assert_no_forbidden_route, ended_clean, finish, hold_spec, start_held, the_run
from test_rb_docs import data_flow, flat
from test_rb_where_app import gone

GCP = {"provider": "gcp", "region": REGION, "machine_type": MACHINE}
ACCOUNT_LINE = f"Account: Google Cloud project {PROJECT}, signed in with the gcloud CLI"
REGISTRATION = (
    "Registration: this project is not yet registered with Burla's service; to register it, the "
    "cluster software sends Burla a Google access token of your sign-in, good for about an hour "
    "and for everything your sign-in can reach in every project"
)
TYPES_LIST = ", ".join(TYPES)
API_NEXT = f"  next: gcloud services enable compute.googleapis.com --project {PROJECT}"
ADC_NEXT = "  next: gcloud auth application-default login"
BILLING = (f"error: billing is not turned on for the Google Cloud project {PROJECT}; no machine can "
           "start without it (https://console.cloud.google.com/billing/projects)")
API = f"error: the Compute Engine API is not turned on for the Google Cloud project {PROJECT}"
ROWS = {
    "cli": ["error: the gcloud CLI is not installed; Prove uses your Google Cloud sign-in through it "
            "(https://cloud.google.com/sdk/docs/install)"],
    "signed-in": ["error: this machine is not signed in to Google Cloud", "  next: gcloud auth login"],
    "project": ["error: no Google Cloud project is set on this machine",
                "  next: gcloud config set project PROJECT_ID"],
    "credentials": ["error: this machine has no Google Cloud application default credentials; the "
                    "cluster software signs in with them, and they are a second sign-in", ADC_NEXT],
    "credentials-expired": ["error: this machine's Google Cloud application default credentials have "
                            "expired or were withdrawn", ADC_NEXT],
    "machine": ["error: n2-standard-8 is not a machine type the cluster software starts on Google "
                f"Cloud; the machine types are {TYPES_LIST}"],
    "machine-priced": ["error: n2-standard-8 is not a machine type the cluster software starts on "
                       f"Google Cloud; the machine types are {TYPES_LIST}"],
    "region": [f"error: asia-east1 is not in Prove's Google Cloud prices; the regions are "
               f"{', '.join(TABLE_REGIONS)} (or give usd_per_node_hour and price_asof in [cloud])"],
    "image": [f"error: image python:3.9 runs Python 3.9 and this machine runs {this_minor()}; the rollouts "
              f'must run on the same minor version (image = "python:{this_minor()}")'],
    "ceiling": [f"error: 8 × {MACHINE} is 32 vCPUs, over max_vcpus 16"],
    "billing": [BILLING],
    "api": [API, API_NEXT],
    "network": [f"error: the Google Cloud project {PROJECT} has no network named default; the cluster "
                "software starts its machines on it",
                f"  next: gcloud compute networks create default --project {PROJECT}"],
    "quota": ["error: your Google Cloud project allows 24 vCPUs at once across all regions and the "
              "cluster needs 32; lower nodes, or ask Google Cloud for more"],
    "quota-in-use": ["error: your Google Cloud project allows 24 vCPUs at once across all regions and "
                     "20 are in use, so the cluster's 8 do not fit; wait for them to stop, lower nodes, "
                     "or ask Google Cloud for more"],
}
UNREAD_CHECKS = {
    "billing": f"note: Prove could not read whether billing is on for the Google Cloud project {PROJECT}, "
               "so it was not checked",
    "compute_api": "note: Prove could not read whether the Compute Engine API is on for the Google Cloud "
                   f"project {PROJECT}, so it was not checked",
    "network": f"note: Prove could not read the networks of the Google Cloud project {PROJECT}, so the "
               "default network was not checked",
    "quota": "note: your Google Cloud project's vCPU quota could not be read, so it was not checked; the "
             "cluster needs 4 vCPUs",
}
NAME = r"burla-node-[0-9a-f]+"
DELETED = re.compile(
    r"^note: the cluster software stopped, but (?P<n>\d+) nodes? it launched for (?P<whose>this sweep|"
    r'the sweep of "[^"]+") (?:was|were) still in ' + re.escape(REGION)
    + rf"; Prove deleted (?:it|them) with the gcloud CLI \((?P<names>{NAME}(?:, {NAME})*)\)$"
)
#: A sweep's own error line ends by naming its run; ``where`` and the next sweep name none.
RUN_NAMED = r'(?: \(run "[^"]+"\))?$'
UNCONFIRMED = re.compile(
    rf"^error: the nodes may still exist in {REGION}; Prove could not confirm they were deleted "
    r"\((?P<listed>\d+) listed after [^()]+\)" + RUN_NAMED
)
UNREAD = re.compile(
    rf"^note: Prove could not read this Google Cloud project's machines in {REGION}, so it could not "
    r'check that every node launched for (?:this sweep|the sweep of "[^"]+") was deleted'
    r"(?:; poisson-prove where(?: --spec \S+)? checks again)?$"
)
MAY_BE_LEFT = re.compile(
    rf"^error: (?P<n>\d+) machines? in {REGION} may be left from (?P<whose>this sweep|"
    r'the sweep of "[^"]+") \((?P<names>[^)]+)\); Prove could not confirm (?:it is|they are) '
    r"(?:this|that) sweep's own, so it did not delete (?:it|them)" + RUN_NAMED
)
DISK_LEFT = re.compile(
    r'^error: (?P<n>\d+) disks? left by (?P<whose>this sweep|the sweep of "[^"]+") (?:is|are) still in '
    + re.escape(REGION) + r" and still billed \((?P<names>[^)]+)\); Prove deletes machines, not disks" + RUN_NAMED
)
#: The plan's line when gcloud's sign-in and the application default credentials are two accounts.
SIGN_IN = ("gcloud is signed in as {gcloud}; the cluster software starts the machines as {adc}, your "
           "application default credentials")
SIGN_IN_UNREAD = ("note: Prove could not read which account your Google Cloud application default "
                  "credentials belong to, so it could not check that it is gcloud's ({gcloud}); the "
                  "cluster software starts the machines with them")
REGISTRATION_OF = (
    "Registration: this project is not yet registered with Burla's service; to register it, the "
    "cluster software sends Burla a Google access token of {adc}, good for about an hour and for "
    "everything that account can reach in every project; if that sign-in fails at that moment it sends "
    "one of {gcloud}, gcloud's own"
)
OTHER_READER = "second-account@example.com"
SERVICE_ACCOUNT = f"sweeps@{PROJECT}.iam.gserviceaccount.com"
USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
#: What a line that says the nodes stop themselves adds on Google Cloud, where they stay.
STAY = "; they stay in your project until poisson-prove where deletes them"
#: A machine was listed and no later read of the cloud worked.
UNSEEN = re.compile(
    rf"^error: the nodes may still exist in {REGION}; Prove could not confirm they were deleted "
    r"\(the last read that worked showed (?P<listed>\d+)\)" + RUN_NAMED
)
DISKS_UNREAD = re.compile(
    rf"^note: Prove could not read this Google Cloud project's disks in {REGION}, so it could not "
    r"check that none was left(?:; poisson-prove where(?: --spec \S+)? checks again)?$"
)
#: A sweep that died is not closed while the cloud cannot be read.
UNREAD_DIED = re.compile(
    rf"^error: Prove could not read this Google Cloud project's machines in {REGION}, so it could "
    r'not check that the nodes of the sweep of "(?P<name>[^"]+)" were deleted$'
)
HAD_NOT_STOPPED = re.compile(r'^note: the cluster from the sweep of "[^"]+" had not stopped; Prove stopped it ')
#: The words of another cloud: none belongs in a line about a Google Cloud sweep.
NOT_GOOGLES = ("terminated", "AWS", "aws login", "aws sso", "EC2", "instance")


@pytest.fixture(scope="module")
def pool() -> Any:
    shared = Pool(2)
    yield shared
    shared.stop()


@pytest.fixture
def fresh_pool() -> Any:
    own = Pool(2)
    yield own
    own.stop()


def _checked(made: GoogleWorld) -> None:
    assert_no_forbidden_route(made)
    assert gcloud_problems(made) == []
    assert made.other_cli_calls() == [], "a call was made to another cloud's CLI"
    assert [r for r in made.routes() if r.startswith(("GET", "POST", "PATCH", "DELETE"))
            and r not in ROUTES] == []


def _bound_the_wait(made: GoogleWorld) -> None:
    """A stop that waits when it should not then fails in seconds and not in minutes. The tests
    of the wait itself set their own."""
    if hasattr(cloud_module(), "_GCP_WAIT_S"):
        made.set_constant("_GCP_WAIT_S", 20.0)
    if hasattr(cloud_module(), "_GCP_LATE_S"):
        made.set_constant("_GCP_LATE_S", 1.0)


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[GoogleWorld]:
    with world(tmp_path, monkeypatch, pool) as made:
        made.set_constant("_CLOUD_POLL_S", 0.1)
        _bound_the_wait(made)
        yield made
        _checked(made)


@pytest.fixture
def held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fresh_pool: Pool) -> Iterator[GoogleWorld]:
    """A world whose job holds its second batch until signalled, on workers of its own."""
    with world(tmp_path, monkeypatch, fresh_pool) as made:
        made.set_constant("_CLOUD_POLL_S", 0.1)
        _bound_the_wait(made)
        yield made
        _checked(made)


# ---------- reading what gcloud was asked ----------

_BARE = ("--quiet", "--enabled")


def parsed(argv: list[str]) -> tuple[tuple[str, ...], dict[str, Any]]:
    """A gcloud call's words and its flags, whichever way each flag was spelled."""
    flags: dict[str, Any] = {}
    words: list[str] = []
    i = 0
    while i < len(argv):
        word = argv[i]
        if word.startswith("--"):
            if "=" in word:
                key, _, value = word.partition("=")
                flags[key] = value
            elif word in _BARE or i + 1 >= len(argv):
                flags[word] = True
            else:
                flags[word] = argv[i + 1]
                i += 1
        else:
            words.append(word)
        i += 1
    return tuple(words), flags


def _reads(project: str) -> dict[tuple[str, ...], dict[str, Any]]:
    asked = {"--project": project, "--format": "json"}
    return {
        ("config", "get-value", "project"): {},
        ("auth", "list"): {"--filter": "status:ACTIVE", "--format": "value(account)"},
        ("billing", "projects", "describe", project): {"--format": "json"},
        ("services", "list"): {**asked, "--enabled": True,
                               "--filter": "config.name=compute.googleapis.com"},
        ("compute", "networks", "describe", "default"): asked,
        ("compute", "project-info", "describe"): asked,
    }


def gcloud_problems(w: GoogleWorld, project: str = PROJECT) -> list[str]:
    """In every test here: gcloud is asked only to read what the checks and the stop read, each
    naming the project, and to delete machines; never for a token, a sign-in, a setting or anything
    else; each call in a session of its own."""
    problems = []
    reads = _reads(project)
    for call in w.gcloud_calls():
        words, flags = parsed(call["argv"])
        if call["sid"] != call["pid"] or call["sid"] == os.getsid(0):
            problems.append(f"not in a session of its own: {call['argv']}")
        if words in reads:
            if flags != reads[words]:
                problems.append(f"not the read it should be: {call['argv']}")
            continue
        if words in (("compute", "instances", "list"), ("compute", "disks", "list")):
            want = "tags.items=burla-cluster-node" if words[1] == "instances" else "burla-node-"
            rest = {k: v for k, v in flags.items() if k != "--filter"}
            if rest != {"--project": project, "--format": "json"} or want not in str(flags.get("--filter")):
                problems.append(f"not the read it should be: {call['argv']}")
            continue
        if words[:3] == ("compute", "instances", "delete") and len(words) > 3:
            if set(flags) != {"--zone", "--project", "--quiet"} or flags["--project"] != project:
                problems.append(f"not the delete it should be: {call['argv']}")
            continue
        problems.append(f"a gcloud call Prove may not make: {call['argv']}")
    return problems


def calls_of(w: GoogleWorld, *words: str) -> list[dict[str, Any]]:
    return [c for c in w.gcloud_calls() if parsed(c["argv"])[0][:len(words)] == words]


def deletes(w: GoogleWorld) -> list[tuple[str, list[str]]]:
    """Each delete asked of gcloud, in order: its zone and the machines named."""
    out = []
    for call in calls_of(w, "compute", "instances", "delete"):
        words, flags = parsed(call["argv"])
        out.append((str(flags.get("--zone")), sorted(words[3:])))
    return out


def deleted_names(w: GoogleWorld) -> list[str]:
    return sorted(name for _, names in deletes(w) for name in names)


def lines(done: Done) -> list[str]:
    return [line for line in done.err.splitlines() if line.startswith(("error:", "  next:"))]


def notes(err: str, pattern: re.Pattern[str]) -> list[re.Match[str]]:
    return [m for m in (pattern.match(line) for line in err.splitlines()) if m]


def stopped_lines(err: str) -> list[str]:
    return [line for line in err.splitlines() if re.match(r"^stopped  \d+ nodes?, up ", line)]


def no_other_clouds_words(text: str) -> list[str]:
    return [word for word in NOT_GOOGLES if word in text]


def route_time(w: GoogleWorld, route: str, *, after: float = 0.0) -> float:
    return min(e["time"] for e in w.management() if e["route"] == route and e["time"] > after)


def run_name(w: GoogleWorld, run_id: str) -> str:
    return next(str(r["run_name"]) for r in w.runs() if r["run_id"] == run_id)


def refused_cleanly(w: GoogleWorld) -> list[str]:
    """Nothing started, written or spent: no ledger line, record, coordinator, management call,
    stored run or machine; of the cluster software only the readiness probe; of gcloud only reads."""
    problems = []
    if w.ledger():
        problems.append("a ledger line was written")
    if w.records():
        problems.append(f"an ownership record was written: {w.records()}")
    if w.routes():
        problems.append(f"the cluster software was asked for something: {w.routes()}")
    if w.alive_heads() or w.heads():
        problems.append("a coordinator was started")
    more = [s["argv"][1:2] for s in w.software_starts() if s["argv"][1:2] != ["probe"]]
    if more:
        problems.append(f"more than the readiness probe was started: {more}")
    if w.store.exists() and any(p.is_dir() and not p.name.startswith(".") for p in w.store.iterdir()):
        problems.append("a run was stored")
    if deletes(w) or w.machines():
        problems.append(f"a machine was started or deleted: {w.machines()} {deletes(w)}")
    if w.registrations():
        problems.append("the project was registered")
    return problems + gcloud_problems(w)


# ---------- the project's folder and its coordinator ----------


def test_a_projects_coordinator_is_started_found_and_stopped_in_the_projects_own_folder(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    clusters = sorted(p.name for p in (w.state / "clusters").iterdir())
    assert clusters == [PROJECT], f"the software keeps a project's coordinator under its id alone: {clusters}"
    (head,) = w.heads()
    stops = [e for e in w.management() if e["route"] == "head stop"]
    assert [e["pid_stopped"] for e in stops] == [head["pid"]], stops
    assert not alive(head["pid"]), "the coordinator Prove started was left running"
    assert set(w.records()) == {f"gcp-{PROJECT}.json"}, sorted(w.records())
    assert ended_clean(w) == [], done


def test_a_coordinator_prove_did_not_start_for_the_project_is_found_and_left_alone(w: GoogleWorld) -> None:
    pid = w.start_foreign_head()
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 1, done
    assert done.errors == [
        f"error: a cluster coordinator Prove did not start is running for this Google Cloud project "
        f"(process {pid}); Prove does not change or stop what it did not start"], done
    assert alive(pid) and w.routes() == [], (w.routes(), "the foreign coordinator was used or stopped")
    assert w.machines() == [] and w.ledger() == [], (w.machines(), w.ledger())


def test_each_cloud_keeps_its_own_folder_name() -> None:
    """The launcher's own name for the folder: an AWS account's keeps its prefix."""
    tree = ast.parse((SRC / "_cloud_head.py").read_text(encoding="utf-8"))
    scope: dict[str, Any] = {}
    (function,) = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_project"]
    exec(compile(ast.Module([function], []), "_cloud_head.py", "exec"), scope)  # noqa: S102
    assert scope["_project"]("aws", "123456789012") == "aws-123456789012"
    assert scope["_project"]("gcp", PROJECT) == PROJECT


# ---------- which project ----------


def test_the_project_read_at_the_checks_is_the_one_every_later_step_uses(w: GoogleWorld) -> None:
    """The reader changes gcloud's project right after Prove read it."""
    w.gcloud_state(project_then=OTHER_PROJECT)
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    assert json.loads((w.bin / "gcloud-state.json").read_text())["project"] == OTHER_PROJECT
    assert len(calls_of(w, "config", "get-value", "project")) == 1, "the project is read once a command"
    assert ACCOUNT_LINE in done.out, done.out
    after_plan = [s for s in w.software_starts() if s["argv"][1:2] != ["probe"]]
    assert {s["argv"][1] for s in after_plan} >= {"find", "start", "stop", "burla"}, after_plan
    assert any(str(s["argv"][0]).endswith("_cloud_submit.py") for s in after_plan), after_plan
    wrong = [s for s in after_plan if s["cloud"] != {"BURLA_CLOUD": "gcp", "CLOUDSDK_CORE_PROJECT": PROJECT}]
    assert wrong == [], f"a process of the cluster software was not held to the plan's project: {wrong}"
    assert w.detections() and {(d["project"], d["source"]) for d in w.detections()} == {(PROJECT, "environment")}
    assert sorted(p.name for p in (w.state / "clusters").iterdir()) == [PROJECT]
    assert w.machines(OTHER_PROJECT) == [] and w.machines() == [], (w.machines(OTHER_PROJECT), w.machines())
    assert len(deletes(w)) == 1 and gcloud_problems(w) == [], w.gcloud_argvs()
    assert set(w.records()) == {f"gcp-{PROJECT}.json"}


def test_a_project_named_in_the_environment_is_the_one_gcloud_answers_with(w: GoogleWorld,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDSDK_CORE_PROJECT", PROJECT)
    w.gcloud_state(project=OTHER_PROJECT)
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0 and ACCOUNT_LINE in done.out, done


# ---------- how the project is shown ----------


def test_the_plan_names_the_project_whole_and_the_files_that_travel_hold_it_masked(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    plan = [line.strip() for line in done.out.splitlines()]
    assert plan[0].startswith("plan  ") and "on your Google Cloud project" in plan[0], plan[0]
    assert ACCOUNT_LINE in plan, done.out
    assert "Backend: cloud · Google Cloud · " in done.out, done.out
    (opened,) = [e for e in w.ledger() if e["event"] == "open"]
    assert opened["account"] == MASKED and PROJECT not in json.dumps(w.ledger()), opened
    (run,) = w.runs()
    manifest = w.manifest(run["run_id"])
    placement = manifest["environment"]["cloud"]
    assert placement["account"] == MASKED and PROJECT not in json.dumps(manifest), placement
    assert (placement["provider"], placement["region"], placement["machine_type"]) == ("gcp", REGION, MACHINE)


def test_the_plan_as_json_names_the_project_as_the_plan_does(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run", "--json")
    assert done.code == 0, done
    cloud = json.loads(done.out)["plan"]["cloud"]
    assert (cloud["provider"], cloud["account"]) == ("gcp", PROJECT), cloud


def test_where_names_the_project(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table(nodes=2))
    done = w.run("where")
    assert done.code == 0, done
    assert done.out.splitlines()[0] == f"where  your Google Cloud project, {REGION}, 2 × {MACHINE}; signed in, ready"
    assert f"  signed in  Google Cloud project {PROJECT}" in done.out.splitlines(), done.out
    assert no_other_clouds_words(done.out + done.err) == [], done


# ---------- before anything starts ----------


def break_row(w: GoogleWorld, row: str, table: dict[str, Any]) -> None:
    if row == "cli":
        w.remove_cli("gcloud")
    elif row == "signed-in":
        w.gcloud_state(account=None)
    elif row == "project":
        w.gcloud_state(project=None)
    elif row == "credentials":
        w.sdk(adc="none")
    elif row == "credentials-expired":
        w.sdk(adc="expired")
    elif row == "machine":
        table["machine_type"] = "n2-standard-8"
    elif row == "machine-priced":
        table.update(machine_type="n2-standard-8", usd_per_node_hour=0.5, price_asof="read 2026-12-29",
                     slots_per_node=8, max_vcpus=8)
    elif row == "region":
        table["region"] = "asia-east1"
    elif row == "image":
        table["image"] = "python:3.9"
    elif row == "ceiling":
        table.update(nodes=8, max_vcpus=16)
    elif row == "billing":
        w.gcloud_state(billing=False)
    elif row == "api":
        w.gcloud_state(compute_api=False)
    elif row == "network":
        w.gcloud_state(network=False)
    elif row == "quota":
        table.update(nodes=8)
    elif row == "quota-in-use":
        table.update(nodes=2)
        w.gcloud_state(quota={"limit": 24, "usage": 20})


@pytest.mark.parametrize("row", list(ROWS))
def test_each_missing_piece_refuses_with_its_line_and_nothing_starts(w: GoogleWorld, row: str) -> None:
    table = gcp_table()
    break_row(w, row, table)
    w.write_spec(table=table)
    done = w.sweep()
    assert done.code == 1, done
    assert lines(done) == ROWS[row], done
    assert refused_cleanly(w) == [], done
    assert no_other_clouds_words(done.out + done.err) == [], done


def test_the_pieces_are_checked_in_the_order_a_reader_would_fix_them(w: GoogleWorld) -> None:
    """Everything missing at once; each fix in turn uncovers the next line, never a later one."""
    order = ["cli", "signed-in", "project", "credentials", "machine", "image", "ceiling", "billing",
             "api", "network", "quota", "cap"]
    table = gcp_table(machine_type="n2-standard-8", image="python:3.9", nodes=8, max_vcpus=16,
                      stop_cost=0.001, max_cost=0.001)
    w.remove_cli("gcloud")
    w.gcloud_state(account=None, project=None, billing=False, compute_api=False, network=False)
    w.sdk(adc="none")
    fixes = {
        "cli": lambda: w.install_cli("gcloud", CLOUD_BIN / "gcloud.py"),
        "signed-in": lambda: w.gcloud_state(account="reader@example.com"),
        "project": lambda: w.gcloud_state(project=PROJECT),
        "credentials": lambda: w.sdk(adc="ok"),
        "machine": lambda: table.update(machine_type=MACHINE),
        "image": lambda: table.update(image=f"python:{this_minor()}"),
        "ceiling": lambda: table.update(max_vcpus=32),
        "billing": lambda: w.gcloud_state(billing=True),
        "api": lambda: w.gcloud_state(compute_api=True),
        "network": lambda: w.gcloud_state(network=True),
        "quota": lambda: w.gcloud_state(quota={"limit": 64, "usage": 0}),
        "cap": lambda: table.update(stop_cost=5.0, max_cost=5.0),
    }
    for row in order:
        w.write_spec(table=table)
        done = w.sweep("--dry-run")
        assert done.code == 1, (row, done)
        if row == "cap":
            assert "over the cap" in done.errors[0] and done.out.startswith("plan  "), (row, done)
        else:
            assert done.errors[0] == ROWS[row][0], (row, done)
        fixes[row]()
    w.write_spec(table=table)
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert refused_cleanly(w) == [], done


@pytest.mark.parametrize("check", list(UNREAD_CHECKS))
def test_a_check_this_sign_in_may_not_read_is_a_note_and_the_sweep_goes_on(w: GoogleWorld, check: str) -> None:
    w.gcloud_state(**{check: "denied"})
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert [n for n in done.notes if "checked" in n] == [UNREAD_CHECKS[check]], done
    assert done.out.startswith("plan  "), done


def test_the_notes_of_checks_that_could_not_be_read_name_no_other_cloud(w: GoogleWorld) -> None:
    w.gcloud_state(**{check: "denied" for check in UNREAD_CHECKS})
    w.write_spec(table=gcp_table())
    for done in (w.sweep("--dry-run"), w.run("where")):
        assert done.code == 0, done
        assert sorted(n for n in done.notes if "checked" in n) == sorted(UNREAD_CHECKS.values()), done
        assert no_other_clouds_words(done.out + done.err) == [], done


def test_a_project_whose_limits_do_not_list_the_vcpus_is_a_note(w: GoogleWorld) -> None:
    w.gcloud_state(quota=None)
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert [n for n in done.notes if "checked" in n] == [UNREAD_CHECKS["quota"]], done


def test_a_dry_run_reads_and_starts_nothing(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert done.out.startswith("plan  ") and ACCOUNT_LINE in done.out, done
    asked = [parsed(argv)[0][:3] for argv in w.gcloud_argvs()]
    assert asked == [("config", "get-value", "project")] or sorted(asked) == sorted([
        ("auth", "list"), ("config", "get-value", "project"), ("billing", "projects", "describe"),
        ("services", "list"), ("compute", "networks", "describe"), ("compute", "project-info", "describe"),
    ]), asked
    assert refused_cleanly(w) == [], done


# ---------- no other cloud's tools, no token, no secret ----------


@pytest.mark.parametrize("aws", ["absent", "present"])
def test_a_google_cloud_sweep_needs_no_aws_cli_and_asks_aws_nothing(w: GoogleWorld, aws: str) -> None:
    if aws == "absent":
        w.remove_cli("aws")
        w.remove_cli("az")
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    assert w.other_cli_calls() == [], w.other_cli_calls()
    assert not any(call in ("Session", "get_credentials", "client") for call in w.sdk_calls()), w.sdk_calls()
    assert no_other_clouds_words(done.out + done.err) == [], done


def test_the_credentials_are_checked_where_the_cluster_software_runs_and_nothing_of_them_leaves(
        w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert w.sdk_calls() == ["google.auth.default", "google.auth.refresh"], w.sdk_calls()
    told = (w.state / "software-out.txt").read_text(encoding="utf-8")
    assert secrets_in(told + done.out + done.err) == [], "a token left the probe"
    assert not any("token" in " ".join(argv) for argv in w.gcloud_argvs()), w.gcloud_argvs()


def test_no_planted_secret_reaches_an_output_a_record_the_ledger_the_store_or_an_argument(w: GoogleWorld) -> None:
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (run,) = w.runs()
    written = json.dumps([w.records(), w.ledger(), w.manifest(run["run_id"]), w.events(run["run_id"])])
    logs = "".join(p.read_text(encoding="utf-8", errors="replace")
                   for p in (w.xdg / "poisson-prove").rglob("*") if p.is_file())
    argued = json.dumps([s["argv"] for s in w.software_starts()] + w.gcloud_argvs())
    told = (w.state / "software-out.txt").read_text(encoding="utf-8")
    assert secrets_in(done.out + done.err + written + logs + argued + told) == []


# ---------- a start the cloud refuses ----------

STARTS = {
    "quota": ("503: {'title': \"QUOTA_EXCEEDED: Quota 'N4_CPUS' exceeded.  Limit: 8.0 in region us-central1.\"}",
              [f"error: your Google Cloud project's vCPU quota in {REGION} is too small for 2 × {MACHINE}, or "
               "in use; lower nodes, try again in a minute, or ask Google Cloud for more"]),
    "capacity": ("503: {'title': 'ZONE_RESOURCE_POOL_EXHAUSTED: The zone does not have enough resources "
                 "available to fulfill the request.'}",
                 [f"error: Google Cloud has no {MACHINE} capacity in {REGION} right now; try another machine "
                  "type or region"]),
    "not-offered": (f"503: {{'title': 'None of the zones in region {REGION} support the machine type "
                    f"{MACHINE}'}}",
                    [f"error: Google Cloud does not offer {MACHINE} in {REGION}; try another machine type or "
                     "region"]),
    "api": ("503: {'title': 'SERVICE_DISABLED: Compute Engine API has not been used in project 000000000000 "
            "before or it is disabled.'}", [API, API_NEXT]),
    "billing": ("503: {'title': 'BILLING_DISABLED: This API method requires billing to be enabled.'}", [BILLING]),
    "permission": ("503: {'title': \"PERMISSION_DENIED: Required 'compute.instances.create' permission for "
                   f"'projects/{PROJECT}/zones/{ZONE}/instances/burla-node-00000000'\"}}",
                   [f"error: your Google Cloud sign-in is not allowed to start machines in the project {PROJECT}"]),
}
SIGN_IN_EXPIRED = ["error: the cluster could not start: this machine's Google Cloud sign-in has expired or is "
                   "missing", ADC_NEXT]


@pytest.mark.parametrize("why", list(STARTS))
def test_a_start_google_cloud_refuses_is_said_in_proves_words(w: GoogleWorld, why: str) -> None:
    message, expected = STARTS[why]
    w.script_cluster(start_fails_after={"nodes": 0, "message": message})
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 1, done
    assert lines(done) == expected, done
    assert no_other_clouds_words(done.out + done.err) == [], done
    assert w.machines() == [] and ended_clean(w) == [], (w.machines(), done)


def test_a_sign_in_that_expired_before_the_start_names_googles_command(w: GoogleWorld) -> None:
    w.script_cluster(head_fails="Not signed in to Google Cloud. Run `gcloud auth application-default login`.")
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 1, done
    assert lines(done) == SIGN_IN_EXPIRED, done
    assert no_other_clouds_words(done.out + done.err) == [], done


def test_a_start_refused_after_a_node_started_deletes_what_started_and_exits_3(w: GoogleWorld) -> None:
    w.script_cluster(start_fails_after={"nodes": 1, "message": STARTS["quota"][0]}, stop_misses=["running"])
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 3, done
    assert lines(done) == STARTS["quota"][1], done
    (line,) = stopped_lines(done.err)
    assert line.startswith("stopped  1 node, up "), done.err
    assert len(deleted_names(w)) == 1 and w.machines() == [], (deletes(w), w.machines())
    assert ended_clean(w) == [], done


# ---------- after the stop: what was left ----------


def test_the_wait_for_deleted_machines_is_up_to_five_minutes() -> None:
    assert cloud_module()._GCP_WAIT_S == 300.0  # noqa: SLF001


def test_a_clean_stop_reads_the_cloud_deletes_nothing_and_says_nothing(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    assert calls_of(w, "compute", "instances", "list"), "the stop did not read the cloud"
    assert deletes(w) == [] and not notes(done.err, DELETED), done.err
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    assert sorted(record["node_names"]) == sorted(w.node_names()) and len(record["node_names"]) == 2, record
    assert record["node_names_whole"] is True, record
    (line,) = stopped_lines(done.err)
    assert line.startswith("stopped  2 nodes, up "), done.err
    assert w.machines() == [] and w.disks() == [] and ended_clean(w) == [], done


def test_the_names_are_asked_for_once_the_cluster_is_up_and_after_the_stop_and_the_cloud_is_read_last(
        w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    record = w.record()
    assert record is not None
    start = route_time(w, "POST /v1/management/cluster/start")
    stop = route_time(w, "POST /v1/management/cluster/stop")
    head_stop = route_time(w, "head stop")
    asked = [e for e in w.management() if e["route"] == NODES_ROUTE]
    at_the_boot = [e for e in asked if start < e["time"] < stop]
    at_the_stop = [e for e in asked if stop < e["time"] < head_stop]
    assert at_the_boot, "the names were not asked for once the cluster was up"
    assert at_the_stop, "the names were not asked for between the cluster's stop and the coordinator's"
    assert len(at_the_boot) + len(at_the_stop) == len(asked), (start, stop, head_stop, [e["time"] for e in asked])
    for entry in asked:
        argv = entry["argv"]
        assert argv[argv.index("--status") + 1] == "all", argv
        since = argv[argv.index("--started-after") + 1]
        assert abs(_seconds(since) - float(record["started_at"])) < 2, (since, record["started_at"])
    reads = calls_of(w, "compute", "instances", "list")
    assert all(c["time"] > head_stop for c in reads), "the cloud was read before the coordinator stopped"
    close = next(e for e in w.ledger() if e["event"] == "close")
    assert all(c["time"] < close["end"] + 1 for c in reads)


def _seconds(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def test_a_machine_the_stop_left_running_is_deleted_with_one_note(w: GoogleWorld) -> None:
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    (left,) = [n["name"] for n in w.cluster()["nodes"] if n.get("was") == "ORPHAN"]
    assert deletes(w) == [(ZONE, [left])], w.gcloud_argvs()
    assert w.machines() == [] and w.disks() == [], (w.machines(), w.disks())
    (note,) = notes(done.err, DELETED)
    assert (note["n"], note["whose"], note["names"]) == ("1", "this sweep", left), done.err
    assert "was still in" in note.group(0) and "deleted it with" in note.group(0), done.err
    (line,) = stopped_lines(done.err)
    assert line.startswith("stopped  2 nodes, up "), done.err
    assert no_other_clouds_words(done.out + done.err) == [], done
    assert ended_clean(w) == [], done


def test_a_machine_that_stopped_is_still_there_and_is_deleted(w: GoogleWorld) -> None:
    """Google Cloud lists a stopped machine as TERMINATED: it exists, and its disk is billed."""
    w.script_cluster(stop_misses=["stopped"])
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    (left,) = [n["name"] for n in w.cluster()["nodes"] if n.get("was") == "SELF_STOPPED"]
    assert deletes(w) == [(ZONE, [left])], w.gcloud_argvs()
    assert w.machines() == [] and w.disks() == [], (w.machines(), w.disks())
    (note,) = notes(done.err, DELETED)
    assert note["names"] == left, done.err
    assert ended_clean(w) == [], done


def test_machines_left_in_two_zones_are_deleted_one_call_a_zone(w: GoogleWorld) -> None:
    w.script_cluster(stop_misses=["running", "stopped"], zones=[ZONE, f"{REGION}-b"])
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    by_zone = {n["zone"]: n["name"] for n in w.cluster()["nodes"]}
    assert sorted(deletes(w)) == sorted((zone, [name]) for zone, name in by_zone.items()), w.gcloud_argvs()
    (note,) = notes(done.err, DELETED)
    assert note["n"] == "2" and sorted(note["names"].split(", ")) == sorted(by_zone.values()), done.err
    assert "were still in" in note.group(0) and "deleted them with" in note.group(0), done.err
    assert w.machines() == [] and ended_clean(w) == [], done


def test_every_page_of_the_names_is_read(w: GoogleWorld) -> None:
    w.script_cluster(stop_misses=["running", "running", "running"], nodes_page=1)
    w.gcloud_state(quota={"limit": 64, "usage": 0})
    w.write_spec(table=gcp_table(nodes=3))
    done = w.sweep()
    assert done.code == 0, done
    assert deleted_names(w) == sorted(w.node_names()) and len(w.node_names()) == 3, deletes(w)
    assert w.machines() == [], w.machines()


def test_a_machine_launched_while_the_stop_answered_is_deleted(held: GoogleWorld) -> None:
    held.script_cluster(start_hangs=True, launch_in_flight={"nodes": 1})
    hold_spec(held, nodes=2, **GCP)
    proc = held.spawn()
    wait_for(lambda: sum(n["status"] == "BOOTING" for n in held.cluster()["nodes"]) == 2
             or proc.poll() is not None, 120, "the boot")
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 130, (out, err)
    assert "Traceback" not in err, err
    (late,) = [n["name"] for n in held.cluster()["nodes"] if n.get("was") == "ORPHAN"]
    assert deletes(held) == [(ZONE, [late])], held.gcloud_argvs()
    assert held.machines() == [], held.machines()
    (note,) = notes(err, DELETED)
    assert (note["whose"], note["names"]) == ("this sweep", late), err
    assert ended_clean(held) == [], err
    assert held.ledger()[-1]["ended"] == "cancelled", held.ledger()


def test_machines_the_software_is_still_deleting_are_waited_for_and_not_deleted_again(w: GoogleWorld) -> None:
    w.script_cluster(delete_s=1.5)
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    assert deletes(w) == [] and not notes(done.err, DELETED), (deletes(w), done.err)
    assert len(calls_of(w, "compute", "instances", "list")) >= 2, "the stop did not read the cloud again"
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    stop = route_time(w, "POST /v1/management/cluster/stop")
    assert float(record["stopped_at"]) >= stop + 1.5 - 0.2, (record, stop)
    assert w.machines() == [] and ended_clean(w) == [], done


def test_a_delete_that_takes_a_while_is_waited_for(w: GoogleWorld) -> None:
    w.script_cluster(stop_misses=["running"], delete_s=1.5)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (asked,) = calls_of(w, "compute", "instances", "delete")
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    assert float(record["stopped_at"]) >= asked["time"] + 1.5 - 0.2, (record, asked["time"])
    assert w.machines() == [] and len(notes(done.err, DELETED)) == 1, done.err


def test_a_machine_still_listed_when_the_wait_ends_is_not_confirmed(w: GoogleWorld) -> None:
    w.set_constant("_GCP_WAIT_S", 1.5)
    w.script_cluster(stop_misses=["running"], delete_never=True)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 3, done
    assert len(done.errors) == 1 and (m := UNCONFIRMED.match(done.errors[0])) and m["listed"] == "1", done
    assert "next: poisson-prove where" in done.out + done.err, done
    record = w.record()
    assert record is not None and record["state"] == "stopping", record
    assert w.ledger()[-1]["ended"] == "error", w.ledger()
    assert [m["state"] for m in w.machines()] == ["STOPPING"], w.machines()
    wait_for(lambda: not any(alive(c["pid"]) for c in w.gcloud_calls()), 10, "gcloud to be ended")
    # A second look, the machine gone by then, finishes it.
    w.script_cluster()
    again = w.run("where")
    assert again.code == 0, again
    record = w.record()
    assert record is not None and record["state"] == "stopped", record


def test_a_delete_gcloud_answered_is_not_confirmed_while_the_machine_is_listed(w: GoogleWorld) -> None:
    w.set_constant("_GCP_WAIT_S", 1.5)
    w.gcloud_state(delete="early")
    w.script_cluster(stop_misses=["running"], delete_never=True)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 3, done
    assert len(done.errors) == 1 and (m := UNCONFIRMED.match(done.errors[0])) and m["listed"] == "1", done
    assert len(deletes(w)) == 1, deletes(w)
    assert [m["state"] for m in w.machines()] == ["STOPPING"], w.machines()
    assert notes(done.err, DELETED) == [], "a machine still listed was said to be deleted"
    record = w.record()
    assert record is not None and record["state"] == "stopping", record


def test_the_wait_ends_at_its_limit(w: GoogleWorld) -> None:
    w.set_constant("_GCP_WAIT_S", 1.0)
    w.script_cluster(delete_never=True)
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 3, done
    assert len(done.errors) == 1 and (m := UNCONFIRMED.match(done.errors[0])) and m["listed"] == "2", done
    first = min(c["time"] for c in calls_of(w, "compute", "instances", "list"))
    closed = next(e for e in w.ledger() if e["event"] == "close")
    assert closed["end"] - first < 30, "the wait did not end at its limit"
    assert deletes(w) == [], "a machine already being deleted was deleted again"


def test_a_delete_the_project_refuses_is_not_confirmed_and_where_finishes_it(w: GoogleWorld) -> None:
    w.set_constant("_GCP_WAIT_S", 1.0)
    w.gcloud_state(delete="denied")
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 3, done
    assert len(done.errors) == 1 and (m := UNCONFIRMED.match(done.errors[0])) and m["listed"] == "1", done
    record = w.record()
    assert record is not None and record["state"] == "stopping", record
    name = run_name(w, record["run_id"])
    (left,) = [m["name"] for m in w.machines()]
    w.gcloud_state(delete=None)
    w.script_cluster()
    again = w.run("where")
    assert again.code == 0, again
    assert w.machines() == [], w.machines()
    (note,) = notes(again.err, DELETED)
    assert (note["whose"], note["names"]) == (f'the sweep of "{name}"', left), again.err
    record = w.record()
    assert record is not None and record["state"] == "stopped", record


def test_a_cloud_that_cannot_be_read_leaves_the_result_with_one_note(w: GoogleWorld) -> None:
    w.gcloud_state(list="denied")
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (note,) = notes(done.err, UNREAD)
    assert note.group(0).endswith("; poisson-prove where checks again"), done.err
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    assert deletes(w) == [], deletes(w)


@pytest.mark.parametrize("ending", ["coordinator-failed", "settings-refused", "nodes-of-another"])
def test_the_cloud_is_not_asked_about_a_sweep_that_asked_for_no_node(w: GoogleWorld, ending: str) -> None:
    if ending == "coordinator-failed":
        w.script_cluster(head_fails="HEAD_UNREACHABLE: the head did not become ready")
    elif ending == "settings-refused":
        # The coordinator is up and is stopped again; the cluster was never asked to start.
        w.script_cluster(settings_fails={"code": "PROVIDER_ERROR", "message": "settings refused"})
    else:
        w.script_cluster(preexisting=[{"status": "READY"}])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 1, done
    assert calls_of(w, "compute", "instances") == [] and calls_of(w, "compute", "disks") == [], w.gcloud_argvs()
    if ending == "nodes-of-another":
        assert done.errors == ["error: the cluster on this Google Cloud project has nodes or jobs Prove did "
                               "not start; Prove does not change or stop what it did not start"], done
        assert len(w.listed_nodes()) == 1, "a node Prove did not start was touched"
    assert w.run("where").code == 0
    assert calls_of(w, "compute", "instances") == [], w.gcloud_argvs()


# ---------- every state but one is a machine that is still there ----------

#: Every state Google Cloud lists a machine in but STOPPING: each is a machine that exists.
STILL_THERE = ["PROVISIONING", "STAGING", "RUNNING", "SUSPENDING", "SUSPENDED", "REPAIRING", "TERMINATED"]


@pytest.mark.parametrize("state", STILL_THERE)
def test_a_machine_the_stop_left_in_any_state_is_deleted(w: GoogleWorld, state: str) -> None:
    w.script_cluster(stop_misses=["running"], left_state=state)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (left,) = [n["name"] for n in w.cluster()["nodes"] if n.get("was") == "ORPHAN"]
    assert deletes(w) == [(ZONE, [left])], f"{state}: {w.gcloud_argvs()}"
    assert w.machines() == [] and w.disks() == [], (w.machines(), w.disks())
    (note,) = notes(done.err, DELETED)
    assert note["names"] == left, done.err
    assert ended_clean(w) == [], done


@pytest.mark.parametrize("state", STILL_THERE)
def test_where_deletes_a_machine_of_the_sweeps_in_any_state(w: GoogleWorld, state: str) -> None:
    w.write_spec(table=gcp_table())
    assert w.sweep().code == 0
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    left = w.add_machine(sorted(record["node_names"])[0], created=float(record["stopped_at"]) - 0.01, gce=state)
    assert [m["state"] for m in w.machines()] == [state], w.machines()
    done = w.run("where")
    assert done.code == 0, done
    assert deletes(w) == [(ZONE, [left])], f"{state}: {w.gcloud_argvs()}"
    assert w.machines() == [] and len(notes(done.err, DELETED)) == 1, (w.machines(), done.err)


def test_a_machine_that_was_stopping_and_came_to_rest_stopped_is_deleted_then(w: GoogleWorld) -> None:
    """A node that powers itself off is listed as STOPPING first. It is on its way to stopped, not
    to deleted: once it rests, it is still there and its disk is billed."""
    w.script_cluster(stop_misses=["stopping"], rest_s=1.5)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (left,) = [n["name"] for n in w.cluster()["nodes"] if n.get("was") == "SELF_STOPPED"]
    (asked,) = calls_of(w, "compute", "instances", "delete")
    assert deletes(w) == [(ZONE, [left])], w.gcloud_argvs()
    stop = route_time(w, "POST /v1/management/cluster/stop")
    assert asked["time"] >= stop + 1.5 - 0.2, "a machine listed as STOPPING was deleted a second time"
    assert w.machines() == [] and w.disks() == [], (w.machines(), w.disks())
    (note,) = notes(done.err, DELETED)
    assert note["names"] == left, done.err
    assert ended_clean(w) == [], done


# ---------- a launch the cloud has not shown yet ----------


def test_the_wait_for_a_launch_that_has_not_shown_is_thirty_seconds() -> None:
    assert cloud_module()._GCP_LATE_S == 30.0  # noqa: SLF001


def _interrupted_in_the_boot(held: GoogleWorld, **script: Any) -> tuple[int, str, str]:
    """Ctrl-C while two nodes boot, one more launch in flight when the software's stop answers."""
    held.script_cluster(start_hangs=True, launch_in_flight={"nodes": 1}, **script)
    hold_spec(held, nodes=2, **GCP)
    proc = held.spawn()
    wait_for(lambda: sum(n["status"] == "BOOTING" for n in held.cluster()["nodes"]) == 2
             or proc.poll() is not None, 120, "the boot")
    os.killpg(proc.pid, signal.SIGINT)
    return finish(proc)


def test_a_launch_the_cloud_shows_after_the_coordinator_stopped_is_waited_for_and_deleted(
        held: GoogleWorld) -> None:
    """The first read of the cloud is empty: the launch that was in flight shows two seconds on."""
    held.set_constant("_GCP_LATE_S", 10.0)
    code, out, err = _interrupted_in_the_boot(held, late_s=2.0)
    assert code == 130, (out, err)
    (late,) = [n["name"] for n in held.cluster()["nodes"] if n.get("was") == "ORPHAN"]
    assert deletes(held) == [(ZONE, [late])], held.gcloud_argvs()
    (asked,) = calls_of(held, "compute", "instances", "delete")
    assert asked["time"] >= route_time(held, "POST /v1/management/cluster/stop") + 2.0 - 0.2, asked
    assert held.machines() == [], held.machines()
    (note,) = notes(err, DELETED)
    assert (note["whose"], note["names"]) == ("this sweep", late), err
    assert ended_clean(held) == [], err


def test_a_machine_a_refused_start_left_that_shows_late_is_waited_for_and_deleted(w: GoogleWorld) -> None:
    w.set_constant("_GCP_LATE_S", 10.0)
    w.script_cluster(start_fails_after={"nodes": 1, "unlisted": 1, "message": STARTS["quota"][0]}, late_s=2.0)
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code in (1, 3), done
    assert lines(done) == STARTS["quota"][1], done
    (late,) = [n["name"] for n in w.cluster()["nodes"] if n.get("was") == "ORPHAN"]
    assert deletes(w) == [(ZONE, [late])], w.gcloud_argvs()
    (asked,) = calls_of(w, "compute", "instances", "delete")
    assert asked["time"] >= route_time(w, "POST /v1/management/cluster/stop") + 2.0 - 0.2, asked
    assert w.machines() == [], w.machines()
    (note,) = notes(done.err, DELETED)
    assert (note["whose"], note["names"]) == ("this sweep", late), done.err
    assert ended_clean(w) == [], done


def test_a_launch_that_shows_after_the_wait_is_deleted_by_where(held: GoogleWorld) -> None:
    held.set_constant("_GCP_LATE_S", 1.5)
    code, out, err = _interrupted_in_the_boot(held, late_s=5.0)
    assert code == 130, (out, err)
    assert deletes(held) == [] and not notes(err, DELETED), (deletes(held), err)
    record = held.record()
    assert record is not None and record["state"] == "stopped", record
    assert float(record["stopped_at"]) >= route_time(held, "head stop") + 1.5 - 0.2, \
        "the first empty read was believed while a launch had not shown"
    (late,) = [n["name"] for n in held.cluster()["nodes"] if n["status"] == "ORPHAN"]
    assert late in record["node_names"], record
    wait_for(lambda: [m["name"] for m in held.machines()] == [late], 30, "the launch to show")
    done = held.run("where")
    assert done.code == 0, done
    assert deletes(held) == [(ZONE, [late])] and held.machines() == [], (deletes(held), held.machines())
    (note,) = notes(done.err, DELETED)
    assert note["whose"].startswith('the sweep of "') and note["names"] == late, done.err


@pytest.mark.parametrize("left", ["nothing", "one-machine"])
def test_a_stop_whose_machines_were_all_up_is_not_made_to_wait(w: GoogleWorld, left: str) -> None:
    """Every name the stop answers was in the record once the cluster was up, so nothing can
    still be on its way: the first empty read confirms the stop."""
    w.set_constant("_GCP_LATE_S", 15.0)
    if left == "one-machine":
        w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep()
    assert done.code == 0, done
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    assert float(record["stopped_at"]) - route_time(w, "head stop") < 7.5, "a stop with no launch in flight waited"
    assert len(deletes(w)) == (1 if left == "one-machine" else 0) and w.machines() == [], deletes(w)


# ---------- a read of the cloud that fails ----------


def test_the_cloud_is_read_once_more_when_the_wait_has_ended(w: GoogleWorld) -> None:
    """A delete that deletes and never answers takes the whole wait, as a machine asleep through
    it would. The one read after the wait shows the machine gone."""
    w.set_constant("_GCP_WAIT_S", 1.5)
    w.gcloud_state(delete="silent")
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (asked,) = calls_of(w, "compute", "instances", "delete")
    reads = calls_of(w, "compute", "instances", "list")
    assert any(c["time"] >= asked["time"] + 1.5 - 0.2 for c in reads), "no read after the wait's end"
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    assert w.machines() == [] and len(notes(done.err, DELETED)) == 1, (w.machines(), done.err)
    wait_for(lambda: not any(alive(c["pid"]) for c in w.gcloud_calls()), 10, "gcloud to be ended")


@pytest.mark.parametrize("fails", [[1], [1, 2], [2]])
def test_a_read_that_fails_and_then_works_is_tried_again(w: GoogleWorld, fails: list[int]) -> None:
    w.gcloud_state(instances_list={"fail": fails})
    w.script_cluster(stop_misses=["running"], delete_s=0.5)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (left,) = [n["name"] for n in w.cluster()["nodes"] if n.get("was") == "ORPHAN"]
    assert deletes(w) == [(ZONE, [left])] and w.machines() == [], (deletes(w), w.machines())
    assert len(notes(done.err, DELETED)) == 1 and not notes(done.err, UNREAD), done.err
    record = w.record()
    assert record is not None and record["state"] == "stopped", record


def test_machines_that_were_never_read_are_a_note_after_three_tries(w: GoogleWorld) -> None:
    w.gcloud_state(instances_list={"fail_from": 1})
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    assert len(calls_of(w, "compute", "instances", "list")) == 3, w.gcloud_argvs()
    assert len(notes(done.err, UNREAD)) == 1 and not notes(done.err, DISKS_UNREAD), done.err
    assert deletes(w) == [] and done.errors == [], done
    record = w.record()
    assert record is not None and record["state"] == "stopped", record


def test_a_machine_that_was_listed_and_then_could_not_be_read_is_not_confirmed(w: GoogleWorld) -> None:
    """The delete answers, and no read of the cloud works after it: the list confirms a stop,
    and there is no list."""
    w.set_constant("_GCP_WAIT_S", 1.5)
    w.gcloud_state(instances_list={"fail_from": 2})
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 3, done
    assert len(done.errors) == 1 and (m := UNSEEN.match(done.errors[0])) and m["listed"] == "1", done
    assert no_other_clouds_words(done.out + done.err) == [], done
    assert done.nexts[-1] == "next: poisson-prove where", done
    assert notes(done.err, DELETED) == [] and notes(done.err, UNREAD) == [], done.err
    record = w.record()
    assert record is not None and record["state"] == "stopping", record
    assert w.ledger()[-1]["ended"] == "error", w.ledger()
    reads = calls_of(w, "compute", "instances", "list")
    assert reads[-1]["time"] >= reads[0]["time"] + 1.5 - 0.2, "the read was not tried to the wait's end"
    # The cloud can be read again: where finishes it.
    w.gcloud_state(instances_list=None)
    w.script_cluster()
    again = w.run("where")
    assert again.code == 0, again
    record = w.record()
    assert record is not None and record["state"] == "stopped", record


def test_disks_that_cannot_be_read_are_a_note_of_their_own_after_three_tries(w: GoogleWorld) -> None:
    w.gcloud_state(disks_list={"fail_from": 1})
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    assert len(calls_of(w, "compute", "disks", "list")) == 3, w.gcloud_argvs()
    (note,) = notes(done.err, DISKS_UNREAD)
    assert note.group(0).endswith("; poisson-prove where checks again"), done.err
    assert no_other_clouds_words(done.out + done.err) == [], done
    assert not notes(done.err, UNREAD) and len(notes(done.err, DELETED)) == 1 and done.errors == [], done.err
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    assert w.machines() == [], w.machines()


def test_a_read_of_the_disks_that_fails_once_is_tried_again(w: GoogleWorld) -> None:
    w.set_constant("_GCP_WAIT_S", 1.5)
    w.gcloud_state(disks_list={"fail": [1]})
    w.script_cluster(disks_stay=True, stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 3, done
    assert len(done.errors) == 1 and DISK_LEFT.match(done.errors[0]), done
    assert not notes(done.err, DISKS_UNREAD), done.err
    record = w.record()
    assert record is not None and record["state"] == "stopping", record


@pytest.mark.parametrize("ending", ["ctrl-c-in-the-boot", "a-refused-start"])
def test_a_first_read_that_fails_does_not_end_the_wait_for_a_launch(held: GoogleWorld, ending: str) -> None:
    held.set_constant("_GCP_LATE_S", 10.0)
    held.gcloud_state(instances_list={"fail": [1]})
    if ending == "ctrl-c-in-the-boot":
        code, out, err = _interrupted_in_the_boot(held, late_s=2.0)
        assert code == 130, (out, err)
    else:
        held.script_cluster(start_fails_after={"nodes": 1, "unlisted": 1, "message": STARTS["quota"][0]},
                            late_s=2.0)
        held.write_spec(table=gcp_table(nodes=2))
        done = held.sweep()
        code, err = done.code, done.err
        assert code in (1, 3), done
    assert len(deleted_names(held)) == 1 and held.machines() == [], (deletes(held), held.machines())
    assert len(notes(err, DELETED)) == 1 and not notes(err, UNREAD), err
    assert ended_clean(held) == [], err


@pytest.mark.parametrize("reads", ["fail-once", "never-work"])
def test_where_after_a_confirmed_stop_tries_a_failed_read_again_and_says_when_none_worked(
        w: GoogleWorld, reads: str) -> None:
    w.write_spec(table=gcp_table())
    assert w.sweep().code == 0
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    kept = w.record_path().read_bytes()
    left = w.add_machine(sorted(record["node_names"])[0], created=float(record["stopped_at"]) - 0.01)
    asked = len(calls_of(w, "compute", "instances", "list"))
    w.gcloud_state(instances_list={"fail": [asked + 1]} if reads == "fail-once" else {"fail_from": asked + 1})
    done = w.run("where")
    assert done.code == 0 and done.errors == [], done
    assert no_other_clouds_words(done.out + done.err) == [], done
    if reads == "fail-once":
        assert deletes(w) == [(ZONE, [left])] and w.machines() == [] and len(notes(done.err, DELETED)) == 1, done
        return
    assert len(calls_of(w, "compute", "instances", "list")) == asked + 3, w.gcloud_argvs()
    assert len(notes(done.err, UNREAD)) == 1 and deletes(w) == [], done
    assert [m["name"] for m in w.machines()] == [left] and w.record_path().read_bytes() == kept
    # The cloud can be read again: the machine is found and deleted.
    w.gcloud_state(instances_list=None)
    again = w.run("where")
    assert again.code == 0 and deletes(w) == [(ZONE, [left])] and w.machines() == [], again


@pytest.mark.parametrize("by", ["where", "next-sweep"])
def test_a_stop_that_was_not_confirmed_is_not_closed_while_the_cloud_cannot_be_read(w: GoogleWorld, by: str) -> None:
    w.set_constant("_GCP_WAIT_S", 1.5)
    w.gcloud_state(delete="denied")
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table(stop_cost=20.0, max_cost=20.0))
    first = w.sweep()
    assert first.code == 3 and len(first.errors) == 1 and UNCONFIRMED.match(first.errors[0]), first
    name = run_name(w, w.record()["run_id"])  # type: ignore[index]
    w.gcloud_state(delete=None, instances_list={"fail_from": len(calls_of(w, "compute", "instances", "list")) + 1})
    w.script_cluster()
    record, ledger = w.record_path().read_bytes(), (w.root / "ledger.jsonl").read_bytes()
    tried = len(deletes(w))
    done = w.run("where") if by == "where" else w.sweep()
    assert done.code == (3 if by == "where" else 1), done
    assert len(done.errors) == 1 and (m := UNREAD_DIED.match(done.errors[0])) and m["name"] == name, done
    if by == "next-sweep":
        assert done.nexts == ["next: poisson-prove where"], done
    assert w.record_path().read_bytes() == record and (w.root / "ledger.jsonl").read_bytes() == ledger
    assert len(deletes(w)) == tried and len(w.machines()) == 1, (deletes(w), w.machines())
    assert no_other_clouds_words(done.out + done.err) == [], done
    w.gcloud_state(instances_list=None)
    again = w.run("where")
    assert again.code == 0 and w.machines() == [], again
    record_after = w.record()
    assert record_after is not None and record_after["state"] == "stopped", record_after


def test_a_late_launch_that_no_read_could_show_is_a_note(held: GoogleWorld) -> None:
    """The first read works and shows nothing; a launch has not shown; no later read works. No
    machine was ever seen, so the result stands, with the note."""
    held.set_constant("_GCP_LATE_S", 1.5)
    held.gcloud_state(instances_list={"fail_from": 2})
    code, out, err = _interrupted_in_the_boot(held, late_s=60.0)
    assert code == 130, (out, err)
    assert len(notes(err, UNREAD)) == 1 and not [x for x in err.splitlines() if x.startswith("error:")], err
    assert len(calls_of(held, "compute", "instances", "list")) >= 2, held.gcloud_argvs()
    record = held.record()
    assert record is not None and record["state"] == "stopped", record
    assert float(record["stopped_at"]) >= route_time(held, "head stop") + 1.5 - 0.2, record


# ---------- which machines are never touched ----------

NEVER = ["another-clusters", "another-region", "untagged", "another-name"]


def _a_machine_beside(w: GoogleWorld, case: str, record: dict[str, Any]) -> str:
    """One machine in the project after a clean sweep, like the sweep's own in every way but one."""
    recorded = sorted(record["node_names"])[0]
    inside = float(record["stopped_at"]) - 0.01
    if case == "own":
        return w.add_machine(recorded, created=inside)
    if case == "another-clusters":
        return w.add_machine("burla-node-0ther001", created=inside)
    if case == "another-region":
        return w.add_machine(recorded, created=inside, zone="us-east1-b")
    if case == "untagged":
        return w.add_machine(recorded, created=inside, tags=("web",))
    assert case == "another-name"
    path = w.xdg / "poisson-prove" / "cloud" / f"gcp-{PROJECT}.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["node_names"] = [*body["node_names"], "web-server-1"]
    path.write_text(json.dumps(body), encoding="utf-8")
    return w.add_machine("web-server-1", created=inside)


@pytest.mark.parametrize("case", NEVER)
@pytest.mark.parametrize("by", ["where", "next-sweep"])
def test_a_machine_that_is_not_the_sweeps_own_is_never_touched(w: GoogleWorld, case: str, by: str) -> None:
    w.write_spec(table=gcp_table())
    assert w.sweep().code == 0
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    beside = _a_machine_beside(w, case, record)
    time.sleep(0.4)
    done = w.run("where") if by == "where" else w.sweep()
    assert done.code == 0, done
    assert deletes(w) == [], f"{case}: {deletes(w)}"
    assert [m["name"] for m in w.machines()] == [beside], w.machines()
    assert not notes(done.err, DELETED) and done.errors == [], done


def test_another_clusters_machine_made_during_the_sweep_is_left_running(held: GoogleWorld) -> None:
    proc = start_held(held, nodes=1, **GCP)
    theirs = held.add_machine("burla-node-0ther001", created=time.time())
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 130, (out, err)
    assert deletes(held) == [], deletes(held)
    assert [(m["name"], m["state"]) for m in held.machines()] == [(theirs, "RUNNING")], held.machines()
    assert not notes(err, DELETED) and not [x for x in err.splitlines() if x.startswith("error:")], err
    assert ended_clean(held) == [], err


# ---------- a recorded name says whose a machine is, and the clock does not ----------

#: Google's clock against this machine's, in seconds: a creation time that far before the
#: sweep's window (this machine's clock is fast) or after it (slow).
CLOCKS = {"90-s-fast": -90.0, "20-min-fast": -1200.0, "90-s-slow": 90.0, "20-min-slow": 1200.0}


@pytest.mark.parametrize("clock", list(CLOCKS))
@pytest.mark.parametrize("by", ["where", "next-sweep"])
def test_a_recorded_name_made_outside_the_window_is_the_sweeps_own_and_is_deleted(
        w: GoogleWorld, clock: str, by: str) -> None:
    w.write_spec(table=gcp_table())
    assert w.sweep().code == 0
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    name = run_name(w, record["run_id"])
    out = CLOCKS[clock]
    edge = float(record["started_at"]) if out < 0 else float(record["stopped_at"])
    left = w.add_machine(sorted(record["node_names"])[0], created=edge + out)
    done = w.run("where") if by == "where" else w.sweep()
    assert done.code == 0, done
    assert deletes(w) == [(ZONE, [left])], f"{clock}: {w.gcloud_argvs()}"
    assert w.machines() == [] and w.disks() == [], (w.machines(), w.disks())
    (note,) = notes(done.err, DELETED)
    assert (note["whose"], note["names"]) == (f'the sweep of "{name}"', left), done.err


@pytest.mark.parametrize("clock", list(CLOCKS))
def test_a_machine_the_stop_left_is_deleted_whatever_the_two_clocks_say(held: GoogleWorld, clock: str) -> None:
    held.script_cluster(stop_misses=["running"])
    proc = start_held(held, nodes=1, **GCP)
    (own,) = held.node_names()
    record = held.record()
    assert record is not None
    out = CLOCKS[clock]
    held.change_nodes(created_at=(float(record["started_at"]) if out < 0 else time.time()) + out)
    os.killpg(proc.pid, signal.SIGINT)
    code, said, err = finish(proc)
    assert code == 130, (said, err)
    assert deletes(held) == [(ZONE, [own])], f"{clock}: {held.gcloud_argvs()}"
    assert held.machines() == [], held.machines()
    (note,) = notes(err, DELETED)
    assert (note["whose"], note["names"]) == ("this sweep", own), err
    assert ended_clean(held) == [], err


ENDINGS = ["a-machine-left-running", "a-launch-in-flight", "a-refused-start", "one-that-will-not-go",
           "a-sweep-that-died", "a-launch-that-showed-after-the-wait"]


@pytest.mark.parametrize("clock", [-1200.0, 1200.0], ids=["google-20-min-behind", "google-20-min-ahead"])
@pytest.mark.parametrize("ending", ENDINGS)
def test_each_ending_is_the_same_with_googles_clock_twenty_minutes_from_this_machines(
        held: GoogleWorld, ending: str, clock: float) -> None:
    """Every machine the software launches carries a creation time that far outside the sweep's
    window. Each ending of a stop finds its machines by their names all the same."""
    if ending == "a-machine-left-running":
        held.script_cluster(stop_misses=["running"], google_clock_s=clock)
        held.write_spec(table=gcp_table())
        done = held.sweep()
        assert done.code == 0 and len(deletes(held)) == 1 and len(notes(done.err, DELETED)) == 1, done
    elif ending == "a-launch-in-flight":
        code, out, err = _interrupted_in_the_boot(held, google_clock_s=clock)
        assert code == 130 and len(deleted_names(held)) == 1 and len(notes(err, DELETED)) == 1, (out, err)
    elif ending == "a-refused-start":
        held.script_cluster(start_fails_after={"nodes": 1, "unlisted": 1, "message": STARTS["quota"][0]},
                            google_clock_s=clock)
        held.write_spec(table=gcp_table(nodes=2))
        done = held.sweep()
        assert done.code in (1, 3) and len(deleted_names(held)) == 1 and len(notes(done.err, DELETED)) == 1, done
    elif ending == "one-that-will-not-go":
        held.set_constant("_GCP_WAIT_S", 1.5)
        held.script_cluster(stop_misses=["running"], delete_never=True, google_clock_s=clock)
        held.write_spec(table=gcp_table())
        done = held.sweep()
        assert done.code == 3 and len(done.errors) == 1 and UNCONFIRMED.match(done.errors[0]), done
        record = held.record()
        assert record is not None and record["state"] == "stopping", record
        wait_for(lambda: not any(alive(c["pid"]) for c in held.gcloud_calls()), 10, "gcloud to be ended")
        return
    elif ending == "a-sweep-that-died":
        _, stopped = _dies_with_its_coordinator(held, nodes=1)
        held.script_cluster(nodes_forgotten=True, google_clock_s=clock)
        done = held.run("where")
        assert done.code == 0 and deleted_names(held) == stopped and len(notes(done.err, DELETED)) == 1, done
    else:
        held.set_constant("_GCP_LATE_S", 1.5)
        code, out, err = _interrupted_in_the_boot(held, late_s=5.0, google_clock_s=clock)
        assert code == 130 and deletes(held) == [], (out, err)
        wait_for(lambda: len(held.machines()) == 1, 30, "the launch to show")
        done = held.run("where")
        assert done.code == 0 and len(deleted_names(held)) == 1 and len(notes(done.err, DELETED)) == 1, done
    assert held.machines() == [] and held.disks() == [], (held.machines(), held.disks())
    record = held.record()
    assert record is not None and record["state"] == "stopped", record


#: With a list of names that is not whole, a machine of unknown name could be the sweep's this
#: far outside the window, each way: nine minutes is inside it and eleven is not.
NEAR, FAR = 9 * 60.0, 11 * 60.0


@pytest.mark.parametrize("by", ["stop", "where"])
def test_with_a_list_that_is_not_whole_the_window_says_which_unknown_machines_are_named(
        held: GoogleWorld, by: str) -> None:
    held.script_cluster(nodes_fails=NO_NAMES)
    proc = start_held(held, nodes=1, **GCP)
    if by == "where":
        os.killpg(proc.pid, signal.SIGINT)
        code, said, err = finish(proc)
        assert code == 130, (said, err)
    record = held.record()
    assert record is not None and not record.get("node_names"), record
    start = float(record["started_at"])
    end = float(record["stopped_at"]) if by == "where" else time.time()
    near = [held.add_machine("burla-node-0ea40001", created=start - NEAR),
            held.add_machine("burla-node-0ea40002", created=end + NEAR)]
    far = [held.add_machine("burla-node-0fa40001", created=start - FAR),
           held.add_machine("burla-node-0fa40002", created=end + FAR)]
    if by == "where":
        done = held.run("where")
        code, err = done.code, done.err
    else:
        os.killpg(proc.pid, signal.SIGINT)
        code, said, err = finish(proc)
    assert code == 3, err
    errors = [line for line in err.splitlines() if line.startswith("error:")]
    assert len(errors) == 1 and (m := MAY_BE_LEFT.match(errors[0])), err
    assert m["n"] == "2" and sorted(m["names"].split(", ")) == sorted(near), errors
    assert "they are" in errors[0] and "so it did not delete them" in errors[0], errors
    assert no_other_clouds_words(err) == [], err
    assert deletes(held) == [], deletes(held)
    assert sorted(x["name"] for x in held.machines()) == sorted(near + far), held.machines()


# ---------- when the names cannot be read ----------

NO_NAMES = {"code": "TRANSPORT_ERROR", "message": "the node list did not answer"}


def test_without_the_names_and_with_nothing_left_the_stop_is_confirmed(w: GoogleWorld) -> None:
    w.script_cluster(nodes_fails=NO_NAMES)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    assert deletes(w) == [] and done.errors == [], done
    record = w.record()
    assert record is not None and record["state"] == "stopped" and not record.get("node_names"), record


def test_without_the_names_nothing_is_deleted_by_guess(w: GoogleWorld) -> None:
    w.script_cluster(nodes_fails=NO_NAMES, stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 3, done
    (left,) = [m["name"] for m in w.machines()]
    assert len(done.errors) == 1 and (m := MAY_BE_LEFT.match(done.errors[0])), done
    assert (m["n"], m["whose"], m["names"]) == ("1", "this sweep", left), done.errors
    assert "it is this sweep's own, so it did not delete it" in done.errors[0], done.errors
    assert "next: poisson-prove where" in done.out + done.err, done
    assert deletes(w) == [] and [x["state"] for x in w.machines()] == ["RUNNING"], (deletes(w), w.machines())
    record = w.record()
    assert record is not None and record["state"] == "stopping", record
    assert w.ledger()[-1]["ended"] == "error", w.ledger()
    # The names can be read again: where asks for them and deletes the machine.
    w.script_cluster()
    again = w.run("where")
    assert again.code == 0, again
    assert deletes(w) == [(ZONE, [left])] and w.machines() == [], (deletes(w), w.machines())
    assert len(notes(again.err, DELETED)) == 1, again.err


# ---------- the next sweep and bare where ----------


@pytest.mark.parametrize("by", ["where", "next-sweep"])
def test_a_machine_the_cloud_showed_late_is_deleted_by_where_or_the_next_sweep(w: GoogleWorld, by: str) -> None:
    w.write_spec(table=gcp_table())
    assert w.sweep().code == 0
    record = w.record()
    assert record is not None
    name = run_name(w, record["run_id"])
    late = _a_machine_beside(w, "own", record)
    before = time.time()
    done = w.run("where") if by == "where" else w.sweep()
    assert done.code == 0, done
    assert deletes(w) == [(ZONE, [late])], w.gcloud_argvs()
    assert w.machines() == [], w.machines()
    (note,) = notes(done.err, DELETED)
    assert (note["whose"], note["names"]) == (f'the sweep of "{name}"', late), done.err
    if by == "next-sweep":
        (asked,) = calls_of(w, "compute", "instances", "delete")
        assert asked["time"] < route_time(w, "head start", after=before), \
            "the next sweep started its coordinator before it deleted the last sweep's machine"


def test_a_sweep_that_died_with_its_coordinator_leaves_stopped_machines_and_where_deletes_them(
        held: GoogleWorld) -> None:
    """Prove and the coordinator are killed mid-job. The nodes lose their coordinator and power
    off: on Google Cloud they stay, stopped, with their disks."""
    proc = start_held(held, nodes=2, **GCP)
    run = the_run(held)
    name = run_name(held, run)
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=30)
    for head in held.alive_heads():
        os.kill(head, signal.SIGKILL)
        wait_for(lambda head=head: not alive(head), 10, "the coordinator to die")
    stopped = held.stop_themselves()
    assert sorted(m["state"] for m in held.machines()) == ["TERMINATED", "TERMINATED"], held.machines()
    assert sorted(held.disks()) == sorted(stopped), held.disks()
    done = held.run("where")
    assert done.code == 0, done
    assert deleted_names(held) == sorted(stopped), deletes(held)
    assert held.machines() == [] and held.disks() == [], (held.machines(), held.disks())
    (note,) = notes(done.err, DELETED)
    assert note["whose"] == f'the sweep of "{name}"' and sorted(note["names"].split(", ")) == sorted(stopped)
    assert len(notes(done.err, HAD_NOT_STOPPED)) == 1, done.err
    (lost,) = [e for e in held.ledger() if e["event"] == "close" and e["run_id"] == run]
    assert lost["ended"] == "lost", lost
    record = held.record()
    assert record is not None and record["state"] == "stopped", record
    assert sorted(record["node_names"]) == sorted(stopped) and record["node_names_whole"] is True, record
    assert no_other_clouds_words(done.out + done.err) == [], done
    assert ended_clean(held) == [], done


def _dies_with_its_coordinator(held: GoogleWorld, nodes: int) -> tuple[str, list[str]]:
    """A sweep killed mid-job with its coordinator, its machines then stopped by themselves and
    the restarted software knowing none of their names. The sweep's name, and the machines'."""
    proc = start_held(held, nodes=nodes, **GCP)
    name = run_name(held, the_run(held))
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=30)
    for head in held.alive_heads():
        os.kill(head, signal.SIGKILL)
        wait_for(lambda head=head: not alive(head), 10, "the coordinator to die")
    stopped = held.stop_themselves()
    held.script_cluster(nodes_forgotten=True)
    return name, sorted(stopped)


def test_the_names_are_in_the_record_once_the_cluster_is_up(held: GoogleWorld) -> None:
    proc = start_held(held, nodes=2, **GCP)
    record = held.record()
    assert record is not None and record["state"] != "stopped", record
    assert sorted(record["node_names"]) == sorted(held.node_names()) and len(record["node_names"]) == 2, record
    assert record["node_names_whole"] is False, record
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 130, (out, err)
    record = held.record()
    assert record is not None and record["state"] == "stopped" and record["node_names_whole"] is True, record
    assert sorted(record["node_names"]) == sorted(held.node_names()), record
    assert ended_clean(held) == [], err


def test_a_sweep_that_died_is_finished_from_its_records_names_when_the_software_lost_them(
        held: GoogleWorld) -> None:
    name, stopped = _dies_with_its_coordinator(held, nodes=2)
    theirs = held.add_machine("burla-node-0ther001", created=time.time())
    done = held.run("where")
    assert done.code == 3, done
    assert deleted_names(held) == stopped, deletes(held)
    (note,) = notes(done.err, DELETED)
    assert note["whose"] == f'the sweep of "{name}"' and sorted(note["names"].split(", ")) == stopped
    # The record's list is not whole, so a machine it does not hold is named and left.
    assert len(done.errors) == 1 and (m := MAY_BE_LEFT.match(done.errors[0])), done
    assert (m["whose"], m["names"]) == (f'the sweep of "{name}"', theirs), done.errors
    assert [(x["name"], x["state"]) for x in held.machines()] == [(theirs, "RUNNING")], held.machines()
    assert held.alive_heads() == [], "the coordinator started to ask was left running"


def test_a_sweep_that_died_with_nothing_else_in_the_project_is_finished_from_its_record(
        held: GoogleWorld) -> None:
    name, stopped = _dies_with_its_coordinator(held, nodes=1)
    done = held.run("where")
    assert done.code == 0, done
    assert deleted_names(held) == stopped and held.machines() == [] and held.disks() == [], deletes(held)
    assert len(notes(done.err, DELETED)) == 1 and len(notes(done.err, HAD_NOT_STOPPED)) == 1, done.err
    record = held.record()
    assert record is not None and record["state"] == "stopped", record
    assert no_other_clouds_words(done.out + done.err) == [] and ended_clean(held) == [], done


def test_when_the_stop_cannot_read_the_names_the_records_are_deleted_and_any_other_is_named(
        held: GoogleWorld) -> None:
    held.script_cluster(stop_misses=["running"])
    proc = start_held(held, nodes=1, **GCP)
    (own,) = held.node_names()
    held.script_cluster(stop_misses=["running"], nodes_fails=NO_NAMES)
    other = held.add_machine("burla-node-1a7e0001", created=time.time())
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 3, (out, err)
    assert deletes(held) == [(ZONE, [own])], deletes(held)
    (note,) = notes(err, DELETED)
    assert note["names"] == own, note
    errors = [line for line in err.splitlines() if line.startswith("error:")]
    assert len(errors) == 1 and (m := MAY_BE_LEFT.match(errors[0])), err
    assert (m["whose"], m["names"]) == ("this sweep", other), errors
    assert [(x["name"], x["state"]) for x in held.machines()] == [(other, "RUNNING")], held.machines()
    record = held.record()
    assert record is not None and record["state"] == "stopping" and record["node_names_whole"] is False, record
    assert record["node_names"] == [own], record


def test_with_no_name_in_the_record_and_none_from_the_software_nothing_is_deleted(held: GoogleWorld) -> None:
    name, (stopped,) = _dies_with_its_coordinator(held, nodes=1)
    # As a sweep killed before its cluster was up leaves its record: with no name in it.
    path = held.xdg / "poisson-prove" / "cloud" / f"gcp-{PROJECT}.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    assert body.pop("node_names") == [stopped], body
    path.write_text(json.dumps(body), encoding="utf-8")
    done = held.run("where")
    assert done.code == 3, done
    assert len(done.errors) == 1 and (m := MAY_BE_LEFT.match(done.errors[0])), done
    assert (m["whose"], m["names"]) == (f'the sweep of "{name}"', stopped), done.errors
    assert "it is that sweep's own" in done.errors[0], done.errors
    assert deletes(held) == [] and [x["state"] for x in held.machines()] == ["TERMINATED"], held.machines()
    record = held.record()
    assert record is not None and record["state"] != "stopped", record
    assert held.alive_heads() == [], "the coordinator started to ask was left running"


# ---------- a sweep that died, and a cloud that cannot be read ----------


@pytest.mark.parametrize("by", ["where", "next-sweep"])
def test_a_sweep_that_died_is_not_closed_while_the_cloud_cannot_be_read(held: GoogleWorld, by: str) -> None:
    name, stopped = _dies_with_its_coordinator(held, nodes=1)
    held.gcloud_state(instances_list={"fail_from": 1})
    record, ledger = held.record_path().read_bytes(), (held.root / "ledger.jsonl").read_bytes()
    runs = [r["run_id"] for r in held.runs()]
    if by == "next-sweep":
        # A cap with room beside what the ledger holds open for the sweep that died.
        held.write_spec(table=gcp_table(stop_cost=20.0, max_cost=20.0))
    before = time.time()
    done = held.run("where") if by == "where" else held.sweep()
    assert done.code == (3 if by == "where" else 1), done
    assert len(done.errors) == 1 and (m := UNREAD_DIED.match(done.errors[0])) and m["name"] == name, done
    assert no_other_clouds_words(done.out + done.err) == [], done
    if by == "next-sweep":
        assert done.nexts == ["next: poisson-prove where"], done
    assert held.record_path().read_bytes() == record, "the record of the sweep that died was changed"
    assert (held.root / "ledger.jsonl").read_bytes() == ledger, "the ledger was written to"
    assert [r["run_id"] for r in held.runs()] == runs, "the refused sweep stored a run"
    assert deletes(held) == [] and not notes(done.err, HAD_NOT_STOPPED), (deletes(held), done.err)
    assert [x["state"] for x in held.machines()] == ["TERMINATED"], held.machines()
    asked = [e["route"] for e in held.management() if e["time"] > before]
    assert "POST /v1/management/cluster/start" not in asked and "PATCH /v1/management/settings" not in asked
    assert held.alive_heads() == [], "the coordinator started to ask was left running"
    # The cloud can be read again: where finishes the sweep and closes its line.
    held.gcloud_state(instances_list=None)
    again = held.run("where")
    assert again.code == 0, again
    assert deleted_names(held) == stopped and held.machines() == [], (deletes(held), held.machines())
    assert [e["ended"] for e in held.ledger() if e["event"] == "close"] == ["lost"], held.ledger()


def test_a_sweep_that_died_is_finished_when_a_read_fails_once_and_then_works(held: GoogleWorld) -> None:
    _, stopped = _dies_with_its_coordinator(held, nodes=1)
    held.gcloud_state(instances_list={"fail": [1]})
    done = held.run("where")
    assert done.code == 0, done
    assert deleted_names(held) == stopped and held.machines() == [], (deletes(held), held.machines())
    record = held.record()
    assert record is not None and record["state"] == "stopped", record


def test_a_sweep_that_died_whose_disks_cannot_be_read_is_closed_with_the_note(held: GoogleWorld) -> None:
    name, stopped = _dies_with_its_coordinator(held, nodes=1)
    held.gcloud_state(disks_list={"fail_from": 1})
    done = held.run("where")
    assert done.code == 0, done
    assert deleted_names(held) == stopped and held.machines() == [], (deletes(held), held.machines())
    assert len(notes(done.err, DISKS_UNREAD)) == 1 and len(notes(done.err, HAD_NOT_STOPPED)) == 1, done.err
    assert no_other_clouds_words(done.out + done.err) == [], done
    record = held.record()
    assert record is not None and record["state"] == "stopped", record
    assert [e["ended"] for e in held.ledger() if e["event"] == "close"] == ["lost"], held.ledger()


def test_a_sweep_that_died_with_a_launch_no_read_could_show_is_not_closed(held: GoogleWorld) -> None:
    """Its record holds no name, the software answers them, and the machines are gone already:
    the first read shows nothing and no later read works. A sweep that died is not closed on
    that."""
    held.set_constant("_GCP_LATE_S", 1.5)
    proc = start_held(held, nodes=1, **GCP)
    name = run_name(held, the_run(held))
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=30)
    for head in held.alive_heads():
        os.kill(head, signal.SIGKILL)
        wait_for(lambda head=head: not alive(head), 10, "the coordinator to die")
    held.machines_gone(held.stop_themselves())
    body = json.loads(held.record_path().read_text(encoding="utf-8"))
    body.pop("node_names")
    held.record_path().write_text(json.dumps(body), encoding="utf-8")
    held.gcloud_state(instances_list={"fail_from": 2})
    record, ledger = held.record_path().read_bytes(), (held.root / "ledger.jsonl").read_bytes()
    done = held.run("where")
    assert done.code == 3, done
    assert len(done.errors) == 1 and (m := UNREAD_DIED.match(done.errors[0])) and m["name"] == name, done
    assert held.record_path().read_bytes() == record and (held.root / "ledger.jsonl").read_bytes() == ledger


# ---------- a new sweep after a stop that was not confirmed ----------

LEFT = ["a-disk", "a-machine-of-unknown-name", "a-machine-that-would-not-go"]


@pytest.mark.parametrize("left", LEFT)
def test_a_new_sweep_after_a_stop_that_was_not_confirmed_is_refused_and_changes_nothing(
        w: GoogleWorld, left: str) -> None:
    w.set_constant("_GCP_WAIT_S", 1.5)
    if left == "a-disk":
        w.script_cluster(disks_stay=True, stop_misses=["running"])
        line = DISK_LEFT
    elif left == "a-machine-of-unknown-name":
        w.script_cluster(nodes_fails=NO_NAMES, stop_misses=["running"])
        line = MAY_BE_LEFT
    else:
        w.gcloud_state(delete="denied")
        w.script_cluster(stop_misses=["running"])
        line = UNCONFIRMED
    w.write_spec(table=gcp_table())
    first = w.sweep()
    assert first.code == 3 and len(first.errors) == 1 and line.match(first.errors[0]), first
    assert no_other_clouds_words(first.out + first.err) == [], first
    name = run_name(w, w.record()["run_id"])  # type: ignore[index]
    record, ledger = w.record_path().read_bytes(), (w.root / "ledger.jsonl").read_bytes()
    runs = [r["run_id"] for r in w.runs()]
    machines, disks = w.machines(), w.disks()
    before = time.time()
    done = w.sweep()
    assert done.code == 1, done
    assert len(done.errors) == 1 and (m := line.match(done.errors[0])), done
    if left != "a-machine-that-would-not-go":
        assert m["whose"] == f'the sweep of "{name}"', done.errors
    assert done.nexts == ["next: poisson-prove where"], done
    assert no_other_clouds_words(done.out + done.err) == [], done
    assert w.record_path().read_bytes() == record, "the record of the sweep before was changed"
    assert (w.root / "ledger.jsonl").read_bytes() == ledger, "the refused sweep wrote to the ledger"
    assert [r["run_id"] for r in w.runs()] == runs, "the refused sweep stored a run"
    started = [e["route"] for e in w.management() if e["time"] > before]
    assert "POST /v1/management/cluster/start" not in started and "PATCH /v1/management/settings" not in started
    assert w.machines() == machines and w.disks() == disks, (w.machines(), w.disks())
    assert w.alive_heads() == [], "a coordinator was left running"


# ---------- the disk ----------


def test_a_disk_left_behind_is_named_and_not_deleted(w: GoogleWorld) -> None:
    w.set_constant("_GCP_WAIT_S", 1.5)
    w.script_cluster(disks_stay=True, stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 3, done
    (disk,) = w.disks()
    assert w.machines() == [] and deleted_names(w) == [disk], (w.machines(), deletes(w))
    assert len(done.errors) == 1 and (m := DISK_LEFT.match(done.errors[0])), done
    assert (m["n"], m["whose"], m["names"]) == ("1", "this sweep", disk), done.errors
    assert "next: poisson-prove where" in done.out + done.err, done
    record = w.record()
    assert record is not None and record["state"] == "stopping", record
    assert calls_of(w, "compute", "disks", "list"), "the disks were not read"
    assert not [argv for argv in w.gcloud_argvs() if "disks" in argv and "delete" in argv], w.gcloud_argvs()
    assert w.disks() == [disk], "Prove deletes machines, never a disk on its own"


def test_the_disks_are_read_once_the_machines_are_gone(w: GoogleWorld) -> None:
    w.script_cluster(stop_misses=["running"], delete_s=1.0)
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    (asked,) = calls_of(w, "compute", "instances", "delete")
    disks = calls_of(w, "compute", "disks", "list")
    assert disks and all(c["time"] >= asked["time"] + 1.0 - 0.2 for c in disks), (asked["time"], disks)


def test_a_disk_a_listed_machine_uses_is_that_machines_and_not_the_sweeps(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    assert w.sweep().code == 0
    record = w.record()
    assert record is not None and record["state"] == "stopped", record
    # A machine without the cluster's tag, with a name the sweep recorded: its disk carries that name.
    kept = w.add_machine(sorted(record["node_names"])[0], created=float(record["stopped_at"]) - 0.01,
                         tags=("web",))
    assert w.disks() == [kept], w.disks()
    done = w.run("where")
    assert done.code == 0 and done.errors == [], done
    assert calls_of(w, "compute", "disks", "list"), "the disks were not read"
    assert [m["name"] for m in w.machines()] == [kept] and w.disks() == [kept], (w.machines(), w.disks())


# ---------- prices ----------

#: Dollars a node-hour: the machine, its address and its disk at the size the software boots.
TABLE = {
    "us-central1": (0.1022, 0.1948, 0.3799, 0.7502, 1.4907, 2.9717, 3.7122),
    "us-east1": (0.1031, 0.1959, 0.3816, 0.7529, 1.4954, 2.9806, 3.7231),
    "us-east4": (0.1022, 0.1948, 0.3799, 0.7502, 1.4907, 2.9717, 3.7122),
    "us-west1": (0.1022, 0.1948, 0.3799, 0.7502, 1.4907, 2.9717, 3.7122),
    "europe-west1": (0.1122, 0.2141, 0.4180, 0.8258, 1.6414, 3.2727, 4.0883),
}
DISKS = (28, 36, 52, 84, 148, 276, 340)
VCPUS = (2, 4, 8, 16, 32, 64, 80)


def test_the_google_cloud_price_table_holds_these_rows() -> None:
    rows = _prices_cloud.rows("gcp")
    assert set(rows) == {(region, kind) for region in TABLE for kind in TYPES}, sorted(rows)
    for region, prices in TABLE.items():
        for kind, price, disk in zip(TYPES, prices, DISKS, strict=True):
            row = rows[(region, kind)]
            assert (row.usd_per_node_hour, row.asof, row.disk_gb) == (price, PRICE_DATE, disk), (region, kind, row)
    assert _prices_cloud.regions("gcp") == list(TABLE_REGIONS)
    assert _prices_cloud.machine_types("gcp", REGION) == list(TYPES)
    assert TABLE[REGION][1] == PRICE


def test_a_nodes_size_and_its_disk_follow_the_softwares_rule() -> None:
    for kind, vcpus, disk in zip(TYPES, VCPUS, DISKS, strict=True):
        assert _prices_cloud.vcpus("gcp", kind) == vcpus, kind
        assert _prices_cloud.boot_disk_gb("gcp", kind) == disk, kind
    assert _prices_cloud.vcpus("gcp", "n2-standard-8") is None
    assert _prices_cloud.vcpus("gcp", "m7i.2xlarge") is None and _prices_cloud.vcpus("aws", MACHINE) is None
    assert _prices_cloud.boot_disk_gb("gcp", MACHINE, 100) == 116
    priced = _prices_cloud.price("gcp", REGION, MACHINE, 100)
    assert priced is not None and (priced.usd_per_node_hour, priced.disk_gb) == (0.2134, 116), priced
    assert _prices_cloud.price("gcp", REGION, "n2-standard-8") is None


def test_the_plan_prices_the_cluster_from_the_table(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table(nodes=2))
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert (f"2 × {MACHINE} at ${PRICE:g}/node-hour, Prove's Google Cloud prices for {REGION} of {PRICE_DATE}, "
            "each node's disk priced at 36 GB") in done.out, done.out
    assert f"Cluster: Prove starts 2 × {MACHINE} in {REGION} (4 vCPU each, 8 in all, ceiling 8)" in done.out


def test_a_sweep_sends_the_cluster_its_shape(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table(nodes=2))
    assert w.sweep().code == 0
    settings = w.cluster()["settings"]
    assert (settings["machine_type"], settings["region"], settings["quantity"], settings["disk_gb"]) == (
        MACHINE, REGION, 2, 20), settings


# ---------- what is sent to register a project ----------


def _plan_lines(done: Done) -> list[str]:
    return [line.strip() for line in done.out.splitlines()]


def test_the_plan_says_what_registering_a_new_project_sends(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    shown = _plan_lines(done)
    assert REGISTRATION in shown, done.out
    traffic = next(i for i, line in enumerate(shown) if line.startswith("Traffic:"))
    assert shown[traffic + 1] == REGISTRATION, shown[traffic:traffic + 2]
    assert refused_cleanly(w) == [], "asking whether the project is registered registered it"


def test_a_project_already_registered_gets_no_such_line(w: GoogleWorld) -> None:
    w.register()
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    assert not [line for line in _plan_lines(done) if line.startswith("Registration:")], done.out
    assert secrets_in(done.out + done.err) == [], "the saved cluster token was shown"


def test_the_line_is_gone_once_a_sweep_has_registered_the_project(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    first = w.sweep()
    assert first.code == 0 and REGISTRATION in _plan_lines(first), first
    assert [r["project"] for r in w.registrations()] == [PROJECT], w.registrations()
    second = w.sweep("--dry-run")
    assert second.code == 0, second
    assert not [line for line in _plan_lines(second) if line.startswith("Registration:")], second.out


# ---------- whose sign-in starts the machines ----------


def _sign_in_lines(done: Done) -> list[str]:
    return [line for line in _plan_lines(done) if line.startswith("Sign-in:")]


def _sign_in_notes(done: Done) -> list[str]:
    return [n for n in done.notes if "application default credentials" in n or "gcloud is signed in" in n]


def test_one_account_behind_both_sign_ins_is_said_nowhere_and_google_is_asked_once(w: GoogleWorld) -> None:
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run", "--json")
    assert done.code == 0, done
    assert json.loads(done.out)["plan"]["cloud"]["sign_in"] == {
        "gcloud": READER, "application_default": READER}, done.out
    shown = w.sweep("--dry-run")
    assert shown.code == 0 and _sign_in_lines(shown) == [] and _sign_in_notes(shown) == [], shown
    assert REGISTRATION in _plan_lines(shown), shown.out
    asked = w.userinfo_calls()
    assert len(asked) == 2, "each plan asks Google once whose the credentials are"
    for call in asked:
        assert (call["url"], call["method"], call["body"]) == (USERINFO, "GET", False), call
        assert call["bearer"] == "issued" and call["token_in_url"] is False, call
        assert call["headers"] == ["authorization"], call
    where = w.run("where")
    assert where.code == 0 and _sign_in_notes(where) == [], where


@pytest.mark.parametrize("whose", ["another-person", "a-service-account"])
def test_two_accounts_are_named_under_the_account_line_and_the_sweep_goes_on(w: GoogleWorld, whose: str) -> None:
    adc = OTHER_READER if whose == "another-person" else SERVICE_ACCOUNT
    w.sdk(adc_account={"kind": "person" if whose == "another-person" else "service", "email": adc})
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    shown = _plan_lines(done)
    line = "Sign-in: " + SIGN_IN.format(gcloud=READER, adc=adc)
    account = next(i for i, text in enumerate(shown) if text.startswith("Account:"))
    assert shown[account + 1] == line and _sign_in_lines(done) == [line], shown[account:account + 2]
    traffic = next(i for i, text in enumerate(shown) if text.startswith("Traffic:"))
    assert shown[traffic + 1] == REGISTRATION_OF.format(gcloud=READER, adc=adc), shown[traffic:traffic + 2]
    assert _sign_in_notes(done) == [] and no_other_clouds_words(done.out + done.err) == [], done
    if whose == "a-service-account":
        assert w.userinfo_calls() == [], "a service account's address is its credentials' own"
    as_json = w.sweep("--dry-run", "--json")
    assert json.loads(as_json.out)["plan"]["cloud"]["sign_in"] == {
        "gcloud": READER, "application_default": adc}, as_json.out
    where = w.run("where")
    assert where.code == 0, where
    assert _sign_in_notes(where) == ["note: " + SIGN_IN.format(gcloud=READER, adc=adc)], where
    ran = w.sweep()
    assert ran.code == 0 and ended_clean(w) == [], ran
    assert [r["project"] for r in w.registrations()] == [PROJECT], w.registrations()


@pytest.mark.parametrize("why", ["unauthorized", "no-email", "down"])
def test_an_account_that_cannot_be_read_is_a_note_and_the_sweep_goes_on(w: GoogleWorld, why: str) -> None:
    w.sdk(userinfo=why)
    w.write_spec(table=gcp_table())
    done = w.sweep("--dry-run")
    assert done.code == 0, done
    note = SIGN_IN_UNREAD.format(gcloud=READER)
    assert _sign_in_notes(done) == [note] and _sign_in_lines(done) == [], done
    assert REGISTRATION in _plan_lines(done), done.out
    assert no_other_clouds_words(done.out + done.err) == [], done
    as_json = w.sweep("--dry-run", "--json")
    assert json.loads(as_json.out)["plan"]["cloud"]["sign_in"] == {
        "gcloud": READER, "application_default": None}, as_json.out
    where = w.run("where")
    assert where.code == 0 and _sign_in_notes(where) == [note], where
    ran = w.sweep()
    assert ran.code == 0 and _sign_in_notes(ran) == [note] and ended_clean(w) == [], ran


def test_the_token_reaches_no_url_argument_output_or_file_and_the_addresses_no_file(w: GoogleWorld) -> None:
    w.sdk(adc_account={"kind": "person", "email": OTHER_READER})
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep("--json")
    assert done.code == 0, done
    assert json.loads(done.out)["plan"]["cloud"]["sign_in"]["application_default"] == OTHER_READER, done.out
    (run,) = w.runs()
    written = json.dumps([w.records(), w.ledger(), w.manifest(run["run_id"]), w.events(run["run_id"])])
    kept = "".join(p.read_text(encoding="utf-8", errors="replace")
                   for folder in (w.xdg / "poisson-prove", w.store) for p in folder.rglob("*") if p.is_file())
    for address in (READER, OTHER_READER):
        assert address not in written and address not in kept, f"{address} was written to a file"
    asked = w.userinfo_calls()
    assert asked and all(c["url"] == USERINFO and not c["token_in_url"] and not c["body"] for c in asked), asked
    argued = json.dumps([s["argv"] for s in w.software_starts()] + w.gcloud_argvs())
    told = (w.state / "software-out.txt").read_text(encoding="utf-8")
    asked_text = (w.state / "userinfo.jsonl").read_text(encoding="utf-8")
    assert secrets_in(done.out + done.err + written + kept + argued + told + asked_text) == []


@pytest.mark.parametrize("case", ["no-token", "no-token-two-accounts", "token-saved"])
def test_where_says_what_registering_sends_before_it_starts_a_coordinator_for_a_sweep_that_died(
        held: GoogleWorld, case: str) -> None:
    _, stopped = _dies_with_its_coordinator(held, nodes=1)
    said = "note: " + REGISTRATION[len("Registration: "):]
    if case == "no-token-two-accounts":
        held.sdk(adc_account={"kind": "person", "email": OTHER_READER})
        said = "note: " + REGISTRATION_OF.format(gcloud=READER, adc=OTHER_READER)[len("Registration: "):]
    if case != "token-saved":
        held.unregister()
    registered = len(held.registrations())
    done = held.run("where")
    assert done.code == 0, done
    assert deleted_names(held) == stopped and held.machines() == [], (deletes(held), held.machines())
    if case == "token-saved":
        assert not [n for n in done.notes if "registered with Burla" in n], done.notes
        assert len(held.registrations()) == registered, held.registrations()
        return
    assert done.notes.count(said) == 1 and len([n for n in done.notes if "registered with Burla" in n]) == 1
    (gone,) = notes(done.err, HAD_NOT_STOPPED)
    assert done.notes.index(said) < done.notes.index(gone.string), done.notes
    assert len(held.registrations()) == registered + 1, held.registrations()
    assert no_other_clouds_words(done.out + done.err) == [], done


# ---------- the project, whatever the shell names ----------


def test_other_projects_named_in_the_shell_do_not_move_the_machines(w: GoogleWorld,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """``GOOGLE_CLOUD_PROJECT`` is read by the Google sign-in library and by the coordinator when
    nothing above it is set: Prove sets it, with gcloud's own variable, to the plan's project."""
    for name in ("GOOGLE_CLOUD_PROJECT", "GCLOUD_PROJECT", "PROJECT_ID"):
        monkeypatch.setenv(name, OTHER_PROJECT)
    w.script_cluster(stop_misses=["running"])
    w.write_spec(table=gcp_table())
    done = w.sweep()
    assert done.code == 0, done
    assert ACCOUNT_LINE in done.out, done.out
    starts = [s for s in w.software_starts() if s["argv"][1:2] != ["probe"]]
    assert {s["argv"][1] for s in starts} >= {"find", "start", "stop", "burla"}, starts
    assert any(str(s["argv"][0]).endswith("_cloud_submit.py") for s in starts), starts
    assert all(s["cloud"].get("CLOUDSDK_CORE_PROJECT") == PROJECT for s in starts), starts
    assert all(s["project_names"].get("GOOGLE_CLOUD_PROJECT") == PROJECT for s in starts), [
        s["project_names"] for s in starts]
    assert [r["project"] for r in w.registrations()] == [PROJECT], w.registrations()
    assert {d["project"] for d in w.detections()} == {PROJECT}, w.detections()
    assert w.machines(OTHER_PROJECT) == [] and w.record(OTHER_PROJECT) is None, w.machines(OTHER_PROJECT)
    assert len(deletes(w)) == 1 and w.machines() == [], (deletes(w), w.machines())
    assert all(parsed(c["argv"])[1].get("--project") in (PROJECT, None) for c in w.gcloud_calls()), w.gcloud_argvs()


# ---------- the lines that say the nodes stop themselves ----------


def test_the_plan_says_the_nodes_stay_in_the_project_until_they_are_deleted(w: GoogleWorld) -> None:
    for idle, bound in ((2, 3), (5, 5)):
        w.write_spec(table=gcp_table(idle_minutes=idle))
        done = w.sweep("--dry-run")
        assert done.code == 0, done
        (cluster,) = [line for line in _plan_lines(done) if line.startswith("Cluster:")]
        assert (f" · if this machine stops first, the nodes stop themselves within {bound} min and stay in "
                "your project, their disks still billed, until poisson-prove where or your next sweep "
                "deletes them · ") in cluster, cluster
        assert no_other_clouds_words(done.out + done.err) == [], done


def test_a_second_ctrl_c_during_the_stop_says_the_nodes_stay(held: GoogleWorld) -> None:
    held.script_cluster(stop_s=3)
    proc = start_held(held, idle_minutes=5, **GCP)
    os.killpg(proc.pid, signal.SIGINT)
    wait_for(lambda: "POST /v1/management/cluster/stop" in held.routes(), 60, "the stop to begin")
    time.sleep(0.3)
    os.killpg(proc.pid, signal.SIGINT)
    code, out, err = finish(proc)
    assert code == 130, err
    assert err.splitlines().count(
        "note: stopping the cluster; press Ctrl-C again to leave it, and the nodes will stop themselves "
        "within 5 min" + STAY) == 1, err
    assert ended_clean(held) == [] and no_other_clouds_words(out + err) == [], err


def test_leaving_a_finished_runs_stop_says_the_nodes_stay(w: GoogleWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    from poisson_prove import core, executor_cloud

    w.write_spec(table=gcp_table(batch_size=2), cells=("fast", "also"), replicates=2)
    planned = core.plan(
        core.read_spec(w.spec), store=core.open_store(w.store),
        overrides={"target": "bu_targets.cloud:quick", "backend": "cloud", "max_mde": 1},
    )
    stop_all = executor_cloud._stop_all  # noqa: SLF001

    def interrupted_stop(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(executor_cloud, "_stop_all", interrupted_stop)
    said: list[Any] = []
    result = core.start(planned, on_event=said.append)
    assert result.verdict == "done", result
    left = [str(event) for event in said if "left before the cluster's stop was confirmed" in str(event)]
    assert len(left) == 1 and ("left before the cluster's stop was confirmed; the nodes will stop themselves "
                               "within 3 min" + STAY) in left[0], said
    assert no_other_clouds_words(left[0]) == [], left
    # What was left is found and stopped by where.
    monkeypatch.setattr(executor_cloud, "_stop_all", stop_all)
    done = w.run("where")
    assert done.code == 0 and ended_clean(w) == [] and w.machines() == [], done


def test_in_the_app_the_lines_of_a_stop_that_is_left_say_the_nodes_stay(
        held: GoogleWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POISSON_PROVE_STORE", "PROOFLOAD_STORE", "XDG_CACHE_HOME", "NO_COLOR", "CI", "TEXTUAL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COLUMNS", "250")
    held.store = held.root / "prove-runs"
    held.write_spec(table=gcp_table(max_cost=20.0, batch_size=4), cells=("a", "b"), replicates=130,
                    target="bu_targets.cloud:slow")
    held.script_cluster(stop_s=30)

    async def scenario(s: Session) -> tuple[str, Any]:
        await s.wait_title("home")
        await s.press("s")
        await s.wait(lambda g: g.title() == "sweep" and says(g.text(), "[y/N]"), 120, "the plan")
        await s.press("y")
        await s.wait(lambda g: says(g.text(), "of 260"), 180, "the first batches")
        await s.press("ctrl+c")
        await s.wait(lambda g: says(g.text(), "stopping the cluster"), 60, "the stop to begin")
        await s.press("ctrl+c")
        noted = await s.wait(lambda g: says(g.text(), "press ctrl-c again to leave it"), 30, "the note")
        await s.press("ctrl+c")
        await gone(s, 10)
        return noted.text(), s.app.after

    # Wide enough for the note's whole line: the app cuts a line at the window's edge.
    rc, (noted, after) = drive(scenario, cwd=held.root, store=None, size=(240, 44))
    assert rc == 130, rc
    assert says(noted, "the nodes will stop themselves within 3 min" + STAY), noted
    assert after[0] == "stopped" and after[2] == ["poisson-prove where"], after
    assert after[1] == ("interrupted: left while the cluster was stopping; the nodes stop themselves within "
                        "3 min, and the next cloud sweep finishes the stop" + STAY), after
    assert no_other_clouds_words(noted + after[1]) == [], (noted, after)
    # The stop the app left goes on beside it; wait it out so the fake is not left running.
    until = time.monotonic() + 90
    while (held.record() or {}).get("state") != "stopped" and time.monotonic() < until:
        time.sleep(0.5)


# ---------- the page ----------


def _sentences_of_what_leaves() -> list[str]:
    return [flat(part) for part in re.split(r"(?<=[.])\s+|\n\s*- ", data_flow()) if part.strip()]


def test_the_page_says_what_is_sent_to_register_a_google_cloud_project() -> None:
    sentences = _sentences_of_what_leaves()
    telling = [s for s in sentences if "Google Cloud" in s and re.search(r"\baccess token\b", s)]
    assert telling, "no sentence says a Google access token is sent to Burla"
    assert any("Burla" in s and re.search(r"\bsign-in\b", s) and "about an hour" in s
               and re.search(r"\breach", s) and "every project" in s for s in telling), telling


def test_the_page_says_the_address_of_the_sign_in_is_sent_and_a_sign_in_saved() -> None:
    """Registering a project also makes the reader a user of the cluster at Burla's service: the
    cluster software sends the address of the sign-in and keeps the sign-in it is answered with."""
    sentences = [s for s in _sentences_of_what_leaves() if "Google Cloud" in s and "Burla" in s]
    assert any(re.search(r"\bemail address\b", s) and re.search(r"\bsign-in\b", s)
               and re.search(r"\bsaved?s?\b", s) and "this machine" in s for s in sentences), sentences


def test_the_page_does_not_say_of_every_cloud_that_nothing_of_a_sign_in_is_sent() -> None:
    saying = [s for s in _sentences_of_what_leaves()
              if re.search(r"(?i)no sign-in|without signing in|no account with", s)]
    for sentence in saying:
        assert re.search(r"\bAWS\b", sentence) and "Google Cloud" not in sentence, sentence


# ---------- until Google Cloud is offered ----------


def test_the_release_does_not_offer_google_cloud_and_runs_none_of_its_tools(w: GoogleWorld,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    assert released() == ("aws",), "the list of clouds a release offers"
    w.as_released()
    for name in ("POISSON_PROVE_CLOUDS", "POISSON_PROVE_OFFERED", "POISSON_PROVE_GCP", "PROVE_GCP",
                 "POISSON_PROVE_EXPERIMENTAL", "POISSON_PROVE_PREVIEW"):
        monkeypatch.setenv(name, "gcp")
    w.write_spec(table=gcp_table())
    for args in ([], ["--dry-run"]):
        done = w.sweep(*args)
        assert done.code == 1, done
        assert lines(done) == ["error: Google Cloud is not yet supported by Prove; AWS is"], done
    assert w.gcloud_calls() == [] and w.other_cli_calls() == [], w.gcloud_argvs()
    assert not [c for c in w.sdk_calls() if c.startswith("google.")], w.sdk_calls()
    assert w.records() == {} and w.ledger() == [] and w.routes() == []


def test_the_list_of_clouds_offered_is_one_plain_list_in_the_code() -> None:
    """Nothing a reader could set by accident offers a cloud: the list is written out where it is
    defined and assigned nowhere else."""
    assigned = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            targets = node.targets if isinstance(node, ast.Assign) else (
                [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else [])
            for target in targets:
                named = target.id if isinstance(target, ast.Name) else (
                    target.attr if isinstance(target, ast.Attribute) else None)
                if named == "OFFERED":
                    assigned.append((path.name, node))
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "setattr" \
                    and any(isinstance(a, ast.Constant) and a.value == "OFFERED" for a in node.args):
                assigned.append((path.name, node))
    assert [name for name, _ in assigned] == ["_prices_cloud.py"], [name for name, _ in assigned]
    value = assigned[0][1].value
    assert isinstance(value, ast.Tuple) and all(isinstance(e, ast.Constant) for e in value.elts), ast.dump(value)


# ---------- the cluster software at the pin ----------


def _burla() -> importlib.metadata.Distribution | None:
    try:
        dist = importlib.metadata.distribution("burla")
    except importlib.metadata.PackageNotFoundError:
        return None
    return dist if dist.version == PIN else None


at_the_pin = pytest.mark.skipif(
    _burla() is None,
    reason=f"reads the installed burla=={PIN}, which the cloud extra installs; it is not installed at "
    "the pin here",
)


def _real(rel: str) -> str:
    dist = _burla()
    assert dist is not None
    path = Path(str(dist.locate_file(rel)))
    assert path.is_file(), f"burla {PIN} has no {rel}"
    return path.read_text(encoding="utf-8")


def _function(text: str, name: str) -> str:
    tree = ast.parse(text)
    (found,) = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == name]
    return ast.get_source_segment(text, found) or ""


@at_the_pin
def test_the_software_names_a_projects_folder_by_its_id_alone_and_reads_it_from_gcloud() -> None:
    detect = _function(_real("burla/_auth.py"), "detect_cloud")
    assert 'return "gcp", gcp_project, None' in detect, "a Google Cloud project's folder has no prefix"
    assert 'f"aws-{' in detect and 'f"azure-{' in detect, "the other clouds' folders keep theirs"
    assert '"config", "get-value", "project"' in re.sub(r"\s+", " ", detect), detect
    fake = (FIXTURES / "burla" / "_auth.py").read_text(encoding="utf-8")
    assert 'return "gcp", project, None' in fake


@at_the_pin
def test_the_software_sends_an_access_token_of_the_readers_sign_in_to_register_a_project() -> None:
    payload = _function(_real("burla/_auth.py"), "_gcp_ownership_payload")
    assert "access_token" in payload and "cloud-platform" in payload, payload
    register = _function(_real("burla/_auth.py"), "get_or_register_cluster_token")
    assert "read_saved_cluster_token" in register or "cluster_token" in register, register


@at_the_pin
def test_the_software_marks_a_node_by_a_tag_and_a_name_and_deletes_its_disk_with_it() -> None:
    provider = _real("main_service/providers/gcp.py")
    assert "burla-cluster-node" in provider and "labels" not in provider, "a node carries a network tag only"
    assert "auto_delete=True" in provider and "disk_type" not in provider, provider.count("auto_delete")
    assert "global/networks/default" in provider and "projects/burla-prod/global/images/" in provider
    node = _real("main_service/node.py")
    assert 'f"burla-node-{' in node, "a node's name starts burla-node-"
    assert node.index("update_node(") < node.index("create_instance("), (
        "a node's name is written down before its machine is asked for"
    )


@at_the_pin
def test_the_softwares_node_list_takes_the_flags_prove_passes_and_answers_with_these_fields() -> None:
    cli = _real("burla/_cli.py")
    for flag in ("--status", "--started-after", "--limit", "--cursor"):
        assert f'"{flag}"' in cli, flag
    assert '"all"' in cli and '"nodes.list"' in cli
    management = _real("main_service/endpoints/management.py")
    for field in ('"node_id"', '"items"', '"next_cursor"', '"has_more"', "started_after"):
        assert field in management, field
    assert 'router.get("/nodes")' in management or '@router.get("/nodes"' in management
    fake = (FIXTURES / "burla" / "_cli.py").read_text(encoding="utf-8")
    for field in ('"node_id"', '"items"', '"next_cursor"', '"has_more"'):
        assert field in fake, field


@at_the_pin
def test_the_softwares_machine_types_and_regions_hold_every_row_of_the_table() -> None:
    catalog = _real("main_service/providers/catalog.py")
    for kind in TYPES:
        assert f'"{kind}"' in catalog, kind
    for region in TABLE_REGIONS:
        assert f'"{region}"' in catalog, region


@at_the_pin
def test_a_node_that_loses_its_coordinator_stops_and_is_not_deleted() -> None:
    service = _real("node_service/__init__.py")
    assert "self-delete-requested" in service and "poweroff" in service, "the node marks itself and powers off"
    provider = _real("main_service/providers/gcp.py")
    reaper = _function(provider, "delete_stopped_instances")
    assert '"TERMINATED"' in reaper and "_self_delete_was_requested" in reaper, reaper
    assert "SELF_DELETE_GUEST_ATTRIBUTE" in _function(provider, "_self_delete_was_requested")


@at_the_pin
def test_the_software_reads_a_project_from_the_shell_in_three_places_and_gcloud_comes_first_in_two() -> None:
    """The coordinator is started with the project gcloud named, over what the shell holds, and
    reads that name first. The client asks the Google sign-in library, which reads
    ``GOOGLE_CLOUD_PROJECT`` before the credentials' own project."""
    head = re.sub(r"\s+", " ", _real("burla/_local_head.py"))
    assert re.search(r'environment = \{ \*\*os\.environ, [^}]*"PROJECT_ID": project_id,', head), (
        "the coordinator's project is no longer set over the shell's")
    resolve = _function(_real("main_service/__init__.py"), "_resolve_project_id")
    assert resolve.index('"PROJECT_ID"') < resolve.index('"GOOGLE_CLOUD_PROJECT"') < resolve.index(
        "google.auth.default"), resolve
    identity = _function(_real("burla/_auth.py"), "_get_adc_identity")
    assert "google.auth.default(" in identity and '"GOOGLE_CLOUD_PROJECT"' in identity, identity
    for rel in ("burla/_local_head.py", "main_service/__init__.py", "main_service/providers/gcp.py"):
        assert "GCLOUD_PROJECT" not in _real(rel), f"{rel} reads GCLOUD_PROJECT"
