"""Test that taking a Barrel out of the config disconnects the Gateway, the Downloader and the other Barrels from it."""

import tempfile
import time
import unittest
from concurrent import futures
from pathlib import Path

import grpc
import helpers
from google.protobuf import empty_pb2

from services.barrel.barrel import Barrel
from services.common.config.config import Config
from services.common.config.resources import Resources
from services.common.rpc.call_context import CallContext
from services.downloader.components.outbox import Outbox
from services.downloader.types.parsed_page import ParsedPage
from services.gateway.gateway import Gateway
from stubs.proto import googol_pb2, googol_pb2_grpc

CONTEXT = helpers.FakeContext()


class CountingBarrel(Barrel):
    """A Barrel that counts the calls it receives from the others.

    Attributes:
        calls (dict[str, int]): How many times each RPC was called on it.
    """

    def __init__(self, address: str, path: str, config: Config) -> None:
        """Open the Barrel and start counting.

        Args:
            address (str): This barrel's host:port.
            path (str): Its ZODB file.
            config (Config): The configuration.
        """
        self.calls = {"Search": 0, "IndexPages": 0, "Fingerprints": 0}
        super().__init__(address, path, config)

    def Search(self, request: googol_pb2.BarrelSearchRequest, context: CallContext) -> googol_pb2.SearchResponse:
        """Count a search, then answer it.

        Args:
            request (googol_pb2.BarrelSearchRequest): The terms.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.SearchResponse: The Barrel's answer.
        """
        self.calls["Search"] += 1
        return super().Search(request, context)

    def IndexPages(self, request: googol_pb2.PageList, context: CallContext) -> empty_pb2.Empty:
        """Count a batch of pages, then store it.

        Args:
            request (googol_pb2.PageList): The pages.
            context (grpc.ServicerContext): The call.

        Returns:
            google.protobuf.empty_pb2.Empty: The ACK.
        """
        self.calls["IndexPages"] += 1
        return super().IndexPages(request, context)

    def Fingerprints(self, request: empty_pb2.Empty, context: CallContext) -> googol_pb2.FingerprintsResponse:
        """Count a sync round of a peer, then answer it.

        Args:
            request (google.protobuf.empty_pb2.Empty): Nothing.
            context (grpc.ServicerContext): The call.

        Returns:
            googol_pb2.FingerprintsResponse: The fingerprints.
        """
        self.calls["Fingerprints"] += 1
        return super().Fingerprints(request, context)


class ConfigRemovalTest(unittest.TestCase):
    """Two real Barrels, A and B, both running all the time; B is taken out of BARRELS while they run."""

    def setUp(self) -> None:
        """Reserve a port for each Barrel, write the config that lists both, and start them."""
        self.directory = tempfile.TemporaryDirectory()
        self.servers = {}
        self.barrels = {}
        self.addresses = {}
        for name in ("a", "b"):
            server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
            self.addresses[name] = "localhost:%d" % server.add_insecure_port("localhost:0")
            self.servers[name] = server
        self.config_path = Path(self.directory.name) / "googol.properties"
        self.write_config([self.addresses["a"], self.addresses["b"]])
        self.config = Config(self.config_path)
        self.resources = Resources(self.config)
        for name in ("a", "b"):
            path = str(Path(self.directory.name) / (name + ".fs"))
            barrel = CountingBarrel(self.addresses[name], path, self.config)
            googol_pb2_grpc.add_BarrelServicer_to_server(barrel, self.servers[name])
            self.servers[name].start()
            self.barrels[name] = barrel

    def tearDown(self) -> None:
        """Stop the servers, close the indexes and remove the folder."""
        for name in ("a", "b"):
            self.barrels[name].sync_interval = 3600
            self.servers[name].stop(0).wait()
            self.barrels[name].index.close()
        self.directory.cleanup()

    def write_config(self, barrels: list[str]) -> None:
        """Write the config with these Barrels in BARRELS.

        Args:
            barrels (list[str]): host:port of each Barrel that is part of the system.
        """
        text = "BARREL_TIMEOUT=2\nHEARTBEAT_INTERVAL=60\nSYNC_INTERVAL=0.2\nGATEWAYS=\nBARRELS=%s\n"
        helpers.write_config(self.config_path, text % ",".join(barrels))

    def remove_b(self) -> None:
        """Take B out of BARRELS (its process keeps running)."""
        self.write_config([self.addresses["a"]])

    def test_gateway_stops_searching_a_barrel_removed_from_the_config(self) -> None:
        """Both Barrels get searches; after B leaves the config every search goes to A, though B still runs."""
        gateway = Gateway(lambda: self.resources.every("barrels"), heartbeat_interval=60, barrel_timeout=2)
        request = googol_pb2.SearchRequest(query="coimbra", page=0)
        for _ in range(10):
            gateway.Search(request, CONTEXT)
        self.assertGreater(self.barrels["a"].calls["Search"], 0)
        self.assertGreater(self.barrels["b"].calls["Search"], 0)
        self.remove_b()
        before = dict(self.barrels["b"].calls)
        for _ in range(10):
            gateway.Search(request, CONTEXT)
        self.assertEqual(self.barrels["b"].calls["Search"], before["Search"])

    def test_downloader_stops_writing_to_a_barrel_removed_from_the_config(self) -> None:
        """Pages go to both Barrels; after B leaves the config they only go to A, though B still runs."""
        outbox = Outbox(lambda: self.resources.every("barrels"), 2, 5, 30, min_barrels=helpers.one)
        self.assertTrue(outbox.deliver(helpers.PAGE))
        self.assertEqual(self.barrels["b"].calls["IndexPages"], 1)
        self.remove_b()
        other: ParsedPage = {**helpers.PAGE, "url": "http://site.test/other"}
        self.assertTrue(outbox.deliver(other))
        self.assertEqual(self.barrels["b"].calls["IndexPages"], 1)
        self.assertEqual(self.barrels["a"].calls["IndexPages"], 2)

    def test_other_barrels_stop_syncing_with_a_barrel_removed_from_the_config(self) -> None:
        """A asks B for its fingerprints every round; after B leaves the config it does not any more."""
        time.sleep(0.6)  # a few sync rounds (0.2 s each)
        self.assertGreater(self.barrels["b"].calls["Fingerprints"], 0)
        self.remove_b()
        time.sleep(0.5)  # a round that was already running ends
        settled = self.barrels["b"].calls["Fingerprints"]
        time.sleep(0.8)
        self.assertEqual(self.barrels["b"].calls["Fingerprints"], settled)

    def test_removed_barrel_stops_pulling_from_the_others(self) -> None:
        """B no longer takes part either: once it is out of the config it stops asking A for fingerprints."""
        time.sleep(0.6)
        self.assertGreater(self.barrels["a"].calls["Fingerprints"], 0)
        self.remove_b()
        time.sleep(0.5)
        settled = self.barrels["a"].calls["Fingerprints"]
        time.sleep(0.8)
        self.assertEqual(self.barrels["a"].calls["Fingerprints"], settled)


if __name__ == "__main__":
    unittest.main()
