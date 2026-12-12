"""Tests of the indexing API (spec 01): what ``POST /api/index`` checks, sends to the Gateway and answers."""

import tempfile
import unittest

import grpc
import helpers
import web_helpers
from fastapi.testclient import TestClient

from web.components.gateway_api import GatewayApi
from stubs.proto import googol_pb2, googol_pb2_grpc

#: What a Gateway answers an IndexUrl with when nothing goes wrong.
OK = googol_pb2.IndexUrlResponse(is_new=True)


class FakeGateway(googol_pb2_grpc.GatewayStub):
    """A GatewayStub whose IndexUrl answers from a script and remembers the URLs it got.

    Attributes:
        outcomes (list[object]): What each IndexUrl does, in order: an exception is raised, anything else returned.
            The last one repeats.
        urls (list[str]): The URLs received.
    """

    def __init__(self, outcomes: list[object]) -> None:
        """Keep the script."""
        self.outcomes = list(outcomes)
        self.urls: list[str] = []

    def IndexUrl(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> googol_pb2.IndexUrlResponse:  # noqa: N802
        """Do the next scripted outcome.

        Raises:
            grpc.RpcError: If the outcome is an exception.
        """
        self.urls.append(request.url)
        if len(self.outcomes) > 1:
            outcome = self.outcomes.pop(0)
        else:
            outcome = self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, googol_pb2.IndexUrlResponse)
        return outcome


class IndexingTest(unittest.TestCase):
    """RF-IDX-01 to RF-IDX-05 with a fake Gateway."""

    def setUp(self) -> None:
        """Build the application on a config with one Gateway and no repeated rounds."""
        self.directory = tempfile.TemporaryDirectory()
        config = web_helpers.write_config(self.directory.name, {"GATEWAYS": "g1", "GATEWAY_ROUNDS": "1"})
        self.app, self.client = web_helpers.make_client(config)

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def gateway(self, outcomes: list[object]) -> FakeGateway:
        """Put a fake Gateway behind the application and return it."""
        fake = FakeGateway(outcomes)
        api: GatewayApi = self.app.state.api
        api.client.stubs = helpers.FakeStubs({"g1": fake})
        return fake

    def post(self, url: object) -> tuple[int, dict[str, object]]:
        """Send ``POST /api/index`` and return the status and the JSON."""
        reply = self.client.post("/api/index", json={"url": url})
        body: dict[str, object] = reply.json()
        return reply.status_code, body

    def post_error(self, url: object) -> tuple[int, str]:
        """Send ``POST /api/index``, check the answer is a problem, and return the status and the message."""
        status, body = self.post(url)
        message = body["detail"]
        self.assertIsInstance(message, str)
        assert isinstance(message, str)
        return status, message

    def test_accepts_http_and_https(self) -> None:
        """U-IDX-01: both schemes reach the Gateway unchanged, and the answer is 202."""
        fake = self.gateway([OK])
        for url in ("http://exemplo.pt/", "https://exemplo.pt/a?b=1"):
            status, body = self.post(url)
            self.assertEqual(status, 202)
            self.assertEqual(body, {"url": url})
        self.assertEqual(fake.urls, ["http://exemplo.pt/", "https://exemplo.pt/a?b=1"])

    def test_rejects_invalid_urls_without_calling_the_gateway(self) -> None:
        """U-IDX-02: bad URLs are a 400 whose message quotes the URL and the rules, and the Gateway is never called."""
        fake = self.gateway([OK])
        bad = [
            "ftp://x",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "http://",
            "http://user:pass@x",
            "http://x y",
            "http://x/\r\nHost: evil",
            "https://exemplo.pt/" + "a" * 2050,
        ]
        for url in bad:
            status, message = self.post_error(url)
            self.assertEqual(status, 400, url)
            self.assertIn("não é válido", message)
            self.assertIn("http ou https", message)
            self.assertIn("2048", message)
            self.assertNotIn("\r", message)
            self.assertLess(len(message), 400)  # a long URL is cut, not repeated whole
        for url in ("", "   "):
            status, message = self.post_error(url)
            self.assertEqual(status, 400)
            self.assertIn("vazio", message)
        self.assertEqual(fake.urls, [])

    def test_trims_the_url(self) -> None:
        """U-IDX-03: spaces around the URL are removed before it goes to the Gateway."""
        fake = self.gateway([OK])
        status, _ = self.post("  https://exemplo.pt/  ")
        self.assertEqual(status, 202)
        self.assertEqual(fake.urls, ["https://exemplo.pt/"])

    def test_gateway_errors_become_clear_answers(self) -> None:
        """U-IDX-04: each Gateway status has its HTTP status and its own message, and no raw gRPC text."""
        expected = {
            grpc.StatusCode.ALREADY_EXISTS: (409, "já é conhecido"),
            grpc.StatusCode.INVALID_ARGUMENT: (400, "recusou o pedido"),
            grpc.StatusCode.RESOURCE_EXHAUSTED: (503, "fila"),
            grpc.StatusCode.UNAVAILABLE: (503, "Nenhuma Gateway"),
            grpc.StatusCode.DEADLINE_EXCEEDED: (504, "demorou"),
            grpc.StatusCode.INTERNAL: (502, "erro inesperado"),
        }
        messages = set()
        for status_code, (http, words) in expected.items():
            self.gateway([helpers.FakeRpcError(status_code)])
            status, message = self.post_error("https://exemplo.pt/")
            self.assertEqual(status, http, status_code)
            self.assertIn(words, message)
            self.assertNotIn("StatusCode", message)
            messages.add(message)
        self.assertEqual(len(messages), len(expected))

    def test_repeating_a_request_is_a_known_url_not_a_failure(self) -> None:
        """U-IDX-05: the second request of a URL gets 409 and says the URL is known, which the page shows as a warning."""
        self.gateway([OK, helpers.FakeRpcError(grpc.StatusCode.ALREADY_EXISTS)])
        self.assertEqual(self.post("https://exemplo.pt/")[0], 202)
        status, message = self.post_error("https://exemplo.pt/")
        self.assertEqual(status, 409)
        self.assertIn("já é conhecido", message)

    def test_body_that_is_not_the_expected_json_is_400(self) -> None:
        """U-IDX-06: a body with no ``url``, or not JSON, is a 400 that names the field (not 422, not 500)."""
        self.gateway([OK])
        replies = [
            self.client.post("/api/index", json={}),
            self.client.post("/api/index", json={"url": 5}),
            self.client.post("/api/index", content=b"not json", headers={"Content-Type": "application/json"}),
        ]
        for reply in replies:
            self.assertEqual(reply.status_code, 400)
            self.assertIn("campo", reply.json()["detail"])

    def test_no_gateway_in_the_config_is_503(self) -> None:
        """U-IDX-07: an empty ``GATEWAYS`` answers 503 and names the setting to fix, not a server error."""
        config = web_helpers.write_config(self.directory.name, {"GATEWAYS": "", "GATEWAY_ROUNDS": "1"})
        _, client = web_helpers.make_client(config)
        reply = client.post("/api/index", json={"url": "https://exemplo.pt/"})
        self.assertEqual(reply.status_code, 503)
        self.assertIn("GATEWAYS", reply.json()["detail"])

    def test_index_page_has_the_form(self) -> None:
        """RF-IDX-01: ``/`` is the static page with the labelled search box and Indexar button and the live region."""
        page: TestClient = self.client
        reply = page.get("/")
        self.assertEqual(reply.status_code, 200)
        for part in (
            'id="search-form"',
            'for="q"',
            'id="send"',
            'id="message"',
            'role="status"',
            "/static/js/index.js",
        ):
            self.assertIn(part, reply.text)


if __name__ == "__main__":
    unittest.main()
