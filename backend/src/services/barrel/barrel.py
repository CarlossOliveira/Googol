"""Barrel: one Index Storage Barrel, a replica of the index (the Barrel service in proto/googol.proto).

Layer 3 (wiring): connects the Index to gRPC and sends the heartbeats. Built and served by src/barrel.py, one process
per barrel.

Replication (reliable multicast): a Downloader worker sends each page to every barrel of its pool (IndexPage: stored
as pending, the answer is the ACK) and only when ALL of them acked sends Commit, which makes it searchable there.
A barrel outside that pool, or added later, does not get the page (a self-healing sync between barrels is a future
option, see CLAUDE.md).

Heartbeat: right away and every HEARTBEAT_INTERVAL seconds, RegisterBarrel goes to this barrel's Gateways
(``<host:port>.gateways`` in the config, or every one), re-read at each round.
"""

import logging

import grpc
from google.protobuf import empty_pb2

from services.barrel.components.index import Index
from services.common.config.resources import Resources
from services.common.rpc.stubs import Stubs
from services.common.text.clean_text import clean_text
from services.common.threads.periodic import Periodic
from services.common.url.is_safe_url import is_safe_url
from stubs.proto import googol_pb2, googol_pb2_grpc

#: Most characters stored of a page's title and of its snippet.
MAX_TEXT = 300
#: This module's logger (the entry point decides where the logs go).
log = logging.getLogger(__name__)


class Barrel(googol_pb2_grpc.BarrelServicer):
    """The Barrel service over one Index.

    Attributes:
        address (str): host:port the others reach this barrel at (its identity in the config).
        resources (Resources): Its Gateways, from the config.
        timeout (float): Seconds a Gateway may take to answer a heartbeat.
        index (Index): The index.
        gateways (Stubs): One GatewayStub per Gateway.
    """

    def __init__(self, address, path, config):
        """Open the index, send the first heartbeat and start the periodic ones.

        Args:
            address (str): This barrel's host:port.
            path (str): Its ZODB file.
            config (Config): The configuration (BARREL_TIMEOUT, HEARTBEAT_INTERVAL, its Gateways).
        """
        self.address = address
        self.resources = Resources(config)
        self.timeout = float(config.get("BARREL_TIMEOUT"))
        self.index = Index(path)
        self.gateways = Stubs(googol_pb2_grpc.GatewayStub)
        self._heartbeat()  # right away: no need to wait an interval before the Gateways use it
        Periodic("heartbeat", float(config.get("HEARTBEAT_INTERVAL")), self._heartbeat).start()

    def _heartbeat(self):
        """Send RegisterBarrel to each of this barrel's Gateways.

        Never raises: a Gateway that does not answer gets the next heartbeat, a broken config is reported and
        tried again next round.
        """
        try:
            addresses = self.resources.of(self.address, "gateways")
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
            request (googol_pb2.BarrelSearchRequest): Lower-case terms in query order (several = exact phrase).
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.SearchResponse: Every page found, most inbound links first.
        """
        results = []
        for r in self.index.search(list(request.terms)):
            results.append(googol_pb2.Result(**r))
        return googol_pb2.SearchResponse(results=results)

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
        if is_safe_url(request.url):
            # a barrel is reachable by anyone on the network: it cleans what it stores, whoever sent it
            links = []
            for link in request.links:
                if is_safe_url(link):
                    links.append(link)
            self.index.add_pending(
                request.url,
                clean_text(request.title, MAX_TEXT),
                clean_text(request.snippet, MAX_TEXT),
                list(request.words),
                links,
            )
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
        if not is_safe_url(request.url):
            return empty_pb2.Empty()  # its IndexPage was dropped too
        if not self.index.commit(request.url):
            context.abort(grpc.StatusCode.NOT_FOUND, "page not received: send IndexPage again")
        return empty_pb2.Empty()
