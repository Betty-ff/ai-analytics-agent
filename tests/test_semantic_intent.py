import unittest

from app.sql_rag.semantic_intent import (
    build_semantic_intent_prompt,
    classify_semantic_intent,
    parse_semantic_intent_output,
    select_hybrid_intent,
)


class SemanticIntentTests(unittest.TestCase):
    def test_prompt_contains_labels_question_and_strict_output_contract(self):
        prompt = build_semantic_intent_prompt(
            "这份模拟数据能用于真实经营决策吗？"
        )

        self.assertIn("data_limitation", prompt)
        self.assertIn("schema_constraint", prompt)
        self.assertIn("none", prompt)
        self.assertIn("这份模拟数据能用于真实经营决策吗？", prompt)
        self.assertIn("只输出 JSON", prompt)

    def test_parses_json_intent_output(self):
        result = parse_semantic_intent_output(
            '{"intent": "schema_constraint"}'
        )

        self.assertEqual(result, "schema_constraint")

    def test_parses_plain_intent_output(self):
        result = parse_semantic_intent_output("data_limitation")

        self.assertEqual(result, "data_limitation")

    def test_unknown_or_empty_output_falls_back_to_none(self):
        self.assertEqual(parse_semantic_intent_output("unknown"), "none")
        self.assertEqual(parse_semantic_intent_output(""), "none")

    def test_classifier_calls_model_and_returns_validated_intent(self):
        prompts = []

        def fake_model(prompt):
            prompts.append(prompt)
            return '{"intent": "data_limitation"}'

        result = classify_semantic_intent(
            "没有库存流水时能判断缺货吗？",
            fake_model,
        )

        self.assertEqual(result, "data_limitation")
        self.assertEqual(len(prompts), 1)
        self.assertIn("没有库存流水时能判断缺货吗？", prompts[0])

    def test_classifier_falls_back_to_none_when_model_fails(self):
        def failing_model(prompt):
            raise RuntimeError("model unavailable")

        result = classify_semantic_intent(
            "现价和实际支付金额能混用吗？",
            failing_model,
        )

        self.assertEqual(result, "none")

    def test_hybrid_prefers_manual_intent_without_semantic_call(self):
        result = select_hybrid_intent(
            manual_intent="data_limitation",
            semantic_intent="schema_constraint",
        )

        self.assertEqual(result.intent, "data_limitation")
        self.assertEqual(result.source, "manual")
        self.assertFalse(result.semantic_invoked)

    def test_hybrid_uses_semantic_when_manual_returns_none(self):
        result = select_hybrid_intent(
            manual_intent="none",
            semantic_intent="schema_constraint",
        )

        self.assertEqual(result.intent, "schema_constraint")
        self.assertEqual(result.source, "semantic")
        self.assertTrue(result.semantic_invoked)


if __name__ == "__main__":
    unittest.main()
