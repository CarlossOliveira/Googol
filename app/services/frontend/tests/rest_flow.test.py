"""Integration tests of the REST integrations (spec 04): a fake GitHub and a fake AI in front of the real system."""

import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

import web_helpers
from fake_rest import FakeRest, Reply
from fastapi.testclient import TestClient
from stack import Page, Stack

#: The token the fake GitHub hands out.
TOKEN = "gho_flow_token"


def github_items(count: int, site: str) -> dict[str, object]:
    """Return a GitHub code search answer with ``count`` files of the repository ``o/r``, on the GitHub at ``site``."""
    found = []
    for number in range(count):
        found.append({"html_url": "%s/o/r/blob/sha/f%d.txt" % (site, number)})
    return {"total_count": count, "items": found}


class RestFlowTest(unittest.TestCase):
    """RF-GH-05 and RF-AI-03 against the real Barrels, Gateway and Downloader."""

    def setUp(self) -> None:
        """Start the system, a fake GitHub and a fake AI, and a Web server on them."""
        self.stack = Stack()
        self.github = FakeRest()
        self.ai = FakeRest()
        # the file pages of GitHub are HTML, so the Downloader indexes them: the local server plays GitHub's site
        pages: dict[str, Page] = {}
        for number in range(7):
            pages["/o/r/blob/sha/f%d.txt" % number] = ("gitword gitfile%d" % number, [])
        pages["/ai"] = ("alfa gama", [])
        self.stack.serve(pages)
        self.directory = tempfile.TemporaryDirectory()
        config = web_helpers.write_config(
            self.directory.name,
            {
                "GATEWAYS": self.stack.gateway_address,
                "GATEWAY_ROUNDS": "1",
                "GITHUB_CLIENT_ID": "the-id",
                "GITHUB_CLIENT_SECRET": "s3cret",
                "GITHUB_AUTH_URL": self.github.base + "/authorize",
                "GITHUB_TOKEN_URL": self.github.base + "/token",
                "GITHUB_API_URL": self.github.base,
                "GITHUB_WEB_URL": self.stack.base,
                "AI_ENABLED": "true",
                "AI_API_URL": self.ai.base + "/v1/chat/completions",
                "AI_API_KEY": "sk-test",
            },
        )
        self.app, self.client = web_helpers.make_client(config)
        self.github.script("GET", "/search/code", Reply(200, github_items(7, self.stack.base)))
        self.github.script("POST", "/token", Reply(200, {"access_token": TOKEN}))

    def tearDown(self) -> None:
        """Stop everything."""
        self.app.state.hub.stop()
        self.stack.stop()
        self.github.stop()
        self.ai.stop()
        self.directory.cleanup()

    def sign_in(self, client: TestClient) -> None:
        """Do the sign-in with OAuth 2.0 against the fake GitHub."""
        start = client.get("/auth/github/login", follow_redirects=False)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        back = client.get("/auth/github/callback", params={"code": "c", "state": state}, follow_redirects=False)
        self.assertEqual(back.status_code, 302)

    def test_files_found_on_github_become_searchable(self) -> None:
        """I-GH-01: five of the seven files are indexed, and a search for a word they share finds them."""
        self.sign_in(self.client)
        reply = self.client.post("/api/github/index", json={"q": "gitword"})
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["queued"], 5)
        self.assertTrue(self.stack.wait_for("gitword", 5))
        expected = sorted(self.stack.base + "/o/r/blob/sha/f%d.txt" % number for number in range(5))
        self.assertEqual(sorted(self.stack.search("gitword")), expected)
        self.assertEqual(len(self.client.get("/api/search", params={"q": "gitword"}).json()["results"]), 5)

    def test_asking_again_queues_only_new_files(self) -> None:
        """I-GH-02: the same request again counts the five as already known and queues the two that are left."""
        self.sign_in(self.client)
        self.assertEqual(self.client.post("/api/github/index", json={"q": "gitword"}).json()["queued"], 5)
        again = self.client.post("/api/github/index", json={"q": "gitword"}).json()
        self.assertEqual((again["queued"], again["already_known"], again["failed"]), (2, 5, 0))

    def test_the_analysis_reads_what_the_system_found(self) -> None:
        """I-AI-01: the AI is asked about the real results of a search, and its text comes back."""
        self.ai.script(
            "POST",
            "/v1/chat/completions",
            Reply(200, {"choices": [{"message": {"content": "Resumo dos resultados."}}]}),
        )
        status = self.client.post("/api/index", json={"url": self.stack.base + "/ai"}).status_code
        self.assertEqual(status, 202)
        self.assertTrue(self.stack.wait_for("alfa", 1))
        reply = self.client.get("/api/analysis", params={"q": "alfa gama"})
        self.assertEqual(
            reply.json(),
            {"query": "alfa gama", "text": "Resumo dos resultados.", "empty": False, "enabled": True},
        )
        self.assertIn("alfa gama", self.ai.calls_to("/v1/chat/completions")[0].body)
        nothing = self.client.get("/api/analysis", params={"q": "zzzxyzzz"})
        self.assertEqual(nothing.json()["empty"], True)


if __name__ == "__main__":
    unittest.main()
