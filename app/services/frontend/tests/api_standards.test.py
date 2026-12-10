"""Tests of the API standards: errors as RFC 9457 problems, pages in the RFC 8288 ``Link`` header, and the messages.

Run: ``PYTHONPATH=src:tests:../../shared/src:../../shared/tests:../backend/src:../backend/tests python tests/envelope.test.py``.
"""

import json
import tempfile
import unittest
from http import HTTPStatus

import grpc
import helpers
import web_helpers
from stubs.proto import googol_pb2
from web.components.problem import PROBLEM_JSON, page_links, problem, problem_response
from web.components.gateway_api import GatewayApi
from web.components.inputs import SHOWN_LENGTH, clean_page, clean_query, clean_url, shorten
from web.types.api_error import ApiError


class PagedGateway(web_helpers.FakeGateway):
    """A fake Gateway that cuts the results into pages like the real one and answers ``Inlinks`` with an empty list."""

    def Search(self, request: googol_pb2.SearchRequest, timeout: float | None = None) -> googol_pb2.SearchResponse:  # noqa: N802
        """Answer the pages ``page`` to ``page + page_count - 1``, 10 results each."""
        first = request.page * 10
        return googol_pb2.SearchResponse(results=self.results[first : first + max(request.page_count, 1) * 10])

    def Inlinks(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> googol_pb2.InlinksResponse:  # noqa: N802
        """Answer that nobody links to the page."""
        return googol_pb2.InlinksResponse(urls=[])


class BuildersTest(unittest.TestCase):
    """The functions that build the problem and the ``Link`` header."""

    def test_a_problem_has_the_five_members_of_the_standard(self) -> None:
        """U-API-01: ``type`` is a path from the code, ``title`` the HTTP phrase, and ``instance`` the request path."""
        body = problem(400, "query_too_long", "A pesquisa é longa.", "/api/search")
        self.assertEqual(
            body,
            {
                "type": "/problems/query-too-long",
                "title": "Bad Request",
                "status": 400,
                "detail": "A pesquisa é longa.",
                "instance": "/api/search",
            },
        )

    def test_the_title_is_the_phrase_of_the_status(self) -> None:
        """U-API-02: every status the site answers has its standard phrase as the title; an odd one gets ``Error``."""
        for status in (400, 401, 403, 404, 405, 409, 415, 429, 500, 502, 503, 504):
            self.assertEqual(problem(status, "x", "y", "/")["title"], HTTPStatus(status).phrase)
        self.assertEqual(problem(799, "x", "y", "/")["title"], "Error")

    def test_the_response_has_the_problem_media_type_and_the_extra_headers(self) -> None:
        """U-API-03: ``application/problem+json``, the status of the problem, and the headers given (``Allow``…)."""
        reply = problem_response(405, "method_not_allowed", "Não.", "/api/search", {"Allow": "GET"})
        self.assertEqual((reply.status_code, reply.media_type, reply.headers["allow"]), (405, PROBLEM_JSON, "GET"))
        self.assertEqual(json.loads(bytes(reply.body))["status"], 405)

    def test_link_has_only_the_pages_that_exist(self) -> None:
        """U-API-04: the first page has only ``next``, a middle one both, the last one only ``prev``, a lone one none."""
        self.assertEqual(page_links("/api/search", {"q": "a"}, 0, False, True), '</api/search?q=a&page=1>; rel="next"')
        self.assertEqual(
            page_links("/api/search", {"q": "a"}, 1, True, True),
            '</api/search?q=a&page=0>; rel="prev", </api/search?q=a&page=2>; rel="next"',
        )
        self.assertEqual(page_links("/api/search", {"q": "a"}, 2, True, False), '</api/search?q=a&page=1>; rel="prev"')
        self.assertEqual(page_links("/api/search", {"q": "a"}, 0, False, False), "")

    def test_link_encodes_the_query_so_it_cannot_add_parameters(self) -> None:
        """U-API-05: ``&``, ``>`` and spaces in the query are percent-encoded inside the link."""
        link = page_links("/api/search", {"q": "a&page=9> b"}, 0, False, True)
        self.assertEqual(link, '</api/search?q=a%26page%3D9%3E+b&page=1>; rel="next"')


class MessagesTest(unittest.TestCase):
    """The messages of the validation: what happened, the value, the limit and what to do."""

    def message_of(self, error: ApiError) -> str:
        """Return the message of an error, checking its status is a client error."""
        self.assertEqual(error.status, 400)
        return error.message

    def test_shorten_cuts_long_text_and_hides_control_characters(self) -> None:
        """U-ENV-03: a quoted value is at most ``SHOWN_LENGTH`` characters plus an ellipsis; CR and LF become ``?``."""
        self.assertEqual(shorten("abc"), "abc")
        self.assertEqual(shorten("a\r\nb\x1b"), "a??b?")
        cut = shorten("x" * 500)
        self.assertEqual(len(cut), SHOWN_LENGTH + 1)
        self.assertTrue(cut.endswith("…"))

    def test_url_messages_quote_the_value_and_the_rules(self) -> None:
        """U-ENV-04: a bad URL is quoted (cut, one line) with the rules and the limit; an empty one says so."""
        with self.assertRaises(ApiError) as bad:
            clean_url("ftp://exemplo.pt/x", 2048)
        message = self.message_of(bad.exception)
        for part in ('"ftp://exemplo.pt/x"', "http ou https", "2048", "Corrija"):
            self.assertIn(part, message)
        with self.assertRaises(ApiError) as long:
            clean_url("https://exemplo.pt/" + "a" * 3000, 2048)
        self.assertLess(len(self.message_of(long.exception)), 400)
        with self.assertRaises(ApiError) as empty:
            clean_url("  ", 2048)
        self.assertIn("vazio", self.message_of(empty.exception))

    def test_query_messages_give_the_length_and_the_limit(self) -> None:
        """U-ENV-05: a long query says how long it is and how long it may be; an empty one asks for words."""
        with self.assertRaises(ApiError) as long:
            clean_query("a" * 201, 200)
        message = self.message_of(long.exception)
        self.assertIn("201 caracteres", message)
        self.assertIn("máximo é 200", message)
        with self.assertRaises(ApiError) as empty:
            clean_query("", 200)
        self.assertIn("vazia", self.message_of(empty.exception))

    def test_page_message_quotes_the_value_and_the_range(self) -> None:
        """U-ENV-06: a bad page number is quoted with the range that is accepted."""
        with self.assertRaises(ApiError) as bad:
            clean_page("abc", 1000)
        message = self.message_of(bad.exception)
        self.assertIn('"abc"', message)
        self.assertIn("0 a 1000", message)

    def test_every_message_is_a_sentence_for_a_person(self) -> None:
        """U-ENV-07: each message of the Gateway translation starts with a capital, ends with a full stop and is clear."""
        cases = [
            (grpc.StatusCode.ALREADY_EXISTS, "já é conhecido"),
            (grpc.StatusCode.INVALID_ARGUMENT, "recusou o pedido"),
            (grpc.StatusCode.RESOURCE_EXHAUSTED, "fila"),
            (grpc.StatusCode.DEADLINE_EXCEEDED, "demorou"),
            (grpc.StatusCode.UNAVAILABLE, "Nenhuma Gateway"),
            (grpc.StatusCode.INTERNAL, "erro inesperado"),
        ]
        for code, words in cases:
            error = GatewayApi.translate(helpers.FakeRpcError(code))
            self.assertIn(words, error.message, code)
            self.assertTrue(error.message[0].isupper(), error.message)
            self.assertTrue(error.message.endswith("."), error.message)
        self.assertIn("GATEWAYS", GatewayApi.translate(RuntimeError("no gateway")).message)


class ApiAnswersTest(unittest.TestCase):
    """What the endpoints answer, as the standards say."""

    def setUp(self) -> None:
        """Build the application with a fake Gateway that has 25 results."""
        self.directory = tempfile.TemporaryDirectory()
        config = web_helpers.write_config(self.directory.name, {"GATEWAYS": "g1", "GATEWAY_ROUNDS": "1"})
        self.app, self.client = web_helpers.make_client(config)
        results = []
        for number in range(25):
            results.append(
                googol_pb2.Result(url="http://site.test/%d" % number, title="Page %d" % number, snippet="text")
            )
        fake = PagedGateway()
        fake.results = results
        web_helpers.use_fake_gateway(self.app, fake)

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def test_a_success_is_the_resource_with_no_wrapper(self) -> None:
        """I-API-01: 2xx, ``application/json`` and a body that is the resource: no ``error`` or ``data`` members."""
        answers = [
            (self.client.get("/api/search?q=x"), 200),
            (self.client.get("/api/inlinks", params={"url": "http://a.test/"}), 200),
            (self.client.post("/api/index", json={"url": "https://exemplo.pt/"}), 202),
            (self.client.get("/api/github/session"), 200),
        ]
        for reply, status in answers:
            self.assertEqual(reply.status_code, status, reply.text)
            self.assertTrue(reply.headers["content-type"].startswith("application/json"))
            self.assertFalse({"error", "data", "detail", "type"} & set(reply.json()), reply.text)

    def test_the_search_says_where_the_other_pages_are_in_the_link_header(self) -> None:
        """I-API-02: page 0 of 3 has ``next``, page 1 both, page 2 only ``prev``; the body has the page and its size."""
        links = []
        for page in range(3):
            reply = self.client.get("/api/search", params={"q": "x", "page": str(page)})
            link = reply.headers.get("link", "")
            links.append(('rel="prev"' in link, 'rel="next"' in link))
            self.assertEqual((reply.json()["page"], reply.json()["page_size"]), (page, 10))
        self.assertEqual(links, [(False, True), (True, True), (True, False)])
        middle = self.client.get("/api/search", params={"q": "a b", "page": "1"}).headers["link"]
        self.assertIn("</api/search?q=a+b&page=0>", middle)
        self.assertIn("</api/search?q=a+b&page=2>", middle)

    def test_only_the_search_has_a_link_header(self) -> None:
        """I-API-03: the endpoints that are not lists answer no ``Link``."""
        for reply in (
            self.client.get("/api/inlinks", params={"url": "http://a.test/"}),
            self.client.post("/api/index", json={"url": "https://exemplo.pt/"}),
            self.client.get("/api/github/session"),
        ):
            self.assertNotIn("link", reply.headers)

    def failures(self) -> list[tuple[str, object, str]]:
        """Return a request of every kind of failure: the name, the reply and the ``type`` it must have."""
        client = self.client
        origin = {"origin": "http://evil.test"}
        return [
            ("component", client.get("/api/search?q="), "/problems/empty-query"),
            ("bad page", client.get("/api/search?q=x&page=abc"), "/problems/invalid-page"),
            ("404", client.get("/api/nao-existe"), "/problems/not-found"),
            ("405", client.delete("/api/search"), "/problems/method-not-allowed"),
            ("body", client.post("/api/index", json={}), "/problems/invalid-request"),
            ("415", client.post("/api/index", data={"url": "x"}), "/problems/unsupported-media-type"),
            (
                "403",
                client.post("/api/index", json={"url": "https://x.pt/"}, headers=origin),
                "/problems/forbidden-origin",
            ),
        ]

    def test_every_failure_is_a_problem(self) -> None:
        """I-API-04: each kind of failure is ``application/problem+json`` with exactly the five members of RFC 9457."""
        for name, reply, kind in self.failures():
            self.assertTrue(reply.headers["content-type"].startswith(PROBLEM_JSON), name)  # type: ignore[attr-defined]
            body = reply.json()  # type: ignore[attr-defined]
            self.assertEqual(set(body), {"type", "title", "status", "detail", "instance"}, name)
            self.assertEqual(body["type"], kind, name)
            self.assertEqual(body["status"], reply.status_code, name)  # type: ignore[attr-defined]
            self.assertEqual(body["title"], HTTPStatus(body["status"]).phrase, name)
            self.assertTrue(body["instance"].startswith("/api/"), name)
            self.assertGreater(len(body["detail"]), 20, name)
            self.assertTrue(body["detail"].endswith("."), name)
            self.assertNotIn("Traceback", body["detail"])

    def test_a_405_keeps_its_allow_header(self) -> None:
        """I-API-05: RFC 9110 asks a 405 to say which methods work: the problem keeps ``Allow``."""
        reply = self.client.delete("/api/search")
        self.assertEqual(reply.status_code, 405)
        self.assertIn("GET", reply.headers["allow"])

    def test_the_detail_of_the_framework_errors_says_what_is_wrong(self) -> None:
        """I-API-06: 404 names the path, 405 the method, a bad body the field; long input is cut."""
        self.assertIn('"/api/nao-existe"', self.client.get("/api/nao-existe").json()["detail"])
        self.assertIn("DELETE", self.client.delete("/api/search").json()["detail"])
        self.assertIn('"url"', self.client.post("/api/index", json={}).json()["detail"])
        self.assertLess(len(self.client.get("/api/" + "a" * 5000).json()["detail"]), 400)

    def test_a_refused_origin_is_quoted_and_cut(self) -> None:
        """I-API-07: the 403 says where the request came from, cut to a short text."""
        reply = self.client.post(
            "/api/index", json={"url": "https://x.pt/"}, headers={"origin": "http://evil.test/" + "a" * 500}
        )
        self.assertEqual(reply.status_code, 403)
        self.assertIn("http://evil.test/", reply.json()["detail"])
        self.assertLess(len(reply.json()["detail"]), 400)


if __name__ == "__main__":
    unittest.main()
