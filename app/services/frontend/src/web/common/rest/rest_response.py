"""RestResponse: what a REST call answered.

Layer 1 (common).
"""

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class RestResponse:
    """An HTTP answer: the status, the headers (names in lower case) and the body as text."""

    status: int
    headers: dict[str, str]
    text: str

    def json(self) -> object:
        """Return the body parsed as JSON.

        Raises:
            ValueError: The body is not JSON.
        """
        return json.loads(self.text)
