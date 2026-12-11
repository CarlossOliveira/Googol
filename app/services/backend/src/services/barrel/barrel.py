"""Barrel: one Index Storage Barrel, a replica of the index (the Barrel service in proto/googol.proto).

Layer 3 (wiring): connects the Index to gRPC and sends the heartbeats. Built and served by src/barrel.py, one process
per barrel.

Replication (reliable multicast): a Downloader worker sends each page to every barrel of its pool (IndexPage: stored
as pending, the answer is the ACK) and only when ALL of them acked sends Commit, which makes it searchable there.
A barrel outside that pool, added later, or expelled from the pool after failing, does not get those pages that way:
PeerSync fetches them from the other barrels (every barrel in BARRELS). It only reintegrates a barrel: it runs at the
start (until a round completes) and when a Downloader takes the barrel back into its pool and calls Resync. While
all the barrels get every page by multicast, no sync round runs.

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
from collections.abc import Generator
from pathlib import Path

import grpc
from google.protobuf import empty_pb2

from services.barrel.components.clean_page import clean_page
from services.barrel.components.index import GROUPS, Index
from services.barrel.components.peer_sync import PeerSync
from services.barrel.components.search_stats import SearchStats
from services.common.config.config import Config
from services.common.config.resources import Resources
from services.common.rpc.call_context import CallContext
from services.common.rpc.stubs import Stubs
from services.common.threads.loop import Loop
from services.common.threads.periodic import Periodic
from services.common.url.is_safe_url import is_safe_url
from stubs.proto import googol_pb2, googol_pb2_grpc

#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)


class Barrel(googol_pb2_grpc.BarrelServicer):
    """The Barrel service over one Index."""

    def __init__(self, address: str, path: str | Path, config: Config) -> None:
        """Open the index and start the heartbeats and the sync thread (the first round starts at once).

        Args:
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
        self.resync = threading.Event()
        self.listed = True
        Periodic("heartbeat", float(config.get("HEARTBEAT_INTERVAL")), self._heartbeat).start()
        Periodic("save-stats", float(config.get("SEARCH_STATS_FLUSH")), self.save_search_stats).start()
        Loop("sync", self._sync_step).start()

    def _peers(self) -> list[str]:
        """Return the other barrels right now.

        Raises:
            KeyError: The BARRELS list is missing.
        """
        others = []
        for address in self.resources.every("barrels"):
            if address != self.address:
                others.append(address)
        return others

    def _is_listed(self) -> bool:
        """Tell whether this barrel is part of the system: its address is in BARRELS (re-read at each call)."""
        try:
            return self.address in self.resources.every("barrels")
        except KeyError:
            return True

    def _sync_step(self) -> bool:
        """Run a PeerSync round if this barrel is listed and needs one, then wait for the next reason to run.

        A round is needed while the barrel is not ready (start, or listed again) and after a Resync request. With
        neither, the thread only wakes every SYNC_INTERVAL seconds to check the membership. A round that does not
        complete is tried again after SYNC_INTERVAL seconds.

        A barrel taken out of BARRELS disconnects: it stops syncing and stops being ready, even though its process
        keeps running. Listed again, it must complete a sync round before its heartbeats start again.

        Never raises (an exception would end the thread): a failed round is logged and tried again next time.
        """
        listed = self._is_listed()
        if listed != self.listed:
            self.listed = listed
            if listed:
                log.info("listed in BARRELS: connected")
            else:
                log.info("not in BARRELS: disconnected until it is listed again")
        if not listed:
            self.ready.clear()
        elif self.resync.is_set() or not self.ready.is_set():
            if not self._sync_round():
                time.sleep(self.sync_interval)
                return True
        self.resync.wait(self.sync_interval)
        return True

    def _sync_round(self) -> bool:
        """Run one PeerSync round. The first round that completes makes the barrel ready.

        A Resync request that arrives during the round is kept for the next one; one that the round did not
        satisfy (it did not complete) is kept too.

        Returns:
            bool: Whether the round completed.

        Never raises: a failed round is logged and tried again at the next step.
        """
        requested = self.resync.is_set()
        self.resync.clear()
        try:
            complete = self.peer_sync.run()
        except Exception:
            log.exception("sync round failed")
            complete = False
        if requested and not complete:
            self.resync.set()
        if complete and not self.ready.is_set():
            self.ready.set()
            log.info("synced: ready for searches")
            self._heartbeat()  # right away: no need to wait an interval before the Gateways use it
        return complete

    def _heartbeat(self) -> None:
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

    def Search(self, request: googol_pb2.BarrelSearchRequest, context: CallContext) -> googol_pb2.SearchResponse:
        """Search the committed pages.

        Args:
            request (googol_pb2.BarrelSearchRequest): Lower-case terms (a page must have all of them).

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

    def _bump(self) -> None:
        """Tell the WatchReport calls that the size or the search statistics changed."""
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def _report(self) -> googol_pb2.BarrelReport:
        """Build the report WatchReport sends."""
        return googol_pb2.BarrelReport(size=self.index.size(), stats=self._search_stats())

    def WatchReport(self, request: empty_pb2.Empty, context: CallContext) -> Generator[googol_pb2.BarrelReport]:
        """Stream the size and the search statistics: now, then once after each change.

        The Gateways subscribe to this instead of asking. Changes that come together (a batch of pages) share one
        message, and a message equal to the last one is not sent. The call ends when the subscriber leaves.

        Yields:
            googol_pb2.BarrelReport: The report, each time it differs from the last message.
        """
        context.add_callback(self._bump)  # wakes the wait below when the subscriber leaves
        version = -1
        last: googol_pb2.BarrelReport | None = None
        while context.is_active():
            with self.changed:
                while self.version == version and context.is_active():
                    self.changed.wait()
                version = self.version
            report = self._report()
            if report != last:
                last = report
                yield report

    def SearchStats(self, request: empty_pb2.Empty, context: CallContext) -> googol_pb2.SearchStatsResponse:
        """Return the statistics of the searches this barrel served.

        Returns:
            googol_pb2.SearchStatsResponse: Its ``SEARCH_STATS_TOP`` most common queries with their counts, the total
            time of its searches and how many there were.
        """
        return self._search_stats()

    def _search_stats(self) -> googol_pb2.SearchStatsResponse:
        """Build the statistics this barrel measured."""
        top = []
        for query, count in self.search_stats.top(self.stats_top):
            top.append(googol_pb2.QueryCount(query=query, count=count))
        seconds, searches = self.search_stats.totals()
        return googol_pb2.SearchStatsResponse(top_queries=top, search_seconds=seconds, searches=searches)

    def save_search_stats(self) -> None:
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

    def Inlinks(self, request: googol_pb2.UrlRequest, context: CallContext) -> googol_pb2.InlinksResponse:
        """Return the committed pages that link to a URL."""
        return googol_pb2.InlinksResponse(urls=self.index.inlinks_of(request.url))

    def Size(self, request: empty_pb2.Empty, context: CallContext) -> googol_pb2.SizeResponse:
        """Return how many pages are searchable here."""
        return googol_pb2.SizeResponse(size=self.index.size())

    def IndexPage(self, request: googol_pb2.Page, context: CallContext) -> empty_pb2.Empty:
        """Store a page as pending (step 1 of the reliable multicast); answering is the ACK.

        A page already pending or committed is acked again. An invalid URL is acked and dropped: an error would make
        the worker retry it forever. The title and snippet are cleaned (clean_text) and unsafe links dropped.
        """
        # a barrel is reachable by anyone on the network: it cleans what it stores
        page = clean_page(request, self.max_text, self.max_url_length)
        if page is not None:
            self.index.add_pending(**page)
        return empty_pb2.Empty()

    def Commit(self, request: googol_pb2.UrlRequest, context: CallContext) -> empty_pb2.Empty:
        """Make a pending page searchable (step 2): every barrel of the pool acked it.

        Raises:
            grpc.RpcError: Through context.abort: NOT_FOUND if this barrel never got the page (the worker sends
                IndexPage again).
        """
        if not is_safe_url(request.url, self.max_url_length):
            return empty_pb2.Empty()  # its IndexPage was dropped too
        if not self.index.commit(request.url):
            context.abort(grpc.StatusCode.NOT_FOUND, "page not received: send IndexPage again")
        return empty_pb2.Empty()

    def IndexPages(self, request: googol_pb2.PageList, context: CallContext) -> empty_pb2.Empty:
        """Store several pages as pending in one transaction (step 1 for a batch); answering is the ACK of all.

        Same rules as IndexPage for each page: one already pending or committed is acked again, one with an invalid
        URL is acked and dropped, and title, snippet and links are cleaned.
        """
        pages = []
        for received in request.pages:
            page = clean_page(received, self.max_text, self.max_url_length)
            if page is not None:
                pages.append(page)
        self.index.add_pending_many(pages)
        return empty_pb2.Empty()

    def CommitPages(self, request: googol_pb2.UrlList, context: CallContext) -> empty_pb2.Empty:
        """Make several pending pages searchable in one transaction (step 2 for a batch).

        All or nothing: if this barrel never got one of the pages nothing is committed. A URL that is not safe is
        skipped (its IndexPage was dropped too).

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

    def Fingerprints(self, request: empty_pb2.Empty, context: CallContext) -> googol_pb2.FingerprintsResponse:
        """Return the fingerprint of each group of committed URLs.

        Returns:
            googol_pb2.FingerprintsResponse: GROUPS numbers; a group is equal on two barrels when they match.
        """
        return googol_pb2.FingerprintsResponse(groups=self.index.fingerprints())

    def GroupUrls(self, request: googol_pb2.GroupRequest, context: CallContext) -> googol_pb2.UrlList:
        """Return the committed URLs of one group.

        Args:
            context (grpc.ServicerContext): The call, aborted if the group does not exist.

        Raises:
            grpc.RpcError: Through context.abort: INVALID_ARGUMENT if the group is not in 0 to GROUPS - 1.
        """
        if request.group < 0 or request.group >= GROUPS:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "group out of range")
        return googol_pb2.UrlList(urls=self.index.urls_in(request.group))

    def Known(self, request: googol_pb2.UrlList, context: CallContext) -> googol_pb2.UrlList:
        """Return which of some URLs are already committed here, so the Gateway need not queue them.

        Args:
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

    def GetPages(self, request: googol_pb2.UrlList, context: CallContext) -> googol_pb2.PageList:
        """Return whole committed pages, for a barrel that lacks them.

        Args:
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

    def Resync(self, request: empty_pb2.Empty, context: CallContext) -> empty_pb2.Empty:
        """Ask for a PeerSync round at once: a Downloader took this barrel back into its pool after expelling it.

        The call returns before the round ends.
        """
        log.info("resync requested")
        self.resync.set()
        return empty_pb2.Empty()
