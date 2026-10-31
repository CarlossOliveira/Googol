"""PeerSync: make a barrel's index equal to its peers' (a new barrel, or one back after a failure).

Layer 2 (barrel component). The reliable multicast only writes to the barrels of a Downloader's pool, so a barrel that
is new, was restored from an old file, or was expelled from the pool (see Outbox) lacks pages the others have.
In a round, for each peer: ask its group fingerprints (Index.fingerprints), and only for the groups that differ list
the peer's urls, keep the ones missing here and fetch those pages a few at a time (GetPages). Every page goes in with
Index.add. Each barrel pulls what it lacks from all the others, so they converge. A page's URL is its identity and
pages are never changed, so a round can be repeated, or cut short, without harm.
"""

import logging

from google.protobuf import empty_pb2

from services.barrel.components.clean_page import MAX_TEXT, clean_page
from services.barrel.components.index import GROUPS
from services.common.rpc.stubs import RECONNECT_BACKOFF, Stubs
from services.common.url.is_safe_url import MAX_URL_LENGTH, is_safe_url
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)
#: Most pages fetched in one GetPages (and the most URLs a barrel accepts in one), when the caller does not say
#: (``SYNC_BATCH``). Every barrel must use the same value.
# shortcut: a page can have 20 000 words, so 10 pages stay well under the 4 MB gRPC limit; size the batches by bytes
# if pages ever grow.
BATCH = 10
#: Seconds a peer may take to answer the first question of a round (``Fingerprints``), when the caller does not say
#: (``SYNC_PROBE_TIMEOUT``). A peer that is down or unreachable costs this much, not the whole ``timeout``.
PROBE_TIMEOUT = 2


class PeerSync:
    """Pulls from the other barrels the pages this one lacks. Thread-safe: the Index has its own lock.

    Attributes:
        index (Index): The index being completed.
        peers (Callable[[], list[str]]): The other barrels right now (host:port), re-read at every round.
        timeout (float): Seconds a peer may take to answer a call.
        probe_timeout (float): Seconds a peer may take to answer the first call of a round, Fingerprints (the others
            get ``timeout``): a peer that is down costs this much and no more.
        batch (int): Most pages fetched in one GetPages.
        max_text (int): Most characters kept of a page's title and snippet.
        max_url_length (int): Longest URL accepted, in characters.
        stubs (Stubs): One BarrelStub per peer.
    """

    def __init__(
        self,
        index,
        peers,
        timeout,
        batch=BATCH,
        max_text=MAX_TEXT,
        max_url_length=MAX_URL_LENGTH,
        probe_timeout=PROBE_TIMEOUT,
        reconnect_backoff=RECONNECT_BACKOFF,
    ):
        """Start with nothing synced; run() does a round.

        Args:
            index (Index): The index to complete.
            peers (Callable[[], list[str]]): The other barrels right now (host:port).
            timeout (float): Seconds a peer may take to answer.
            batch (int): Most pages fetched in one GetPages.
            max_text (int): Most characters kept of a page's title and snippet.
            max_url_length (int): Longest URL accepted, in characters.
            probe_timeout (float): Seconds a peer may take to answer the first call of a round (Fingerprints).
            reconnect_backoff (float): Seconds between two tries to reconnect to a peer that is down.
        """
        self.index = index
        self.peers = peers
        self.timeout = timeout
        self.probe_timeout = probe_timeout
        self.batch = batch
        self.max_text = max_text
        self.max_url_length = max_url_length
        self.stubs = Stubs(googol_pb2_grpc.BarrelStub, reconnect_backoff)

    def run(self):
        """Do one round: sync with every peer.

        Returns:
            bool: True if the round is complete: each peer was synced, or did not answer at all (it is skipped until
            the next round). False if the list of peers could not be read, or a peer failed halfway (what was
            already fetched is kept).
        """
        try:
            addresses = self.peers()
        except Exception as e:
            log.warning("sync: no barrel list", extra={"error": repr(e)})
            return False
        complete = True
        for address in addresses:
            if not self.sync_with(address):
                complete = False
        return complete

    def sync_with(self, address):
        """Pull from one peer every page it has and this barrel lacks.

        Args:
            address (str): The peer's host:port.

        Returns:
            bool: True if it was synced, or did not answer at all. False if it failed after answering.
        """
        stub = self.stubs.get(address)
        try:
            theirs = list(stub.Fingerprints(empty_pb2.Empty(), timeout=self.probe_timeout).groups)
        except Exception as e:  # down, or not a barrel that knows PeerSync: skipped until the next round
            log.info("sync: peer not reachable", extra={"barrel": address, "error": repr(e)})
            return True
        if len(theirs) != GROUPS:
            log.warning("sync: peer has another number of groups", extra={"barrel": address, "groups": len(theirs)})
            return False
        mine = self.index.fingerprints()
        added = 0
        try:
            for group in range(GROUPS):
                if theirs[group] != mine[group]:
                    added += self._pull_group(stub, group)
        except Exception as e:
            log.warning("sync failed", extra={"barrel": address, "error": repr(e)})
            return False
        if added > 0:
            log.info("synced", extra={"barrel": address, "pages": added})
        return True

    def _pull_group(self, stub, group):
        """Fetch the pages of one group that this barrel lacks.

        Args:
            stub (googol_pb2_grpc.BarrelStub): The peer.
            group (int): The group whose fingerprints differ.

        Returns:
            int: How many pages were added here.
        """
        urls = stub.GroupUrls(googol_pb2.GroupRequest(group=group), timeout=self.timeout).urls
        wanted = []
        for url in self.index.missing(list(urls)):
            if is_safe_url(url, self.max_url_length):
                wanted.append(url)
        added = 0
        start = 0
        while start < len(wanted):
            batch = wanted[start : start + self.batch]
            response = stub.GetPages(googol_pb2.UrlList(urls=batch), timeout=self.timeout)
            for received in response.pages:
                # a peer is reachable by anyone too: clean what comes from it
                page = clean_page(received, self.max_text, self.max_url_length)
                if page is not None and self.index.add(**page):
                    added += 1
            start += self.batch
        return added
