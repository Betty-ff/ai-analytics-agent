import unittest
from pathlib import Path

from evaluation.scripts.run_intent_router_comparison import (
    DEFAULT_QUESTION_FILES,
    expected_intent,
    resolve_question_files,
)


class IntentRouterComparisonTests(unittest.TestCase):
    def test_uses_explicit_question_files_when_provided(self):
        paths = [
            Path("third_confirmation.json"),
            Path("extra_questions.json"),
        ]

        result = resolve_question_files(paths)

        self.assertEqual(result, paths)

    def test_uses_default_question_files_when_not_provided(self):
        result = resolve_question_files(None)

        self.assertEqual(result, list(DEFAULT_QUESTION_FILES))

    def test_explicit_expected_intent_overrides_source_mapping(self):
        case = {
            "expected_source": "metric_dictionary",
            "expected_intent": "metric_definition",
        }

        self.assertEqual(expected_intent(case), "metric_definition")


if __name__ == "__main__":
    unittest.main()
