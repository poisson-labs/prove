"""The cloud backend's test world on Google Cloud: ``rb_cloud_support.CloudWorld`` with the fake
``gcloud``, the fake machines of Compute Engine and the fake ``google.auth`` in place of AWS's.

What differs from the AWS world, and nothing else:

- ``gcloud`` on ``PATH`` is ``bu_fixtures/cloud_bin/gcloud.py``, signed in, its project
  ``PROJECT``, with billing, the Compute Engine API, the ``default`` network and a vCPU quota that
  holds the cluster. ``aws`` and ``az`` are the fakes that record and refuse every call, so a test
  can show none was made.
- The cluster's machines are read through ``bu_fixtures/fake_gce.py``: a stopped machine stays
  listed, a deleted one is gone after the script's ``delete_s``.
- The fake ``google.auth`` answers for application default credentials (``sdk.json``'s ``adc``).
- The clouds offered are AWS and Google Cloud, here and in a spawned Prove. ``offered`` puts the
  release's own list back.
- Planted secrets of Google's kind are added to the AWS ones: none may reach any output, record,
  ledger, store or argument list.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import rb_cloud_support as rb
from rb_cloud_support import CLOUD_BIN, FIXTURES, PLANTED, CloudWorld, Pool, cloud_table

PROJECT = "planted-proj-552817"
MASKED = "plan…2817"
OTHER_PROJECT = "another-proj-000001"
REGION = "us-central1"
ZONE = "us-central1-a"
MACHINE = "n4-standard-4"
PRICE = 0.1948
PRICE_DATE = "2026-12-29"
TYPES = ("n4-standard-2", "n4-standard-4", "n4-standard-8", "n4-standard-16", "n4-standard-32",
         "n4-standard-64", "n4-standard-80")
TABLE_REGIONS = ("us-central1", "us-east1", "us-east4", "us-west1", "europe-west1")
READER = "reader@example.com"
#: Google's planted secrets, beside the AWS world's.
PLANTED_GOOGLE = {
    "CLOUDSDK_AUTH_ACCESS_TOKEN": "planted-gcloud-token-ya29.Qx7Lm2Np5Rs8Tv1Wy4Za",
    "adc": "planted-adc-token-ya29.Hk3Jd6Fg9Sa2Pq5Wn8Er",
    "adc_file": "planted-adc-refresh-1//0gPlantedRefreshTokenZx9",
}
ROUTES = (*rb.MANAGEMENT_ROUTES, "GET /v1/management/nodes")
NODES_ROUTE = "GET /v1/management/nodes"


def gcp_table(**over: Any) -> dict[str, Any]:
    """A ``[cloud]`` table for Google Cloud with every required key, the price from Prove's
    table."""
    return cloud_table(**{"provider": "gcp", "region": REGION, "machine_type": MACHINE, **over})


def _gce() -> Any:
    if str(FIXTURES) not in sys.path:
        sys.path.insert(0, str(FIXTURES))
    return importlib.import_module("fake_gce")


class GoogleWorld(CloudWorld):
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> None:
        super().__init__(root, monkeypatch, pool)
        self.install_cli("gcloud", CLOUD_BIN / "gcloud.py")
        self.install_cli("aws", CLOUD_BIN / "refuse.py")
        self.gcloud_state(project=PROJECT, account=READER, billing=True, compute_api=True,
                          network=True, quota={"limit": 24, "usage": 0},
                          gce={"state": str(self.state), "fixtures": str(FIXTURES)})
        self.sdk(adc="ok")
        for name in list(os.environ):
            if name.startswith(("CLOUDSDK_", "GOOGLE_", "GCLOUD_", "GCE_")):
                monkeypatch.delenv(name, raising=False)
        adc = root / "adc.json"
        adc.write_text(json.dumps({"type": "authorized_user",
                                   "refresh_token": PLANTED_GOOGLE["adc_file"]}), encoding="utf-8")
        monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(adc))
        monkeypatch.setenv("CLOUDSDK_AUTH_ACCESS_TOKEN", PLANTED_GOOGLE["CLOUDSDK_AUTH_ACCESS_TOKEN"])
        monkeypatch.setenv("CLOUDSDK_CONFIG", str(root / "gcloud-config"))
        self._offered: tuple[str, ...] | None = None
        self.offered("aws", "gcp")

    # -- setup --

    def offered(self, *clouds: str) -> None:
        """The clouds offered, here and in a spawned Prove."""
        from poisson_prove import _prices_cloud

        self._offered = tuple(clouds)
        self.mp.setattr(_prices_cloud, "OFFERED", tuple(clouds))

    def as_released(self) -> None:
        """The release's own list of clouds, whatever it holds."""
        from poisson_prove import _prices_cloud

        self._offered = None
        self.mp.setattr(_prices_cloud, "OFFERED", _RELEASED)

    def gcloud_state(self, **state: Any) -> None:
        path = self.bin / "gcloud-state.json"
        current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        current.update(state)
        path.write_text(json.dumps(current), encoding="utf-8")

    def sdk(self, **state: Any) -> None:
        path = self.state / "sdk.json"
        current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        planted = {"access_key": "AKIAPLANTEDSDKKEY000", "secret_key": PLANTED["sdk"],
                   "token": PLANTED["sdk"] + "-token", "google_token": PLANTED_GOOGLE["adc"]}
        path.write_text(json.dumps({**current, "planted": planted, **state}), encoding="utf-8")

    def register(self, project: str = PROJECT) -> None:
        """The project as one used before: its cluster token saved on this machine."""
        folder = self.state / "clusters" / project
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cluster_token").write_text("planted-cluster-token-0000\n", encoding="utf-8")

    def config(self) -> Path:
        path = super().config()
        if self._offered is not None:
            body = json.loads(path.read_text(encoding="utf-8"))
            body["offered"] = list(self._offered)
            path.write_text(json.dumps(body), encoding="utf-8")
        return path

    # -- what the fakes recorded --

    def gcloud_calls(self) -> list[dict[str, Any]]:
        return self._lines(self.bin / "gcloud-calls.jsonl")

    def gcloud_argvs(self) -> list[list[str]]:
        return [c["argv"] for c in self.gcloud_calls()]

    def other_cli_calls(self) -> list[dict[str, Any]]:
        return self._lines(self.bin / "aws-calls.jsonl") + self._lines(self.bin / "az-calls.jsonl")

    def sdk_calls(self) -> list[str]:
        return [str(e["call"]) for e in self._lines(self.state / "sdk.jsonl")]

    def userinfo_calls(self) -> list[dict[str, Any]]:
        """Each call the probe made to ask Google whose the credentials are."""
        return self._lines(self.state / "userinfo.jsonl")

    def unregister(self, project: str = PROJECT) -> None:
        """The project's cluster token is not on this machine (any more)."""
        (self.state / "clusters" / project / "cluster_token").unlink(missing_ok=True)

    def detections(self) -> list[dict[str, Any]]:
        return self._lines(self.state / "detect.jsonl")

    def registrations(self) -> list[dict[str, Any]]:
        return self._lines(self.state / "registrations.jsonl")

    def record(self, project: str = PROJECT) -> dict[str, Any] | None:
        return self.records().get(f"gcp-{project}.json")

    # -- the cloud's own view (fake_gce.py) --

    def machines(self, project: str = PROJECT) -> list[dict[str, Any]]:
        """Every machine the project holds now: ``{"name", "state", "zone", "created"}``."""
        return [{"name": m["name"], "state": m["status"], "zone": m["zone"].rsplit("/", 1)[-1],
                 "created": m["creationTimestamp"]}
                for m in _gce().machines(str(self.state), project)]

    def disks(self, project: str = PROJECT) -> list[str]:
        return [d["name"] for d in _gce().disks(str(self.state), project)]

    def add_machine(self, name: str, *, created: float, status: str = "FOREIGN",
                    gce: str = "RUNNING", zone: str = ZONE, tags: tuple[str, ...] | None = None,
                    project: str = PROJECT, hidden: bool = False, **more: Any) -> str:
        """A machine the cloud holds. ``FOREIGN`` (the default) is one the cluster software did
        not start and has no record of; any other status is a node of the software's own."""
        gce_ = _gce()
        with gce_.locked(str(self.state)) as state:
            state["nodes"].append({
                "name": name, "status": status, "gce": gce, "booted_at": created,
                "launched_at": created, "zone": zone, "project": project,
                "tags": list(tags if tags is not None else (gce_.TAG,)), "hidden": hidden,
                "machine_type": MACHINE, **more})
        return name

    def change_nodes(self, **fields: Any) -> list[str]:
        """Set ``fields`` on every node the software lists now; their names."""
        gce_ = _gce()
        changed = []
        with gce_.locked(str(self.state)) as state:
            for node in state["nodes"]:
                if node.get("status") in ("BOOTING", "READY", "RUNNING"):
                    node.update(fields)
                    changed.append(node["name"])
        return changed

    def stop_themselves(self) -> list[str]:
        """Every listed node powers off as one that lost its coordinator does: the machine stays,
        stopped, with its disk. Their names."""
        return self.change_nodes(status="SELF_STOPPED")

    def reveal(self) -> None:
        gce_ = _gce()
        with gce_.locked(str(self.state)) as state:
            for node in state["nodes"]:
                node["hidden"] = False

    def machines_gone(self, names: list[str]) -> None:
        """The named machines are deleted outside Prove, as a person's own delete leaves them: not
        listed any more."""
        gce_ = _gce()
        with gce_.locked(str(self.state)) as state:
            for node in state["nodes"]:
                if node["name"] in names:
                    node.update(was=node.get("status"), status="DELETED", ended_at=0.0)

    def record_path(self, project: str = PROJECT) -> Path:
        return self.xdg / "poisson-prove" / "cloud" / f"gcp-{project}.json"

    def node_names(self) -> list[str]:
        """The names of every node the software recorded, whatever became of it."""
        return [n["name"] for n in self.cluster()["nodes"] if n.get("status") != "FOREIGN"]

    def start_foreign_head(self, project: str = PROJECT) -> int:
        folder = self.state / "clusters" / project
        folder.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen([sys.executable, "-I", str(rb.HEAD_PROCESS), str(self.state), project],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        (folder / "head.json").write_text(json.dumps({
            "url": "http://127.0.0.1:5001", "head_pid": proc.pid, "subdomain": "foreign",
            "tls_port": 0, "project_id": project, "cloud": "gcp", "logs_to_file": True,
            "private": False, "open_to_network": False, "cluster_name": "",
        }), encoding="utf-8")
        until = time.time() + 30
        while not (self.state / f"head-{proc.pid}.ready").exists():
            assert time.time() < until, "the foreign head did not start"
            time.sleep(0.02)
        self._foreign = proc
        return proc.pid


def _released() -> tuple[str, ...]:
    from poisson_prove import _prices_cloud

    return tuple(_prices_cloud.OFFERED)


#: The release's own list, read before any test changes it.
_RELEASED = _released()


def released() -> tuple[str, ...]:
    return _RELEASED


def secrets_in(text: str) -> list[str]:
    planted = {**PLANTED, **PLANTED_GOOGLE, "cluster_token": "planted-cluster-token-0000"}
    return [name for name, value in planted.items() if value in text]


@contextlib.contextmanager
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: Pool) -> Iterator[GoogleWorld]:
    made = GoogleWorld(tmp_path, monkeypatch, pool)
    try:
        yield made
    finally:
        made.cleanup()
