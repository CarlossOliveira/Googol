"""Tests of Config: googol.properties, re-read while the system runs (instances added without a restart)."""

import os
import tempfile
import unittest
from pathlib import Path

import helpers

from services.common.config.config import Config

CONTENT = """# a comment
! another comment
A=1
B = x , y ,, z
EMPTY=

URL=http://host:80/a=b
"""


class ConfigTest(unittest.TestCase):
    """Config reads key=value lines and follows the file as it changes."""

    def setUp(self) -> None:
        """Write a config file in a temporary folder."""
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "googol.properties"
        helpers.write_config(self.path, CONTENT)
        self.config = Config(self.path)

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def test_get_strips_spaces_and_skips_comments(self) -> None:
        """Values are stripped; # and ! lines are comments; only the first = splits."""
        self.assertEqual(self.config.get("A"), "1")
        self.assertEqual(self.config.get("B"), "x , y ,, z")
        self.assertEqual(self.config.get("URL"), "http://host:80/a=b")
        self.assertFalse(self.config.has("# a comment"))

    def test_get_list_drops_empty_items(self) -> None:
        """A comma-separated value becomes a list of stripped, non-empty items."""
        self.assertEqual(self.config.get_list("B"), ["x", "y", "z"])
        self.assertEqual(self.config.get_list("EMPTY"), [])

    def test_missing_key(self) -> None:
        """A key that is not there raises KeyError, and has() says False."""
        with self.assertRaises(KeyError):
            self.config.get("NOPE")
        self.assertFalse(self.config.has("NOPE"))
        self.assertTrue(self.config.has("A"))

    def test_changes_are_seen_without_a_restart(self) -> None:
        """A key added or changed in the file is seen by the next get()."""
        self.assertEqual(self.config.get("A"), "1")
        helpers.write_config(self.path, CONTENT + "NEW=localhost:9\n")
        self.assertEqual(self.config.get("NEW"), "localhost:9")
        helpers.write_config(self.path, "A=2\n")
        self.assertEqual(self.config.get("A"), "2")
        self.assertFalse(self.config.has("NEW"))

    def test_file_missing_for_a_moment_keeps_the_last_version(self) -> None:
        """While an editor replaces the file, the last version read is still used."""
        self.assertEqual(self.config.get("A"), "1")
        os.remove(self.path)
        self.assertEqual(self.config.get("A"), "1")

    def test_file_never_read_and_missing(self) -> None:
        """Without a file and without a previous version there is no config at all."""
        config = Config(Path(self.directory.name) / "nothing.properties")
        with self.assertRaises(OSError):
            config.get("A")


if __name__ == "__main__":
    unittest.main()
