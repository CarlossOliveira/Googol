"""Tests of the security and resilience of the whole site (spec 05): headers, same-origin check, errors, no backend."""

import tempfile
import unittest

import grpc
import web_helpers
from fastapi import FastAPI
from fastapi.testclient import TestClient

from stubs.proto import googol_pb2


class SiteTest(unittest.TestCase):
    """S-NFR and N-NFR tests on an application with a fake Gateway."""

    def setUp(self) -> None:
        """Build the application with the GitHub integration on and a fake Gateway."""
        self.directory = tempfile.TemporaryDirectory()
        self.config = web_helpers.write_config(
            self.directory.name,
            {"GATEWAYS": "g1", "GATEWAY_ROUNDS": "1", "GITHUB_CLIENT_ID": "id", "GITHUB_CLIENT_SECRET": "s3cret"},
        )
        self.app, self.client = web_helpers.make_client(self.config)
        self.gateway = web_helpers.FakeGateway()
        web_helpers.use_fake_gateway(self.app, self.gateway)

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def test_every_answer_has_the_security_headers(self) -> None:
        """S-NFR-05: pages, static files, API answers, errors and the health check all carry the headers."""
        for path in ("/", "/search", "/static/app.css", "/healthz", "/nao-existe", "/api/nao-existe", "/api/search?q="):
            headers = self.client.get(path).headers
            self.assertEqual(headers["x-content-type-options"], "nosniff", path)
            self.assertEqual(headers["referrer-policy"], "no-referrer", path)
            self.assertEqual(headers["x-frame-options"], "DENY", path)
            self.assertIn("default-src 'none'", headers["content-security-policy"], path)
            for name in (
                "permissions-policy",
                "cross-origin-opener-policy",
                "cross-origin-embedder-policy",
                "cross-origin-resource-policy",
                "x-permitted-cross-domain-policies",
            ):
                self.assertIn(name, headers, path)

    def test_the_policy_is_strict(self) -> None:
        """S-NFR-05: scripts and styles only from this site, no inline code, nothing can frame the site."""
        policy = self.client.get("/").headers["content-security-policy"]
        for part in (
            "script-src 'self'",
            "style-src 'self'",
            "frame-ancestors 'none'",
            "base-uri 'none'",
            "object-src 'none'",
            "frame-src 'none'",
        ):
            self.assertIn(part, policy)
        for part in ("unsafe-inline", "unsafe-eval", "*"):
            self.assertNotIn(part, policy)
        self.assertIn("ws://testserver", policy)

    def test_a_strange_host_header_cannot_change_the_policy(self) -> None:
        """S-NFR-05: a ``Host`` with ``;`` or spaces is not copied into the policy."""
        reply = self.client.get("/", headers={"host": "evil.test; script-src *"})
        self.assertNotIn("evil", reply.headers["content-security-policy"])

    def test_hsts_only_over_https_and_no_store_only_for_data(self) -> None:
        """S-NFR-05: ``Strict-Transport-Security`` only on https; the API and the sign-in are never cached."""
        self.assertNotIn("strict-transport-security", self.client.get("/").headers)
        secure = TestClient(self.app, base_url="https://testserver", raise_server_exceptions=False)
        self.assertIn("includeSubDomains", secure.get("/").headers["strict-transport-security"])
        self.assertEqual(self.client.get("/api/search?q=x").headers["cache-control"], "no-store")
        self.assertNotIn("cache-control", self.client.get("/search").headers)

    def test_a_request_from_another_site_that_changes_something_is_refused(self) -> None:
        """S-NFR-06: a POST with a foreign ``Origin`` (or ``null``) is a 403 and nothing reaches the Gateway or GitHub."""
        for origin in ("http://evil.test", "null", "http://testserver.evil.test", "http://testserver:9999"):
            for path, body in (("/api/index", {"url": "https://exemplo.pt/"}), ("/api/github/index", {"q": "x"})):
                reply = self.client.post(path, json=body, headers={"origin": origin})
                self.assertEqual(reply.status_code, 403, (origin, path))
                self.assertIn("veio de outro sítio", reply.json()["detail"])
                self.assertEqual(reply.json()["type"], "/problems/forbidden-origin")
        self.assertEqual(self.gateway.indexed, [])

    def test_a_body_over_the_limit_is_refused_with_413(self) -> None:
        """S-NFR-07: a declared body bigger than ``MAX_BODY_BYTES`` is a 413 problem and carries the headers."""
        reply = self.client.post("/api/index", content=b"x" * 70000, headers={"content-type": "application/json"})
        self.assertEqual(reply.status_code, 413)
        self.assertEqual(reply.json()["type"], "/problems/payload-too-large")
        self.assertIn("content-security-policy", reply.headers)
        self.assertEqual(self.gateway.indexed, [])

    def test_the_sites_own_pages_and_other_clients_are_allowed(self) -> None:
        """S-NFR-06: the same origin and a client with no ``Origin`` (curl, tests) go through; reads are open."""
        url = {"url": "https://exemplo.pt/"}
        self.assertEqual(
            self.client.post("/api/index", json=url, headers={"origin": "http://testserver"}).status_code, 202
        )
        self.assertEqual(self.client.post("/api/index", json={"url": "https://outro.pt/"}).status_code, 202)
        self.assertEqual(self.client.get("/api/search?q=x", headers={"origin": "http://evil.test"}).status_code, 200)

    def test_the_session_cookie_is_secure_over_https(self) -> None:
        """S-NFR-05: the cookie of the sign-in is ``Secure`` on https, ``HttpOnly`` and ``SameSite`` always."""
        secure = TestClient(self.app, base_url="https://testserver", raise_server_exceptions=False)
        cookie = secure.get("/auth/github/login", follow_redirects=False).headers["set-cookie"].lower()
        for part in ("secure", "httponly", "samesite=lax"):
            self.assertIn(part, cookie)

    def test_an_unexpected_error_is_a_page_without_a_traceback(self) -> None:
        """N-NFR-03: a bug in a piece is a 500 with a clear message (JSON for the API), logged once with the cause."""

        class Broken(web_helpers.FakeGateway):
            """A Gateway whose Search has a bug."""

            def Search(
                self, request: googol_pb2.SearchRequest, timeout: float | None = None
            ) -> googol_pb2.SearchResponse:  # noqa: N802
                """Fail with something nobody expected."""
                raise ValueError("secret internal detail")

        web_helpers.use_fake_gateway(self.app, Broken())
        with self.assertLogs("web.app", level="ERROR") as logged:
            reply = self.client.get("/api/search?q=x")
        self.assertEqual(reply.status_code, 500)
        self.assertIn("Erro interno do servidor", reply.json()["detail"])
        self.assertNotIn("secret internal detail", reply.text)
        self.assertNotIn("Traceback", reply.text)
        self.assertEqual(len(logged.records), 1)
        self.assertEqual(reply.headers["x-content-type-options"], "nosniff")

    def test_normal_use_and_normal_failures_log_no_errors(self) -> None:
        """N-NFR-02: searching, indexing, bad input, a refused origin and a Gateway that is down log no ERROR."""
        with self.assertNoLogs(level="ERROR"):
            self.client.get("/api/search?q=x")
            self.client.get("/api/search?q=")
            self.client.post("/api/index", json={"url": "https://exemplo.pt/"})
            self.client.post("/api/index", json={"url": "ftp://x"})
            self.client.post("/api/index", json={"url": "https://x.pt/"}, headers={"origin": "http://evil.test"})
            self.gateway.failure = grpc.StatusCode.UNAVAILABLE
            self.client.post("/api/index", json={"url": "https://outro.pt/"})
            self.client.get("/nao-existe")


class NoBackendTest(unittest.TestCase):
    """N-NFR-10: the site starts and answers clearly with no Gateway at all."""

    def test_pages_work_and_the_api_says_it_is_unavailable(self) -> None:
        """With ``GATEWAYS`` pointing nowhere: pages are 200, data calls are 503 (not 500) and the server stays up."""
        with tempfile.TemporaryDirectory() as directory:
            config = web_helpers.write_config(directory, {"GATEWAYS": "localhost:1", "GATEWAY_ROUNDS": "1"})
            app: FastAPI
            app, client = web_helpers.make_client(config)
            for page in ("/", "/search", "/stats", "/inlinks", "/healthz"):
                self.assertEqual(client.get(page).status_code, 200, page)
            self.assertEqual(client.get("/api/search?q=x").status_code, 503)
            self.assertEqual(client.post("/api/index", json={"url": "https://exemplo.pt/"}).status_code, 503)
            self.assertEqual(client.get("/api/inlinks?url=https://exemplo.pt/").status_code, 503)
            self.assertEqual(client.get("/healthz").status_code, 200)


if __name__ == "__main__":
    unittest.main()
