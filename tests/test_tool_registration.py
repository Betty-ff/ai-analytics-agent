import json
import unittest
from pathlib import Path


class KnowledgePrefetchRoutingTests(unittest.TestCase):
    def test_matches_high_confidence_data_limit_questions(self):
        from app.core.agent import requires_rag_prefetch

        questions = [
            "这些数据能代表真实企业经营结论吗？",
            "合成数据可以当成真实企业经营结果吗？",
            "为什么退货记录不能唯一定位订单明细？",
            "退货数据没有 item_id，为什么无法对应到具体订单行？",
            "为什么历史毛利不能直接使用当前商品成本？",
        ]

        for question in questions:
            with self.subTest(question=question):
                self.assertTrue(requires_rag_prefetch(question))

    def test_does_not_match_general_business_questions(self):
        from app.core.agent import requires_rag_prefetch

        questions = [
            "订单渠道和客户获客渠道为什么不能混用？",
            "退货率是多少？",
            "订单级优惠券总金额是多少？",
            "哪些品类销售额最高？",
        ]

        for question in questions:
            with self.subTest(question=question):
                self.assertFalse(requires_rag_prefetch(question))

    def test_classifies_generalized_limitation_intents(self):
        from app.core.agent import classify_knowledge_intent

        cases = {
            "这些数字是模拟出来的吗，能不能用于正式汇报？": "data_limitation",
            "没有退货商品行编号时，怎么对应具体订单商品？": "schema_constraint",
            "把订单优惠金额平摊到每个商品行后会重复吗？": "schema_constraint",
            "分析购买当时客户所在地，现有城市字段够吗？": "data_limitation",
            "按照当时客户所在地，现有城市字段够吗？": "data_limitation",
            "计算往年利润时，用今天的成本合理吗？": "data_limitation",
            "order_id+product_id 能否唯一指向一条商品行？": "schema_constraint",
            "当前的销售标价能等同于实际成交价吗？": "schema_constraint",
        }

        for question, expected_intent in cases.items():
            with self.subTest(question=question):
                self.assertEqual(
                    classify_knowledge_intent(question),
                    expected_intent,
                )

    def test_classifies_fourth_confirmation_prefetch_failures(self):
        from app.core.agent import classify_knowledge_intent

        cases = {
            "这些订单是模拟器造出来的，能当真实营收对外披露吗？": (
                "data_limitation"
            ),
            "退货单据缺少商品明细编号时，是否会出现多个匹配候选？": (
                "schema_constraint"
            ),
            "复盘从前销售时的品类，现有 category 能代表当时状态吗？": (
                "data_limitation"
            ),
            "订单优惠平摊到每条商品明细后，优惠合计会翻倍吗？": (
                "schema_constraint"
            ),
        }

        for question, expected_intent in cases.items():
            with self.subTest(question=question):
                self.assertEqual(
                    classify_knowledge_intent(question),
                    expected_intent,
                )

    def test_generalized_classifier_keeps_metric_questions_out(self):
        from app.core.agent import classify_knowledge_intent

        questions = [
            "订单渠道收入按什么字段汇总？",
            "有效订单数统计哪些订单状态？",
            "退货率是多少？",
            "优惠券总金额是多少？",
            "客单价是多少？",
            "高价值客户分群怎么计算？",
        ]

        for question in questions:
            with self.subTest(question=question):
                self.assertEqual(
                    classify_knowledge_intent(question),
                    "none",
                )

    def test_classifies_metric_definition_questions(self):
        from app.core.agent import classify_knowledge_intent

        cases = {
            "有效订单数的状态过滤条件是什么？": "metric_definition",
            "客单价怎么算？": "metric_definition",
            "客单价的分子和分母是什么？": "metric_definition",
            "各渠道订单数按哪个字段分组？": "metric_definition",
            "退款总额的指标口径是什么？": "metric_definition",
        }

        for question, intent in cases.items():
            with self.subTest(question=question):
                self.assertEqual(
                    classify_knowledge_intent(question),
                    intent,
                )

    def test_classifies_all_sixth_normal_questions_by_expected_source(self):
        from app.core.agent import classify_knowledge_intent

        root = Path(__file__).resolve().parents[1]
        cases = json.loads(
            (
                root
                / "evaluation"
                / "questions" / "rag_sixth_confirmation_questions.json"
            ).read_text(encoding="utf-8")
        )
        source_to_intent = {
            "data_limitations": "data_limitation",
            "metric_dictionary": "metric_definition",
            "schema_card": "schema_constraint",
        }

        for case in cases:
            expected_source = case.get("expected_source")
            if not expected_source:
                continue
            with self.subTest(case=case["id"]):
                self.assertEqual(
                    classify_knowledge_intent(case["question"]),
                    source_to_intent[expected_source],
                )

    def test_prepare_agent_question_uses_metric_alias_query(self):
        from app.core.agent import prepare_agent_question

        calls = []
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "metric_dictionary",
                    "section": "4. 渠道指标 / 订单渠道",
                    "text": "orders.channel 表示订单渠道。",
                }
            ],
        }

        class FakeTool:
            def invoke(self, payload):
                calls.append(payload)
                return json.dumps(tool_result, ensure_ascii=False)

        prepared, prefetched = prepare_agent_question(
            "各渠道订单数按哪个字段分组？",
            knowledge_tool=FakeTool(),
            intent_router="manual",
        )

        self.assertEqual(
            calls[0]["question"],
            "订单渠道 orders.channel 定义",
        )
        self.assertIn("意图：metric_definition", prepared)
        self.assertEqual(prefetched["results"], tool_result["results"])

    def test_prepare_agent_question_prefetches_rag_evidence(self):
        from app.core.agent import prepare_agent_question

        calls = []
        tool_result = {
            "status": "ok",
            "query": "这些数据能代表真实企业经营结论吗？",
            "results": [
                {
                    "source": "data_limitations",
                    "section": "合成数据",
                    "text": "当前数据库使用合成电商数据。",
                    "score": 0.4,
                }
            ],
        }

        class FakeTool:
            def invoke(self, payload):
                calls.append(payload)
                return json.dumps(tool_result, ensure_ascii=False)

        prepared, prefetched = prepare_agent_question(
            "这些数据能代表真实企业经营结论吗？",
            knowledge_tool=FakeTool(),
            intent_router="manual",
        )

        self.assertEqual(
            calls,
            [{"question": "这些数据能代表真实企业经营结论吗？"}],
        )
        self.assertIn("[系统预检索知识]", prepared)
        self.assertIn("data_limitations", prepared)
        self.assertEqual(prefetched["results"], tool_result["results"])

    def test_prepare_agent_question_uses_llm_knowledge_plan(self):
        from app.core.agent import prepare_agent_question

        calls = []
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "data_limitations",
                    "section": "历史成本",
                    "text": "products.cost 是当前成本。",
                }
            ],
        }

        class FakeTool:
            def invoke(self, payload):
                calls.append(payload)
                return json.dumps(tool_result, ensure_ascii=False)

        def fake_plan_model(prompt):
            return json.dumps(
                {
                    "use_knowledge": True,
                    "use_database": False,
                    "knowledge_query": "历史成本快照与当前成本差异",
                    "confidence": 0.88,
                    "reason": "历史属性与当前属性混用",
                    "risk_flags": ["historical_snapshot"],
                },
                ensure_ascii=False,
            )

        prepared, prefetched, plan = prepare_agent_question(
            "成交时的成本和当前成本有什么区别？",
            knowledge_tool=FakeTool(),
            intent_router="llm",
            semantic_model=fake_plan_model,
            return_trace=True,
        )

        self.assertEqual(len(calls), 1)
        self.assertIn(
            "历史成本快照与当前成本差异",
            calls[0]["question"],
        )
        self.assertIn(
            "成交时的成本和当前成本有什么区别？",
            calls[0]["question"],
        )
        self.assertEqual(plan.router_source, "llm")
        self.assertEqual(plan.confidence, 0.88)
        self.assertIn("路由来源：llm", prepared)
        self.assertEqual(
            prefetched["knowledge_plan"]["knowledge_query"],
            "历史成本快照与当前成本差异",
        )

    def test_manual_mode_does_not_call_semantic_fallback(self):
        from app.core.agent import prepare_agent_question

        def failing_semantic_model(prompt):
            raise AssertionError("默认手工模式不应调用语义模型")

        prepared, prefetched = prepare_agent_question(
            "现价和实际支付金额什么时候不能混用？",
            intent_router="manual",
            semantic_model=failing_semantic_model,
        )

        self.assertEqual(
            prepared,
            "现价和实际支付金额什么时候不能混用？",
        )
        self.assertIsNone(prefetched)

    def test_hybrid_mode_uses_semantic_fallback_after_manual_none(self):
        from app.core.agent import prepare_agent_question

        calls = []
        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "schema_card",
                    "section": "5.2 products / 风险和限制",
                    "text": "当前标价不能代替成交价格。",
                }
            ],
        }

        class FakeTool:
            def invoke(self, payload):
                calls.append(payload)
                return json.dumps(tool_result, ensure_ascii=False)

        prepared, prefetched = prepare_agent_question(
            "现价和实际支付金额什么时候不能混用？",
            knowledge_tool=FakeTool(),
            intent_router="hybrid",
            semantic_model=lambda prompt: '{"intent": "schema_constraint"}',
        )

        self.assertEqual(len(calls), 1)
        self.assertIn("意图：schema_constraint", prepared)
        self.assertEqual(prefetched["results"], tool_result["results"])

    def test_hybrid_mode_skips_semantic_when_manual_already_matches(self):
        from app.core.agent import prepare_agent_question

        tool_result = {
            "status": "ok",
            "results": [
                {
                    "source": "data_limitations",
                    "section": "库存数据",
                    "text": "当前数据库没有库存数据。",
                }
            ],
        }

        class FakeTool:
            def invoke(self, payload):
                return json.dumps(tool_result, ensure_ascii=False)

        prepared, prefetched = prepare_agent_question(
            "没有库存流水时能判断缺货吗？",
            knowledge_tool=FakeTool(),
            intent_router="hybrid",
            semantic_model=lambda prompt: (_ for _ in ()).throw(
                AssertionError("手工命中时不应调用语义模型")
            ),
        )

        self.assertIn("意图：data_limitation", prepared)
        self.assertEqual(prefetched["results"], tool_result["results"])

    def test_run_agent_question_short_circuits_insufficient_evidence(self):
        from app.core.agent import run_agent_question

        tool_result = {
            "status": "insufficient_knowledge",
            "query": "supplier_rating 怎么计算？",
            "reason": "缺少关键字段证据",
            "results": [
                {
                    "source": "schema_card",
                    "section": "2. 数据库位置",
                    "text": "项目数据库位于本地目录。",
                }
            ],
        }

        class FakeTool:
            def invoke(self, payload):
                return json.dumps(tool_result, ensure_ascii=False)

        class FailingAgent:
            def invoke(self, payload):
                raise AssertionError("证据不足时不应调用主 Agent")

        result = run_agent_question(
            "这些数据能代表真实企业经营结论吗？",
            agent=FailingAgent(),
            knowledge_tool=FakeTool(),
            intent_router="manual",
        )

        self.assertTrue(result["short_circuited"])
        self.assertIn("当前知识不足", result["answer"])
        self.assertEqual(
            result["prefetched_rag_result"]["results"],
            tool_result["results"],
        )


class ToolRegistrationTests(unittest.TestCase):
    def test_query_ecommerce_database_is_registered_for_agent(self):
        from app.core.tools import ALL_TOOLS

        tool_names = [tool.name for tool in ALL_TOOLS]

        self.assertIn("query_ecommerce_database", tool_names)
        self.assertIn("search_metric_knowledge", tool_names)
        self.assertEqual(len(tool_names), len(set(tool_names)))


if __name__ == "__main__":
    unittest.main()
