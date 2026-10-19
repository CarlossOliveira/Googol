"""Googol RPC Gateway (gRPC, proto/googol.proto): the only entry point for clients; stores no index data.

Built and served by crawler.py, which passes the barrel addresses (host:port); the in-process Downloaders
are given the Gateway's heartbeat method and announce themselves with it.

Barrel contract (the Barrel service in proto/googol.proto, what the Gateway calls on each Index Storage Barrel):
    Search(terms) -> results {url, title, snippet}, already sorted by inbound links desc
    Inlinks(url)  -> urls
    Size()        -> index size, for the stats page
Heartbeats: nobody is polled. Each barrel calls the RegisterBarrel RPC every few seconds and each Downloader
(orchestrator + its workers) calls heartbeat() with its report. Silent for 3 intervals = dead: a barrel is not
used any more, a Downloader gets no new URLs. A dropped or restarted barrel is back with its next heartbeat.
Client-suggested URLs are handed to a Downloader (add_urls); the URL queues live in the Downloaders.
A background thread moves the queue of an unhealthy/silent Downloader to the healthy ones (automatic failover).
"""

import random
import threading
import time
from collections import Counter
from urllib.parse import urlparse

import grpc
from google.protobuf import empty_pb2, json_format, struct_pb2

from stubs.proto import googol_pb2, googol_pb2_grpc

PAGE_SIZE = 10
DOWN = (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED)  # barrel unreachable, as opposed to erroring


class Gateway(googol_pb2_grpc.GatewayServicer):
    def __init__(self, barrels=(), heartbeat_interval=5, barrel_timeout=5):
        self.barrel_timeout = barrel_timeout  # seconds: a hung barrel counts as failed -> failover
        self.silence_limit = 3 * heartbeat_interval  # seconds without a heartbeat before something counts as dead
        self.lock = threading.Lock()  # never held while calling a Downloader (they call heartbeat() with their own lock held)
        now = time.monotonic()
        # barrel address -> time of its last heartbeat; the configured ones get one grace period to send their first
        self.barrels = {address: now for address in barrels}
        self.stubs = {}  # address -> BarrelStub; channels are thread-safe, so one per barrel is shared by all calls
        self.beats = {}  # in-process Downloader -> (time of its last heartbeat, its report)
        self.searches = Counter()
        self.resp = {}  # barrel address -> [total seconds, calls]
        threading.Thread(target=self._watch, args=(heartbeat_interval,), name="failover", daemon=True).start()

    def heartbeat(self, downloader, report):
        """Called by every Downloader every few seconds, with its report (see Downloader.health)."""
        with self.lock:
            self.beats[downloader] = (time.monotonic(), report)

    def _live_barrels(self):  # call with self.lock held
        limit = time.monotonic() - self.silence_limit
        return [address for address, seen in self.barrels.items() if seen >= limit]

    def _healthy(self):
        """Downloaders with a recent heartbeat that reports healthy: the only ones index_url routes to."""
        limit = time.monotonic() - self.silence_limit
        with self.lock:
            return [d for d, (seen, report) in self.beats.items() if seen >= limit and report["healthy"]]

    def _watch(self, interval):
        while True:
            time.sleep(interval)
            self._failover()

    def _failover(self):
        """Move the queued URLs of every unhealthy or silent orchestrator to the healthy ones."""
        healthy = self._healthy()
        if not healthy:
            return
        with self.lock:
            broken = [d for d in self.beats if d not in healthy]
        for d in broken:
            try:
                for item in d.drain():  # its queue would otherwise sit there unprocessed
                    random.choice(healthy).requeue([item])  # already "seen": skips the dedupe, keeps the level
            except Exception:
                pass  # ponytail: URLs still queued in a broken orchestrator are lost if drain itself fails

    def Health(self, request, context):
        """Wellness of the whole backend, from the last heartbeats."""
        now = time.monotonic()
        with self.lock:
            barrels = len(self._live_barrels())
            beats = list(self.beats.values())
        reports = []
        for seen, report in beats:
            if now - seen > self.silence_limit:
                reports.append({"healthy": False, "error": "no heartbeat for %.0f s" % (now - seen)})
            else:
                reports.append(report)
        healthy = any(r["healthy"] for r in reports)
        return json_format.ParseDict(
            {"healthy": barrels > 0 and healthy, "barrels": barrels, "downloaders": reports}, struct_pb2.Struct()
        )

    def RegisterBarrel(self, request, context):
        """The barrel's heartbeat: the first call registers it, the next ones keep it alive (or bring it back)."""
        with self.lock:
            self.barrels[request.address] = time.monotonic()
        return empty_pb2.Empty()

    def _drop(self, address):
        # a barrel that failed a call is out until its next heartbeat
        with self.lock:
            self.barrels.pop(address, None)

    def _stub(self, address):
        with self.lock:
            if address not in self.stubs:
                self.stubs[address] = googol_pb2_grpc.BarrelStub(grpc.insecure_channel(address))
            return self.stubs[address]

    def _call(self, context, method, request):
        """Try the barrels starting at a random one; if one is unreachable drop it and go on to the next."""
        with self.lock:
            addresses = self._live_barrels()
        start = random.randrange(len(addresses)) if addresses else 0
        for i in range(len(addresses)):
            address = addresses[(start + i) % len(addresses)]
            t = time.perf_counter()
            try:
                result = getattr(self._stub(address), method)(request, timeout=self.barrel_timeout)
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self._drop(address)
                    continue
                context.abort(e.code(), e.details())  # the barrel answered with an error: pass it on
            with self.lock:
                tot = self.resp.setdefault(address, [0.0, 0])
                tot[0] += time.perf_counter() - t
                tot[1] += 1
            return result
        context.abort(grpc.StatusCode.UNAVAILABLE, "no active barrels")

    def Search(self, request, context):
        """Pages of 10 results containing all terms, most linked-to first."""
        terms = request.query.lower().split()
        if not terms or request.page < 0:
            return googol_pb2.SearchResponse()
        with self.lock:
            self.searches[" ".join(terms)] += 1
        found = self._call(context, "Search", googol_pb2.BarrelSearchRequest(terms=terms))
        page = found.results[request.page * PAGE_SIZE : (request.page + 1) * PAGE_SIZE]
        return googol_pb2.SearchResponse(results=page)

    def Inlinks(self, request, context):
        return self._call(context, "Inlinks", request)

    def IndexUrl(self, request, context):
        """Client suggestion, handed to a Downloader. is_new is False if it was invalid or already known."""
        if urlparse(request.url).scheme not in ("http", "https"):
            return googol_pb2.IndexUrlResponse(is_new=False)
        healthy = self._healthy()
        if not healthy:
            context.abort(grpc.StatusCode.UNAVAILABLE, "no healthy downloaders")
        added = random.choice(healthy).add_urls([request.url], user=True)  # user level: goes before crawled links
        return googol_pb2.IndexUrlResponse(is_new=added == 1)

    def Stats(self, request, context):
        with self.lock:
            top = [q for q, _ in self.searches.most_common(10)]
            addresses = self._live_barrels()
            avg = {a: t / n * 10 for a, (t, n) in self.resp.items()}  # deciseconds
        barrels = []
        for address in addresses:
            try:
                size = self._stub(address).Size(empty_pb2.Empty(), timeout=self.barrel_timeout).size
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self._drop(address)
                continue
            barrels.append(googol_pb2.BarrelStats(address=address, size=size, avg_ds=round(avg.get(address, 0), 1)))
        return googol_pb2.StatsResponse(top_searches=top, barrels=barrels)
        # ponytail: pull-based; push on change needs client streaming, add if the UI must update live
