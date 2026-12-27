import json
import unittest

from app.sql_rag.knowledge_plan import (
    build_knowledge_plan_prompt,
    parse_knowledge_plan,
    plan_knowledge_actions,
)


class KnowledgePlanTests(unittest.TestCase):
    def test_prompt_contains_tools_and_strict_json_contract(self):
        prompt = build_knowledge_plan_prompt("历史成本能回算吗？")

        self.assertIn("search_metric_knowledge", prompt)
        self.assertIn("query_ecommerce_database", prompt)
        self.assertIn('"use_knowledge": true', prompt)
        self.assertIn("历史成本能回算吗？", prompt)

    def test_parses_valid_strict_json(self):
        plan = parse_knowledge_plan(
            json.dumps(
                {
                    "use_knowledge": True,
                    "use_database": False,
                    "knowledge_query": "历史成本与当前成本区别",
                    "confidence": 0.86,
                    "reason": "涉及历史快照",
                    "risk_flags": ["historical_snapshot"],
                },
                ensure_ascii=False,
            )
        )

        self.assertTrue(plan.use_knowledge)
        self.assertEqual(plan.confidence, 0.86)
        self.assertEqual(plan.risk_flags, ("historical_snapshot",))

    def test_invalid_json_falls_back_without_forced_prefetch(self):
        plan = plan_knowledge_actions(
            "现价和实际支付金额什么时候不能混用？",
            model=lambda prompt: "not json",
            fallback_classifier=lambda question: "none",
        )

        self.assertFalse(plan.use_knowledge)
        self.assertEqual(plan.router_source, "legacy_manual")
        self.assertIn("llm_error", plan.fallback_reason)

    def test_high_confidence_plan_uses_semantic_query(self):
        plan = plan_knowledge_actions(
            "成交时的成本怎么回算？",
            model=lambda prompt: json.dumps(
                {
                    "use_knowledge": True,
                    "use_database": False,
                    "knowledge_query": "历史成本快照与当前成本",
                    "confidence": 0.91,
                    "reason": "历史快照差异",
                    "risk_flags": ["historical_snapshot"],
                },
                ensure_ascii=False,
            ),
            fallback_classifier=lambda question: "none",
        )

        self.assertTrue(plan.use_knowledge)
        self.assertEqual(
            plan.knowledge_query,
            "历史成本快照与当前成本",
        )
        self.assertEqual(plan.router_source, "llm")

    def test_low_confidence_without_legacy_hit_does_not_prefetch(self):
        plan = plan_knowledge_actions(
            "这个业务概念怎么理解？",
            model=lambda prompt: json.dumps(
                {
                    "use_knowledge": True,
                    "use_database": False,
                    "knowledge_query": "业务概念",
                    "confidence": 0.40,
                    "reason": "低置信度",
                    "risk_flags": [],
                }
            ),
            fallback_classifier=lambda question: "none",
        )

        self.assertFalse(plan.use_knowledge)
        self.assertEqual(plan.fallback_reason, "llm_low_confidence")

    def test_inventory_capability_guard_cannot_be_overridden(self):
        plan = plan_knowledge_actions(
            "某个商品今天还剩多少可卖？",
            model=lambda prompt: json.dumps(
                {
                    "use_knowledge": False,
                    "use_database": True,
                    "knowledge_query": "",
                    "confidence": 0.99,
                    "reason": "查询数据库",
                    "risk_flags": [],
                }
            ),
            fallback_classifier=lambda question: "none",
        )

        self.assertTrue(plan.use_knowledge)
        self.assertFalse(plan.use_database)
        self.assertIn("missing_inventory_capability", plan.risk_flags)


if __name__ == "__main__":
    unittest.main()
