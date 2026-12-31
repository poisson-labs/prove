"""The fake cloud's machines as Google Compute Engine holds them, for the fake cluster's nodes:
shared by the fake cluster software (``burla/_cli.py``) and the fake ``gcloud``
(``cloud_bin/gcloud.py``). Nothing here stands for a Burla module or for a Google library.

The list is the one ``fake_ec2.py`` keeps: the nodes of ``cluster.json`` in the fake's state
folder, under its lock. On Google Cloud each node is one machine named as the node, carrying the
network tag ``burla-cluster-node`` and no label (1.8.4 ``main_service/providers/gcp.py:143``), with
a boot disk of the same name that is deleted with it (``:68-76``, ``auto_delete=True``). A node's
fields here, beside the software's own ``name``, ``status`` and ``booted_at``:

- ``project``: the project the machine was made in;
- ``zone``: its zone, ``<region>-a`` unless a test says otherwise;
- ``launched_at``: when the software asked for it, by this machine's clock;
- ``created_at``: its ``creationTimestamp``, by Google's clock, when a test sets the two apart
  (``launched_at`` otherwise, moved by the cluster script's ``google_clock_s`` for a machine the
  software launched: Google's clock that many seconds ahead of this machine's, or behind);
- ``shown_at``: the cloud does not list it before this time (a launch that was in flight);
- ``gce``: the state the cloud shows for a machine the software's stop missed, when a test names
  one (``RUNNING`` otherwise);
- ``stopping_until``: a machine that powers itself off is listed as ``STOPPING`` until then;
- ``tags``: its network tags (``["burla-cluster-node"]`` for every node the software starts);
- ``ended_at``: when the software's stop, or ``gcloud compute instances delete``, asked for it to
  be deleted;
- ``hidden``: true while the cloud does not show it yet (a test reveals it);
- ``disk_stays``: its disk is not deleted with it, and is listed alone afterwards.

How the cloud shows each status of the software's. **Listed in any state is a machine that
exists**: only the last row is gone.

==================  =============================================================
``BOOTING``         ``STAGING``
``READY``,          ``RUNNING``
``RUNNING``
``ORPHAN``          ``RUNNING`` (or its ``gce``): launched while the software's stop
                    answered ``off``; the software wrote its name down before it asked
                    for the machine (``main_service/node.py:135``) and lists it among
                    the deleted
``SELF_STOPPED``    ``TERMINATED``, for as long as nothing deletes it: the node lost
                    its coordinator, could not delete itself and powered off
                    (``node_service/__init__.py:303-311, 452-466``). On Google Cloud
                    that word means stopped: the machine is listed and its disk billed.
                    ``STOPPING`` first, until its ``stopping_until``
``FOREIGN``         the state the test gave it (``gce``): a machine the fake cluster
                    software did not start, another cluster's or a person's
``DELETED``         ``STOPPING`` for the script's ``delete_s`` seconds after
                    ``ended_at`` (default 0; for ever under ``delete_never``), then
                    **not listed at all**
``FAILED``          no machine: the launch was refused
==================  =============================================================

Google gives ``creationTimestamp`` in RFC 3339 with the zone's offset; the fake writes UTC with
the fraction kept, so two sweeps a few milliseconds apart stay apart.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import fake_ec2

TAG = "burla-cluster-node"
PREFIX = "burla-node-"
#: ``providers/catalog.py:17-24``: the machine types the pinned software starts on Google Cloud.
VCPUS = {
    "n4-standard-2": 2, "n4-standard-4": 4, "n4-standard-8": 8, "n4-standard-16": 16,
    "n4-standard-32": 32, "n4-standard-64": 64, "n4-standard-80": 80,
}
#: Every state a machine that exists can be in.
STATES = ("PROVISIONING", "STAGING", "RUNNING", "STOPPING", "SUSPENDING", "SUSPENDED",
          "REPAIRING", "TERMINATED")

locked = fake_ec2.locked
script = fake_ec2.script


def cloud_state(node: dict[str, Any], now: float, delete_s: float, never: bool) -> str | None:
    """The machine's state as ``gcloud`` lists it, or None when it is not listed."""
    status = node.get("status")
    if status == "FAILED" or node.get("hidden") or node.get("refused"):
        return None
    if now < float(node.get("shown_at") or 0.0):
        return None
    if status == "BOOTING":
        return "STAGING"
    if status in ("READY", "RUNNING"):
        return "RUNNING"
    if status == "ORPHAN":
        return str(node.get("gce") or "RUNNING")
    if status == "SELF_STOPPED":
        return "STOPPING" if now < float(node.get("stopping_until") or 0.0) else "TERMINATED"
    if status == "FOREIGN":
        return str(node.get("gce") or "RUNNING")
    if status == "DELETED":
        ended = float(node.get("ended_at") or 0.0)
        return "STOPPING" if never or now < ended + delete_s else None
    return None


def _timing(state_dir: str) -> tuple[float, bool]:
    scripted = script(state_dir)
    return float(scripted.get("delete_s", 0) or 0), bool(scripted.get("delete_never"))


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).isoformat()


def _zone(node: dict[str, Any], state: dict[str, Any]) -> str:
    region = str(state.get("settings", {}).get("region") or "us-central1")
    return str(node.get("zone") or f"{region}-a")


def machines(state_dir: str, project: str) -> list[dict[str, Any]]:
    """Every machine ``project`` holds now, as ``gcloud compute instances list --format=json``
    gives each: its name, zone (a URL), status, creation time and network tags."""
    delete_s, never = _timing(state_dir)
    clock = float(script(state_dir).get("google_clock_s", 0) or 0)
    now = time.time()
    out = []
    with locked(state_dir) as state:
        for node in state["nodes"]:
            shown = cloud_state(node, now, delete_s, never)
            if shown is None or str(node.get("project") or project) != project:
                continue
            zone = _zone(node, state)
            out.append({
                "name": node["name"],
                "zone": f"https://www.googleapis.com/compute/v1/projects/{project}/zones/{zone}",
                "status": shown,
                "creationTimestamp": _iso(float(
                    node.get("created_at")
                    or float(node.get("launched_at") or node["booted_at"])
                    + (0.0 if node.get("status") == "FOREIGN" else clock))),
                "machineType": f"https://www.googleapis.com/compute/v1/projects/{project}/zones/"
                               f"{zone}/machineTypes/{node.get('machine_type') or 'n4-standard-4'}",
                "tags": {"items": list(node.get("tags", [TAG]))},
            })
    return out


def disks(state_dir: str, project: str) -> list[dict[str, Any]]:
    """Every disk ``project`` holds now: one a machine, named as it, gone with it unless the
    node's ``disk_stays``."""
    delete_s, never = _timing(state_dir)
    now = time.time()
    out = []
    with locked(state_dir) as state:
        for node in state["nodes"]:
            if str(node.get("project") or project) != project or node.get("status") == "FAILED":
                continue
            there = cloud_state(node, now, delete_s, never) is not None
            unseen = node.get("hidden") or now < float(node.get("shown_at") or 0.0)
            if unseen or not (there or node.get("disk_stays")):
                continue
            zone = _zone(node, state)
            base = f"https://www.googleapis.com/compute/v1/projects/{project}/zones/{zone}"
            out.append({
                "name": node["name"], "zone": base, "sizeGb": "36",
                "type": f"{base}/diskTypes/hyperdisk-balanced",
                "users": [f"{base}/instances/{node['name']}"] if there else [],
            })
    return out


def delete(state_dir: str, project: str, zone: str, names: list[str]) -> list[str]:
    """``gcloud compute instances delete NAME... --zone Z``: each named machine starts to be
    deleted. Raises ``KeyError`` for a name the zone does not hold, as the real one answers
    "was not found"."""
    delete_s, never = _timing(state_dir)
    now = time.time()
    with locked(state_dir) as state:
        held = {
            n["name"]: n for n in state["nodes"]
            if cloud_state(n, now, delete_s, never) is not None
            and str(n.get("project") or project) == project and _zone(n, state) == zone
        }
        missing = [name for name in names if name not in held]
        if missing:
            raise KeyError(missing[0])
        for name in names:
            node = held[name]
            if node.get("status") != "DELETED":
                node["was"] = node.get("status")
                node["status"] = "DELETED"
                node["ended_at"] = now
    return names
