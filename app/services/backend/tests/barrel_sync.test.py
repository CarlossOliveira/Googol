"""Tests of the Barrel's side of the sync: its PeerSync RPCs, a new barrel catching up, and heartbeats held back."""

import tempfile
import threading
import time
import unittest
from concurrent import futures
from pathlib import Path

import grpc
import helpers
from google.protobuf import empty_pb2

from services.barrel.barrel import Barrel
from services.barrel.components.index import GROUPS
from services.barrel.components.peer_sync import BATCH
from services.common.text.words import words
from stubs.proto import googol_pb2, googol_pb2_grpc

CONTEXT = helpers.FakeContext()


def add_page(barrel: Barrel, url: str, text: str) -> None:
    """Store a page on a barrel and commit it.

    Args:
        barrel (Barrel): The barrel.
        url (str): The page's URL.
        text (str): Its text (split with words()).
    """
    barrel.index.add_pending(url, "title " + url, "snippet of " + url, words(text), [])
    barrel.index.commit(url)


class BrokenThenFine(googol_pb2_grpc.BarrelServicer):
    """A barrel service whose Fingerprints answers the wrong number of groups, until it is fixed.

    Attributes:
        fixed (bool): If True it answers GROUPS zeros (equal to an empty barrel's), otherwise 3 numbers.
    """

    def __init__(self) -> None:
        """Start broken."""
        self.fixed = False

    def Fingerprints(self, request: empty_pb2.Empty, context: grpc.ServicerContext) -> googol_pb2.FingerprintsResponse:
        """Answer fingerprints that the PeerSync of an empty barrel refuses, or accepts once fixed.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.FingerprintsResponse: 3 numbers while broken, GROUPS zeros after.
        """
        if self.fixed:
            return googol_pb2.FingerprintsResponse(groups=[0] * GROUPS)
        return googol_pb2.FingerprintsResponse(groups=[0, 0, 0])


class FakeGateway(googol_pb2_grpc.GatewayStub):
    """A GatewayStub that records the heartbeats.

    Attributes:
        beat (threading.Event): Set at the first heartbeat.
        addresses (list[str]): The barrel address of each heartbeat.
    """

    def __init__(self) -> None:
        """Start without heartbeats."""
        self.beat = threading.Event()
        self.addresses: list[str] = []

    def RegisterBarrel(
        self, request: googol_pb2.RegisterBarrelRequest, timeout: float | None = None
    ) -> empty_pb2.Empty:
        """Record a heartbeat.

        Args:
            request (googol_pb2.RegisterBarrelRequest): The barrel's address.
            timeout (float | None): Ignored.

        Returns:
            google.protobuf.empty_pb2.Empty: Nothing.
        """
        self.addresses.append(request.address)
        self.beat.set()
        return empty_pb2.Empty()


class BarrelRpcTest(unittest.TestCase):
    """The RPCs the other barrels use to sync."""

    def setUp(self) -> None:
        """Start one barrel."""
        self.directory = tempfile.TemporaryDirectory()
        self.barrel, self.server, self.address = helpers.start_barrel(self.directory.name, "a")

    def tearDown(self) -> None:
        """Stop the server, close the index and remove the folder."""
        self.server.stop(0).wait()
        self.barrel.index.close()
        self.directory.cleanup()

    def test_fingerprints_cover_every_group(self) -> None:
        """GROUPS numbers, all zero when empty and not all zero after a commit."""
        empty = self.barrel.Fingerprints(empty_pb2.Empty(), CONTEXT)
        self.assertEqual(list(empty.groups), [0] * GROUPS)
        add_page(self.barrel, "http://site.test/a", "coimbra")
        after = self.barrel.Fingerprints(empty_pb2.Empty(), CONTEXT)
        self.assertEqual(len(after.groups), GROUPS)
        self.assertNotEqual(list(after.groups), [0] * GROUPS)

    def test_group_out_of_range_is_refused(self) -> None:
        """A group below 0 or from GROUPS up is INVALID_ARGUMENT."""
        for group in (-1, GROUPS):
            with self.assertRaises(helpers.Aborted) as caught:
                self.barrel.GroupUrls(googol_pb2.GroupRequest(group=group), CONTEXT)
            self.assertEqual(caught.exception.code, grpc.StatusCode.INVALID_ARGUMENT)

    def test_get_pages_returns_whole_pages_and_skips_unknown(self) -> None:
        """A committed page comes whole; an unknown URL is skipped."""
        add_page(self.barrel, "http://site.test/a", "uma pagina de coimbra")
        request = googol_pb2.UrlList(urls=["http://site.test/a", "http://site.test/unknown"])
        response = self.barrel.GetPages(request, CONTEXT)
        self.assertEqual(len(response.pages), 1)
        page = response.pages[0]
        self.assertEqual(page.url, "http://site.test/a")
        self.assertEqual(list(page.words), ["uma", "pagina", "de", "coimbra"])

    def test_known_answers_only_the_committed_urls_in_order(self) -> None:
        """Known keeps the committed URLs, in the order asked; unknown ones and a page only pending are left out."""
        add_page(self.barrel, "http://site.test/a", "um")
        add_page(self.barrel, "http://site.test/b", "dois")
        self.barrel.index.add_pending("http://site.test/p", "t", "s", ["tres"], [])
        asked = ["http://site.test/b", "http://site.test/unknown", "http://site.test/p", "http://site.test/a"]
        response = self.barrel.Known(googol_pb2.UrlList(urls=asked), CONTEXT)
        self.assertEqual(list(response.urls), ["http://site.test/b", "http://site.test/a"])

    def test_known_refuses_more_than_a_batch(self) -> None:
        """Known with more than KNOWN_BATCH URLs is INVALID_ARGUMENT."""
        urls = []
        for i in range(self.barrel.known_batch + 1):
            urls.append("http://site.test/%d" % i)
        with self.assertRaises(helpers.Aborted) as caught:
            self.barrel.Known(googol_pb2.UrlList(urls=urls), CONTEXT)
        self.assertEqual(caught.exception.code, grpc.StatusCode.INVALID_ARGUMENT)

    def test_get_pages_refuses_more_than_a_batch(self) -> None:
        """Asking for more than BATCH pages at once is INVALID_ARGUMENT (the answer could pass the gRPC limit)."""
        urls = []
        for i in range(BATCH + 1):
            urls.append("http://site.test/%d" % i)
        with self.assertRaises(helpers.Aborted) as caught:
            self.barrel.GetPages(googol_pb2.UrlList(urls=urls), CONTEXT)
        self.assertEqual(caught.exception.code, grpc.StatusCode.INVALID_ARGUMENT)


class NewBarrelTest(unittest.TestCase):
    """A barrel that starts empty catches up by itself, and keeps catching up."""

    def setUp(self) -> None:
        """Start barrel A with five pages, in its own folder."""
        self.directory_a = tempfile.TemporaryDirectory()
        self.directory_b = tempfile.TemporaryDirectory()
        self.barrel_a, self.server_a, self.address_a = helpers.start_barrel(self.directory_a.name, "a")
        for i in range(5):
            add_page(self.barrel_a, "http://site.test/%d" % i, "coimbra")
        self.barrel_b: Barrel | None = None
        self.server_b: grpc.Server | None = None

    def tearDown(self) -> None:
        """Stop the servers, close the indexes and remove the folders."""
        self.server_a.stop(0).wait()
        self.barrel_a.index.close()
        if self.barrel_b is not None and self.server_b is not None:
            self.server_b.stop(0).wait()
            self.barrel_b.index.close()
        self.directory_b.cleanup()
        self.directory_a.cleanup()

    @property
    def b(self) -> Barrel:
        """Return barrel B, once started."""
        assert self.barrel_b is not None
        return self.barrel_b

    def start_b(self) -> None:
        """Start barrel B, empty, whose only peer is A, syncing every 0.2 s."""
        config = "BARREL_TIMEOUT=2\nHEARTBEAT_INTERVAL=60\nSYNC_INTERVAL=0.2\nGATEWAYS=\nBARRELS={address},%s\n"
        self.barrel_b, self.server_b, _ = helpers.start_barrel(self.directory_b.name, "b", config % self.address_a)

    def test_new_barrel_has_the_pages_when_it_becomes_ready(self) -> None:
        """By the time the first round completes (ready), B has all of A's pages."""
        self.start_b()
        self.assertTrue(self.b.ready.wait(5))
        self.assertEqual(self.b.index.size(), 5)
        self.assertEqual(self.b.index.fingerprints(), self.barrel_a.index.fingerprints())

    def test_no_round_runs_without_a_reason(self) -> None:
        """Once ready, B does not sync by itself: a page A gets later stays missing until a Resync."""
        self.start_b()
        self.assertTrue(self.b.ready.wait(5))
        add_page(self.barrel_a, "http://site.test/late", "coimbra")
        time.sleep(0.8)  # several SYNC_INTERVALs
        self.assertEqual(self.b.index.size(), 5)

    def test_resync_fetches_the_missed_pages(self) -> None:
        """Resync (what a Downloader sends when it readmits B) makes B fetch what it missed, nothing restarted."""
        self.start_b()
        self.assertTrue(self.b.ready.wait(5))
        add_page(self.barrel_a, "http://site.test/late", "coimbra")
        self.b.Resync(empty_pb2.Empty(), CONTEXT)
        deadline = time.monotonic() + 5
        while self.b.index.size() < 6 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.b.index.size(), 6)


class HeartbeatGateTest(unittest.TestCase):
    """A barrel sends no heartbeat until its first sync round has completed."""

    def setUp(self) -> None:
        """Start a fake peer that is broken, and remember what to stop."""
        self.directory = tempfile.TemporaryDirectory()
        self.peer = BrokenThenFine()
        self.peer_server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
        googol_pb2_grpc.add_BarrelServicer_to_server(self.peer, self.peer_server)
        self.peer_address = "localhost:%d" % self.peer_server.add_insecure_port("localhost:0")
        self.peer_server.start()
        self.barrel: Barrel | None = None
        self.server: grpc.Server | None = None

    def tearDown(self) -> None:
        """Stop the servers, close the index and remove the folder."""
        self.peer_server.stop(0).wait()
        if self.barrel is not None and self.server is not None:
            self.server.stop(0).wait()
            self.barrel.index.close()
        self.directory.cleanup()

    @property
    def started(self) -> Barrel:
        """Return the barrel under test, once started."""
        assert self.barrel is not None
        return self.barrel

    def test_no_heartbeat_until_the_first_sync_completes(self) -> None:
        """While the peer fails halfway the barrel is not ready and the Gateway hears nothing; once fine, at once."""
        config = "BARREL_TIMEOUT=2\nHEARTBEAT_INTERVAL=0.1\nSYNC_INTERVAL=0.2\nGATEWAYS=gw:1\nBARRELS={address},%s\n"
        self.barrel, self.server, address = helpers.start_barrel(self.directory.name, "b", config % self.peer_address)
        gateway = FakeGateway()
        self.started.gateways = helpers.FakeStubs({"gw:1": gateway})
        time.sleep(0.6)  # several heartbeat intervals and sync rounds
        self.assertFalse(self.started.ready.is_set())
        self.assertEqual(gateway.addresses, [])
        self.peer.fixed = True
        self.assertTrue(gateway.beat.wait(5))
        self.assertTrue(self.started.ready.is_set())
        self.assertEqual(gateway.addresses[0], address)

    def test_barrel_without_peers_is_ready_and_sends_heartbeats(self) -> None:
        """A lone barrel has nobody to wait for: it becomes ready and the Gateway hears it."""
        config = "BARREL_TIMEOUT=2\nHEARTBEAT_INTERVAL=0.1\nSYNC_INTERVAL=0.2\nGATEWAYS=gw:1\nBARRELS={address}\n"
        self.barrel, self.server, address = helpers.start_barrel(self.directory.name, "b", config)
        gateway = FakeGateway()
        self.started.gateways = helpers.FakeStubs({"gw:1": gateway})
        self.assertTrue(self.started.ready.wait(5))
        self.assertTrue(gateway.beat.wait(5))
        self.assertEqual(gateway.addresses[0], address)

    def test_barrel_taken_out_of_barrels_disconnects_and_returns_when_listed(self) -> None:
        """Out of BARRELS a running barrel sends no heartbeats and is no longer ready; listed again, it is back."""
        config = "BARREL_TIMEOUT=2\nHEARTBEAT_INTERVAL=0.1\nSYNC_INTERVAL=0.2\nGATEWAYS=gw:1\nBARRELS={address}\n"
        gateway = FakeGateway()
        self.barrel, self.server, address = helpers.start_barrel(self.directory.name, "b", config)
        self.started.gateways = helpers.FakeStubs({"gw:1": gateway})
        self.assertTrue(gateway.beat.wait(5))
        config_path = Path(self.directory.name) / "googol.properties"

        helpers.write_config(config_path, config.format(address="localhost:1"))  # B is no longer listed
        time.sleep(0.5)  # a heartbeat or sync round that was already running ends
        self.assertFalse(self.started.ready.is_set())
        sent = len(gateway.addresses)
        time.sleep(0.5)
        self.assertEqual(len(gateway.addresses), sent)

        helpers.write_config(config_path, config.format(address=address))  # listed again
        deadline = time.monotonic() + 5
        while len(gateway.addresses) == sent and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertGreater(len(gateway.addresses), sent)
        self.assertTrue(self.started.ready.is_set())


if __name__ == "__main__":
    unittest.main()
