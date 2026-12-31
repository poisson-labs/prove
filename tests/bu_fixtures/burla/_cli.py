"""A fake of 1.8.4's management CLI (``burla/_cli.py``, ``_management_client.py``), over the fake's
cluster (``_cluster.py``) instead of a head's HTTP routes.

    python -m burla [--head URL] [--debug] cluster status|start|stop
    python -m burla [--head URL] settings show
    python -m burla [--head URL] settings update [--image I] [--machine-type T] [--quantity N]
                                                 [--region R] [--disk-gb N]
                                                 [--inactivity-timeout-seconds N] [--max-vcpus N]
    python -m burla [--head URL] nodes list [--status S] [--started-after TIME] [--limit N]
                                            [--cursor C] [--order asc|desc]

What 1.8.4 does and the fake keeps:

- One JSON document on stdout, ``{"schema_version": 1, "ok": true, "command", "request_id",
  "data"}``, or ``{"schema_version": 1, "ok": false, "command", "request_id", "error": {"code",
  "message", "retryable", "details", "remediation"}}`` (``_cli.py:1023-1043``), with the exit code
  of ``ERROR_EXIT_CODES`` (``_management_client.py:14-29``).
- ``cluster status`` is ``GET /v1/management/cluster``; ``cluster start``, ``stop``, ``restart``
  ``POST /v1/management/cluster/<verb>``; ``settings show`` ``GET`` and ``settings update``
  ``PATCH /v1/management/settings`` with only the flags given (``_cli.py:337-398``, ``:792-858``,
  ``:1375-1398``). Each call is recorded in ``management.jsonl`` with its route and ``--head``.
- A ``--head`` no live head answers at is ``HEAD_UNREACHABLE``, exit 3.
- ``settings update`` checks each value against the catalogue and the ranges
  (``providers/catalog.py:526-531``): quantity 1-1000, disk 10-2000, inactivity 0-86400,
  max_vcpus 0-100000; a bad one is ``INVALID_ARGUMENT``, exit 2.
- ``cluster start`` is a no-op when the listed nodes already number ``quantity``; otherwise it
  boots the missing nodes one by one and answers when every one is ready, with no rollback when
  one fails (``management.py:319-341``). ``cluster stop`` deletes every listed node, booting ones
  included (``cluster_lifecycle.py:61-88``: ``READY``, ``BOOTING``, ``RUNNING``), and does not wait
  for or cancel a launch still in flight (the script's ``launch_in_flight``).
- ``PROVIDER_ERROR`` is exit 6 and its ``message`` the provider's text as the head passes it on.
- ``nodes list`` is ``GET /v1/management/nodes`` (``_cli.py:411-452``,
  ``main_service/endpoints/management.py:380-444``): the nodes the software recorded, each written
  down by name before the cloud is asked for its machine (``main_service/node.py:135``), so a
  launch still in flight has one. ``--status`` is ``active`` unless given; ``all`` includes
  deleted and failed nodes. ``--started-after`` takes an ISO-8601 UTC time. The answer is
  ``{"items": [{"node_id", "status", "machine_type", "region", "started_booting_at",
  "ended_at"}, ...], "next_cursor", "has_more", "total_count"}``, at most ``--limit`` items
  (100 unless given, never over 1,000) a page. The script's ``nodes_page`` lowers that ceiling so
  a test can make a second page; ``nodes_fails`` answers an error envelope; ``nodes_forgotten``
  answers no node at all, as a coordinator that lost its records would.
- On Google Cloud (the head's own record says which cloud it serves) a machine type is one of
  ``n4-standard-2`` to ``-80`` (``providers/catalog.py:17-24``), a region reads ``us-central1``,
  and each node is one machine of the head's project in a zone of the region
  (``fake_gce.py``): ``<region>-a``, or the script's ``zones`` in turn. Under the script's
  ``disks_stay`` a machine's disk is not deleted with it.
- The script's ``stop_misses`` (``["running", "stopped", "stopping"]``): ``cluster stop`` answers
  ok and off and lists none of the nodes, but the machines of the first of them are not deleted:
  one named ``running`` runs on (in the state the script's ``left_state`` names, ``RUNNING``
  unless given), one named ``stopped`` is left powered off, which Google Cloud goes on listing,
  and one named ``stopping`` is powering itself off: listed as ``STOPPING`` for the script's
  ``rest_s`` seconds and as ``TERMINATED`` from then on.
- The script's ``late_s``: the cloud does not show a launch that was in flight at the stop, or a
  machine a refused start left behind (``start_fails_after``'s ``unlisted``), until that many
  seconds after ``cluster stop`` answered. The software wrote their names down all the same.

Nothing here is one of Burla's routes Prove must not call (``POST /v1/settings``,
``/v1/cluster/import_history``, ``/v1/cluster/restart``, ``DELETE /v1/cluster/{node}``); the
fake records ``cluster restart`` like the rest so a test can see it was called.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import fake_ec2
import fake_gce
from burla import _cluster, _fake

ERROR_EXIT_CODES = {
    "INVALID_ARGUMENT": 2, "INVALID_CURSOR": 2, "CONTEXT_REQUIRED": 3, "HEAD_UNREACHABLE": 3,
    "HEAD_UPGRADE_REQUIRED": 3, "AUTH_REQUIRED": 3, "FORBIDDEN": 3, "NOT_FOUND": 4,
    "CLUSTER_BUSY": 5, "TIMEOUT": 6, "TRANSPORT_ERROR": 6, "PROVIDER_ERROR": 6, "JOB_FAILED": 7,
    "JOB_CANCELED": 8,
}
AWS_TYPES = ("m7i.large", "m7i.xlarge", "m7i.2xlarge", "m7i.4xlarge", "m7i.8xlarge",
             "m7i.16xlarge", "r7i.16xlarge", "p4d.24xlarge", "p4de.24xlarge", "p5.4xlarge",
             "p5.48xlarge")
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
GCP_REGION = re.compile(r"^[a-z]+-[a-z]+\d+$")
#: The software's word for each status the fake keeps (``management.py:191-219`` lowers its own).
NODE_STATUS = {"BOOTING": "booting", "READY": "ready", "RUNNING": "running", "FAILED": "failed",
               "DELETED": "deleted", "ORPHAN": "deleted", "SELF_STOPPED": "deleted",
               "TERMINATED": "deleted"}


class _Error(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


def _emit(document: dict[str, Any]) -> None:
    print(json.dumps(document, separators=(",", ":")), flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="burla", allow_abbrev=False)
    parser.add_argument("--head", metavar="URL")
    parser.add_argument("--debug", action="store_true")
    root = parser.add_subparsers(dest="root_command", required=True)
    cluster = root.add_parser("cluster", allow_abbrev=False)
    cluster.add_argument("cluster_command", choices=("status", "start", "stop", "restart", "watch"))
    settings = root.add_parser("settings", allow_abbrev=False)
    commands = settings.add_subparsers(dest="settings_command", required=True)
    commands.add_parser("show", allow_abbrev=False)
    update = commands.add_parser("update", allow_abbrev=False)
    update.add_argument("--image")
    update.add_argument("--machine-type")
    update.add_argument("--quantity", type=int)
    update.add_argument("--region")
    update.add_argument("--disk-gb", type=int)
    update.add_argument("--inactivity-timeout-seconds", type=int)
    update.add_argument("--max-vcpus", type=int)
    update.add_argument("--max-gpus", action="append")
    nodes = root.add_parser("nodes", allow_abbrev=False)
    node_commands = nodes.add_subparsers(dest="nodes_command", required=True)
    list_ = node_commands.add_parser("list", allow_abbrev=False)
    list_.add_argument("--status", default="active",
                       choices=("active", "booting", "ready", "running", "failed", "deleted", "all"))
    list_.add_argument("--region")
    list_.add_argument("--started-after")
    list_.add_argument("--sort", choices=("started_at", "ended_at", "status", "machine_type"))
    list_.add_argument("--order", choices=("asc", "desc"), default="desc")
    list_.add_argument("--limit", type=int, default=100)
    list_.add_argument("--cursor")
    return parser


def _scripted_error(key: str) -> None:
    """The script's failure for ``key``; with ``"times": n`` only the first n calls fail."""
    failure = _cluster.script().get(key)
    if not failure:
        return
    times = failure.get("times")
    if times is not None:
        with _cluster.locked() as state:
            seen = state.setdefault("failed", {}).get(key, 0)
            state["failed"][key] = seen + 1
        if seen >= int(times):
            return
    raise _Error(str(failure.get("code", "PROVIDER_ERROR")), str(failure.get("message", "")),
                 retryable=True)


def _status() -> dict[str, Any]:
    _cluster.seed_preexisting()
    _scripted_error("status_fails")
    if _cluster.script().get("status_hangs"):
        while any(node["status"] == "BOOTING" for node in _cluster.snapshot()["nodes"]):
            time.sleep(0.1)
    with _cluster.locked() as state:
        return _cluster.status_document(state)


def _nodes(args: argparse.Namespace) -> dict[str, Any]:
    script = _cluster.script()
    _scripted_error("nodes_fails")
    after = None
    if args.started_after is not None:
        try:
            after = datetime.fromisoformat(args.started_after.replace("Z", "+00:00")).timestamp()
        except ValueError:
            raise _Error("INVALID_ARGUMENT",
                         f"Invalid ISO-8601 timestamp: {args.started_after}") from None
    wanted = {"active": ("booting", "ready", "running"), "all": None}.get(args.status, (args.status,))
    with _cluster.locked() as state:
        region = state.get("settings", {}).get("region")
        known = []
        for node in state["nodes"]:
            status = NODE_STATUS.get(str(node.get("status")))
            if status is None or script.get("nodes_forgotten"):
                continue  # a machine the software did not start has no record of its
            began = float(node.get("launched_at") or node["booted_at"])
            if (wanted is None or status in wanted) and (after is None or began > after):
                known.append((began, {
                    "node_id": node["name"], "status": status,
                    "machine_type": node.get("machine_type"), "region": region,
                    "started_booting_at": datetime.fromtimestamp(began, UTC).isoformat(),
                    "ended_at": (datetime.fromtimestamp(float(node["ended_at"]), UTC).isoformat()
                                 if node.get("ended_at") else None),
                }))
    known.sort(key=lambda pair: pair[0], reverse=args.order == "desc")
    limit = min(max(1, args.limit), 1000, int(script.get("nodes_page", 1000) or 1000))
    try:
        offset = int(args.cursor) if args.cursor else 0
    except ValueError:
        raise _Error("INVALID_CURSOR", "The cursor is not one this list gave.") from None
    page = [item for _, item in known[offset:offset + limit]]
    more = offset + limit < len(known)
    return {"items": page, "next_cursor": str(offset + limit) if more else None,
            "has_more": more, "total_count": len(known)}


def _update(args: argparse.Namespace) -> dict[str, Any]:
    body = {
        key: value
        for key, value in (
            ("image", args.image), ("machine_type", args.machine_type),
            ("quantity", args.quantity), ("region", args.region), ("disk_gb", args.disk_gb),
            ("inactivity_timeout_seconds", args.inactivity_timeout_seconds),
            ("max_vcpus", args.max_vcpus), ("max_gpus", args.max_gpus),
        )
        if value is not None
    }
    if not body:
        raise _Error("INVALID_ARGUMENT", "settings update requires at least one setting flag.")
    gcp = _serves(args) == "gcp"
    checks = [
        ("machine_type", lambda v: v in (fake_gce.VCPUS if gcp else AWS_TYPES)),
        ("region", lambda v: bool((GCP_REGION if gcp else REGION).match(v))),
        ("quantity", lambda v: 1 <= v <= 1000),
        ("disk_gb", lambda v: 10 <= v <= 2000),
        ("inactivity_timeout_seconds", lambda v: 0 <= v <= 86400),
        ("max_vcpus", lambda v: 0 <= v <= 100000),
    ]
    for key, ok in checks:
        if key in body and not ok(body[key]):
            raise _Error("INVALID_ARGUMENT", f"Invalid {key}: {body[key]!r}")
    _scripted_error("settings_fails")
    with _cluster.locked() as state:
        state["settings"].update(body)
        return dict(state["settings"])


def _vcpu_limit(have: int, need: int, quota: int) -> str:
    """EC2's refusal as the head passes it on (``main_service/providers/aws.py`` raises the
    ``ClientError``; the CLI's ``PROVIDER_ERROR`` carries its text)."""
    return (
        "503: {'title': 'An error occurred (VcpuLimitExceeded) when calling the RunInstances "
        f"operation: You have requested more vCPU capacity than your current vCPU limit of {quota} "
        f"allows for the instance bucket that the specified instance type belongs to ({have} in use, "
        f"{need} more asked).'}}"
    )


def _serves(args: argparse.Namespace) -> str:
    """The cloud of the head asked: its own record says, as 1.8.4's head knows its provider."""
    head = _cluster.head_for(args.head) if args.head else None
    return str((head or {}).get("cloud") or "aws")


def _start(args: argparse.Namespace) -> dict[str, Any]:
    _cluster.seed_preexisting()
    script = _cluster.script()
    head = _cluster.head_for(args.head) or {}
    gcp = head.get("cloud") == "gcp"
    zones = list(script.get("zones") or [])
    time.sleep(float(script.get("launch_s", 0) or 0))
    fails = script.get("start_fails_after")
    with _cluster.locked() as state:
        wanted = int(state["settings"].get("quantity", 0) or 0)
        have = len(_cluster.listed(state))
        if have >= wanted:
            return {"changed": False, "cluster": _cluster.status_document(state)}
        machine = str(state["settings"].get("machine_type") or "m7i.2xlarge")
        quota = script.get("quota_vcpus")
        fit = wanted - have
        if quota is not None:
            in_use = fake_ec2.in_use_vcpus(state, _fake.now(), float(script.get("shutdown_s", 0) or 0),
                                           machine)
            each = fake_ec2.VCPUS.get(machine, 0)
            fit = max(0, min(fit, (int(quota) - in_use) // each)) if each else fit
            if fit < wanted - have and fails is None:
                fails = {"nodes": fit, "message": _vcpu_limit(in_use, each * (wanted - have), int(quota))}
        names = []
        for _ in range(wanted - have):
            name = f"burla-node-{uuid.uuid4().hex[:8]}"
            names.append(name)
            now = _fake.now()
            state["nodes"].append({"name": name, "status": "BOOTING", "booted_at": now,
                                   "id": fake_ec2.new_id(), "launched_at": now,
                                   "machine_type": machine})
            if gcp:
                region = str(state["settings"].get("region") or "us-central1")
                state["nodes"][-1].update(
                    project=head.get("project_id"), tags=[fake_gce.TAG],
                    disk_stays=bool(script.get("disks_stay")),
                    zone=zones[(len(names) - 1) % len(zones)] if zones else f"{region}-a")
    if script.get("start_hangs"):
        while True:
            time.sleep(0.5)
    boot_s = float(script.get("boot_s", 0.05))
    for i, name in enumerate(names):
        if fails is not None and i >= int(fails.get("nodes", 0)):
            # ``listed``: the first of the refused nodes the software goes on listing as booting,
            # with no instance behind them (1.8.4 on EC2's UnauthorizedOperation, the AWS rerun of
            # 2026-11-12: its status said booting 3 of 4 after the refusal).
            still = set(names[i:i + int(fails.get("listed", 0) or 0)])
            with _cluster.locked() as state:
                for node in state["nodes"]:
                    if node["name"] in still:
                        node["refused"] = True
                    elif node["name"] in names[i:]:
                        node["status"] = "FAILED"
                    elif node["name"] in names[:int(fails.get("unlisted", 0) or 0)]:
                        node["status"] = "ORPHAN"
                        if script.get("late_s") is not None:
                            node["hidden"] = True
                            node["late"] = True
            raise _Error("PROVIDER_ERROR", str(fails.get("message", "")), retryable=True)
        time.sleep(boot_s)
        with _cluster.locked() as state:
            for node in state["nodes"]:
                if node["name"] == name and node["status"] == "BOOTING":
                    node["status"] = "READY"
    with _cluster.locked() as state:
        return {"changed": True, "cluster": _cluster.status_document(state)}


def _stop() -> dict[str, Any]:
    script = _cluster.script()
    time.sleep(float(script.get("stop_s", 0)))
    _scripted_error("stop_fails")
    leave = int(script.get("stop_leaves", 0) or 0)
    in_flight = script.get("launch_in_flight") or {}
    misses = list(script.get("stop_misses") or [])
    with _cluster.locked() as state:
        listed = _cluster.listed(state)
        changed = bool(listed)
        missed = dict(zip((id(node) for node in listed[leave:]), misses, strict=False))
        booting = [node for node in listed if node["status"] == "BOOTING"]
        late = booting[len(booting) - int(in_flight.get("nodes", 0) or 0):] if booting and in_flight else []
        now = _fake.now()
        shown_at = now + float(script["late_s"]) if script.get("late_s") is not None else None
        for node in state["nodes"]:
            if node.pop("late", None) and shown_at is not None:
                # A machine a refused start left: the cloud shows it only now.
                node["hidden"] = False
                node["shown_at"] = shown_at
        for node in listed[leave:]:
            if any(node is other for other in late):
                # Its RunInstances was already on its way: the instance launches after the stop,
                # and the software, which answered off, never lists it.
                node["status"] = "ORPHAN"
                node["launched_at"] = now
                node["hidden"] = bool(in_flight.get("hidden"))
                if shown_at is not None:
                    node["shown_at"] = shown_at
            elif id(node) in missed:
                # The software answers off and lists it no more, and its machine is not deleted.
                node["status"] = "ORPHAN" if missed[id(node)] == "running" else "SELF_STOPPED"
                if missed[id(node)] == "running" and script.get("left_state"):
                    node["gce"] = str(script["left_state"])
                if missed[id(node)] == "stopping":
                    node["stopping_until"] = now + float(script.get("rest_s", 0) or 0)
            else:
                node["status"] = "DELETED"
                node["ended_at"] = now
                node["unread"] = bool(script.get("shutdown_from_read"))
        return {"changed": changed, "cluster": _cluster.status_document(state)}


ROUTES = {
    ("cluster", "status"): ("GET /v1/management/cluster", "cluster.status"),
    ("cluster", "start"): ("POST /v1/management/cluster/start", "cluster.start"),
    ("cluster", "stop"): ("POST /v1/management/cluster/stop", "cluster.stop"),
    ("cluster", "restart"): ("POST /v1/management/cluster/restart", "cluster.restart"),
    ("cluster", "watch"): ("GET /v1/management/cluster/watch", "cluster.watch"),
    ("settings", "show"): ("GET /v1/management/settings", "settings.show"),
    ("settings", "update"): ("PATCH /v1/management/settings", "settings.update"),
    ("nodes", "list"): ("GET /v1/management/nodes", "nodes.list"),
}


def main(argv: list[str] | None = None) -> int:
    _cluster.interrupted_quietly()
    argv = list(sys.argv[1:] if argv is None else argv)
    args = _parser().parse_args(argv)
    verb = {"cluster": "cluster_command", "settings": "settings_command",
            "nodes": "nodes_command"}[args.root_command]
    verb = getattr(args, verb)
    route, command = ROUTES[(args.root_command, verb)]
    request_id = uuid.uuid4().hex
    body = None
    if command == "settings.update":
        body = {k: v for k, v in vars(args).items()
                if k not in ("head", "debug", "root_command", "settings_command") and v is not None}
    _cluster.record(route, head=args.head, argv=argv, body=body)
    try:
        if not args.head or _cluster.head_for(args.head) is None:
            raise _Error("HEAD_UNREACHABLE", f"No head answers at {args.head}.", retryable=True)
        if command == "cluster.status":
            data = _status()
        elif command == "settings.update":
            data = _update(args)
        elif command == "settings.show":
            data = _cluster.snapshot()["settings"]
        elif command == "cluster.start":
            data = _start(args)
        elif command == "nodes.list":
            data = _nodes(args)
        elif command == "cluster.stop":
            data = _stop()
        else:
            raise _Error("INVALID_ARGUMENT", f"the fake does not serve {command}")
    except _Error as error:
        _emit({"schema_version": 1, "ok": False, "command": command, "request_id": request_id,
               "error": {"code": error.code, "message": error.message,
                         "retryable": error.retryable, "details": {}, "remediation": []}})
        _cluster.record(route + " answered", head=args.head, error=error.code)
        return ERROR_EXIT_CODES.get(error.code, 6)
    _emit({"schema_version": 1, "ok": True, "command": command, "request_id": request_id,
           "data": data})
    _cluster.record(route + " answered", head=args.head, error=None)
    return 0
