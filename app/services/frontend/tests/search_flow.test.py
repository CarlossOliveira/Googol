"""Integration tests of search (spec 02): the Web server in front of real Barrels, a Gateway and a Downloader."""

import tempfile
import unittest

import web_helpers
from fastapi.testclient import TestClient
from stack import Page, Stack

#: Pages to crawl: ``/a`` links to ``/b`` and ``/c``, ``/b`` to ``/c`` (so ``/c`` has 2 inbound links, ``/b`` 1, ``/a`` 0).
PAGES: dict[str, Page] = {
    "/a": ("alfa common", ["/b", "/c"]),
    "/b": ("beta common", ["/c"]),
    "/c": ("gama common", []),
    "/d": ("delta teste", []),
    "/m": ("mmm tie", []),
    "/n": ("nnn tie", []),
}


def web(stack: Stack, directory: str) -> TestClient:
    """Build a Web application on a Stack's Gateway and return its test client."""
    config = web_helpers.write_config(
        directory, {"GATEWAYS": stack.gateway_address, "GATEWAY_ROUNDS": "1", "GATEWAY_TIMEOUT": "5"}
    )
    return web_helpers.make_client(config)[1]


class SearchFlowTest(unittest.TestCase):
    """RF-SRCH-02 to RF-SRCH-06 against the real system."""

    stack: Stack
    directory: tempfile.TemporaryDirectory[str]
    client: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        """Start the system, index the test pages and wait until they are searchable."""
        cls.stack = Stack()
        cls.stack.serve(PAGES)
        cls.directory = tempfile.TemporaryDirectory()
        cls.client = web(cls.stack, cls.directory.name)
        for path in ("/a", "/d", "/m", "/n"):
            status = cls.client.post("/api/index", json={"url": cls.stack.base + path}).status_code
            assert status == 202, status
        assert cls.stack.wait_for("common", 3)
        assert cls.stack.wait_for("teste", 1)
        assert cls.stack.wait_for("tie", 2)

    @classmethod
    def tearDownClass(cls) -> None:
        """Stop everything."""
        cls.stack.stop()
        cls.directory.cleanup()

    def urls(self, query: str) -> list[str]:
        """Search through the Web server and return the URLs, best first (paths without the test server's address)."""
        reply = self.client.get("/api/search", params={"q": query})
        self.assertEqual(reply.status_code, 200, reply.text)
        return [result["url"].removeprefix(self.stack.base) for result in reply.json()["results"]]

    def test_one_word(self) -> None:
        """I-SRCH-01: every page with the word, each with a title, the full URL and a quote."""
        results = self.client.get("/api/search", params={"q": "common"}).json()["results"]
        self.assertEqual(len(results), 3)
        for result in results:
            self.assertTrue(result["url"].startswith(self.stack.base))
            self.assertTrue(result["title"].startswith("Page "))
            self.assertIn("common", result["snippet"])

    def test_several_words_need_all_of_them(self) -> None:
        """I-SRCH-02: only the pages that have every word, in any order."""
        self.assertEqual(self.urls("common alfa"), ["/a"])
        self.assertEqual(self.urls("alfa common"), ["/a"])
        self.assertEqual(self.urls("common teste"), [])

    def test_case_and_punctuation_do_not_matter(self) -> None:
        """I-SRCH-03: ``COMMON,`` finds what ``common`` finds."""
        self.assertEqual(self.urls("COMMON,"), self.urls("common"))

    def test_unknown_word(self) -> None:
        """I-SRCH-04: a word nobody has is an empty page, not an error."""
        self.assertEqual(self.urls("zzzxyzzz"), [])

    def test_most_linked_page_first(self) -> None:
        """I-SRCH-06: order by inbound links: ``/c`` (2), ``/b`` (1), ``/a`` (0)."""
        self.assertEqual(self.urls("common"), ["/c", "/b", "/a"])

    def test_ties_are_in_url_order(self) -> None:
        """I-SRCH-07: pages with the same number of inbound links come in URL order."""
        self.assertEqual(self.urls("tie"), ["/m", "/n"])

    def test_inlinks_of_a_page(self) -> None:
        """I-SRCH-10: who links to ``/c``."""
        reply = self.client.get("/api/inlinks", params={"url": self.stack.base + "/c"})
        self.assertEqual(sorted(reply.json()["urls"]), [self.stack.base + "/a", self.stack.base + "/b"])

    def test_inlinks_of_a_page_nobody_links(self) -> None:
        """I-SRCH-11: ``/a`` has no inbound links: an empty list, not an error."""
        reply = self.client.get("/api/inlinks", params={"url": self.stack.base + "/a"})
        self.assertEqual((reply.status_code, reply.json()["urls"]), (200, []))

    def test_inlinks_of_an_unknown_page(self) -> None:
        """I-SRCH-12: a URL the index has never seen: an empty list."""
        reply = self.client.get("/api/inlinks", params={"url": "http://nunca.visto.test/"})
        self.assertEqual((reply.status_code, reply.json()["urls"]), (200, []))


class PagingFlowTest(unittest.TestCase):
    """RF-SRCH-05: 25 pages that share a word are three pages of results."""

    stack: Stack
    directory: tempfile.TemporaryDirectory[str]
    client: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        """Index a hub that links to 25 pages: all have the word ``many``, 10 have ``ten``, 20 have ``twenty``."""
        cls.stack = Stack(workers=2)
        pages: dict[str, Page] = {}
        links = []
        for number in range(25):
            words = "many pagina%02d" % number
            if number < 10:
                words += " ten"
            if number < 20:
                words += " twenty"
            pages["/p%02d" % number] = (words, [])
            links.append("/p%02d" % number)
        pages["/hub"] = ("hub", links)
        cls.stack.serve(pages)
        cls.directory = tempfile.TemporaryDirectory()
        cls.client = web(cls.stack, cls.directory.name)
        assert cls.client.post("/api/index", json={"url": cls.stack.base + "/hub"}).status_code == 202
        assert cls.stack.wait_for("many", 25, seconds=90)

    @classmethod
    def tearDownClass(cls) -> None:
        """Stop everything."""
        cls.stack.stop()
        cls.directory.cleanup()

    def page(self, query: str, number: int) -> dict[str, object]:
        """Return the JSON of one page of a search, with the relations of its ``Link`` header under ``links``."""
        reply = self.client.get("/api/search", params={"q": query, "page": str(number)})
        body: dict[str, object] = reply.json()
        link = reply.headers.get("link", "")
        body["links"] = {"next": 'rel="next"' in link, "prev": 'rel="prev"' in link}
        return body

    def test_three_pages_without_repeats_in_the_same_order(self) -> None:
        """I-SRCH-08: 10, 10 and 5 results; together they are the 25 pages once each, in URL order (all tie)."""
        seen: list[str] = []
        sizes = []
        for number in range(3):
            body = self.page("many", number)
            results: list[dict[str, str]] = body["results"]  # type: ignore[assignment]
            sizes.append(len(results))
            seen += [result["url"] for result in results]
        self.assertEqual(sizes, [10, 10, 5])
        self.assertEqual(seen, sorted(set(seen)))
        self.assertEqual(len(seen), 25)
        self.assertTrue(self.page("many", 0)["links"]["next"])  # type: ignore[index]
        self.assertFalse(self.page("many", 2)["links"]["next"])  # type: ignore[index]

    def test_exactly_one_and_exactly_two_pages(self) -> None:
        """I-SRCH-09: 10 results are one page with no next; 20 are two pages and the second has no next."""
        self.assertEqual(len(self.page("ten", 0)["results"]), 10)  # type: ignore[arg-type]
        self.assertFalse(self.page("ten", 0)["links"]["next"])  # type: ignore[index]
        self.assertTrue(self.page("twenty", 0)["links"]["next"])  # type: ignore[index]
        self.assertEqual(len(self.page("twenty", 1)["results"]), 10)  # type: ignore[arg-type]
        self.assertFalse(self.page("twenty", 1)["links"]["next"])  # type: ignore[index]
        self.assertEqual(self.page("twenty", 2)["results"], [])


class NoBarrelsTest(unittest.TestCase):
    """I-SRCH-05: with no Barrel the search says so, clearly, and the server stays up."""

    def test_zero_barrels_is_a_clear_503(self) -> None:
        """A Gateway with no Barrels answers 503 saying there is no Barrel, and ``/healthz`` still works."""
        stack = Stack(barrels=0, workers=0)
        directory = tempfile.TemporaryDirectory()
        try:
            client = web(stack, directory.name)
            reply = client.get("/api/search", params={"q": "common"})
            self.assertEqual(reply.status_code, 503)
            self.assertIn("Não há nenhum Barrel ativo", reply.json()["detail"])
            self.assertEqual(client.get("/healthz").status_code, 200)
        finally:
            stack.stop()
            directory.cleanup()


if __name__ == "__main__":
    unittest.main()
