"""Tests of Outbox: the two-step reliable multicast of a page to every Barrel of the pool (ACKs, then commit)."""

import threading
import time
import unittest

import grpc
import helpers
from google.protobuf import empty_pb2

from services.downloader.components.outbox import Outbox
from services.downloader.types.parsed_page import ParsedPage
from stubs.proto import googol_pb2, googol_pb2_grpc


class RecordingBarrel(googol_pb2_grpc.BarrelStub):
    """A BarrelStub that records what it receives in a list shared by all barrels, and can refuse.

    Attributes:
        name (str): Who it is, in the events.
        events (list[tuple[str, str]]): (step, barrel name) in the order they happened, shared.
        fail_index (grpc.StatusCode | None): If set, IndexPages fails with it.
        fail_commit (grpc.StatusCode | None): If set, CommitPages fails with it.
        requests (list[googol_pb2.Page]): The pages received by IndexPages.
    """

    def __init__(self, name: str, events: list[tuple[str, str]]) -> None:
        """Start working.

        Args:
            name (str): Who it is.
            events (list[tuple[str, str]]): Where to record.
        """
        self.name = name
        self.events = events
        self.fail_index: grpc.StatusCode | None = None
        self.fail_commit: grpc.StatusCode | None = None
        self.requests: list[googol_pb2.Page] = []

    def IndexPages(self, request: googol_pb2.PageList, timeout: float | None = None) -> None:
        """Step 1: record it, or fail.

        Args:
            request (googol_pb2.PageList): The pages.
            timeout (float | None): Ignored.
        """
        self.events.append(("index", self.name))
        if self.fail_index is not None:
            raise helpers.FakeRpcError(self.fail_index)
        self.requests.extend(request.pages)

    def CommitPages(self, request: googol_pb2.UrlList, timeout: float | None = None) -> None:
        """Step 2: record it, or fail.

        Args:
            request (googol_pb2.UrlList): The URLs.
            timeout (float | None): Ignored.
        """
        self.events.append(("commit", self.name))
        if self.fail_commit is not None:
            raise helpers.FakeRpcError(self.fail_commit)


class OutboxTest(unittest.TestCase):
    """Outbox.deliver is True only when every Barrel acked and committed."""

    def setUp(self) -> None:
        """Two recording Barrels and a Outbox whose pool is both."""
        self.events: list[tuple[str, str]] = []
        self.a = RecordingBarrel("a", self.events)
        self.b = RecordingBarrel("b", self.events)
        self.addresses = ["a:1", "b:2"]
        self.outbox = Outbox(self.pool, 1, 5, 30, min_barrels=helpers.one)
        self.outbox.stubs = helpers.FakeStubs({"a:1": self.a, "b:2": self.b})

    def pool(self) -> list[str]:
        """Return the pool right now (the test changes it, like the config file).

        Returns:
            list[str]: The Barrels to deliver to.
        """
        return list(self.addresses)

    def test_commit_only_after_every_ack(self) -> None:
        """All IndexPages first, and only then all CommitPages (the barrels of one step in any order)."""
        self.assertTrue(self.outbox.deliver(helpers.PAGE))
        self.assertEqual(sorted(self.events[:2]), [("index", "a"), ("index", "b")])
        self.assertEqual(sorted(self.events[2:]), [("commit", "a"), ("commit", "b")])

    def test_missing_ack_means_no_commit_anywhere(self) -> None:
        """If one Barrel does not ack, no Barrel is told to commit."""
        self.b.fail_index = grpc.StatusCode.UNAVAILABLE
        self.assertFalse(self.outbox.deliver(helpers.PAGE))
        self.assertNotIn("commit", [step for step, _ in self.events])

    def test_barrel_answering_with_an_error_is_no_ack(self) -> None:
        """An error from a Barrel (not only silence) is not an ACK."""
        self.a.fail_index = grpc.StatusCode.INTERNAL
        self.assertFalse(self.outbox.deliver(helpers.PAGE))

    def test_failed_commit_is_reported(self) -> None:
        """A commit that fails makes the delivery False, so the worker keeps the page and retries."""
        self.b.fail_commit = grpc.StatusCode.UNAVAILABLE
        self.assertFalse(self.outbox.deliver(helpers.PAGE))

    def test_empty_pool_delivers_to_nobody(self) -> None:
        """With zero Barrels nothing is delivered and nothing is called."""
        self.addresses = []
        self.assertFalse(self.outbox.deliver(helpers.PAGE))
        self.assertEqual(self.events, [])

    def test_retry_after_a_failure_starts_again_from_the_first_step(self) -> None:
        """When the Barrel comes back, the same page is delivered again to all (both steps are idempotent)."""
        self.b.fail_index = grpc.StatusCode.UNAVAILABLE
        self.assertFalse(self.outbox.deliver(helpers.PAGE))
        self.b.fail_index = None
        self.events.clear()
        self.assertTrue(self.outbox.deliver(helpers.PAGE))
        self.assertEqual(sorted(self.events[:2]), [("index", "a"), ("index", "b")])
        self.assertEqual(sorted(self.events[2:]), [("commit", "a"), ("commit", "b")])

    def test_pool_is_read_at_every_delivery(self) -> None:
        """A Barrel added to (or removed from) the pool is used by the next delivery, with nothing restarted."""
        self.addresses = ["a:1"]
        self.assertTrue(self.outbox.deliver(helpers.PAGE))
        self.assertEqual(self.events, [("index", "a"), ("commit", "a")])
        self.events.clear()
        self.addresses = ["a:1", "b:2"]
        self.assertTrue(self.outbox.deliver(helpers.PAGE))
        self.assertEqual(sorted(self.events[:2]), [("index", "a"), ("index", "b")])
        self.assertEqual(sorted(self.events[2:]), [("commit", "a"), ("commit", "b")])

    def test_page_reaches_the_barrel_whole(self) -> None:
        """The Barrel receives url, title, snippet, words and links."""
        self.outbox.deliver(helpers.PAGE)
        request = self.a.requests[0]
        self.assertEqual(request.url, helpers.PAGE["url"])
        self.assertEqual(request.title, helpers.PAGE["title"])
        self.assertEqual(request.snippet, helpers.PAGE["snippet"])
        self.assertEqual(list(request.words), helpers.PAGE["words"])
        self.assertEqual(list(request.links), helpers.PAGE["links"])


class FlakyBarrel(googol_pb2_grpc.BarrelStub):
    """A BarrelStub that can be switched off: while down, every call fails with UNAVAILABLE.

    Attributes:
        down (bool): If True, every call fails.
        calls (list[str]): The name of each call received, in order (also the failed ones).
    """

    def __init__(self) -> None:
        """Start working."""
        self.down = False
        self.calls: list[str] = []

    def answer(self, call: str) -> None:
        """Record a call and fail it if the barrel is down.

        Args:
            call (str): The RPC name.
        """
        self.calls.append(call)
        if self.down:
            raise helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE)

    def IndexPages(self, request: googol_pb2.PageList, timeout: float | None = None) -> None:
        """Step 1.

        Args:
            request (googol_pb2.PageList): The pages.
            timeout (float | None): Ignored.
        """
        self.answer("IndexPages")

    def CommitPages(self, request: googol_pb2.UrlList, timeout: float | None = None) -> None:
        """Step 2.

        Args:
            request (googol_pb2.UrlList): The URLs.
            timeout (float | None): Ignored.
        """
        self.answer("CommitPages")

    def Size(self, request: empty_pb2.Empty, timeout: float | None = None) -> googol_pb2.SizeResponse:
        """The probe of an expelled barrel.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.SizeResponse: An empty barrel's size.
        """
        self.answer("Size")
        return googol_pb2.SizeResponse(size=0)

    def Resync(self, request: empty_pb2.Empty, timeout: float | None = None) -> empty_pb2.Empty:
        """The request to catch up that a barrel gets when it is taken back into the pool.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            timeout (float | None): Ignored.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.
        """
        self.answer("Resync")
        return empty_pb2.Empty()


class ExpulsionTest(unittest.TestCase):
    """A barrel that keeps failing leaves the pool so indexing goes on, and returns when it answers again."""

    def setUp(self) -> None:
        """Two flaky barrels."""
        self.a = FlakyBarrel()
        self.b = FlakyBarrel()

    def make(self, max_retries: int, probe_interval: float, round_gap: float = 0) -> Outbox:
        """Build a Outbox whose pool is A and B.

        Args:
            max_retries (int): Failures in a row that expel a barrel.
            probe_interval (float): Seconds between the probes of an expelled barrel.
            round_gap (float): Seconds within which failures of one barrel count as one; 0 by default, so every
                failure counts (the tests deliver back to back).

        Returns:
            Outbox: The outbox, with the flaky barrels in place of the real stubs.
        """
        outbox = Outbox(lambda: ["a:1", "b:2"], 1, max_retries, probe_interval, round_gap, min_barrels=helpers.one)
        outbox.stubs = helpers.FakeStubs({"a:1": self.a, "b:2": self.b})
        return outbox

    def test_barrel_is_expelled_after_max_retries_failures_in_a_row(self) -> None:
        """After 3 failures B leaves the pool: the next page is delivered to A alone, and B is not called."""
        outbox = self.make(3, 1000)
        self.b.down = True
        for _ in range(3):
            self.assertFalse(outbox.deliver(helpers.PAGE))
        self.b.calls.clear()
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, [])
        self.assertIn("CommitPages", self.a.calls)

    def test_failures_below_the_limit_do_not_expel(self) -> None:
        """Two failures out of three: B is still in the pool, and gets the page when it is back."""
        outbox = self.make(3, 1000)
        self.b.down = True
        for _ in range(2):
            self.assertFalse(outbox.deliver(helpers.PAGE))
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, ["IndexPages", "CommitPages"])

    def test_a_commit_starts_the_count_again(self) -> None:
        """Failures must be in a row: 2 failures, a success, 2 more failures do not expel with a limit of 3."""
        outbox = self.make(3, 1000)
        self.b.down = True
        outbox.deliver(helpers.PAGE)
        outbox.deliver(helpers.PAGE)
        self.b.down = False
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.b.down = True
        outbox.deliver(helpers.PAGE)
        outbox.deliver(helpers.PAGE)
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, ["IndexPages", "CommitPages"])

    def test_failures_in_the_same_round_count_once(self) -> None:
        """Within ROUND_GAP seconds, several failures of one barrel (the workers fail together) count as one."""
        outbox = self.make(3, 1000, 1000)
        self.b.down = True
        for _ in range(6):
            self.assertFalse(outbox.deliver(helpers.PAGE))
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, ["IndexPages", "CommitPages"])

    def test_expelled_barrel_is_probed_and_comes_back(self) -> None:
        """With a probe due at once: B stays out while it is down, and is back in the pool as soon as it answers."""
        outbox = self.make(1, 0)
        self.b.down = True
        self.assertFalse(outbox.deliver(helpers.PAGE))  # B fails once: expelled
        self.b.calls.clear()
        self.assertTrue(outbox.deliver(helpers.PAGE))  # probed (Size fails), skipped, A alone
        self.assertEqual(self.b.calls, ["Size"])
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(outbox.deliver(helpers.PAGE))  # probed (Size answers), told to resync, back in the pool
        self.assertEqual(self.b.calls, ["Size", "Resync", "IndexPages", "CommitPages"])

    def test_expelled_barrel_is_not_probed_before_the_interval(self) -> None:
        """Until probe_interval has passed, B is left alone even if it is back."""
        outbox = self.make(1, 1000)
        self.b.down = True
        self.assertFalse(outbox.deliver(helpers.PAGE))
        self.b.down = False
        self.b.calls.clear()
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertEqual(self.b.calls, [])

    def test_the_last_barrels_are_never_expelled(self) -> None:
        """With min_barrels 1 and both barrels down, only one is expelled: the other stays and is retried."""
        outbox = self.make(1, 1000)
        self.a.down = True
        self.b.down = True
        self.assertFalse(outbox.deliver(helpers.PAGE))  # A fails first: expelled (B stays)
        self.assertFalse(outbox.deliver(helpers.PAGE))  # B fails: not expelled, it is the last one
        self.assertEqual(list(outbox.expelled), ["a:1"])

    def test_no_expulsion_below_min_barrels(self) -> None:
        """With min_barrels 2 and two barrels, B going down stops indexing: B is never expelled, A is not served."""
        outbox = self.make(1, 1000)
        outbox.min_barrels = helpers.two
        self.b.down = True
        for _ in range(3):
            self.assertFalse(outbox.deliver(helpers.PAGE))
        self.assertEqual(outbox.expelled, {})
        self.b.down = False
        self.assertTrue(outbox.deliver(helpers.PAGE))  # B is back: indexing resumes by itself


class BufferTest(unittest.TestCase):
    """The buffer: submit returns at once, the publishers deliver, and a failed page waits and is tried again."""

    def setUp(self) -> None:
        """One flaky barrel, and a Outbox with a buffer of 2 pages and one publisher (not started yet)."""
        self.barrel = FlakyBarrel()
        self.outbox = Outbox(
            self.pool, 1, 1000, 30, 0, buffer_size=2, publishers=1, barrel_wait_max=1, min_barrels=helpers.one
        )
        self.outbox.stubs = helpers.FakeStubs({"a:1": self.barrel})
        self.addCleanup(self.stop)

    def pool(self) -> list[str]:
        """Return the pool.

        Returns:
            list[str]: The one barrel.
        """
        return ["a:1"]

    def stop(self) -> None:
        """End the publishers, so no thread outlives the test."""
        self.outbox.stop()
        self.outbox.join(5)

    def test_submitted_page_is_delivered_in_the_background_and_reported(self) -> None:
        """Submit returns at once; a publisher delivers the page and then calls the callback."""
        done = threading.Event()
        self.outbox.start()
        self.outbox.submit(helpers.PAGE, done.set)
        self.assertTrue(done.wait(5))
        self.assertEqual(self.barrel.calls, ["IndexPages", "CommitPages"])
        self.assertFalse(self.outbox.is_full())
        self.assertEqual(self.outbox.buffered, 0)

    def test_page_waits_in_the_buffer_while_the_barrel_is_down_and_goes_when_it_is_back(self) -> None:
        """A barrel that does not ack keeps the page buffered (callback not called); it is delivered after the pause."""
        done = threading.Event()
        self.barrel.down = True
        self.outbox.start()
        self.outbox.submit(helpers.PAGE, done.set)
        self.assertFalse(done.wait(0.3))
        self.assertEqual(self.outbox.buffered, 1)
        self.barrel.down = False
        self.assertTrue(done.wait(5))  # the pause is 1 s
        self.assertEqual(self.outbox.buffered, 0)

    def test_full_buffer_is_reported_and_room_wakes_the_waiter(self) -> None:
        """With buffer_size pages buffered is_full is True; wait_for_room returns when a page has been delivered."""
        self.barrel.down = True
        self.outbox.start()
        for _ in range(2):
            self.outbox.submit(helpers.PAGE, done_nothing)
        self.assertTrue(self.outbox.is_full())
        self.outbox.wait_for_room(0.05)  # nothing leaves: it times out
        self.assertTrue(self.outbox.is_full())
        self.barrel.down = False
        self.outbox.wait_for_room(5)
        self.assertFalse(self.outbox.is_full())

    def test_stop_tries_a_last_delivery_and_drops_what_cannot_go(self) -> None:
        """On stop each buffered page gets one more try; one that fails is lost (its callback never runs)."""
        called: list[int] = []
        self.barrel.down = True
        self.outbox.start()
        self.outbox.submit(helpers.PAGE, lambda: called.append(1))
        self.outbox.stop()
        self.outbox.join(5)
        self.assertEqual(called, [])
        self.assertEqual(self.outbox.buffered, 0)
        self.assertGreaterEqual(self.barrel.calls.count("IndexPages"), 1)

    def test_stop_delivers_what_can_still_go(self) -> None:
        """A page buffered when stop() comes, with the barrel up, is delivered before the publishers end."""
        done = threading.Event()
        self.outbox.start()
        self.outbox.submit(helpers.PAGE, done.set)
        self.outbox.stop()
        self.outbox.join(5)
        self.assertTrue(done.is_set())

    def test_no_barrels_means_the_page_stays_buffered(self) -> None:
        """With zero barrels nothing is delivered and nothing is lost: the page waits for one to come back."""
        pool: list[str] = []
        outbox = Outbox(
            lambda: pool, 1, 5, 30, 0, buffer_size=2, publishers=1, barrel_wait_max=1, min_barrels=helpers.one
        )
        outbox.stubs = helpers.FakeStubs({"a:1": self.barrel})
        outbox.start()
        done = threading.Event()
        outbox.submit(helpers.PAGE, done.set)
        self.assertFalse(done.wait(0.3))
        pool.append("a:1")
        self.assertTrue(done.wait(5))
        outbox.stop()
        outbox.join(5)


class SlowBarrel(FlakyBarrel):
    """A flaky barrel whose IndexPages takes a while.

    Attributes:
        delay (float): Seconds IndexPages takes.
    """

    def __init__(self, delay: float) -> None:
        """Start working, slowly.

        Args:
            delay (float): Seconds IndexPages takes.
        """
        super().__init__()
        self.delay = delay

    def IndexPages(self, request: googol_pb2.PageList, timeout: float | None = None) -> None:
        """Step 1, after the delay.

        Args:
            request (googol_pb2.PageList): The pages.
            timeout (float | None): Ignored.
        """
        time.sleep(self.delay)
        super().IndexPages(request, timeout)


class ParallelTest(unittest.TestCase):
    """The barrels of a step are called at the same time, and pages travel together."""

    def test_slow_barrels_are_waited_for_together_not_one_after_the_other(self) -> None:
        """Two barrels that take 0.3 s to ack make a delivery last about 0.3 s, not 0.6 s."""
        a = SlowBarrel(0.3)
        b = SlowBarrel(0.3)
        outbox = Outbox(lambda: ["a:1", "b:2"], 5, 1000, 30, min_barrels=helpers.one)
        outbox.stubs = helpers.FakeStubs({"a:1": a, "b:2": b})
        started = time.monotonic()
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertLess(time.monotonic() - started, 0.55)
        self.assertEqual(a.calls, ["IndexPages", "CommitPages"])
        self.assertEqual(b.calls, ["IndexPages", "CommitPages"])

    def test_one_failing_barrel_blocks_the_commit_on_all(self) -> None:
        """With the barrels called together, a barrel that does not ack still means no commit anywhere."""
        a = FlakyBarrel()
        b = FlakyBarrel()
        b.down = True
        outbox = Outbox(lambda: ["a:1", "b:2"], 1, 1000, 30, min_barrels=helpers.one)
        outbox.stubs = helpers.FakeStubs({"a:1": a, "b:2": b})
        self.assertFalse(outbox.deliver(helpers.PAGE))
        self.assertEqual(a.calls, ["IndexPages"])

    def test_pages_of_one_call_go_in_one_request_per_barrel(self) -> None:
        """deliver_many sends all the pages in one IndexPages and one CommitPages to each barrel."""
        events: list[tuple[str, str]] = []
        barrel = RecordingBarrel("a", events)
        outbox = Outbox(lambda: ["a:1"], 1, 1000, 30, min_barrels=helpers.one)
        outbox.stubs = helpers.FakeStubs({"a:1": barrel})
        pages: list[ParsedPage] = [{**helpers.PAGE, "url": "http://site.test/%d" % number} for number in range(3)]
        self.assertTrue(outbox.deliver_many(pages))
        self.assertEqual(events, [("index", "a"), ("commit", "a")])
        self.assertEqual([page.url for page in barrel.requests], [page["url"] for page in pages])


class BatchTest(unittest.TestCase):
    """The publishers take several buffered pages for one call, as many as batch_size and batch_bytes allow."""

    def send(self, batch_size: int, batch_bytes: int, count: int) -> list[int]:
        """Submit pages to a Outbox that is not started, then let one publisher deliver them all.

        Args:
            batch_size (int): Most pages in one call.
            batch_bytes (int): Most bytes of pages in one call.
            count (int): Pages to submit.

        Returns:
            list[int]: How many pages each IndexPages call carried.
        """
        sizes = []

        class CountingBarrel(FlakyBarrel):
            """Records how many pages each IndexPages carries."""

            def IndexPages(self, request: googol_pb2.PageList, timeout: float | None = None) -> None:
                """Step 1.

                Args:
                    request (googol_pb2.PageList): The pages.
                    timeout (float | None): Ignored.
                """
                sizes.append(len(request.pages))
                super().IndexPages(request, timeout)

        outbox = Outbox(lambda: ["a:1"], 1, 1000, 30, 0, 100, 1, 1, batch_size, batch_bytes, min_barrels=helpers.one)
        outbox.stubs = helpers.FakeStubs({"a:1": CountingBarrel()})
        done = threading.Event()
        for number in range(count - 1):
            outbox.submit({**helpers.PAGE, "url": "http://site.test/%d" % number}, done_nothing)
        outbox.submit({**helpers.PAGE, "url": "http://site.test/last"}, done.set)
        outbox.start()
        self.assertTrue(done.wait(5))
        outbox.stop()
        outbox.join(5)
        return sizes

    def test_buffered_pages_are_sent_together_up_to_batch_size(self) -> None:
        """Five pages with a batch of 2 go as 2 + 2 + 1."""
        self.assertEqual(self.send(2, 10_000_000, 5), [2, 2, 1])

    def test_batch_bytes_limits_a_call(self) -> None:
        """Pages that do not fit together in batch_bytes go in separate calls; each page goes at least alone."""
        self.assertEqual(self.send(10, 1, 3), [1, 1, 1])

    def test_everything_fits_in_one_call_when_the_limits_allow(self) -> None:
        """Three small pages with generous limits go in one call."""
        self.assertEqual(self.send(10, 10_000_000, 3), [3])


def done_nothing() -> None:
    """Do nothing: the callback of a page whose delivery is not what the test is about."""


class MinimumBarrelsTest(unittest.TestCase):
    """A delivery is never a unicast: with fewer than two barrels it fails and is retried."""

    def test_one_barrel_is_not_enough_by_default(self) -> None:
        """With one barrel the default Outbox sends nothing, so the pages stay for the next try."""
        events: list[tuple[str, str]] = []
        outbox = Outbox(lambda: ["a:1"], 1, 1000, 30)
        outbox.stubs = helpers.FakeStubs({"a:1": RecordingBarrel("a", events)})
        self.assertFalse(outbox.deliver(helpers.PAGE))
        self.assertEqual(events, [])

    def test_a_listed_barrel_that_is_expelled_does_not_stop_the_delivery(self) -> None:
        """With two barrels listed and one expelled, the pages go to the live one only."""
        events: list[tuple[str, str]] = []
        outbox = Outbox(lambda: ["a:1", "b:2"], 1, 1000, 30, min_barrels=helpers.one)
        outbox.stubs = helpers.FakeStubs({"a:1": RecordingBarrel("a", events), "b:2": RecordingBarrel("b", events)})
        outbox.expelled["b:2"] = float("inf")
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertEqual(sorted(set(name for _, name in events)), ["a"])


if __name__ == "__main__":
    unittest.main()
