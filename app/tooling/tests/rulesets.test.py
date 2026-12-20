"""Tests of the GitHub rulesets kept in .github/rulesets: each file has the export shape and is named after its ruleset."""

import json
import unittest
from pathlib import Path

#: the folder of the ruleset files (the files are the source of truth, see .github/CONTRIBUTING.md).
RULESETS = Path(__file__).resolve().parents[3] / ".github" / "rulesets"

#: the keys every ruleset file has, in GitHub's export format.
KEYS = {"name", "target", "enforcement", "conditions", "rules", "bypass_actors"}

TARGETS = {"branch", "tag"}
ENFORCEMENTS = {"active", "evaluate", "disabled"}


class RulesetsTest(unittest.TestCase):
    """Every JSON in .github/rulesets can be sent to the GitHub API as it is."""

    def test_there_is_at_least_one_ruleset(self) -> None:
        """An empty folder means the files were moved by mistake."""
        self.assertTrue(list(RULESETS.glob("*.json")))

    def test_each_file_has_the_export_keys(self) -> None:
        """A missing or unknown key is an error, as in the other config files."""
        for path in sorted(RULESETS.glob("*.json")):
            with self.subTest(file=path.name):
                content = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(set(content), KEYS)

    def test_name_is_the_file_name(self) -> None:
        """The name inside the file is the file name without the extension."""
        for path in sorted(RULESETS.glob("*.json")):
            with self.subTest(file=path.name):
                content = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(content["name"], path.stem)

    def test_target_and_enforcement_are_known_values(self) -> None:
        """GitHub rejects any other value, so the mistake shows up here first."""
        for path in sorted(RULESETS.glob("*.json")):
            with self.subTest(file=path.name):
                content = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn(content["target"], TARGETS)
                self.assertIn(content["enforcement"], ENFORCEMENTS)

    def test_every_rule_has_a_type(self) -> None:
        """A ruleset without rules does nothing, and a rule without a type is rejected."""
        for path in sorted(RULESETS.glob("*.json")):
            with self.subTest(file=path.name):
                content = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(content["rules"])
                for rule in content["rules"]:
                    self.assertIsInstance(rule["type"], str)


if __name__ == "__main__":
    unittest.main()
