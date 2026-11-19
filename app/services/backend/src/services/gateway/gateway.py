"""Gateway: the gRPC entry point for clients and the work queue of the Downloaders (proto/googol.proto).

Layer 3 (wiring): only connects the pieces (Registry, BarrelInfo, Seen, the queue) and holds the policy. Built and
served by src/gateway.py, which passes ``barrels``: a callable giving the barrels this Gateway searches right now
(every one in BARRELS), re-read at every search.

Recovering: while a live barrel lags behind the others, Search and Inlinks skip it and go on with the barrels that
are in sync, so no answer is built on incomplete data; they are refused (UNAVAILABLE, RECOVERING) only when no barrel
is in sync (see Consistency). A barrel that is down does not count as lagging.

Barrels: never polled for liveness. Each one calls RegisterBarrel every few seconds; silent for 3 intervals means not
used until its next heartbeat. Load balancing: each search goes to the barrel that is both listed and alive with the fewest
calls in progress (ties go to the lowest average search processing time, 0 until its first answer); one that does not answer is skipped until its next heartbeat.

URL queue: one, in memory (lost if the Gateway restarts). Client URLs (IndexUrl) and links found by the workers
(AddUrls) go to the back if this Gateway never accepted them before (Seen). Workers take them with NextUrl, which
blocks on the queue while it is empty (no busy waiting) and answers "" after NEXT_URL_WAIT seconds, or as soon as its
worker disconnects. queue.Queue hands each URL to exactly one caller.
"""

import logging
import queue
import threading
import time
from functools import partial
from collections import Counter
from urllib.parse import urldefrag

import grpc
from google.protobuf import empty_pb2, json_format, struct_pb2

from services.common.heartbeat.registry import Registry
from services.common.rpc.stubs import RECONNECT_BACKOFF, channel_options
from services.common.threads.loop import Loop
from services.common.text.words import words
from services.common.url.is_safe_url import MAX_URL_LENGTH, is_safe_url
from services.common.url.site_of import site_of
from services.gateway.components.barrel_info import BarrelInfo
from services.gateway.components.consistency import Consistency
from services.gateway.components.robots import MAX_ROBOTS_BYTES, ROBOTS_TTL, Robots
from services.gateway.components.seen import Seen
from stubs.proto import googol_pb2, googol_pb2_grpc

log = logging.getLogger(__name__)

#: gRPC codes meaning a barrel is unreachable (skip it), as opposed to one that answered with an error.
DOWN = (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED)

#: What a refused Search or Inlinks says while a live barrel lags behind the others (the client explains it).
#: ``BarrelStats.state``: the barrel holds the same pages as the largest one and answers searches.
SYNCED = "synced"
#: ``BarrelStats.state``: the barrel answers but lags behind; searches skip it until it catches up.
SYNCING = "syncing"
#: ``BarrelStats.state``: the barrel is listed but does not answer; searches go on without it.
DOWN_STATE = "down"
#: What a search is refused with while no barrel is in sync.
RECOVERING = "system recovering: the barrels are catching up with each other, try again in a moment"


class Gateway(googol_pb2_grpc.GatewayServicer):
    """The Gateway service: searches through the barrels, the URL queue and the stats.

    Attributes:
        barrel_timeout (float): Seconds a barrel may take to answer before it counts as down.
        next_url_wait (float): Seconds NextUrl waits for a URL before answering "".
        page_size (int): Results per page of a search.
        max_search_pages (int): Most pages one Search answers (a request for more, or for all, is cut to this).
        known_batch (int): Most URLs asked of a barrel in one Known call.
        consistency (Consistency): Whether the live barrels hold the same pages; if they do not (twice in a row),
            Search and Inlinks skip the lagging ones, and are refused with RECOVERING only if none is in sync.
        prints (dict[str, list[int]]): The fingerprints of each barrel that answered the last check.
        max_query_length (int): Longest search query accepted, in characters (longer ones are refused, not cut).
        disconnect_check (float): Seconds between the checks of NextUrl and WatchStats that their caller is still
            connected (they block meanwhile, no spinning).
        max_url_length (int): Longest URL accepted, in characters (longer ones are refused as invalid).
        max_queue (int): Most URLs waiting in the queue; beyond that new ones are refused.
        reconnect_backoff (float): Seconds between two tries to reconnect to a barrel that is down.
        lock (threading.Lock): Guards barrels (and the times in each BarrelInfo) and version. Never held while
            calling another process.
        changed (threading.Condition): On lock; notified each time the stats may have changed (WatchStats waits on it).
        version (int): Counts those changes.
        barrels (dict[str, BarrelInfo]): Every barrel that ever sent a heartbeat (or was listed at start).
        assigned (Callable[[], list[str]]): The barrels this Gateway may search right now.
        barrel_beats (Registry): Which barrels sent a recent heartbeat.
        seen (Seen): The last URLs this Gateway accepted (a FIFO with a ceiling).
        robots (Robots): The robots.txt files the workers published, shared by every worker that asks GetRobots.
        urls (queue.Queue): URLs waiting for a worker, first come first served; holds at most max_queue.
        reports (dict[str, tuple[int, googol_pb2.SearchStatsResponse]]): For each barrel whose WatchReport stream is
            open, its last (size, search statistics), pushed by the barrel. The statistics are the barrel's own (it
            counts the searches it served), so every Gateway shows the same numbers.
    """

    def __init__(
        self,
        barrels,
        heartbeat_interval=5,
        barrel_timeout=5,
        next_url_wait=10,
        page_size=10,
        max_query_length=200,
        disconnect_check=1,
        max_url_length=MAX_URL_LENGTH,
        max_queue=100000,
        robots_ttl=ROBOTS_TTL,
        max_search_pages=50,
        max_seen=0,
        known_batch=500,
        consistency_interval=0,
        reconnect_backoff=RECONNECT_BACKOFF,
    ):
        """Start with an empty queue; the barrels listed now get one grace period before their first heartbeat.

        Args:
            barrels (Callable[[], list[str]]): The barrels this Gateway may search right now (host:port).
            heartbeat_interval (float): Seconds between a barrel's heartbeats; 3 missed means dead.
            barrel_timeout (float): Seconds a barrel may take to answer.
            next_url_wait (float): Seconds NextUrl waits for a URL.
            page_size (int): Results per page of a search.
            max_query_length (int): Longest search query accepted, in characters.
            disconnect_check (float): Seconds between the checks that the caller of NextUrl or WatchStats is still
                connected.
            max_url_length (int): Longest URL accepted, in characters.
            max_queue (int): Most URLs waiting in the queue; a URL that finds it full is refused (and forgotten, so it
                can be accepted later).
            robots_ttl (float): Seconds the robots.txt a worker published for a site is kept.
            max_search_pages (int): Most pages one Search answers, so one call stays far from the 4 MB of gRPC.
            max_seen (int): Most URLs Seen remembers (0: no limit). One it forgot is asked of a barrel if it comes
                again.
            known_batch (int): Most URLs in one Known call to a barrel (the barrel refuses more).
            consistency_interval (float): Seconds between two checks that the barrels hold the same pages (0: every
                Search and Inlinks checks).
            reconnect_backoff (float): Seconds between two tries to reconnect to a barrel that is down, so one that
                came back is reached at once.
        """
        self.reconnect_backoff = reconnect_backoff
        self.barrel_timeout = barrel_timeout
        self.next_url_wait = next_url_wait
        self.page_size = page_size
        self.max_search_pages = max_search_pages
        self.known_batch = known_batch
        self.consistency = Consistency(consistency_interval)
        self.prints = {}
        self.max_query_length = max_query_length
        self.disconnect_check = disconnect_check
        self.max_url_length = max_url_length
        self.max_queue = max_queue
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.version = 0
        self.barrels = {}
        self.reports = {}  # before _register below: its watcher threads write here
        self.assigned = barrels
        self.barrel_beats = Registry(3 * heartbeat_interval)
        for address in barrels():
            self._register(address)
        self.seen = Seen(max_seen)
        self.robots = Robots(robots_ttl)
        self.urls = queue.Queue(maxsize=max_queue)

    def _register(self, address):
        """Record a heartbeat of a barrel, creating its BarrelInfo the first time.

        Args:
            address (str): The barrel's host:port.
        """
        with self.lock:
            created = address not in self.barrels
            if created:
                self.barrels[address] = BarrelInfo(self._new_stub(address))
        if created:
            Loop("watch-" + address, partial(self._watch_barrel, address)).start()
        was_live = address in self.barrel_beats.live()
        self.barrel_beats.beat(address)
        if not was_live:
            with self.lock:
                self._bump()  # a barrel joined or came back: the watchers hear it at once

    def _new_stub(self, address):
        """Open the channel to a barrel (a test seam: the tests put a fake here).

        Args:
            address (str): The barrel's host:port.

        Returns:
            googol_pb2_grpc.BarrelStub: Its stub.
        """
        channel = grpc.insecure_channel(address, options=channel_options(self.reconnect_backoff))
        return googol_pb2_grpc.BarrelStub(channel)

    def _watch_barrel(self, address):
        """Follow one barrel's WatchReport stream until it ends, then wait ``reconnect_backoff`` s (one Loop step).

        Each report replaces the barrel's entry in ``reports`` and wakes the WatchStats calls. When the stream ends
        (the barrel stopped or is down) the entry goes, so the next statistics ask the barrel directly and show it as
        down if it does not answer.

        Args:
            address (str): The barrel's host:port.

        Returns:
            bool: Always True (the thread follows the barrel for as long as the Gateway lives).
        """
        # ponytail: a barrel that left BARRELS is still retried every reconnect_backoff s (one cheap failed call)
        try:
            for report in self.barrels[address].stub.WatchReport(empty_pb2.Empty()):
                with self.lock:
                    self.reports[address] = (report.size, report.stats)
                    self._bump()
        except grpc.RpcError:
            pass
        with self.lock:
            self.reports.pop(address, None)
            self._bump()
        time.sleep(self.reconnect_backoff)
        return True

    def _bump(self):
        """Tell the WatchStats calls that the stats may have changed.

        Call it with lock held.
        """
        self.version += 1
        self.changed.notify_all()

    def _usable(self):
        """Return the barrels this Gateway may use now.

        Returns:
            list[str]: The listed barrels that sent a recent heartbeat, in the config's order.
        """
        live = self.barrel_beats.live()
        addresses = []
        for address in self.assigned():
            if address in live:
                addresses.append(address)
        return addresses

    def _accept(self, url):
        """Queue a URL that is neither in Seen nor already indexed on a barrel.

        The fragment is dropped ("page#a" and "page" are the same page) and it must pass is_safe_url (plain http(s), no
        control characters...). A URL Seen forgot is asked of a barrel (see _without_indexed).

        Args:
            url (str): The URL, from a client or found in a page.

        Returns:
            bool: True if it was queued.

        Raises:
            queue.Full: If max_queue URLs are already waiting. The URL is not kept in Seen, so it can come again.
        """
        url = urldefrag(url)[0]
        if not is_safe_url(url, self.max_url_length):
            return False
        if not self.seen.add(url):
            return False
        if len(self._without_indexed([url])) == 0:
            return False  # a barrel has it already: it stays in Seen, so the barrel is not asked again soon
        try:
            self.urls.put_nowait(url)
        except queue.Full:
            self._forget(url)
            raise
        return True

    def _forget(self, url):
        """Undo the acceptance of a URL that did not fit in the queue.

        Args:
            url (str): The URL, as _accept stored it.
        """
        self.seen.remove(url)

    def _accept_many(self, urls):
        """Queue the URLs that are neither in Seen nor already indexed, taking each lock once for the whole list.

        Same rules as _accept (no fragment, is_safe_url, Seen, a barrel's Known), for the many links of a page.

        Args:
            urls (Iterable[str]): The URLs, found in a page.

        Returns:
            int: How many were queued.

        Raises:
            queue.Full: If max_queue URLs are already waiting. The URLs that did not fit are not kept in Seen, so they
                can come again; the ones queued before stay queued.
        """
        candidates = []
        for url in urls:
            url = urldefrag(url)[0]
            if is_safe_url(url, self.max_url_length):
                candidates.append(url)
        fresh = self._without_indexed(self.seen.add_many(candidates))
        queued = 0
        for url in fresh:
            try:
                self.urls.put_nowait(url)
            except queue.Full:
                for left_over in fresh[queued:]:
                    self._forget(left_over)
                raise
            queued += 1
        return queued

    def _by_load(self, addresses):
        """Order barrels for the balancing: fewest calls in progress first, ties by the lowest average search time.

        The time is the one each barrel measured while processing its searches (it comes in the answer), not the
        round trip, so a barrel is not favoured for being near the Gateway. A barrel that never answered has an
        average of 0, so it goes before the others until it has answered once.

        Args:
            addresses (list[str]): The usable barrels.

        Returns:
            list[str]: The same barrels, the one to try first at the front.
        """
        with self.lock:
            ranked = []
            for position, address in enumerate(addresses):
                info = self.barrels[address]
                ranked.append((info.in_flight, info.average_ds(), position, address))
        ranked.sort()  # position is unique, so addresses are never compared
        ordered = []
        for _, _, _, address in ranked:
            ordered.append(address)
        return ordered

    def _without_indexed(self, urls):
        """Drop the URLs that a barrel already has committed: they are already indexed, so they are not crawled again.

        Best effort. With no usable barrel (or none answering) nothing is dropped: a page crawled twice is harmless,
        the barrels ignore the repeat. The barrel is asked in batches of ``known_batch`` URLs.

        Args:
            urls (list[str]): URLs that Seen did not know.

        Returns:
            list[str]: The same URLs, in order, without the ones a barrel knows.
        """
        known = set()
        start = 0
        while start < len(urls):
            asked = googol_pb2.UrlList(urls=urls[start : start + self.known_batch])
            start += self.known_batch
            answer = self._ask_a_barrel("Known", asked)
            if answer is None:
                break  # nobody answered: the rest are taken as new
            known.update(answer.urls)
        fresh = []
        for url in urls:
            if url not in known:
                fresh.append(url)
        return fresh

    def _ask_a_barrel(self, method, request):
        """Call a method on one usable barrel, the least busy first, for the Gateway's own use (no client to answer).

        Unlike _call it never aborts, and its answer time is not counted in the search stats. A barrel that does not
        answer is stopped in barrel_beats until its next heartbeat; one that answers with an error is logged and
        skipped.

        Args:
            method (str): Barrel RPC name, e.g. "Known".
            request (google.protobuf.message.Message): Its request.

        Returns:
            google.protobuf.message.Message | None: The barrel's answer, or None if no barrel could answer.
        """
        for address in self._by_load(self._usable()):
            info = self.barrels[address]
            with self.lock:
                info.in_flight += 1
            try:
                return getattr(info.stub, method)(request, timeout=self.barrel_timeout)
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self.barrel_beats.stop(address)
                else:
                    log.warning("barrel refused a call", extra={"barrel": address, "method": method, "error": repr(e)})
            finally:
                with self.lock:
                    info.in_flight -= 1
        return None

    def _fingerprints(self):
        """Ask every usable barrel for its fingerprints, to see whether they hold the same pages.

        A barrel that does not answer is left out (and stopped until its next heartbeat if it is unreachable): a
        barrel that is down is not a barrel that lags, searches go on without it.

        Returns:
            list[list[int]]: The fingerprints (one number per group of pages) of each barrel that answered.
        """
        with self.lock:
            alive = [(a, self.barrels[a]) for a in self._usable()]
        found = {}
        for address, info in alive:
            try:
                found[address] = list(info.stub.Fingerprints(empty_pb2.Empty(), timeout=self.barrel_timeout).groups)
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self.barrel_beats.stop(address)
        with self.lock:
            self.prints = found
        return list(found.values())

    def _synced(self, addresses):
        """Keep only the barrels that are in sync, for a search made while the system is recovering.

        A barrel that lags is left out (its answer would be incomplete) but the others go on answering; a barrel that
        is down is not in the comparison at all.

        Args:
            addresses (list[str]): The usable barrels.

        Returns:
            list[str]: Those of them that hold the same pages as the largest barrel (see Consistency.in_sync).
        """
        sizes = {}
        for address in addresses:
            try:
                sizes[address] = self._report_of(address, self.barrels[address])[0]
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self.barrel_beats.stop(address)
        with self.lock:
            prints = self.prints
        synced = self.consistency.in_sync(prints, sizes)
        kept = []
        for address in addresses:
            if address in synced:
                kept.append(address)
        return kept

    def _call(self, context, method, request):
        """Call a method on one usable barrel, the least busy first, skipping those that do not answer.

        The balancing is by load: the barrel with the fewest calls in progress goes first, ties by the lowest average
        search processing time (the time the barrel itself reports in its answer, not the round trip; a slow barrel
        keeps calls in progress longer, so it gets fewer). A barrel that does not answer is stopped in barrel_beats
        until its next heartbeat; the processing time of a search is recorded otherwise.

        Args:
            context (grpc.ServicerContext): The client's call, aborted if no barrel answers.
            method (str): Barrel RPC name, e.g. "Search".
            request (google.protobuf.message.Message): Its request.

        Returns:
            google.protobuf.message.Message: The barrel's answer.

        Raises:
            grpc.RpcError: Through context.abort: UNAVAILABLE RECOVERING while no barrel is in sync
                (see Consistency), UNAVAILABLE "no active barrels", or the error a barrel answered.
        """
        recovering = self.consistency.recovering(self._fingerprints)
        addresses = self._usable()
        if recovering:
            addresses = self._synced(addresses)
            if not addresses:
                context.abort(grpc.StatusCode.UNAVAILABLE, RECOVERING)
        for address in self._by_load(addresses):
            info = self.barrels[address]
            with self.lock:
                info.in_flight += 1
            try:
                result = getattr(info.stub, method)(request, timeout=self.barrel_timeout)
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self.barrel_beats.stop(address)  # out until its next heartbeat (its stats are kept)
                    continue
                context.abort(e.code(), e.details())  # the barrel answered with an error: pass it on
            finally:
                with self.lock:
                    info.in_flight -= 1
            with self.lock:
                if method == "Search":
                    info.record(result.seconds)  # the barrel's own processing time, not the round trip
            return result
        context.abort(grpc.StatusCode.UNAVAILABLE, "no active barrels")

    # --- clients ---

    def IndexUrl(self, request, context):
        """Queue a URL a client asked for.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.IndexUrlResponse: is_new, always True: a URL that is not new is an error.

        Raises:
            grpc.RpcError: Through context.abort: INVALID_ARGUMENT if the URL is not safe http(s), ALREADY_EXISTS if
                this Gateway already accepted it (queued, being indexed or indexed), RESOURCE_EXHAUSTED if the queue
                is full.
        """
        url = urldefrag(request.url)[0]
        if not is_safe_url(url, self.max_url_length):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid URL (only http and https)")
        try:
            accepted = self._accept(url)
        except queue.Full:
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "URL queue full")
        if not accepted:
            context.abort(grpc.StatusCode.ALREADY_EXISTS, "URL already known")
        return googol_pb2.IndexUrlResponse(is_new=True)

    def Search(self, request, context):
        """Return one or more pages of results: the pages with every word of the query; most inbound links first.

        The query is split with words(), exactly like the pages were. The barrel that answers counts it (and its time)
        for the statistics; the Gateway keeps no count of searches. The pages
        asked for (``page_count`` from ``page``, or all of them from ``page`` on) come in one flat list, taken from a
        single call to the barrel. A request for more than ``max_search_pages`` pages is cut to that many.

        Args:
            request (googol_pb2.SearchRequest): The query, the first page (from 0) and how many pages, or all.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.SearchResponse: Up to ``pages × page_size`` results; none for an empty query or a negative
            page. Fewer than asked for means the results ended, unless the request was cut.

        Raises:
            grpc.RpcError: INVALID_ARGUMENT "query too long" (over ``max_query_length``); UNAVAILABLE "no active barrels"
                (see _call).
        """
        if len(request.query) > self.max_query_length:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "query too long")
        terms = words(request.query)
        if not terms or request.page < 0:
            return googol_pb2.SearchResponse()
        if request.all:
            pages = self.max_search_pages
        elif request.page_count < 1:
            pages = 1
        else:
            pages = min(request.page_count, self.max_search_pages)
        limit = pages * self.page_size
        asked = googol_pb2.BarrelSearchRequest(terms=terms, offset=request.page * self.page_size, limit=limit)
        found = self._call(context, "Search", asked)
        return googol_pb2.SearchResponse(results=found.results[:limit])

    def Inlinks(self, request, context):
        """Return the indexed pages that link to a URL.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.InlinksResponse: Their URLs; none if the URL fails is_safe_url.

        Raises:
            grpc.RpcError: UNAVAILABLE "no active barrels" (see _call).
        """
        if not is_safe_url(request.url, self.max_url_length):
            return googol_pb2.InlinksResponse()
        return self._call(context, "Inlinks", request)

    def _stats(self):
        """Build the statistics now (asks each usable barrel its size and its search statistics).

        The searches are counted and timed by the barrels, so this is the sum over every barrel that answers: the
        same numbers on every Gateway.

        Returns:
            googol_pb2.StatsResponse: The 10 most common searches (the counts of all barrels added up); per usable
            barrel its size, the average time it took to answer a search (deciseconds, the processing time, as the
            barrel measured it) and its state (synced, syncing or down; see Consistency.in_sync); and the searchable pages
            (largest barrel).
        """
        addresses = self._usable()
        with self.lock:
            alive = [(a, self.barrels[a]) for a in addresses]
        self.consistency.recovering(self._fingerprints)
        averages = {}
        sizes = {}
        pages = 0
        counts = Counter()
        for address, info in alive:
            try:
                size, searched = self._report_of(address, info)
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self.barrel_beats.stop(address)
                continue
            for counted in searched.top_queries:
                counts[counted.query] += counted.count
            avg_ds = 0.0
            if searched.searches > 0:
                avg_ds = searched.search_seconds / searched.searches * 10
            averages[address] = round(avg_ds, 1)
            sizes[address] = size
            pages = max(pages, size)
        with self.lock:
            prints = self.prints
        synced = self.consistency.in_sync(prints, sizes)
        barrels = []
        for address, size in sizes.items():
            state = SYNCING
            if address in synced:
                state = SYNCED
            barrels.append(googol_pb2.BarrelStats(address=address, size=size, avg_ds=averages[address], state=state))
        for address in self.assigned():
            if address not in sizes:
                barrels.append(googol_pb2.BarrelStats(address=address, size=0, avg_ds=0.0, state=DOWN_STATE))
        # shortcut: each barrel reports only its SEARCH_STATS_TOP most common queries, so a query that is never in
        # the top of any one barrel but is common over all of them can be missed; raise SEARCH_STATS_TOP if it matters
        ranked = []
        for query, count in counts.items():
            ranked.append((-count, query))
        ranked.sort()
        top = []
        for _, query in ranked[:10]:
            top.append(query)
        return googol_pb2.StatsResponse(top_searches=top, barrels=barrels, indexed_pages=pages)

    def _report_of(self, address, info):
        """Return a barrel's size and search statistics: the last it pushed, or else ask it now.

        Args:
            address (str): The barrel's host:port.
            info (BarrelInfo): Its stub and times.

        Returns:
            tuple[int, googol_pb2.SearchStatsResponse]: Its number of searchable pages and its search statistics.

        Raises:
            grpc.RpcError: It has not pushed anything (no stream yet) and did not answer.
        """
        with self.lock:
            pushed = self.reports.get(address)
        if pushed is not None:
            return pushed
        size = info.stub.Size(empty_pb2.Empty(), timeout=self.barrel_timeout).size
        searched = info.stub.SearchStats(empty_pb2.Empty(), timeout=self.barrel_timeout)
        return size, searched

    def Stats(self, request, context):
        """Return the statistics once.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.StatsResponse: See _stats.
        """
        return self._stats()

    def WatchStats(self, request, context):
        """Stream the statistics: the current ones at once, then one message each time they change.

        The barrels push their changes (WatchReport) and this Gateway's own searches and pages wake the ``changed``
        condition, so a change reaches the client as soon as it happens: no polling. A message identical to the last
        one is not sent. Every ``disconnect_check`` seconds the wait ends only to check that the client is still there
        and whether a barrel stopped being usable (silent for 3 heartbeats: nothing pushes that). The call holds one
        Gateway thread for as long as the client watches.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The client's call.

        Yields:
            googol_pb2.StatsResponse: The statistics, each time they differ from the last message.
        """
        version = -1
        usable = None
        last = None
        while context.is_active():
            with self.changed:
                if self.version == version:
                    self.changed.wait(self.disconnect_check)
                moved = self.version != version
                version = self.version
            now_usable = self._usable()
            if not moved and now_usable == usable:
                continue
            usable = now_usable
            stats = self._stats()
            if stats != last:
                last = stats
                yield stats

    def Health(self, request, context):
        """Return the Gateway's state.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The call.

        Returns:
            google.protobuf.struct_pb2.Struct: {healthy: a usable barrel exists, barrels: how many, queued: URLs
            waiting}.
        """
        barrels = len(self._usable())
        report = {"healthy": barrels > 0, "barrels": barrels, "queued": self.urls.qsize()}
        return json_format.ParseDict(report, struct_pb2.Struct())

    # --- barrels ---

    def RegisterBarrel(self, request, context):
        """Receive a barrel's heartbeat: the first one registers it, the next ones keep it alive (or bring it back).

        Args:
            request (googol_pb2.RegisterBarrelRequest): The barrel's host:port.
            context (grpc.ServicerContext): The call.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.
        """
        self._register(request.address)
        return empty_pb2.Empty()

    # --- downloader workers ---

    def NextUrl(self, request, context):
        """Hand the next URL to a worker, waiting up to next_url_wait seconds for one.

        Waits in slices of ``disconnect_check`` seconds and stops as soon as the worker disconnects, so the call's
        thread ends with it. A URL taken just as the worker disconnected goes back to the queue.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The worker's call.

        Returns:
            googol_pb2.UrlRequest: The URL, or url "" if none came (or the worker is gone).
        """
        deadline = time.monotonic() + self.next_url_wait
        while context.is_active():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                url = self.urls.get(timeout=min(remaining, self.disconnect_check))
            except queue.Empty:
                continue
            if not context.is_active():
                # shortcut: it goes to the back of the queue, not to where it was; a deque with put-front if order matters
                try:
                    self.urls.put_nowait(url)
                except queue.Full:
                    # shortcut: the queue refilled in this instant; the URL is dropped (and forgotten, so a link to it can come again)
                    self._forget(url)
                break
            return googol_pb2.UrlRequest(url=url)
        return googol_pb2.UrlRequest(url="")

    def GetRobots(self, request, context):
        """Give a worker the robots.txt that was published for the URL's site.

        The Gateway downloads nothing and reads none of the rules: when it has nothing for the site (never published,
        or expired) it says so and the worker downloads the robots.txt and sends it with PublishRobots.

        Args:
            request (googol_pb2.UrlRequest): A URL of the site.
            context (grpc.ServicerContext): The worker's call.

        Returns:
            googol_pb2.RobotsResponse: known False if nothing is published for the site, otherwise the HTTP status of
            its /robots.txt and its body.

        Raises:
            grpc.RpcError: Through context.abort: INVALID_ARGUMENT if the URL is not safe http(s).
        """
        if not is_safe_url(request.url, self.max_url_length):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid URL (only http and https)")
        published = self.robots.get(request.url)
        if published is None:
            return googol_pb2.RobotsResponse(known=False)
        status, text = published
        return googol_pb2.RobotsResponse(known=True, status=status, text=text)

    def PublishRobots(self, request, context):
        """Keep the robots.txt a worker downloaded, for every Downloader.

        Any caller can publish, so the input is checked: a site that is not a plain http(s) origin, a status outside
        100..599 and a body over the limit are refused. Only a 2xx or a 4xx answer is kept.

        Args:
            request (googol_pb2.RobotsRequest): The site, the status of its /robots.txt and its body.
            context (grpc.ServicerContext): The worker's call.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.

        Raises:
            grpc.RpcError: Through context.abort: INVALID_ARGUMENT for a bad site, status or body size.
        """
        if not is_safe_url(request.site, self.max_url_length) or site_of(request.site) != request.site:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "site must be scheme://host[:port]")
        if request.status < 100 or request.status > 599:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid HTTP status")
        if len(request.text) > MAX_ROBOTS_BYTES:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "robots.txt too long")
        # shortcut: whoever can call the Gateway can publish rules that close a site; the effect is a smaller crawl
        self.robots.store(request.site, request.status, request.text)
        return empty_pb2.Empty()

    def AddUrls(self, request, context):
        """Queue the links a worker found in a page (invalid or already accepted ones are dropped).

        Once the queue is full the rest of the links are dropped: finding links is best effort.

        Args:
            request (googol_pb2.UrlList): The links.
            context (grpc.ServicerContext): The call.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.
        """
        try:
            self._accept_many(request.urls)
        except queue.Full:
            log.warning("queue full, links dropped", extra={"max_queue": self.max_queue})
        return empty_pb2.Empty()

    def Indexed(self, request, context):
        """Wake the WatchStats calls: a worker just made a page searchable on every barrel of its pool.

        Args:
            request (googol_pb2.UrlRequest): The page's URL (taken from this Gateway's queue).
            context (grpc.ServicerContext): The call.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.
        """
        with self.lock:
            self._bump()
        return empty_pb2.Empty()
