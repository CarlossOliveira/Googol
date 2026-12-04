"""ApiError: a failure the Web server turns into a JSON error answer.

Layer 2 (type). Components raise it, the application's handler answers it, so a controller never builds an error.
"""


class ApiError(Exception):
    """An error with an HTTP status, a stable code for the JavaScript and a message for the user (in Portuguese)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        """Keep what the answer needs.

        Args:
            status (int): The HTTP status.
            code (str): A short, stable name such as ``invalid_url`` (the JavaScript tells errors apart by it).
            message (str): What the user reads.
        """
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
