"""Tests of Publisher: the two-step reliable multicast of a page to every Barrel of the pool (ACKs, then commit)."""

import unittest

import grpc


import helpers
import services.downloader.components.publisher as publisher_module
from services.downloader.components.publisher import Publisher
from stubs.proto import googol_pb2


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
        self.publisher = Publisher(self.pool, 1, 5, 30)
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


class FlakyBarrel:
    """A BarrelStub that can be switched off: while down, every call fails with UNAVAILABLE.

    Attributes:
        down (bool): If True, every call fails.
        calls (list[str]): The name of each call received, in order (also the failed ones).
    """

    def __init__(self):
        """Start working."""
        self.down = False
        self.calls = []

    def answer(self, call):
        """Record a call and fail it if the barrel is down.

        Args:
            call (str): The RPC name.
        """
        self.calls.append(call)
        if self.down:
            raise helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE)

    def IndexPage(self, request, timeout=None):
        """Step 1.

        Args:
            request (googol_pb2.Page): The page.
            timeout (float | None): Ignored.
        """
        self.answer("IndexPage")

    def Commit(self, request, timeout=None):
        """Step 2.

        Args:
            request (googol_pb2.UrlRequest): The URL.
            timeout (float | None): Ignored.
        """
        self.answer("Commit")

    def Size(self, request, timeout=None):
        """The probe of an expelled barrel.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.SizeResponse: An empty barrel's size.
        """
        self.answer("Size")
        return googol_pb2.SizeResponse(size=0)


class ExpulsionTest(unittest.TestCase):
    """A barrel that keeps failing leaves the pool so indexing goes on, and returns when it answers again."""

    def setUp(self):
        """Two flaky barrels; every failure counts (the tests deliver back to back, inside one ROUND_GAP)."""
        self.original_gap = publisher_module.ROUND_GAP
        publisher_module.ROUND_GAP = 0
        self.a = FlakyBarrel()
        self.b = FlakyBarrel()

    def tearDown(self):
        """Restore the module's ROUND_GAP."""
        publisher_module.ROUND_GAP = self.original_gap

    def make(self, max_retries, probe_interval):
        """Build a Publisher whose pool is A and B.

        Args:
            max_retries (int): Failures in a row that expel a barrel.
            probe_interval (float): Seconds between the probes of an expelled barrel.

        Returns:
            Publisher: The publisher, with the flaky barrels in place of the real stubs.
        """
        publisher = Publisher(lambda: ["a:1", "b:2"], 1, max_retries, probe_interval)
        publisher.stubs = helpers.FakeStubs({"a:1": self.a, "b:2": self.b})
        return publisher

    def test_barrel_is_expelled_after_max_retries_failures_in_a_row(self):
        """After 3 failures B leaves the pool: the next page is delivered to A alone, and B is not called."""
        publisher = self.make(3, 1000)
        self.b.down = True
        for _ in range(3):
            self.assertFalse(publisher.deliver(helpers.PAGE))
        self.b.calls.clear()
        self.assertTrue(publisher.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, [])
        self.assertIn("Commit", self.a.calls)

    def test_failures_below_the_limit_do_not_expel(self):
        """Two failures out of three: B is still in the pool, and gets the page when it is back."""
        publisher = self.make(3, 1000)
        self.b.down = True
        for _ in range(2):
            self.assertFalse(publisher.deliver(helpers.PAGE))
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(publisher.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, ["IndexPage", "Commit"])

    def test_a_commit_starts_the_count_again(self):
        """Failures must be in a row: 2 failures, a success, 2 more failures do not expel with a limit of 3."""
        publisher = self.make(3, 1000)
        self.b.down = True
        publisher.deliver(helpers.PAGE)
        publisher.deliver(helpers.PAGE)
        self.b.down = False
        self.assertTrue(publisher.deliver(helpers.PAGE))
        self.b.down = True
        publisher.deliver(helpers.PAGE)
        publisher.deliver(helpers.PAGE)
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(publisher.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, ["IndexPage", "Commit"])

    def test_failures_in_the_same_round_count_once(self):
        """Within ROUND_GAP seconds, several failures of one barrel (the workers fail together) count as one."""
        publisher_module.ROUND_GAP = 1000
        publisher = self.make(3, 1000)
        self.b.down = True
        for _ in range(6):
            self.assertFalse(publisher.deliver(helpers.PAGE))
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(publisher.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, ["IndexPage", "Commit"])

    def test_expelled_barrel_is_probed_and_comes_back(self):
        """With a probe due at once: B stays out while it is down, and is back in the pool as soon as it answers."""
        publisher = self.make(1, 0)
        self.b.down = True
        self.assertFalse(publisher.deliver(helpers.PAGE))  # B fails once: expelled
        self.b.calls.clear()
        self.assertTrue(publisher.deliver(helpers.PAGE))  # probed (Size fails), skipped, A alone
        self.assertEqual(self.b.calls, ["Size"])
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(publisher.deliver(helpers.PAGE))  # probed (Size answers), back in the pool
        self.assertEqual(self.b.calls, ["Size", "IndexPage", "Commit"])

    def test_expelled_barrel_is_not_probed_before_the_interval(self):
        """Until probe_interval has passed, B is left alone even if it is back."""
        publisher = self.make(1, 1000)
        self.b.down = True
        self.assertFalse(publisher.deliver(helpers.PAGE))
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(publisher.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, [])

    def test_with_every_barrel_expelled_nothing_is_delivered(self):
        """If all barrels are out the delivery is False and nobody is called (until a probe is due)."""
        publisher = self.make(1, 1000)
        self.a.down = True
        self.b.down = True
        self.assertFalse(publisher.deliver(helpers.PAGE))  # A fails first: expelled
        self.assertFalse(publisher.deliver(helpers.PAGE))  # B fails: expelled
        before = len(self.a.calls) + len(self.b.calls)
        self.assertFalse(publisher.deliver(helpers.PAGE))
        self.assertEqual(len(self.a.calls) + len(self.b.calls), before)


if __name__ == "__main__":
    unittest.main()
