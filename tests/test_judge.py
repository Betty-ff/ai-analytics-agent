import unittest

from app.sql_rag.judge import (
    JudgeError,
    JUDGE_PROMPT,
    RUBRICS,
    judge_answer,
    parse_judge_output,
)


class ParseJudgeOutputTests(unittest.TestCase):
    def test_parses_plain_json(self):
        score = parse_judge_output(
            '{"correctness": 5, "completeness": 4, "insight": 3, '
            '"reasoning": "数值准确但无洞察"}'
        )

        self.assertEqual(score["correctness"], 5)
        self.assertEqual(score["completeness"], 4)
        self.assertEqual(score["insight"], 3)
        self.assertEqual(score["reasoning"], "数值准确但无洞察")

    def test_parses_fenced_json(self):
        score = parse_judge_output(
            '```json\n{"correctness": 4, "completeness": 4, '
            '"insight": 2, "reasoning": "x"}\n```'
        )

        self.assertEqual(score["correctness"], 4)

    def test_parses_json_with_surrounding_text(self):
        score = parse_judge_output(
            '以下是评分：\n{"correctness": 3, "completeness": 3, '
            '"insight": 1, "reasoning": "x"}\n以上。'
        )

        self.assertEqual(score["insight"], 1)

    def test_rejects_invalid_json(self):
        with self.assertRaises(JudgeError):
            parse_judge_output("不是 JSON")

    def test_rejects_missing_dimension(self):
        with self.assertRaises(JudgeError):
            parse_judge_output('{"correctness": 5, "completeness": 4}')

    def test_rejects_out_of_range_score(self):
        with self.assertRaises(JudgeError):
            parse_judge_output(
                '{"correctness": 6, "completeness": 4, "insight": 3}'
            )


class JudgeAnswerTests(unittest.TestCase):
    def test_single_judge_uses_injected_model(self):
        prompts = []

        def model(prompt):
            prompts.append(prompt)
            return '{"correctness": 5, "completeness": 4, "insight": 2, "reasoning": "ok"}'

        score = judge_answer("整体退货率是多少", "整体退货率 7.4%", model)

        self.assertEqual(score["correctness"], 5)
        self.assertEqual(score["insight"], 2)
        self.assertEqual(len(prompts), 1)
        self.assertIn("整体退货率是多少", prompts[0])
        self.assertIn(RUBRICS, prompts[0])

    def test_double_judge_averages_two_scores(self):
        calls = []

        def model_a(prompt):
            calls.append("a")
            return '{"correctness": 5, "completeness": 5, "insight": 5, "reasoning": "a"}'

        def model_b(prompt):
            calls.append("b")
            return '{"correctness": 3, "completeness": 3, "insight": 3, "reasoning": "b"}'

        score = judge_answer(
            "客单价是多少",
            "客单价 3790.85",
            model_a,
            double=True,
            second_callable=model_b,
        )

        self.assertEqual(score["correctness"], 4.0)  # (5+3)/2
        self.assertEqual(score["completeness"], 4.0)
        self.assertEqual(score["insight"], 4.0)
        self.assertEqual(calls, ["a", "b"])

    def test_double_reuses_callable_when_second_missing(self):
        def model(prompt):
            return '{"correctness": 4, "completeness": 4, "insight": 4, "reasoning": "x"}'

        score = judge_answer("复购率", "复购率 50.2%", model, double=True)

        self.assertEqual(score["correctness"], 4)

    def test_rejects_empty_question(self):
        with self.assertRaises(JudgeError):
            judge_answer("", "answer", lambda p: "{}")

    def test_rejects_empty_answer(self):
        with self.assertRaises(JudgeError):
            judge_answer("question", "", lambda p: "{}")


if __name__ == "__main__":
    unittest.main()
