"""Tests of split_config_flag: the optional --config flag of every entry point."""

import unittest
from pathlib import Path

from services.common.config.config_flag import split_config_flag

DEFAULT = Path("default.properties")
CUSTOM = Path("custom.properties")


class ConfigFlagTest(unittest.TestCase):
    """The flag picks the file and leaves the other arguments alone."""

    def test_no_flag_keeps_default_and_arguments(self) -> None:
        """Without the flag the default file is used and the arguments are untouched."""
        self.assertEqual(split_config_flag(["localhost:9090"], DEFAULT), (DEFAULT, ["localhost:9090"]))

    def test_flag_with_separate_value(self) -> None:
        """`--config FILE` names the file, before or after the address."""
        self.assertEqual(split_config_flag(["--config", "custom.properties", "h:1"], DEFAULT), (CUSTOM, ["h:1"]))
        self.assertEqual(split_config_flag(["h:1", "--config", "custom.properties"], DEFAULT), (CUSTOM, ["h:1"]))

    def test_flag_with_equals(self) -> None:
        """`--config=FILE` works like the two-word form."""
        self.assertEqual(split_config_flag(["--config=custom.properties"], DEFAULT), (CUSTOM, []))

    def test_missing_value_exits(self) -> None:
        """A flag with no file after it ends the program with a message."""
        with self.assertRaises(SystemExit):
            split_config_flag(["h:1", "--config"], DEFAULT)
        with self.assertRaises(SystemExit):
            split_config_flag(["--config="], DEFAULT)


if __name__ == "__main__":
    unittest.main()
