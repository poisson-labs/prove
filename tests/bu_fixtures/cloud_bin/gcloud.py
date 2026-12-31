"""A fake of the gcloud CLI, for Prove's Google Cloud checks and its stop: no network, no file of
the reader's read.

A test copies this file into a folder of its own on ``PATH`` as ``gcloud`` (with a shebang naming
the test's interpreter), beside ``gcloud-state.json``:

    {"project": "planted-proj-552817" | null, "project_then": "another-proj-000001",
     "account": "reader@example.com" | null,
     "billing": true | false | "denied", "compute_api": true | false | "denied",
     "network": true | false | "denied", "quota": {"limit": 8, "usage": 0} | "denied" | null,
     "hangs": ["compute"], "list": "denied", "delete": "denied" | "early" | "silent",
     "instances_list": {"fail": [1]} | {"fail_from": 2}, "disks_list": {"fail": [1]} | {"fail_from": 1},
     "gce": {"state": "<the fake's state folder>", "fixtures": "<bu_fixtures>"}}

Every call is appended to ``gcloud-calls.jsonl`` beside it: its arguments, its whole environment,
its pid, its process group and its session. A call whose first word is in ``hangs`` is recorded
and then never answers.

What it answers, as gcloud 557 does (each read with an empty configuration folder, signed in to
nothing, or from its own help):

- ``gcloud config get-value project``: the project, a line on stdout. ``CLOUDSDK_CORE_PROJECT`` in
  the environment comes before the configuration. With none set, nothing on stdout, ``(unset)`` on
  stderr, exit 0. With ``project_then`` in the state, the configuration's project changes to it
  once this call has answered: a reader who runs ``gcloud config set project`` in another
  terminal right after Prove's read.
- ``gcloud auth list --filter=status:ACTIVE --format=value(account)``: the active account, or
  nothing on stdout when signed out, exit 0.
- every other command needs a sign-in: signed out, exit 1 and "You do not currently have an
  active account selected." on stderr. Each must name its project with ``--project`` and ask for
  ``--format=json``; one that does not is recorded and refused, exit 2.
- ``gcloud billing projects describe P``: ``{"billingEnabled": bool, ...}``.
- ``gcloud services list --enabled --filter=config.name=compute.googleapis.com``: a list of one
  service, or ``[]``.
- ``gcloud compute networks describe default``: the network; with none, exit 1 and "The resource
  'projects/P/global/networks/default' was not found".
- ``gcloud compute project-info describe``: ``{"quotas": [{"metric", "limit", "usage"}, ...]}``,
  with the row ``CPUS_ALL_REGIONS`` when the state gives a quota.
- ``gcloud compute instances list [--filter=EXPRESSION]``: the machines of the project
  (``fake_gce.py``), every state; only the tagged ones when the expression holds
  ``tags.items=burla-cluster-node``.
- ``gcloud compute disks list [--filter=EXPRESSION]``: the project's disks.
- either list fails, exit 1 with a permission error, the times the state names: ``"list":
  "denied"`` fails both every time; ``"instances_list"`` and ``"disks_list"`` fail the calls of
  their kind counted from 1 in ``fail``, and every call from ``fail_from`` on. A read that fails
  once and works again is a network that came back; one that fails from some call on is a Mac
  that lost its network, or a sign-in withdrawn mid-stop.
- ``gcloud compute instances delete NAME [NAME ...] --zone Z --quiet``: the named machines start
  to be deleted. The one change Prove makes to the project. It needs no ``--format``. Like the
  real command, which has no flag to return early, it answers only when none of them is listed
  any more: after the cluster script's ``delete_s`` seconds, or never under ``delete_never``.
  With ``"delete": "early"`` in the state it answers at once, the machines still listed: a list
  that lags the delete's own answer. With ``"delete": "silent"`` it deletes them and never answers:
  a call cut off on its way back.

``"denied"`` for a check answers exit 1 with a permission error. Anything else (a sign-in, a
setting, a token printed, a service enabled, a network or a disk changed) is recorded and
refused, exit 2: a check must not write, sign in or create, and the stop deletes machines only.
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SIGNED_OUT = (
    "You do not currently have an active account selected.\nPlease run:\n\n"
    "  $ gcloud auth login\n\nto obtain new credentials."
)


def _flags(args):
    """``{flag: value}`` of ``--flag=value`` and ``--flag value``, and the words that are not
    flags, in order."""
    flags, words, i = {}, [], 0
    bare = ("--quiet", "--enabled")
    while i < len(args):
        word = args[i]
        if word.startswith("--"):
            if "=" in word:
                key, _, value = word.partition("=")
                flags[key] = value
            elif word in bare or i + 1 >= len(args):
                flags[word] = True
            else:
                flags[word] = args[i + 1]
                i += 1
        else:
            words.append(word)
        i += 1
    return flags, words


def _refuse(args):
    print(f"fake gcloud: {' '.join(args)} is not a call Prove may make", file=sys.stderr)
    return 2


def _denied(command, project):
    print(f"ERROR: (gcloud.{command}) PERMISSION_DENIED: the caller does not have permission on "
          f"project {project}", file=sys.stderr)
    return 1


def _fails(state, kind, args):
    """Whether this call of ``compute <kind> list`` is one the state says fails."""
    if state.get("list") == "denied":
        return True
    rule = state.get(f"{kind}_list") or {}
    with open(os.path.join(HERE, "gcloud-calls.jsonl"), encoding="utf-8") as fh:
        nth = sum(1 for line in fh if _flags(json.loads(line)["argv"])[1][:3] == ["compute", kind, "list"])
    return nth in (rule.get("fail") or []) or ("fail_from" in rule and nth >= int(rule["fail_from"]))


def main():
    args = sys.argv[1:]
    with open(os.path.join(HERE, "gcloud-calls.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": args, "env": dict(os.environ), "time": time.time(),
                             "pid": os.getpid(), "pgid": os.getpgid(0), "sid": os.getsid(0)}) + "\n")
    with open(os.path.join(HERE, "gcloud-state.json"), encoding="utf-8") as fh:
        state = json.load(fh)
    if args and args[0] in state.get("hangs", []):
        while True:
            time.sleep(0.5)
    flags, words = _flags(args)
    if words == ["config", "get-value", "project"]:
        project = os.environ.get("CLOUDSDK_CORE_PROJECT") or state.get("project")
        if project:
            print(project)
        else:
            print("(unset)", file=sys.stderr)
        if "project_then" in state:
            state["project"] = state.pop("project_then")
            tmp = os.path.join(HERE, f"gcloud-state.json.{os.getpid()}")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
            os.replace(tmp, os.path.join(HERE, "gcloud-state.json"))
        return 0
    if words == ["auth", "list"]:
        if flags.get("--filter") != "status:ACTIVE" or flags.get("--format") != "value(account)":
            return _refuse(args)
        if state.get("account"):
            print(state["account"])
        return 0
    known = (["billing", "projects", "describe"], ["services", "list"],
             ["compute", "networks", "describe"], ["compute", "project-info", "describe"],
             ["compute", "instances", "list"], ["compute", "disks", "list"],
             ["compute", "instances", "delete"])
    head = next((k for k in known if words[:len(k)] == k), None)
    if head is None:
        return _refuse(args)
    command = ".".join(head)
    rest = words[len(head):]
    project = rest[0] if head[0] == "billing" and rest else flags.get("--project")
    deleting = head[-1] == "delete"
    if not isinstance(project, str) or (not deleting and flags.get("--format") != "json"):
        return _refuse(args)
    if not state.get("account"):
        print(f"ERROR: (gcloud.{command}) {SIGNED_OUT}", file=sys.stderr)
        return 1
    if head[0] == "billing":
        if len(rest) != 1:
            return _refuse(args)
        if state.get("billing", True) == "denied":
            return _denied(command, project)
        print(json.dumps({"billingAccountName": "billingAccounts/000000-PLANTED-000000",
                          "billingEnabled": bool(state.get("billing", True)),
                          "name": f"projects/{project}/billingInfo", "projectId": project}, indent=2))
        return 0
    if head[0] == "services":
        if flags.get("--enabled") is not True or \
                flags.get("--filter") != "config.name=compute.googleapis.com":
            return _refuse(args)
        if state.get("compute_api", True) == "denied":
            return _denied(command, project)
        on = [{"config": {"name": "compute.googleapis.com", "title": "Compute Engine API"},
               "name": "projects/000000000000/services/compute.googleapis.com",
               "state": "ENABLED"}]
        print(json.dumps(on if state.get("compute_api", True) else [], indent=2))
        return 0
    if head[1] == "networks":
        if rest != ["default"]:
            return _refuse(args)
        if state.get("network", True) == "denied":
            return _denied(command, project)
        if not state.get("network", True):
            print(f"ERROR: (gcloud.{command}) Could not fetch resource:\n - The resource "
                  f"'projects/{project}/global/networks/default' was not found", file=sys.stderr)
            return 1
        print(json.dumps({"name": "default", "autoCreateSubnetworks": True,
                          "selfLink": f"https://www.googleapis.com/compute/v1/projects/{project}/"
                                      "global/networks/default"}, indent=2))
        return 0
    if head[1] == "project-info":
        quota = state.get("quota")
        if quota == "denied":
            return _denied(command, project)
        rows = [{"metric": "SNAPSHOTS", "limit": 1000.0, "usage": 0.0},
                {"metric": "NETWORKS", "limit": 5.0, "usage": 1.0}]
        if isinstance(quota, dict):
            rows.append({"metric": "CPUS_ALL_REGIONS", "limit": float(quota["limit"]),
                         "usage": float(quota.get("usage", 0))})
        print(json.dumps({"name": project, "quotas": rows}, indent=2))
        return 0
    where = state.get("gce") or {}
    sys.path.insert(0, where["fixtures"])
    import fake_gce

    if head == ["compute", "instances", "list"]:
        if _fails(state, "instances", args):
            return _denied(command, project)
        tagged = f"tags.items={fake_gce.TAG}" in str(flags.get("--filter"))
        shown = [m for m in fake_gce.machines(where["state"], project)
                 if not tagged or fake_gce.TAG in m["tags"]["items"]]
        print(json.dumps(shown, indent=2))
        return 0
    if head == ["compute", "disks", "list"]:
        if _fails(state, "disks", args):
            return _denied(command, project)
        print(json.dumps(fake_gce.disks(where["state"], project), indent=2))
        return 0
    zone = flags.get("--zone")
    if not rest or not isinstance(zone, str) or flags.get("--quiet") is not True:
        return _refuse(args)
    if state.get("delete") == "denied":
        return _denied(command, project)
    try:
        fake_gce.delete(where["state"], project, zone, rest)
    except KeyError as missing:
        print(f"ERROR: (gcloud.{command}) Could not fetch resource:\n - The resource "
              f"'projects/{project}/zones/{zone}/instances/{missing.args[0]}' was not found",
              file=sys.stderr)
        return 1
    while state.get("delete") == "silent":
        time.sleep(0.5)  # the machines are deleted, and the call never answers
    while state.get("delete") != "early" and any(
            m["name"] in rest and m["zone"].endswith("/" + zone)
            for m in fake_gce.machines(where["state"], project)):
        time.sleep(0.05)
    for name in rest:
        print(f"Deleted [https://www.googleapis.com/compute/v1/projects/{project}/zones/{zone}/"
              f"instances/{name}].", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
