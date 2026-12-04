"""Stack: a small real Googol system for the integration tests, all in this process on ephemeral ports.

Real pieces: Barrels, a Gateway behind a gRPC server, a Downloader worker with its Outbox, and a local Web server with
the pages to crawl. Nothing is faked, so what the frontend sends goes through the same code as in production.
"""

import tempfile
import time
from concurrent import futures

import grpc
import helpers

from services.barrel.barrel import Barrel
from services.client.components.gateway_client import GatewayClient
from services.downloader.components.outbox import Outbox
from services.downloader.worker import Worker
from services.gateway.gateway import Gateway
from stubs.proto import googol_pb2, googol_pb2_grpc

#: A page to crawl: its text and the paths of the pages it links to.
Page = tuple[str, list[str]]


class Stack:
    """Barrels, a Gateway, workers and a Web server with test pages."""

    def __init__(self, barrels: int = 2, workers: int = 1) -> None:
        """Start everything; call stop() at the end.

        Args:
            barrels (int): How many Barrels.
            workers (int): How many Downloader workers.
        """
        self.directory = tempfile.TemporaryDirectory()
        self.started: list[tuple[Barrel, grpc.Server, str]] = []
        for number in range(barrels):
            self.started.append(helpers.start_barrel(self.directory.name, "barrel%d" % number))
        self.gateway = Gateway(self.barrels, 60, 3, 1.0)
        self.gateway_server = grpc.server(futures.ThreadPoolExecutor(max_workers=32))
        googol_pb2_grpc.add_GatewayServicer_to_server(self.gateway, self.gateway_server)
        self.gateway_address = "localhost:%d" % self.gateway_server.add_insecure_port("localhost:0")
        self.gateway_server.start()
        self.outbox = Outbox(self.barrels, 3, 1000, 30, min_barrels=helpers.one)
        self.outbox.start()
        self.workers: list[Worker] = []
        for number in range(workers):
            worker = Worker("worker-%d" % number, self.gateways, self.outbox, 3, 3, 1.0, 0.2)
            worker.start()
            self.workers.append(worker)
        self.routes: dict[str, helpers.Route] = {}
        self.web, self.base, self.hits = helpers.start_web_server(self.routes)
        self.client = GatewayClient(self.gateways, 5, 1, 1)

    def barrels(self) -> list[str]:
        """Return the Barrels' host:port."""
        return [address for _, _, address in self.started]

    def gateways(self) -> list[str]:
        """Return the Gateway's host:port (a list, as the pieces that call it want)."""
        return [self.gateway_address]

    def serve(self, pages: dict[str, Page]) -> None:
        """Make the Web server serve pages.

        Args:
            pages (dict[str, Page]): For each path, the text of the page and the paths it links to.
        """
        for path, (text, links) in pages.items():
            anchors = ""
            for link in links:
                anchors += '<a href="%s%s">link</a>' % (self.base, link)
            body = "<html><head><title>Page %s</title></head><body><p>%s</p>%s</body></html>" % (path, text, anchors)
            self.routes[path] = (200, "text/html; charset=utf-8", body.encode())

    def search(self, query: str) -> list[str]:
        """Search through the Gateway (every page of results) and return the URLs found, best first."""
        reply = self.client.call("Search", googol_pb2.SearchRequest(query=query, all=True))
        return [result.url for result in reply.results]

    def wait_for(self, query: str, count: int, seconds: float = 25) -> bool:
        """Wait until a search finds at least ``count`` pages.

        Returns:
            bool: True if it did within ``seconds``.
        """
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if len(self.search(query)) >= count:
                return True
            time.sleep(0.2)
        return False

    def stop(self) -> None:
        """Stop the workers, the servers and the indexes, and remove the folder."""
        for worker in self.workers:
            worker.stop()
        for worker in self.workers:
            worker.join(timeout=10)
        self.outbox.stop()
        self.outbox.join(timeout=5)
        self.gateway_server.stop(0).wait()
        for barrel, server, _ in self.started:
            server.stop(0).wait()
            barrel.index.close()
        self.web.shutdown()
        self.web.server_close()
        self.directory.cleanup()
