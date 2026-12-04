"""Tests of RestClient, OAuthClient and SessionStore (spec 04, the generic layer): REST over HTTP, OAuth 2.0, sessions."""

import json
import unittest

from fake_rest import FakeRest, Reply

from web.common.oauth.oauth_client import OAuthClient
from web.common.oauth.oauth_error import OAuthError
from web.common.rest.rest_client import RestClient
from web.common.rest.rest_error import RestError
from web.common.session.session_store import SessionStore


class RestClientTest(unittest.TestCase):
    """RNF-REST-01 and RNF-REST-02: the HTTP client written with the standard library."""

    def setUp(self) -> None:
        """Start a fake server and a client."""
        self.server = FakeRest()
        self.rest = RestClient(1.0)

    def tearDown(self) -> None:
        """Stop the server."""
        self.server.stop()

    def test_get_with_parameters_and_headers(self) -> None:
        """R-GH-04: the query is encoded, the headers arrive, the JSON is read."""
        self.server.script("GET", "/search", Reply(200, {"ok": True}))
        answer = self.rest.request("GET", self.server.base + "/search", headers={"X-Test": "1"}, params={"q": "a b&c"})
        self.assertEqual((answer.status, answer.json()), (200, {"ok": True}))
        call = self.server.calls[0]
        self.assertEqual(call.query, {"q": ["a b&c"]})
        self.assertEqual(call.headers["x-test"], "1")

    def test_post_json_and_form(self) -> None:
        """R-AI-01 and R-GH-03: a JSON body and a form body get the right content type and content."""
        self.server.script("POST", "/p", Reply(200, "{}"))
        self.rest.request("POST", self.server.base + "/p", json_body={"a": 1})
        self.rest.request("POST", self.server.base + "/p", form={"code": "x y"})
        first, second = self.server.calls
        self.assertEqual(first.headers["content-type"], "application/json")
        self.assertEqual(json.loads(first.body), {"a": 1})
        self.assertEqual(second.headers["content-type"], "application/x-www-form-urlencoded")
        self.assertEqual(second.body, "code=x+y")

    def test_error_statuses_are_answers_not_exceptions(self) -> None:
        """R-GH-08: 401, 404, 429 and 500 come back as answers (the caller decides), with the headers."""
        for status in (401, 404, 429, 500):
            self.server.script("GET", "/e", Reply(status, "no", {"X-RateLimit-Remaining": "0"}))
            answer = self.rest.request("GET", self.server.base + "/e")
            self.assertEqual(answer.status, status)
            self.assertEqual(answer.headers["x-ratelimit-remaining"], "0")

    def test_redirects_are_not_followed(self) -> None:
        """S-NFR-09: a redirect is returned as it is, so an ``Authorization`` header never goes to another host."""
        self.server.script("GET", "/r", Reply(302, "", {"Location": "http://other.test/"}))
        answer = self.rest.request("GET", self.server.base + "/r", headers={"Authorization": "Bearer t"})
        self.assertEqual((answer.status, answer.headers["location"]), (302, "http://other.test/"))

    def test_no_answer_is_a_rest_error(self) -> None:
        """R-GH-08 and R-AI-06: a timeout, a closed port and a non-http address raise RestError."""
        self.server.script("GET", "/slow", Reply(200, "late", delay=1.5))
        with self.assertRaises(RestError):
            RestClient(0.3).request("GET", self.server.base + "/slow")
        with self.assertRaises(RestError):
            self.rest.request("GET", "http://localhost:1/")
        for url in ("file:///etc/passwd", "ftp://x/", "javascript:alert(1)"):
            with self.assertRaises(RestError):
                self.rest.request("GET", url)

    def test_the_answer_size_is_limited(self) -> None:
        """RNF-REST-02: a huge answer is cut at ``max_bytes``."""
        self.server.script("GET", "/big", Reply(200, "x" * 5000))
        answer = RestClient(1.0, max_bytes=100).request("GET", self.server.base + "/big")
        self.assertEqual(len(answer.text), 100)


class OAuthClientTest(unittest.TestCase):
    """RF-GH-02: the OAuth 2.0 authorization code flow."""

    def setUp(self) -> None:
        """Start the fake provider and a client for it."""
        self.server = FakeRest()
        self.oauth = OAuthClient(
            RestClient(1.0),
            "the-id",
            "the-secret",
            self.server.base + "/authorize",
            self.server.base + "/token",
            "http://localhost:8000/auth/github/callback",
        )

    def tearDown(self) -> None:
        """Stop the server."""
        self.server.stop()

    def test_authorize_url_has_what_the_provider_needs(self) -> None:
        """R-GH-01: client id, redirect address, state, response type; ``scope`` only when there is one."""
        url = self.oauth.authorize_url("abc123")
        self.assertTrue(url.startswith(self.server.base + "/authorize?"))
        for part in (
            "client_id=the-id",
            "state=abc123",
            "response_type=code",
            "redirect_uri=http%3A%2F%2Flocalhost%3A8000",
        ):
            self.assertIn(part, url)
        self.assertNotIn("scope", url)
        self.assertIn("scope=read%3Auser", self.oauth.authorize_url("s", "read:user"))
        self.assertNotIn("the-secret", url)

    def test_the_code_is_traded_for_a_token(self) -> None:
        """R-GH-03: a POST with the id, the secret, the code and the redirect address; the token is returned."""
        self.server.script("POST", "/token", Reply(200, {"access_token": "gho_abc", "token_type": "bearer"}))
        self.assertEqual(self.oauth.exchange_code("the-code"), "gho_abc")
        call = self.server.calls[0]
        self.assertEqual(call.headers["accept"], "application/json")
        for part in ("client_id=the-id", "client_secret=the-secret", "code=the-code", "grant_type=authorization_code"):
            self.assertIn(part, call.body)

    def test_a_bad_exchange_is_an_oauth_error(self) -> None:
        """R-GH-02: an error status, a provider error, a body without token or not JSON, and no answer all fail."""
        bad = [
            Reply(500, "boom"),
            Reply(200, {"error": "bad_verification_code"}),
            Reply(200, {"token_type": "bearer"}),
            Reply(200, {"access_token": ""}),
            Reply(200, "not json"),
            Reply(200, "[1]"),
        ]
        for reply in bad:
            self.server.script("POST", "/token", reply)
            with self.assertRaises(OAuthError):
                self.oauth.exchange_code("c")
        self.server.stop()
        with self.assertRaises(OAuthError):
            self.oauth.exchange_code("c")


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        """Start at 1000 s."""
        self.now = 1000.0

    def __call__(self) -> float:
        """Return the seconds now."""
        return self.now


class SessionStoreTest(unittest.TestCase):
    """RF-GH-03 and RNF-REST-03: sessions that expire and do not grow without limit."""

    def test_a_session_keeps_its_data_and_expires(self) -> None:
        """A session lives ``ttl`` seconds after its last use; each use renews it."""
        clock = FakeClock()
        store = SessionStore(10, 5, clock)
        session_id = store.create()
        data = store.get(session_id)
        assert data is not None
        data["token"] = "t"
        clock.now += 9
        self.assertEqual(store.get(session_id), {"token": "t"})  # used: renewed
        clock.now += 9
        self.assertEqual(store.get(session_id), {"token": "t"})
        clock.now += 11
        self.assertIsNone(store.get(session_id))
        self.assertEqual(store.count(), 0)

    def test_unknown_and_missing_ids(self) -> None:
        """No id, or an id nobody gave, is no session."""
        store = SessionStore(10, 5)
        self.assertIsNone(store.get(None))
        self.assertIsNone(store.get("nope"))

    def test_ids_are_long_and_different(self) -> None:
        """An id cannot be guessed: 43 random characters, never repeated."""
        store = SessionStore(10, 100)
        ids = {store.create() for _ in range(50)}
        self.assertEqual(len(ids), 50)
        self.assertTrue(all(len(session_id) >= 40 for session_id in ids))

    def test_the_least_recently_used_goes_first(self) -> None:
        """Past ``max_sessions`` the one not used for longest is dropped."""
        store = SessionStore(100, 2)
        first, second = store.create(), store.create()
        store.get(first)
        third = store.create()
        self.assertIsNotNone(store.get(first))
        self.assertIsNone(store.get(second))
        self.assertIsNotNone(store.get(third))

    def test_delete(self) -> None:
        """A deleted session is gone."""
        store = SessionStore(10, 5)
        session_id = store.create()
        store.delete(session_id)
        self.assertIsNone(store.get(session_id))


if __name__ == "__main__":
    unittest.main()
