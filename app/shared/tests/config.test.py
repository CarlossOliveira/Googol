"""Tests of Config: googol.properties, re-read while the system runs (instances added without a restart)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import shared_helpers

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
        shared_helpers.write_config(self.path, CONTENT)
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

    def test_matching_quotes_around_a_value_are_removed(self) -> None:
        """One pair of "" or '' is removed (spaces inside stay); other quotes stay."""
        shared_helpers.write_config(
            self.path,
            'Q1="Mozilla/5.0 (X11; Linux)"\nQ2=\'  a b  \'\nQ3="x\'\nQ4=it\'s\nQ5=""\nQ6="\n',
        )
        config = Config(self.path)
        self.assertEqual(config.get("Q1"), "Mozilla/5.0 (X11; Linux)")
        self.assertEqual(config.get("Q2"), "  a b  ")
        self.assertEqual(config.get("Q3"), "\"x'")
        self.assertEqual(config.get("Q4"), "it's")
        self.assertEqual(config.get("Q5"), "")
        self.assertEqual(config.get("Q6"), '"')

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
        shared_helpers.write_config(self.path, CONTENT + "NEW=localhost:9\n")
        self.assertEqual(self.config.get("NEW"), "localhost:9")
        shared_helpers.write_config(self.path, "A=2\n")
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
        shared_helpers.write_config(self.shared, "A=shared\nB=shared\nLIST=x,y\n")
        shared_helpers.write_config(self.service, "include=../shared/googol.properties\nB=service\nC=service\n")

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
        shared_helpers.write_config(self.service, "B=service\ninclude=../shared/googol.properties\n")
        self.assertEqual(Config(self.service).get("B"), "shared")

    def test_a_change_in_the_included_file_is_seen_without_a_restart(self) -> None:
        """Adding a Gateway to the shared file reaches the service at its next get()."""
        config = Config(self.service)
        self.assertEqual(config.get("A"), "shared")
        shared_helpers.write_config(self.shared, "A=changed\nNEW=1\n")
        self.assertEqual(config.get("A"), "changed")
        self.assertEqual(config.get("NEW"), "1")

    def test_a_change_in_the_service_file_is_seen_too(self) -> None:
        """The including file is followed as before."""
        config = Config(self.service)
        self.assertEqual(config.get("C"), "service")
        shared_helpers.write_config(self.service, "include=../shared/googol.properties\nC=again\n")
        self.assertEqual(config.get("C"), "again")

    def test_includes_can_be_nested(self) -> None:
        """A file included by an included file is read too."""
        base = Path(self.directory.name) / "shared" / "base.properties"
        shared_helpers.write_config(base, "DEEP=1\nA=base\n")
        shared_helpers.write_config(self.shared, "include=base.properties\nB=shared\n")
        config = Config(self.service)
        self.assertEqual((config.get("DEEP"), config.get("A")), ("1", "base"))

    def test_several_includes_are_read_in_order(self) -> None:
        """A file can have many ``include`` lines: each is read where it is, so a later file overrides an earlier one."""
        root = Path(self.directory.name)
        shared_helpers.write_config(root / "shared" / "one.properties", "A=one\nONLY_ONE=1\n")
        shared_helpers.write_config(root / "shared" / "two.properties", "A=two\nONLY_TWO=2\n")
        shared_helpers.write_config(
            self.service, "include=../shared/one.properties\ninclude=../shared/two.properties\nC=service\n"
        )
        config = Config(self.service)
        self.assertEqual((config.get("A"), config.get("ONLY_ONE"), config.get("ONLY_TWO")), ("two", "1", "2"))
        shared_helpers.write_config(
            self.service, "include=../shared/two.properties\ninclude=../shared/one.properties\nC=service\n"
        )
        self.assertEqual(config.get("A"), "one")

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
        shared_helpers.write_config(self.shared, "include=../service/googol.properties\n")
        with self.assertRaises(ValueError):
            Config(self.service).get("A")


class EnvironmentTest(unittest.TestCase):
    """A value can take environment variables: ${NAME}, ${NAME:-default} and $$."""

    def setUp(self) -> None:
        """Make a folder for the config files."""
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "googol.properties"

    def tearDown(self) -> None:
        """Remove the folder."""
        self.directory.cleanup()

    def config(self, text: str) -> Config:
        """Write a config file with this text and return a Config on it."""
        shared_helpers.write_config(self.path, text)
        return Config(self.path)

    def test_a_variable_fills_the_value(self) -> None:
        """``${NAME}`` is the variable, alone or inside the value, and several can be in one value."""
        config = self.config("A=${GOOGOL_T_HOST}\nB=http://${GOOGOL_T_HOST}:${GOOGOL_T_PORT}/x\n")
        with mock.patch.dict(os.environ, {"GOOGOL_T_HOST": "10.0.0.5", "GOOGOL_T_PORT": "9090"}):
            self.assertEqual(config.get("A"), "10.0.0.5")
            self.assertEqual(config.get("B"), "http://10.0.0.5:9090/x")

    def test_the_default_is_used_when_the_variable_is_unset_or_empty(self) -> None:
        """``${NAME:-default}`` gives the variable when it has a value, else the default (which may be empty)."""
        config = self.config(
            "A=${GOOGOL_T_NOPE:-fallback}\nB=${GOOGOL_T_SET:-fallback}\nC=${GOOGOL_T_EMPTY:-fallback}\nD=${GOOGOL_T_NOPE:-}\n"
        )
        with mock.patch.dict(os.environ, {"GOOGOL_T_SET": "real", "GOOGOL_T_EMPTY": ""}):
            os.environ.pop("GOOGOL_T_NOPE", None)
            self.assertEqual(config.get("A"), "fallback")
            self.assertEqual(config.get("B"), "real")
            self.assertEqual(config.get("C"), "fallback")
            self.assertEqual(config.get("D"), "")

    def test_a_variable_that_is_not_set_is_an_error_that_names_it(self) -> None:
        """No silent empty value: the error says which key and which variable."""
        config = self.config("SECRET=${GOOGOL_T_MISSING}\n")
        with mock.patch.dict(os.environ):
            os.environ.pop("GOOGOL_T_MISSING", None)
            with self.assertRaises(ValueError) as raised:
                config.get("SECRET")
        self.assertIn("GOOGOL_T_MISSING", str(raised.exception))
        self.assertIn("SECRET", str(raised.exception))

    def test_two_dollars_are_one_dollar_and_other_values_are_untouched(self) -> None:
        """``$$`` is a literal ``$``; a value with no variable, or a lone ``$``, stays as it is."""
        config = self.config("A=pa$$word\nB=$HOME\nC=plain\nD=${GOOGOL_T_X\n")
        self.assertEqual(config.get("A"), "pa$word")
        self.assertEqual(config.get("B"), "$HOME")
        self.assertEqual(config.get("C"), "plain")
        self.assertEqual(config.get("D"), "${GOOGOL_T_X")

    def test_comments_are_not_expanded(self) -> None:
        """A variable in a comment is never read, so it cannot be an error."""
        config = self.config("# KEY=${GOOGOL_T_IN_A_COMMENT}\nA=1\n")
        self.assertEqual(config.get("A"), "1")

    def test_the_include_path_can_use_a_variable(self) -> None:
        """``include=${DIR}/file`` works, so a deployment can say where the shared file is."""
        shared_helpers.write_config(Path(self.directory.name) / "shared.properties", "FROM_SHARED=yes\n")
        config = self.config("include=${GOOGOL_T_DIR}/shared.properties\n")
        with mock.patch.dict(os.environ, {"GOOGOL_T_DIR": self.directory.name}):
            self.assertEqual(config.get("FROM_SHARED"), "yes")

    def test_a_change_in_the_file_reads_the_variables_again(self) -> None:
        """The values follow the file as before; the variable is read again when the file is."""
        config = self.config("A=${GOOGOL_T_V}\n")
        with mock.patch.dict(os.environ, {"GOOGOL_T_V": "one"}):
            self.assertEqual(config.get("A"), "one")
            shared_helpers.write_config(self.path, "A=${GOOGOL_T_V}-again\n")
            self.assertEqual(config.get("A"), "one-again")


if __name__ == "__main__":
    unittest.main()
