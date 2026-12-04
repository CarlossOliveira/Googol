"""Integration tests of indexing (spec 01): the Web server in front of real Barrels, a Gateway and a Downloader."""

import tempfile
import time
import unittest

import web_helpers
from fastapi.testclient import TestClient
from stack import Stack

#: Pages to crawl: ``/a`` links to ``/b`` and ``/c``, ``/b`` to ``/c``, ``/c`` to nothing (so ``/c`` has 2 inbound links).
PAGES = {
    "/a": ("alfa common", ["/b", "/c"]),
    "/b": ("beta common", ["/c"]),
    "/c": ("gama common", []),
}


class IndexingFlowTest(unittest.TestCase):
    """RF-IDX-01 to RF-IDX-06 against the real system."""

    def setUp(self) -> None:
        """Start the system and a Web server on it."""
        self.stack = Stack()
        self.stack.serve(PAGES)
        self.directory = tempfile.TemporaryDirectory()
        self.client = self.web([self.stack.gateway_address])

    def tearDown(self) -> None:
        """Stop everything."""
        self.stack.stop()
        self.directory.cleanup()

    def web(self, gateways: list[str]) -> TestClient:
        """Build a Web application whose Gateways are the given ones, and return its test client."""
        config = web_helpers.write_config(
            self.directory.name, {"GATEWAYS": ",".join(gateways), "GATEWAY_ROUNDS": "1", "GATEWAY_TIMEOUT": "5"}
        )
        return web_helpers.make_client(config)[1]

    def index(self, path: str, client: TestClient | None = None) -> int:
        """Ask the Web server to index a page of the test server and return the HTTP status."""
        used = client if client is not None else self.client
        status: int = used.post("/api/index", json={"url": self.stack.base + path}).status_code
        return status

    def test_a_new_url_becomes_searchable(self) -> None:
        """I-IDX-01: an indexed URL is found by a word only it has."""
        self.assertEqual(self.index("/c"), 202)
        self.assertTrue(self.stack.wait_for("gama", 1))
        self.assertEqual(self.stack.search("gama"), [self.stack.base + "/c"])

    def test_a_repeated_url_is_known_and_the_index_does_not_grow(self) -> None:
        """I-IDX-02: the second request is 409 and the page stays in the index once."""
        self.assertEqual(self.index("/c"), 202)
        self.assertTrue(self.stack.wait_for("gama", 1))
        self.assertEqual(self.index("/c"), 409)
        time.sleep(1.5)
        self.assertEqual(self.stack.search("gama"), [self.stack.base + "/c"])
        self.assertEqual(self.stack.hits["/c"], 1)

    def test_no_gateway_answers_503_quickly(self) -> None:
        """I-IDX-03: with no Gateway running the answer is 503 within a few seconds, and the server stays up."""
        client = self.web(["localhost:1"])
        started = time.monotonic()
        self.assertEqual(self.index("/c", client), 503)
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(client.get("/healthz").status_code, 200)

    def test_a_dead_gateway_is_skipped(self) -> None:
        """I-IDX-04: with the first Gateway down, the request goes to the second and succeeds."""
        client = self.web(["localhost:1", self.stack.gateway_address])
        self.assertEqual(self.index("/c", client), 202)
        self.assertTrue(self.stack.wait_for("gama", 1))

    def test_links_are_indexed_too(self) -> None:
        """I-IDX-05: indexing only ``/a`` also indexes ``/b`` and ``/c``, which nobody asked for."""
        self.assertEqual(self.index("/a"), 202)
        self.assertTrue(self.stack.wait_for("common", 3))
        self.assertEqual(sorted(self.stack.search("common")), sorted(self.stack.base + path for path in PAGES))

    def test_a_page_linked_twice_is_downloaded_once(self) -> None:
        """I-IDX-06: ``/c`` is linked from ``/a`` and ``/b`` and is still fetched one time."""
        self.assertEqual(self.index("/a"), 202)
        self.assertTrue(self.stack.wait_for("common", 3))
        time.sleep(1.5)
        self.assertEqual(self.stack.hits["/c"], 1)

    def test_a_cycle_ends(self) -> None:
        """I-IDX-07: two pages that link to each other are each downloaded once and the crawl stops."""
        self.stack.serve({"/x": ("xis cycle", ["/y"]), "/y": ("ipsilon cycle", ["/x"])})
        self.assertEqual(self.index("/x"), 202)
        self.assertTrue(self.stack.wait_for("cycle", 2))
        time.sleep(1.5)
        self.assertEqual((self.stack.hits["/x"], self.stack.hits["/y"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
