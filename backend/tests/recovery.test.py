"""Test of the whole recovery path over real gRPC: a Barrel dies, is expelled, comes back, is readmitted and catches up."""

import tempfile
import time
import unittest
from concurrent import futures
from pathlib import Path

import grpc

import helpers
import services.downloader.components.publisher as publisher_module
from services.barrel.barrel import Barrel
from services.common.config.config import Config
from services.downloader.components.publisher import Publisher
from stubs.proto import googol_pb2_grpc


def page(number):
    """Build a crawled page.

    Args:
        number (int): Makes the URL unique.

    Returns:
        dict: {url, title, snippet, words, links}, as web.parse returns it.
    """
    return {
        "url": "http://site.test/%d" % number,
        "title": "t",
        "snippet": "s",
        "words": ["coimbra"],
        "links": [],
    }


class RecoveryTest(unittest.TestCase):
    """Two real Barrels A and B, and a Publisher whose pool is both."""

    def setUp(self):
        """Reserve a port for each Barrel, write the config that lists both, and start them."""
        self.directory = tempfile.TemporaryDirectory()
        self.original_gap = publisher_module.ROUND_GAP
        publisher_module.ROUND_GAP = 0  # every failure counts: the test delivers back to back
        self.servers = {}
        self.barrels = {}
        self.addresses = {}
        self.dead = set()
        for name in ("a", "b"):
            server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
            self.addresses[name] = "localhost:%d" % server.add_insecure_port("localhost:0")
            self.servers[name] = server
        self.config_path = Path(self.directory.name) / "googol.properties"
        config = "BARREL_TIMEOUT=2\nHEARTBEAT_INTERVAL=60\nSYNC_INTERVAL=0.2\nGATEWAYS=\nBARRELS=%s,%s\n"
        helpers.write_config(self.config_path, config % (self.addresses["a"], self.addresses["b"]))
        for name in ("a", "b"):
            self.start(name, self.servers[name])

    def tearDown(self):
        """Stop what is still running, close the indexes and restore the module's ROUND_GAP."""
        for name in ("a", "b"):
            if name not in self.dead:
                self.kill(name)
        self.directory.cleanup()
        publisher_module.ROUND_GAP = self.original_gap

    def start(self, name, server):
        """Start a Barrel on its reserved port, with its own index file.

        Args:
            name (str): "a" or "b".
            server (grpc.Server): A server already bound to the Barrel's port.
        """
        path = str(Path(self.directory.name) / (name + ".fs"))
        barrel = Barrel(self.addresses[name], path, Config(self.config_path))
        googol_pb2_grpc.add_BarrelServicer_to_server(barrel, server)
        server.start()
        self.servers[name] = server
        self.barrels[name] = barrel
        self.dead.discard(name)

    def kill(self, name):
        """Stop a Barrel's server and close its index, as a crash would end it.

        Args:
            name (str): "a" or "b".
        """
        barrel = self.barrels[name]
        barrel.sync_interval = 3600  # its old threads must not touch the closed index
        barrel.peer_sync.peers = list
        self.servers[name].stop(0).wait()
        barrel.index.close()
        self.dead.add(name)

    def restart(self, name):
        """Start the Barrel again on the same port, with the same index file.

        Args:
            name (str): "a" or "b".
        """
        server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
        port = server.add_insecure_port(self.addresses[name])
        self.assertEqual(port, int(self.addresses[name].rpartition(":")[2]))
        self.start(name, server)

    def wait_until(self, condition):
        """Wait up to 10 seconds for a condition.

        Args:
            condition (Callable[[], bool]): What to wait for.

        Returns:
            bool: Whether it became true in time.
        """
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            time.sleep(0.1)
        return condition()

    def test_barrel_dies_is_expelled_comes_back_and_catches_up(self):
        """Indexing goes on without B, B returns to the pool when it answers, and ends with every page."""
        publisher = Publisher(lambda: [self.addresses["a"], self.addresses["b"]], 1, 2, 0)
        self.assertTrue(publisher.deliver(page(1)))
        self.kill("b")
        self.assertFalse(publisher.deliver(page(2)))  # B does not answer: failure 1 of 2
        self.assertFalse(publisher.deliver(page(2)))  # failure 2: B is expelled
        self.assertIn(self.addresses["b"], publisher.expelled)
        self.assertTrue(publisher.deliver(page(2)))  # indexing goes on with A alone
        self.assertTrue(publisher.deliver(page(3)))
        self.assertEqual(self.barrels["a"].index.size(), 3)

        self.restart("b")  # back, with only the page it had
        self.assertTrue(
            self.wait_until(lambda: publisher.deliver(page(4)) and not publisher.expelled),
            "B was not readmitted to the pool",
        )
        self.assertTrue(
            self.wait_until(lambda: self.barrels["b"].index.size() == 4),
            "B did not catch up",
        )
        self.assertEqual(self.barrels["b"].index.fingerprints(), self.barrels["a"].index.fingerprints())


if __name__ == "__main__":
    unittest.main()
