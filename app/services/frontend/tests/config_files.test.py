"""Tests of the configuration files of the services: each example is complete, with no repeated key."""

import re
import unittest
from collections import Counter
from pathlib import Path

#: The ``app/services`` folder.
SERVICES = Path(__file__).parent.parent.parent

#: A setting read from a Config in the code: ``config.get("KEY")``, ``get_list``, ``has``.
READ = re.compile(r"\.(?:get|get_list|has)\(\s*\"([A-Z][A-Z0-9_]+)\"")


def keys_of(path: Path) -> list[str]:
    """Return the keys of a .properties file, in order (``include`` lines are not settings)."""
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "!")) and not line.startswith("include="):
            found.append(line.partition("=")[0].strip())
    return found


class ServiceExampleTest(unittest.TestCase):
    """The ``googol.properties.example`` of a service has every setting that service reads."""

    def check(self, service: str) -> None:
        """Check one service: no key is defined twice, and every key its code reads is in its example."""
        example = SERVICES / service / "resources" / "googol.properties.example"
        known = set(keys_of(example))
        self.assertEqual([key for key, count in Counter(keys_of(example)).items() if count > 1], [], service)
        missing = set()
        for path in (SERVICES / service / "src").rglob("*.py"):
            for key in READ.findall(path.read_text(encoding="utf-8")):
                if key not in known:
                    missing.add("%s (%s)" % (key, path.name))
        self.assertEqual(sorted(missing), [], service)

    def test_the_backend_example_is_complete(self) -> None:
        """No backend process stops with a ``KeyError`` because a setting is missing from the example."""
        self.check("backend")

    def test_the_frontend_example_is_complete(self) -> None:
        """No Web server start stops with a ``KeyError`` because a setting is missing from the example."""
        self.check("frontend")

    def test_both_examples_tell_that_the_file_can_be_split(self) -> None:
        """The ``include`` key is explained (and off) in both examples, so the user knows the file can be divided."""
        for service in ("backend", "frontend"):
            text = (SERVICES / service / "resources" / "googol.properties.example").read_text(encoding="utf-8")
            self.assertIn("#   include=machine.properties", text, service)
            self.assertEqual([line for line in text.splitlines() if line.startswith("include=")], [], service)

    def test_the_instances_are_listed_in_both(self) -> None:
        """``GATEWAYS`` (read through ``Resources``) is in both examples; ``BARRELS`` in the backend's."""
        self.assertIn("GATEWAYS", keys_of(SERVICES / "frontend" / "resources" / "googol.properties.example"))
        backend = keys_of(SERVICES / "backend" / "resources" / "googol.properties.example")
        self.assertLessEqual({"GATEWAYS", "BARRELS"}, set(backend))


if __name__ == "__main__":
    unittest.main()
