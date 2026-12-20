"""Tests of the GitHub rulesets kept in .github/rulesets: each file has the export shape and is named after its ruleset."""

import json
import re
import unittest
from pathlib import Path

#: the folder of the ruleset files (the files are the source of truth, see .github/CONTRIBUTING.md).
RULESETS = Path(__file__).resolve().parents[3] / ".github" / "rulesets"

#: the workflows whose jobs the required status checks name.
WORKFLOWS = RULESETS.parent / "workflows"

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

    def test_required_checks_are_jobs_of_a_workflow(self) -> None:
        """A required check that no job produces would block every pull request for ever."""
        texts = []
        for workflow in sorted(WORKFLOWS.glob("*.yml")):
            texts.append(workflow.read_text(encoding="utf-8"))
        for path in sorted(RULESETS.glob("*.json")):
            content = json.loads(path.read_text(encoding="utf-8"))
            for rule in content["rules"]:
                if rule["type"] != "required_status_checks":
                    continue
                for check in rule["parameters"]["required_status_checks"]:
                    with self.subTest(file=path.name, check=check["context"]):
                        found = False
                        for text in texts:
                            if re.search("^  " + re.escape(check["context"]) + ":", text, re.MULTILINE):
                                found = True
                        self.assertTrue(found)

    def test_main_needs_a_pull_request_with_code_owner_review(self) -> None:
        """Pull requests with a review by the code owners are the only way into main."""
        content = json.loads((RULESETS / "main.json").read_text(encoding="utf-8"))
        rules = {}
        for rule in content["rules"]:
            rules[rule["type"]] = rule.get("parameters", {})
        self.assertTrue(rules["pull_request"]["require_code_owner_review"])
        self.assertGreaterEqual(rules["pull_request"]["required_approving_review_count"], 1)
        self.assertTrue((RULESETS.parent / "CODEOWNERS").is_file())

    def test_codeowners_name_the_rulesets_folder(self) -> None:
        """The rulesets have their own line in CODEOWNERS, so a change to them always asks the owners."""
        text = (RULESETS.parent / "CODEOWNERS").read_text(encoding="utf-8")
        self.assertIn("/.github/rulesets/ @", text)

    def test_only_the_two_code_owners_bypass(self) -> None:
        """Every ruleset lets the same two users bypass it, and no role or team; main only through a pull request."""
        owners = None
        for path in sorted(RULESETS.glob("*.json")):
            content = json.loads(path.read_text(encoding="utf-8"))
            ids = []
            for actor in content["bypass_actors"]:
                with self.subTest(file=path.name):
                    self.assertEqual(actor["actor_type"], "User")
                    if content["target"] == "branch":
                        self.assertEqual(actor["bypass_mode"], "pull_request")
                ids.append(actor["actor_id"])
            self.assertEqual(len(ids), 2)
            if owners is None:
                owners = sorted(ids)
            self.assertEqual(sorted(ids), owners)


if __name__ == "__main__":
    unittest.main()
