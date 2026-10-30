"""Tests of automation.config.yml: its shape, the reader and the CI workflows not drifting from it.

Run from the repository root: python tests/automation_config.test.py (needs PyYAML).
"""

import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import automation_config  # noqa: E402

WORKFLOWS_DIR = ROOT / ".github" / "workflows"


def load_text(text):
    """Write `text` to a temporary file and load it with the reader."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "automation.config.yml"
        path.write_text(text, encoding="utf-8")
        return automation_config.load(path)


class ShapeTest(unittest.TestCase):
    """The shape rules: everything required, nothing unknown, real booleans only."""

    def test_repository_file_is_valid(self):
        """The file at the repository root matches SHAPE."""
        automation_config.load()

    def test_yes_is_not_a_boolean(self):
        """``yes`` is rejected: only true and false are switches."""
        text = (ROOT / "automation.config.yml").read_text(encoding="utf-8")
        with self.assertRaises(automation_config.ConfigError):
            load_text(text.replace("regenerateStubs:\n    enabled: true", "regenerateStubs:\n    enabled: yes", 1))

    def test_unknown_key_is_an_error(self):
        """A key that is not in SHAPE (a typo, for example) fails."""
        text = (ROOT / "automation.config.yml").read_text(encoding="utf-8")
        with self.assertRaises(automation_config.ConfigError):
            load_text(text + "extra: {}\n")

    def test_missing_key_is_an_error(self):
        """A key that SHAPE requires but the file lacks fails: nothing has a default."""
        with self.assertRaises(automation_config.ConfigError):
            load_text("hooks: {}\nworkflows: {}\n")


class ReaderTest(unittest.TestCase):
    """The two commands that other programs call."""

    def test_get_prints_switches_as_true_or_false(self):
        """``get`` prints a boolean the way a shell script compares it."""
        config = automation_config.load()
        self.assertIn(automation_config.get_value(config, "hooks.regenerateStubs.enabled"), ("true", "false"))

    def test_get_a_block_is_an_error(self):
        """``get`` of a block, not a value, fails."""
        config = automation_config.load()
        with self.assertRaises(automation_config.ConfigError):
            automation_config.get_value(config, "hooks.regenerateStubs")

    def test_github_outputs(self):
        """``github`` gives ``enabled`` and the jobs as one line of JSON."""
        config = automation_config.load()
        lines = automation_config.github_outputs(config, "CI")
        self.assertTrue(lines[0].startswith("enabled="))
        self.assertTrue(lines[1].startswith('jobs={"lint":'))


class WorkflowDriftTest(unittest.TestCase):
    """Every workflow file is in the YAML, with exactly its jobs, and every job depends on ``config``."""

    def test_workflow_files_are_exactly_the_yaml_workflows(self):
        """One entry per file in .github/workflows/, and no entry without a file."""
        config = automation_config.load()
        files = set()
        for path in WORKFLOWS_DIR.glob("*.yml"):
            files.add(path.stem)
        self.assertEqual(files, set(config["workflows"]))

    def test_jobs_are_exactly_the_yaml_jobs_and_depend_on_config(self):
        """Each workflow's jobs are the YAML's jobs plus ``config``, each gated by its switch."""
        config = automation_config.load()
        for path in WORKFLOWS_DIR.glob("*.yml"):
            with self.subTest(workflow=path.stem):
                workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
                expected = set(config["workflows"][path.stem]["jobs"])
                expected.add("config")
                self.assertEqual(set(workflow["jobs"]), expected)
                for job_id, job in workflow["jobs"].items():
                    if job_id == "config":
                        continue
                    needs = job["needs"]
                    if isinstance(needs, str):
                        needs = [needs]
                    self.assertIn("config", needs, job_id)
                    self.assertIn("needs.config.outputs.enabled == 'true'", job["if"], job_id)
                    self.assertIn(f"fromJSON(needs.config.outputs.jobs).{job_id}", job["if"], job_id)


if __name__ == "__main__":
    unittest.main()
