"""Barrel: one Index Storage Barrel, a replica of the index (the Barrel service in proto/googol.proto).

Layer 3 (wiring): connects the Index to gRPC and sends the heartbeats. Built and served by src/barrel.py, one process
per barrel.

Replication (reliable multicast): a Downloader worker sends each page to every barrel of its pool (IndexPage: stored
as pending, the answer is the ACK) and only when ALL of them acked sends Commit, which makes it searchable there.
A barrel outside that pool, added later, or expelled from the pool after failing, does not get those pages that way:
PeerSync fetches them from the other barrels (every barrel in BARRELS), in a round at the start and every
SYNC_INTERVAL seconds.

Heartbeat: every HEARTBEAT_INTERVAL seconds, RegisterBarrel goes to every Gateway in the config (GATEWAYS), re-read at
each round. None is sent until the first sync round has completed (right
after it, one goes out at once), so the Gateways never search a barrel that is still catching up.

Membership: the config is the truth about who is part of the system. A barrel whose address is not in BARRELS (never
listed, or taken out while it runs) is disconnected: it sends no heartbeats and does not sync, until it is listed.
Gateways, Downloaders and the other barrels stop using it by themselves, as they re-read the same list.
"""

import logging
import threading
import time

import grpc
from google.protobuf import empty_pb2

from services.barrel.components.clean_page import clean_page
from services.barrel.components.index import GROUPS, Index
from services.barrel.components.peer_sync import PeerSync
from services.barrel.components.search_stats import SearchStats
from services.common.config.resources import Resources
from services.common.rpc.stubs import Stubs
from services.common.threads.loop import Loop
from services.common.threads.periodic import Periodic
from services.common.url.is_safe_url import is_safe_url
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)


class Barrel(googol_pb2_grpc.BarrelServicer):
    """The Barrel service over one Index.

    Attributes:
        address (str): host:port the others reach this barrel at (its identity in the config).
        resources (Resources): The Gateways and Barrels listed in the config.
        timeout (float): Seconds a Gateway or a peer may take to answer.
        sync_interval (float): Seconds between the PeerSync rounds.
        batch (int): Most pages in one GetPages (asked of the others, and accepted from them).
        known_batch (int): Most URLs in one Known call.
        max_text (int): Most characters stored of a page's title and snippet.
        max_url_length (int): Longest URL accepted, in characters.
        stats_top (int): Most queries SearchStats reports (the most common ones).
        index (Index): The index.
        search_stats (SearchStats): The searches this barrel served, in memory; saved to the index every
            SEARCH_STATS_FLUSH seconds and when the barrel stops.
        saved_searches (int): How many searches the last saved snapshot had (nothing is written when it did not change).
        gateways (Stubs): One GatewayStub per Gateway.
        peer_sync (PeerSync): Fetches the pages this barrel lacks from the other barrels.
        ready (threading.Event): Set once the first sync round has completed; heartbeats are only sent after that.
            Cleared when the barrel is taken out of BARRELS.
        changed (threading.Condition): Notified each time the size or the search statistics change (WatchReport waits
            on it; its lock guards version only).
        version (int): Counts those changes.
        listed (bool): Whether the last check found this barrel's address in BARRELS (only for logging the changes).
    """

    def __init__(self, address, path, config):
        """Open the index and start the heartbeats and the sync rounds (the first round starts at once).

        Args:
            address (str): This barrel's host:port.
            path (str): Its ZODB file.
            config (Config): The configuration (BARREL_TIMEOUT, HEARTBEAT_INTERVAL, SYNC_INTERVAL, SYNC_BATCH,
                SYNC_PROBE_TIMEOUT, RECONNECT_BACKOFF, KNOWN_BATCH, MAX_TEXT, MAX_URL_LENGTH, SEARCH_STATS_TOP, SEARCH_STATS_FLUSH, GATEWAYS and BARRELS).
        """
        self.address = address
        self.resources = Resources(config)
        self.timeout = float(config.get("BARREL_TIMEOUT"))
        self.sync_interval = float(config.get("SYNC_INTERVAL"))
        self.batch = int(config.get("SYNC_BATCH"))
        self.known_batch = int(config.get("KNOWN_BATCH"))
        self.max_text = int(config.get("MAX_TEXT"))
        self.max_url_length = int(config.get("MAX_URL_LENGTH"))
        self.stats_top = int(config.get("SEARCH_STATS_TOP"))
        self.changed = threading.Condition()
        self.version = 0
        self.index = Index(path, self._bump)
        counts, seconds, searches = self.index.load_search_stats()
        self.search_stats = SearchStats(counts, seconds, searches)
        self.saved_searches = searches
        reconnect_backoff = float(config.get("RECONNECT_BACKOFF"))
        self.gateways = Stubs(googol_pb2_grpc.GatewayStub, reconnect_backoff)
        self.peer_sync = PeerSync(
            self.index,
            self._peers,
            self.timeout,
            self.batch,
            self.max_text,
            self.max_url_length,
            float(config.get("SYNC_PROBE_TIMEOUT")),
            reconnect_backoff,
        )
        self.ready = threading.Event()
        self.listed = True
        Periodic("heartbeat", float(config.get("HEARTBEAT_INTERVAL")), self._heartbeat).start()
        Periodic("save-stats", float(config.get("SEARCH_STATS_FLUSH")), self.save_search_stats).start()
        Loop("sync", self._sync_step).start()

    def _peers(self):
        """Return the other barrels right now.

        Returns:
            list[str]: Every barrel in the config (the config is re-read), except this one.

        Raises:
            KeyError: The BARRELS list is missing.
        """
        others = []
        for address in self.resources.every("barrels"):
            if address != self.address:
                others.append(address)
        return others

    def _is_listed(self):
        """Tell whether this barrel is part of the system: its address is in BARRELS (re-read at each call).

        Returns:
            bool: True if it is, or if the list cannot be read (a broken config must not disconnect anyone).
        """
        try:
            return self.address in self.resources.every("barrels")
        except KeyError:
            return True

    def _sync_step(self):
        """Run one PeerSync round if this barrel is listed, then sleep until the next.

        A barrel taken out of BARRELS disconnects: it stops syncing and stops being ready, even though its process
        keeps running. Listed again, it must complete a sync round before its heartbeats start again.

        Never raises (an exception would end the thread): a failed round is logged and tried again next time.

        Returns:
            bool: Always True: the thread never ends by itself.
        """
        listed = self._is_listed()
        if listed != self.listed:
            self.listed = listed
            if listed:
                log.info("listed in BARRELS: connected")
            else:
                log.info("not in BARRELS: disconnected until it is listed again")
        if listed:
            self._sync_round()
        else:
            self.ready.clear()
        time.sleep(self.sync_interval)
        return True

    def _sync_round(self):
        """Run one PeerSync round. The first round that completes makes the barrel ready.

        Never raises: a failed round is logged and tried again at the next step.
        """
        try:
            complete = self.peer_sync.run()
        except Exception:
            log.exception("sync round failed")
            complete = False
        if complete and not self.ready.is_set():
            self.ready.set()
            log.info("synced: ready for searches")
            self._heartbeat()  # right away: no need to wait an interval before the Gateways use it

    def _heartbeat(self):
        """Send RegisterBarrel to every Gateway, once the first sync round has completed.

        Nothing is sent while the barrel is not in BARRELS. Never raises: a Gateway that does not answer gets the
        next heartbeat, a broken config is reported and tried again next round.
        """
        if not self._is_listed():
            self.ready.clear()  # when it is listed again it must catch up first
            return
        if not self.ready.is_set():
            return  # still catching up: the Gateways must not search a barrel that lacks pages
        try:
            addresses = self.resources.every("gateways")
        except Exception as e:
            log.warning("heartbeat: no gateway list", extra={"error": repr(e)})
            return
        request = googol_pb2.RegisterBarrelRequest(address=self.address)
        for address in addresses:
            try:
                self.gateways.get(address).RegisterBarrel(request, timeout=self.timeout)
            except Exception:
                pass  # down or restarting: it will hear from this barrel at the next heartbeat

    # --- used by the Gateway ---

    def Search(self, request, context):
        """Search the committed pages.

        Args:
            request (googol_pb2.BarrelSearchRequest): Lower-case terms (a page must have all of them).
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.SearchResponse: The pages found, most inbound links first: from ``request.offset``, at most
            ``request.limit`` of them (all of them if the limit is 0). The search and its time go into the barrel's
            statistics.
        """
        started = time.perf_counter()
        results = []
        for r in self.index.search(list(request.terms), max(request.offset, 0), max(request.limit, 0)):
            results.append(googol_pb2.Result(**r))
        seconds = time.perf_counter() - started
        if len(request.terms) > 0:
            self.search_stats.record(" ".join(request.terms), seconds)
            self._bump()
        return googol_pb2.SearchResponse(results=results, seconds=seconds)

    def _bump(self):
        """Tell the WatchReport calls that the size or the search statistics changed."""
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def _report(self):
        """Build the report WatchReport sends.

        Returns:
            googol_pb2.BarrelReport: The number of searchable pages and the search statistics.
        """
        return googol_pb2.BarrelReport(size=self.index.size(), stats=self.SearchStats(None, None))

    def WatchReport(self, request, context):
        """Stream the size and the search statistics: now, then once after each change.

        The Gateways subscribe to this instead of asking. Changes that come together (a batch of pages) share one
        message, and a message equal to the last one is not sent. The call ends when the subscriber leaves.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The subscriber's call.

        Yields:
            googol_pb2.BarrelReport: The report, each time it differs from the last message.
        """
        # ponytail: index.size() walks a tree (O(n)) once per message; keep a counter in the Index if pages are millions
        context.add_callback(self._bump)  # wakes the wait below when the subscriber leaves
        version = -1
        last = None
        while context.is_active():
            with self.changed:
                while self.version == version and context.is_active():
                    self.changed.wait()
                version = self.version
            report = self._report()
            if report != last:
                last = report
                yield report

    def SearchStats(self, request, context):
        """Return the statistics of the searches this barrel served.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.SearchStatsResponse: Its ``SEARCH_STATS_TOP`` most common queries with their counts, the total
            time of its searches and how many there were.
        """
        top = []
        for query, count in self.search_stats.top(self.stats_top):
            top.append(googol_pb2.QueryCount(query=query, count=count))
        seconds, searches = self.search_stats.totals()
        return googol_pb2.SearchStatsResponse(top_queries=top, search_seconds=seconds, searches=searches)

    def save_search_stats(self):
        """Save the search statistics to the index, unless they have not changed since the last save.

        Never raises (it runs in a periodic thread, where an exception would end it): a failure is logged and the
        next call tries again.
        """
        counts, seconds, searches = self.search_stats.snapshot()
        if searches == self.saved_searches:
            return
        try:
            self.index.save_search_stats(counts, seconds, searches)
            self.saved_searches = searches
        except Exception:
            log.exception("could not save the search statistics")

    def Inlinks(self, request, context):
        """Return the committed pages that link to a URL.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.InlinksResponse: Their URLs.
        """
        return googol_pb2.InlinksResponse(urls=self.index.inlinks_of(request.url))

    def Size(self, request, context):
        """Return how many pages are searchable here.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.SizeResponse: The number of committed pages.
        """
        return googol_pb2.SizeResponse(size=self.index.size())

    # --- used by the Downloaders ---

    def IndexPage(self, request, context):
        """Store a page as pending (step 1 of the reliable multicast); answering is the ACK.

        A page already pending or committed is acked again. An invalid URL is acked and dropped: an error would make
        the worker retry it forever. The title and snippet are cleaned (clean_text) and unsafe links dropped.

        Args:
            request (googol_pb2.Page): The page.
            context (grpc.ServicerContext): The call.

        Returns:
            google.protobuf.empty_pb2.Empty: The ACK.
        """
        # a barrel is reachable by anyone on the network: it cleans what it stores
        page = clean_page(request, self.max_text, self.max_url_length)
        if page is not None:
            self.index.add_pending(**page)
        return empty_pb2.Empty()

    def Commit(self, request, context):
        """Make a pending page searchable (step 2): every barrel of the pool acked it.

        Args:
            request (googol_pb2.UrlRequest): The page's URL.
            context (grpc.ServicerContext): The call, aborted if the page never arrived.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.

        Raises:
            grpc.RpcError: Through context.abort: NOT_FOUND if this barrel never got the page (the worker sends
                IndexPage again).
        """
        if not is_safe_url(request.url, self.max_url_length):
            return empty_pb2.Empty()  # its IndexPage was dropped too
        if not self.index.commit(request.url):
            context.abort(grpc.StatusCode.NOT_FOUND, "page not received: send IndexPage again")
        return empty_pb2.Empty()

    def IndexPages(self, request, context):
        """Store several pages as pending in one transaction (step 1 for a batch); answering is the ACK of all.

        Same rules as IndexPage for each page: one already pending or committed is acked again, one with an invalid
        URL is acked and dropped, and title, snippet and links are cleaned.

        Args:
            request (googol_pb2.PageList): The pages.
            context (grpc.ServicerContext): The call.

        Returns:
            google.protobuf.empty_pb2.Empty: The ACK.
        """
        pages = []
        for received in request.pages:
            page = clean_page(received, self.max_text, self.max_url_length)
            if page is not None:
                pages.append(page)
        self.index.add_pending_many(pages)
        return empty_pb2.Empty()

    def CommitPages(self, request, context):
        """Make several pending pages searchable in one transaction (step 2 for a batch).

        All or nothing: if this barrel never got one of the pages nothing is committed. A URL that is not safe is
        skipped (its IndexPage was dropped too).

        Args:
            request (googol_pb2.UrlList): The pages' URLs.
            context (grpc.ServicerContext): The call, aborted if a page never arrived.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.

        Raises:
            grpc.RpcError: Through context.abort: NOT_FOUND if this barrel never got one of the pages (the worker
                sends IndexPages again).
        """
        urls = []
        for url in request.urls:
            if is_safe_url(url, self.max_url_length):
                urls.append(url)
        if not self.index.commit_many(urls):
            context.abort(grpc.StatusCode.NOT_FOUND, "page not received: send IndexPages again")
        return empty_pb2.Empty()

    # --- used by the other Barrels (PeerSync) ---

    def Fingerprints(self, request, context):
        """Return the fingerprint of each group of committed URLs.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.FingerprintsResponse: GROUPS numbers; a group is equal on two barrels when they match.
        """
        return googol_pb2.FingerprintsResponse(groups=self.index.fingerprints())

    def GroupUrls(self, request, context):
        """Return the committed URLs of one group.

        Args:
            request (googol_pb2.GroupRequest): The group number.
            context (grpc.ServicerContext): The call, aborted if the group does not exist.

        Returns:
            googol_pb2.UrlList: Its URLs.

        Raises:
            grpc.RpcError: Through context.abort: INVALID_ARGUMENT if the group is not in 0 to GROUPS - 1.
        """
        if request.group < 0 or request.group >= GROUPS:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "group out of range")
        return googol_pb2.UrlList(urls=self.index.urls_in(request.group))

    def Known(self, request, context):
        """Return which of some URLs are already committed here, so the Gateway need not queue them.

        Args:
            request (googol_pb2.UrlList): The URLs asked about, at most ``known_batch``.
            context (grpc.ServicerContext): The call, aborted if too many are asked at once.

        Returns:
            googol_pb2.UrlList: The ones committed here, in the same order (a pending page does not count).

        Raises:
            grpc.RpcError: Through context.abort: INVALID_ARGUMENT if more than ``known_batch`` URLs are asked.
        """
        if len(request.urls) > self.known_batch:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "too many urls")
        asked = list(request.urls)
        absent = set(self.index.missing(asked))
        known = []
        for url in asked:
            if url not in absent:
                known.append(url)
        return googol_pb2.UrlList(urls=known)

    def GetPages(self, request, context):
        """Return whole committed pages, for a barrel that lacks them.

        Args:
            request (googol_pb2.UrlList): The URLs wanted, at most ``batch``.
            context (grpc.ServicerContext): The call, aborted if too many are asked at once.

        Returns:
            googol_pb2.PageList: The pages committed here; the unknown URLs are skipped.

        Raises:
            grpc.RpcError: Through context.abort: INVALID_ARGUMENT if more than ``batch`` URLs are asked (the
                answer would risk the 4 MB gRPC limit).
        """
        if len(request.urls) > self.batch:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "too many urls")
        pages = []
        for page in self.index.pages(list(request.urls)):
            pages.append(googol_pb2.Page(**page))
        return googol_pb2.PageList(pages=pages)
