"""Tests of RobotsCheck: a worker's own cache, then the Gateway's, and a download only for a site nobody has."""

import threading
import time
import unittest

import helpers

from services.downloader.components.robots_check import RobotsCheck
from services.gateway.components.robots import Robots
from stubs.proto import googol_pb2, googol_pb2_grpc

RULES = b"User-agent: *\nDisallow: /private\n"


class GatewayWithRobots(googol_pb2_grpc.GatewayStub):
    """A GatewayStub that answers GetRobots and PublishRobots with a real Robots store.

    Attributes:
        robots (Robots): The store.
        published (list[tuple[str, int]]): (site, status) of each PublishRobots, in order.
        asked (int): How many GetRobots calls were made.
    """

    def __init__(self) -> None:
        """Start with an empty store."""
        self.robots = Robots()
        self.published: list[tuple[str, int]] = []
        self.asked = 0

    def GetRobots(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> googol_pb2.RobotsResponse:
        """Answer from the store.

        Args:
            request (googol_pb2.UrlRequest): A URL of the site.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.RobotsResponse: known, and the status and body if so.
        """
        self.asked += 1
        file = self.robots.get(request.url)
        if file is None:
            return googol_pb2.RobotsResponse(known=False)
        return googol_pb2.RobotsResponse(known=True, status=file[0], text=file[1])

    def PublishRobots(self, request: googol_pb2.RobotsRequest, timeout: float | None = None) -> None:
        """Keep the file in the store.

        Args:
            request (googol_pb2.RobotsRequest): The site, status and body.
            timeout (float | None): Ignored.
        """
        self.published.append((request.site, request.status))
        self.robots.store(request.site, request.status, request.text)


class RobotsCheckTest(unittest.TestCase):
    """RobotsCheck asks as little as it can: its own rules, the Gateway's file, a download, in that order."""

    def setUp(self) -> None:
        """A local site with a robots.txt, a Gateway with an empty store and a RobotsCheck."""
        routes = {"/robots.txt": (200, "text/plain", RULES)}
        self.server, self.base, self.hits = helpers.start_web_server(routes)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.routes = routes
        self.gateway = GatewayWithRobots()
        self.check = RobotsCheck(2, 1, "test-agent")

    def test_new_site_is_downloaded_published_and_applied(self) -> None:
        """The first URL of a site downloads its robots.txt, publishes it and is answered by its rules."""
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/private/x"))
        self.assertEqual(self.gateway.published, [(self.base, 200)])
        self.assertEqual(self.hits["/robots.txt"], 1)

    def test_site_the_gateway_has_is_not_downloaded_again(self) -> None:
        """Once any worker published the file, another worker (a new RobotsCheck) takes it from the Gateway."""
        self.check.allowed(self.gateway, self.base + "/a")
        other_worker = RobotsCheck(2, 1, "test-agent")
        self.assertTrue(other_worker.allowed(self.gateway, self.base + "/public"))
        self.assertFalse(other_worker.allowed(self.gateway, self.base + "/private/y"))
        self.assertEqual(self.hits["/robots.txt"], 1)
        self.assertEqual(len(self.gateway.published), 1)

    def test_known_site_costs_no_call_at_all(self) -> None:
        """After the first URL of a site the worker keeps the rules: the next URLs ask neither the Gateway nor the site."""
        self.check.allowed(self.gateway, self.base + "/a")
        asked = self.gateway.asked
        for path in ("/b", "/c", "/private/d"):
            self.check.allowed(self.gateway, self.base + path)
        self.assertEqual(self.gateway.asked, asked)
        self.assertEqual(self.hits["/robots.txt"], 1)

    def test_local_rules_expire(self) -> None:
        """After the local time to live the worker asks the Gateway again (which still has the file: no download)."""
        self.check.allowed(self.gateway, self.base + "/a")
        rules, _ = self.check.rules[self.base]
        self.check.rules[self.base] = (rules, 0)  # expired
        asked = self.gateway.asked
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/private/x"))
        self.assertEqual(self.gateway.asked, asked + 1)
        self.assertEqual(self.hits["/robots.txt"], 1)

    def test_site_without_robots_txt_is_open_and_published(self) -> None:
        """A 404 is published too (the other Downloaders learn the site has no rules), and everything is allowed."""
        del self.routes["/robots.txt"]
        self.assertTrue(self.check.allowed(self.gateway, self.base + "/private/x"))
        self.assertEqual(self.gateway.published, [(self.base, 404)])

    def test_forbidden_robots_txt_closes_the_site(self) -> None:
        """A 403 on robots.txt is read as "keep out", and published."""
        self.routes["/robots.txt"] = (403, "text/plain", b"no")
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/anything"))
        self.assertEqual(self.gateway.published, [(self.base, 403)])

    def test_unreadable_robots_txt_closes_the_url_and_publishes_nothing(self) -> None:
        """A 503 refuses the URL and is not published nor kept, so the next URL of the site tries the download again."""
        self.routes["/robots.txt"] = (503, "text/plain", b"down")
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/a"))
        self.assertFalse(self.check.allowed(self.gateway, self.base + "/b"))
        self.assertEqual(self.gateway.published, [])
        self.assertEqual(self.hits["/robots.txt"], 2)

    def test_unreachable_site_is_closed_and_publishes_nothing(self) -> None:
        """A site that refuses the connection is not crawled, and nothing is published."""
        self.assertFalse(self.check.allowed(self.gateway, "http://localhost:1/page"))
        self.assertEqual(self.gateway.published, [])


class SlowGateway(GatewayWithRobots):
    """A Gateway whose GetRobots takes a moment, so workers that ask at once really overlap."""

    def GetRobots(self, request: googol_pb2.UrlRequest, timeout: float | None = None) -> googol_pb2.RobotsResponse:
        """Wait a little, then answer like GatewayWithRobots.

        Args:
            request (googol_pb2.UrlRequest): A URL of the site.
            timeout (float | None): Ignored.

        Returns:
            googol_pb2.RobotsResponse: known, and the status and body if so.
        """
        time.sleep(0.2)
        return super().GetRobots(request, timeout)


class SharedTest(unittest.TestCase):
    """One RobotsCheck shared by the workers of a Downloader: a site costs one Gateway call, however many ask."""

    def test_workers_meeting_the_same_new_site_load_it_once(self) -> None:
        """Nine threads check URLs of one new site at once: one GetRobots, one download, one PublishRobots."""
        routes = {"/robots.txt": (200, "text/plain", RULES)}
        server, base, hits = helpers.start_web_server(routes)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        gateway = SlowGateway()
        check = RobotsCheck(2, 1, "test-agent")
        answers = []
        answers_lock = threading.Lock()

        def worker_checks(path: str) -> None:
            """Check one URL of the site and record the answer.

            Args:
                path (str): The URL's path.
            """
            answer = check.allowed(gateway, base + path)
            with answers_lock:
                answers.append((path, answer))

        threads = []
        for i in range(8):
            threads.append(threading.Thread(target=worker_checks, args=("/private/%d" % i,)))
        threads.append(threading.Thread(target=worker_checks, args=("/public",)))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(gateway.asked, 1)
        self.assertEqual(hits["/robots.txt"], 1)
        self.assertEqual(len(gateway.published), 1)
        self.assertEqual(len(answers), 9)
        for path, answer in answers:
            self.assertEqual(answer, path == "/public", path)


if __name__ == "__main__":
    unittest.main()
