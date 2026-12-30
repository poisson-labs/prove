"""A fake of google-auth, as far as Prove's cloud readiness probe may go: no network, no file.

``google.auth.default(scopes=None)`` returns ``(credentials, project)`` when application default
credentials are set on this machine and raises ``DefaultCredentialsError`` when they are not;
``credentials.refresh(request)`` asks Google for a new access token and raises ``RefreshError``
when the credentials have expired or were withdrawn. The state folder's ``sdk.json`` says which:
``{"adc": "ok" | "none" | "expired"}``, and the planted token a refresh puts on the credentials
object, so a test can show it never leaves the probe. Every call is recorded in ``sdk.jsonl``.
"""

import json
import os
import time

from google.auth import exceptions

__version__ = "2.63.7"


def _state():
    folder = os.environ.get("BU_FAKE_BURLA_STATE", "")
    try:
        with open(os.path.join(folder, "sdk.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"adc": "ok"}


def _record(what, **entry):
    folder = os.environ.get("BU_FAKE_BURLA_STATE", "")
    if not folder:
        return
    with open(os.path.join(folder, "sdk.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"call": what, "time": time.time(), "pid": os.getpid(), **entry}) + "\n")


class Credentials:
    def __init__(self):
        self.token = None
        self.expiry = None

    @property
    def valid(self):
        return self.token is not None

    def refresh(self, request):
        state = _state()
        _record("google.auth.refresh")
        if state.get("adc", "ok") == "expired":
            raise exceptions.RefreshError(
                "('invalid_grant: Token has been expired or revoked.', "
                "{'error': 'invalid_grant', 'error_description': 'Token has been expired or revoked.'})"
            )
        self.token = state.get("planted", {}).get("google_token", "ya29.fake-token")


def default(scopes=None, request=None, quota_project_id=None, default_scopes=None):
    state = _state()
    _record("google.auth.default", scopes=list(scopes or []))
    if state.get("adc", "ok") == "none":
        raise exceptions.DefaultCredentialsError(
            "Your default credentials were not found. To set up Application Default Credentials, "
            "see https://cloud.google.com/docs/authentication/external/set-up-adc for more "
            "information."
        )
    return Credentials(), os.environ.get("CLOUDSDK_CORE_PROJECT")
