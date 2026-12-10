"""Fakes and helpers shared by the tests (not a test itself).

Tests (``tests/<name>.test.py``) run as scripts with ``PYTHONPATH=src:../../shared/src`` (see run_all.sh), so ``src/`` is the import
root and this folder is on ``sys.path``: they ``import helpers``.
Nothing here is part of the system: it replaces the network (fake stubs, a local Web server) or starts real
Barrels on ephemeral ports.
"""

import os
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent import futures
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Never

import grpc
from google.protobuf import empty_pb2

from services.barrel.barrel import Barrel
from services.common.config.config import Config
from services.common.rpc.stubs import Stubs
from services.downloader.types.parsed_page import ParsedPage
from services.gateway.components.barrel_info import BarrelInfo
from stubs.proto import googol_pb2, googol_pb2_grpc

#: A page as web.parse returns it, for the tests that deliver pages.
PAGE: ParsedPage = {
    "url": "http://site.test/a",
    "title": "A page",
    "snippet": "about coimbra",
    "words": ["about", "coimbra"],
    "links": ["http://site.test/b"],
}


class Aborted(Exception):
    """What FakeContext.abort raises (the real one raises too, ending the call).

    Attributes:
        code (grpc.StatusCode): The status the servicer aborted with.
        details (str): Its message.
    """

    def __init__(self, code: grpc.StatusCode, details: str) -> None:
        """Keep the status.

        Args:
            code (grpc.StatusCode): The status.
            details (str): The message.
        """
        super().__init__(details)
        self.code = code
        self.details = details


class FakeContext:
    """A grpc.ServicerContext for calling servicers directly: the call is always active."""

    def abort(self, code: grpc.StatusCode, details: str) -> Never:
        """End the call with a status.

        Args:
            code (grpc.StatusCode): The status.
            details (str): The message.

        Raises:
            Aborted: Always.
        """
        raise Aborted(code, details)

    def add_callback(self, callback: Callable[[], None]) -> bool:
        """Ignore the callback: the fake call never ends by itself.

        Args:
            callback (Callable[[], None]): Ignored.

        Returns:
            bool: Always True.
        """
        return True

    def is_active(self) -> bool:
        """Tell that the caller is still there.

        Returns:
            bool: Always True.
        """
        return True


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


def one() -> int:
    """Return 1, for an Outbox whose tests do not care about the minimum of barrels.

    Returns:
        int: 1.
    """
    return 1


class FakeBarrel(googol_pb2_grpc.BarrelStub):
    """A BarrelStub that answers from memory, or fails.

    Attributes:
        results (list[googol_pb2.Result]): What Search answers.
        error (grpc.RpcError | None): If set, every call raises it.
        searched (list[list[str]]): The terms of each Search received.
        requests (list[tuple[int, int]]): The (offset, limit) of each Search received.
        indexed (set[str]): The URLs Known says are committed.
        known_asked (list[list[str]]): The URLs of each Known received.
        counts (dict[str, int]): For each query, how many Searches it answered (what a real Barrel keeps itself).
        search_seconds (float): Total time of those Searches; each one counts ``seconds_per_search``.
        seconds_per_search (float): The time each answered Search is said to have taken.
        prints (list[int]): The fingerprints Fingerprints answers (equal lists on two fakes: the same pages).
    """

    def __init__(
        self,
        results: Iterable[googol_pb2.Result] = (),
        error: grpc.RpcError | None = None,
        indexed: Iterable[str] = (),
    ) -> None:
        """Answer with results, or fail with error.

        Args:
            results (Iterable[googol_pb2.Result]): What Search answers.
            error (grpc.RpcError | None): If set, every call raises it.
            indexed (Iterable[str]): The URLs Known says it has.
        """
        self.results = list(results)
        self.error = error
        self.searched: list[list[str]] = []
        self.requests: list[tuple[int, int]] = []
        self.indexed = set(indexed)
        self.known_asked: list[list[str]] = []
        self.counts: dict[str, int] = {}
        self.search_seconds = 0.0
        self.seconds_per_search = 0.002
        self.prints = [0, 0, 0]
        self.changed = threading.Condition()
        self.version = 0

    def bump(self) -> None:
        """Tell the WatchReport streams that the size or the statistics changed (a real Barrel does it itself)."""
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def WatchReport(self, request: empty_pb2.Empty, timeout: float | None = None) -> Iterator[googol_pb2.BarrelReport]:
        """Push the size and the statistics now and after each ``bump``, like a real Barrel.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Yields:
            googol_pb2.BarrelReport: The report, each time ``bump`` was called (never ends, unless ``error`` is set).

        Raises:
            grpc.RpcError: ``error``, if set.
        """
        version = -1
        while True:
            if self.error is not None:
                raise self.error
            with self.changed:
                if self.version == version:
                    self.changed.wait(0.05)
                moved = self.version != version
                version = self.version
            if moved:
                yield googol_pb2.BarrelReport(size=len(self.results), stats=self.SearchStats(request))

    def Known(self, request: googol_pb2.UrlList, timeout: float | None = None) -> googol_pb2.UrlList:
        """Answer which of some URLs are committed.

        Args:
            request (googol_pb2.UrlList): The URLs asked about.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.UrlList: The ones in ``indexed``, in the order asked.
        """
        self.known_asked.append(list(request.urls))
        if self.error is not None:
            raise self.error
        known = []
        for url in request.urls:
            if url in self.indexed:
                known.append(url)
        return googol_pb2.UrlList(urls=known)

    def Search(
        self, request: googol_pb2.BarrelSearchRequest, timeout: float | None = None
    ) -> googol_pb2.SearchResponse:
        """Answer a search.

        Args:
            request (googol_pb2.BarrelSearchRequest): The terms, offset and limit.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.SearchResponse: results from the offset, at most limit of them (all if the limit is 0).
        """
        self.searched.append(list(request.terms))
        self.requests.append((request.offset, request.limit))
        if self.error is not None:
            raise self.error
        query = " ".join(request.terms)
        self.counts[query] = self.counts.get(query, 0) + 1
        self.search_seconds += self.seconds_per_search
        self.bump()
        results = self.results[request.offset :]
        if request.limit > 0:
            results = results[: request.limit]
        return googol_pb2.SearchResponse(results=results, seconds=self.seconds_per_search)

    def Size(self, request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.SizeResponse:
        """Answer a size.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.SizeResponse: How many results it has.
        """
        if self.error is not None:
            raise self.error
        return googol_pb2.SizeResponse(size=len(self.results))

    def Fingerprints(self, request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.FingerprintsResponse:
        """Answer the fingerprints of the groups of pages.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.FingerprintsResponse: ``prints``.
        """
        if self.error is not None:
            raise self.error
        return googol_pb2.FingerprintsResponse(groups=self.prints)

    def SearchStats(self, request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.SearchStatsResponse:
        """Answer the statistics of the searches served.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.SearchStatsResponse: The queries and their counts, the total time and the number of searches.
        """
        if self.error is not None:
            raise self.error
        top = []
        for query, count in self.counts.items():
            top.append(googol_pb2.QueryCount(query=query, count=count))
        return googol_pb2.SearchStatsResponse(
            top_queries=top, search_seconds=self.search_seconds, searches=sum(self.counts.values())
        )

    def Inlinks(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> googol_pb2.InlinksResponse:
        """Answer the pages linking to a URL.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.InlinksResponse: One fixed URL.
        """
        if self.error is not None:
            raise self.error
        return googol_pb2.InlinksResponse(urls=["http://linker.test/"])


def fake_barrel(info: BarrelInfo) -> FakeBarrel:
    """Return the fake behind a Gateway's BarrelInfo.

    Args:
        info (BarrelInfo): The Gateway's entry for a Barrel made by ``make_gateway``.

    Returns:
        FakeBarrel: Its stub.
    """
    stub = info.stub
    assert isinstance(stub, FakeBarrel)
    return stub


def results(count: int) -> list[googol_pb2.Result]:
    """Build search results.

    Args:
        count (int): How many.

    Returns:
        list[googol_pb2.Result]: Results ``http://site.test/0`` ... in that order.
    """
    built = []
    for i in range(count):
        built.append(googol_pb2.Result(url="http://site.test/%d" % i, title="t%d" % i, snippet="s%d" % i))
    return built


#: What a Web route answers: ``(status, content_type, body)``.
Response = tuple[int, str, bytes]

#: A route: a fixed answer, or a function of how many times the path was requested (1 for the first).
Route = Response | Callable[[int], Response]

#: The settings every Barrel reads at start that no test changes, added to every config written by write_config.
BARREL_SETTINGS = (
    "SYNC_BATCH=10\nSYNC_PROBE_TIMEOUT=2\nRECONNECT_BACKOFF=1\nKNOWN_BATCH=500\nMAX_TEXT=300\nMAX_URL_LENGTH=2048\n"
    "SEARCH_STATS_TOP=100\nSEARCH_STATS_FLUSH=60\n"
)


def write_config(path: str | Path, text: str) -> None:
    """Write a .properties file so that Config sees it as changed, whatever the clock resolution.

    The Barrel settings no test varies (BARREL_SETTINGS) are added after ``text``.

    Args:
        path (str | pathlib.Path): The file.
        text (str): Its content.
    """
    before = 0
    if os.path.exists(path):
        before = os.stat(path).st_mtime_ns
    Path(path).write_text(text + BARREL_SETTINGS, encoding="utf-8")
    if before:
        os.utime(path, ns=(before + 10**9, before + 10**9))


def start_barrel(directory: str, name: str, config: str | None = None) -> tuple[Barrel, grpc.Server, str]:
    """Start a real Barrel on an ephemeral port, with its index in directory.

    Args:
        directory (str): A folder for the config and the index file.
        name (str): The index file name (without ``.fs``).
        config (str | None): The text of the folder's config, with ``{address}`` where the Barrel's own host:port
            goes (the port is only known once the server is bound): a Barrel only takes part in the system if its
            address is in BARRELS. If None, the folder's config is left as it is, or created with no Barrel listed
            (the Barrel then neither syncs nor sends heartbeats).

    Returns:
        tuple[Barrel, grpc.Server, str]: The Barrel, its server and its host:port.
    """
    config_path = Path(directory) / "googol.properties"
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    address = "localhost:%d" % server.add_insecure_port("localhost:0")
    if config is not None:
        write_config(config_path, config.format(address=address))
    elif not config_path.exists():
        write_config(config_path, "BARREL_TIMEOUT=2\nHEARTBEAT_INTERVAL=60\nSYNC_INTERVAL=60\nGATEWAYS=\nBARRELS=\n")
    barrel = Barrel(address, str(Path(directory) / (name + ".fs")), Config(config_path))
    googol_pb2_grpc.add_BarrelServicer_to_server(barrel, server)
    server.start()
    return barrel, server, address


def start_web_server(
    routes: Mapping[str, Route],
) -> tuple[ThreadingHTTPServer, str, dict[str, int]]:
    """Start a Web server on an ephemeral port, in a daemon thread.

    Args:
        routes (dict[str, tuple | Callable[[int], tuple]]): For each request path, ``(status, content_type, body)``
            (body is bytes), or a function of how many times the path was requested (1 for the first) that returns
            it. Other paths answer 404.

    Returns:
        tuple[ThreadingHTTPServer, str, dict[str, int]]: The server (call ``shutdown`` and ``server_close``), its
        base URL ``http://localhost:port``, and how many times each path was requested so far.
    """
    hits: dict[str, int] = {}

    class Handler(BaseHTTPRequestHandler):
        """Answers GET from routes."""

        def do_GET(self) -> None:  # noqa: N802 (name set by http.server)
            """Answer one request."""
            hits[self.path] = hits.get(self.path, 0) + 1
            route = routes.get(self.path, (404, "text/plain", b"not found"))
            if callable(route):
                answer = route(hits[self.path])
            else:
                answer = route
            status, content_type, body = answer
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            """Stay quiet."""

    server = ThreadingHTTPServer(("localhost", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://localhost:%d" % server.server_port, hits
