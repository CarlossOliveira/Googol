"""Tests of the search API (spec 02): what ``GET /api/search`` and ``GET /api/inlinks`` check, ask and answer."""

import tempfile
import unittest

import grpc
import helpers
import web_helpers

from stubs.proto import googol_pb2, googol_pb2_grpc
from web.components.gateway_api import GatewayApi

#: Results per page in the config used by these tests (``PAGE_SIZE`` of the example file).
SIZE = 10


class DetailedError(grpc.RpcError):
    """A failed call with a status and a message, as a Gateway's ``context.abort`` gives."""

    def __init__(self, status: grpc.StatusCode, details: str) -> None:
        """Keep the status and the message."""
        super().__init__()
        self.status = status
        self.text = details

    def code(self) -> grpc.StatusCode:
        """Return the status."""
        return self.status

    def details(self) -> str:
        """Return the message."""
        return self.text


class FakeGateway(googol_pb2_grpc.GatewayStub):
    """A GatewayStub with a list of results that Search cuts the way the Gateway does, and a script for Inlinks.

    Attributes:
        results (list[googol_pb2.Result]): Every result of every search, best first.
        error (Exception | None): Raised by Search and Inlinks when set.
        requests (list[googol_pb2.SearchRequest]): The Search requests received.
        inlink_urls (list[str]): What Inlinks answers.
        asked (list[str]): The URLs Inlinks was asked about.
    """

    def __init__(self, results: list[googol_pb2.Result]) -> None:
        """Keep the results."""
        self.results = results
        self.error: Exception | None = None
        self.requests: list[googol_pb2.SearchRequest] = []
        self.inlink_urls: list[str] = []
        self.asked: list[str] = []

    def Search(self, request: googol_pb2.SearchRequest, timeout: float | None = None) -> googol_pb2.SearchResponse:  # noqa: N802
        """Answer the pages ``page`` to ``page + page_count - 1``, like the Gateway.

        Raises:
            grpc.RpcError: If ``error`` is set.
        """
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        first = request.page * SIZE
        count = max(request.page_count, 1)
        return googol_pb2.SearchResponse(results=self.results[first : first + count * SIZE])

    def Inlinks(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> googol_pb2.InlinksResponse:  # noqa: N802
        """Answer the scripted list.

        Raises:
            grpc.RpcError: If ``error`` is set.
        """
        self.asked.append(request.url)
        if self.error is not None:
            raise self.error
        return googol_pb2.InlinksResponse(urls=self.inlink_urls)


def many(count: int) -> list[googol_pb2.Result]:
    """Return ``count`` results with URLs ``http://site.test/00``, ``/01``..."""
    results = []
    for number in range(count):
        results.append(
            googol_pb2.Result(
                url="http://site.test/%02d" % number, title="Page %02d" % number, snippet="text %02d" % number
            )
        )
    return results


class SearchApiTest(unittest.TestCase):
    """RF-SRCH-02 to RF-SRCH-08 with a fake Gateway."""

    def setUp(self) -> None:
        """Build the application on a config with one Gateway and no repeated rounds."""
        self.directory = tempfile.TemporaryDirectory()
        config = web_helpers.write_config(self.directory.name, {"GATEWAYS": "g1", "GATEWAY_ROUNDS": "1"})
        self.app, self.client = web_helpers.make_client(config)
        self.fake = self.gateway(many(25))

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def gateway(self, results: list[googol_pb2.Result]) -> FakeGateway:
        """Put a fake Gateway with these results behind the application and return it."""
        fake = FakeGateway(results)
        api: GatewayApi = self.app.state.api
        api.client.stubs = helpers.FakeStubs({"g1": fake})
        return fake

    def error_of(self, path: str) -> tuple[int, str]:
        """Call the API and return the status and the error message of the answer."""
        reply = self.client.get(path)
        self.assertTrue(reply.headers["content-type"].startswith("application/problem+json"))
        message = reply.json()["detail"]
        self.assertIsInstance(message, str)
        return reply.status_code, message

    def test_empty_query_is_refused(self) -> None:
        """U-SRCH-01: an empty or blank query is a 400 and the Gateway is not called."""
        for query in ("", "   "):
            status, message = self.error_of("/api/search?q=" + query)
            self.assertEqual(status, 400)
            self.assertIn("vazia", message)
        self.assertEqual(self.fake.requests, [])

    def test_query_length_limit(self) -> None:
        """U-SRCH-02: 200 characters pass; 201 are a 400 whose message gives the length and the limit."""
        self.assertEqual(self.client.get("/api/search", params={"q": "a" * 200}).status_code, 200)
        status, message = self.error_of("/api/search?q=" + "a" * 201)
        self.assertEqual(status, 400)
        self.assertIn("201 caracteres", message)
        self.assertIn("máximo é 200", message)

    def test_gateway_errors_have_their_own_messages(self) -> None:
        """U-SRCH-03: no Barrels, recovering and too slow are three different answers, with no raw gRPC text."""
        cases = [
            (DetailedError(grpc.StatusCode.UNAVAILABLE, "no active barrels"), 503, "Barrel"),
            (
                DetailedError(grpc.StatusCode.UNAVAILABLE, "system recovering: the barrels are catching up"),
                503,
                "sincronizar",
            ),
            (DetailedError(grpc.StatusCode.DEADLINE_EXCEEDED, "Deadline Exceeded"), 504, "demorou"),
        ]
        messages = []
        for error, status, word in cases:
            self.fake.error = error
            reply = self.client.get("/api/search?q=coimbra")
            self.assertEqual(reply.status_code, status)
            self.assertIn(word, reply.json()["detail"])
            messages.append(reply.json()["detail"])
            self.assertNotIn("StatusCode", reply.text)
        self.assertEqual(len(set(messages)), 3)

    def test_no_results_is_not_an_error(self) -> None:
        """U-SRCH-04: an empty list is a 200 with no results and no ``Link`` (no neighbouring page)."""
        self.gateway([])
        reply = self.client.get("/api/search?q=nada")
        self.assertEqual(reply.status_code, 200)
        body = reply.json()
        self.assertEqual(body, {"query": "nada", "page": 0, "page_size": 10, "results": []})
        self.assertNotIn("link", reply.headers)

    def test_pages_of_ten(self) -> None:
        """U-SRCH-05: 25 results are pages of 10, 10 and 5, and page 3 is empty; the Gateway is asked for 2 pages."""
        expected = [(10, True), (10, True), (5, False), (0, False)]
        for page, (count, has_next) in enumerate(expected):
            reply = self.client.get("/api/search?q=x&page=%d" % page)
            body = reply.json()
            link = reply.headers.get("link", "")
            self.assertEqual((len(body["results"]), 'rel="next"' in link), (count, has_next), page)
            self.assertEqual((body["page"], body["page_size"]), (page, 10))
            self.assertEqual('rel="prev"' in link, page > 0)
        self.assertEqual({request.page_count for request in self.fake.requests}, {2})
        first = self.client.get("/api/search?q=x&page=1").json()["results"][0]
        self.assertEqual(first, {"url": "http://site.test/10", "title": "Page 10", "snippet": "text 10"})

    def test_invalid_page_parameter_is_a_400_never_a_500(self) -> None:
        """U-SRCH-06: negative, text and huge page numbers are a 400 whose message quotes the value and the range."""
        for page in ("-1", "abc", "", "99999999999", "1.5", "1001"):
            status, message = self.error_of("/api/search?q=x&page=" + page)
            self.assertEqual(status, 400, page)
            self.assertIn('"%s"' % page, message)
            self.assertIn("0 a 1000", message)
        self.assertEqual(self.client.get("/api/search?q=x&page=1000").status_code, 200)

    def test_the_query_is_sent_as_typed_but_trimmed(self) -> None:
        """RF-SRCH-02: the Gateway gets the trimmed text (it splits it into words itself)."""
        self.client.get("/api/search", params={"q": "  universidade coimbra  "})
        self.assertEqual(self.fake.requests[0].query, "universidade coimbra")

    def test_inlinks_of_an_unsafe_url_is_a_400(self) -> None:
        """U-SRCH-08: ``javascript:`` and empty URLs are a 400 and the Gateway is not called."""
        for url in ("javascript:alert(1)", "", "ftp://x"):
            reply = self.client.get("/api/inlinks", params={"url": url})
            self.assertEqual(reply.status_code, 400, url)
        self.assertEqual(self.fake.asked, [])

    def test_inlinks_lists_the_pages(self) -> None:
        """RF-SRCH-06: the answer is the resource: the URL and the list the Gateway gave."""
        self.fake.inlink_urls = ["http://a.test/", "http://b.test/"]
        reply = self.client.get("/api/inlinks", params={"url": "http://c.test/"})
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json(), {"url": "http://c.test/", "urls": ["http://a.test/", "http://b.test/"]})

    def test_text_of_pages_stays_text(self) -> None:
        """U-SRCH-09: a title with HTML is sent as the same string in JSON, which the scripts show as text."""
        title = "<script>alert(1)</script>"
        snippet = "<img src=x onerror=alert(1)>"
        self.gateway([googol_pb2.Result(url="http://site.test/", title=title, snippet=snippet)])
        reply = self.client.get("/api/search?q=x")
        self.assertTrue(reply.headers["content-type"].startswith("application/json"))
        self.assertEqual(reply.json()["results"][0]["title"], title)
        self.assertEqual(reply.json()["results"][0]["snippet"], snippet)

    def test_pages_are_served(self) -> None:
        """RF-SRCH-01: ``/search`` has a GET form with a label, and ``/inlinks`` has its list."""
        search = self.client.get("/search")
        self.assertEqual(search.status_code, 200)
        for part in ('method="get"', 'for="q"', 'id="results"', 'id="pager"', "/static/js/search.js"):
            self.assertIn(part, search.text)
        inlinks = self.client.get("/inlinks")
        self.assertEqual(inlinks.status_code, 200)
        self.assertIn('id="inlinks"', inlinks.text)


if __name__ == "__main__":
    unittest.main()
