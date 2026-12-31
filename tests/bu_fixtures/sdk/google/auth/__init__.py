"""A fake of google-auth, as far as Prove's cloud readiness probe may go: no network, no file.

``google.auth.default(scopes=None)`` returns ``(credentials, project)`` when application default
credentials are set on this machine and raises ``DefaultCredentialsError`` when they are not;
``credentials.refresh(request)`` asks Google for a new access token and raises ``RefreshError``
when the credentials have expired or were withdrawn. The state folder's ``sdk.json`` says which:
``{"adc": "ok" | "none" | "expired"}``, and the planted token a refresh puts on the credentials
object, so a test can show it never leaves the probe. Every call is recorded in ``sdk.jsonl``.

Whose the credentials are, ``sdk.json``'s ``"adc_account"``: ``{"kind": "person", "email": ...}``
(``reader@example.com`` unless given) or ``{"kind": "service", "email": ...}``.

- A service account's credentials carry its address themselves, as ``service_account_email``
  (google-auth 2.x ``oauth2/service_account.py`` and ``impersonated_credentials.py``); a person's
  do not have the attribute.
- A person's address is Google's to say: ``google.auth.transport.requests.Request`` here answers
  one call, a GET of ``USERINFO`` with the token in the ``Authorization`` header, as Google's
  OpenID Connect userinfo endpoint does. What it answers follows the token: a refresh asks for
  the scopes the credentials were made with (``oauth2/credentials.py``: ``scopes`` when given,
  else every scope the sign-in granted), and the endpoint names the account only to a token that
  holds an OpenID scope. So credentials made with ``scopes=[cloud-platform]`` get a token that
  cannot ask whose it is: the answer then has no ``email`` (``sdk.json``'s ``"narrow"`` set to
  ``"unauthorized"`` makes it a 401 instead; which of the two Google gives was not measured).
  ``"userinfo"`` in ``sdk.json`` makes the endpoint fail for every token: ``"unauthorized"``
  (401), ``"no-email"`` (an answer without the address) or ``"down"`` (the call raises).
- Each call of the transport is recorded in ``userinfo.jsonl``: the URL with any token in it cut
  out, the method, the names of the headers, whether the bearer was a token this fake issued,
  and whether a token stood in the URL or a body was sent. The token itself is never written.
"""

import json
import os
import time

from google.auth import exceptions

__version__ = "2.63.7"

USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
#: The scopes a token needs for the endpoint to name the account.
OPENID = {"openid", "email", "https://www.googleapis.com/auth/userinfo.email"}

#: Tokens this process was issued, and the scopes each was asked with (None: all granted).
_ISSUED = {}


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


def _account():
    account = _state().get("adc_account") or {}
    return str(account.get("kind") or "person"), str(account.get("email") or "reader@example.com")


class Credentials:
    def __init__(self, scopes=None):
        self.token = None
        self.expiry = None
        self._scopes = None if scopes is None else list(scopes)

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
        _ISSUED[self.token] = self._scopes

    def apply(self, headers, token=None):
        headers["authorization"] = f"Bearer {token or self.token}"

    def before_request(self, request, method, url, headers):
        if not self.valid:
            self.refresh(request)
        self.apply(headers)


class ServiceAccountCredentials(Credentials):
    """A service account's own, or one a person's credentials impersonate."""

    def __init__(self, email, scopes=None):
        super().__init__(scopes)
        self.service_account_email = email


def default(scopes=None, request=None, quota_project_id=None, default_scopes=None):
    state = _state()
    _record("google.auth.default", scopes=list(scopes or []))
    if state.get("adc", "ok") == "none":
        raise exceptions.DefaultCredentialsError(
            "Your default credentials were not found. To set up Application Default Credentials, "
            "see https://cloud.google.com/docs/authentication/external/set-up-adc for more "
            "information."
        )
    kind, email = _account()
    made = ServiceAccountCredentials(email, scopes) if kind == "service" else Credentials(scopes)
    return made, os.environ.get("CLOUDSDK_CORE_PROJECT")
