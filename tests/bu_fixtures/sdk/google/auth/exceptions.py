"""google-auth's exceptions, as far as the fake raises them."""


class GoogleAuthError(Exception):
    pass


class DefaultCredentialsError(GoogleAuthError):
    pass


class RefreshError(GoogleAuthError):
    pass


class TransportError(GoogleAuthError):
    pass
