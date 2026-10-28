import unittest
from pathlib import Path

from evaluation.run_intent_router_comparison import (
    DEFAULT_QUESTION_FILES,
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


if __name__ == "__main__":
    unittest.main()
