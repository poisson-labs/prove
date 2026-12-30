"""``google.auth.transport.requests.Request``: what a refresh is handed. The fake's makes no call."""


class Request:
    def __init__(self, session=None):
        self.session = session

    def __call__(self, *args, **kwargs):
        raise RuntimeError("fake google-auth: the probe makes no call of its own")
