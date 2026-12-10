"""CallContext: what the servicers use of the context gRPC gives each call.

Layer 1 (common). A narrow view of ``grpc.ServicerContext``, so that a test can pass a small fake and a servicer cannot
use more than it declares.
"""

from collections.abc import Callable
from typing import NoReturn, Protocol

import grpc


class CallContext(Protocol):
    """The part of ``grpc.ServicerContext`` that the Gateway and the Barrel use."""

    def abort(self, code: grpc.StatusCode, details: str) -> NoReturn:
        """End the call with an error status."""
        ...

    def is_active(self) -> bool:
        """Tell whether the caller is still connected."""
        ...

    def add_callback(self, callback: Callable[[], None]) -> bool:
        """Run a callback when the call ends."""
        ...
