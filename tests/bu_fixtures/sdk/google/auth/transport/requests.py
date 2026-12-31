"""``google.auth.transport.requests.Request``: what a refresh is handed, and what asks Google
whose a person's credentials are. The fake's answers that one question and makes no call."""

import json
import os
import time

import google.auth as _auth


class Response:
    def __init__(self, status, body):
        self.status = status
        self.headers = {"content-type": "application/json"}
        self.data = json.dumps(body).encode("utf-8")


def _answer(bearer):
    state = _auth._state()
    kind, email = _auth._account()
    failing = state.get("userinfo", "ok")
    if failing == "down":
        raise _auth.exceptions.TransportError("fake google-auth: the userinfo endpoint did not answer")
    if bearer not in _auth._ISSUED or failing == "unauthorized":
        return Response(401, {"error": "invalid_request", "error_description": "Invalid Credentials"})
    scopes = _auth._ISSUED[bearer]
    if failing == "no-email" or kind != "person":
        return Response(200, {"sub": "110169484474386276334"})
    if scopes is not None and not _auth.OPENID & set(scopes):
        if state.get("narrow") == "unauthorized":
            return Response(401, {"error": "invalid_request", "error_description": "Invalid Credentials"})
        return Response(200, {"sub": "110169484474386276334"})
    return Response(200, {"sub": "110169484474386276334", "email": email, "email_verified": True})


class Request:
    def __init__(self, session=None):
        self.session = session

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kwargs):
        headers = dict(headers or {})
        given = {str(k).lower(): str(v) for k, v in headers.items()}
        bearer = given.get("authorization", "")
        bearer = bearer[len("Bearer "):] if bearer.startswith("Bearer ") else None
        tokens = [t for t in _auth._ISSUED if t]
        shown = str(url)
        for token in tokens:
            shown = shown.replace(token, "<token>")
        folder = os.environ.get("BU_FAKE_BURLA_STATE", "")
        if folder:
            with open(os.path.join(folder, "userinfo.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "time": time.time(), "pid": os.getpid(), "url": shown, "method": str(method),
                    "headers": sorted(given), "token_in_url": shown != str(url),
                    "bearer": "issued" if bearer in _auth._ISSUED else "none" if bearer is None else "other",
                    "body": body is not None,
                }) + "\n")
        if str(url) != _auth.USERINFO or str(method).upper() != "GET" or body is not None:
            raise RuntimeError("fake google-auth: the probe asks Google one thing, whose the "
                               "credentials are, and nothing else")
        return _answer(bearer)
