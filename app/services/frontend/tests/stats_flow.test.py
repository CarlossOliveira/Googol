"""Integration tests of the statistics (spec 03): the WebSocket in front of real Barrels, a Gateway and a Downloader."""

import tempfile
import time
import unittest

import web_helpers
from fastapi.testclient import TestClient
from stack import Stack

from web.app import create_app


def has_two_barrels(message: dict[str, object]) -> bool:
    """Tell whether a message lists two Barrels."""
    return message.get("status") == "ok" and len(message["barrels"]) == 2  # type: ignore[arg-type]


def is_unavailable(message: dict[str, object]) -> bool:
    """Tell whether a message says no Gateway is streaming."""
    return message.get("status") == "unavailable"


def has_common(message: dict[str, object]) -> bool:
    """Tell whether ``common`` is among the most common searches."""
    return "common" in message.get("top_searches", [])  # type: ignore[operator]


def has_pages(message: dict[str, object]) -> bool:
    """Tell whether the system has an indexed page and every Barrel has it."""
    barrels: list[dict[str, object]] = message.get("barrels", [])  # type: ignore[assignment]
    sizes = [barrel["size"] for barrel in barrels]
    return message.get("indexed_pages") == 1 and len(sizes) == 2 and all(size == 1 for size in sizes)


def has_down_barrel(message: dict[str, object]) -> bool:
    """Tell whether a Barrel is shown as down."""
    barrels: list[dict[str, object]] = message.get("barrels", [])  # type: ignore[assignment]
    return any(barrel["state"] == "down" for barrel in barrels)


class StatsFlowTest(unittest.TestCase):
    """RF-WS-01 to RF-WS-04 against the real system."""

    def setUp(self) -> None:
        """Start the system and a Web server on it."""
        self.stack = Stack()
        self.directory = tempfile.TemporaryDirectory()
        config = web_helpers.write_config(
            self.directory.name, {"GATEWAYS": self.stack.gateway_address, "GATEWAY_ROUNDS": "1", "STATS_RETRY": "0.2"}
        )
        self.app = create_app(config)
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self) -> None:
        """Stop everything."""
        self.app.state.hub.stop()
        self.stack.stop()
        self.directory.cleanup()

    def test_the_barrels_are_listed_with_their_state(self) -> None:
        """I-WS-04: the first message has the two Barrels, with address, size and a state."""
        with self.client.websocket_connect("/ws/stats") as session:
            message = web_helpers.Listener(session).wait_for(has_two_barrels)
        assert message is not None
        barrels: list[dict[str, object]] = message["barrels"]  # type: ignore[assignment]
        self.assertEqual(sorted(str(barrel["address"]) for barrel in barrels), sorted(self.stack.barrels()))
        for barrel in barrels:
            self.assertEqual(barrel["size"], 0)
            self.assertEqual(barrel["state"], "synced")

    def test_searches_show_up_without_asking(self) -> None:
        """I-WS-02 and I-WS-07: three searches change the top 10, and the Barrels' times, with no request."""
        with self.client.websocket_connect("/ws/stats") as session:
            listener = web_helpers.Listener(session)
            self.assertIsNotNone(listener.wait_for(has_two_barrels))
            for _ in range(3):
                self.stack.search("common")
            message = listener.wait_for(has_common)
        assert message is not None
        barrels: list[dict[str, object]] = message["barrels"]  # type: ignore[assignment]
        for barrel in barrels:
            text = str(barrel["avg_text"])
            self.assertTrue(
                text == "—" or text.endswith(" ds"), text
            )  # a very fast search rounds to 0, shown as a dash

    def test_the_size_grows_when_a_page_is_indexed(self) -> None:
        """I-WS-05: indexing a page raises the number of pages of the system and of every Barrel, with no refresh."""
        self.stack.serve({"/c": ("gama common", [])})
        with self.client.websocket_connect("/ws/stats") as session:
            listener = web_helpers.Listener(session)
            self.assertIsNotNone(listener.wait_for(has_two_barrels))
            status = self.client.post("/api/index", json={"url": self.stack.base + "/c"}).status_code
            self.assertEqual(status, 202)
            self.assertIsNotNone(listener.wait_for(has_pages, 25))

    def test_a_barrel_that_stops_is_shown_as_down(self) -> None:
        """I-WS-06: when a Barrel dies its row says so; the others stay."""
        with self.client.websocket_connect("/ws/stats") as session:
            listener = web_helpers.Listener(session)
            self.assertIsNotNone(listener.wait_for(has_two_barrels))
            self.stack.started[0][1].stop(0).wait()
            self.assertIsNotNone(listener.wait_for(has_down_barrel, 15))

    def test_nothing_is_sent_while_nothing_changes(self) -> None:
        """I-WS-08: with the system idle the hub publishes no message (there is no polling)."""
        with self.client.websocket_connect("/ws/stats") as session:
            self.assertIsNotNone(web_helpers.Listener(session).wait_for(has_two_barrels))
            time.sleep(1.5)
            before = self.app.state.hub.published
            time.sleep(3)
            self.assertEqual(self.app.state.hub.published, before)

    def test_every_browser_gets_the_change(self) -> None:
        """I-WS-09: three browsers connected, one search, three updates."""
        sessions = [self.client.websocket_connect("/ws/stats") for _ in range(3)]
        opened = [session.__enter__() for session in sessions]
        try:
            listeners = [web_helpers.Listener(session) for session in opened]
            for listener in listeners:
                self.assertIsNotNone(listener.wait_for(has_two_barrels))
            self.stack.search("common")
            for listener in listeners:
                self.assertIsNotNone(listener.wait_for(has_common))
        finally:
            for session in sessions:
                session.__exit__(None, None, None)


class NoGatewayTest(unittest.TestCase):
    """RF-WS-04: with no Gateway the browsers are told, and the page recovers when it comes back."""

    def test_unavailable_then_ok_when_a_gateway_appears(self) -> None:
        """I-WS-10: ``unavailable`` while nothing answers, then the real statistics once a Gateway exists."""
        directory = tempfile.TemporaryDirectory()
        stack = Stack()
        try:
            config = web_helpers.write_config(
                directory.name, {"GATEWAYS": "localhost:1", "GATEWAY_ROUNDS": "1", "STATS_RETRY": "0.2"}
            )
            app = create_app(config)
            client = TestClient(app, raise_server_exceptions=False)
            with client.websocket_connect("/ws/stats") as session:
                listener = web_helpers.Listener(session)
                down = listener.wait_for(is_unavailable, 20)
                self.assertIsNotNone(down)
                web_helpers.write_config(
                    directory.name, {"GATEWAYS": stack.gateway_address, "GATEWAY_ROUNDS": "1", "STATS_RETRY": "0.2"}
                )
                self.assertIsNotNone(listener.wait_for(has_two_barrels, 30))
            app.state.hub.stop()
        finally:
            stack.stop()
            directory.cleanup()


if __name__ == "__main__":
    unittest.main()
