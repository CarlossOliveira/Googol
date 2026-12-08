"""ApiError: a failure the Web server turns into a JSON error answer.

Layer 2 (type). Components raise it, the application's handler answers it, so a controller never builds an error.
"""

#: What a 401 must carry (RFC 9110 §15.5.2): how to authenticate. The browser holds a session cookie that the GitHub
#: sign-in (OAuth 2.0 authorization code flow) creates, so the scheme is a name of ours, not Basic or Bearer.
LOGIN_CHALLENGE = {"WWW-Authenticate": 'GitHub-OAuth realm="github"'}


class ApiError(Exception):
    """An error with an HTTP status, a code for the server's own logic and a message for the user (in Portuguese)."""

    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None) -> None:
        """Keep what the answer needs.

        Args:
            status (int): The HTTP status (the browser tells cases apart by it).
            code (str): A short, stable name such as ``invalid_url``. The answer's ``type`` is made from it
                (``/problems/invalid-url``); the controllers also decide by it.
            message (str): What the user reads (the ``detail``): what happened, the value and the limit, what to do.
            headers (dict[str, str] | None): Headers the status needs, such as ``WWW-Authenticate`` for a 401.
        """
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}
