"""Publisher: the reliable multicast of a crawled page to every barrel of the Downloader's pool.

Layer 2 (downloader component). Two steps: IndexPage to every barrel (stored as pending, the answer is the ACK), then,
only when EVERY barrel acked, Commit to every barrel (the page becomes searchable). Both steps ignore a page a barrel
already has, so a failed delivery can always be tried again from the start.
"""

import logging

from services.common.rpc.stubs import Stubs
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)


class Publisher:
    """Delivers pages to the barrels; shared by every worker of a Downloader (its stubs are thread-safe).

    Attributes:
        addresses (Callable[[], list[str]]): The barrels of the pool right now (the config is re-read).
        timeout (float): Seconds a barrel may take to answer before it counts as failed.
        stubs (Stubs): One BarrelStub per barrel.
    """

    def __init__(self, addresses, timeout):
        """Deliver to the barrels addresses() gives at each delivery.

        Args:
            addresses (Callable[[], list[str]]): The barrels of the pool right now (host:port).
            timeout (float): Seconds a barrel may take to answer.
        """
        self.addresses = addresses
        self.timeout = timeout
        self.stubs = Stubs(googol_pb2_grpc.BarrelStub)

    def deliver(self, page):
        """Deliver one page with the two-step reliable multicast.

        Args:
            page (dict): {url, title, snippet, words, links}, as web.parse returns it.

        Returns:
            bool: True once both steps reached every barrel (the page is searchable on all of them). False if a
            barrel did not ack or commit, or the pool is empty: the state is inconsistent and nothing new is
            searchable until a later call succeeds.
        """
        addresses = self.addresses()
        if not addresses:
            return False  # no barrel at all: nowhere to keep the page
        request = googol_pb2.Page(**page)
        for address in addresses:
            try:
                self.stubs.get(address).IndexPage(request, timeout=self.timeout)
            except Exception as e:  # unreachable OR answered with an error: no ACK either way
                log.warning("barrel did not ack", extra={"barrel": address, "url": page["url"], "error": repr(e)})
                return False
        commit = googol_pb2.UrlRequest(url=page["url"])
        for address in addresses:
            try:
                self.stubs.get(address).Commit(commit, timeout=self.timeout)
            except Exception as e:
                log.warning("barrel did not commit", extra={"barrel": address, "url": page["url"], "error": repr(e)})
                return False
        return True
