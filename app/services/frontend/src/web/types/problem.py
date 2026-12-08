"""Problem: the body of every error answer of the ``/api`` endpoints, as RFC 9457 (Problem Details) defines it.

Layer 2 (type). Sent with the media type ``application/problem+json``.
"""

from typing import TypedDict


class Problem(TypedDict):
    """One error: ``type`` names the kind (a path, stable), ``title`` the HTTP status, ``detail`` what to tell the user."""

    type: str
    title: str
    status: int
    detail: str
    instance: str
