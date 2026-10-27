"""Tests of Resources: instances by host:port, pools and assignments (any number of instances, changed at runtime)."""

import tempfile
import unittest
from pathlib import Path


import helpers
from services.common.config.config import Config
from services.common.config.resources import Resources

CONTENT = """GATEWAYS=localhost:1,localhost:2
BARRELS=localhost:10,localhost:11,localhost:12
pool.north=localhost:10,localhost:11
localhost:9301.barrels=pool.north
localhost:9302.barrels=pool.north,localhost:11,localhost:12
localhost:9303.gateways=localhost:2
localhost:9304.barrels=pool.missing
"""


class ResourcesTest(unittest.TestCase):
    """Resources answers which instances each instance uses."""

    def setUp(self):
        """Write a config with two Gateways, three Barrels, a pool and some assignments."""
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "googol.properties"
        helpers.write_config(self.path, CONTENT)
        self.resources = Resources(Config(self.path))

    def tearDown(self):
        """Remove the folder."""
        self.directory.cleanup()

    def test_every_instance_of_a_kind(self):
        """every() lists all the instances of a kind, in the config's order."""
        self.assertEqual(self.resources.every("gateways"), ["localhost:1", "localhost:2"])
        self.assertEqual(self.resources.every("barrels"), ["localhost:10", "localhost:11", "localhost:12"])

    def test_without_assignment_an_instance_uses_all(self):
        """An instance with no assignment uses every instance of the kind."""
        self.assertEqual(self.resources.of("localhost:7777", "barrels"), self.resources.every("barrels"))

    def test_assignment_to_a_pool(self):
        """An assignment to a pool expands to the pool's members."""
        self.assertEqual(self.resources.of("localhost:9301", "barrels"), ["localhost:10", "localhost:11"])

    def test_assignment_mixes_pools_and_instances_without_repeats(self):
        """Pools and single instances can be mixed; a repeated instance appears once, in first-seen order."""
        self.assertEqual(
            self.resources.of("localhost:9302", "barrels"), ["localhost:10", "localhost:11", "localhost:12"]
        )

    def test_assignment_of_another_kind(self):
        """Assignments are per kind: gateways are not barrels."""
        self.assertEqual(self.resources.of("localhost:9303", "gateways"), ["localhost:2"])
        self.assertEqual(self.resources.of("localhost:9303", "barrels"), self.resources.every("barrels"))

    def test_undefined_pool(self):
        """A pool that is not defined raises KeyError."""
        with self.assertRaises(KeyError):
            self.resources.of("localhost:9304", "barrels")

    def test_adding_an_instance_at_runtime(self):
        """A Barrel added to the file is used by the next call, with nothing restarted."""
        helpers.write_config(self.path, CONTENT.replace("localhost:12\n", "localhost:12,localhost:13\n", 1))
        self.assertIn("localhost:13", self.resources.every("barrels"))
        self.assertIn("localhost:13", self.resources.of("localhost:7777", "barrels"))

    def test_zero_instances(self):
        """An empty list is a valid state (the system must cope with zero Barrels)."""
        helpers.write_config(self.path, "GATEWAYS=localhost:1\nBARRELS=\n")
        self.assertEqual(self.resources.every("barrels"), [])


if __name__ == "__main__":
    unittest.main()
