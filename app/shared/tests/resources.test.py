"""Tests of Resources: the instances listed by host:port (any number of them, changed at runtime)."""

import tempfile
import unittest
from pathlib import Path

import shared_helpers

from services.common.config.config import Config
from services.common.config.resources import Resources

CONTENT = """GATEWAYS=localhost:1,localhost:2
BARRELS=localhost:10,localhost:11,localhost:12
"""


class ResourcesTest(unittest.TestCase):
    """Resources answers which instances exist."""

    def setUp(self) -> None:
        """Write a config with two Gateways and three Barrels."""
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "googol.properties"
        shared_helpers.write_config(self.path, CONTENT)
        self.resources = Resources(Config(self.path))

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def test_every_instance_of_a_kind(self) -> None:
        """every() lists all the instances of a kind, in the config's order."""
        self.assertEqual(self.resources.every("gateways"), ["localhost:1", "localhost:2"])
        self.assertEqual(self.resources.every("barrels"), ["localhost:10", "localhost:11", "localhost:12"])

    def test_a_repeated_instance_appears_once(self) -> None:
        """An address listed twice is one instance, in first-seen order."""
        shared_helpers.write_config(self.path, "GATEWAYS=localhost:1\nBARRELS=localhost:10,localhost:11,localhost:10\n")
        self.assertEqual(self.resources.every("barrels"), ["localhost:10", "localhost:11"])

    def test_adding_an_instance_at_runtime(self) -> None:
        """A Barrel added to the file is used by the next call, with nothing restarted."""
        shared_helpers.write_config(self.path, CONTENT.replace("localhost:12\n", "localhost:12,localhost:13\n", 1))
        self.assertIn("localhost:13", self.resources.every("barrels"))

    def test_zero_instances(self) -> None:
        """An empty list is a valid state (the system must cope with zero Barrels)."""
        shared_helpers.write_config(self.path, "GATEWAYS=localhost:1\nBARRELS=\n")
        self.assertEqual(self.resources.every("barrels"), [])

    def test_missing_list(self) -> None:
        """A kind with no key in the file raises KeyError."""
        shared_helpers.write_config(self.path, "GATEWAYS=localhost:1\n")
        with self.assertRaises(KeyError):
            self.resources.every("barrels")


if __name__ == "__main__":
    unittest.main()
