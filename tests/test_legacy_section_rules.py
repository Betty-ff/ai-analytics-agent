import json
import unittest
from pathlib import Path


class LegacySectionRulesTests(unittest.TestCase):
    def test_section_rules_are_frozen_as_compatibility_only(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "knowledge"
            / "builtin"
            / "section_retrieval_rules.json"
        )
        payload = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(payload["status"], "legacy")
        self.assertEqual(
            payload["policy"]["mode"],
            "compatibility_only",
        )
        self.assertFalse(payload["policy"]["enabled_by_default"])
        self.assertFalse(
            payload["policy"]["allow_new_query_to_section_rules"]
        )
        self.assertEqual(payload["policy"]["allowed_changes"], ["bug_fix"])


if __name__ == "__main__":
    unittest.main()
