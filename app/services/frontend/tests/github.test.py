"""Tests of the GitHub integration (spec 04): the file search and the OAuth 2.0 sign-in, against a fake GitHub."""

import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import grpc
import web_helpers
from fake_rest import FakeRest, Reply
from fastapi.testclient import TestClient

from web.common.rest.rest_client import RestClient
from web.components.github_files import GithubFiles
from web.types.api_error import ApiError
from web.types.github_settings import GithubSettings

#: The static files of the site (what the browser downloads).
STATIC = Path(__file__).parent.parent / "src" / "web" / "static"

#: The token the fake GitHub hands out. It must never reach the browser.
TOKEN = "gho_secret_token"


def items(count: int) -> dict[str, object]:
    """Return a GitHub code search answer with ``count`` files."""
    found = []
    for number in range(count):
        found.append({"name": "f%d.txt" % number, "html_url": "https://github.com/o/r/blob/sha/f%d.txt" % number})
    return {"total_count": count, "items": found}


def settings_for(server: FakeRest, files: int = 5) -> GithubSettings:
    """Return GitHub settings that point at a fake server."""
    return GithubSettings(
        client_id="the-id",
        client_secret="s3cret",
        redirect_uri="http://localhost:8000/auth/github/callback",
        authorize_url=server.base + "/authorize",
        token_url=server.base + "/token",
        api_url=server.base,
        web_url="https://github.com",
        api_version="2026-03-10",
        files=files,
        timeout=1.0,
    )


class GithubFilesTest(unittest.TestCase):
    """RF-GH-03 and RF-GH-04: the file search on GitHub's REST API."""

    def setUp(self) -> None:
        """Start the fake GitHub."""
        self.server = FakeRest()
        self.files = GithubFiles(RestClient(1.0), settings_for(self.server))

    def tearDown(self) -> None:
        """Stop it."""
        self.server.stop()

    def search(self) -> list[str]:
        """Search for ``universidade coimbra`` with a token."""
        return self.files.search(TOKEN, "universidade coimbra")

    def error_of(self) -> ApiError:
        """Run the search, which must fail, and return the error."""
        with self.assertRaises(ApiError) as raised:
            self.search()
        return raised.exception

    def test_the_request_has_everything_github_asks_for(self) -> None:
        """R-GH-04: path, bearer token, accept, API version, and the terms encoded in the query."""
        self.server.script("GET", "/search/code", Reply(200, items(1)))
        self.search()
        call = self.server.calls[0]
        self.assertEqual(call.headers["authorization"], "Bearer " + TOKEN)
        self.assertEqual(call.headers["accept"], "application/vnd.github+json")
        self.assertEqual(call.headers["x-github-api-version"], "2026-03-10")
        self.assertEqual(call.query["q"], ["universidade coimbra"])

    def test_every_file_is_a_candidate_and_they_are_page_addresses(self) -> None:
        """R-GH-05: every item is a candidate (the controller stops at 5 new); each address is the file's page (HTML)."""
        for count, expected in ((30, 30), (3, 3), (0, 0)):
            self.server.script("GET", "/search/code", Reply(200, items(count)))
            self.assertEqual(len(self.search()), expected, count)
        self.server.script("GET", "/search/code", Reply(200, items(2)))
        self.assertEqual(
            self.search(), ["https://github.com/o/r/blob/sha/f0.txt", "https://github.com/o/r/blob/sha/f1.txt"]
        )

    def test_items_that_are_not_github_files_are_skipped(self) -> None:
        """R-GH-06: an address that is not a GitHub file page is dropped; the others stay; repeats count once."""
        answer = {
            "items": [
                {"html_url": "javascript:alert(1)"},
                {"html_url": "https://evil.test/o/r/blob/sha/x"},
                {"html_url": "https://github.com/o/r/tree/main/dir"},
                {"nothing": 1},
                "text",
                {"html_url": "https://github.com/o/r/blob/sha/a.txt"},
                {"html_url": "https://github.com/o/r/blob/sha/a.txt"},
            ]
        }
        self.server.script("GET", "/search/code", Reply(200, answer))
        self.assertEqual(self.search(), ["https://github.com/o/r/blob/sha/a.txt"])

    def test_every_github_error_has_its_own_answer(self) -> None:
        """R-GH-08: 401 sign in again, 403 with no calls left and 429 a limit, 422 bad terms, 5xx or timeout unavailable."""
        cases = [
            (Reply(401, "{}"), 401, "github_login_required"),
            (Reply(403, "{}", {"X-RateLimit-Remaining": "0"}), 429, "github_rate_limited"),
            (Reply(429, "{}"), 429, "github_rate_limited"),
            (Reply(403, "{}"), 502, "github_unavailable"),
            (Reply(422, "{}"), 400, "github_bad_query"),
            (Reply(500, "{}"), 502, "github_unavailable"),
            (Reply(200, "not json"), 502, "github_unavailable"),
            (Reply(200, {"items": "x"}), 502, "github_unavailable"),
        ]
        for reply, status, code in cases:
            self.server.script("GET", "/search/code", reply)
            error = self.error_of()
            self.assertEqual((error.status, error.code), (status, code), (reply.status, reply.body))
        self.server.stop()
        error = self.error_of()
        self.assertEqual((error.status, error.code), (502, "github_unavailable"))


class FakeGithubSite(unittest.TestCase):
    """What the tests of the sign-in have in common: the application on a fake GitHub and a fake Gateway."""

    def build(self, enabled: bool = True) -> None:
        """Start the fake GitHub and build the application on it."""
        self.server = FakeRest()
        self.directory = tempfile.TemporaryDirectory()
        overrides = {
            "GATEWAYS": "g1",
            "GATEWAY_ROUNDS": "1",
            "GITHUB_AUTH_URL": self.server.base + "/authorize",
            "GITHUB_TOKEN_URL": self.server.base + "/token",
            "GITHUB_API_URL": self.server.base,
            "GITHUB_WEB_URL": "https://github.com",
        }
        if enabled:
            overrides["GITHUB_CLIENT_ID"] = "the-id"
            overrides["GITHUB_CLIENT_SECRET"] = "s3cret"
        config = web_helpers.write_config(self.directory.name, overrides)
        self.app, self.client = web_helpers.make_client(config)
        self.gateway = web_helpers.FakeGateway()
        web_helpers.use_fake_gateway(self.app, self.gateway)

    def tearDown(self) -> None:
        """Stop the fake GitHub and remove the folder."""
        self.server.stop()
        self.directory.cleanup()

    def sign_in(self, client: TestClient | None = None, next_path: str = "/search?q=x") -> str:
        """Do the two steps of the flow and return where the callback sent the browser."""
        used = client if client is not None else self.client
        start = used.get("/auth/github/login", params={"next": next_path}, follow_redirects=False)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        self.server.script("POST", "/token", Reply(200, {"access_token": TOKEN, "token_type": "bearer"}))
        back = used.get("/auth/github/callback", params={"code": "the-code", "state": state}, follow_redirects=False)
        return str(back.headers["location"])


class SignInTest(FakeGithubSite):
    """RF-GH-02: the sign-in with OAuth 2.0 as the browser sees it."""

    def setUp(self) -> None:
        """Build the application with the integration on."""
        self.build()

    def test_login_sends_the_browser_to_github(self) -> None:
        """R-GH-01: a redirect to GitHub with the id, a random state and the callback; the cookie is HttpOnly."""
        reply = self.client.get("/auth/github/login", follow_redirects=False)
        self.assertEqual(reply.status_code, 302)
        target = urlsplit(reply.headers["location"])
        query = parse_qs(target.query)
        self.assertEqual(target.path, "/authorize")
        self.assertEqual(query["client_id"], ["the-id"])
        self.assertGreaterEqual(len(query["state"][0]), 20)
        cookie = reply.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        self.assertNotIn("s3cret", reply.headers["location"])

    def test_two_logins_use_different_states(self) -> None:
        """R-GH-01: the state is random for each sign-in."""
        states = set()
        for _ in range(2):
            fresh = TestClient(self.app, raise_server_exceptions=False)
            location = fresh.get("/auth/github/login", follow_redirects=False).headers["location"]
            states.add(parse_qs(urlsplit(location).query)["state"][0])
        self.assertEqual(len(states), 2)

    def test_a_wrong_or_missing_state_is_refused(self) -> None:
        """R-GH-02: the code is not traded; the answer is the site's error page with status 400."""
        self.client.get("/auth/github/login", follow_redirects=False)
        wrong = self.client.get("/auth/github/callback", params={"code": "c", "state": "wrong"}, follow_redirects=False)
        self.assertEqual(wrong.status_code, 400)
        stranger = TestClient(self.app, raise_server_exceptions=False)
        none = stranger.get("/auth/github/callback", params={"code": "c", "state": "x"}, follow_redirects=False)
        self.assertEqual(none.status_code, 400)
        self.assertEqual(self.server.calls_to("/token"), [])

    def test_the_code_becomes_a_token_that_stays_on_the_server(self) -> None:
        """R-GH-03: the browser is sent back with ``github=ready`` and sees no token anywhere."""
        location = self.sign_in()
        self.assertEqual(location, "/search?q=x&github=ready")
        self.assertIn("code=the-code", self.server.calls_to("/token")[0].body)
        session = self.client.get("/api/github/session")
        self.assertEqual(session.json(), {"enabled": True, "authenticated": True})
        for cookie in self.client.cookies.jar:
            self.assertNotIn(TOKEN, cookie.value or "")
        self.assertNotIn(TOKEN, session.text)

    def test_a_denied_or_failed_sign_in_comes_back_with_a_notice(self) -> None:
        """A refused access, and a token call that fails, return to the page with ``github=denied`` or ``error``."""
        start = self.client.get("/auth/github/login", params={"next": "/search?q=x"}, follow_redirects=False)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        denied = self.client.get(
            "/auth/github/callback", params={"error": "access_denied", "state": state}, follow_redirects=False
        )
        self.assertEqual(denied.headers["location"], "/search?q=x&github=denied")
        start = self.client.get("/auth/github/login", params={"next": "/search?q=x"}, follow_redirects=False)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        self.server.script("POST", "/token", Reply(500, "boom"))
        failed = self.client.get("/auth/github/callback", params={"code": "c", "state": state}, follow_redirects=False)
        self.assertEqual(failed.headers["location"], "/search?q=x&github=error")

    def test_the_way_back_cannot_leave_the_site(self) -> None:
        """S-NFR-06: ``next`` is only a path of this site; ``//evil.test`` and full addresses become ``/search``."""
        for evil in ("//evil.test/x", "https://evil.test/", "/\\\\evil.test", "javascript:alert(1)"):
            fresh = TestClient(self.app, raise_server_exceptions=False)
            location = self.sign_in(fresh, evil)
            self.assertEqual(location, "/search?github=ready", evil)

    def test_a_state_works_once(self) -> None:
        """R-GH-02: repeating the callback with the same state is refused."""
        start = self.client.get("/auth/github/login", follow_redirects=False)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        self.server.script("POST", "/token", Reply(200, {"access_token": TOKEN}))
        first = self.client.get("/auth/github/callback", params={"code": "c", "state": state}, follow_redirects=False)
        again = self.client.get("/auth/github/callback", params={"code": "c", "state": state}, follow_redirects=False)
        self.assertEqual((first.status_code, again.status_code), (302, 400))


class IndexFilesTest(FakeGithubSite):
    """RF-GH-05 to RF-GH-09: indexing the files GitHub finds."""

    def setUp(self) -> None:
        """Build the application with the integration on and a GitHub that finds 7 files."""
        self.build()
        self.server.script("GET", "/search/code", Reply(200, items(7)))

    def index(self, query: str = "universidade coimbra") -> tuple[int, dict[str, object]]:
        """Ask to index the files for a query; return the status and the JSON (on an error, a problem)."""
        reply = self.client.post("/api/github/index", json={"q": query})
        body: dict[str, object] = reply.json()
        return reply.status_code, body

    def test_it_needs_a_signed_in_user(self) -> None:
        """R-GH-07: without a session the answer is 401 and GitHub is not called."""
        status, body = self.index()
        self.assertEqual(status, 401)
        self.assertIn("iniciar sessão no GitHub", str(body["detail"]))
        self.assertEqual(body["type"], "/problems/github-login-required")
        self.assertEqual(self.server.calls_to("/search/code"), [])

    def test_every_401_says_how_to_authenticate(self) -> None:
        """R-GH-07: RFC 9110 says a 401 MUST carry ``WWW-Authenticate``: with no session and with a token GitHub refuses."""
        reply = self.client.post("/api/github/index", json={"q": "x"})
        self.assertEqual(reply.status_code, 401)
        self.assertTrue(reply.headers["www-authenticate"].startswith("GitHub-OAuth"))
        self.sign_in()
        self.server.script("GET", "/search/code", Reply(401, "{}"))
        refused = self.client.post("/api/github/index", json={"q": "x"})
        self.assertEqual(refused.status_code, 401)
        self.assertTrue(refused.headers["www-authenticate"].startswith("GitHub-OAuth"))

    def test_five_files_are_sent_to_be_indexed(self) -> None:
        """R-GH-05 and I-GH-01: the first 5 page addresses go to the Gateway; the answer says what happened."""
        self.sign_in()
        status, body = self.index()
        self.assertEqual(status, 200)
        expected = ["https://github.com/o/r/blob/sha/f%d.txt" % number for number in range(5)]
        self.assertEqual(self.gateway.indexed, expected)
        self.assertEqual((body["queued"], body["already_known"], body["failed"]), (5, 0, 0))
        self.assertEqual([entry["status"] for entry in body["files"]], ["queued"] * 5)  # type: ignore[attr-defined]
        call = self.server.calls_to("/search/code")[0]
        self.assertEqual(call.headers["authorization"], "Bearer " + TOKEN)

    def test_known_files_are_counted_not_failed(self) -> None:
        """I-GH-02: files the Gateway already knows are counted, not failed, and five new ones are still queued."""
        self.sign_in()
        self.gateway.known = {"https://github.com/o/r/blob/sha/f1.txt", "https://github.com/o/r/blob/sha/f3.txt"}
        status, body = self.index()
        self.assertEqual(status, 200)
        self.assertEqual((body["queued"], body["already_known"], body["failed"]), (5, 2, 0))

    def test_no_files_is_not_an_error(self) -> None:
        """R-GH-05: GitHub finding nothing is an answer with an empty list."""
        self.sign_in()
        self.server.script("GET", "/search/code", Reply(200, items(0)))
        status, body = self.index()
        self.assertEqual((status, body["files"], body["queued"]), (200, [], 0))
        self.assertEqual(self.gateway.indexed, [])

    def test_a_refused_token_signs_the_user_out(self) -> None:
        """R-GH-09: GitHub's 401 clears the token: the next call asks to sign in again, and so does the session."""
        self.sign_in()
        self.server.script("GET", "/search/code", Reply(401, "{}"))
        status, body = self.index()
        self.assertEqual(status, 401)
        self.assertIn("iniciar sessão", str(body["detail"]))
        self.assertFalse(self.client.get("/api/github/session").json()["authenticated"])

    def test_rate_limit_and_unavailable(self) -> None:
        """R-GH-08: 429 is shown as a limit, a 500 as GitHub unavailable; neither is a server error of ours."""
        self.sign_in()
        self.server.script("GET", "/search/code", Reply(429, "{}"))
        self.assertEqual(self.index()[0], 429)
        self.server.script("GET", "/search/code", Reply(500, "{}"))
        self.assertEqual(self.index()[0], 502)

    def test_a_gateway_that_is_down_stops_after_the_first_file(self) -> None:
        """RF-GH-06: with no Gateway the answer is 503 at once, not one failure per file."""
        self.sign_in()
        self.gateway.failure = grpc.StatusCode.UNAVAILABLE
        status, body = self.index()
        self.assertEqual(status, 503)
        self.assertIn("Nenhuma Gateway", str(body["detail"]))
        self.assertEqual(len(self.gateway.indexed), 1)

    def test_the_query_is_checked(self) -> None:
        """RF-GH-05: an empty or too long query is a 400 and GitHub is not called."""
        self.sign_in()
        self.assertEqual(self.index("   ")[0], 400)
        self.assertEqual(self.index("a" * 201)[0], 400)
        self.assertEqual(self.server.calls_to("/search/code"), [])

    def test_a_post_that_is_not_json_is_refused(self) -> None:
        """S-NFR-06: a form post (what another site could send) is not accepted; only JSON is."""
        self.sign_in()
        reply = self.client.post("/api/github/index", data={"q": "x"})
        self.assertEqual(reply.status_code, 415)
        self.assertIn("application/json", reply.json()["detail"])
        self.assertEqual(self.server.calls_to("/search/code"), [])


class DisabledTest(FakeGithubSite):
    """RF-GH-07: the integration is off until the application's id and secret are set."""

    def test_it_says_it_is_off_and_does_nothing(self) -> None:
        """No id and secret: the session says disabled, login comes back with a notice, index is 503."""
        self.build(enabled=False)
        self.assertEqual(
            self.client.get("/api/github/session").json(),
            {"enabled": False, "authenticated": False},
        )
        reply = self.client.get("/auth/github/login", params={"next": "/search?q=x"}, follow_redirects=False)
        self.assertEqual(reply.headers["location"], "/search?q=x&github=disabled")
        status = self.client.post("/api/github/index", json={"q": "x"}).status_code
        self.assertEqual(status, 503)


class SecretsTest(FakeGithubSite):
    """R-GH-10: nothing secret reaches the browser."""

    def test_no_secret_in_the_files_or_pages_the_browser_gets(self) -> None:
        """The client secret and the token are in no static file, no page and no answer of the API."""
        self.build()
        self.sign_in()
        texts = [path.read_text(encoding="utf-8") for path in STATIC.rglob("*") if path.is_file()]
        for page in ("/", "/search", "/stats", "/api/github/session"):
            texts.append(self.client.get(page).text)
        for text in texts:
            self.assertNotIn("s3cret", text)
            self.assertNotIn(TOKEN, text)
            self.assertNotIn("client_secret", text)


if __name__ == "__main__":
    unittest.main()
