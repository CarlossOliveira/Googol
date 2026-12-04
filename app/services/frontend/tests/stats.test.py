"""Tests of the statistics (spec 03): the hub that follows the Gateway's stream, the messages and the WebSocket."""

import asyncio
import queue
import tempfile
import time
import unittest
from collections.abc import Iterator

import helpers
import web_helpers
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from stubs.proto import googol_pb2
from web.components.stats_format import format_ds, to_view
from web.components.stats_hub import StatsHub
from web.types.stats_view import StatsView

import grpc  # isort: skip


def reply(top: list[str], pages: int, barrels: list[tuple[str, int, float, str]]) -> googol_pb2.StatsResponse:
    """Build the Gateway's statistics: the most common searches, the pages and (address, size, avg_ds, state) Barrels."""
    stats = googol_pb2.StatsResponse(top_searches=top, indexed_pages=pages)
    for address, size, avg_ds, state in barrels:
        stats.barrels.append(googol_pb2.BarrelStats(address=address, size=size, avg_ds=avg_ds, state=state))
    return stats


def indexed_one(message: dict[str, object]) -> bool:
    """Tell whether a message says the system has one page."""
    return message.get("indexed_pages") == 1


def indexed_two(message: dict[str, object]) -> bool:
    """Tell whether a message says the system has two pages."""
    return message.get("indexed_pages") == 2


class FakeWatch:
    """Stands for ``GatewayApi.watch_stats``: streams what the test puts in ``feed``; an exception ends the stream."""

    def __init__(self) -> None:
        """Start with nothing to stream."""
        self.feed: queue.Queue[googol_pb2.StatsResponse | Exception] = queue.Queue()
        self.closed = False
        self.calls = 0

    def __call__(self) -> Iterator[StatsView]:
        """Stream the messages for the browsers until an exception is fed or the fake is closed."""
        self.calls += 1
        while not self.closed:
            try:
                item = self.feed.get(timeout=0.1)
            except queue.Empty:
                continue
            if isinstance(item, Exception):
                raise item
            yield to_view(item)


class FormatTest(unittest.TestCase):
    """RF-WS-05: the time in deciseconds and the message."""

    def test_deciseconds_text(self) -> None:
        """U-WS-01: always deciseconds with a comma and the unit; no average yet is a dash."""
        self.assertEqual(format_ds(3), "3,0 ds")
        self.assertEqual(format_ds(12.5), "12,5 ds")
        self.assertEqual(format_ds(0.04), "0,0 ds")
        self.assertEqual(format_ds(0), "—")

    def test_barrel_without_searches_has_no_nan(self) -> None:
        """U-WS-02: a Barrel that never answered a search shows ``—``, never ``nan`` or a division by zero."""
        view = to_view(reply([], 0, [("b1:1", 0, 0.0, "synced")]))
        self.assertEqual(view["barrels"][0]["avg_text"], "—")
        self.assertNotIn("nan", str(view).lower())

    def test_message_has_everything_the_page_draws(self) -> None:
        """RF-WS-02: top searches, pages, and per Barrel the address, size, state and time."""
        view = to_view(reply(["a", "b"], 7, [("b1:1", 4, 2.5, "synced"), ("b2:2", 3, 0.0, "down")]))
        self.assertEqual(view["status"], "ok")
        self.assertEqual((view["top_searches"], view["indexed_pages"]), (["a", "b"], 7))
        self.assertEqual(
            view["barrels"][0], {"address": "b1:1", "size": 4, "state": "synced", "avg_ds": 2.5, "avg_text": "2,5 ds"}
        )
        self.assertEqual(view["barrels"][1]["state"], "down")


class HubTest(unittest.IsolatedAsyncioTestCase):
    """RF-WS-02 to RF-WS-04 and RF-WS-06: the hub with a fake stream."""

    def setUp(self) -> None:
        """Make a hub on a fake stream (it pauses 0.05 s before following again)."""
        self.watch = FakeWatch()
        self.hub = StatsHub(self.watch, 0.05, 2)

    def tearDown(self) -> None:
        """Stop the hub and the fake stream."""
        self.hub.stop()
        self.watch.closed = True

    async def next_view(self, subscriber_queue: "asyncio.Queue[StatsView]") -> StatsView:
        """Wait up to 5 s for the next message of a subscriber."""
        return await asyncio.wait_for(subscriber_queue.get(), 5)

    async def wait_published(self, count: int) -> None:
        """Wait until the hub has published ``count`` different messages."""
        end = time.monotonic() + 5
        while self.hub.published < count and time.monotonic() < end:
            await asyncio.sleep(0.02)
        self.assertEqual(self.hub.published, count)

    async def test_a_subscriber_gets_what_the_gateway_streams(self) -> None:
        """I-WS-02: a message of the stream reaches the subscriber with no request."""
        subscriber = self.hub.subscribe(asyncio.get_running_loop())
        assert subscriber is not None
        self.watch.feed.put(reply(["googol"], 3, [("b1:1", 3, 1.0, "synced")]))
        view = await self.next_view(subscriber.queue)
        self.assertEqual(view["top_searches"], ["googol"])

    async def test_a_new_subscriber_gets_the_latest_at_once(self) -> None:
        """I-WS-01: someone who connects later does not wait for a change."""
        first = self.hub.subscribe(asyncio.get_running_loop())
        assert first is not None
        self.watch.feed.put(reply(["a"], 1, []))
        await self.wait_published(1)
        second = self.hub.subscribe(asyncio.get_running_loop())
        assert second is not None
        self.assertEqual(second.queue.get_nowait()["top_searches"], ["a"])

    async def test_an_equal_message_is_not_sent_again(self) -> None:
        """I-WS-08: three equal messages are one; nothing is sent when nothing changed."""
        subscriber = self.hub.subscribe(asyncio.get_running_loop())
        assert subscriber is not None
        for _ in range(3):
            self.watch.feed.put(reply(["a"], 1, []))
        await self.wait_published(1)
        await asyncio.sleep(0.3)
        self.assertEqual(self.hub.published, 1)

    async def test_only_the_newest_message_waits_for_a_slow_browser(self) -> None:
        """RNF-WS-01: a browser that reads late gets the last state, not a backlog."""
        subscriber = self.hub.subscribe(asyncio.get_running_loop())
        assert subscriber is not None
        for number in range(3):
            self.watch.feed.put(reply(["q%d" % number], number, []))
        await self.wait_published(3)
        await asyncio.sleep(0.1)
        self.assertEqual(subscriber.queue.get_nowait()["top_searches"], ["q2"])
        self.assertTrue(subscriber.queue.empty())

    async def test_the_stream_breaking_is_told_and_then_followed_again(self) -> None:
        """U-WS-03 and I-WS-10: a broken stream is ``unavailable`` for the browsers, then the hub follows it again."""
        subscriber = self.hub.subscribe(asyncio.get_running_loop())
        assert subscriber is not None
        self.watch.feed.put(reply(["a"], 1, []))
        self.assertEqual((await self.next_view(subscriber.queue))["status"], "ok")
        self.watch.feed.put(helpers.FakeRpcError(grpc.StatusCode.UNAVAILABLE))
        self.assertEqual((await self.next_view(subscriber.queue))["status"], "unavailable")
        self.watch.feed.put(reply(["b"], 2, []))
        back = await self.next_view(subscriber.queue)
        self.assertEqual((back["status"], back["top_searches"]), ("ok", ["b"]))
        self.assertGreaterEqual(self.watch.calls, 2)

    async def test_the_number_of_browsers_is_limited(self) -> None:
        """RF-WS-06: with ``max_clients`` connected the next one is refused until someone leaves."""
        loop = asyncio.get_running_loop()
        first, second = self.hub.subscribe(loop), self.hub.subscribe(loop)
        assert first is not None and second is not None
        self.assertIsNone(self.hub.subscribe(loop))
        self.hub.unsubscribe(first)
        self.assertEqual(self.hub.count(), 1)
        self.assertIsNotNone(self.hub.subscribe(loop))


class WebSocketTest(unittest.TestCase):
    """RF-WS-02 and RF-WS-06 through the real WebSocket endpoint, with a fake stream behind it."""

    def setUp(self) -> None:
        """Build the application and put the fake stream in its hub."""
        self.directory = tempfile.TemporaryDirectory()
        config = web_helpers.write_config(self.directory.name, {"GATEWAYS": "g1"})
        self.app, self.client = web_helpers.make_client(config)
        self.watch = FakeWatch()
        self.app.state.hub.watch = self.watch

    def tearDown(self) -> None:
        """Stop the hub and remove the folder."""
        self.app.state.hub.stop()
        self.watch.closed = True
        self.directory.cleanup()

    def test_first_message_then_one_per_change(self) -> None:
        """I-WS-01 and I-WS-02: what the stream carries arrives as JSON, as it changes."""
        with self.client.websocket_connect("/ws/stats") as session:
            listener = web_helpers.Listener(session)
            self.watch.feed.put(reply(["a"], 1, [("b1:1", 1, 3.0, "synced")]))
            first = listener.wait_for(indexed_one)
            assert first is not None
            self.assertEqual(first["barrels"][0]["avg_text"], "3,0 ds")  # type: ignore[index]
            self.watch.feed.put(reply(["a", "b"], 2, [("b1:1", 2, 3.0, "synced")]))
            self.assertIsNotNone(listener.wait_for(indexed_two))

    def test_a_page_from_another_site_is_refused(self) -> None:
        """S-NFR-07: a socket opened by a page of another origin is refused; the same origin is accepted."""
        with self.assertRaises((WebSocketDisconnect, WebSocketDenialResponse)):
            with self.client.websocket_connect("/ws/stats", headers={"origin": "http://evil.test"}):
                pass
        with self.client.websocket_connect("/ws/stats", headers={"origin": "http://testserver"}):
            pass

    def test_too_many_browsers_are_told_to_try_later(self) -> None:
        """RF-WS-06: past ``WS_MAX_CLIENTS`` the socket is closed with 1013."""
        self.app.state.hub.max_clients = 1
        with self.client.websocket_connect("/ws/stats"):
            with self.assertRaises((WebSocketDisconnect, WebSocketDenialResponse)):
                with self.client.websocket_connect("/ws/stats"):
                    pass

    def test_leaving_frees_the_subscription(self) -> None:
        """U-WS-05: when the browser closes, the hub forgets it (no thread or queue left behind)."""
        with self.client.websocket_connect("/ws/stats"):
            end = time.monotonic() + 3
            while self.app.state.hub.count() < 1 and time.monotonic() < end:
                time.sleep(0.02)
            self.assertEqual(self.app.state.hub.count(), 1)
        end = time.monotonic() + 3
        while self.app.state.hub.count() > 0 and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(self.app.state.hub.count(), 0)

    def test_the_page_is_served(self) -> None:
        """RF-WS-01: ``/stats`` has the tables, the connection line and the live region."""
        page = self.client.get("/stats")
        self.assertEqual(page.status_code, 200)
        for part in (
            'id="connection"',
            'id="top"',
            'id="barrels"',
            "Tempo médio",
            'role="status"',
            "/static/js/stats.js",
        ):
            self.assertIn(part, page.text)


if __name__ == "__main__":
    unittest.main()
