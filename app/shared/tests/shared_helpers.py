"""Fakes and helpers for the tests of the shared code (not a test itself).

The tests in this folder run from a service (``tests/run_all.sh`` of the backend and of the frontend), each with its
own ``PYTHONPATH`` and interpreter, so the shared code is tested in the context of both. Nothing here knows a Barrel or
a Web server.
"""

import os
from pathlib import Path

import grpc

from services.common.rpc.stubs import Stubs


def write_config(path: str | Path, text: str) -> None:
    """Write a .properties file so that Config sees it as changed, whatever the clock resolution.

    Args:
        path (str | pathlib.Path): The file.
        text (str): Its content.
    """
    before = 0
    if os.path.exists(path):
        before = os.stat(path).st_mtime_ns
    Path(path).write_text(text, encoding="utf-8")
    if before:
        os.utime(path, ns=(before + 10**9, before + 10**9))


class FakeRpcError(grpc.RpcError):
    """A failed call with a given status.

    Attributes:
        status (grpc.StatusCode): The status.
    """

    def __init__(self, status: grpc.StatusCode) -> None:
        """Keep the status.

        Args:
            status (grpc.StatusCode): The status.
        """
        super().__init__()
        self.status = status

    def code(self) -> grpc.StatusCode:
        """Return the status.

        Returns:
            grpc.StatusCode: The status.
        """
        return self.status

    def details(self) -> str:
        """Return a message.

        Returns:
            str: The status name.
        """
        return self.status.name


class FakeStubs[Stub](Stubs[Stub]):
    """Stands for ``Stubs``: a fixed stub per address.

    Attributes:
        stubs (dict[str, object]): The stub of each host:port.
    """

    def __init__(self, stubs: dict[str, Stub]) -> None:
        """Keep the stubs.

        Args:
            stubs (dict[str, object]): The stub of each host:port.
        """
        self.stubs = stubs

    def get(self, address: str) -> Stub:
        """Return the stub of an address.

        Args:
            address (str): host:port.

        Returns:
            object: Its stub.
        """
        return self.stubs[address]
