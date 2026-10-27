"""Tests of Publisher: the two-step reliable multicast of a page to every Barrel of the pool (ACKs, then commit)."""

import unittest

import grpc


import helpers
from services.downloader.components.publisher import Publisher


class RecordingBarrel:
    """A BarrelStub that records what it receives in a list shared by all barrels, and can refuse.

    Attributes:
        name (str): Who it is, in the events.
        events (list[tuple[str, str]]): (step, barrel name) in the order they happened, shared.
        fail_index (grpc.StatusCode | None): If set, IndexPage fails with it.
        fail_commit (grpc.StatusCode | None): If set, Commit fails with it.
        requests (list[googol_pb2.Page]): The pages received by IndexPage.
    """

    def __init__(self, name, events):
        """Start working.

        Args:
            name (str): Who it is.
            events (list[tuple[str, str]]): Where to record.
        """
        self.name = name
        self.events = events
        self.fail_index = None
        self.fail_commit = None
        self.requests = []

    def IndexPage(self, request, timeout=None):
        """Step 1: record it, or fail.

        Args:
            request (googol_pb2.Page): The page.
            timeout (float | None): Ignored.
        """
        self.events.append(("index", self.name))
        if self.fail_index is not None:
            raise helpers.FakeRpcError(self.fail_index)
        self.requests.append(request)

    def Commit(self, request, timeout=None):
        """Step 2: record it, or fail.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            timeout (float | None): Ignored.
        """
        self.events.append(("commit", self.name))
        if self.fail_commit is not None:
            raise helpers.FakeRpcError(self.fail_commit)


class PublisherTest(unittest.TestCase):
    """Publisher.deliver is True only when every Barrel acked and committed."""

    def setUp(self):
        """Two recording Barrels and a Publisher whose pool is both."""
        self.events = []
        self.a = RecordingBarrel("a", self.events)
        self.b = RecordingBarrel("b", self.events)
        self.addresses = ["a:1", "b:2"]
        self.publisher = Publisher(self.pool, 1)
        self.publisher.stubs = helpers.FakeStubs({"a:1": self.a, "b:2": self.b})

    def pool(self):
        """Return the pool right now (the test changes it, like the config file).

        Returns:
            list[str]: The Barrels to deliver to.
        """
        return list(self.addresses)

    def test_commit_only_after_every_ack(self):
        """All IndexPage first, and only then all Commit."""
        self.assertTrue(self.publisher.deliver(helpers.PAGE))
        self.assertEqual(self.events, [("index", "a"), ("index", "b"), ("commit", "a"), ("commit", "b")])

    def test_missing_ack_means_no_commit_anywhere(self):
        """If one Barrel does not ack, no Barrel is told to commit."""
        self.b.fail_index = grpc.StatusCode.UNAVAILABLE
        self.assertFalse(self.publisher.deliver(helpers.PAGE))
        self.assertNotIn("commit", [step for step, _ in self.events])

    def test_barrel_answering_with_an_error_is_no_ack(self):
        """An error from a Barrel (not only silence) is not an ACK."""
        self.a.fail_index = grpc.StatusCode.INTERNAL
        self.assertFalse(self.publisher.deliver(helpers.PAGE))

    def test_failed_commit_is_reported(self):
        """A commit that fails makes the delivery False, so the worker keeps the page and retries."""
        self.b.fail_commit = grpc.StatusCode.UNAVAILABLE
        self.assertFalse(self.publisher.deliver(helpers.PAGE))

    def test_empty_pool_delivers_to_nobody(self):
        """With zero Barrels nothing is delivered and nothing is called."""
        self.addresses = []
        self.assertFalse(self.publisher.deliver(helpers.PAGE))
        self.assertEqual(self.events, [])

    def test_retry_after_a_failure_starts_again_from_the_first_step(self):
        """When the Barrel comes back, the same page is delivered again to all (both steps are idempotent)."""
        self.b.fail_index = grpc.StatusCode.UNAVAILABLE
        self.assertFalse(self.publisher.deliver(helpers.PAGE))
        self.b.fail_index = None
        self.events.clear()
        self.assertTrue(self.publisher.deliver(helpers.PAGE))
        self.assertEqual(self.events, [("index", "a"), ("index", "b"), ("commit", "a"), ("commit", "b")])

    def test_pool_is_read_at_every_delivery(self):
        """A Barrel added to (or removed from) the pool is used by the next delivery, with nothing restarted."""
        self.addresses = ["a:1"]
        self.assertTrue(self.publisher.deliver(helpers.PAGE))
        self.assertEqual(self.events, [("index", "a"), ("commit", "a")])
        self.events.clear()
        self.addresses = ["a:1", "b:2"]
        self.assertTrue(self.publisher.deliver(helpers.PAGE))
        self.assertEqual(self.events, [("index", "a"), ("index", "b"), ("commit", "a"), ("commit", "b")])

    def test_page_reaches_the_barrel_whole(self):
        """The Barrel receives url, title, snippet, words and links."""
        self.publisher.deliver(helpers.PAGE)
        request = self.a.requests[0]
        self.assertEqual(request.url, helpers.PAGE["url"])
        self.assertEqual(request.title, helpers.PAGE["title"])
        self.assertEqual(request.snippet, helpers.PAGE["snippet"])
        self.assertEqual(list(request.words), helpers.PAGE["words"])
        self.assertEqual(list(request.links), helpers.PAGE["links"])


if __name__ == "__main__":
    unittest.main()
