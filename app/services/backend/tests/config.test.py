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


class IncludeTest(unittest.TestCase):
    """A file can include another, and what comes after the include overrides it."""

    def setUp(self) -> None:
        """Make a folder tree like the repo's: a shared file and a service folder that includes it."""
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        (root / "shared").mkdir()
        (root / "service").mkdir()
        self.shared = root / "shared" / "googol.properties"
        self.service = root / "service" / "googol.properties"
        helpers.write_config(self.shared, "A=shared\nB=shared\nLIST=x,y\n")
        helpers.write_config(self.service, "include=../shared/googol.properties\nB=service\nC=service\n")

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def test_the_service_file_gets_the_shared_values_and_overrides_them(self) -> None:
        """The path is relative to the file that has the include; later lines win; the rest comes from the shared file."""
        config = Config(self.service)
        self.assertEqual(config.get("A"), "shared")
        self.assertEqual(config.get("B"), "service")
        self.assertEqual(config.get("C"), "service")
        self.assertEqual(config.get_list("LIST"), ["x", "y"])

    def test_a_line_before_the_include_is_overridden_by_it(self) -> None:
        """Order is the rule: an include replaces what came before it."""
        helpers.write_config(self.service, "B=service\ninclude=../shared/googol.properties\n")
        self.assertEqual(Config(self.service).get("B"), "shared")

    def test_a_change_in_the_included_file_is_seen_without_a_restart(self) -> None:
        """Adding a Gateway to the shared file reaches the service at its next get()."""
        config = Config(self.service)
        self.assertEqual(config.get("A"), "shared")
        helpers.write_config(self.shared, "A=changed\nNEW=1\n")
        self.assertEqual(config.get("A"), "changed")
        self.assertEqual(config.get("NEW"), "1")

    def test_a_change_in_the_service_file_is_seen_too(self) -> None:
        """The including file is followed as before."""
        config = Config(self.service)
        self.assertEqual(config.get("C"), "service")
        helpers.write_config(self.service, "include=../shared/googol.properties\nC=again\n")
        self.assertEqual(config.get("C"), "again")

    def test_includes_can_be_nested(self) -> None:
        """A file included by an included file is read too."""
        base = Path(self.directory.name) / "shared" / "base.properties"
        helpers.write_config(base, "DEEP=1\nA=base\n")
        helpers.write_config(self.shared, "include=base.properties\nB=shared\n")
        config = Config(self.service)
        self.assertEqual((config.get("DEEP"), config.get("A")), ("1", "base"))

    def test_the_included_file_missing_for_a_moment_keeps_the_last_version(self) -> None:
        """While an editor replaces the shared file, the last version read is used."""
        config = Config(self.service)
        self.assertEqual(config.get("A"), "shared")
        os.remove(self.shared)
        self.assertEqual(config.get("A"), "shared")

    def test_an_included_file_that_was_never_there_is_an_error(self) -> None:
        """With no previous version, a missing shared file is not hidden."""
        os.remove(self.shared)
        with self.assertRaises(OSError):
            Config(self.service).get("A")

    def test_files_that_include_each_other_are_an_error(self) -> None:
        """A circle is refused with a message, not followed for ever."""
        helpers.write_config(self.shared, "include=../service/googol.properties\n")
        with self.assertRaises(ValueError):
            Config(self.service).get("A")


if __name__ == "__main__":
    unittest.main()
