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

from services.common.structures.pulse import Pulse
from services.gateway.structures.barrel_info import BarrelInfo
from services.gateway.structures.timing import Timing
from stubs.proto import googol_pb2, googol_pb2_grpc

PAGE_SIZE = 10
DOWN = (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED)  # barrel unreachable, as opposed to erroring


class Gateway(googol_pb2_grpc.GatewayServicer):
    def __init__(self, barrels=(), heartbeat_interval=5, barrel_timeout=5):
        self.timing = Timing(barrel_timeout, 3 * heartbeat_interval)
        # never held while calling a Downloader (they call heartbeat() with their own lock held)
        self.lock = threading.Lock()
        # barrel address -> BarrelInfo; the configured ones get one grace period to send their first heartbeat
        self.barrels = {}
        for address in barrels:
            self._register(address)
        self.downloaders = {}  # in-process Downloader -> Pulse (its last heartbeat and report)
        self.searches = Counter()
        threading.Thread(target=self._watch, args=(heartbeat_interval,), name="failover", daemon=True).start()

    def heartbeat(self, downloader, report):
        """Called by every Downloader every few seconds, with its report (see Downloader.health)."""
        with self.lock:
            if downloader not in self.downloaders:
                self.downloaders[downloader] = Pulse()
            self.downloaders[downloader].beat(report)

    def _register(self, address):  # call with self.lock held (or before the Gateway is shared)
        if address not in self.barrels:
            stub = googol_pb2_grpc.BarrelStub(grpc.insecure_channel(address))
            self.barrels[address] = BarrelInfo(stub, Pulse())
        self.barrels[address].pulse.beat()

    def _live_barrels(self):  # call with self.lock held
        return [a for a, info in self.barrels.items() if info.pulse.alive(self.timing.silence_limit)]

    def _healthy(self):
        """Downloaders with a recent heartbeat that reports healthy: the only ones index_url routes to."""
        with self.lock:
            return [
                d
                for d, pulse in self.downloaders.items()
                if pulse.alive(self.timing.silence_limit) and pulse.report["healthy"]
            ]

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
            broken = [d for d in self.downloaders if d not in healthy]
        for d in broken:
            try:
                for item in d.drain():  # its queue would otherwise sit there unprocessed
                    random.choice(healthy).requeue([item])  # already "seen": skips the dedupe, keeps the level
            except Exception:
                pass  # ponytail: URLs still queued in a broken orchestrator are lost if drain itself fails

    def Health(self, request, context):
        """Wellness of the whole backend, from the last heartbeats."""
        now = time.monotonic()
        reports = []
        with self.lock:
            barrels = len(self._live_barrels())
            for pulse in self.downloaders.values():
                if pulse.alive(self.timing.silence_limit):
                    reports.append(pulse.report)
                else:
                    reports.append({"healthy": False, "error": "no heartbeat for %.0f s" % (now - pulse.last)})
        healthy = any(r["healthy"] for r in reports)
        return json_format.ParseDict(
            {"healthy": barrels > 0 and healthy, "barrels": barrels, "downloaders": reports}, struct_pb2.Struct()
        )

    def RegisterBarrel(self, request, context):
        """The barrel's heartbeat: the first call registers it, the next ones keep it alive (or bring it back)."""
        with self.lock:
            self._register(request.address)
        return empty_pb2.Empty()

    def _drop(self, address):
        # a barrel that failed a call is out until its next heartbeat (its stats are kept)
        with self.lock:
            self.barrels[address].pulse.stop()

    def _call(self, context, method, request):
        """Try the barrels starting at a random one; if one is unreachable drop it and go on to the next."""
        with self.lock:
            addresses = self._live_barrels()
        start = random.randrange(len(addresses)) if addresses else 0
        for i in range(len(addresses)):
            address = addresses[(start + i) % len(addresses)]
            info = self.barrels[address]
            t = time.perf_counter()
            try:
                result = getattr(info.stub, method)(request, timeout=self.timing.barrel_timeout)
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self._drop(address)
                    continue
                context.abort(e.code(), e.details())  # the barrel answered with an error: pass it on
            with self.lock:
                info.seconds += time.perf_counter() - t
                info.calls += 1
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
            alive = [(a, self.barrels[a]) for a in self._live_barrels()]
            avg = {a: info.average_ds() for a, info in alive}
        barrels = []
        for address, info in alive:
            try:
                size = info.stub.Size(empty_pb2.Empty(), timeout=self.timing.barrel_timeout).size
            except grpc.RpcError as e:
                if e.code() in DOWN:
                    self._drop(address)
                continue
            barrels.append(googol_pb2.BarrelStats(address=address, size=size, avg_ds=round(avg[address], 1)))
        return googol_pb2.StatsResponse(top_searches=top, barrels=barrels)
        # ponytail: pull-based; push on change needs client streaming, add if the UI must update live
