import json
import unittest
from types import SimpleNamespace

from sql_rag.response_guard import (
    ensure_grounded_answer,
    extract_grounding_values,
    format_grounded_answer,
    ground_agent_messages,
    validate_final_answer,
)


class ResponseGuardTests(unittest.TestCase):
    def setUp(self):
        self.tool_result = {
            "status": "ok",
            "columns": ["channel", "order_count"],
            "rows": [["organic", 999]],
            "source": "metric_layer",
        }

    def test_extracts_string_values_from_result_rows(self):
        values = extract_grounding_values(self.tool_result)

        self.assertEqual(values, ["organic"])

    def test_accepts_answer_that_preserves_original_enum(self):
        self.assertTrue(
            validate_final_answer(
                "订单最多的渠道是 organic，共 999 单。",
                ["organic"],
            )
        )

    def test_rejects_answer_that_replaces_original_enum(self):
        self.assertFalse(
            validate_final_answer(
                "订单最多的渠道是有机搜索，共 999 单。",
                ["organic"],
            )
        )

    def test_keeps_valid_answer_without_calling_repair_model(self):
        answer = "订单最多的渠道是 organic，共 999 单。"

        def repair_model(prompt):
            raise AssertionError("合法回答不应调用修复模型")

        result = ensure_grounded_answer(
            "哪个渠道订单最多？",
            self.tool_result,
            answer,
            repair_model,
        )

        self.assertEqual(result, answer)

    def test_uses_repaired_answer_when_it_preserves_enum(self):
        result = ensure_grounded_answer(
            "哪个渠道订单最多？",
            self.tool_result,
            "订单最多的是有机搜索，共 999 单。",
            lambda prompt: "订单最多的渠道是 organic，共 999 单。",
        )

        self.assertIn("organic", result)
        self.assertIn("999", result)

    def test_falls_back_to_structured_answer_when_repair_still_invalid(self):
        result = ensure_grounded_answer(
            "哪个渠道订单最多？",
            self.tool_result,
            "订单最多的是有机搜索，共 999 单。",
            lambda prompt: "订单最多的是有机搜索，共 999 单。",
        )

        self.assertEqual(result, format_grounded_answer(self.tool_result))
        self.assertIn("organic", result)

    def test_grounds_last_ai_message_from_agent_messages(self):
        messages = [
            SimpleNamespace(type="human", content="哪个渠道订单最多？"),
            SimpleNamespace(
                type="tool",
                content=json.dumps(self.tool_result, ensure_ascii=False),
            ),
            SimpleNamespace(
                type="ai",
                content="订单最多的是有机搜索，共 999 单。",
            ),
        ]

        result = ground_agent_messages(
            messages,
            lambda prompt: "订单最多的渠道是 organic，共 999 单。",
        )

        self.assertIn("organic", result)


if __name__ == "__main__":
    unittest.main()
