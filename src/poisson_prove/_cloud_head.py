"""The cloud backend's coordinator launcher: a script run as ``python -I <this file> VERB ...``.

It imports the standard library and, inside each verb, the cluster software (Burla 1.8.4, whose
private functions are the only way to start its coordinator without opening its dashboard), so
neither that import nor what it reads from the environment happens in Prove's own process. It
answers with one JSON object on its last line of stdout. Verbs:

- ``probe PROVIDER REGION``: whether the software is installed here, imports, and at which version;
  which accounts' record of a coordinator cannot be read; and whether the cloud's SDK resolves
  credentials in this same interpreter (``crt`` when botocore's ``crt`` extra is missing for a
  session made by ``aws login``). Nothing of a credential is printed: only whether one was found.
- ``find PROVIDER ACCOUNT``: the account's recorded coordinator, its URL and pid, and whether it
  is alive.
- ``start PROVIDER ACCOUNT``: start (or reuse) the account's coordinator; its URL, pid and log.
- ``stop PROVIDER ACCOUNT PID``: stop the coordinator the software recorded, if it is still the
  process ``PID``.

The software keeps what it knows of an account's coordinator in a file of its own, ``head.json``.
One that cannot be read stops every start, and Prove, which did not write it, says which file it is
and leaves it where it is.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _out(doc: dict[str, Any]) -> None:
    print(json.dumps(doc), flush=True)


def _project(provider: str, account: str) -> str:
    """The software's own name for an account's state folder."""
    return f"{provider}-{account}"


class _Damaged(Exception):
    """A ``head.json`` that cannot be read; its text names the file and what is wrong with it."""


def _recorded(path: Path) -> dict[str, Any] | None:
    """What the software wrote of a coordinator, read as it reads it; None when it wrote nothing."""
    try:
        if not path.exists():
            return None
        head = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise _Damaged(f"{path} cannot be read: {type(exc).__name__}: {exc}") from None
    if not isinstance(head, dict) or not isinstance(head.get("head_pid"), (int, type(None))):
        raise _Damaged(f"{path} does not hold what the cluster software writes there")
    return head


def _damaged(provider: str) -> dict[str, str]:
    """The record of each of the provider's accounts that cannot be read, by the name of the
    account's state folder. Nothing where the software's folder cannot be looked through: what is
    wrong there is met, and told, by the start."""
    found = {}
    try:
        from burla._auth import STATE_ROOT

        for path in sorted(STATE_ROOT.glob(f"{provider}-*/head.json")):
            try:
                _recorded(path)
            except _Damaged:
                found[path.parent.name] = str(path)
    except Exception:  # noqa: BLE001 - the probe answers all the same
        return {}
    return found


def probe(provider: str, region: str) -> None:
    doc: dict[str, Any] = {"software": None, "missing": False, "credentials": None}
    try:
        import burla
    except KeyboardInterrupt:
        raise
    except BaseException as exc:  # noqa: BLE001 - reported to Prove, which words it
        # Only its own absence is "not installed": a package it needs can be missing too.
        doc["missing"] = isinstance(exc, ModuleNotFoundError) and exc.name == "burla"
        if not doc["missing"]:
            doc["refused"] = {"kind": type(exc).__name__, "message": str(exc)}
        _out(doc)
        return
    doc["software"] = getattr(burla, "__version__", None)
    doc["damaged"] = _damaged(provider)
    if provider == "aws":
        try:
            import boto3  # type: ignore[import-untyped, unused-ignore]

            credentials = boto3.Session(region_name=region).get_credentials()
            doc["credentials"] = "ok" if credentials is not None else "none"
        except ImportError:
            doc["credentials"] = "no-sdk"
        except Exception as exc:  # noqa: BLE001 - only its kind leaves this process
            text = f"{type(exc).__name__} {exc}"
            missing = "MissingDependency" in text or "botocore[crt]" in text
            doc["credentials"] = "crt" if missing else "error"
    _out(doc)


#: What the pinned software says when its coordinator does not start: its own two sentences
#: (``_local_head._wait_for_head_ready``: the process ended, or 90 s passed), and the code its
#: management CLI gives a coordinator it cannot reach. Prove words all of them as one line that
#: names the log; the software's text goes to the log only.
_NOT_STARTED = (
    "local service never became ready",
    "local service failed to start",
    "HEAD_UNREACHABLE",
    "not become ready",
)


def find(provider: str, account: str) -> None:
    from burla._local_head import _head_state_dir, _pid_alive

    try:
        head = _recorded(_head_state_dir(_project(provider, account)) / "head.json")
    except _Damaged as exc:
        _out({"error": True, "code": "HEAD_UNREACHABLE", "message": str(exc)})
        return
    if head is None:
        _out({})
        return
    pid = head.get("head_pid")
    _out({"url": head.get("url"), "pid": pid, "alive": bool(_pid_alive(pid))})


def start(provider: str, account: str) -> None:
    from burla._local_head import _head_state_dir, ensure_local_head

    try:
        folder = _head_state_dir(_project(provider, account))
        _recorded(folder / "head.json")
        url = ensure_local_head()
        head = _recorded(folder / "head.json") or {}
    except Exception as exc:  # noqa: BLE001 - reported to Prove, which words it
        text = str(exc)
        unreachable = isinstance(exc, _Damaged) or any(words in text for words in _NOT_STARTED)
        code = "HEAD_UNREACHABLE" if unreachable else type(exc).__name__
        _out({"error": True, "code": code, "message": text})
        return
    _out({"url": url, "pid": head.get("head_pid"), "log": str(folder / "head.log")})


def stop(provider: str, account: str, pid: str) -> None:
    from burla._local_head import _head_state_dir, _pid_alive, _stop_recorded_head

    folder = _head_state_dir(_project(provider, account))
    path = folder / "head.json"
    doc: dict[str, Any] = {"log": str(folder / "head.log")}
    try:
        if path.exists():
            _stop_recorded_head(path, int(pid))
    except Exception as exc:  # noqa: BLE001 - Prove keeps the coordinator's log all the same
        doc["raised"] = f"{type(exc).__name__}: {exc}"
    _out({"stopped": not _pid_alive(int(pid)), **doc})


if __name__ == "__main__":
    verb, arguments = sys.argv[1], sys.argv[2:]
    if verb == "probe":
        probe(*arguments)
    elif verb == "find":
        find(*arguments)
    elif verb == "start":
        start(*arguments)
    elif verb == "stop":
        stop(*arguments)
    else:
        raise SystemExit(f"unknown verb: {verb}")
